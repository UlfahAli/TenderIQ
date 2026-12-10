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

## Simulated tender analysis

Use the demo database and synthetic tender only. Start the app as above, then run a separate worker from the repository root with the same database setting:

```bash
python tests/fixtures/documents.py > /tmp/synthetic-tender.pdf
BID_DEMO_DB=data/demo.sqlite3 python -m app.analysis.worker \
  --fixture tests/fixtures/synthetic-tender-expected.json
```

Submit that PDF, assign an analyst, and open **Analysis runs** as the analyst. Select the document and request analysis. The worker matches scripted fixture answers to the selected text. The analyst and assigned approver can inspect drafts, evidence and gaps. New uploads make runs against the earlier pack visibly outdated. A matched excerpt leaves the interpretation unreviewed. The existing manual assessment and release workflow is separate.

| Setting | Default |
| --- | --- |
| Worker processes | Start one. Each worker processes one run at a time. |
| `BID_ANALYSIS_CONCURRENCY` | 1 active lease across workers. Use the same value for every worker. |
| `BID_ANALYSIS_PROVIDER_TIMEOUT` | 60 seconds per attempt. |
| `BID_ANALYSIS_MAX_ATTEMPTS` | 3 attempts total per run. Only transient failures and interrupted attempts retry. |
| `BID_ANALYSIS_JOB_SECONDS` | 900 seconds from queueing, including retries. |
| `BID_ANALYSIS_RETENTION_DAYS` | 30 days after completion. Provisional metadata for development. |

The API creates the analysis tables at startup. The worker claims jobs in SQLite, runs each provider attempt in a time-limited child process, and rejects results written after a lease expires. Restart the worker to recover interrupted jobs. Worker startup and polling advance expired runs. Draft retention records an expiry date. Nothing is automatically deleted.

Coverage measures prepared sources and flagged uncertainties. It cannot establish semantic completeness. The simulation has no token usage or provider charges. Critical and unclassified gaps require analyst investigation and independent verification before an assessment relying on those results can be released.

## Reviewing simulated findings and releasing reports

1. In **Analysis runs**, filter the draft findings and open their citations. Accept a suggestion, correct its wording or evidence, reject it, or record that it needs investigation. The original suggestion and decision history stay available to assigned staff.
2. Investigate coverage gaps, cite supporting passages and propose a resolution. An optional customer-facing note records material uncertainty for the PDF. An assigned approver independently verifies or rejects the current proposal. A claim that a quotation matches says nothing about whether the interpretation is correct.
3. Select accepted or corrected findings and choose **Use reviewed findings in assessment**. Add any manual findings and save. For critical or unclassified gaps, finish independent verification before saving the version for approval.
4. The analyst gives first approval, the independent approver gives second approval, and the relationship manager releases the report. Changing an imported decision, a gap review or the document pack after save requires a new assessment version and fresh approvals. The customer can download the PDF only after release.

SQLite creates `analysis_review_events` at startup. The table keeps append-only finding decisions, gap proposals and independent verdicts. Assessment versions reference the decisions they used. Existing released PDFs and audit records are preserved. Use the same backup procedure as for the profile revision migration. Review history and analysis runs have no automatic deletion.

Analysis-assisted cases retain their run binding on revisions. Manual cases can still use the existing workflow without starting an analysis. Reports retain their existing tier-specific finding filter. Use synthetic documents only. The pilot relies on staff judgment to determine whether a gap is adequately addressed and whether a caveat is needed.

### Decision confirmation and review effort

An analyst can save an API draft without a conclusion. Approval and release require a confirmed conclusion with reasons, source-backed findings, limitations and prioritised next actions. Business eligibility uses a confirmed profile and human-supplied evidence rationale. A confirmed mandatory failure requires a Don't bid conclusion even with a high strategic score. With unknown mandatory compliance, use Check this first.

Startup adds the `review_time` table. Conclusions and evidence links are stored in the existing versioned assessment JSON. Released PDFs are kept as written. An older unreleased assessment without a confirmed conclusion needs a new version and two independent approvals before release.

Use **Review effort** in the analyst or approver workspace to start and stop a timer for a specific activity. Stop before breaks or waiting for another person. The timer measures self-reported elapsed work, so idle time can be included if the timer is left running. Case history records handoffs separately. Timing totals are staff-only.

## Self-service TenderIQ

The self-service app has its own entry point and SQLite database. It does not run the managed-service approval or PDF workflow.

```sh
npm --prefix frontend ci
npm --prefix frontend run build -- --config vite.self-service.config.js
export TENDERIQ_SELF_SERVICE_DB=data/self-service-demo.sqlite3
python -m app.self_service.sync --once
TENDERIQ_SELF_SERVICE_DEMO=1 python -m uvicorn app.self_service.api:app --port 3000
```

Use **Open synthetic demo**, then open **Synthetic Westmere cloud hosting**. Check its evidence, update a licence status under **Company**, and click **Simulate buyer amendment**. **Assistant** shows the deadline change once. The demo uses a labelled synthetic PDF and a deterministic structured extraction adapter. Real notices are preliminary matches. Live model extraction and independent evidence verification are not enabled.

The public feed poller uses Find a Tender OCDS release packages without credentials. Run `python -m app.self_service.sync` with the same database to poll every five minutes. Each poll reads at most two 20-release tender pages. Direct supported documents can be fetched only from the official host, with bounded sizes and no redirects. Third-party portals, comprehensive backfill, OCR and email delivery are outside this slice. Notifications are in-app.

