# Xccelera QA Testing - Playwright (Python) framework

One framework and one dashboard to test web products end to end: the PDLC staging site, the Studio platform
(studio.xccelera.ai) and any website you add (tests are generated for it).

## Setup (PowerShell)
```powershell
python -m venv .venv
.\.venv\Scripts\Activate.ps1
pip install -r requirements.txt
playwright install
Copy-Item .env.example .env   # then edit .env (it is git-ignored, never commit it)
```

## QA Testing dashboard
```powershell
.\start_studio.ps1        # opens http://localhost:8899
```
- **Projects:** a project is one website. **Test projects** are named testing efforts inside it (for example
  "Debit card feature"); test cases, runs, summary, bug reports and AI usage can be scoped to one.
- **Add a website:** Projects -> enter a name and URL -> **Add & generate tests**. The site is crawled read-only
  (GET only, same site, never logs in or submits) and Playwright tests are written to `generated/<project>/`.
  **Regenerate** rewrites them; you can also edit them by hand.
- **Run:** pick browser, mode and scope -> **Run tests** -> live progress, pass/fail, and a screenshot, video and trace on failure.
  **Watch live** (top bar) shows the browser while tests run.
- **Prompt runs:** run a real requirement through a product. For PDLC it types the prompt in the browser; for Studio it
  starts a real run through the API, answers the agents' questions and approves the gates for you (opt-in, with a
  confirmation tick), and shows every step, verifier result and bug live.
- **AI usage:** calls, models, tokens and cost per project and per test project (USD for Studio, INR for PDLC, as the sites report them).
- **Bug reports:** a plain-language report is prepared when a run finds issues (mail app, `.eml`, or **Send now** after
  you set `SMTP_*` / `MAIL_FROM` in `.env`). Nothing is sent until you press a send button. Studio test reports in `docs/` can be read there too.

The dashboard has **no login**. Run it only on your own machine, and do not deploy it with real Studio credentials.

## Run (command line)
```powershell
pytest                              # everything, headless chromium
pytest -m smoke                     # quick sanity set (about 37 tests, about 30 s)
pytest -m regression
pytest -m functional                # real-behaviour checks of the Studio platform
pytest --headed                     # show the browser
pytest --browser firefox            # or webkit
pytest --browser chromium --browser firefox --browser webkit
```
Reports: `reports/report.html`, logs: `reports/test.log`. Screenshots, video and traces of failures are in
`reports/artifacts/`. Open a trace with `playwright show-trace reports/artifacts/<test>/trace.zip`.

Studio suite: `TARGET_PROJECT=studio-demo pytest suites/studio-demo --base-url https://studio.xccelera.ai`.
It needs `STUDIO_ADMIN_EMAIL` and `STUDIO_ADMIN_PASSWORD` in `.env`. Tests that write data or use AI are off unless you set
`STUDIO_E2E_WRITE=1` / `STUDIO_E2E_AI=1` (see `.env.example`).

## About the PDLC staging site
The site has **no login or logout page** (the dashboard opens directly), so there are no login, invalid-login or logout tests.
A storage-state fixture is ready in `conftest.py`: when a login is added, put the login steps in `storage_state_file`.
Empty-field validation is covered with the "Describe the work" box and the disabled Send button.
The tests are read-only: "Send", "Reset demo" and other buttons that change data are never clicked, and a safety net
(`guard` fixture) aborts every POST, PUT, PATCH and DELETE.

## Test layout
- `pages/` - page objects (one class per screen); change a locator in one place.
- `tests/test_api.py` - backend (GET) tests and "screen equals backend" checks. Expectations come from the API, not hard-coded values.
- `tests/test_modules.py`, `tests/test_flows.py`, `tests/test_every_control.py`, `tests/test_site_health.py`, `tests/test_studio_ui.py` (the dashboard's own tests).
- `suites/studio-demo/` - the Studio platform: API, UI, the demo document's flows and real-functionality checks. `TEST_CASES.md` lists them.
- `generated/<project>/` - tests generated for added websites (git-ignored, created on each machine).
- `docs/COVERAGE.md` - what is covered and what is not (and why).
- `docs/STUDIO_*.md` - Studio bug reports, the demo-document comparison and the readiness checklist.

Every test carries a test case ID (`tc`), a priority (`p1` to `p3`) and a type marker, so it appears in the dashboard's Test cases tab.
Known product bugs are marked as expected failures with a reason (`KNOWN_SITE_ISSUES` in `tests/test_site_health.py`); when the
product is fixed the test reports XPASS and the entry should be removed.

CI: `.github/workflows/tests.yml` runs smoke on every push and the whole PDLC suite on demand (GitHub -> Actions -> Run workflow).
