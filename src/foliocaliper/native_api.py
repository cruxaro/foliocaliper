import json
import shutil
import subprocess
import sys
from pathlib import Path
from tempfile import TemporaryDirectory

from .contract import MAX_BYTES, Invalid

PNG = b"\x89PNG\r\n\x1a\n"
MIME = {"pdf": "application/pdf", "png": "image/png", "jpeg": "image/jpeg"}


def media(data, label):
    if not data or len(data) > MAX_BYTES:
        raise Invalid("file is empty or exceeds 10 MB")
    if data.startswith(b"%PDF-"):
        kind = "pdf"
    elif data.startswith(PNG):
        kind = "png"
    elif data.startswith(b"\xff\xd8\xff"):
        kind = "jpeg"
    else:
        raise Invalid("only PDF, PNG and JPEG documents are accepted")
    suffix = Path(label).suffix.lower().lstrip(".")
    if suffix not in {kind, "jpg" if kind == "jpeg" else kind}:
        raise Invalid("file name extension does not match its content")
    return kind


def engine_script(path):
    target = path.resolve().joinpath("scripts", "ocr.mjs")
    if not target.is_file() or not path.joinpath("node_modules", "tesseract.js").is_dir():
        raise Invalid("OCR engine is unavailable; install or extract the locked runtime")
    if not (node := shutil.which("node")):
        raise Invalid("Node is required for the local OCR worker")
    return target, node


def native_extract(path, data, kind):
    target, node = engine_script(path)
    with TemporaryDirectory(prefix="foliocaliper-ocr-") as tmp:
        root = Path(tmp)
        source = root / ("input." + kind)
        source.write_bytes(data)
        env = {"PATH": "/usr/bin:/bin", "HOME": tmp, "PYTHONUTF8": "1", "OMP_THREAD_LIMIT": "1"}
        try:
            render = subprocess.run(
                [sys.executable, "-m", "foliocaliper.render", str(source), str(root), kind],
                timeout=15,
                capture_output=True,
                check=False,
                env=env,
            )
            if render.returncode:
                raise Invalid("renderer rejected this PDF or image")
            completed = subprocess.run(
                [node, str(target), str(root)],
                capture_output=True,
                timeout=35,
                check=False,
                env=env,
            )
        except (subprocess.TimeoutExpired, OSError) as exc:
            raise Invalid("native extraction timed out or could not start") from exc
        if completed.returncode or len(completed.stdout) > 1_200_000:
            raise Invalid("native OCR rejected the document or returned an invalid result")
        try:
            pages = json.loads(completed.stdout)
            if not isinstance(pages, list) or not 1 <= len(pages) <= 6:
                raise ValueError
            previews = []
            for index, page in enumerate(pages):
                if (
                    not 1 <= page["width"] <= 4000
                    or not 1 <= page["height"] <= 4000
                    or len(page["lines"]) > 350
                ):
                    raise ValueError
                with (root / f"{index}.png").open("rb") as item:
                    png = item.read(4_000_001)
                if not png.startswith(PNG) or len(png) > 4_000_000:
                    raise ValueError
                for line in page["lines"]:
                    if (
                        not isinstance(line["text"], str)
                        or len(line["text"]) > 380
                        or any(
                            not isinstance(line[k], (int, float)) or not 0 <= line[k] <= 1
                            for k in ("x", "y", "width", "height", "confidence")
                        )
                        or line["x"] + line["width"] > 1.000001
                        or line["y"] + line["height"] > 1.000001
                    ):
                        raise ValueError
                previews.append(png)
            return pages, previews
        except (ValueError, KeyError, TypeError, OSError, RecursionError) as exc:
            raise Invalid("native output failed preview and evidence checks") from exc