Each file uploaded to an official notice is checked against tender references, the title and contracting authority. An uncertain pack needs customer confirmation. A conflicting pack can only be assessed separately. The published deadline stays visible. A revised date requires an independently matched, cited document with explicit replacement wording. This check establishes a document match, but does not authenticate its issuer.

Run backend tests with `python -m pytest -q`. Run the self-service browser test with `npm --prefix frontend run test:browser -- --config playwright.self-service.config.mjs` from the repository root, or `npx playwright test --config playwright.self-service.config.mjs` from `frontend`. Build the self-service frontend first.

### Milestone 4 uploads and extraction

Use **Add tender pack** on a matched opportunity, or **Upload a tender you found elsewhere** in Discover. Select up to eight PDF, DOCX or XLSX files at once (5 MiB each, 20 MiB per batch). Matching bytes are skipped. A replacement using the same filename creates a new document version. Only extracted text, metadata and hashes are retained by this upload flow. Unreadable files remain visible as coverage issues. A scope-limited extraction does not establish pack completeness or supplier compliance.

Start the separate worker using the same `TENDERIQ_SELF_SERVICE_DB` as the API:

```sh
TENDERIQ_SELF_SERVICE_DEMO=1 python -m app.self_service.worker
python -m app.self_service.sync
python -m tests.fixtures.milestone4_packs /tmp/tenderiq-milestone4
```

The demo worker uses deterministic synthetic extraction. Production live mode is off by default. After approving OpenAI processing terms, the evaluation dataset and total spend, use a dedicated evaluation database with demo mode unset. Inject `TENDERIQ_OPENAI_API_KEY` from a server secret store and set `TENDERIQ_AI_MODE=openai`, `TENDERIQ_AI_APPROVED=1` and `TENDERIQ_AI_BUDGET_USD=5` for the worker only. Use an organisation-side spending limit too. The estimated ledger reserves $0.33 per attempt and retains the reservation when usage is unknown. The pinned GPT-5.4 mini adapter sends prepared tender excerpts with storage disabled. Never enable it for an unapproved dataset.

The poller now persists the completed time window and in-progress cursor. Each cycle processes up to five 20-release pages and resumes the same window after a failed page or restart. It starts with a 24-hour window. API access and public attachment permissions remain separate concerns.

For the initial evaluation compare annotated findings with actual citations and tested outcomes. Record critical-deadline and mandatory-condition recall, unsupported findings, interpreted override accuracy, cost, latency and bid managers' ability to act on the recommendation. Independently review the synthetic answer key before the live run. No full approved public pack is bundled.

### Milestone 4B private demo downloads

Generate demo bundles with `python -m tests.fixtures.milestone4_packs /path/to/demo-downloads --downloads` when deploying. Only the private demo API should receive `TENDERIQ_DEMO_DOWNLOADS=/path/to/demo-downloads`. The six ZIP links and the independently reviewable draft answer key appear under **Synthetic test packs**. Archives contain only tender fixtures. Download the answer key separately. Customers unzip the archives and select the PDFs together. The app does not ingest ZIPs.

### Approval gate for a US$5 live evaluation

1. In the OpenAI API platform, create a dedicated project and project service account for this evaluation. Use a restricted project key with only the Responses endpoint permission required for the worker, and remove unused model permissions where available. Store the key in the deployment secret store. Keep it out of commands that record arguments or history, frontend variables, Git and logs. Use a separate eval database containing only approved inputs and keep demo mode unset on that worker.
2. In the project's Limits settings set a US$5 monthly budget alert with an early threshold, and restrict the allowed model and request rates. OpenAI's project budget is a soft notification threshold. It does not stop billed requests at the threshold. The application ledger is the operational gate, scoped to one persistent evaluation database. Run all evaluation workers against that same ledger and keep the database across restarts.
3. Only after approval, inject `TENDERIQ_OPENAI_API_KEY` into the worker and set `TENDERIQ_AI_MODE=openai`, `TENDERIQ_AI_APPROVED=1`, and `TENDERIQ_AI_BUDGET_USD=5`. Start `python -m app.self_service.worker`. The adapter pins `gpt-5.4-mini-2026-03-17`, calls the Responses API with `store: false`, and sends prepared excerpts without the company profile. Confirm project-specific processing terms, region and retention first. Default API abuse-monitoring logs may retain customer content for up to 30 days. Zero Data Retention is a separate approval and configuration.
4. To stop immediately, terminate every live worker and revoke the service-account key in the project. Remove the credential and approval variables, then restart only in disabled or synthetic mode as appropriate. A request already accepted by the provider can still be processed and billed.
5. Inspect `GET /api/self-service/opportunities/{id}` as the owner. Its `pack.usage` contains the latest attempt's provider, latency, and reported tokens and estimated microdollars when available. In the isolated database, `SELECT COUNT(*), SUM(micro_usd) / 1000000.0 FROM ai_spend;` shows the number of reserved attempts and the ledger total, including unresolved reservations. Reconcile provider billing separately. The ledger uses a SQLite write transaction to reserve $0.33 before each call, including retries. Known usage replaces the reservation with the estimate. Missing usage leaves the full reservation in place.

### Customer workspace

Discover shows matched Find a Tender notices, with the buyer name where supplied by the source. Open a notice or upload a pack to reach its assessment. My Tenders reopens uploaded packs. Assistant shows tender updates and outstanding checks, and Company manages the evidence used in recommendations. The private demo shows fictional examples, test packs and the amendment control under **Demo journey**.

The assessment, upload and review rules are unchanged. Workspace responses also expose buyer names, existing uploaded-pack references and notification titles. The demo example remains available to the seeded demo customer if company matching keywords change.
