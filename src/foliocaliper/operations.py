import hashlib
import json
import secrets
import time

from .contract import CURRENCIES, Conflict, Forbidden, Invalid, dump, identifier, text
from .extract import correct, extract, normalize, supplier_key
from .native_api import media, native_extract

LEASE_SECONDS = 68
ATTEMPTS = 3
WRITE = {"operator", "admin"}
REVIEW = {"reviewer", "admin"}


def now():
    return int(time.time())


def require(actor, roles):
    if actor is None or actor["role"] not in roles:
        raise Forbidden("this role cannot perform the requested operation")


def update_catalog(conn, data):
    if (
        not isinstance(data, dict)
        or set(data) != {"suppliers", "orders"}
        or not isinstance(data["suppliers"], list)
        or not isinstance(data["orders"], list)
        or len(data["suppliers"]) + len(data["orders"]) > 200
    ):
        raise Invalid("catalog must have bounded supplier and order lists")
    for row in data["suppliers"]:
        if (
            not isinstance(row, dict)
            or set(row) != {"id", "name", "aliases"}
            or not isinstance(row["aliases"], list)
            or len(row["aliases"]) > 12
        ):
            raise Invalid("invalid supplier catalog record")
        sid = identifier(row["id"])
        name = text(row["name"], 88)
        conn.execute(
            "INSERT INTO suppliers VALUES (?,?) ON CONFLICT(id) DO UPDATE SET name=excluded.name",
            (sid, name),
        )
        for value in [name, *row["aliases"]]:
            key = supplier_key(text(value, 88))
            if not key:
                raise Invalid("supplier alias cannot be normalized")
            existing = conn.execute("SELECT supplier FROM aliases WHERE key=?", (key,)).fetchone()
            if existing and existing["supplier"] != sid:
                raise Conflict("supplier alias already belongs to a different supplier")
            conn.execute("INSERT OR IGNORE INTO aliases VALUES (?,?)", (key, sid))
    for row in data["orders"]:
        if not isinstance(row, dict) or set(row) != {"ref", "supplier", "currency", "subtotal"}:
            raise Invalid("invalid purchase order record")
        ref = normalize("order", row["ref"])
        supplier = identifier(row["supplier"])
        amount = row["subtotal"]
        currency = row["currency"]
        if (
            not ref
            or type(amount) is not int
            or not 0 <= amount <= 10**10
            or not isinstance(currency, str)
            or currency not in CURRENCIES
            or not conn.execute("SELECT 1 FROM suppliers WHERE id=?", (supplier,)).fetchone()
        ):
            raise Invalid("invalid purchase order details")
        conn.execute(
            """INSERT INTO orders VALUES (?,?,?,?)
                     ON CONFLICT(ref) DO UPDATE SET supplier=excluded.supplier,currency=excluded.currency,
                        subtotal=excluded.subtotal""",
            (ref, supplier, currency, amount),
        )


def event(conn, key, actor, kind, details=None):
    conn.execute(
        "INSERT INTO events(doc,at,actor,kind,details) VALUES (?,?,?,?,?)",
        (key, now(), actor, kind, dump(details or {})),
    )


def lookup(conn, key):
    doc = conn.execute(
        """SELECT id,sha,filename,media,uploader,status,head,attempts,lease,
                       lease_until,created,updated,error FROM docs WHERE id=?""",
        (key,),
    ).fetchone()
    if doc is None:
        raise KeyError("document was not found")
    return doc


def upload(conn, actor, filename, data):
    require(actor, WRITE)
    name = text(filename, 128)
    kind = media(data, name)
    sha = hashlib.sha256(data).hexdigest()
    existing = conn.execute("SELECT id FROM docs WHERE sha=?", (sha,)).fetchone()
    if existing:
        event(
            conn,
            existing["id"],
            actor["name"],
            "duplicate upload",
            {"filename": name, "sha256": sha},
        )
        return existing["id"], False
    if conn.execute("SELECT COUNT(*) FROM docs").fetchone()[0] >= 160:
        raise Conflict(
            "document capacity reached; use a new workspace or export before changing retention"
        )
    key = secrets.token_hex(16)
    at = now()
    conn.execute(
        """INSERT INTO docs(id,sha,filename,media,body,uploader,status,created,updated)
                    VALUES (?,?,?,?,?,?,'pending',?,?)""",
        (key, sha, name, kind, data, actor["name"], at, at),
    )
    event(conn, key, actor["name"], "uploaded", {"sha256": sha, "bytes": len(data), "type": kind})
    return key, True


