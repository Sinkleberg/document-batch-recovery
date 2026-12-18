"""Checkpoint image OCR in SQLite, then seal a complete cross-batch decision file."""
import argparse
from concurrent.futures import ThreadPoolExecutor
from collections import defaultdict
from contextlib import closing
import csv
import hashlib
import io
import json
import os
from pathlib import Path
import re
import shutil
import sqlite3
import subprocess
import tempfile
from time import perf_counter

import pypdfium2 as pdfium

from page_reader import FIELDS, exact_value, numeric_tuple, read_page


SCHEMA = "document-batch-recovery-v1"
CRASH_CODE = 75


def digest(data):
    return hashlib.sha256(data).hexdigest()


def file_digest(path):
    sha = hashlib.sha256()
    with path.open("rb") as stream:
        for block in iter(lambda: stream.read(1024 * 1024), b""):
            sha.update(block)
    return sha.hexdigest()


def json_bytes(data):
    return (json.dumps(data, separators=(",", ":"), ensure_ascii=True, sort_keys=True) + "\n").encode()


def seal(destination, data):
    # Publish only a fully flushed file and never replace an existing evidence file.
    draft = tempfile.NamedTemporaryFile(mode="wb", dir=destination.parent, prefix=".pending-", delete=False)
    temporary = Path(draft.name)
    try:
        with draft:
            draft.write(data)
            draft.flush()
            os.fsync(draft.fileno())
        os.link(temporary, destination)
    finally:
        temporary.unlink()


def register_from(data):
    source = csv.DictReader(io.StringIO(data.decode("utf-8-sig"), newline=""))
    if source.fieldnames != ["ref", "account", "expected_cents"]:
        raise ValueError("Register headers must be ref,account,expected_cents")
    register = {}
    for row in source:
        if None in row or any(value is None for value in row.values()):
            raise ValueError("Malformed register row")
        ref, account, cents = (row[key] for key in source.fieldnames)
        if (exact_value("ref", ref) is None or exact_value("account", account) is None or
                not re.fullmatch(r"[0-9]{1,11}", cents)):
            raise ValueError("Malformed register key or amount")
        if ref in register:
            raise ValueError("Duplicate key in authorized register")
        register[ref] = account, int(cents)
    if not register:
        raise ValueError("Empty register")
    return register


def input_manifest(pdfs, register_data, engine):
    files = sorted(pdfs.glob("*.pdf"))
    if not files or not all(path.is_file() and not path.is_symlink() and
                            re.fullmatch(r"batch-[0-9]{3}\.pdf", path.name) for path in files):
        raise ValueError("Expected local PDFs named batch-NNN.pdf")
    if len(files) > 40:
        raise ValueError("The fixture supports at most 40 batches")
    sources = [{"file": name, "sha256": file_digest(Path(__file__).with_name(name))}
               for name in ("batch.py", "page_reader.py")]
    built = subprocess.run([engine, "--version"], capture_output=True, text=True, timeout=8, check=True)
    version = built.stdout.splitlines()[0]
    manifest = {
        "schema": SCHEMA, "sources": sources, "engine": version, "engine_sha256": file_digest(Path(engine)),
        "register_sha256": digest(register_data), "pdfs": [],
    }
    for path in files:
        if path.stat().st_size > 100 * 1024 * 1024:
            raise ValueError("PDF exceeds the fixture size limit")
        source_bytes = path.read_bytes()
        with pdfium.PdfDocument(source_bytes) as doc:
            count = len(doc)
        if not 0 < count <= 50:
            raise ValueError("Each scan batch must have 1–50 pages")
        manifest["pdfs"].append({"file": path.name, "sha256": digest(source_bytes), "pages": count})
    return manifest


