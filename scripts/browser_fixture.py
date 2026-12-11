import json
import os
import signal
import threading
from pathlib import Path
from tempfile import TemporaryDirectory

from waitress import create_server

from foliocaliper.accounts import add_user
from foliocaliper.db import Database
from foliocaliper.demo import CATALOG
from foliocaliper.operations import update_catalog, worker_step
from foliocaliper.web import build_app
from scripts.fixtures import fixtures


def stop(_sig, _frame):
    raise KeyboardInterrupt


def fixture():
    signal.signal(signal.SIGTERM, stop)
    engine = Path.cwd()
    with TemporaryDirectory(prefix="foliocaliper-browser-") as root:
        directory = Path(root)
        db = Database(directory / "docs.sqlite")
        db.migrate()
        with db.connect(write=True) as conn:
            update_catalog(conn, CATALOG)
        for person, role in (("ana", "operator"), ("dina", "reviewer")):
            add_user(db, person, role, os.environ["FOLIOCALIPER_TEST_PASSWORD"])
        paths = directory / "fixtures"
        fixtures(paths)
        done = threading.Event()

        def work():
            while not done.is_set():
                if not worker_step(db, engine):
                    done.wait(0.12)

        worker = threading.Thread(target=work, daemon=True)
        worker.start()
        server = create_server(build_app(db), host="127.0.0.1", port=0, threads=3)
        try:
            print(
                json.dumps(
                    {
                        "url": f"http://127.0.0.1:{server.effective_port}",
                        "bad_total": str(paths / "bad-total.pdf"),
                    }
                ),
                flush=True,
            )
            server.run()
        except KeyboardInterrupt:
            pass
        finally:
            done.set()
            worker.join(timeout=51)
            server.close()


if __name__ == "__main__":
    fixture()
