import hmac
import io
import json
import secrets
import threading
import time
from datetime import UTC, datetime

from flask import Flask, abort, g, jsonify, redirect, render_template, request, send_file, url_for
from werkzeug.exceptions import HTTPException, SecurityError

from . import accounts
from . import operations as ops
from .contract import FIELDS, LABELS, MAX_BYTES, Conflict, Forbidden, Invalid
from .extract import lines_of

LOGIN = "foliocaliper_login"
STATES = ("pending", "processing", "review", "failed", "approved", "rejected")


def build_app(db, *, hosts=("127.0.0.1",)):
    app = Flask(__name__)
    app.config.update(
        TRUSTED_HOSTS=list(hosts),
        MAX_CONTENT_LENGTH=MAX_BYTES + 8192,
        MAX_FORM_MEMORY_SIZE=64_000,
        MAX_FORM_PARTS=12,
    )
    guard = threading.Lock()
    recent_logins = []

    @app.template_filter()
    def time_label(value):
        return datetime.fromtimestamp(value, UTC).strftime("%b %d, %H:%M UTC")

    @app.template_filter()
    def value_label(value, name):
        return (
            f"{value // 100}.{value % 100:02d}"
            if value is not None and name in ("subtotal", "tax", "total")
            else value
        )

    def match(value, expected):
        return value.isascii() and expected.isascii() and hmac.compare_digest(value, expected)

    def number(value, fallback=0):
        if value is None:
            return fallback
        if not value.isascii() or not value.isdecimal() or len(value) > 7:
            raise Invalid("revision or page index is invalid")
        return int(value)

    def authorized(conn):
        actor = accounts.principal(conn, request.cookies.get(accounts.COOKIE, ""))
        if actor is None or actor["csrf"] != g.user["csrf"]:
            abort(403, "Your session changed. Sign in again.")
        return actor

    @app.before_request
    def security():
        if request.endpoint in (None, "sign_in", "static"):
            return
        with db.connect() as conn:
            g.user = accounts.principal(conn, request.cookies.get(accounts.COOKIE, ""))
        if g.user is None:
            if request.path.startswith("/api/"):
                abort(401, "Authentication is required for the integration endpoint.")
            return redirect(url_for("sign_in"), code=303)
        if request.method == "POST" and not match(request.form.get("csrf", ""), g.user["csrf"]):
            abort(403, "Refresh the page before submitting the form.")

    @app.after_request
    def headers(response):
        response.headers["Cache-Control"] = "no-store"
        response.headers["X-Content-Type-Options"] = "nosniff"
        response.headers["Referrer-Policy"] = "no-referrer"
        response.headers["X-Frame-Options"] = "DENY"
        response.headers["Content-Security-Policy"] = (
            "default-src 'none'; style-src 'self'; img-src 'self'; form-action 'self'; "
            "base-uri 'none'; frame-ancestors 'none'"
        )
        return response

    @app.errorhandler(SecurityError)
    def host_error(_):
        return app.response_class("Invalid workspace host.\n", status=400, mimetype="text/plain")

    @app.errorhandler(HTTPException)
    def http_error(error):
        return render_template("error.html", title=error.name, detail=error.description), error.code

    @app.errorhandler(Invalid)
    @app.errorhandler(Forbidden)
    @app.errorhandler(Conflict)
    def domain_error(error):
        status = (
            403 if isinstance(error, Forbidden) else 409 if isinstance(error, Conflict) else 400
        )
        return render_template(
            "error.html", title="Document operation unavailable", detail=str(error)
        ), status

    @app.errorhandler(KeyError)
    def missing(_):
        return render_template(
            "error.html",
            title="Document record unavailable",
            detail="Select an existing document or revision.",
        ), 404

    @app.route("/signin", methods=["GET", "POST"])
    def sign_in():
        if request.method == "GET":
            token = secrets.token_urlsafe(32)
            response = app.make_response(
                render_template("signin.html", title="Sign in", token=token)
            )
            response.set_cookie(LOGIN, token, max_age=600, httponly=True, samesite="Strict")
            return response
        token = request.cookies.get(LOGIN, "")
        if len(token) != 43 or not match(request.form.get("csrf", ""), token):
            abort(403, "Reload the sign-in form.")
        at = time.monotonic()
        with guard:
            recent_logins[:] = [entry for entry in recent_logins if at - entry < 60]
            if len(recent_logins) >= 30:
                abort(429, "Try again in a minute.")
            recent_logins.append(at)
        session = accounts.login(db, request.form.get("name", ""), request.form.get("password", ""))
        if not session:
            return render_template(
                "signin.html",
                title="Sign in",
                token=token,
                error="Sign-in details were not accepted.",
            ), 401
        previous = request.cookies.get(accounts.COOKIE, "")
        if len(previous) == 43 and previous.isascii():
            with db.connect(write=True) as conn:
                conn.execute(
                    "DELETE FROM sessions WHERE digest=?", (accounts.token_hash(previous),)
                )
        response = redirect(url_for("queue"), code=303)
        response.set_cookie(
            accounts.COOKIE, session, max_age=28800, httponly=True, samesite="Strict"
        )
        response.delete_cookie(LOGIN, samesite="Strict")
        return response

    @app.post("/signout")
    def sign_out():
        with db.connect(write=True) as conn:
            conn.execute(
                "DELETE FROM sessions WHERE digest=?",
                (accounts.token_hash(request.cookies[accounts.COOKIE]),),
            )
        response = redirect(url_for("sign_in"), code=303)
        response.delete_cookie(accounts.COOKIE, samesite="Strict")
        return response

    @app.get("/")
    def queue():
        state = request.args.get("status", "")
        if state and state not in STATES:
            abort(400, "Unknown queue state.")
        with db.connect() as conn:
            rows = conn.execute(
                """SELECT id,filename,status,head,uploader,updated FROM docs
                WHERE (?='' OR status=?) ORDER BY updated DESC,rowid DESC LIMIT 160""",
                (state, state),
            ).fetchall()
            counters = {
                row["status"]: row["n"]
                for row in conn.execute("SELECT status,COUNT(*) AS n FROM docs GROUP BY status")
            }
        return render_template(
            "queue.html",
            title="Document desk",
            rows=rows,
            counters=counters,
            state=state,
            states=STATES,
            may_upload=g.user["role"] in ops.WRITE,
        )

    @app.post("/upload")
    def upload():
        ops.require(g.user, ops.WRITE)
        file = request.files.get("document")
        if file is None or not file.filename:
            abort(400, "Select a document.")
        data = file.stream.read(MAX_BYTES + 1)
        with db.connect(write=True) as conn:
            key, created = ops.upload(conn, authorized(conn), file.filename, data)
        return redirect(
            url_for("document", key=key, duplicate="yes" if not created else None), code=303
        )

    @app.get("/d/<key>")
    def document(key):
        with db.connect() as conn:
            current = ops.lookup(conn, key)
            revision = number(request.args.get("revision"), current["head"])
            record = ops.latest(conn, key, revision) if revision else None
            pages = ops.geometry(conn, key)
            regions = lines_of(pages)
            selected = request.args.get("region")
            active = next((row for row in regions if row["id"] == selected), None)
            page = active["page"] if active else number(request.args.get("page"), 1)
            if pages and not 1 <= page <= len(pages):
                abort(404)
            checks, supplier = (
                ops.risks(conn, key, record["fields"], record["ambiguous"])
                if record
                else ([], None)
            )
            events = conn.execute(
                "SELECT kind,actor,at,details FROM events WHERE doc=? ORDER BY seq DESC LIMIT 60",
                (key,),
            ).fetchall()
            versions = conn.execute(
                "SELECT revision,author,created FROM versions WHERE doc=? ORDER BY revision DESC",
                (key,),
            ).fetchall()
        editable = bool(record and revision == current["head"] and current["status"] == "review")
        return render_template(
            "document.html",
            title=current["filename"],
            doc=current,
            record=record,
            pages=pages,
            active=active,
            page=page,
            version=revision,
            checks=checks,
            supplier=supplier,
            events=events,
            versions=versions,
            fields=FIELDS,
            labels=LABELS,
            regions=regions,
            can_edit=editable and g.user["role"] in ops.WRITE,
            can_review=editable
            and g.user["role"] in ops.REVIEW
            and g.user["name"] not in (current["uploader"], record["author"]),
            can_retry=current["status"] == "failed" and g.user["role"] in ops.WRITE,
        )

    @app.post("/d/<key>")
    def intervene(key):
        form = request.form
        action = form.get("action")
        with db.connect(write=True) as conn:
            actor = authorized(conn)
            if action == "retry":
                ops.retry(conn, actor, key)
            elif action == "correct":
                ops.revise(
                    conn,
                    actor,
                    key,
                    number(form.get("revision")),
                    {form.get("field"): (form.get("value", ""), form.get("region", ""))},
                    form.get("note", ""),
                )
            elif action in ("approve", "reject"):
                ops.decision(
                    conn,
                    actor,
                    key,
                    number(form.get("revision")),
                    action == "approve",
                    form.get("note", ""),
                )
            else:
                abort(400, "Unknown review action.")
        return redirect(url_for("document", key=key), code=303)

    @app.get("/d/<key>/page/<int:num>.png")
    def preview(key, num):
        if num < 1 or num > 6:
            abort(404)
        with db.connect() as conn:
            row = conn.execute(
                "SELECT png FROM pages WHERE doc=? AND number=?", (key, num)
            ).fetchone()
        if row is None:
            abort(404)
        return send_file(io.BytesIO(row["png"]), mimetype="image/png")

    @app.get("/d/<key>/region/<region>.css")
    def highlight(key, region):
        with db.connect() as conn:
            lines = lines_of(ops.geometry(conn, key))
        row = next((line for line in lines if line["id"] == region), None)
        if not row:
            abort(404)
        coords = {key: row[key] * 100 for key in ("x", "y", "width", "height")}
        css = (
            ".region{{left:{x:.5f}%;top:{y:.5f}%;width:{width:.5f}%;height:{height:.5f}%}}".format(
                **coords
            )
        )
        return app.response_class(css, mimetype="text/css")

    @app.get("/api/approved")
    def approved():
        with db.connect() as conn:
            rows = conn.execute("""SELECT d.id,d.sha,d.head,a.supplier,v.fields FROM docs d
                JOIN accepted a ON a.doc=d.id JOIN versions v ON v.doc=d.id AND v.revision=d.head
                WHERE d.status='approved' ORDER BY d.id""").fetchall()
        return jsonify(
            documents=[dict(row) | {"fields": json.loads(row["fields"])} for row in rows]
        )

    return app
