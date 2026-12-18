"""Read only scan pixels. The authorized register is applied after OCR."""
import csv
from dataclasses import dataclass
from datetime import date
import io
import math
import os
import re
import subprocess
import unicodedata

import numpy as np
from PIL import Image, ImageOps


FIELDS = ("kind", "ref", "date", "account", "net_cents", "tax_cents", "total_cents")
CAPTIONS = dict(zip(("type", "ref", "date", "account", "net", "tax", "total"), FIELDS))
TITLES = {
    "invoice": ("INV", "en"), "factura": ("INV", "es"), "facture": ("INV", "fr"),
    "purchase order": ("PO", "en"), "orden de compra": ("PO", "es"), "bon de commande": ("PO", "fr"),
    "receipt": ("RCPT", "en"), "recibo": ("RCPT", "es"), "recu": ("RCPT", "fr"),
    "statement": ("STMT", "en"), "estado de cuenta": ("STMT", "es"), "releve": ("STMT", "fr"),
}
CUTOFF = 55


@dataclass(frozen=True)
class Word:
    text: str
    x: int
    y: int
    width: int
    height: int
    confidence: float

    @property
    def center(self):
        return self.y + self.height / 2


def exact_value(field, text):
    if field == "kind":
        return text if text in {"INV", "PO", "RCPT", "STMT"} else None
    if field == "ref":
        return text if re.fullmatch(r"[0-9]{8}", text) else None
    if field == "account":
        return text if re.fullmatch(r"[0-9]{6}", text) else None
    if field == "date":
        if re.fullmatch(r"[0-9]{4}-[0-9]{2}-[0-9]{2}", text):
            try:
                return date.fromisoformat(text).isoformat()
            except ValueError:
                pass
        return None
    match = re.fullmatch(r"([0-9]{1,9})\.([0-9]{2})", text)
    return int(match[1]) * 100 + int(match[2]) if match else None


def rectangular_box(words):
    if not words:
        return None
    return [min(word.x for word in words), min(word.y for word in words),
            max(word.x + word.width for word in words), max(word.y + word.height for word in words)]


def groups(words):
    rows = []
    for word in sorted(words, key=lambda item: item.center):
        if rows:
            recent = rows[-1]
            center = sum(item.center for item in recent) / len(recent)
            if abs(word.center - center) <= max(3, word.height * .44):
                recent.append(word)
                continue
        rows.append([word])
    return [sorted(row, key=lambda item: item.x) for row in rows]


def fold(text):
    return "".join(char for char in unicodedata.normalize("NFD", text.casefold())
                   if unicodedata.category(char) != "Mn")


def parse(words):
    titles = {}
    fields = {}
    counts = {}
    for row in groups(words):
        raw = " ".join(word.text for word in row)
        normalized = fold(raw).strip()
        if hit := TITLES.get(normalized):
            titles[hit] = rectangular_box(row)
        for position, word in enumerate(row):
            match = re.fullmatch(r"(type|ref|date|account|net|tax|total)(?::(.*))?", word.text, re.I)
            if not match:
                continue
            key = CAPTIONS[match[1].lower()]
            tail = row[position + 1:]
            if tail and tail[0].text == ":":
                tail = tail[1:]
            marks = row[position:position + 1] if match[2] else tail
            if match[2]:
                token = match[2] + "".join(item.text for item in tail)
                marks += tail
            else:
                token = "".join(item.text for item in tail)
            compact = all(right.x - (left.x + left.width) <= max(left.height, right.height) * .60
                          for left, right in zip(tail, tail[1:]))
            confidence = min((part.confidence for part in marks), default=-1.0)
            value = exact_value(key, token) if compact and confidence >= CUTOFF else None
            counts[key] = counts.get(key, 0) + 1
            fields[key] = {"value": value, "raw": token, "confidence": round(confidence, 1),
                           "box": rectangular_box(marks)}
    values = {
        field: fields[field]["value"] if counts.get(field) == 1 else None
        for field in FIELDS
    }
    for field, count in counts.items():
        if count != 1:
            fields[field]["value"] = None
    return {
        **values, "fields": fields,
        "title_kind": next(iter(titles))[0] if len(titles) == 1 else None,
        "language": next(iter(titles))[1] if len(titles) == 1 else None,
        "title_box": next(iter(titles.values())) if len(titles) == 1 else None,
    }


