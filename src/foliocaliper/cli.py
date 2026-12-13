import argparse
import getpass
import json
import sqlite3
import sys
import time
from pathlib import Path

from waitress import serve

from .accounts import add_user, disable_user
from .contract import ROLES, Invalid
from .db import Database
from .demo import CATALOG
from .native_api import engine_script
from .operations import update_catalog, worker_step
from .web import build_app


def main(argv=None):
    root = argparse.ArgumentParser(prog="foliocaliper")
    root.add_argument("--state", type=Path, default=Path("foliocaliper-state"))
    sub = root.add_subparsers(dest="command", required=True)
    init = sub.add_parser("init")
    init.add_argument("--sample-catalog", action="store_true")
    engine_check = sub.add_parser("check-engine")
    engine_check.add_argument("path", type=Path)
    account = sub.add_parser("user-add")
    account.add_argument("name")
    account.add_argument("role", choices=sorted(ROLES))
    revoke = sub.add_parser("user-disable")
    revoke.add_argument("name")
    catalog = sub.add_parser("catalog-import")
    catalog.add_argument("file", type=Path)
    worker = sub.add_parser("worker")
    worker.add_argument("--once", action="store_true")
    worker.add_argument("--engine", type=Path)
    service = sub.add_parser("serve")
    service.add_argument("--port", type=int, default=8041)
    args = root.parse_args(argv)
    state = args.state.resolve()
    db = Database(state / "documents.sqlite")
    engine = state / "ocr"
    try:
        if args.command == "init":
            state.mkdir(mode=0o700, parents=True, exist_ok=True)
            db.migrate()
            if args.sample_catalog:
                with db.connect(write=True) as conn:
                    update_catalog(conn, CATALOG)
        elif args.command == "check-engine":
            print(engine_script(args.path)[0])
        elif not db.path.is_file():
            raise Invalid("initialize the workspace first")
        elif args.command == "user-add":
            if not sys.stdin.isatty():
                raise Invalid("create accounts in an interactive terminal")
            password = getpass.getpass("New password: ")
            if password != getpass.getpass("Confirm password: "):
                raise Invalid("passwords differ")
            add_user(db, args.name, args.role, password)
        elif args.command == "user-disable":
            disable_user(db, args.name)
        elif args.command == "catalog-import":
            with args.file.open("rb") as stream:
                data = stream.read(180_001)
            if len(data) > 180_000:
                raise Invalid("catalog exceeds its byte limit")
            with db.connect(write=True) as conn:
                update_catalog(conn, json.loads(data))
        elif args.command == "worker":
            runtime = args.engine.resolve() if args.engine else engine
            engine_script(runtime)
            while True:
                worked = worker_step(db, runtime)
                if args.once:
                    break
                if not worked:
                    time.sleep(0.5)
        elif args.command == "serve":
            if not 1024 <= args.port <= 65535:
                raise Invalid("use a port between 1024 and 65535")
            serve(
                build_app(db),
                host="127.0.0.1",
                port=args.port,
                threads=3,
                connection_limit=40,
                max_request_body_size=10_008_192,
                max_request_header_size=16_384,
                channel_timeout=30,
            )
        return 0
    except (ValueError, KeyError, OSError, sqlite3.Error) as exc:
        print(str(exc), file=sys.stderr)
        return 1
    except KeyboardInterrupt:
        return 130


if __name__ == "__main__":
    raise SystemExit(main())