def latest(conn, key, revision):
    row = conn.execute(
        "SELECT * FROM versions WHERE doc=? AND revision=?", (key, revision)
    ).fetchone()
    if row is None:
        raise KeyError("extraction revision was not found")
    return dict(row) | {
        "fields": json.loads(row["fields"]),
        "ambiguous": json.loads(row["ambiguous"]),
    }


def geometry(conn, key):
    return [
        json.loads(row[0])
        for row in conn.execute("SELECT geometry FROM pages WHERE doc=? ORDER BY number", (key,))
    ]


def risks(conn, key, fields, ambiguous):
    values = {k: f["value"] for k, f in fields.items()}
    kind = values.get("kind")
    required = {"kind", "supplier", "reference", "date"} | (
        {"subtotal", "tax", "currency", "total", "order"}
        if kind == "invoice"
        else {"currency", "total"}
        if kind in ("purchase_order", "receipt")
        else set()
    )
    missing = sorted(k for k in required if values[k] is None)
    checks = []
    for field in missing:
        checks.append(("block", f"Missing {field.replace('_', ' ')}"))
    for field in ambiguous:
        checks.append(("block", f"Multiple OCR candidates for {field}"))
    for field, value in fields.items():
        if value["confidence"] is not None and value["confidence"] < 0.8:
            checks.append(("review", f"Low OCR confidence on {field}"))
    subtotal, tax, total = (values[name] for name in ("subtotal", "tax", "total"))
    if subtotal is not None and tax is not None and total is not None and subtotal + tax != total:
        checks.append(("block", "Subtotal plus tax does not equal the total"))
    alias = supplier_key(values["supplier"] or "")
    supplier = conn.execute("SELECT supplier FROM aliases WHERE key=?", (alias,)).fetchone()
    supplier_id = supplier["supplier"] if supplier else None
    if values["supplier"] and not supplier_id:
        checks.append(("block", "Supplier does not match the catalog"))
    reference = values["order"]
    if reference:
        order = conn.execute("SELECT * FROM orders WHERE ref=?", (reference,)).fetchone()
        if not order:
            checks.append(("block", "Purchase order is unavailable"))
        else:
            if supplier_id != order["supplier"]:
                checks.append(("block", "Purchase-order supplier differs"))
            if values["currency"] and values["currency"] != order["currency"]:
                checks.append(("block", "Purchase-order currency differs"))
            if kind == "invoice" and subtotal is not None and subtotal != order["subtotal"]:
                checks.append(("block", "Invoice subtotal differs from the purchase order"))
    if kind and supplier_id and values["reference"]:
        prior = conn.execute(
            "SELECT doc FROM accepted WHERE kind=? AND supplier=? AND reference=?",
            (kind, supplier_id, values["reference"]),
        ).fetchone()
        if prior and prior["doc"] != key:
            checks.append(("block", "This supplier and document identifier were already approved"))
    return checks, supplier_id


