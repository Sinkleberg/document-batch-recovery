"""Generate fictional, image-only batch documents and a separate authorized register."""

import argparse
import csv
from dataclasses import dataclass, replace
from datetime import date, timedelta
import io
import json
import os
from pathlib import Path
import random

from PIL import Image, ImageDraw, ImageFilter, ImageFont


WORDS = {
    "en": (("Invoice", "Purchase Order", "Receipt", "Statement"), "Records copy", "Trade documents"),
    "es": (("Factura", "Orden de compra", "Recibo", "Estado de cuenta"), "Copia de archivo", "Documentos comerciales"),
    "fr": (("Facture", "Bon de commande", "Reçu", "Relevé"), "Copie de dossier", "Documents commerciaux"),
}
KINDS = ("INV", "PO", "RCPT", "STMT")
DESIGNS = {
    "cedar": ("Cedar Vale Supply", "arial.ttf", "arialbd.ttf", ("Type", "Ref", "Date", "Account", "Net", "Tax", "Total")),
    "fable": ("Fable Freight Services", "calibri.ttf", "calibrib.ttf", ("Date", "Account", "Ref", "Type", "Net", "Tax", "Total")),
    "lumen": ("Lumen Fixture Works", "tahoma.ttf", "tahomabd.ttf", ("Ref", "Type", "Date", "Net", "Tax", "Total", "Account")),
    "harbor": ("Harbor Atlas Trading", "arial.ttf", "arialbd.ttf", ("Account", "Date", "Ref", "Type", "Total", "Net", "Tax")),
    "alder": ("Alder Garden Materials", "calibri.ttf", "calibrib.ttf", ("Date", "Ref", "Type", "Net", "Account", "Tax", "Total")),
}


@dataclass(frozen=True)
class Scan:
    kind: str
    ref: str
    date: str
    account: str
    net_cents: int
    tax_cents: int
    total_cents: int
    reason: str
    language: str
    layout: str
    rotation: int
    scan_seed: int
    damaged_label: str = ""

    def fields(self):
        return {"Type": self.kind, "Ref": self.ref, "Date": self.date, "Account": self.account,
                "Net": amount(self.net_cents), "Tax": amount(self.tax_cents), "Total": amount(self.total_cents)}

    def answer(self, file, page):
        return {
            "file": file, "page": page, "kind": self.kind, "ref": self.ref, "date": self.date, "account": self.account,
            "net_cents": self.net_cents, "tax_cents": self.tax_cents, "total_cents": self.total_cents, "reason": self.reason,
            "language": self.language, "layout": self.layout, "rotation": self.rotation,
        }


def amount(cents):
    units, fraction = divmod(cents, 100)
    return f"{units}.{fraction:02d}"


