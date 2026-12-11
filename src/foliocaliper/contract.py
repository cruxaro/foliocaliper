import json
import re

ROLES = frozenset({"operator", "reviewer", "admin"})
KEY = re.compile(r"[A-Za-z0-9][A-Za-z0-9_.-]{0,59}")
MAX_BYTES = 10_000_000
KINDS = ("invoice", "purchase_order", "receipt", "other")
CURRENCIES = frozenset({"USD", "CAD", "EUR", "GBP"})
FIELDS = ("kind", "reference", "supplier", "order", "date", "currency", "subtotal", "tax", "total")
LABELS = {
    "kind": "Document type",
    "reference": "Document number",
    "supplier": "Supplier",
    "order": "Purchase order",
    "date": "Document date",
    "currency": "Currency",
    "subtotal": "Subtotal",
    "tax": "Tax",
    "total": "Total",
}


class Invalid(ValueError):
    pass


class Forbidden(ValueError):
    pass


class Conflict(ValueError):
    pass


def identifier(value):
    if not isinstance(value, str) or not KEY.fullmatch(value):
        raise Invalid("invalid identifier")
    return value


def text(value, maximum, *, optional=False):
    if not isinstance(value, str) or len(value) > maximum or (not optional and not value.strip()):
        raise Invalid("text field is empty or exceeds its length limit")
    if any(ord(char) < 32 or ord(char) == 127 or 0xD800 <= ord(char) <= 0xDFFF for char in value):
        raise Invalid("text field contains control characters")
    return value.strip()


def dump(value):
    return json.dumps(
        value, ensure_ascii=True, sort_keys=True, separators=(",", ":"), allow_nan=False
    )
