Subject: PDLC Suite test automation (Playwright) - what we built, and how we keep AI testing cost under control

Hi team,

Sharing where we are on automated testing for the Xccelera AI PDLC Suite (pdlc-staging.xccelera.ai), with a special focus on cost, because that is the part that will matter once the real AI backend is live.

TL;DR
- We built a Playwright (Python + pytest) test framework and a small dashboard, "QA Studio", to run and review tests.
- A normal test run costs nothing in AI tokens. The tests are fixed code; no model is called while they run.
- Cost appears only when a test makes our agents do real work (for example "Kick off"). That spend lands on the product's model bill, not on the test tool.
- We added guardrails so such tests are OFF by default, capped by a budget, and measured per run.
- Latest full run (Chromium): 111 passed, 0 failed, 1 expected failure (a known bug), about 9 minutes.

1. What we built
- Framework: Playwright + pytest, Page Object Model, config in .env, stable role-based locators, retries for flaky tests. On failure it saves a screenshot, video and trace.
- About 110+ tests, all read-only: every sidebar page, each module's main controls (Inbox, Value, Team, Steering, Playbooks, Skills, Agents, Connectors, Model gateway, Costs, Traces, Audit), the 15 "Viewing as" personas, popups and forms (opened and cancelled, never saved), and a crawl that clicks every safe button on every page.
- QA Studio dashboard: pick project/browser/mode, run, watch the browser live, see pass/fail with plain-language reasons, run history and trends, controls-covered report, and a mail-ready bug report (downloadable .eml, or send via SMTP once configured).
- Auto-generation: give it any site URL and it crawls read-only (GET only, max 15 pages) and writes Playwright tests for that site by itself. No AI is used for this; it is a template.
- Finding: the Playwright Flow diagram bug from the prototype study (blank at ~1026px) is recorded as a known-bug test.

2. Cost: where it comes from and where it does not
| What a test does | Cost |
| Open pages, click tabs, search, filters, open/close popups, validation checks | None |
| Type in "Describe the work" but do not press Send | None |
| Click a suggestion chip, Send, Kick off, or let an agent run | Real model calls (product's model spend) |
| Someone asks Claude to write or debug tests | Separate usage, not part of a test run |

What we found while building (all observed in the app):
- Clicking a suggestion chip sends POST /api/intake (AI classification). On staging today this is free (no spend, no work item, no audit entry), but on a real backend it may be a paid AI call. We moved that test to the paid group and the crawler skips those chips.
- The Speed buttons (1x/2x/4x) send POST /api/speed, i.e. a shared setting for everyone on staging. Orchestrator tool toggles send PUT /api/orchestrator. Our crawler skips both. A safety net aborts any POST/PUT/DELETE during crawls and fails the run if one slips through.
- Staging is shared: the "Model spend" on the Cost page was Rs 61.94 (5 calls) early on and Rs 1,396.26 (25 calls) later, so other people are running AI work there too.

3. Cost controls we built
- Paid tests are tagged "ai_e2e" and are OFF by default. They run only if someone switches "AI tests" ON in the dashboard (or sets RUN_AI_E2E=1).
- Budget cap per run: the dashboard stops the run automatically when spend crosses the limit (default Rs 500). It checks about every 15 seconds, so one long test can overshoot slightly; keep paid tests short.
- Cost per run: the dashboard reads the Cost page before and after a run and shows the difference. Caveat: it measures all of staging, so another person's AI work during our run is counted too. For clean numbers, run paid tests when staging is quiet.
- Fail-safe: if the tool cannot read the spend, it refuses to run paid tests (no cap means no run).
- Only 1 paid test exists today, and it is a disabled template. Nothing in the current suite spends AI money.

4. Rough cost estimate (assumptions, not measurements)
The site shows per-call rates of Rs 9 (Strong), Rs 3.2 (Medium), Rs 0.8 (Fast); the one demo workflow we saw used 5 calls for Rs 61.94 (about Rs 12 per call). If a real workflow makes 5 to 15 calls:
- About Rs 60 to Rs 190 per workflow run.
- 5 paid tests per run: roughly Rs 300 to Rs 950. 20 paid tests: roughly Rs 1,200 to Rs 3,800.
- Run daily for a month: about Rs 9,000 to Rs 28,000 (5 tests) or Rs 36,000 to Rs 1,14,000 (20 tests). Staging's monthly budget is currently Rs 25,000.
These numbers will change once the backend is real. The first paid run should be measured, then we update this.

5. How we recommend keeping cost low
1. Keep the pyramid: many free UI tests, only 3 to 5 paid end-to-end flows (for example one incident and one enhancement).
2. Run paid tests before a release or weekly, not on every change.
3. Use small, clear requests (Size S, low risk) and avoid heavy playbooks except occasionally.
4. Test structure only (ticket created, step reached, approval gate shown). Do not use another AI to judge output quality.
5. Stop at the first approval gate; do not approve, so later (expensive) steps never run.
6. Run on a dedicated test project, never on real projects, because Kick off creates data.

Decisions we need from R&D (these change staging settings, so we will not do them from tests):
- Can staging use the Medium or Fast model tier and Low effort for test runs?
- Can staging get its own monthly budget?
- Which test project may we use for paid runs, and who approves a paid run?
- Is it possible to record/cache agent responses for common flows?

6. Current limits
- Full suite verified on Chromium; Firefox/WebKit were only partly run.
- Approve/Reject gating is untested because staging currently has no pending approvals.
- Edit-mode actions in Steering (add/remove guardrail, chips) are not tested yet; Save is deliberately never clicked.
- The crawler cannot see pages behind a login.

Happy to demo the dashboard (about 10 minutes). Please reply with the decisions above.

Thanks,
[Your name]
