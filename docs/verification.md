# Verification

```sh
uv sync --locked
npm ci --ignore-scripts
uv run --locked pytest -q
uv run --locked ruff check src tests scripts
uv run --locked python -m scripts.measure
npm run browser
```

The native tests render actual PDFs and images, run the offline OCR engine, and verify recognition, duplicate detection, incorrect totals, order mismatch, stale approval, a separate reviewer, a failed PDF and abrupt process interruption. The browser flow starts a real worker and exercises upload, source highlighting, correction, independent approval and API export. Two layouts are checked using axe's WCAG A/AA rules. Use a shared installed Chromium or set `FOLIOCALIPER_CHROME` to an installed executable.

The fixed synthetic fixtures returned 59 of 68 expected field values. Seven ordinary or logically malformed documents matched their OCR ground truth, including a rotated scan. The severely degraded image yielded nine missing values and is represented as a blocked review. The damaged PDF was rejected by processing and retained for retry. [Measured native sample](benchmark-ocr.json)

The PDF renderer and Pillow come from locked PyPI wheels. The separate OCR adapter archive ships the engine entry point and npm lock. Install dependencies with npm from its registry before running the offline worker. Verify native installation and the OCR workflow on hosted macOS and Linux before making a compatibility claim. Windows is unverified.
