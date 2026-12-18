"""Create buyer-facing data and two real scan excerpts from the sealed full run."""
import argparse
import json
from pathlib import Path

from PIL import Image
import pypdfium2 as pdfium

from batch import digest, file_digest, register_from, render
from page_reader import FIELDS, oriented


ISSUES = {
    "ocr_execution_error": "Reader error",
    "unreadable_fields": "Unreadable printed fields",
    "title_type_mismatch": "Printed title and type could not be confirmed",
    "ocr_disagreement": "OCR readings disagree",
    "printed_arithmetic": "Net plus tax differs from printed total",
    "register_mismatch": "Account or total differs from register",
    "duplicate_scan": "Exact duplicate excluded",
    "conflicting_ref": "Different pages share the same reference",
}
KIND_ORDER = ("INV", "PO", "RCPT", "STMT")


def extract_crop(row, source, output):
    x, y, right, bottom = row["fields"]["total_cents"]["box"]
    with pdfium.PdfDocument(source.read_bytes()) as pdf:
        image = render(pdf, row["page"] - 1)
    if row["pixel_sha256"] != digest(image.tobytes()):
        raise ValueError("Raster pixel fingerprint did not match the OCR source")
    image = oriented(image, row["correction_degrees"])
    if row["deskew_degrees"]:
        image = image.rotate(row["deskew_degrees"], resample=Image.Resampling.BICUBIC, fillcolor=255)
    height = bottom - y
    left, top = max(0, x - int(height * 5.3)), max(0, y - int(height * .50))
    end, finish = min(image.width, right + int(height * 1.1)), min(image.height, bottom + int(height * .55))
    image.crop((left, top, end, finish)).save(output, optimize=True)
    return [round((x - left - 3) / (end - left) * 100, 2),
            round((y - top - 2) / (finish - top) * 100, 2),
            round((right - x + 6) / (end - left) * 100, 2),
            round((bottom - y + 4) / (finish - top) * 100, 2)]


def meaningful_conflict(pages):
    indexed = {(row["file"], row["page"]): row for row in pages}
    choices = []
    for row in pages:
        if not row["linked_source"] or row["issues"][0] != "conflicting_ref":
            continue
        peer = indexed[tuple(row["linked_source"])]
        if (row["file"] < peer["file"] and row["total_cents"] is not None and
                peer["total_cents"] is not None and row["total_cents"] != peer["total_cents"]):
            choices.append((row, peer))
    if not choices:
        raise ValueError("No visible cross-batch total conflict found")
    return choices[0]


def load(path):
    return json.loads(path.read_bytes())


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    for key in ("predictions", "score", "proof", "timing", "bridge", "pdfs", "register", "output", "workbook-input"):
        parser.add_argument("--" + key, required=True, type=Path)
    args = parser.parse_args()
    scored, proof, timing, bridge = map(load, (args.score, args.proof, args.timing, args.bridge))
    sha = file_digest(args.predictions)
    if sha != scored["prediction_sha256"] or sha != proof["prediction_sha256"] or sha != bridge["prediction_sha256"]:
        raise ValueError("Report inputs do not contain the same sealed batch")
    pages = load(args.predictions)["pages"]
    prediction = load(args.predictions)
    if file_digest(args.register) != prediction["manifest"]["register_sha256"]:
        raise ValueError("Register no longer matches the pinned intake")
    original_hashes = {batch["file"]: batch["sha256"] for batch in prediction["manifest"]["pdfs"]}
    source_case = meaningful_conflict(pages)
    case_data = []
    for index, row in enumerate(source_case, 1):
        document = args.pdfs / row["file"]
        if file_digest(document) != original_hashes[row["file"]]:
            raise ValueError("Report case PDF differs from pinned intake")
        crop = f"conflict-{index}.png"
        marker = extract_crop(row, document, args.output / crop)
        case_data.append({"file": row["file"], "page": row["page"], "cents": row["total_cents"],
                          "image": crop, "marker": marker})
    register = register_from(args.register.read_bytes())
    captured = []
    for row in pages:
        missing = [name.split("_")[0].replace("ref", "reference") for name in FIELDS if row[name] is None]
        captured.append({
            "file": row["file"], "page": row["page"], "ref": row["ref"], "account": row["account"],
            "kind": row["kind"], "date": row["date"], "net_cents": row["net_cents"], "tax_cents": row["tax_cents"],
            "total_cents": row["total_cents"], "disposition": row["disposition"],
            "reason": " / ".join(ISSUES[name] for name in row["issues"]),
            "usability": ", ".join(missing), "linked_source": row["linked_source"],
        })
    counts = {key: sum(row["disposition"] == key for row in pages) for key in ("CLEAR", "HOLD", "DUPLICATE")}
    expected_duplicates = scored["exceptions"].get("duplicate", {}).get("expected", 0)
    expected_holds = scored["summary"]["planted_exceptions"] - expected_duplicates
    result = {"summary": scored["summary"], "money": scored["money"],
              "expected_holds": expected_holds, "expected_duplicates": expected_duplicates,
              "difference_cents": scored["difference_cents"], "bridge": bridge, "counts": counts,
              "batches": len(original_hashes), "proof": {
                  "committed": proof["interrupt"]["committed"], "processed": proof["resume"]["processed_pages"],
                  "uncommitted": proof["interrupt"]["uncommitted"], "no_op": proof["replay"]["processed_pages"],
                  "replay_same": proof["replay"]["prediction_digest_unchanged"],
                  "changed_input_rejected": proof["changed_input"]["rejected"],
                  "seconds": timing["seconds"],
              },
              "case": {"reference": source_case[0]["ref"], "paired": case_data,
                       "expected_cents": register[source_case[0]["ref"]][1]},
              "kind_breakdown": {name: scored["by"]["kind"][name] for name in KIND_ORDER},
              "layout_breakdown": scored["by"]["layout"], "rows": captured}
    data = json.dumps(result, ensure_ascii=True, separators=(",", ":"))
    (args.output / "report-data.js").write_text("window.batchReport = " + data + ";\n", encoding="utf-8", newline="\n")
    args.workbook_input.write_text(data + "\n", encoding="utf-8", newline="\n")


if __name__ == "__main__":
    main()