def recognize(image, executable, mode):
    data = io.BytesIO()
    image.save(data, format="PNG", compress_level=1)
    completed = subprocess.run(
        [executable, "stdin", "stdout", "--dpi", "144", "--psm", str(mode), "-l", "eng",
         "-c", "tessedit_do_invert=0", "tsv"],
        input=data.getvalue(), stdout=subprocess.PIPE, stderr=subprocess.PIPE,
        timeout=15, check=True, env={**os.environ, "OMP_THREAD_LIMIT": "1", "OMP_NUM_THREADS": "1"},
    )
    words = []
    table = csv.DictReader(io.StringIO(completed.stdout.decode("utf-8")), delimiter="\t", quoting=csv.QUOTE_NONE)
    for row in table:
        if row["level"] == "5" and row.get("text", "").strip():
            words.append(Word(row["text"].strip(), int(row["left"]), int(row["top"]), int(row["width"]),
                              int(row["height"]), float(row["conf"])))
    return parse(words)


def orientation_order(gray):
    scale = 440 / gray.width
    reduced = gray.resize((440, round(gray.height * scale)), Image.Resampling.BILINEAR)
    pixels = np.asarray(reduced, dtype=np.int16)
    evidence = np.maximum(0, np.abs(np.diff(pixels, axis=0)) - 16).sum(axis=1)
    alternate = np.maximum(0, np.abs(np.diff(pixels, axis=1)) - 16).sum(axis=0)

    def concentration(levels):
        integral = levels.sum()
        return len(levels) * np.square(levels / integral).sum() if integral else 0

    if concentration(evidence) >= concentration(alternate):
        return (0, 180, 90, 270)
    return (90, 270, 0, 180)


def deskew(gray):
    width = min(540, gray.width)
    small = gray.resize((width, round(gray.height * width / gray.width)), Image.Resampling.BILINEAR)
    gradients = np.abs(np.diff(np.asarray(small, dtype=np.int16), axis=0))
    y, x = np.nonzero(gradients > 24)
    if not len(y):
        return gray, 0
    weights = gradients[y, x]
    x = x - width / 2

    def score(angle):
        xy = np.rint(y - x * math.tan(math.radians(angle))).astype(int) + 50
        return np.square(np.bincount(xy, weights=weights)).sum()

    candidates = (step / 4 for step in range(-10, 11))
    best = max(candidates, key=lambda angle: (score(angle), -abs(angle)))
    if not best:
        return gray, 0
    return gray.rotate(best, resample=Image.Resampling.BICUBIC, fillcolor=255), best


def oriented(gray, correction):
    if correction == 90:
        return gray.transpose(Image.Transpose.ROTATE_90)
    if correction == 180:
        return gray.transpose(Image.Transpose.ROTATE_180)
    if correction == 270:
        return gray.transpose(Image.Transpose.ROTATE_270)
    return gray


def completeness(candidate):
    return (sum(candidate.get(field) is not None for field in FIELDS)
            + (2 if candidate.get("title_kind") else 0))


def numeric_tuple(value):
    return tuple(value.get(field) for field in FIELDS)


def read_page(gray, executable):
    candidates = []
    for angle in orientation_order(gray):
        image, skew = deskew(oriented(gray, angle))
        reading = recognize(image, executable, 11)
        candidates.append((reading, angle, skew, image))
        if completeness(reading) >= 6:
            break
    best, angle, skew, image = max(candidates, key=lambda pair: completeness(pair[0]))
    alternate = None
    if completeness(best) < 9 or any(cell["confidence"] < 70 for cell in best["fields"].values()):
        adjusted = ImageOps.autocontrast(image, cutoff=.4)
        alternate = recognize(adjusted, executable, 6)
        if completeness(alternate) > completeness(best):
            alternate, best = best, alternate
    disagreements = [field for field in FIELDS if alternate and best.get(field) is not None
                     and alternate.get(field) is not None and best[field] != alternate[field]]
    return {
        **best, "correction_degrees": angle, "deskew_degrees": skew,
        "pixel_size": [image.width, image.height], "disputed": disagreements,
    }
