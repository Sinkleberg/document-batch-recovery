"""Drive a real child-process exit and verify the persisted checkpoint and replay."""
import argparse
from contextlib import closing
import json
from pathlib import Path
import sqlite3
import subprocess
import sys

from batch import CRASH_CODE, digest, file_digest, json_bytes, seal


def checkpoint(path):
    with closing(sqlite3.connect(path)) as db:
        if db.execute("PRAGMA integrity_check").fetchone()[0] != "ok":
            raise ValueError("SQLite integrity check failed")
        return {(file, page): digest(raw) for file, page, raw in db.execute(
            "SELECT file,page,row_json FROM pages ORDER BY file,page")}


def isolated_batch(args, registration, extra=()):
    command = [sys.executable, "-B", str(Path(__file__).with_name("batch.py")),
               "--pdfs", str(args.pdfs), "--register", str(registration), "--database", str(args.database),
               "--predictions", str(args.predictions), "--tesseract", args.tesseract,
               "--workers", str(args.workers), *extra]
    return subprocess.run(command, capture_output=True, text=True, timeout=args.limit)


def require(condition, message):
    if not condition:
        raise ValueError(message)


def orchestrate(args):
    for path in (args.database, args.predictions, args.proof):
        require(not path.exists(), "Use new filenames for the boundary trial")
    interrupted = isolated_batch(args, args.register, ("--interrupt-after", str(args.crash_at)))
    require(interrupted.returncode == CRASH_CODE, "Child did not exit at the checkpoint: " + interrupted.stderr[-500:])
    event = json.loads(interrupted.stdout.strip())
    before = checkpoint(args.database)
    rejected_key = tuple(event["uncommitted"])
    require(len(before) == args.crash_at and rejected_key not in before, "Incomplete write survived process exit")
    require(not args.predictions.exists(), "An incomplete export was published")
    print(json.dumps({"phase": "interrupted", "committed": len(before)}), flush=True)
    before_hash = digest(json_bytes([[*key, value] for key, value in before.items()]))

    recovered = isolated_batch(args, args.register)
    require(recovered.returncode == 0, "Resume failed: " + recovered.stderr[-500:])
    resume = json.loads(recovered.stdout.strip())
    final = checkpoint(args.database)
    require(all(final.get(key) == value for key, value in before.items()), "Checkpoint rows were changed")
    require(rejected_key in final, "Uncommitted work was not recovered")
    require(resume["prior_pages"] == len(before) and resume["processed_pages"] == len(final) - len(before),
            "Resume page accounting does not match SQLite")
    print(json.dumps({"phase": "resumed", "processed": resume["processed_pages"]}), flush=True)
    frozen = file_digest(args.predictions)
    frozen_db = file_digest(args.database)

    replayed = isolated_batch(args, args.register)
    require(replayed.returncode == 0, "Replay failed: " + replayed.stderr[-500:])
    replay = json.loads(replayed.stdout.strip())
    require(replay["processed_pages"] == 0 and replay["unchanged_export"] and
            file_digest(args.predictions) == frozen and file_digest(args.database) == frozen_db,
            "Replay changed checkpoint or predictions")

    # The CSV remains semantically identical, but the frozen input fingerprint must reject it.
    changed = args.proof.with_suffix(".changed.csv")
    seal(changed, args.register.read_bytes() + b"\n")
    refused = isolated_batch(args, changed)
    require(refused.returncode != 0 and "changed; use a fresh checkpoint" in refused.stderr and
            file_digest(args.predictions) == frozen and file_digest(args.database) == frozen_db,
            "An amended source did not fail closed")

    result = {
        "fixture": "document-batch-recovery-v1", "prediction_sha256": frozen,
        "interrupt": {"exit_code": interrupted.returncode, "committed": len(before),
                      "uncommitted": list(rejected_key), "source_export_absent": True,
                      "checkpoint_rows_sha256": before_hash},
        "resume": {**resume, "unchanged_checkpoint_rows": len(before), "interrupted_row_recovered": True},
        "replay": {**replay, "database_digest_unchanged": True, "prediction_digest_unchanged": True},
        "changed_input": {"rejected": True, "database_digest_unchanged": True, "prediction_digest_unchanged": True},
    }
    seal(args.proof, json_bytes(result))
    return result


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    for key in ("pdfs", "register", "database", "predictions", "proof"):
        parser.add_argument("--" + key, required=True, type=Path)
    parser.add_argument("--workers", type=int, default=1)
    parser.add_argument("--tesseract", default="tesseract")
    parser.add_argument("--crash-at", type=int, required=True)
    parser.add_argument("--limit", type=int, default=900, help="per-child timeout in seconds")
    args = parser.parse_args()
    print(json.dumps(orchestrate(args)))


if __name__ == "__main__":
    main()
