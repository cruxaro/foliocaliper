import re
import unicodedata
from datetime import date
from decimal import Decimal

from .contract import CURRENCIES, FIELDS, KINDS, Invalid, text

ANCHORS = {
    "reference": r"(?:invoice|receipt|purchase\s+order|document)(?:\s+(?:number|no\.?|#|id)|\s*#)",
    "supplier": r"(?:supplier|vendor|seller)",
    "order": r"(?:purchase\s+order|p\.?o\.?)(?:\s+(?:number|no\.?|#|id|ref(?:erence)?))?",
    "date": r"(?:invoice\s+date|document\s+date|issue\s+date|date)",
    "currency": r"(?:currency\s+code|currency)",
    "subtotal": r"(?:sub[\s-]?total|net\s+amount)",
    "tax": r"(?:sales\s+tax|tax|vat|gst)",
    "total": r"(?:grand\s+total|invoice\s+total|amount\s+due|total)",
}
REGEX = {
    field: re.compile(r"^" + pat + r"\s*[:#-]?\s*(.*)$", re.I) for field, pat in ANCHORS.items()
}
IDENTITY = re.compile(r"[A-Z0-9][A-Z0-9./_-]{1,39}")
MONEY = re.compile(
    r"(?:(?:USD|CAD|EUR|GBP)\s*|[€$£]\s*)?"
    r"(?:\d{1,8}|\d{1,3}(?:,\d{3}){1,2})\.\d{2}",
    re.I,
)


def supplier_key(value):
    return re.sub(
        r"[^a-z0-9]+",
        " ",
        unicodedata.normalize("NFKD", value).encode("ascii", "ignore").decode().lower(),
    ).strip()


def normalize(field, value):
    value = text(value, 140, optional=True)
    if not value:
        return None
    if field == "kind":
        candidate = value.lower().replace(" ", "_").replace("-", "_")
        if candidate in KINDS:
            return candidate
    elif field == "supplier":
        if supplier_key(value):
            return value
    elif field in ("reference", "order"):
        result = value.upper()
        if IDENTITY.fullmatch(result):
            return result
    elif field == "date":
        try:
            return (
                date.fromisoformat(value).isoformat()
                if re.fullmatch(r"\d{4}-\d{2}-\d{2}", value)
                else None
            )
        except ValueError:
            return None
    elif field == "currency":
        if value.upper() in CURRENCIES:
            return value.upper()
    elif field in ("subtotal", "tax", "total"):
        if MONEY.fullmatch(value):
            digits = re.sub(r"[^\d.]", "", value)
            return int(Decimal(digits) * 100)
    return None


def lines_of(pages):
    return [
        row | {"page": p + 1, "id": f"p{p + 1}-l{i + 1}"}
        for p, page in enumerate(pages)
        for i, row in enumerate(page["lines"])
    ]


def field_value(value, refs, origin="ocr"):
    return {
        "value": value,
        "regions": [row["id"] for row in refs],
        "confidence": round(min(row["confidence"] for row in refs), 3) if refs else None,
        "origin": origin,
    }


def visual_neighbour(target, lines):
    neighbors = [
        line
        for line in lines
        if line["page"] == target["page"]
        and line["id"] != target["id"]
        and line["x"] >= target["x"] + target["width"] - 0.01
        and abs(line["y"] - target["y"]) <= 0.55 * max(line["height"], target["height"])
    ]
    return min(neighbors, key=lambda item: item["x"], default=None)


def classify(lines):
    for line in (item for item in lines if item["page"] == 1 and item["y"] <= 0.43):
        value = line["text"].casefold().strip()
        if re.fullmatch(r"(?:tax\s+)?invoice", value):
            return field_value("invoice", [line])
        if re.fullmatch(r"purchase\s+order", value):
            return field_value("purchase_order", [line])
        if re.fullmatch(r"(?:payment\s+)?receipt", value):
            return field_value("receipt", [line])
    return field_value(None, [])


def extract(pages):
    rows = lines_of(pages)
    fields = {"kind": classify(rows)}
    ambiguous = []
    for key, pattern in REGEX.items():
        candidates = {}
        for row in rows:
            original = row["text"].strip()
            if key == "order" and fields["kind"]["value"] == "purchase_order":
                if not re.match(r"^(?:po|purchase\s+order)\s+ref(?:erence)?\b", original, re.I):
                    continue
            if not (matched := pattern.match(original)):
                continue
            tail = matched.group(1).strip()
            if tail and original[matched.start(1) - 1 : matched.start(1)].isalnum():
                continue
            source = [row]
            if not tail and (next_line := visual_neighbour(row, rows)):
                tail = next_line["text"].strip()
                source.append(next_line)
            try:
                value = normalize(key, tail)
            except Invalid:
                continue
            if value is not None:
                found = field_value(value, source)
                prior = candidates.get(value)
                if prior is None or found["confidence"] > prior["confidence"]:
                    candidates[value] = found
        if len(candidates) > 1:
            ambiguous.append(key)
        fields[key] = (
            next(iter(candidates.values()), field_value(None, []))
            if len(candidates) <= 1
            else field_value(None, [])
        )
    return fields, ambiguous


def correct(values, patches, pages):
    known = {line["id"] for line in lines_of(pages)}
    result = dict(values)
    for name, (raw, region) in patches.items():
        if name not in FIELDS or (region and region not in known):
            raise Invalid("correction refers to an unknown field or region")
        result[name] = (
            {
                "value": value,
                "regions": [region] if region else [],
                "confidence": None,
                "origin": "review",
            }
            if (value := normalize(name, raw)) is not None
            else {"value": None, "regions": [], "confidence": None, "origin": "review"}
        )
        if raw.strip() and result[name]["value"] is None:
            raise Invalid(f"{name} has an unsupported format")
    return result
