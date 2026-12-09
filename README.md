# TenderIQ / BidGenuis

TenderIQ is the web interface for BidGenuis, a human-led tender assessment MVP. The React and Vite frontend uses a Python FastAPI backend with SQLite.

## Current scope

- **Implemented:** case creation and assignment, company profile confirmation, PDF/DOCX/XLSX text ingestion, case messaging, analyst-entered findings, and approved PDF release after two independent reviews.
- **Partially implemented:** the API checks excerpts against extracted text and can calculate eligibility and strategic scores from analyst inputs. Assessment completeness, company evidence verification and the scoring rubric still require human judgment. Extraction has limited layout support.
- **Planned:** automated AI analysis, OCR, production authentication, retention automation, and cost and performance tracking.

## Run locally

Requires Python 3.12+ and Node.js 22+. From the repository root:

```bash
python -m venv .venv
source .venv/bin/activate
python -m pip install -r requirements.txt
npm --prefix frontend ci
npm --prefix frontend run build
BID_DEMO_DB=data/demo.sqlite3 python -m uvicorn app.main:app --host 127.0.0.1 --port 3000
```

Open [TenderIQ](http://127.0.0.1:3000/) and select **Open demo workspace**. Use public tender files and synthetic company data. Demo mode lets anyone who can reach the service switch roles, so run it locally or in a private preview.

1. As **Customer**, create a case, upload a tender pack and submit it.
2. As **Administrator**, assign the relationship manager, analyst and approver in **Assignment & audit**.
3. As **Analyst**, start analysis, enter findings and citations in **Assessment**, and approve first review.
4. As **Approver**, independently approve the same version or return it for correction.
5. As **Relationship manager**, release the approved report. The customer can download it from the case’s **Reports** tab.

## Configuration and API

Set `BID_DB` for normal mode, or use the default `data/bidgenuis.sqlite3`. Run without `BID_DEMO_DB` and provision each account with `python -m app.provision ID "Display Name" ORG ROLE`. Supported roles are `customer`, `relationship_manager`, `analyst`, `approver` and `administrator`. Enter the issued bearer token at `/auth` and keep it out of the repository.

For frontend development, run `npm --prefix frontend run dev` alongside FastAPI. Vite proxies API calls to port 3000 by default. Set `BID_API_PROXY` to change that target. If hosting the frontend separately, set `VITE_API_BASE_URL` and add the frontend origin to `BID_CORS_ORIGINS` on the backend.

The API prefix is `/api/v1`. See [Swagger UI](http://127.0.0.1:3000/docs) or the checked-in [OpenAPI contract](openapi.json). FastAPI serves the production frontend when `frontend/dist/` exists at startup.

## Regression tests

From the repository root, activate the Python environment used for the application. Then run:

```bash
python -m pip install -r requirements.txt -r requirements-test.txt
python -m pytest -q
npm --prefix frontend ci
npm --prefix frontend run build
npm --prefix frontend exec -- playwright install chromium
npm --prefix frontend run test:browser
```

The API tests use temporary SQLite databases and synthetic accounts. Playwright starts a separate demo server on localhost port 3187 with its own temporary database. Set `BID_BROWSER_PORT` if that port is in use. If Chromium is already installed, set `PLAYWRIGHT_CHROMIUM_EXECUTABLE` to its path and skip the browser download. Keep the activated Python environment on `PATH` for the browser run.

`tests/fixtures/synthetic-tender.txt` and its expected-answer JSON are fictional UK procurement material requiring human review. The answers cite sections of the fixture, and the tests check that the excerpts match those sections.

## Company profile revisions

Changing any of the six confirmed company profile fields creates a new revision. Confirming the same information keeps the existing revision. Business assessments record the revision used, and SQLite retains one copy of the six fields per assessed revision. First approval, second approval and release return HTTP 409 if the profile has changed. The analyst can save a new assessment against the current profile and obtain two fresh approvals. Previously released PDFs and audit history remain available.

For an existing SQLite database, stop the application, take a consistent backup and restart using the same database path with the updated code. Startup adds and backfills the profile version column and creates the assessed profile table. No manual SQL is required. Unreleased legacy Business assessments with a profile dependency must be reassessed because their original profile contents were not retained. Profile snapshots follow the retention policy for the assessments they support. The app does not yet automate deletion.

## AI analysis foundation

Stage 1 prepares bounded, versioned tender sources, accepts structured draft findings from a scripted fake provider, and checks citations against the prepared text. A matched excerpt leaves the interpretation unreviewed. Coverage describes which extracted text was prepared, with explicit gaps for extraction warnings and omitted locations. Run the focused synthetic checks with `python -m pytest -q tests/test_analysis.py`.

The analysis contract is internal and disconnected from assessments and release. Future integration must preserve coverage gaps and block release when a critical gap remains unresolved. Independent model verification, analyst intake and live providers are later stages.
