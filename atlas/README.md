# QA Atlas

Connect a website once (address + login). Atlas finds every API it uses, sorts them by tab, makes read-only tests,
records agent runs and explains every failure in plain words. Standalone: it shares no code with the older QA Testing dashboard.
Design and research: `docs/QA_PLATFORM_RND.md`.

## Run
```
.venv\Scripts\python.exe atlas/server.py        # http://127.0.0.1:8910/
cd atlas && ..\.venv\Scripts\python.exe -m pytest -c pytest.ini -q    # 17 tests against a fake product, no real site touched
```
Needs: Python 3.10+, `playwright` (+ `playwright install chromium`). Nothing else (standard library server).

## Flow
1. **Connect**: name, address, email + password (memory only) or a `.env` prefix (`TENDER` reads `TENDER_ADMIN_EMAIL` / `TENDER_ADMIN_PASSWORD`).
2. **Explore** (`discover.py`): OpenAPI file if the site has one, plus a browser pass that signs in, opens every menu page (navigation only) and records each API call. Result: Tab > Feature > API (`atlas.py`). Move an API to another tab by hand; it is remembered.
3. **Tests** (`testgen.py`): per GET API, up to 7 checks (no-login refused, works signed in, valid JSON, same fields, under 3 s, no leaked secrets, bad paging rejected). IDs `TC-<TAB>-nnn`. APIs that change data are never called.
4. **Explain** (`explain.py`): tester sentence (English + Hinglish), class, who to send it to, ranked causes, where (tab/feature/API), developer facts, copy-ready report.
5. **Watch live**: while a job runs, the "Watch live" button opens a window with the browser picture (Explore, Agent runs) and a feed of every check or API call as it happens. Tick "show the browser window on my screen" to see the real browser instead.
6. **AI agents** (`agents.py`, `agentrun.py`): Atlas does not ask for "a page and a prompt". It finds where an agent can be started:
   chat boxes (also chats that open after "Start a conversation", with the prompts the product itself suggests), file uploads (drawings, BOQ, spec...),
   forms and dialogs ("Look inside forms" clicks buttons such as "New tender" to read them, never submits), agent buttons (Run, Re-run extraction...) and agentic API calls
   (OpenAPI multipart/prompt fields, and POST calls seen during a run). For every entry point it shows each input as **AUTO** (Atlas makes it: prompts, sample pdf/xlsx/docx/csv/txt/json/png)
   or **YOU** (a file type Atlas cannot make, for example dwg). Run it once per prompt, then compare side by side: answer, time, API calls, LLM calls, tokens in/out, models,
   how much the product's own usage numbers moved, a screenshot and rule-based problems (nothing happened, server error, input refused, error on screen, no answer,
   still running, retry loop, secret leaked, slow, very heavy). Needs an explicit tick: it sends real input and may cost money.
   **Staged workflows** (a stage bar such as Inputs → CAD extraction → BOQ reconciliation → ... → Quotation, like an ELV tender): Atlas reads every stage while exploring
   (state, one-line result, files and buttons the stage offers, "worth a human look" lines such as "2 with no price"; nothing is changed). To run one you give a **disposable test page**
   (for example /tenders/123 that is still empty). Atlas puts sample files into the Inputs stage, presses "Continue to ...", waits for each stage, records every stage as one run
   (time, calls, tokens), checks that what the page says it read (for example "N rows") matches what was supplied, and stops at a human gate. It never presses Approve or Sign off,
   and refuses a page whose Inputs are already done.

## Studio chat (start here)
Open the app, press **＋ New project**, and talk to Atlas: give the site address and login, upload the documents (user guide, technical doc, notes: pdf, docx, md, txt, html),
press **Build my test suite**. Atlas explores the site (read-only), the AI reads the documents and writes step-by-step scenarios, and the suite is assembled:
API checks per tab, document-based browser scenarios, an agent chat test and a staged workflow. **Run it, one by one** runs the items in order and stops at the first problem:
it explains the problem in plain words (and for a browser scenario says if it looks like a product bug or a test problem) and waits for Continue / Run again / Skip / Stop.
A scenario that fails only because the test used a wrong label is noted and the run continues. Agent tests and the workflow need your OK in the chat (they cost money / write data).
The right panel shows the browser and every call live. The AI is Claude Code run headless (`claude -p`), so it uses your Claude subscription, no API key. Plan: `docs/ATLAS_STUDIO_PLAN.md`.

## Safety
Read-only except the login POST and an agent run you confirm. Passwords never touch disk. Stored text is redacted. `atlas/data/` is git-ignored.
Deleting a project asks twice. Running an agent and the AI judge need `confirm`.

## Known limits
Only APIs the UI calls are seen (OpenAPI fills the rest). Login must be an email + password form. Paths with ids are tested only when the browser saw an example id.