def schedule(split):
    rng = random.Random(2026121810 if split == "pilot" else 202612191000)
    total = 20 if split == "pilot" else 1000
    group = 20 if split == "pilot" else 50
    if split == "pilot":
        pairs = {15: (1, "duplicate"), 17: (4, "conflict"), 19: (7, "duplicate")}
        errors = {5: "damaged", 10: "arithmetic", 13: "register"}
    else:
        early = rng.sample(range(11, 456), 60)
        late = rng.sample(range(540, 997), 60)
        pairs = {later: (base, "duplicate" if index < 35 else "conflict") for index, (base, later) in enumerate(zip(early, late))}
        excluded = set(pairs) | {item[0] for item in pairs.values()}
        positions = rng.sample(sorted(set(range(total)) - excluded), 47)
        errors = {position: ("damaged" if i < 18 else "arithmetic" if i < 31 else "register")
                  for i, position in enumerate(positions)}
    conflicts = {early for early, reason in pairs.values() if reason == "conflict"}
    refs = iter(rng.sample(range(11000, 34000) if split == "pilot" else range(150000, 8800000), total - len(pairs)))
    account_pool = rng.sample(range(100, 55000), 12 if split == "pilot" else 136)
    out, register = [], {}
    for index in range(total):
        if index in pairs:
            early, reason = pairs[index]
            baseline = out[early]
            delta = 1705 if reason == "conflict" else 0
            out.append(replace(baseline, reason=reason, net_cents=baseline.net_cents + delta, total_cents=baseline.total_cents + delta))
            continue
        net = rng.randrange(1845, 385000)
        tax = (net * rng.choice((0, 4, 6, 7, 8, 10, 12)) + 50) // 100
        control = "conflict" if index in conflicts else errors.get(index, "")
        total_cents = net + tax + (500 if control == "arithmetic" else 0)
        kind = KINDS[index % len(KINDS)] if split == "pilot" else rng.choice(KINDS)
        language = tuple(WORDS)[(index // 2) % 3] if split == "pilot" else rng.choice(tuple(WORDS))
        layout = tuple(DESIGNS)[index % len(DESIGNS)] if split == "pilot" else rng.choice(tuple(DESIGNS))
        rotation = (0, 90, 0, 270, 180)[index % 5] if split == "pilot" else rng.choice((0, 0, 0, 0, 0, 90, 180, 270))
        row = Scan(
            kind, f"{next(refs):08d}",
            (date(2026, 9, 1) + timedelta(days=rng.randrange(74))).isoformat(),
            f"{rng.choice(account_pool):06d}", net, tax, total_cents, control, language, layout, rotation,
            rng.getrandbits(80), rng.choice(("Ref", "Account", "Net", "Tax", "Total")) if control == "damaged" else "",
        )
        out.append(row)
        allowed_cents = total_cents + (793 if control == "register" else 0)
        register[row.ref] = {"ref": row.ref, "account": row.account, "expected_cents": allowed_cents}
    answers = [scan.answer(f"batch-{index // group + 1:03d}.pdf", index % group + 1) for index, scan in enumerate(out)]
    return out, answers, [register[ref] for ref in sorted(register)]


def fonts_for(directory, design):
    _, regular, bold, _ = DESIGNS[design]
    fonts = tuple(ImageFont.truetype(str(directory / file), size)
                  for file, size in ((regular, 46), (bold, 53), (bold, 27), (regular, 28)))
    body = fonts[0]
    assert min(body.getbbox(d)[3] - body.getbbox(d)[1] for d in "0123456789") >= 25
    return fonts


def style(draw, design, canvas, brand, subtitle, tags):
    w, h = canvas
    strong = (65, 75, 78)
    pale = (229, 232, 231)
    font = tags
    if design == "cedar":
        draw.line((91, 119, w - 94, 119), fill=strong, width=5)
        draw.text((94, 72), brand, font=font, fill=strong, anchor="lt")
    elif design == "fable":
        draw.rectangle((39, 54, 56, h - 57), fill=strong)
        draw.text((w - 92, 82), brand, font=font, fill=strong, anchor="rt")
    elif design == "lumen":
        draw.rounded_rectangle((83, 56, w - 86, 126), radius=14, fill=pale)
        draw.text((107, 76), brand, font=font, fill=strong, anchor="lt")
    elif design == "harbor":
        draw.text((w // 2, 74), brand, font=font, fill=strong, anchor="mt")
        draw.line((171, 121, w - 171, 121), fill=strong, width=4)
    else:
        draw.text((105, 65), brand, font=font, fill=strong, anchor="lt")
        draw.line((104, 112, 405, 112), fill=strong, width=4)
    draw.text((100, h - 84), subtitle, font=font, fill=strong, anchor="lt")


def render(scan, fonts):
    # Lay out a landscape original before a quarter-turn so the physical PDF page is always portrait.
    size = (1560, 1200) if scan.rotation in (90, 270) else (1200, 1560)
    width, height = size
    brand, _, _, order = DESIGNS[scan.layout]
    headlines, caption, footer = WORDS[scan.language]
    title = headlines[KINDS.index(scan.kind)]
    rng = random.Random(scan.scan_seed)
    softened = rng.randrange(5) != 0
    paper = 251 if softened else 255
    body, title_font, tags, quiet = fonts
    canvas = Image.new("RGB", size, (paper, paper, paper))
    draw_color = (22, 25, 27)
    draw = ImageDraw.Draw(canvas)
    style(draw, scan.layout, size, brand, footer, tags)
    title_x, title_y, body_x = {
        "cedar": (101, 170, 135),
        "fable": (245, 178, 289),
        "lumen": (119, 166, 149),
        "harbor": (width // 2, 160, 270),
        "alder": (137, 193, 208),
    }[scan.layout]
    draw.text((title_x, title_y), title, font=title_font, fill=draw_color, anchor="mt" if scan.layout == "harbor" else "lt")
    spacing = 101 if height == 1560 else 91
    body_y = {"cedar": 323, "fable": 335, "lumen": 301, "harbor": 303, "alder": 340}[scan.layout]
    field_values = scan.fields()
    for index, label in enumerate(order):
        y = body_y + index * spacing
        field = f"{label}:  {field_values[label]}"
        draw.text((body_x, y), field, font=body, fill=draw_color, anchor="lt")
        if label == scan.damaged_label:
            value = field_values[label]
            index_of_digit = next(i for i in range(len(value) // 2, len(value)) if value[i].isdigit())
            start = body_x + round(draw.textlength(f"{label}:  {value[:index_of_digit]}", font=body))
            advance = round(draw.textlength(value[index_of_digit], font=body))
            draw.rectangle((start, y - 2, start + advance - 1, y + 43), fill=(paper, paper, paper))
    draw.text((min(width - 390, max(90, body_x)), height - 152), caption, font=quiet, fill=(79, 83, 84), anchor="lt")
    canvas = canvas.convert("L")
    if softened:
        skew = rng.choice((-0.66, -0.39, -0.22, 0.23, 0.41, 0.62))
        if rng.randrange(3):
            canvas = canvas.rotate(skew, resample=Image.Resampling.BICUBIC, fillcolor=paper)
        if rng.randrange(4) == 0:
            canvas = canvas.filter(ImageFilter.GaussianBlur(0.22))
        pixels = canvas.load()
        for _ in range(rng.randint(1400, 3600)):
            x, y = rng.randrange(width), rng.randrange(height)
            pixels[x, y] = max(0, pixels[x, y] - rng.randrange(1, 19))
    if scan.rotation:
        rotation = {90: Image.Transpose.ROTATE_90, 180: Image.Transpose.ROTATE_180, 270: Image.Transpose.ROTATE_270}[scan.rotation]
        canvas = canvas.transpose(rotation)
    assert canvas.size == (1200, 1560)
    return canvas


class ScanPdf:
    """Write a conventional image-only PDF with exactly one grayscale JPEG per page."""

    def __init__(self, output, pages):
        self.stream = output
        self.offsets = [0] * (3 + 3 * pages)
        self.total_pages = pages
        self.next_page = 0
        self.stream.write(b"%PDF-1.4\n%\xe2\xe3\xcf\xd3\n")
        self.write_obj(1, b"<< /Type /Catalog /Pages 2 0 R >>")
        children = " ".join(f"{5 + i * 3} 0 R" for i in range(pages))
        self.write_obj(2, f"<< /Type /Pages /Count {pages} /Kids [{children}] >>".encode("ascii"))

    def write_obj(self, obj, body, data=None):
        self.offsets[obj] = self.stream.tell()
        self.stream.write(f"{obj} 0 obj\n".encode("ascii"))
        self.stream.write(body)
        if data is not None:
            self.stream.write(b"\nstream\n")
            self.stream.write(data)
            self.stream.write(b"\nendstream")
        self.stream.write(b"\nendobj\n")

    def page(self, jpeg):
        assert self.next_page < self.total_pages
        image = 3 + self.next_page * 3
        content, page = image + 1, image + 2
        self.write_obj(
            image, (
                f"<< /Type /XObject /Subtype /Image /Width 1200 /Height 1560 /ColorSpace /DeviceGray"
                f" /BitsPerComponent 8 /Filter /DCTDecode /Length {len(jpeg)} >>"
            ).encode("ascii"), jpeg,
        )
        paint = b"q\n600 0 0 780 0 0 cm\n/Im0 Do\nQ\n"
        self.write_obj(content, f"<< /Length {len(paint)} >>".encode("ascii"), paint)
        self.write_obj(
            page, (f"<< /Type /Page /Parent 2 0 R /MediaBox [0 0 600 780]"
                   f" /Resources << /XObject << /Im0 {image} 0 R >> >> /Contents {content} 0 R >>").encode("ascii"),
        )
        self.next_page += 1

    def close(self):
        assert self.next_page == self.total_pages and all(self.offsets[1:])
        start = self.stream.tell()
        self.stream.write(f"xref\n0 {len(self.offsets)}\n0000000000 65535 f \n".encode("ascii"))
        for offset in self.offsets[1:]:
            self.stream.write(f"{offset:010d} 00000 n \n".encode("ascii"))
        self.stream.write(f"trailer\n<< /Size {len(self.offsets)} /Root 1 0 R >>\nstartxref\n{start}\n%%EOF\n".encode("ascii"))


def generate(output, split, font_dir, page_guard=None):
    scans, answers, register = schedule(split)
    fonts = {design: fonts_for(font_dir, design) for design in DESIGNS}
    output.mkdir(parents=True)
    folder = output / "pdfs"
    folder.mkdir()
    (output / "truth.json").write_text(json.dumps(answers, indent=2) + "\n", encoding="utf-8")
    with (output / "register.csv").open("w", encoding="utf-8", newline="") as stream:
        writer = csv.DictWriter(stream, fieldnames=("ref", "account", "expected_cents"), lineterminator="\n")
        writer.writeheader()
        writer.writerows(register)
    batch_size = 20 if split == "pilot" else 50
    for start in range(0, len(scans), batch_size):
        file = folder / answers[start]["file"]
        with file.open("wb") as target:
            pdf = ScanPdf(target, batch_size)
            for scan in scans[start:start + batch_size]:
                if page_guard:
                    page_guard()
                with render(scan, fonts[scan.layout]) as image, io.BytesIO() as jpeg:
                    image.save(jpeg, format="JPEG", quality=87, optimize=False, progressive=False)
                    pdf.page(jpeg.getvalue())
            pdf.close()
    if page_guard:
        page_guard()
    return len(answers)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--out", required=True, type=Path)
    parser.add_argument("--split", required=True, choices=("pilot", "full"))
    parser.add_argument("--font-dir", type=Path, default=Path(os.environ.get("WINDIR", r"C:\Windows")) / "Fonts")
    args = parser.parse_args()
    if args.out.exists():
        parser.error("choose a new output directory")
    print(f"Wrote {generate(args.out, args.split, args.font_dir)} fictional scan pages.")


if __name__ == "__main__":
    main()
