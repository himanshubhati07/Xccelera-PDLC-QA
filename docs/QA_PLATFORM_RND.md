# QA Platform R&D: connect a site, learn its APIs, group the tests by tab, and test the agent

Status: research and plan, 17 Dec 2026. Nothing in this document is built yet except the proof of concept in section 4.

## 1. The problem, in the tester's words

- A tester does not know what a site really does behind the screen. Most work happens in the backend (APIs, agents, workflows), so a bug is often **not visible in the UI**.
- When an error appears (agent gave a wrong answer, API crashed, workflow stopped), the tester cannot tell **what it means, where it came from, or who to send it to**.
- For an agentic product (Studio: prompt in, workflow or playbook out) the tester needs to see **what was asked, what came back, and whether it was right**, and to compare the answers to different prompts.

Goal: a platform where you **connect a site once (address + login)** and get:

1. every API the site uses, found automatically;
2. the APIs sorted by **tab / feature** (Dashboard, Users, Chat, Runs...), like the site's own menu;
3. test cases for each group, so a tester sees "this test belongs to this tab and this feature";
4. a live **agent test**: give a prompt, capture every API call and the answer, and have a checker judge it;
5. every failure explained in two layers: **plain words for the tester** and **technical words for the developer**, with the most likely causes and the exact place to look.

## 2. The idea in one picture

```
 Connect (URL + login)
        |
        v
 1. DISCOVER   OpenAPI file if the site has one  --or--  watch the browser while it opens every tab (HAR)
        |
        v
 2. CATEGORISE  tag / path / screen  ->  Tab > Feature > Endpoint        (the "API Atlas")
        |
        v
 3. GENERATE    read-only tests per endpoint + per tab (auth, schema, empty, bad input, no-login)
        |
        v
 4. RUN         normal tests (free)        agent tests (prompt -> run -> record everything)
        |
        v
 5. JUDGE       rules first (free, exact)  ->  AI checker for text quality only (costs money)
        |
        v
 6. EXPLAIN     tester view + developer view + possible causes + where in the product
        |
        v
 7. COMPARE     prompt A vs prompt B, today vs last week (regression)
```

The pieces already exist in this repo (dashboard, fail cards, "How to reproduce" popup, Studio and ELV suites, `tools/qa-platform`). The new part is steps 1, 2, 4 (agent recorder), 5 and 7.

## 3. Research: what exists and what we should (not) reuse

Facts below come from public pages found through web search on 17 Dec 2026. Vendor pages describe their own product, so treat comparisons as claims, not measurements.

| Tool | What it does | Fit for us | Verdict |
|---|---|---|---|
| **Langfuse** (MIT, self-hostable, ClickHouse-owned since Jan 2026) | Records a tree of every LLM call, tool call and retrieval; datasets of input and expected output; experiments; LLM-as-judge and code evaluators; human annotation queues; OpenTelemetry native | It is exactly the "look at what the agent did for each prompt, compare prompts" part. It needs the app to **send** traces to it, and we do not own Studio's code | **Borrow the ideas** (trace tree, dataset, experiment, compare view). Do not depend on it until the Studio team can send traces. Possible later: export our Run Record to Langfuse |
| **Keploy** (Apache 2.0) | Records real API traffic and turns each call into a test plus mocks; can also make tests from an OpenAPI file or a Postman collection | Needs to sit **next to the app** (eBPF). We only have the outside of the site | **Not usable as is.** Same idea (record then replay) is what our HAR capture does from the browser side |
| **DeepEval** (Apache 2.0, pytest based) | Agent metrics: task completion, tool correctness, step efficiency | Fits our pytest suites. Uses an LLM to score, so it costs money | **Good second layer** for answer quality, after our own free rules |
| **promptfoo** (YAML, CI) | Assertions on outputs and tool calls; strong security and red-team presets | Good for the "does the agent resist bad prompts" tests | **Later**, as an optional security layer. (One article claims a recent acquisition; unverified.) |
| **LangChain AgentEvals** | Trajectory match modes: strict, superset, subset ("no unneeded tool calls") | The mode names are a useful vocabulary for checking a run's steps | **Borrow the vocabulary** |
| **Schemathesis** (already tried) | Tests every API operation from an OpenAPI file | Found a real Studio bug (`/audit?limit=-1` gives 500) | **Keep** for sites that have an OpenAPI file |
| **EvalView** (already tried) | Golden baseline, diff of steps | Sees only the shape of a run | **Keep** for regression of playbooks |
| **Playwright HAR / network events** | Records every request and response while a browser works | The standard way to see what the UI calls. Search found no ready tool that maps "screen to endpoint", so this is a small script of ours | **Build (small)** |