def open_progress(path, manifest):
    db = sqlite3.connect(path)
    try:
        db.execute("PRAGMA journal_mode=DELETE")
        db.execute("PRAGMA synchronous=FULL")
        db.executescript("""
            CREATE TABLE IF NOT EXISTS intake (
                singleton INTEGER PRIMARY KEY CHECK(singleton=1),
                manifest BLOB NOT NULL
            );
            CREATE TABLE IF NOT EXISTS pages (
                file TEXT NOT NULL, page INTEGER NOT NULL CHECK(page>0), row_json BLOB NOT NULL,
                PRIMARY KEY(file, page)
            ) WITHOUT ROWID;
        """)
        previous = db.execute("SELECT manifest FROM intake WHERE singleton=1").fetchone()
        wanted = json_bytes(manifest)
        if previous is not None and previous[0] != wanted:
            raise ValueError("Input bytes, page counts, reader or OCR engine changed; use a fresh checkpoint")
        if previous is None:
            with db:
                db.execute("INSERT INTO intake VALUES(1,?)", (wanted,))
        return db
    except BaseException:
        db.close()
        raise


def render(document, index):
    with closing(document[index]) as page:
        if tuple(round(value) for value in page.get_size()) != (600, 780):
            raise ValueError("Paper size differs from the fixture contract")
        with closing(page.render(scale=2)) as bitmap:
            return bitmap.to_pil().convert("L").copy()


def record(file, index, scan, executable):
    started = perf_counter()
    sha = digest(scan.tobytes())
    try:
        parsed = read_page(scan, executable)
        issues = []
    except (OSError, ValueError, subprocess.SubprocessError, UnicodeError):
        parsed = {**dict.fromkeys(FIELDS), "title_kind": None, "language": None, "title_box": None,
                  "fields": {}, "correction_degrees": 0, "deskew_degrees": 0,
                  "pixel_size": [scan.width, scan.height], "disputed": []}
        issues = ["ocr_execution_error"]
    return {"file": file, "page": index + 1, "pixel_sha256": sha,
            "elapsed_ms": round((perf_counter() - started) * 1000), **parsed, "intake_issues": issues}


def baseline(row, register):
    issues = list(row["intake_issues"])
    missing = [field for field in FIELDS if row[field] is None]
    if missing:
        issues.append("unreadable_fields")
    if row["disputed"]:
        issues.append("ocr_disagreement")
    if row["title_kind"] != row["kind"] or not row["title_kind"]:
        issues.append("title_type_mismatch")
    net, tax, total = (row[field] for field in ("net_cents", "tax_cents", "total_cents"))
    if None not in (net, tax, total) and net + tax != total:
        issues.append("printed_arithmetic")
    if row["ref"] is not None and None not in (row["account"], total):
        if register.get(row["ref"]) != (row["account"], total):
            issues.append("register_mismatch")
    return issues


def decide(rows, register):
    references = defaultdict(list)
    for row in rows:
        row["issues"] = baseline(row, register)
        row["disposition"] = "HOLD" if row["issues"] else "CLEAR"
        row["linked_source"] = None
        if row["ref"] is not None:
            references[row["ref"]].append(row)
    for group in references.values():
        if len(group) < 2:
            continue
        group.sort(key=lambda row: (row["file"], row["page"]))
        signatures = {(row["pixel_sha256"], numeric_tuple(row)) for row in group}
        same = len(signatures) == 1
        if same:
            for row in group[1:]:
                row["disposition"] = "DUPLICATE"
                row["issues"].insert(0, "duplicate_scan")
                row["linked_source"] = [group[0]["file"], group[0]["page"]]
        else:
            for index, row in enumerate(group):
                peer = group[1] if index == 0 else group[0]
                row["disposition"] = "HOLD"
                row["issues"].insert(0, "conflicting_ref")
                row["linked_source"] = [peer["file"], peer["page"]]
    return rows


