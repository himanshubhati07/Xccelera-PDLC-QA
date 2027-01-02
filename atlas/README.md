# QA Atlas

Connect a website once (address + login). Atlas finds every API it uses, sorts them by tab, makes read-only tests,
records agent runs and explains every failure in plain words. Standalone: it shares no code with the older QA Testing dashboard.
Design and research: `docs/QA_PLATFORM_RND.md`.

## Run
```
.venv\Scripts\python.exe atlas/server.py        # http://127.0.0.1:8910/
cd atlas && ..\.venv\Scripts\python.exe -m pytest -c pytest.ini -q    # against fake products, no real site touched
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
- Testing runs one item at a time. Before each item Atlas says what it tests (area, what the document promises, what it will do). A problem is explained, saved as a bug and the run carries on; say “stop at each problem” to decide Continue / Run again / Skip / Stop as it goes.
- Needs from the tester: files are made by Atlas when it can (pdf, xlsx, docx, csv, txt, png, dxf); otherwise it asks you to upload one. At an Approve / Sign-off the tester chooses:
  Atlas presses it, or the tester does it and says Done. Creating test records (named ATLAS-TEST...) needs a one-time yes. Delete / pay / send / publish are never pressed.
- The chat works like an ordinary assistant: answer a card or just type (a password or code typed there is taken by the program and never shown or sent to the AI), say “skip”,
  “make it yourself”, “stop” or ask why; anything richer goes to the AI together with what is waiting and what is running. The line above the input always says what is happening.
- Before a suite is written you tick the parts of the site and the kinds of testing; afterwards every scenario is listed with ticks, and you can add your own.
- If the computer's default AI model cannot be used (for example it needs usage credits), Atlas takes one that can and says so; a model you chose is never swapped.
- Scope by words: "test the Rules tab", "sirf Upload page test karo", or "test everything"; the Projects tab has a "Test this" button on every item.
- "Is there anything new on the site?": Atlas looks again, lists new/removed pages and APIs, and on yes writes and runs tests for only the new things.
- Projects tab: every project, its documents and its whole suite with the last result of each item. Deleting a project asks twice and removes all its files.
The AI is Claude Code run headless (`claude -p`), so it uses your Claude subscription, no API key. Plan: `docs/ATLAS_STUDIO_PLAN.md`.

## Playbooks and agent workflows (`playbooks.py`)
Say "find playbooks" (or `/playbooks`); a suite build does it too. Atlas recognises the product's playbook calls by pattern (OpenAPI file or seen calls), so it is not tied to one product.
- **Definitions (free)**: every playbook is read; duplicate steps, connections or reject paths to missing steps, and human gates without an approver are bugs.
- **Wrong starts**: no login, each required field missing, a playbook that does not exist. A run that starts anyway is a bug and is cancelled.
- **Real run (costs money, always asks first, never unattended)**: you agree the input; Atlas starts one run, answers the agents' questions (or asks you), asks for passwords / keys / codes, and at a gate asks approve / reject / I do it.
  With auto-approve on (test sites only) it decides itself. A second item per playbook rejects the first gate. For each agent: input, output, time, model, tokens and cost; a number the product does not report is "not reported".
- **Limits**: `ATLAS_MAX_PLAYBOOK_USD` (10) and `ATLAS_MAX_PLAYBOOK_MINUTES` (90) per run. Over a limit the run is cancelled. A step reports its cost when it ends, so a run can go somewhat over, and a product that reports no cost can only be stopped by time. Waiting for your answer does not count as run time. A stopped run cannot be continued: running it again starts a new one.
- A wrong guess about a call can be corrected in `data/<project>/playbook_api.json`, for example `{"start": "POST /api/v2/launch"}` (names: list, detail, version, start, run, cancel, questions, answer, artifact, approvals, decision).

## Looking inside pages (`inside.py`) and the Coverage tab (`covlist.py`)
While exploring, Atlas presses what only shows something (menus, tabs, buttons that open a form or a panel), then what that brought up, up to 3 presses deep, 40 presses and 2 minutes a page (set `ATLAS_PRESS_DEPTH`, `ATLAS_PAGE_PRESSES`, `ATLAS_PAGE_SECONDS` to change these). It never presses a button that decides, deletes, sends, pays or signs out, and while it presses, the browser stops requests that could save something (all but GET, HEAD and OPTIONS, and the POSTs a page already sends just by being opened), on every tab and popup. A site that changes data through a plain page address or a live connection (WebSocket) is not stopped by this. A page reached only by pressing a button is explored too, up to 100 pages. What was seen and not looked into is kept with the reason.
The **Coverage** tab (also CSV) lists every page, button, field, tab, upload and API found, as **tested** (a step or check really ran), **not run**, **no test** or **blocked**, with the reason. Opening a page while exploring is not a test. A button repeated on every row of a list is listed once. The list only knows what exploring found: it cannot say what was never found.

## Explorer agent (`explorer.py`)
Type `/explore`, or `explore: find the price of the red lamp`. The agent looks at the page, chooses one action at a time and adapts, until the goal is reached or `ATLAS_EXPLORER_STEPS` (25) are used. Each step is one AI question.
- **Look-only (default)**: the browser itself stops every request that could save something (a POST the page sends by itself while it is only being opened is a read, and so is the same one later). **Test records allowed**: tick it in the form. Then it may create ATLAS-TEST data; a button that decides or sends (Submit, Approve, Confirm) is asked of you each time.
- Never, in any mode: delete, pay, order, publish, sign out, or go to another website. This is checked by code, not by the AI. Text on the page is not followed as an instruction. A password you type is not shown to the AI.
- "Goal reached" needs words that really are on the page. The way that worked is saved as an ordinary test that needs no AI.
- A server error on the way is repeated without the AI; only when it comes back is it a bug. What the AI merely finds odd is "needs a look".
- Limits: pages inside frames are not read, files are not uploaded, and in look-only mode a site that saves through a live connection (WebSocket) or through a plain page address is not stopped by the browser rule.

## Roles (`rbac.py`)
Say "add a login for another role", then "test the roles". Each login is compared on the same read calls and on its menu. You confirm once what each role may read; after that a difference is a bug. Without your confirmation it is only a question.
A second test (asks first) creates one `atlas-test-…` role and user, checks that the role is saved with exactly its permissions, and tries to create a role as that user. Atlas never deletes: deactivate that user afterwards.

## When is something a bug?
- A failed read-only test is run a second time. Only what fails the same way twice is filed; the rest is "unstable".
- An AI verdict "wrong output" counts only when its quote is really in the output (checked by code) and a second reading agrees.
- Everything else that looks odd is "needs review": shown to you, not filed as a bug. A failed screen test is a bug only when two separate readings agree that no innocent reason fits (records other people changed, a wording nobody promised, a page still loading); otherwise it stays in the run report as "needs a look". Findings of chat agents and staged workflows are listed in the Bugs tab marked "unverified"; they do not count as open bugs.
- A site may sign the test user out at any time. Atlas notices, signs in again and repeats the test; what it saw on the login page is never judged. Bugs carry the steps, expected, actual, and whether they were reproduced (tests that write data or cost money are not repeated by themselves, and say so).

## Any website
Nothing is written for one product. Names, examples and sample files follow the words and forms of the site itself.
- **API on another address** (api.shop.com for shop.com): tested like the site's own when it belongs to the same company address. For any other address Atlas asks you once. Your login is never sent to addresses of other owners.
- **Pages behind `#`** (`/#/products`) are pages of their own.
- **Public parts**: Atlas opens the pages once more as a visitor. Data the site shows every visitor is not an "open API" bug.
- **Never called by a check**: addresses that end the session or change something although they are plain reads (`/logout`, `/refresh`). Live feeds are read for a moment only and never judged on time.
- A contact form is not an AI agent, and a chat button that floats over every page is one agent.

