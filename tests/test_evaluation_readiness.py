from concurrent.futures import ThreadPoolExecutor
from io import BytesIO
from zipfile import ZipFile

from fastapi.testclient import TestClient

from app.self_service.api import app
from app.self_service.live import RESERVE_MICRO_USD
from app.self_service.store import transaction
from app.self_service.worker import claim, process_one
from app.store import token_hash
from tests.fixtures.documents import make_pdf
from tests.fixtures.milestone4_packs import PACKS, write_downloads
from tests.test_self_service import BASE, customer
from tests.test_self_service_packs import DEADLINE, files


def test_pack_downloads_answer_key_and_demo_mode(customer, tmp_path, monkeypatch):
    write_downloads(tmp_path)
    monkeypatch.setenv("TENDERIQ_DEMO_DOWNLOADS", str(tmp_path))
    client, auth = customer
    config = client.get(BASE + "/demo").json()
    assert {pack["filename"] for pack in config["packs"]} == {slug + ".zip" for slug in PACKS}
    assert client.get(BASE + "/demo/downloads/eligible-bid.zip").status_code == 401
    assert client.get(BASE + "/demo/downloads/eligible-bid.zip",
                      headers={"Authorization": "Bearer invalid"}).status_code == 401
    for slug, documents in PACKS.items():
        response = client.get(BASE + "/demo/downloads/" + slug + ".zip", headers=auth)
        assert response.status_code == 200
        assert "attachment" in response.headers["content-disposition"]
        with ZipFile(BytesIO(response.content)) as archive:
            assert set(archive.namelist()) == set(documents)
    answer = client.get(BASE + "/demo/downloads/expected-answers.md", headers=auth)
    assert answer.status_code == 200 and "Addendum 01" in answer.text
    assert client.get(BASE + "/demo/downloads/secrets.env", headers=auth).status_code == 404


def test_no_downloads_outside_demo(tmp_path, monkeypatch):
    monkeypatch.delenv("TENDERIQ_SELF_SERVICE_DEMO", raising=False)
    monkeypatch.setenv("TENDERIQ_SELF_SERVICE_DB", str(tmp_path / "private.sqlite3"))
    monkeypatch.setenv("TENDERIQ_DEMO_DOWNLOADS", str(tmp_path))
    write_downloads(tmp_path)
    with TestClient(app) as client:
        assert client.get(BASE + "/demo").json()["packs"] == []
        with transaction(write=True) as db:
            db.execute("INSERT INTO customers VALUES (?,?,?)", ("private-user", "private-org", token_hash("test-token")))
        assert client.get(BASE + "/demo/downloads/formal-override.zip",
                          headers={"Authorization": "Bearer test-token"}).status_code == 404


def test_concurrent_claims_cannot_overreserve_five_dollars(customer, monkeypatch):
    monkeypatch.setenv("TENDERIQ_AI_BUDGET_USD", "5")
    client, auth = customer
    pdf = make_pdf(DEADLINE)
    for _ in range(16):
        assert client.post(BASE + "/tender-packs", headers=auth, files=files(("ITT.pdf", pdf))).status_code == 202
    with ThreadPoolExecutor(max_workers=8) as pool:
        claims = list(pool.map(lambda _: claim("openai"), range(16)))
    assert sum(item is not None for item in claims) == 15
    with transaction() as db:
        assert db.execute("SELECT SUM(micro_usd) FROM ai_spend").fetchone()[0] == 4_950_000
        assert db.execute("SELECT COUNT(*) FROM pack_job WHERE status='failed' AND error LIKE '%budget%'").fetchone()[0] == 1


def test_unknown_usage_retry_reserves_again_and_known_usage_settles(customer, monkeypatch):
    monkeypatch.setenv("TENDERIQ_AI_BUDGET_USD", "5")
    client, auth = customer
    client.post(BASE + "/tender-packs", headers=auth, files=files(("ITT.pdf", make_pdf(DEADLINE))))
    assert process_one("openai", lambda *_: {"retry": True, "error": "Simulated timeout"})
    with transaction(write=True) as db:
        assert db.execute("SELECT SUM(micro_usd) FROM ai_spend").fetchone()[0] == RESERVE_MICRO_USD
        db.execute("UPDATE pack_job SET available_at=NULL")
    assert process_one("openai", lambda *_: {"error": "Simulated invalid response", "usage": {
        "input_tokens": 1000, "output_tokens": 100, "estimated_cost_micro_usd": 1200}})
    with transaction() as db:
        assert db.execute("SELECT SUM(micro_usd) FROM ai_spend").fetchone()[0] == RESERVE_MICRO_USD + 1200
        assert db.execute("SELECT attempts FROM pack_job").fetchone()[0] == 2