def worker_step(db, engine, *, clock=now, after_read=None):
    at = clock()
    with db.connect(write=True) as conn:
        stale = conn.execute(
            """SELECT id FROM docs WHERE status='processing'
                            AND lease_until<=? AND attempts>=? LIMIT 20""",
            (at, ATTEMPTS),
        ).fetchall()
        for item in stale:
            conn.execute(
                """UPDATE docs SET status='failed',lease=NULL,lease_until=NULL,
                         error='Worker stopped before committing extraction',updated=? WHERE id=?""",
                (at, item["id"]),
            )
            event(conn, item["id"], "system", "processing interrupted")
        doc = conn.execute(
            """SELECT id,body,media,attempts FROM docs WHERE attempts<?
             AND (status='pending' OR (status='processing' AND lease_until<=?))
             ORDER BY created,id LIMIT 1""",
            (ATTEMPTS, at),
        ).fetchone()
        if doc is None:
            return False
        key = doc["id"]
        lease = secrets.token_hex(16)
        conn.execute(
            """UPDATE docs SET status='processing',lease=?,lease_until=?,
                     attempts=attempts+1,updated=? WHERE id=?""",
            (lease, at + LEASE_SECONDS, at, key),
        )
        event(conn, key, "system", "processing started", {"attempt": doc["attempts"] + 1})
    error = None
    try:
        pages, previews = native_extract(engine, doc["body"], doc["media"])
        fields, ambiguous = extract(pages)
        if after_read:
            after_read()
    except Invalid as exc:
        error = str(exc)
    with db.connect(write=True) as conn:
        if not conn.execute("SELECT 1 FROM docs WHERE id=? AND lease=?", (key, lease)).fetchone():
            return True
        if error:
            conn.execute(
                """UPDATE docs SET status='failed',lease=NULL,lease_until=NULL,error=?,
                         updated=? WHERE id=?""",
                (error, clock(), key),
            )
            event(conn, key, "system", "processing failed", {"reason": error})
        else:
            conn.executemany(
                "INSERT INTO pages VALUES (?,?,?,?)",
                [
                    (key, i + 1, png, dump(page))
                    for i, (page, png) in enumerate(zip(pages, previews, strict=True))
                ],
            )
            conn.execute(
                "INSERT INTO versions VALUES (?,1,'system',?,?,?,?)",
                (key, dump(fields), dump(ambiguous), clock(), "Tesseract OCR and layout parsing"),
            )
            conn.execute(
                """UPDATE docs SET status='review',head=1,lease=NULL,lease_until=NULL,
                         error=NULL,updated=? WHERE id=?""",
                (clock(), key),
            )
            event(conn, key, "system", "extracted", {"pages": len(pages), "revision": 1})
    return True


def retry(conn, actor, key):
    require(actor, WRITE)
    row = lookup(conn, key)
    if row["status"] != "failed":
        raise Conflict("only failed extractions can be requeued")
    conn.execute(
        "UPDATE docs SET status='pending',attempts=0,error=NULL,updated=? WHERE id=?", (now(), key)
    )
    event(conn, key, actor["name"], "requeued")


def revise(conn, actor, key, revision, patches, note):
    require(actor, WRITE)
    doc = lookup(conn, key)
    if doc["status"] != "review" or doc["head"] != revision:
        raise Conflict("document is no longer at the requested review revision")
    old = latest(conn, key, revision)
    values = correct(old["fields"], patches, geometry(conn, key))
    ambiguous = [field for field in old["ambiguous"] if field not in patches]
    if not patches or (values == old["fields"] and ambiguous == old["ambiguous"]):
        raise Invalid("select at least one correction")
    reason = text(note, 400)
    replacement = revision + 1
    conn.execute(
        "INSERT INTO versions VALUES (?,?,?,?,?,?,?)",
        (key, replacement, actor["name"], dump(values), dump(ambiguous), now(), reason),
    )
    conn.execute("UPDATE docs SET head=?,updated=? WHERE id=?", (replacement, now(), key))
    event(
        conn,
        key,
        actor["name"],
        "corrected",
        {"revision": replacement, "fields": sorted(patches), "note": reason},
    )


def decision(conn, actor, key, revision, allow, note):
    require(actor, REVIEW)
    row = lookup(conn, key)
    if row["status"] != "review" or row["head"] != revision:
        raise Conflict("document is no longer at the requested review revision")
    saved = latest(conn, key, revision)
    if actor["name"] in (row["uploader"], saved["author"]):
        raise Forbidden("approval requires a reviewer separate from upload and current correction")
    reason = text(note, 400)
    if allow:
        checks, supplier = risks(conn, key, saved["fields"], saved["ambiguous"])
        if any(state == "block" for state, _ in checks):
            raise Conflict("resolve blocking exceptions before approval")
        conn.execute(
            "INSERT INTO accepted VALUES (?,?,?,?)",
            (
                key,
                saved["fields"]["kind"]["value"],
                supplier,
                saved["fields"]["reference"]["value"],
            ),
        )
    status = "approved" if allow else "rejected"
    conn.execute("UPDATE docs SET status=?,updated=? WHERE id=?", (status, now(), key))
    event(conn, key, actor["name"], status, {"revision": revision, "note": reason})
