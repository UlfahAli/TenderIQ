import os
from pathlib import Path
from tempfile import TemporaryDirectory
from subprocess import Popen
import sys

import uvicorn


if __name__ == "__main__":
    with TemporaryDirectory(prefix="tenderiq-self-service-") as directory:
        os.environ["TENDERIQ_SELF_SERVICE_DB"] = str(Path(directory) / "demo.sqlite3")
        os.environ["TENDERIQ_SELF_SERVICE_DEMO"] = "1"
        worker = Popen([sys.executable, "-m", "app.self_service.worker"])
        try:
            uvicorn.run("app.self_service.api:app", host="127.0.0.1", port=int(os.environ["TENDERIQ_BROWSER_PORT"]))
        finally:
            worker.terminate()
            worker.wait(timeout=5)
