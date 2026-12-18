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

## Studio chat (the whole app)
One screen: a **project box** at the top (dropdown + "＋ New project"), tabs **Chat** and **Projects**, the chat in the middle and **Watch live** on the right.
- No project selected: the chat asks for a project name and creates it (it appears in the box). Then it asks for the site address and a test login (password in memory only),
  then for the documents: user guide (the whole system, 1-to-1), and optionally technical, architecture and API documents. More documents = a stronger suite.
- **Build my test suite**: Atlas explores the site (read-only), the AI reads the documents and writes scenarios. Suite = API checks per tab + step-by-step scenarios + agent chat + staged workflow.
- Testing runs one item at a time. Before each item Atlas says what it tests (area, what the document promises, what it will do). It stops at the first problem, explains it and asks Continue / Run again / Skip / Stop.
- Needs from the tester: files are made by Atlas when it can (pdf, xlsx, docx, csv, txt, png, dxf); otherwise it asks you to upload one. At an Approve / Sign-off the tester chooses:
  Atlas presses it, or the tester does it and says Done. Creating test records (named ATLAS-TEST...) needs a one-time yes. Delete / pay / send / publish are never pressed.
- Scope by words: "test the Rules tab", "sirf Upload page test karo", or "test everything"; the Projects tab has a "Test this" button on every item.
- "Is there anything new on the site?": Atlas looks again, lists new/removed pages and APIs, and on yes writes and runs tests for only the new things.
- Projects tab: every project, its documents and its whole suite with the last result of each item. Deleting a project asks twice and removes all its files.
The AI is Claude Code run headless (`claude -p`), so it uses your Claude subscription, no API key. Plan: `docs/ATLAS_STUDIO_PLAN.md`.

## Safety
Read-only except the login POST and an agent run you confirm. Passwords never touch disk. Stored text is redacted. `atlas/data/` is git-ignored.
Deleting a project asks twice. Running an agent and the AI judge need `confirm`.

## Known limits
Only APIs the UI calls are seen (OpenAPI fills the rest). Login must be an email + password form. Paths with ids are tested only when the browser saw an example id.

## Quality, safety and day-to-day tools (Projects tab and chat)

- **Quality dashboard**: one score per project (what passes, what is covered, open bugs), the last runs as bars, unstable tests, and how the score is worked out.
- **Regression impact**: "Is anything new on the site?" also lists pages/APIs that CHANGED and the existing tests that touch them; one button re-tests only those.
- **Replay**: re-run an old run (or one bug) and get a fixed / still failing / newly failing comparison; a bug whose test passes again is marked fixed.
- **Self-healing**: a renamed button or field (typo, extra word) is found by its closest label and reported as "label changed"; it never heals across risk classes (a normal label never becomes delete/approve).
- **Test data**: your own values used as `{{name}}` in scenarios (no passwords), and a clean-up list of what Atlas created (Atlas never deletes).
- **Environments**: add Staging/Production for one project and switch in the sidebar; approvals are asked again per environment and a live-looking site shows a warning.
- **Guardrails**: AI calls per project (`ATLAS_MAX_AI_CALLS`), run time limit (`ATLAS_MAX_RUN_MINUTES`), activity log of who allowed what.