def process(db, pdfs, manifest, engine, workers, interrupt_after):
    stored = set(db.execute("SELECT file,page FROM pages"))
    expected = {(entry["file"], page) for entry in manifest["pdfs"]
                for page in range(1, entry["pages"] + 1)}
    if not stored <= expected:
        raise ValueError("Checkpoint contains pages absent from pinned inputs")
    if interrupt_after is not None and not len(stored) <= interrupt_after < len(expected):
        raise ValueError("Crash point must follow committed work and precede the end")
    written = 0
    finished = len(stored)

    with ThreadPoolExecutor(max_workers=workers) as executor:
        for item in manifest["pdfs"]:
            filename = item["file"]
            missing = [page - 1 for page in range(1, item["pages"] + 1) if (filename, page) not in stored]
            if not missing:
                continue
            data = (pdfs / filename).read_bytes()
            if digest(data) != item["sha256"]:
                raise ValueError("Input changed after intake")
            with pdfium.PdfDocument(data) as document:
                for first in range(0, len(missing), workers):
                    group = missing[first:first + workers]
                    # PDFium stays on the calling thread. Only independent OCR work is parallel.
                    source_images = [render(document, index) for index in group]
                    future = [executor.submit(record, filename, index, image, engine)
                              for index, image in zip(group, source_images)]
                    observations = [task.result() for task in future]
                    try:
                        for row in observations:
                            db.execute("BEGIN IMMEDIATE")
                            db.execute("INSERT INTO pages VALUES(?,?,?)", (row["file"], row["page"], json_bytes(row)))
                            if finished == interrupt_after:
                                print(json.dumps({"intentional_exit": CRASH_CODE, "committed_pages": finished,
                                                  "uncommitted": [row["file"], row["page"]]}), flush=True)
                                os._exit(CRASH_CODE)
                            db.commit()
                            written += 1
                            finished += 1
                    except BaseException:
                        db.rollback()
                        raise
    observed = set(db.execute("SELECT file,page FROM pages"))
    if observed != expected:
        raise ValueError("Checkpoint is incomplete")
    return len(stored), written


def run(inputs, registration, database, output, engine_name, workers, interrupt_after):
    if not 1 <= workers <= 3:
        raise ValueError("Workers must be from 1 to 3")
    if not inputs.is_dir() or inputs.is_symlink() or not registration.is_file():
        raise ValueError("Invalid local input roots")
    if not database.parent.is_dir() or not output.parent.is_dir():
        raise ValueError("Use existing destination directories")
    engine = shutil.which(engine_name)
    if not engine:
        raise ValueError("Local Tesseract executable not found")
    if output.exists() and not database.exists():
        raise ValueError("Existing predictions require their original checkpoint")
    started = perf_counter()
    reference = registration.read_bytes()
    register = register_from(reference)
    manifest = input_manifest(inputs, reference, engine)
    with closing(open_progress(database, manifest)) as db:
        earlier, written = process(db, inputs, manifest, engine, workers, interrupt_after)
        raw = [json.loads(item[0]) for item in db.execute("SELECT row_json FROM pages ORDER BY file,page")]
    if file_digest(registration) != manifest["register_sha256"] or any(
            file_digest(inputs / entry["file"]) != entry["sha256"] for entry in manifest["pdfs"]):
        raise ValueError("Input changed before evidence publication")
    rows = decide(raw, register)
    prediction = json_bytes({"manifest": manifest, "pages": rows})
    existing = output.exists()
    if existing:
        if written or output.read_bytes() != prediction:
            raise ValueError("A prior sealed export differs; it was preserved")
    else:
        seal(output, prediction)
    return {
        "pages": len(rows), "prior_pages": earlier, "processed_pages": written,
        "cleared_pages": sum(row["disposition"] == "CLEAR" for row in rows),
        "held_pages": sum(row["disposition"] == "HOLD" for row in rows),
        "duplicates": sum(row["disposition"] == "DUPLICATE" for row in rows),
        "prediction_sha256": digest(prediction), "unchanged_export": existing,
        "seconds": round(perf_counter() - started, 3),
    }


def main():
    cli = argparse.ArgumentParser(description=__doc__)
    for key in ("pdfs", "register", "database", "predictions"):
        cli.add_argument("--" + key, required=True, type=Path)
    cli.add_argument("--tesseract", default="tesseract")
    cli.add_argument("--workers", type=int, default=1)
    cli.add_argument("--interrupt-after", type=int,
                     help="terminate after inserting one extra row in an uncommitted transaction")
    args = cli.parse_args()
    print(json.dumps(run(args.pdfs, args.register, args.database, args.predictions, args.tesseract,
                         args.workers, args.interrupt_after)))


if __name__ == "__main__":
    main()
