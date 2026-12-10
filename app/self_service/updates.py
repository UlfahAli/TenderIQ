"""Keep one current, evidence-specific update per assessment."""
from hashlib import sha256
import json
from uuid import uuid4

from app.store import now


def publish_update(db, org, key, version, message, why, action, evidence=()):
    fingerprint = sha256(json.dumps([message, why, action, evidence], sort_keys=True).encode()).hexdigest()
    current = db.execute("""SELECT fingerprint FROM notification WHERE org=? AND opportunity=?
        AND release_id LIKE 'pack-%' AND superseded_at IS NULL ORDER BY created_at DESC LIMIT 1""",
                         (org, key)).fetchone()
    if current and current["fingerprint"] == fingerprint:
        return False
    at = now()
    db.execute("""UPDATE notification SET superseded_at=? WHERE org=? AND opportunity=?
                  AND release_id LIKE 'pack-%' AND superseded_at IS NULL""", (at, org, key))
    db.execute("""INSERT INTO notification
        (org,opportunity,release_id,message,next_action,created_at,fingerprint)
        VALUES (?,?,?,?,?,?,?)""",
               (org, key, f"pack-{version}-update-{uuid4().hex}", f"{message} {why}", action, at, fingerprint))
    return True