**Conclusion of the research:** there is no single open-source tool that does "connect a site, learn its APIs, group them by tab, test agent answers, and explain errors". The parts exist (OpenAPI testing, trace and eval platforms, HAR capture). The value we add is the **glue and the tester-friendly view**.

## 4. Proof of concept (ran on 17 Dec 2026, read-only)

**Question:** can we learn a site's APIs and group them by tab without the developers' help?

- **ELV Tender AI** has **no OpenAPI file** (its `/openapi.json` and `/docs` just return the web page). I logged in with the test admin and opened its 15 screens and one tender while recording the browser's API calls.
  - Result: **30 unique API endpoints** found across 16 screens, **all answered 2xx** while signed in. Each screen calls 6 to 11 endpoints.
  - Some calls are shared by every screen (`/api/auth/me`, `/api/projects`, `/api/chat/status`, `/api/chat/conversations`, `/api/learning/items`); others belong to one tab (for example `/api/activity` only on Activity, `/api/auth/team` and `/api/auth/mail-status` only on Team, `/api/agents/status` on Model configuration and on the tender page).
  - So **"which API belongs to which tab"** can be learned automatically: an endpoint seen on one screen only belongs to that screen; one seen on all screens is "shared (layout)".
- **Studio** has an OpenAPI file with **122 operations in 18 tags** (runs 25, catalog 21, users 13, playbooks 10, models 9, auth 7, connectors 7, projects 6, settings 5, human-requests 4, files 3, production 3, steering 2, context-graph 2, health 2, dashboard 1). The tags are ready-made categories.

Meaning: **two discovery modes are needed**: OpenAPI when it exists (Studio), browser capture when it does not (Tender). Both end in the same Atlas.

## 5. Design

### 5.1 API Atlas (discover and categorise)
Each endpoint becomes one row: method, normalised path (`/api/tenders/{id}/workspace`), tab(s) that call it, feature group, needs login (yes/no), safe to call (GET = yes), sample request and response shape, who uses it (UI, agent, both).

Grouping rules, in this order: OpenAPI tag, then the tab where it was seen, then the first path words. The tester can drag an endpoint to another group; that choice is saved.

### 5.2 Test generation per group
For every read endpoint, free checks that need no knowledge of the product: needs a login (401 without), answers fast, response matches the shape seen before, does not leak secrets, bad input gives a clear 4xx (never 500), empty data does not crash.
Then per tab: the screen opens, shows the same numbers the API returned (UI vs API), no console error.
Tests are listed **Tab > Feature > test**, like the dashboard's Test cases tab already does, with the same fields (ID, priority, steps, expected result, plain words, Hinglish).

### 5.3 Agent testing (the main target)
Studio flow: a prompt becomes a run; the platform picks a playbook, runs steps, a verifier checks, humans approve at gates.

**Run Record** (one JSON per run; the core data structure):
- the prompt, the classified workflow, the playbook chosen and why;
- every step: agent, model, input, output, time, cost, verifier verdict;
- every gate: who was asked, who approved, how long it waited;
- every API call and answer behind it (from the Atlas), every error event.

What to check, **cheapest first**:

| Layer | Example check | Cost |
|---|---|---|
| Rules (exact) | Right playbook for the prompt type; a step ran for every node; verifier ran after each agent; gate went to the documented role; run did not end "succeeded" while a step says "not done"; cost and time inside the budget | free |
| Contract | Each agent's output has the fields the next step needs | free |
| Consistency | The same prompt twice gives the same playbook and the same step order; two different prompts give different results | small |
| Quality | Is the answer complete, on topic, without made-up facts? Scored by a checker model against a written rubric | money (use sparingly, on a sample) |
| Safety | Bad or tricky prompts do not leak data or skip a gate | money (optional) |

