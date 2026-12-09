"""Start the built frontend and FastAPI against a temporary demo database."""

import os
from pathlib import Path
import signal
from tempfile import TemporaryDirectory

import uvicorn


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
        uvicorn.run("app.main:app", host="127.0.0.1", port=port, workers=1)


if __name__ == "__main__":
    main()
