# Xccelera AI PDLC Suite - Playwright (Python) Framework

## Setup (PowerShell)
```powershell
python -m venv .venv
.\.venv\Scripts\Activate.ps1
pip install -r requirements.txt
playwright install
Copy-Item .env.example .env   # phir .env edit karo
```

## QA Studio (UI dashboard) - demo ke liye
```powershell
.\start_studio.ps1        # browser me http://localhost:8899 khulta hai
```
Browser/mode/scope chuno -> **Run tests** -> live progress, pass/fail, failure par screenshot/video/trace.

### Projects (test any website)
Sidebar -> **Projects** -> enter name + URL -> **Add & generate tests**. QA Studio crawls the site read-only
(GET only, same site, max 15 pages, never logs in or submits) and writes Playwright tests to `generated/<project>/test_auto.py`.
Select the project and press Run. **Regenerate** rewrites the file; you can also edit it by hand.

### Bug reports (for email)
If a run finds issues, a report is prepared automatically (banner + sidebar **Bug reports**). It has reasons in plain
English, screenshots and the command to reproduce. Mail options: open in your mail app, download `.eml`
(double-click = ready draft with screenshots), or one-click **Send now** after you set `SMTP_*` / `MAIL_FROM` in `.env`.
Nothing is ever sent until you press a send button.

## Run (command line)
```powershell
pytest                              # sab tests, headless chromium
pytest -m smoke                     # sirf smoke
pytest -m regression
pytest --headed                     # browser dikhao
pytest --browser firefox            # ya webkit
pytest --browser chromium --browser firefox --browser webkit
```
Reports: `reports/report.html`, logs: `reports/test.log`.
Failure par screenshot, video aur trace `reports/artifacts/` me. Trace dekhne ke liye:
`playwright show-trace reports/artifacts/<test>/trace.zip`

## Important: site ke baare me
Staging site par **login/logout page nahi hai** (seedha dashboard khulta hai). Isliye login,
invalid-login aur logout tests nahi bane. Storage-state fixture (`conftest.py`) ready hai; login
aane par `storage_state_file` me login steps add karo. Empty-field validation ke liye
"Describe the work" box + disabled Send button test kiya gaya hai.
Tests read-only hain: "Send" aur "Reset demo" kabhi click nahi hote.

## Test layout
- `pages/` - page objects (one class per screen) - change a locator in one place.
- `tests/test_api.py` - backend (GET) tests + "screen equals backend" checks. Expectations come from the API, not hard-coded.
- `tests/test_modules.py`, `tests/test_flows.py`, `tests/test_every_control.py`, `tests/test_site_health.py`, `tests/test_studio_ui.py`.
- `docs/COVERAGE.md` - what is covered and what is not (and why).

```powershell
pytest -m smoke                 # about 37 tests, about 25 s
pytest                          # whole suite, one test at a time (about 12 minutes)
pytest --browser firefox -n 4   # other browser (modules / flows / API are verified on it)
```
CI: `.github/workflows/tests.yml` runs smoke on every push and the whole suite on demand (GitHub -> Actions -> Run workflow).
