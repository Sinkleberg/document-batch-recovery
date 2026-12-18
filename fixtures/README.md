# Synthetic scan batches

Generate 20 pages for development or 1,000 pages for an independent validation. The full split contains twenty PDFs with fifty pages each. Every page is an image-only 600 × 780 point PDF page with a 1200 × 1560 pixel grayscale scan. The pages contain original fictional commercial documents. No customer or vendor source files are used.

## Reproduce locally

Use Python 3.10 or later and Pillow. The script defaults to the Windows Fonts directory. On another machine, use `--font-dir` with a directory containing locally licensed copies of these TrueType font files.

| Typeface | Files |
| --- | --- |
| Arial | `arial.ttf`, `arialbd.ttf` |
| Calibri | `calibri.ttf`, `calibrib.ttf` |
| Tahoma | `tahoma.ttf`, `tahomabd.ttf` |

```text
python fixtures/generate.py --split pilot --out sample-pilot
python fixtures/generate.py --split full --out sample-full --font-dir C:/Windows/Fonts
```

Use a new directory. The script writes `pdfs/`, `register.csv` and `truth.json`. Rendering uses fixed seeds. The generator uses one scan at a time. Exact image bytes can vary with font files and graphics libraries.

## Use the fixtures independently

- Give the reader only the PDFs and `register.csv`. The register authorizes an account and total for each reference. OCR still has to observe the fields from the image.
- Seal the prediction file before opening `truth.json`. Check every file and page, exact leading-zero identifiers, dates, cents, hold decisions and accepted totals.
- Empty reasons in the key are eligible. The controls cover hidden digits, inconsistent arithmetic, valid arithmetic with an unauthorized total, repeated images and competing versions of a reference. The first copy of a valid identical repeat remains eligible. Both differing versions are held.
- Clean and mildly noisy pages vary by printed layout, orientation and English, Spanish or French title and captions. Machine field names and numeric formats are standardized across those languages. The exercise does not test freeform translation.
