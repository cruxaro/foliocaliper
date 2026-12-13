# Operate FolioCaliper

## Install on a workstation

Use Python 3.12, uv and Node 24 or newer. Release checks ran on Apple Silicon macOS. Validate the downloaded archive, wheel and runtime manifest with `shasum -a 256 -c SHA256SUMS`.

```sh
uv venv --python 3.12
uv pip sync --require-hashes foliocaliper-runtime.txt
uv pip install --no-deps foliocaliper-0.1.0rc1-py3-none-any.whl
source .venv/bin/activate
foliocaliper init --sample-catalog
tar -xzf foliocaliper-ocr-runtime.tar.gz -C foliocaliper-state
(cd foliocaliper-state/ocr && npm ci --omit=dev --ignore-scripts)
foliocaliper check-engine foliocaliper-state/ocr
foliocaliper user-add intake operator
foliocaliper user-add approver reviewer
```

From source instead, run `uv sync --locked` and `npm ci --ignore-scripts`. Prefix CLI commands with `uv run --locked`. Run `uv run --locked foliocaliper check-engine .` before creating a workspace to check the local runtime. Start the worker with `worker --engine .` to point to the checkout's OCR runtime.

Start `foliocaliper worker` in one terminal and `foliocaliper serve` in another. Open [the desk](http://127.0.0.1:8041) as the intake user and upload a document. Use **Refresh** to check extraction progress. Select the source line link to locate an extracted value in the preview. Resolve highlighted exceptions through field corrections, recording the source region where visible. Sign in separately as the reviewer to approve or reject the current version. Approved JSON is available to an authenticated workstation session at `GET /api/approved`.

Generate synthetic inputs from a development checkout with `uv run --locked python -m scripts.fixtures ./sample-documents`. The sample catalog is compatible with the generated files.

## Catalog and recovery

Use `catalog-import FILE` with a JSON object containing `suppliers` and `orders`. Each supplier has `id`, `name` and an `aliases` list. Each order contains `ref`, `supplier`, `currency` and integer `subtotal` in cents. Corrections use decimal currency values. Supplier aliases must map uniquely. Approval validates against the current catalog.

Retain the original upload when OCR fails. The worker resumes abandoned leases. An operator can requeue a failed record after inspecting the reason or checking the renderer. Stop the web and worker before taking a filesystem backup, or use SQLite online backup for `documents.sqlite`. Verify the database plus the exact OCR runtime and checksum manifest when restoring. Workspaces have a 160-document capacity.
