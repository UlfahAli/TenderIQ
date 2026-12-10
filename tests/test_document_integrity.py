from hashlib import sha256
import json

import pytest

from app.self_service.demo import ORG
from app.self_service.restore_screening_demo import ALERTS, OPPORTUNITY, restore
from app.self_service.source import from_release
from app.self_service.store import ingest, initialize, transaction
from tests.fixtures.documents import make_pdf
from tests.fixtures.milestone4_packs import PACKS
from tests.test_self_service import BASE, customer, official_release
from tests.test_self_service_packs import files, run_synthetic

KEY = "ocds-h6vhtk-07ca9a"
OFFICIAL = "2027-01-05T17:00:00+00:00"
REVISED = "2027-03-17T12:00:00+00:00"
ADDENDUM = f"Buyer addendum 01 replaces the original submission deadline: {REVISED}"
REFERENCE = f"Procurement reference: {KEY}"
MANDATORY = "Mandatory certification: Hold current Cyber Essentials Plus at submission."


@pytest.fixture
def integrity_case(customer):
    client, auth = customer
    published = official_release()
    published["ocid"] = KEY
    published["buyer"] = {"name": "Health Authority", "id": "GB-BUYER-100"}
    published["tender"]["tenderPeriod"]["endDate"] = OFFICIAL
    with transaction(write=True) as db:
        ingest(db, from_release(published, load_documents=False))
    return client, auth, BASE + "/opportunities/" + KEY


def test_original_synthetic_pack_cannot_affect_genuine_tender(integrity_case, tmp_path):
    client, auth, route = integrity_case
    raw = [(name, make_pdf("\n".join(["SYNTHETIC TEST DOCUMENT", *lines])))
           for name, lines in PACKS["formal-override"].items()]
    uploaded = client.post(route + "/pack", headers=auth, files=files(*raw)).json()
    assert uploaded["pack"]["status"] == "identity_mismatch"
    assert client.post(route + "/pack/1/confirm", headers=auth).status_code == 409
    assert not run_synthetic(tmp_path)
    current = client.get(route, headers=auth).json()["assessment"]
    assert current["deadline"] == current["published_deadline"] == OFFICIAL
    assert current["coverage"] == "preliminary" and current["mandatory"] == []
    alerts = client.get(BASE + "/workspace", headers=auth).json()["notifications"]
    assert len(alerts) == 1 and "identity conflict" in alerts[0]["message"]
    separate = client.post(route + "/pack/1/separate", headers=auth).json()
    assert separate["id"] != KEY
    assert client.post(route + "/pack/1/separate", headers=auth).status_code == 404
    assert client.get(route, headers=auth).json()["pack"]["status"] == "identity_separated"
    assert client.patch(route + "/title", headers=auth, json={"title": "Private label"}).status_code == 404
    # Simulate a separation already recorded by the previous release.
    with transaction(write=True) as db:
        db.execute("UPDATE pack_job SET status='identity_mismatch' WHERE org=? AND opportunity=? AND version=1", (ORG, KEY))
    initialize()
    assert client.get(route, headers=auth).json()["pack"]["status"] == "identity_separated"
    assert run_synthetic(tmp_path)
    independent = client.get(BASE + "/opportunities/" + separate["id"], headers=auth).json()["assessment"]
    assert independent["deadline"] == REVISED
    assert client.get(route, headers=auth).json()["assessment"]["deadline"] == OFFICIAL


@pytest.mark.parametrize("unrelated", [
    "Procurement reference: ocds-h6vhtk-00ffff",
    REFERENCE + "\nBuyer identifier: GB-BUYER-999",
])
def test_one_matching_file_cannot_clear_conflicting_file(integrity_case, unrelated):
    client, auth, route = integrity_case
    pack = client.post(route + "/pack", headers=auth, files=files(
        ("matching.pdf", make_pdf(REFERENCE + "\n" + MANDATORY)),
        ("other.pdf", make_pdf(unrelated + "\n" + ADDENDUM)),
    )).json()["pack"]
    assert pack["status"] == "identity_mismatch"
    assert {item["outcome"] for item in pack["identity"]["documents"].values()} == {"matched", "mismatch"}
    assert client.post(route + "/pack/1/confirm", headers=auth).status_code == 409