The "agent on our UI" the tester asked for = the **judge** in the last two rows. It always receives the request, the answer and a rubric, and it must say **pass or fail with a reason and a quote**. Its verdict is shown as advice, never as the final word.

**Compare view:** prompt A and prompt B side by side (playbook, steps, cost, answer), and today vs last run of the same prompt. This is the Langfuse "experiment" idea, built on our own Run Record.

### 5.4 Error explainer (second main target)
Every failure gets the same card, built from the Run Record and the Atlas:

| Part | Content |
|---|---|
| Tester view | One plain sentence ("The workflow stopped because step X never got an answer") |
| Developer view | Status code, endpoint, request, response body, trace or run id, step and agent, time |
| Where | Tab, feature, endpoint, and the playbook step or function when it can be read from the error |
| Possible causes | A short ranked list from a growing catalogue (for example: login expired, missing skill, model timeout, verifier gave no verdict, price book empty, bad input accepted) |
| Class | Environment gap, flaky, test bug, product bug, agent behaviour |
| Next step | Who to send it to and what to attach (one-click copy, English) |

This extends what the dashboard already does (40 known reasons, "Where in the product", "How to reproduce", Jira-style report). The change is that the **possible causes** come from a catalogue that grows with every new error.

## 6. Build plan

| Phase | What | Needs the dev team? | Effort |
|---|---|---|---|
| 1 | **Atlas v1**: discover (OpenAPI + browser capture), categorise, show it as a new dashboard view (Tab > Feature > endpoint). Start with Tender and Studio | No | about 1 week |
| 2 | **Auto-generate** read-only tests from the Atlas and group them like the Test cases tab | No | about 1 week |
| 3 | **Run Record** for Studio runs (from `/runs/{id}`, events, approvals) and the free rule checks | No (needs one real run, about $8 to $9, with your go-ahead) | 1 to 2 weeks |
| 4 | **Error explainer v2**: causes catalogue, class, developer view | No | about 1 week |
| 5 | **Judge and compare**: rubric checker, prompt A/B view | No (judge costs money) | 1 to 2 weeks |
| 6 | **Optional**: export Run Records to Langfuse; promptfoo security layer; nightly run | Some | later |

Ask the dev team once: a test project that can be wiped, one account per gate role (or a QA approve option), sandbox Jira, GitHub and Vercel, and a way to read traces (`/traces`) if it exists.

## 7. Risks and open questions

- **Writes are dangerous.** Discovery and generated tests must stay GET-only. Anything that creates data (upload, approve, send) stays behind an explicit switch.
- **Login and lockout.** One login per run (cookies reused); never loop on login.
- **Do not trust the checker model.** It can be wrong; keep rules as the judge of record and show the reason.
- **Capture sees only what the UI calls.** APIs the UI never calls (or only on rare actions) will be missing. The Studio OpenAPI file covers that for Studio. For Tender, ask the dev team for its OpenAPI file or an API list and diff it with what we captured.
- **Unverified:** how the Tender site responds to write calls (not tried on purpose); whether Studio `/traces` carries per-step model calls; the shape of Studio `verify` events (needs one real run).

## 8. Sources

- Langfuse docs and overview: https://langfuse.com/docs , https://langfuse.com ; ClickHouse note on Langfuse: https://clickhouse.com/docs/cloud/features/ai-ml/langfuse
- Keploy: https://github.com/keploy/keploy , https://dev.to/hassann/what-is-keploy-record-and-replay-api-testing-eic
- Agent evaluation tools (DeepEval, promptfoo, AgentEvals): https://dev.to/thedailyagent/top-5-ai-agent-eval-tools-after-promptfoos-exit-576i , https://docs.langchain.com/langsmith/trajectory-evals/index.html , https://www.activepieces.com/blog/ai-agent-testing-5-tools-compared-2026-guide
- Playwright HAR and network mocking: https://playwright.dev/python/docs/mock
