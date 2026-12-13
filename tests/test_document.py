import io
import json
import re
import secrets
import subprocess
import sys
from pathlib import Path

import pytest

from foliocaliper.accounts import add_user
from foliocaliper.contract import Conflict, Forbidden, Invalid
from foliocaliper.db import Database
from foliocaliper.demo import CATALOG
from foliocaliper.extract import extract, normalize
from foliocaliper.native_api import media, native_extract
from foliocaliper.operations import (
    LEASE_SECONDS,
    decision,
    latest,
    lookup,
    now,
    retry,
    revise,
    risks,
    update_catalog,
    upload,
    worker_step,
)
from foliocaliper.web import build_app
from scripts.fixtures import fixtures

MAKER = {"name": "ana", "role": "operator"}
CHECKER = {"name": "dina", "role": "reviewer"}


@pytest.fixture(scope="session")
def native(tmp_path_factory):
    folder = tmp_path_factory.mktemp("native")
    engine = Path(__file__).resolve().parents[1]
    collection = folder / "inputs"
    fixtures(collection)
    return engine, collection


@pytest.fixture
def desk(tmp_path):
    db = Database(tmp_path / "documents.sqlite")
    db.migrate()
    password = secrets.token_urlsafe(20)
    for actor in (MAKER, CHECKER):
        add_user(db, actor["name"], actor["role"], password)
    with db.connect(write=True) as conn:
        update_catalog(conn, CATALOG)
    return db, password


def put(db, root, name):
    with db.connect(write=True) as conn:
        return upload(conn, MAKER, name, (root / name).read_bytes())


def test_native_pdf_raster_rotation_and_exact_fields(native):
    engine, root = native
    for name in ("invoice.pdf", "invoice-scan.pdf", "rotated-receipt.png", "purchase-order.pdf"):
        pages, previews = native_extract(engine, (root / name).read_bytes(), Path(name).suffix[1:])
        fields, ambiguous = extract(pages)
        assert not ambiguous and len(previews) == 1
        expected = {
            "invoice.pdf": ("invoice", "INV-431", 12960),
            "invoice-scan.pdf": ("invoice", "INV-431", 12960),
            "rotated-receipt.png": ("receipt", "RC-904", 6100),
            "purchase-order.pdf": ("purchase_order", "PO-552", 6100),
        }[name]
        assert tuple(fields[k]["value"] for k in ("kind", "reference", "total")) == expected
        assert all(fields[k]["regions"] for k in ("kind", "reference", "total"))
        if name.startswith("rotated"):
            assert pages[0]["orientation"] != 1


def test_duplicate_correct_and_approve_in_single_transactions(desk, native):
    db, _ = desk
    engine, root = native
    key, created = put(db, root, "bad-total.pdf")
    assert created
    assert put(db, root, "bad-total.pdf") == (key, False)
    assert worker_step(db, engine)
    with db.connect(write=True) as conn:
        assert lookup(conn, key)["status"] == "review"
        previous = latest(conn, key, 1)
        assert any(
            "does not equal" in label for _, label in risks(conn, key, previous["fields"], [])[0]
        )
        with pytest.raises(Conflict):
            decision(conn, CHECKER, key, 1, True, "Cannot approve")
        with pytest.raises(Forbidden):
            decision(conn, MAKER, key, 1, True, "Same actor")
        revise(
            conn,
            MAKER,
            key,
            1,
            {"total": ("129.60", previous["fields"]["total"]["regions"][0])},
            "Read source and recalculate",
        )
        with pytest.raises(Conflict):
            decision(conn, CHECKER, key, 1, True, "Stale revision")
        decision(conn, CHECKER, key, 2, True, "Confirmed independent subtotal and tax")
        assert latest(conn, key, 1)["fields"]["total"]["value"] == 13060
        assert latest(conn, key, 2)["fields"]["total"]["value"] == 12960
        assert lookup(conn, key)["status"] == "approved"
    duplicate, _ = put(db, root, "invoice-scan.pdf")
    assert worker_step(db, engine)
    with db.connect(write=True) as conn:
        latest_record = latest(conn, duplicate, 1)
        checks, _ = risks(conn, duplicate, latest_record["fields"], [])
        assert any("already approved" in reason for _, reason in checks)


