"""Start the built frontend and FastAPI against a temporary demo database."""

import os
from pathlib import Path
import signal
from subprocess import Popen, TimeoutExpired
import sys
from tempfile import TemporaryDirectory

import uvicorn

from app.store import initialize


def main():
    root = Path(__file__).resolve().parents[1]
    if not (root / "frontend/dist/index.html").is_file():
        raise SystemExit("Build the frontend with npm --prefix frontend run build first.")

    port = int(os.environ["BID_BROWSER_PORT"])
    # Uvicorn replays the shutdown signal after restoring the previous handler.
    signal.signal(signal.SIGTERM, lambda *_: None)
    with TemporaryDirectory(prefix="tenderiq-browser-") as directory:
        os.environ.pop("BID_DB", None)
        os.environ["BID_DEMO_DB"] = str(Path(directory) / "demo.sqlite3")
        initialize()
        fixture = root / "tests/fixtures/synthetic-tender-expected.json"
        worker = Popen([sys.executable, "-m", "app.analysis.worker", "--fixture", str(fixture)], cwd=root)
        try:
            uvicorn.run("app.main:app", host="127.0.0.1", port=port, workers=1)
        finally:
            worker.terminate()
            try:
                worker.wait(timeout=3)
            except TimeoutExpired:
                worker.kill()
                worker.wait()


if __name__ == "__main__":
    main()
