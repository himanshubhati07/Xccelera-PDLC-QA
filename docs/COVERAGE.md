# What is and is not covered (PDLC Suite)

Honest map of the Playwright suite. "Covered" means an automated test opens it and checks something real.
Nothing here presses Save / Add / Register / Send / Kick off / Approve / Reset demo, and a safety net aborts any
POST / PUT / PATCH / DELETE during the crawl and flow tests (the test fails if one is attempted).

## How the suite is built
| Part | What it is |
|---|---|
| `pages/` | **Page objects**: one class per screen (`TeamPage`, `SteeringPage`, `PlaybooksPage`, ...) plus the dialogs and the app shell. Locators live here, tests read like the product. |
| `tests/test_api.py` | **Backend tests** (GET only) on the ~20 JSON endpoints, plus **"does the screen show what the backend says?"** checks (counts, names, numbers, organisation isolation). Expected values are read from the API at test time, so they survive staging data changes. |
| `tests/test_modules.py`, `test_flows.py` | Module checks and deeper flows (filters, sorts, groups, edit mode, graph, switching). Filters that no longer exist on staging make a test **skip**, not fail. |
| `tests/test_every_control.py` | Crawl: every safe button on every page, popups opened and closed. |
| `tests/test_site_health.py` | Console / network errors and accessibility on every page. |
| `tests/test_studio_ui.py` | The QA Studio dashboard itself. |
| `-m smoke` | About 37 tests, about 25 seconds: every page opens + every API endpoint answers. |
| parallel (`-n`) | Tried and **not recommended**: on shared staging the whole suite got slower (16 min vs about 12) and a few tests failed from load only. Run the suite serially. |
| `.github/workflows/tests.yml` | CI: smoke on every push, the whole suite on demand (nightly is off until enabled). |

## Covered (read-only)
| Area | What the tests do |
|---|---|
| Every page (18 routes) | Opens, correct heading, every **safe** button/tab clicked (about 160), popups opened and closed |
| Backend / data | Every endpoint answers with the expected fields in under 8 s; no secrets in responses; cost numbers add up; steering document complete; UI totals (playbooks, connectors, team, graph, audit, work items, cost, value numbers, steering) equal the API; another organisation's playbooks are not visible |
| Sidebar + top bar | Collapse, organisation and user switchers, Apps (Jira / IDE), bell, New project link |
| Home | Empty-input validation, multi-line input without sending, attach-files chooser |
| Inbox / Work item | Tabs; item opens its work item (the "mark read" write is aborted); steps and artifacts |
| Team | Role / availability filters, sort, search, what-if simulator, Add member dialog (validation) |
| Steering | All 7 files, Design decisions, Edit mode (add / remove / reorder guardrail, floor, decision types) and **Cancel discards** |
| Playbooks | Search, every filter / sort / group, detail tabs, known Flow-diagram bug |
| Skills | Every filter / sort / group, search, detail dialog, Add-skill form validation |
| Agents / Connectors / Model gateway / Costs / Traces / Audit | Page content, filters, scope, dialogs, row detail, totals that must add up |
| Context graph | 3 tabs, zoom / fit / dark canvas, search, node click shows details |
| Org / project switching | Other organisation's projects, every project heading |
| Personas | Every "Viewing as" person opens Inbox and Team |
| Site health (every page) | JS errors, console errors, failed requests, title / lang / h1, button and link names, form labels, image alt, keyboard |
| Phone width | Menu button opens the navigation |

## NOT covered, and why
| Not tested | Reason |
|---|---|
| Kick off, Send, intake chips, approvals (Approve / Reject) and the role rule that decides who may approve | They create data or call the AI (cost). Staging has no pending approval right now. Needs a dedicated test project and agreement. |
| Save in Steering / Skills / Team / Settings, Add member / Register / Remove, rule toggles | They change shared staging data |
| Connector modes, Effort, Model routing, **Speed** | They change shared settings (Speed is a server-wide setting) |
| Simulate outage / event, Run now, Evaluate, New version, Mark all as done, Reset demo, New project (Create) | They run flows or change data |
| Anything that needs live in-progress data (tabs of a running work item, Replay) | No such item exists on staging |
| Business correctness of results (EMI numbers, generated documents) | Needs real AI output and test data |
| Pixel (visual) comparison, load-time budgets, security testing | Not built |

## Real findings the site-health tests report today
1. Connectors page: two logos (Microsoft Teams, SharePoint) are requested from a public CDN and return HTTP 404.
2. Context graph page and Work item page have no visible main heading (`<h1>`).
3. Agents page: a slider and a number box have no label.
4. New project page: the name and client boxes have only a placeholder, no label.

## Cross-browser
Chromium is the reference browser (whole suite). Firefox and WebKit run home / navigation / modules / flows / API;
every failure seen there passed when re-run on its own. The crawl and site-health tests are verified on Chromium only.
