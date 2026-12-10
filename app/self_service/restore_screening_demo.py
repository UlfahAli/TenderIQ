"""Quarantine the two known synthetic National Screening Services uploads."""
import argparse
from contextlib import closing
from hashlib import sha256
import json
import os
from pathlib import Path
import sqlite3
from zipfile import ZipFile

from app.self_service.demo import ORG
from app.self_service.store import audit, initialize, transaction
from app.store import now

OPPORTUNITY = "ocds-h6vhtk-07ca9a"
VERSIONS = {1: {"Buyer Addendum 01.pdf"}, 2: {"Buyer Addendum 01.pdf", "ITT.pdf"}}
ALERTS = ("pack-1-completed", "pack-1-missing", "pack-2-completed", "pack-2-missing")


def restore(db, expected_digests):
    rows = db.execute("""SELECT version,documents,quarantined_at FROM pack_job
                         WHERE org=? AND opportunity=? AND version IN (1,2)""", (ORG, OPPORTUNITY)).fetchall()
    actual = {row["version"]: {doc["filename"]: doc["digest"] for doc in json.loads(row["documents"]).values()}
              for row in rows}
    expected = {version: {name: expected_digests[name] for name in names} for version, names in VERSIONS.items()}
    if actual != expected:
        raise ValueError("Stored versions do not match the two incident document packs. No records changed.")
    at = now()
    packs = db.execute("""UPDATE pack_job SET quarantined_at=? WHERE org=? AND opportunity=?
                          AND version IN (1,2) AND quarantined_at IS NULL""", (at, ORG, OPPORTUNITY)).rowcount
    alerts = db.execute("""UPDATE notification SET superseded_at=? WHERE org=? AND opportunity=?
                           AND release_id IN (?,?,?,?) AND superseded_at IS NULL""",
                        (at, ORG, OPPORTUNITY, *ALERTS)).rowcount
    if packs or alerts:
        audit(db, ORG, "incident-restoration", "synthetic_packs_quarantined", OPPORTUNITY + ":1,2")
    return packs, alerts


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("--backup", required=True, type=Path)
    parser.add_argument("--synthetic-zip", required=True, type=Path)
    args = parser.parse_args()
    database = Path(os.environ["TENDERIQ_SELF_SERVICE_DB"])
    if not database.is_file():
        raise SystemExit("The specified demo database does not exist.")
    with ZipFile(args.synthetic_zip) as handle:
        hashes = {name: sha256(handle.read(name)).hexdigest() for name in VERSIONS[2]}
    fd = os.open(args.backup, os.O_CREAT | os.O_EXCL | os.O_WRONLY, 0o600)
    os.close(fd)
    with closing(sqlite3.connect(database.resolve().as_uri() + "?mode=ro", uri=True)) as source, \
            closing(sqlite3.connect(args.backup)) as backup:
        source.backup(backup)
        if backup.execute("PRAGMA quick_check").fetchone() != ("ok",):
            raise SystemExit("Backup integrity check failed.")
    initialize()
    with transaction(write=True) as db:
        packs, alerts = restore(db, hashes)
    print(f"Quarantined {packs} pack revisions and superseded {alerts} notifications.")


if __name__ == "__main__":
    main()