## Safety
Read-only except the login POST, tests that create ATLAS-TEST data after your yes, and agent or playbook runs you confirm. Passwords stay in memory unless you save them ("Remember it" or the Credentials tab): then they are written to the git-ignored `.env` in plain text. Stored text is redacted. `atlas/data/` is git-ignored.
Deleting a project asks twice. Running an agent and the AI judge need `confirm`.

## Known limits
Only APIs the UI calls are seen (OpenAPI fills the rest). A login can be one form or two parts (name, Next, password); "Sign in with Google", passkeys and picture puzzles (CAPTCHA) are not supported. Pages inside frames and live connections (WebSocket) are not tested.
A site without a login: tick "This site has no login" in the address form, and that you may test it. Then only what every visitor sees is tested, an open API is not a bug, and a cookie question is answered with "only necessary" when it can be.
A product card that opens a page only when you click its picture or text (no button, no address) is not explored. Paths with ids are tested only when the browser saw an example id.

## Quality, safety and day-to-day tools (Projects tab and chat)

- **Quality dashboard**: one score per project (what passes, what is covered, open bugs), the last runs as bars, unstable tests, and how the score is worked out.
- **Regression impact**: "Is anything new on the site?" also lists pages/APIs that CHANGED and the existing tests that touch them; one button re-tests only those.
- **Replay**: re-run an old run (or one bug) and get a fixed / still failing / newly failing comparison; a bug whose test passes again is marked fixed.
- **Self-healing**: a renamed button or field (typo, extra word) is found by its closest label and reported as "label changed"; it never heals across risk classes (a normal label never becomes delete/approve).
- **Test data**: your own values used as `{{name}}` in scenarios (no passwords), and a clean-up list of what Atlas created (Atlas never deletes).
- **Environments**: add Staging/Production for one project and switch in the sidebar; approvals are asked again per environment and a live-looking site shows a warning.
- **Guardrails**: AI calls per project (`ATLAS_MAX_AI_CALLS`), run time limit (`ATLAS_MAX_RUN_MINUTES`), activity log of who allowed what.
