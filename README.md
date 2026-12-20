# Document batch recovery

![PDF batch recovery. Processing resumed after 523 saved pages. All 1,000 pages were accounted for.](evidence/cover.png)

[Open the offline report](index.html) · [Download the exception workbook](evidence/exceptions.xlsx)

![Recovery report showing 1,000 accounted-for pages, the process interruption, and two scanned totals for the same reference](evidence/document-batch.png)

## Buyer summary

I built a local scan workflow that checkpoints PDF pages and resumes after a process interruption. In a test of 1,000 fictional pages, it cleared 846 of 868 eligible documents exactly and blocked all 132 planted exceptions, with zero false clears. The review workbook ties every excluded record to its PDF and physical page and reconciles the cleared amounts to an independent reference.

## Measured result

| Check | Result |
|---|---:|
| Physical PDF pages accounted for | 1,000 / 1,000 |
| Exact clears among eligible pages | 846 / 868 (97.47%) |
| Planted exceptions blocked | 132 / 132 |
| Eligible pages held conservatively | 22 |
| False clears | 0 |
| Committed pages retained after process exit | 523 / 523 |
| Pages processed on resume | 477 |
| Pages processed on unchanged replay | 0 |

The 132 planted cases include 50 pages in 25 conflicting-reference pairs, 35 exact duplicate copies, 18 damaged fields, 16 register mismatches and 13 arithmetic errors. The conflicting versions and duplicate copies were identified across different PDFs. A later identical copy was excluded while the earlier eligible copy could clear. Both versions of a conflicting reference stayed held.

The independent key gives $1,768,579.47 for all eligible pages. The 22 eligible holds account for $32,321.95 of that amount. The 846 clear pages total $1,736,257.52, with a $0.00 difference between OCR and the independent values for those same pages. These are synthetic document values across mixed document types.

The scorer found 6,073 correct fields out of 6,076 on eligible pages. It recorded two unanswered fields and one different value, all on held pages. Nineteen of the 22 extra holds came from a title/type check. The full grade has a per-field and per-layout breakdown, including document type, language and rotation. [Full score](evidence/full-score.json) · [Value bridge](evidence/money-bridge.json)

## Five-minute walkthrough

1. Open the report. Verify that the interruption retained 523 pages and restart processed only the remaining 477. The unchanged replay processed zero.
2. Compare the two scan excerpts for reference `04796829`. The first printed total matches the register at $3,711.38. A later PDF prints $3,728.43, so the queue holds both pages.
3. Filter the **Exception queue** or open the workbook. Find the two physical page references and review the cleared-value bridge on **Summary**.
4. Run `python -B verify_delivery.py` to check the prediction seal, source file/page coverage, replay proofs and saved spreadsheet values and formulas.

## Reproduce

Use Python 3.10 or later with Pillow, NumPy and pypdfium2, the local English Tesseract model, and the fonts listed in [fixtures](fixtures/README.md). The reader opens PDFs with PDFium at 144 DPI and reads the rendered pixels. It uses the register only to compare the observed account and total after recognition. Unreadable fields stay blank.

Run in PowerShell from this folder, using new writable output directories. Add `--tesseract "<local executable>"` if Tesseract is outside PATH.

```powershell
python -B -m unittest -v
python -B verify_delivery.py
python -B fixtures/generate.py --split pilot --out demo-pilot
python -B recovery.py --pdfs demo-pilot/pdfs --register demo-pilot/register.csv --database demo-pilot/checkpoint.db --predictions demo-pilot/predictions.json --proof demo-pilot/recovery.json --workers 1 --crash-at 9

python -B fixtures/generate.py --split full --out demo-full
python -B recovery.py --pdfs demo-full/pdfs --register demo-full/register.csv --database demo-full/checkpoint.db --predictions demo-full/predictions.json --proof demo-full/recovery.json --workers 3 --crash-at 523
$locked = (Get-FileHash -Algorithm SHA256 -LiteralPath demo-full/predictions.json).Hash
python -B score.py --predictions demo-full/predictions.json --sha256 $locked --truth demo-full/truth.json --score demo-full/score.json
python -B money_bridge.py --predictions demo-full/predictions.json --truth demo-full/truth.json --score demo-full/score.json --output demo-full/money-bridge.json
```

To resume a run manually, call `batch.py` with the same paths and `--workers 3`, omitting the test-only `--interrupt-after` switch. The recovery harness causes a real child-process exit after writing one uncommitted row, verifies SQLite recovery, then checks that an unchanged rerun leaves both the database and prediction bytes unchanged. A semantically equivalent register with changed bytes was rejected. Keep independent truth separate until predictions are locked.

The recorded three-worker CPU run took 166.86 seconds for the interruption, restart, replay and input-change checks, with a sampled peak process-tree working set of 226.0 MiB. Independent scoring and report generation were subsequent steps. Timings and new extraction hashes can vary. File-level source, recovery and performance receipts are included. [Locked predictions](evidence/full-predictions.json) · [Recovery receipt](evidence/recovery-proof.json) · [Resource receipt](evidence/run-resources.json)

The workbook builder uses bundled Node.js and `@oai/artifact-tool`. To rebuild it, run `prepare_report.py --help` for the evidence and source arguments, then run `node build_workbook.mjs <workbook-input.json> <exceptions.xlsx> <preview-directory>` from a writable scratch copy with access to the bundled module. To regenerate the PNG and run the offline desktop/mobile smoke, use `node capture.mjs "<local Playwright module>" "<local Chromium executable>" "<target PNG>"`.

## Scope

The test uses application-level failure and one-page fictional records with standardized field labels and English, Spanish and French titles. It includes four right-angle orientations, modest scan noise and skew. It does not test freeform translation, handwriting, arbitrary PDF layouts, payment approval or machine power loss. Resource measurements are CPU-only samples from a single workstation. GPU acceleration was not benchmarked. The workbook was checked through the bundled spreadsheet engine and saved OOXML, with no native Excel session.
