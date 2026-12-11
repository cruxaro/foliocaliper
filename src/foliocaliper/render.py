"""Bounded image and PDF rendering staged in an isolated child process."""

import json
import sys
from pathlib import Path

import pypdfium2 as pdfium
from PIL import Image, ImageOps

MAX_EDGE = 1600
ROTATIONS = (0, 90, 270, 180)
Image.MAX_IMAGE_PIXELS = 16_000_000


def images(path, kind):
    if kind == "pdf":
        with pdfium.PdfDocument(path) as doc:
            if not 1 <= len(doc) <= 6:
                raise ValueError("PDF must contain 1 to 6 pages")
            for idx in range(len(doc)):
                page = doc[idx]
                try:
                    width, height = page.get_size()
                    if not 16 <= width <= 4000 or not 16 <= height <= 4000:
                        raise ValueError("PDF page geometry is unsupported")
                    bitmap = page.render(scale=MAX_EDGE / max(width, height), draw_annots=False)
                    try:
                        yield bitmap.to_pil().convert("RGB")
                    finally:
                        bitmap.close()
                finally:
                    page.close()
        return
    with Image.open(path, formats=("PNG", "JPEG")) as image:
        if (
            getattr(image, "n_frames", 1) != 1
            or image.width > 6000
            or image.height > 6000
            or image.width * image.height > 16_000_000
        ):
            raise ValueError("image page count or dimensions are unsupported")
        preview = ImageOps.exif_transpose(image).convert("RGB")
        preview.thumbnail((MAX_EDGE, MAX_EDGE))
        yield preview


def run(source, destination, kind):
    manifest = []
    for page, image in enumerate(images(source, kind)):
        row = []
        for angle in ROTATIONS:
            rotated = image.rotate(angle, expand=True, fillcolor="white") if angle else image
            name = f"{page}-{angle}.png"
            rotated.save(destination / name, compress_level=3)
            row.append(
                dict(name=name, width=rotated.width, height=rotated.height, orientation=angle)
            )
        manifest.append(row)
    (destination / "render.json").write_text(json.dumps(manifest), encoding="utf-8")


if __name__ == "__main__":
    run(Path(sys.argv[1]), Path(sys.argv[2]), sys.argv[3])
