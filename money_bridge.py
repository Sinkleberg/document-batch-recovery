"""Independently sum eligible, held and cleared value by scored physical page."""
import argparse
import hashlib
import json
from pathlib import Path

from batch import json_bytes, seal


def money_bridge(prediction, truth):
    by_key = {(row["file"], row["page"]): row for row in truth}
    pages = prediction["pages"]
    if len(truth) != len(by_key) or len(pages) != len(by_key) or {
            (row["file"], row["page"]) for row in pages} != set(by_key):
        raise ValueError("Cannot reconcile incomplete or duplicated physical pages")
    eligible, eligible_held, clear_truth, clear_ocr = 0, 0, 0, 0
    eligible_held_pages = 0
    for row in pages:
        expected = by_key[(row["file"], row["page"])]
        if not expected["reason"]:
            eligible += expected["total_cents"]
            if row["disposition"] != "CLEAR":
                eligible_held += expected["total_cents"]
                eligible_held_pages += 1
        if row["disposition"] == "CLEAR":
            clear_ocr += row["total_cents"]
            clear_truth += expected["total_cents"]
    if eligible - eligible_held != clear_truth:
        raise ValueError("Clear-set independent amount includes an unexpected source page")
    return {"eligible_cents": eligible, "eligible_held_cents": eligible_held,
            "eligible_held_pages": eligible_held_pages, "cleared_truth_cents": clear_truth,
            "cleared_ocr_cents": clear_ocr, "clear_variance_cents": clear_ocr - clear_truth}


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    for name in ("predictions", "truth", "score", "output"):
        parser.add_argument("--" + name, type=Path, required=True)
    args = parser.parse_args()
    score = json.loads(args.score.read_bytes())
    prediction, truth = args.predictions.read_bytes(), args.truth.read_bytes()
    source_hashes = {
        "prediction_sha256": hashlib.sha256(prediction).hexdigest(),
        "truth_sha256": hashlib.sha256(truth).hexdigest(),
    }
    if any(score[key] != value for key, value in source_hashes.items()):
        raise ValueError("Prediction or truth no longer matches the sealed score")
    result = money_bridge(json.loads(prediction), json.loads(truth))
    seal(args.output, json_bytes({**result, **source_hashes}))
    print(json.dumps(result))


if __name__ == "__main__":
    main()