def test_order_failure_and_unsupported_inputs(desk, native):
    db, _ = desk
    engine, root = native
    with pytest.raises(Invalid):
        media((root / "invoice.pdf").read_bytes(), "unexpected.jpg")
    with pytest.raises(Invalid):
        media(b"x" * 10_000_001, "over.pdf")
    assert normalize("total", "1,020.70") == 102070
    assert normalize("total", "1,02.70") is None
    assert normalize("date", "2026-02-30") is None
    fail, _ = put(db, root, "damaged.pdf")
    assert worker_step(db, engine)
    with db.connect(write=True) as conn:
        assert lookup(conn, fail)["status"] == "failed"
        assert conn.execute("SELECT length(body) FROM docs WHERE id=?", (fail,)).fetchone()[0] > 0
        retry(conn, MAKER, fail)
    assert worker_step(db, engine)
    mismatch, _ = put(db, root, "wrong-order.pdf")
    assert worker_step(db, engine)
    with db.connect() as conn:
        v = latest(conn, mismatch, 1)
        assert {
            "Purchase-order supplier differs",
            "Invoice subtotal differs from the purchase order",
        } <= {issue for _, issue in risks(conn, mismatch, v["fields"], [])[0]}


def test_abrupt_worker_exit_preserves_document_and_recovers(desk, native):
    db, _ = desk
    engine, root = native
    key, _ = put(db, root, "invoice.pdf")
    result = subprocess.run(
        [
            sys.executable,
            "-c",
            """
import os, sys
from pathlib import Path
from foliocaliper.db import Database
from foliocaliper.operations import worker_step
worker_step(Database(Path(sys.argv[1])),Path(sys.argv[2]),after_read=lambda: os._exit(76))
""",
            str(db.path),
            str(engine),
        ],
        check=False,
    )
    assert result.returncode == 76
    with db.connect() as conn:
        assert lookup(conn, key)["status"] == "processing"
        assert conn.execute("SELECT COUNT(*) FROM versions").fetchone()[0] == 0
    assert worker_step(db, engine, clock=lambda: now() + LEASE_SECONDS + 1)
    with db.connect() as conn:
        assert lookup(conn, key)["status"] == "review"
        assert conn.execute("SELECT COUNT(*) FROM pages").fetchone()[0] == 1


def csrf(client, path):
    return re.search(r'name="csrf" value="([A-Za-z0-9_-]+)"', client.get(path).text)[1]


def test_http_upload_region_and_approved_export(desk, native):
    db, password = desk
    engine, root = native
    app = build_app(db, hosts=("localhost",))
    author, review = app.test_client(), app.test_client()
    assert author.get("/api/approved").status_code == 401
    assert author.get("/", base_url="http://wrong.invalid").status_code == 400
    for client, actor in ((author, MAKER), (review, CHECKER)):
        reply = client.post(
            "/signin",
            data={"name": actor["name"], "password": password, "csrf": csrf(client, "/signin")},
        )
        assert reply.status_code == 303
    payload = (root / "invoice.pdf").read_bytes()
    result = author.post(
        "/upload",
        data={"csrf": csrf(author, "/"), "document": (io.BytesIO(payload), "invoice.pdf")},
    )
    assert result.status_code == 303
    assert worker_step(db, engine)
    url = result.location
    assert author.get(url + "/page/1.png").content_type == "image/png"
    pane = author.get(url + "?region=p1-l2")
    assert b"Selected line" in pane.data
    assert author.get("/api/approved").json == {"documents": []}
    response = review.post(
        url,
        data={
            "action": "approve",
            "revision": "1",
            "note": "Checked source",
            "csrf": csrf(review, url),
        },
    )
    assert response.status_code == 303
    data = author.get("/api/approved").json["documents"][0]
    assert data["fields"]["reference"]["value"] == "INV-431"
    assert json.loads(json.dumps(data))["fields"]["total"]["value"] == 12960


def test_degraded_input_is_retained_with_blocking_review(desk, native):
    db, _ = desk
    engine, root = native
    key, created = put(db, root, "poor-quality.png")
    assert created and worker_step(db, engine)
    with db.connect() as conn:
        assert lookup(conn, key)["status"] == "review"
        revision = latest(conn, key, 1)
        checks, _ = risks(conn, key, revision["fields"], revision["ambiguous"])
        assert any(severity == "block" for severity, _ in checks)


def test_check_engine_before_creating_a_workspace(tmp_path, native, capsys):
    from foliocaliper.cli import main

    engine, _ = native
    state = tmp_path / "unused-workspace"
    assert main(["--state", str(state), "check-engine", str(engine)]) == 0
    assert capsys.readouterr().out.strip().endswith("/scripts/ocr.mjs")
    assert not state.exists()
