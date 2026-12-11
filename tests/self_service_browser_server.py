import os
from pathlib import Path
from tempfile import TemporaryDirectory
from subprocess import Popen
import sys

import uvicorn

from tests.fixtures.milestone4_packs import write_downloads

from app.self_service.source import from_release
from app.self_service.store import ingest, initialize, transaction


if __name__ == "__main__":
    with TemporaryDirectory(prefix="tenderiq-self-service-") as directory:
        os.environ["TENDERIQ_SELF_SERVICE_DB"] = str(Path(directory) / "demo.sqlite3")
        os.environ["TENDERIQ_SELF_SERVICE_DEMO"] = "1"
        os.environ["TENDERIQ_DEMO_DOWNLOADS"] = directory
        write_downloads(Path(directory))
        initialize()
        release = {
            "id": "123456-2026", "ocid": "ocds-browser-test", "date": "2026-12-01T00:00:00Z",
            "buyer": {"name": "Browser Test Council"},
            "tender": {"title": "Cloud service notice", "description": "Browser-test scope for cloud migration.",
                       "status": "active", "tenderPeriod": {"endDate": "2099-01-02T12:00:00Z"},
                       "value": {"amount": 80000, "currency": "GBP"}},
        }
        with transaction(write=True) as db:
            ingest(db, from_release(release, load_documents=False))
        worker = Popen([sys.executable, "-m", "app.self_service.worker"])
        try:
            uvicorn.run("app.self_service.api:app", host="127.0.0.1", port=int(os.environ["TENDERIQ_BROWSER_PORT"]))
        finally:
            worker.terminate()
            worker.wait(timeout=5)
