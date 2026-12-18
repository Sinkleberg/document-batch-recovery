"""Verify the sealed public score, no-op proof, and saved workbook without OCR or Excel."""
from decimal import Decimal
from pathlib import Path
import argparse
import hashlib
import json
import re
from xml.etree import ElementTree as ET
from zipfile import ZipFile


PACKAGE = Path(__file__).resolve().parent
EVIDENCE = PACKAGE / "evidence"
NS = "{http://schemas.openxmlformats.org/spreadsheetml/2006/main}"


def require(condition, message):
    if not condition:
        raise ValueError(message)


def sha(bytes_):
    return hashlib.sha256(bytes_).hexdigest()


def load(name):
    return json.loads((EVIDENCE / name).read_bytes())


def sheet_cells(book, number, shared):
    sheet = ET.fromstring(book.read(f"xl/worksheets/sheet{number}.xml"))
    values = {}
    formulas = set()
    for entry in sheet.iter(NS + "c"):
        index = entry.attrib["r"]
        kind = entry.get("t", "n")
        item = entry.findtext(NS + "v")
        require(kind != "e", f"Unexpected Excel error in tab {number} at {index}")
        if kind == "s":
            values[index] = shared[int(item)]
        elif kind == "inlineStr":
            values[index] = "".join(token.text or "" for token in entry.iter(NS + "t"))
        elif kind == "str":
            values[index] = item
        elif item is not None:
            values[index] = Decimal(item)
        if entry.find(NS + "f") is not None:
            formulas.add(index)
    return values, formulas


def workbook(result, bridge, rows):
    exclusions = [row for row in rows if row["disposition"] != "CLEAR"]
    with ZipFile(EVIDENCE / "exceptions.xlsx") as book:
        require(book.testzip() is None, "Invalid ZIP container")
        require(not any("externalLink" in name or "vbaProject" in name for name in book.namelist()),
                "Unexpected links or macros")
        tabs = [record.attrib["name"] for record in ET.fromstring(book.read("xl/workbook.xml")).iter(NS + "sheet")]
        require(tabs == ["Summary", "Exception queue", "Page register"], "Incorrect tab order")
        pool = []
        if "xl/sharedStrings.xml" in book.namelist():
            pool = ["".join(word.text or "" for word in cell.iter(NS + "t"))
                    for cell in ET.fromstring(book.read("xl/sharedStrings.xml"))]
        summary, formulas = sheet_cells(book, 1, pool)
        holds, _ = sheet_cells(book, 2, pool)
        register, _ = sheet_cells(book, 3, pool)

    for position, row in enumerate(rows, 7):
        observed = [register.get(col + str(position)) for col in "BCDEFGK"]
        actual = [row[key] for key in ("file", "page", "ref", "account", "kind", "date", "disposition")]
        require(observed == actual, f"Saved page keys, fields or disposition at row {position}")
        for col, field in zip("HIJ", ("net_cents", "tax_cents", "total_cents")):
            found = register.get(col + str(position))
            expected = row[field]
            require((found is None if expected is None else int(round(found * 100)) == expected),
                    f"Saved cents or unreadable cell at {col}{position}")
    for position, row in enumerate(exclusions, 7):
        require([holds.get(col + str(position)) for col in "BCDE"] ==
                [row[key] for key in ("file", "page", "ref", "disposition")], f"Saved exception row {position}")
        require(bool(holds.get(f"G{position}")), "Exception reason is empty")

    counts = {status: sum(row["disposition"] == status for row in rows) for status in ("CLEAR", "HOLD", "DUPLICATE")}
    amount = Decimal(sum(row["total_cents"] for row in rows if row["disposition"] == "CLEAR")) / 100
    require(amount == Decimal(result["money"]["actual_cleared_cents"]) / 100, "Register sum differs from the score")
    require([summary["C" + str(row)] for row in range(7, 12)] ==
            [len(rows), counts["CLEAR"], counts["HOLD"], counts["DUPLICATE"], amount], "Summary totals")
    require(all(col + str(row) in formulas for col in "CEF" for row in range(7, 12)), "Missing summary formulas")
    for row in range(7, 12):
        difference = (summary["C" + str(row)] - summary["D" + str(row)]).quantize(Decimal(".01"))
        require(summary["E" + str(row)] == difference, "Saved reconciliation delta")
        require(summary["F" + str(row)] == ("MATCH" if difference == 0 else "REVIEW"), "Saved reconciliation state")
    require(summary.get("C21") == Decimal(bridge["eligible_cents"]) / 100 and
            summary.get("C22") == Decimal(bridge["eligible_held_cents"]) / 100 and
            summary.get("C23") == Decimal(bridge["cleared_truth_cents"]) / 100 and
            summary.get("C24") == Decimal(bridge["cleared_ocr_cents"]) / 100 and
            summary.get("C25") == Decimal(bridge["clear_variance_cents"]) / 100 and
            {"C23", "C24", "C25"} <= formulas, "Saved cleared-value bridge")
    return counts