def test_confirmation_allows_assessment_but_not_addendum_precedence(integrity_case, tmp_path):
    client, auth, route = integrity_case
    pack = client.post(route + "/pack", headers=auth, files=files(("unclear.pdf", make_pdf(ADDENDUM)))).json()["pack"]
    assert pack["status"] == "identity_pending"
    assert not run_synthetic(tmp_path)
    assert client.get(route, headers=auth).json()["assessment"]["deadline"] == OFFICIAL
    assert client.post(route + "/pack/1/confirm", headers=auth).status_code == 202
    assert run_synthetic(tmp_path)
    assessment = client.get(route, headers=auth).json()["assessment"]
    assert assessment["published_deadline"] == OFFICIAL
    assert assessment["deadline"] is None and assessment["verified_revised_deadline"] is None
    assert assessment["deadline_conflict"] and assessment["decision"] == "check_first"


def test_verified_addendum_proceeds_and_keeps_both_dates(integrity_case, tmp_path):
    client, auth, route = integrity_case
    pack = client.post(route + "/pack", headers=auth, files=files(
        ("addendum.pdf", make_pdf(REFERENCE + "\nBuyer identifier: GB-BUYER-100\n" + ADDENDUM)),
    )).json()["pack"]
    assert pack["status"] == "queued" and pack["identity"]["outcome"] == "matched"
    assert run_synthetic(tmp_path)
    result = client.get(route, headers=auth).json()["assessment"]
    assert result["published_deadline"] == OFFICIAL
    assert result["verified_revised_deadline"] == result["deadline"] == REVISED
    assert result["document_deadlines"] == [REVISED]


def test_material_blocker_replaces_update_without_repeating_same_evidence(integrity_case, tmp_path):
    client, auth, route = integrity_case
    assert client.put(BASE + "/company", json={"keywords": ["cloud"], "credentials": {
        "cyber_essentials_plus": {"status": "not_held"},
    }}, headers=auth).status_code == 200
    deadline = f"Submission deadline: {OFFICIAL}"
    first = make_pdf(REFERENCE + "\n" + deadline)
    changed = make_pdf(REFERENCE + "\n" + deadline + "\n" + MANDATORY)
    for raw in (first, changed, make_pdf(REFERENCE + "\n" + deadline + "\n" + MANDATORY)):
        assert client.post(route + "/pack", headers=auth, files=files(("ITT.pdf", raw))).status_code == 202
        assert run_synthetic(tmp_path)
    alerts = client.get(BASE + "/workspace", headers=auth).json()["notifications"]
    assert len(alerts) == 1
    assert "Cyber Essentials Plus" in alerts[0]["message"] and "page:1" in alerts[0]["message"]
    assert client.get(route, headers=auth).json()["assessment"]["decision"] == "dont_bid"
    with transaction() as db:
        assert db.execute("SELECT COUNT(*) FROM notification WHERE opportunity=?", (KEY,)).fetchone()[0] == 2


def test_scoped_restoration_retains_records_and_other_organisations(integrity_case):
    client, auth, route = integrity_case
    raw = {name: make_pdf("\n".join(lines)) for name, lines in PACKS["formal-override"].items()}
    hashes = {name: sha256(data).hexdigest() for name, data in raw.items()}
    with transaction(write=True) as db:
        for org in (ORG, "unrelated-org"):
            for version, names in ((1, ["Buyer Addendum 01.pdf"]), (2, list(raw))):
                docs = {name: {"filename": name, "digest": hashes[name]} for name in names}
                db.execute("""INSERT INTO pack_job (org,opportunity,version,notice_release,documents,status,created_at,result)
                    VALUES (?,?,?,?,?,'completed','test-time','historical result')""",
                           (org, OPPORTUNITY, version, "123456-2026", json.dumps(docs)))
            for alert in ALERTS:
                db.execute("""INSERT INTO notification (org,opportunity,release_id,message,next_action,created_at)
                    VALUES (?,?,?,'historic message','historic action','test-time')""", (org, OPPORTUNITY, alert))
        snapshots = {table: [tuple(row) for row in db.execute(f"SELECT * FROM {table} WHERE org!=?", (ORG,))]
                     for table in ("pack_job", "notification", "company")}
        audit_before = [tuple(row) for row in db.execute("SELECT * FROM self_service_audit")]
        assert restore(db, hashes) == (2, 4)
        assert restore(db, hashes) == (0, 0)
        for table, expected in snapshots.items():
            assert [tuple(row) for row in db.execute(f"SELECT * FROM {table} WHERE org!=?", (ORG,))] == expected
        assert [tuple(row) for row in db.execute("SELECT * FROM self_service_audit")][:len(audit_before)] == audit_before
        assert db.execute("SELECT COUNT(*) FROM pack_job WHERE result='historical result'").fetchone()[0] == 4
    result = client.get(route, headers=auth).json()
    assert result["pack"] is None and result["assessment"]["published_deadline"] == OFFICIAL
    assert client.get(BASE + "/workspace", headers=auth).json()["notifications"] == []
