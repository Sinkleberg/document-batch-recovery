"""Read a sealed prediction and a separately authored truth file to score the batch."""
import argparse
from collections import Counter, defaultdict
import hashlib
import json
from pathlib import Path

from batch import json_bytes, seal


FIELDS = ("kind", "ref", "date", "account", "net_cents", "tax_cents", "total_cents")
GOOD = "CLEAR"


def key(row):
    return row["file"], row["page"]


def unique(rows):
    indexed = {}
    for row in rows:
        if key(row) in indexed:
            raise ValueError("Duplicate source file/page in scoring input")
        indexed[key(row)] = row
    return indexed


def counts():
    return Counter(pages=0, eligible=0, exact_clears=0, extra_holds=0,
                   planted_exceptions=0, blocked_exceptions=0, false_clears=0)


def score(prediction, truth):
    expected = unique(truth)
    observed = unique(prediction["pages"])
    if not expected or expected.keys() != observed.keys():
        missing, extra = len(expected.keys() - observed.keys()), len(observed.keys() - expected.keys())
        raise ValueError(f"Page accounting failed: {missing} missing and {extra} unexpected file/page keys")
    summary = counts()
    groups = {item: defaultdict(counts) for item in ("layout", "language", "kind", "rotation")}
    fields = {field: Counter(expected=0, exact=0, unanswered=0, different=0) for field in FIELDS}
    money = Counter(expected_cleared_cents=0, actual_cleared_cents=0)
    exception_counts = defaultdict(Counter)
    details = []
    for page_key in sorted(expected):
        wanted, captured = expected[page_key], observed[page_key]
        reason = wanted["reason"]
        eligible = not reason
        status = captured["disposition"]
        if status not in {GOOD, "HOLD", "DUPLICATE"}:
            raise ValueError("Invalid predicted disposition")
        clear = status == GOOD
        actual = {field: captured.get(field) for field in FIELDS}
        differences = [field for field in FIELDS if actual[field] != wanted[field]]
        excellent = clear and eligible and not differences
        false = clear and not excellent
        if eligible:
            money["expected_cleared_cents"] += wanted["total_cents"]
            for field in FIELDS:
                fields[field]["expected"] += 1
                if actual[field] is None:
                    fields[field]["unanswered"] += 1
                elif field in differences:
                    fields[field]["different"] += 1
                else:
                    fields[field]["exact"] += 1
        if clear:
            if actual["total_cents"] is None:
                raise ValueError("A cleared page has no total")
            money["actual_cleared_cents"] += actual["total_cents"]
        if reason:
            exception_counts[reason].update(expected=1, blocked=int(not clear),
                                            expected_disposition=int(status == ("DUPLICATE" if reason == "duplicate" else "HOLD")))
        outcome = {"pages": 1, "eligible": int(eligible), "exact_clears": int(excellent),
                   "extra_holds": int(eligible and not clear), "planted_exceptions": int(not eligible),
                   "blocked_exceptions": int(not eligible and not clear), "false_clears": int(false)}
        summary.update(outcome)
        for dimension in groups:
            groups[dimension][str(wanted[dimension])].update(outcome)
        if not excellent:
            details.append({"file": page_key[0], "page": page_key[1], "actual_disposition": status,
                            "expected_reason": reason, "issues": captured["issues"],
                            "eligible_differences": differences if eligible else [],
                            "false_clear": false})
    reference_reasons = {"duplicate": 0, "conflict": 0}
    cross_batch_links = Counter()
    for wanted in expected.values():
        if wanted["reason"] in reference_reasons:
            reference_reasons[wanted["reason"]] += 1
    for row in observed.values():
        if row["linked_source"] and row["file"] != row["linked_source"][0]:
            cross_batch_links[row["issues"][0]] += 1
    return {"summary": dict(summary), "money": dict(money),
            "difference_cents": money["actual_cleared_cents"] - money["expected_cleared_cents"],
            "fields_on_eligible": fields, "by": groups, "exceptions": exception_counts,
            "nonexact_pages": details, "cross_batch_links": cross_batch_links,
            "reference_exception_pages": reference_reasons}


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--predictions", required=True, type=Path)
    parser.add_argument("--sha256", required=True)
    parser.add_argument("--truth", required=True, type=Path)
    parser.add_argument("--score", required=True, type=Path)
    args = parser.parse_args()
    locked = args.predictions.read_bytes()
    sha = hashlib.sha256(locked).hexdigest()
    if sha != args.sha256.lower():
        raise ValueError("Prediction seal did not match")
    truth = args.truth.read_bytes()
    outcome = score(json.loads(locked), json.loads(truth))
    outcome["prediction_sha256"] = sha
    outcome["truth_sha256"] = hashlib.sha256(truth).hexdigest()
    seal(args.score, json_bytes(outcome))
    print(json.dumps({"summary": outcome["summary"], "money": outcome["money"],
                      "difference_cents": outcome["difference_cents"],
                      "cross_batch_links": outcome["cross_batch_links"]}))


if __name__ == "__main__":
    main()
