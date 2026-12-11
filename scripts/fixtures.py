from pathlib import Path

from PIL import Image, ImageDraw, ImageFilter, ImageFont
from reportlab.pdfgen import canvas

BASE = [
    "INVOICE",
    "Invoice No: INV-431",
    "Supplier: Firth Supply",
    "Purchase Order: PO-271",
    "Date: 2026-06-08",
    "Currency: USD",
    "Subtotal: 120.00",
    "Tax: 9.60",
    "Total: 129.60",
]
RECEIPT = [
    "RECEIPT",
    "Receipt No: RC-904",
    "Supplier: North Fork Hardware",
    "Date: 2026-06-09",
    "Currency: USD",
    "Total: 61.00",
]
ORDER = [
    "PURCHASE ORDER",
    "Purchase Order No: PO-552",
    "Supplier: North Fork Hardware",
    "Date: 2026-06-07",
    "Currency: USD",
    "Subtotal: 61.00",
    "Tax: 0.00",
    "Total: 61.00",
]
FONT = "/System/Library/Fonts/Supplemental/Arial.ttf"


def image(rows, path, *, rotation=0, degraded=False):
    im = Image.new("RGB", (1200, 1500), "#fffefd" if not degraded else "#c7c8c7")
    draw = ImageDraw.Draw(im)
    font = ImageFont.truetype(FONT, 42 if not degraded else 24)
    title = ImageFont.truetype(FONT, 64 if not degraded else 36)
    draw.line(((98, 205), (1090, 205)), fill="#a8aba7", width=2)
    draw.text((100, 105), rows[0], font=title, fill="black" if not degraded else "#a4a5a4")
    for i, line in enumerate(rows[1:], 1):
        draw.text((100, 225 + i * 78), line, font=font, fill="black" if not degraded else "#a4a5a4")
    if degraded:
        im = im.filter(ImageFilter.GaussianBlur(radius=4.0))
    if rotation:
        im = im.rotate(rotation, expand=True, fillcolor="#fffefd")
    if path.suffix.lower() == ".pdf":
        im.save(path, "PDF", resolution=140)
    else:
        im.save(path)


def vector(rows, path):
    sheet = canvas.Canvas(str(path), pagesize=(612, 792), pageCompression=1, invariant=1)
    sheet.setFont("Helvetica-Bold", 35)
    sheet.drawString(58, 700, rows[0])
    sheet.setFont("Helvetica", 19)
    for index, line in enumerate(rows[1:]):
        sheet.drawString(58, 641 - index * 41, line)
    sheet.save()


def fixtures(root: Path):
    root.mkdir(exist_ok=True)
    vector(BASE, root / "invoice.pdf")
    image(BASE, root / "invoice-scan.pdf")
    image(RECEIPT, root / "rotated-receipt.png", rotation=90)
    vector(ORDER, root / "purchase-order.pdf")
    vector([*BASE[:-1], "Total: 130.60"], root / "bad-total.pdf")
    vector([line for line in BASE if not line.startswith("Date")], root / "missing-date.pdf")
    vector([line.replace("PO-271", "PO-552") for line in BASE], root / "wrong-order.pdf")
    image(BASE, root / "poor-quality.png", degraded=True)
    (root / "damaged.pdf").write_bytes(b"%PDF-1.4\ntruncated")


if __name__ == "__main__":
    import sys

    fixtures(Path(sys.argv[1]))
