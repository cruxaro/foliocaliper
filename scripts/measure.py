import json
import platform
from importlib.metadata import version
from pathlib import Path
from tempfile import TemporaryDirectory
from time import perf_counter

from foliocaliper.contract import Invalid
from foliocaliper.extract import extract
from foliocaliper.native_api import native_extract
from scripts.fixtures import fixtures

INVOICE = {
    "kind": "invoice",
    "reference": "INV-431",
    "supplier": "Firth Supply",
    "order": "PO-271",
    "date": "2026-06-08",
    "currency": "USD",
    "subtotal": 12000,
    "tax": 960,
    "total": 12960,
}
TRUTH = {
    "invoice.pdf": INVOICE,
    "invoice-scan.pdf": INVOICE,
    "poor-quality.png": INVOICE,
    "bad-total.pdf": INVOICE | {"total": 13060},
    "missing-date.pdf": INVOICE | {"date": None},
    "wrong-order.pdf": INVOICE | {"order": "PO-552"},
    "purchase-order.pdf": {
        "kind": "purchase_order",
        "reference": "PO-552",
        "supplier": "North Fork Hardware",
        "date": "2026-06-07",
        "currency": "USD",
        "subtotal": 6100,
        "tax": 0,
        "total": 6100,
    },
    "rotated-receipt.png": {
        "kind": "receipt",
        "reference": "RC-904",
        "supplier": "North Fork Hardware",
        "date": "2026-06-09",
        "currency": "USD",
        "total": 6100,
    },
}


def main():
    engine = Path.cwd()
    results = []
    with TemporaryDirectory(prefix="foliocaliper-measure-") as root:
        temp = Path(root)
        fixtures(temp)
        for name, expected in TRUTH.items():
            item = temp / name
            started = perf_counter()
            pages, _ = native_extract(engine, item.read_bytes(), item.suffix[1:])
            found, ambiguous = extract(pages)
            data = {k: found[k]["value"] for k in expected}
            results.append(
                {
                    "name": name,
                    "scored_fields": len(expected),
                    "matched": sum(expected[k] == data[k] for k in expected),
                    "differences": {
                        k: {"truth": v, "observed": data[k]}
                        for k, v in expected.items()
                        if v != data[k]
                    },
                    "orientation": pages[0]["orientation"],
                    "ambiguous": ambiguous,
                    "minimum_region_confidence": min(
                        (
                            field["confidence"]
                            for field in found.values()
                            if field["confidence"] is not None
                        ),
                        default=None,
                    ),
                    "latency_ms": round((perf_counter() - started) * 1000, 2),
                }
            )
        try:
            native_extract(engine, (temp / "damaged.pdf").read_bytes(), "pdf")
        except Invalid:
            rejected = True
        else:
            rejected = False
        assert rejected
    print(
        json.dumps(
            {
                "platform": platform.platform(),
                "python": platform.python_version(),
                "pdfium_binding": version("pypdfium2"),
                "engine": "Tesseract.js 7.0.0",
                "score": sum(r["matched"] for r in results),
                "fields": sum(r["scored_fields"] for r in results),
                "corrupt_rejected": rejected,
                "fixtures": results,
            },
            indent=2,
        )
    )


if __name__ == "__main__":
    main()
