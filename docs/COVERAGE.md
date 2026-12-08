# What is and is not covered (PDLC Suite)

Honest map of the Playwright suite. "Covered" means an automated test opens it and checks something real.
Nothing here presses Save / Add / Register / Send / Kick off / Approve / Reset demo, and a safety net aborts any
POST / PUT / PATCH / DELETE during the crawl and flow tests.

## Covered (read-only)
| Area | What the tests do |
|---|---|
| Every page (18 routes) | Opens, correct heading, every **safe** button/tab clicked (about 160), popups opened and closed |
| Sidebar + top bar | Collapse, organisation (2) and user (15) switchers, Apps (Jira / IDE), bell, New project link |
| Home | Empty-input validation, multi-line input without sending, attach-files chooser, project switcher (5) |
| Inbox | Tabs, item opens its work item (the "mark read" write is aborted) |
| Work item page | Steps and artifacts listed, artifact opens |
| Team | Role / availability filters, sort, search, what-if simulator, Add member dialog (validation) |
| Steering | All 7 files, Design decisions, Edit mode (add / remove / reorder guardrail, floor, decision types) and **Cancel discards** |
| Playbooks | Search, every filter / sort / group, detail tabs (Flow, Skills, Evaluation), known Flow-diagram bug |
| Skills | Every filter / sort / group, search, detail dialog, Add-skill form validation |
| Agents | Table, effort controls visible, model dialog |
| Connectors | Status / mode filters, project scope, sort / group, Developer-access and Register dialogs |
| Model gateway, Costs, Audit | Page content, tiers, routing table, charts text |
| Traces | Model / Tool / All add up, scope buttons, run filter, row detail |
| Context graph | 3 tabs, zoom / fit / dark canvas, search, node click shows details |
| Organisation / project switching | ELV org, every project heading |
| Personas | All 15 users open Inbox and Team |
| Site health (every page) | JS errors, console errors, failed requests, title / lang / h1, button and link names, form labels, image alt, keyboard Tab and Escape |
| Phone width | Menu button opens the navigation |

## NOT covered, and why
| Not tested | Reason |
|---|---|
| Kick off, Send, intake chips, approvals (Approve / Reject), "Why these approvers" on a live gate | They create data or call the AI (cost). Staging also has no pending approval right now. Needs a dedicated test project and approval. |
| Save in Steering / Skills / Team / Settings, Add member / Register / Remove, rule toggles | They change shared staging data |
| Connector modes (Off / Read-only / Draft-only / Write), Effort, Model routing, Speed | They change shared settings (Speed is a server-wide setting) |
| Simulate outage / event, Run now, Evaluate, New version, Mark all as done, Reset demo | They run flows or change data |
| New project (Create) | Creates a project |
| Anything behind real data: ticket tabs on a live in-progress item, Replay of a running workflow | No such item exists on staging now |
| Visual (pixel) comparison, performance / load time, security testing | Not built |
| Firefox / WebKit | Full suite verified on Chromium only (smoke on the other two) |

## Real findings the site-health tests report today
1. Connectors page: two logos (Microsoft Teams, SharePoint) are requested from a public CDN and return HTTP 404.
2. Context graph page and Work item page have no visible main heading (`<h1>`).
3. Agents page: a slider and a number box have no label.
4. New project page: the name and client boxes have only a placeholder, no label.
