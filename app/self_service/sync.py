"""Run one public feed import or repeat it on a fixed polling schedule."""
import argparse
import time
from datetime import datetime, timedelta, timezone
from urllib.parse import urlencode

from app.self_service.source import HOST, PACKAGES, SourceError, release_page
from app.self_service.store import ingest, initialize, transaction


def sync_once(page=release_page):
    """Commit cursor advancement and imported notices together. Resume a capped window next cycle."""
    with transaction(write=True) as db:
        db.execute("INSERT OR IGNORE INTO feed_progress (feed) VALUES ('find-a-tender')")
        state = dict(db.execute("SELECT * FROM feed_progress WHERE feed='find-a-tender'").fetchone())
        if not state["window_to"]:
            at = datetime.now(timezone.utc).replace(tzinfo=None, microsecond=0)
            lower = (datetime.fromisoformat(state["completed_to"]) if state["completed_to"]
                     else at - timedelta(days=1)) - timedelta(seconds=1)
            upper = at.isoformat()
            url = f"https://{HOST}{PACKAGES}?" + urlencode({
                "stages": "tender", "limit": 20, "updatedFrom": lower.isoformat(), "updatedTo": upper,
            })
            db.execute("UPDATE feed_progress SET window_to=?,cursor=? WHERE feed='find-a-tender'", (upper, url))
            state.update(window_to=upper, cursor=url)
    fetched = inserted = 0
    for _ in range(5):
        notices, next_cursor = page(state["cursor"])
        if next_cursor == state["cursor"]:
            raise SourceError("Find a Tender cursor did not advance")
        with transaction(write=True) as db:
            current = db.execute("SELECT cursor FROM feed_progress WHERE feed='find-a-tender'").fetchone()
            if current["cursor"] != state["cursor"]:
                break
            fetched += len(notices)
            inserted += sum(ingest(db, notice) for notice in notices)
            if next_cursor:
                db.execute("UPDATE feed_progress SET cursor=? WHERE feed='find-a-tender'", (next_cursor,))
            else:
                db.execute("""UPDATE feed_progress SET completed_to=window_to,window_to=NULL,cursor=NULL
                              WHERE feed='find-a-tender'""")
        if not next_cursor:
            break
        state["cursor"] = next_cursor
    return fetched, inserted


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("--once", action="store_true")
    parser.add_argument("--interval", type=int, default=300)
    args = parser.parse_args()
    initialize()
    while True:
        try:
            fetched, inserted = sync_once()
            print(f"Find a Tender: {fetched} notices fetched, {inserted} new releases", flush=True)
        except SourceError as error:
            if args.once:
                raise SystemExit(str(error)) from None
            print(str(error), flush=True)
        if args.once:
            break
        time.sleep(max(60, args.interval))


if __name__ == "__main__":
    main()