def main():
    argparse.ArgumentParser(description=__doc__).parse_args()
    payload = (EVIDENCE / "full-predictions.json").read_bytes()
    predictions = json.loads(payload)
    result = load("full-score.json")
    recovery = load("recovery-proof.json")
    bridge = load("money-bridge.json")
    signature = sha(payload)
    require(signature == result["prediction_sha256"] == recovery["prediction_sha256"], "Sealed SHA evidence mismatch")
    for component in predictions["manifest"]["sources"]:
        require(sha((PACKAGE / component["file"]).read_bytes()) == component["sha256"], "Reader source differs")
    rows = predictions["pages"]
    inspected = {(data["file"], page) for data in predictions["manifest"]["pdfs"]
                 for page in range(1, data["pages"] + 1)}
    require(len(rows) == len(inspected) == 1000 and
            {(row["file"], row["page"]) for row in rows} == inspected, "A physical page is missing or duplicated")
    require(recovery["interrupt"]["committed"] == recovery["resume"]["unchanged_checkpoint_rows"] == 523 and
            recovery["resume"]["processed_pages"] == 477 and recovery["resume"]["interrupted_row_recovered"] and
            recovery["replay"]["processed_pages"] == 0 and recovery["replay"]["database_digest_unchanged"] and
            recovery["replay"]["prediction_digest_unchanged"] and recovery["changed_input"]["rejected"],
            "Recovery or replay evidence incomplete")
    require(bridge["prediction_sha256"] == signature and bridge["truth_sha256"] == result["truth_sha256"] and
            bridge["eligible_cents"] - bridge["eligible_held_cents"] == bridge["cleared_truth_cents"] and
            bridge["cleared_truth_cents"] == bridge["cleared_ocr_cents"] and
            bridge["eligible_held_pages"] == result["summary"]["extra_holds"], "Cleared-value bridge proof")
    browser = (EVIDENCE / "report-data.js").read_text(encoding="utf-8")
    incoming = json.loads(re.fullmatch(r"window\.batchReport = (.*);\n", browser).group(1))
    require(incoming["summary"] == result["summary"], "Browser metrics differ from sealed score")
    require(incoming["money"] == result["money"] and incoming["bridge"] == bridge,
            "Browser cents differ from sealed score")
    indexed = {(row["file"], row["page"]): row for row in rows}
    for sample in incoming["case"]["paired"]:
        case = indexed[(sample["file"], sample["page"])]
        require(case["ref"] == incoming["case"]["reference"] and case["disposition"] == "HOLD" and
                case["total_cents"] == sample["cents"], "Cross-batch scan evidence differs from sealed row")
    require({(row["file"], row["page"], row["disposition"]) for row in rows} ==
            {(row["file"], row["page"], row["disposition"]) for row in incoming["rows"]},
            "Browser queue keys differ")
    print(json.dumps({"physical_pages": len(rows), "workbook": workbook(result, bridge, rows),
                      "prediction_sha256": signature, "checkpoint_preserved": True}))


if __name__ == "__main__":
    main()
