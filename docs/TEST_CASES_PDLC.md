# Test case catalogue - Xccelera AI PDLC Suite

Priority: **P1** critical (must always pass), **P2** high, **P3** medium. Run only critical tests: `pytest -m p1`.

| ID | Module | Priority | Type | Title | Runs |
|---|---|---|---|---|---|
| TC-AI-001 | test_ai_e2e | P3 | Functional | Small enhancement reaches first approval gate | AI (off by default) |
| TC-API-001 | test_api | P1 | Security | Api sends no secret looking values | 1 |
| TC-API-002 | test_api | P2 | API | Connector count matches between platform and connectors list | 1 |
| TC-API-003 | test_api | P1 | API | Cost numbers add up | 1 |
| TC-API-004 | test_api | P1 | API | Endpoint answers quickly with expected fields | 19 |
| TC-API-005 | test_api | P1 | API | Every work item belongs to a known project | 1 |
| TC-API-006 | test_api | P2 | API | Steering document is complete | 1 |
| TC-API-007 | test_api | P2 | Data consistency | Ui agent names all exist in api | 1 |
| TC-API-008 | test_api | P2 | Data consistency | Ui audit rows match api for the current organisation | 1 |
| TC-API-009 | test_api | P2 | Data consistency | Ui connector total equals api | 1 |
| TC-API-010 | test_api | P1 | Data consistency | Ui cost numbers equal api | 1 |
| TC-API-011 | test_api | P2 | Data consistency | Ui graph size equals api | 1 |
| TC-API-012 | test_api | P2 | Data consistency | Ui organisations and projects equal api | 1 |
| TC-API-013 | test_api | P2 | Data consistency | Ui playbook total equals api for the current organisation | 1 |
| TC-API-014 | test_api | P2 | Data consistency | Ui skill names all exist in api | 1 |
| TC-API-015 | test_api | P2 | Data consistency | Ui steering matches api | 1 |
| TC-API-016 | test_api | P2 | Data consistency | Ui team size equals api | 1 |
| TC-API-017 | test_api | P1 | Data consistency | Ui value dashboard numbers equal api | 1 |
| TC-API-018 | test_api | P2 | Data consistency | Ui viewing as lists known people only | 1 |
| TC-API-019 | test_api | P2 | Data consistency | Ui work items in progress equals api | 1 |
| TC-API-020 | test_api | P2 | API | Unknown api route is a clean 404 not a server error | 1 |
| TC-CTL-001 | test_every_control | P3 | UI controls | Add member dialog validation | 1 |
| TC-CTL-002 | test_every_control | P3 | UI controls | Add skill dialog | 1 |
| TC-CTL-003 | test_every_control | P3 | UI controls | Agent model dialog | 1 |
| TC-CTL-004 | test_every_control | P3 | UI controls | Context graph controls and search | 1 |
| TC-CTL-005 | test_every_control | P3 | UI controls | Every internal link opens | 4 |
| TC-CTL-006 | test_every_control | P3 | UI controls | Every safe button works | 18 |
| TC-CTL-007 | test_every_control | P3 | UI controls | New project wizard step two is reachable | 1 |
| TC-CTL-008 | test_every_control | P3 | UI controls | Playbook evaluation and skills tabs | 1 |
| TC-CTL-009 | test_every_control | P3 | UI controls | Register connector dialog tabs | 1 |
| TC-CTL-010 | test_every_control | P3 | UI controls | Sidebar and topbar controls | 1 |
| TC-CTL-011 | test_every_control | P3 | UI controls | Steering edit mode opens and cancels | 1 |
| TC-CTL-012 | test_every_control | P3 | UI controls | Team role and rule editors open | 1 |
| TC-CTL-013 | test_every_control | P3 | UI controls | Trace row detail | 1 |
| TC-CTL-014 | test_every_control | P3 | UI controls | Work item page tabs | 1 |
| TC-DSH-001 | test_studio_ui | P3 | Dashboard | Dashboard defines every function it needs | 1 |
| TC-DSH-002 | test_studio_ui | P3 | Dashboard | Dashboard loads without javascript errors | 1 |
| TC-DSH-003 | test_studio_ui | P3 | Dashboard | Failure reasons are explained in plain language | 15 |
| TC-DSH-004 | test_studio_ui | P3 | Dashboard | Project card click opens the project | 1 |
| TC-DSH-005 | test_studio_ui | P3 | Dashboard | Result tabs switch | 1 |
| TC-DSH-006 | test_studio_ui | P3 | Dashboard | Sidebar views switch | 3 |
| TC-DSH-007 | test_studio_ui | P3 | Dashboard | Unknown error falls back gracefully | 1 |
| TC-DSH-008 | test_studio_ui | P1 | Dashboard | A post from another website is blocked | 1 |
| TC-DSH-009 | test_studio_ui | P1 | Dashboard | A post with a foreign host name is blocked | 1 |
| TC-DSH-010 | test_studio_ui | P2 | Dashboard | The dashboard can still post to itself | 1 |
| TC-DSH-011 | test_studio_dashboard_features | P2 | Dashboard | Dashboard without a password setting stays open | 1 |
| TC-DSH-012 | test_studio_dashboard_features | P1 | Security | Dashboard asks for the password when one is set | 1 |
| TC-DSH-013 | test_studio_dashboard_features | P2 | Dashboard | Manual case needs a title steps and an expected result | 1 |
| TC-DSH-014 | test_studio_dashboard_features | P2 | Dashboard | Manual case full cycle create mark and delete | 1 |
| TC-DSH-015 | test_studio_dashboard_features | P1 | Security | Every delete needs the confirmed flag | 8 |
| TC-DSH-016 | test_studio_dashboard_features | P1 | Dashboard | Tests that can cost money are told apart from free ones | 1 |
| TC-DSH-017 | test_studio_dashboard_features | P2 | Dashboard | The reason of a skipped test is kept | 1 |
| TC-DSH-018 | test_studio_dashboard_features | P1 | Security | The cost switches of a run are always set and default to off | 1 |
| TC-DSH-019 | test_studio_dashboard_features | P1 | Security | A report delete only removes listed studio reports | 4 |
| TC-DSH-020 | test_studio_ui | P2 | Dashboard | Fail card names the place in the product | 1 |
| TC-DSH-021 | test_studio_ui | P2 | Dashboard | Fail card gives steps to reproduce on the real site | 1 |
| TC-DSH-022 | test_studio_ui | P2 | Dashboard | Every fail card has a how to reproduce button | 1 |
| TC-DSH-023 | test_studio_ui | P2 | Dashboard | The bug report text has the jira sections and no secret | 1 |
| TC-DSH-024 | test_studio_ui | P3 | Dashboard | How to reproduce can be read in hinglish and the copy stays english | 1 |
| TC-DSH-025 | test_studio_ui | P3 | Dashboard | The how to reproduce popup text is hinglish end to end | 1 |
| TC-DSH-026 | test_studio_dashboard_features | P1 | Dashboard | Generated tests are collected for a project folder with a hyphen | 1 |
| TC-FLW-001 | test_flows | P2 | Functional | Add skill form validation unlocks only when filled | 1 |
| TC-FLW-002 | test_flows | P2 | Functional | Connectors project scope buttons | 1 |
| TC-FLW-003 | test_flows | P3 | Functional | Connectors sort and group keep all | 7 |
| TC-FLW-004 | test_flows | P3 | Functional | Connectors status and mode filters | 7 |
| TC-FLW-005 | test_flows | P2 | Functional | Every connector card offers the four modes but none is clicked | 1 |
| TC-FLW-006 | test_flows | P2 | Functional | Graph node click shows details | 3 |
| TC-FLW-007 | test_flows | P2 | Functional | Graph tabs have different graphs | 1 |
| TC-FLW-008 | test_flows | P2 | Functional | Home attach opens file chooser and input rules | 1 |
| TC-FLW-009 | test_flows | P2 | Functional | Home work box accepts multiline without sending | 1 |
| TC-FLW-010 | test_flows | P2 | Functional | Inbox item opens its work item | 1 |
| TC-FLW-011 | test_flows | P2 | Functional | Phone width menu opens navigation | 1 |
| TC-FLW-012 | test_flows | P2 | Functional | Playbook card opens detail and use for new work link points home | 1 |
| TC-FLW-013 | test_flows | P3 | Functional | Playbooks search with no match shows empty state and clears | 1 |
| TC-FLW-014 | test_flows | P3 | Functional | Playbooks single filter narrows or keeps | 11 |
| TC-FLW-015 | test_flows | P3 | Functional | Playbooks sort and group keep every playbook | 7 |
| TC-FLW-016 | test_flows | P2 | Functional | Register connector external agent form fields | 1 |
| TC-FLW-017 | test_flows | P3 | Functional | Skill search no match | 1 |
| TC-FLW-018 | test_flows | P3 | Functional | Skills single filter narrows or keeps | 11 |
| TC-FLW-019 | test_flows | P3 | Functional | Skills sort and group keep every skill | 6 |
| TC-FLW-020 | test_flows | P2 | Functional | Steering edit mode changes are discarded by cancel | 1 |
| TC-FLW-021 | test_flows | P2 | Functional | Steering floor and decision type controls | 1 |
| TC-FLW-022 | test_flows | P2 | Functional | Switching organisation changes the projects | 1 |
| TC-FLW-023 | test_flows | P2 | Functional | Switching project updates the page | 8 |
| TC-FLW-024 | test_flows | P3 | Functional | Team add member dialog choices | 1 |
| TC-FLW-025 | test_flows | P3 | Functional | Team filters | 5 |
| TC-FLW-026 | test_flows | P3 | Functional | Team sort by most roles | 1 |
| TC-FLW-027 | test_flows | P2 | Functional | Team what if simulator responds to a fact | 1 |
| TC-FLW-028 | test_flows | P2 | Functional | Traces filters add up | 1 |
| TC-FLW-029 | test_flows | P3 | Functional | Traces scope and run filter | 1 |
| TC-FLW-030 | test_flows | P2 | Functional | Work item page shows steps and artifacts | 1 |
| TC-HOM-001 | test_home | P1 | Functional | Home loads with correct title | 1 |
| TC-HOM-002 | test_home | P1 | Functional | No login gate on staging | 1 |
| TC-HOM-003 | test_home_controls | P1 | Functional | Empty work input keeps send disabled | 1 |
| TC-HOM-004 | test_home_controls | P2 | Functional | Project switcher lists projects | 1 |
| TC-HOM-005 | test_home_controls | P1 | Functional | Typing enables send and clearing disables | 1 |
| TC-HOM-006 | test_home_controls | P2 | Functional | User switcher changes viewer | 1 |
| TC-MOD-001 | test_modules | P2 | Functional | Agents table has effort controls | 1 |
| TC-MOD-002 | test_modules | P2 | Functional | Apps popup offers jira and ide | 1 |
| TC-MOD-003 | test_modules | P2 | Functional | Audit log table | 1 |
| TC-MOD-004 | test_modules | P3 | Functional | Connectors search and filters | 1 |
| TC-MOD-005 | test_modules | P3 | Functional | Context graph tabs | 3 |
| TC-MOD-006 | test_modules | P2 | Functional | Cost and savings page | 1 |
| TC-MOD-007 | test_modules | P3 | Functional | Developer access dialog | 1 |
| TC-MOD-008 | test_modules | P1 | Functional | Every persona can open inbox and team | 20 |
| TC-MOD-009 | test_modules | P2 | Functional | Inbox all tab lists notifications | 1 |
| TC-MOD-010 | test_modules | P2 | Functional | Inbox tabs and actions | 1 |
| TC-MOD-011 | test_modules | P2 | Functional | Model gateway tiers and routing | 1 |
| TC-MOD-012 | test_modules | P1 | Functional | New project wizard requires name | 1 |
| TC-MOD-013 | test_modules | P2 | Functional | Organisation switcher lists every organisation | 1 |
| TC-MOD-014 | test_modules | P2 | Functional | Persona switch changes inbox owner | 1 |
| TC-MOD-015 | test_modules | P3 | Functional | Playbook detail tabs | 1 |
| TC-MOD-016 | test_modules | P3 | Functional | Playbook flow diagram renders on medium screen | 1 |
| TC-MOD-017 | test_modules | P3 | Functional | Playbooks list and search | 1 |
| TC-MOD-018 | test_modules | P2 | Functional | Project overview regulations and live services | 1 |
| TC-MOD-019 | test_modules | P3 | Functional | Project settings dialog opens and closes without saving | 1 |
| TC-MOD-020 | test_modules | P2 | Functional | Project switcher lists the organisations projects | 1 |
| TC-MOD-021 | test_modules | P2 | Functional | Project triggers are listed not fired | 1 |
| TC-MOD-022 | test_modules | P3 | Functional | Skill detail dialog | 1 |
| TC-MOD-023 | test_modules | P2 | Functional | Skill library lists skills | 1 |
| TC-MOD-024 | test_modules | P3 | Functional | Steering design decisions tab | 1 |
| TC-MOD-025 | test_modules | P2 | Functional | Steering files open | 7 |
| TC-MOD-026 | test_modules | P2 | Functional | Steering precedence and guardrails | 1 |
| TC-MOD-027 | test_modules | P2 | Functional | Suggestion chip fills work box | AI (off by default) |
| TC-MOD-028 | test_modules | P2 | Functional | Team permissions and members | 1 |
| TC-MOD-029 | test_modules | P3 | Functional | Team search filters members | 1 |
| TC-MOD-030 | test_modules | P3 | Functional | Traces page filters | 1 |
| TC-MOD-031 | test_modules | P2 | Functional | Value dashboard metrics | 6 |
| TC-NAV-001 | test_navigation | P1 | Navigation | Sidebar navigation | 15 |
| TC-QLT-001 | test_site_health | P2 | Accessibility | Every button and link has an accessible name | 18 |
| TC-QLT-002 | test_site_health | P2 | Accessibility | Every form field has a label | 18 |
| TC-QLT-003 | test_site_health | P2 | Accessibility | Images have alt text | 18 |
| TC-QLT-004 | test_site_health | P3 | Accessibility | Keyboard escape closes dialogs | 1 |
| TC-QLT-005 | test_site_health | P3 | Accessibility | Keyboard tab reaches navigation and shows focus | 1 |
| TC-QLT-006 | test_site_health | P2 | SEO / Basics | Page basics title lang single h1 | 18 |
| TC-QLT-007 | test_site_health | P1 | Quality | Page has no console or network errors | 18 |

## TC-AI-001 - Small enhancement reaches first approval gate

- **Priority:** P3   **Type:** Functional
- **Module:** test_ai_e2e
- **What it checks:** Runs one prompt through the real PDLC cycle on the live site: Send, the site's AI reads the prompt, Kick off, then follows every step until the first approval gate (or the end). AI (paid, off by default) - runs only with -m ai_e2e. Creates a ticket and costs money, so it also needs AI_E2E_CONFIRM=1 (the dashboard Prompt lab sets it).
- **Steps:**
  1. Note the model spend (before)
  2. Type the prompt on Home (optionally pick a project) and press Send
  3. Wait for the site's plan (what it understood and the steps) and the Kick off button
  4. Press Kick off
  5. Follow the work item step by step (steps, outputs, event log)
  6. Stop at the first approval gate, or keep watching until the cycle ends if a human approves on the site
  7. Read the spend again (after)
  8. Check cost, expected words and that no forbidden write was made
- **Expected result:** The site shows its plan for the prompt; a work item starts and moves through its steps; it reaches an approval gate or finishes; after - before is within AI_E2E_MAX_COST (default 20); this test never approves, resets or changes settings; no JavaScript errors. Everything is shown live in the dashboard Prompt lab and saved to reports/prompt_lab/.
- **Automated as:** `test_small_enhancement_reaches_first_approval_gate` (AI (paid, off by default))

## TC-API-001 - Api sends no secret looking values

- **Priority:** P1   **Type:** Security
- **Module:** test_api
- **What it checks:** Makes sure the public API never leaks secrets.
- **Steps:**
  1. Call /api/bootstrap, /api/platform, /api/gateway and /api/agents
  2. Scan every key and value in the JSON
- **Expected result:** No key/value looks like api_key, secret, password, token or authorization.
- **Automated as:** `test_api_sends_no_secret_looking_values` (1 run(s))

## TC-API-002 - Connector count matches between platform and connectors list

- **Priority:** P2   **Type:** API
- **Module:** test_api
- **What it checks:** Checks connector ids are unique across the platform data.
- **Steps:**
  1. Call /api/platform
  2. Collect all connector ids
- **Expected result:** No connector id appears twice.
- **Automated as:** `test_connector_count_matches_between_platform_and_connectors_list` (1 run(s))

## TC-API-003 - Cost numbers add up

- **Priority:** P1   **Type:** API
- **Module:** test_api
- **What it checks:** Checks the cost figures are arithmetically consistent.
- **Steps:**
  1. Call the cost endpoint
  2. Read baseline, spend and saved
- **Expected result:** baseline >= spend >= 0 and baseline - spend equals saved (within rounding).
- **Automated as:** `test_cost_numbers_add_up` (1 run(s))

## TC-API-004 - Endpoint answers quickly with expected fields

- **Priority:** P1   **Type:** API
- **Module:** test_api
- **What it checks:** Smoke-tests each of the 19 GET endpoints.
- **Steps:**
  1. Call the endpoint
  2. Check status, content type, JSON keys and response time
- **Expected result:** Status 200, JSON body with the expected top-level keys, answered in under 8 seconds.
- **Automated as:** `test_endpoint_answers_quickly_with_expected_fields` (19 run(s))

## TC-API-005 - Every work item belongs to a known project

- **Priority:** P1   **Type:** API
- **Module:** test_api
- **What it checks:** Checks no work item points to a missing project.
- **Steps:**
  1. Call the work-items and projects APIs
  2. Compare each item's project id
- **Expected result:** Every work item's project id exists in the project list.
- **Automated as:** `test_every_work_item_belongs_to_a_known_project` (1 run(s))

## TC-API-006 - Steering document is complete

- **Priority:** P2   **Type:** API
- **Module:** test_api
- **What it checks:** Checks the steering document has real content.
- **Steps:**
  1. Call the steering API
  2. Inspect priorities, floor, guardrails and documents
- **Expected result:** At least 2 distinct priorities, floor between 1 and 5, guardrails not empty, at least 4 documents.
- **Automated as:** `test_steering_document_is_complete` (1 run(s))

## TC-API-007 - Ui agent names all exist in api

- **Priority:** P2   **Type:** Data consistency
- **Module:** test_api
- **What it checks:** UI agents must be real API agents.
- **Steps:**
  1. Open Agents page
  2. Read every agent row
  3. Compare with /api/agents
- **Expected result:** Each agent shown in the table exists in the API.
- **Automated as:** `test_ui_agent_names_all_exist_in_api` (1 run(s))

## TC-API-008 - Ui audit rows match api for the current organisation

- **Priority:** P2   **Type:** Data consistency
- **Module:** test_api
- **What it checks:** Audit log row count equals the API.
- **Steps:**
  1. Open Audit log
  2. Count rows
  3. Call the audit API for the same organisation
- **Expected result:** Row count matches the API count.
- **Automated as:** `test_ui_audit_rows_match_api_for_the_current_organisation` (1 run(s))

## TC-API-009 - Ui connector total equals api

- **Priority:** P2   **Type:** Data consistency
- **Module:** test_api
- **What it checks:** Connector total on screen equals the API.
- **Steps:**
  1. Open Connectors
  2. Read the total
  3. Call the connectors API
- **Expected result:** The two numbers are equal.
- **Automated as:** `test_ui_connector_total_equals_api` (1 run(s))

## TC-API-010 - Ui cost numbers equal api

- **Priority:** P1   **Type:** Data consistency
- **Module:** test_api
- **What it checks:** Model spend shown on Cost page matches the API.
- **Steps:**
  1. Open Cost & savings
  2. Read Model spend
  3. Call the cost API
- **Expected result:** The spend lies between the API's before and after values.
- **Automated as:** `test_ui_cost_numbers_equal_api` (1 run(s))

## TC-API-011 - Ui graph size equals api

- **Priority:** P2   **Type:** Data consistency
- **Module:** test_api
- **What it checks:** Context graph size text matches the API.
- **Steps:**
  1. Open Context graph
  2. Read 'N nodes - M edges'
  3. Call the graph API
- **Expected result:** Node and edge counts equal the API.
- **Automated as:** `test_ui_graph_size_equals_api` (1 run(s))

## TC-API-012 - Ui organisations and projects equal api

- **Priority:** P2   **Type:** Data consistency
- **Module:** test_api
- **What it checks:** Organisation and project dropdowns list what the API has.
- **Steps:**
  1. Open the Organisation and Switch-project dropdowns
  2. Compare with the API
- **Expected result:** Every option matches the API list.
- **Automated as:** `test_ui_organisations_and_projects_equal_api` (1 run(s))

## TC-API-013 - Ui playbook total equals api for the current organisation

- **Priority:** P2   **Type:** Data consistency
- **Module:** test_api
- **What it checks:** Playbook total is correct for the current organisation.
- **Steps:**
  1. Open Playbooks
  2. Read the total
  3. Compare with the API for the default organisation
- **Expected result:** Total equals the API and playbooks of other organisations are not shown.
- **Automated as:** `test_ui_playbook_total_equals_api_for_the_current_organisation` (1 run(s))

## TC-API-014 - Ui skill names all exist in api

- **Priority:** P2   **Type:** Data consistency
- **Module:** test_api
- **What it checks:** Skill names on screen exist in the API.
- **Steps:**
  1. Open Skills
  2. Read every skill name
  3. Compare with /api/skills
- **Expected result:** All names are found in the API.
- **Automated as:** `test_ui_skill_names_all_exist_in_api` (1 run(s))

## TC-API-015 - Ui steering matches api

- **Priority:** P2   **Type:** Data consistency
- **Module:** test_api
- **What it checks:** Steering screen matches the API.
- **Steps:**
  1. Open Steering
  2. Read guardrails, .md file buttons, floor (n/5) and precedence order
  3. Compare with the API
- **Expected result:** All values equal the API.
- **Automated as:** `test_ui_steering_matches_api` (1 run(s))

## TC-API-016 - Ui team size equals api

- **Priority:** P2   **Type:** Data consistency
- **Module:** test_api
- **What it checks:** Team size on screen equals the project's member count.
- **Steps:**
  1. Open the Team page of the LMS project
  2. Read the people count
  3. Call /api/projects/lms
- **Expected result:** People count equals the number of members.
- **Automated as:** `test_ui_team_size_equals_api` (1 run(s))

## TC-API-017 - Ui value dashboard numbers equal api

- **Priority:** P1   **Type:** Data consistency
- **Module:** test_api
- **What it checks:** Value dashboard figures match the API.
- **Steps:**
  1. Open Value dashboard
  2. Read MTTR, evidence days and compliance tax
  3. Compare with the API
- **Expected result:** All three figures equal the API.
- **Automated as:** `test_ui_value_dashboard_numbers_equal_api` (1 run(s))

## TC-API-018 - Ui viewing as lists known people only

- **Priority:** P2   **Type:** Data consistency
- **Module:** test_api
- **What it checks:** 'Viewing as' only offers known people.
- **Steps:**
  1. Open the 'Viewing as' menu
  2. Read all users
  3. Compare with the API
- **Expected result:** At least 10 users, all known to the API.
- **Automated as:** `test_ui_viewing_as_lists_known_people_only` (1 run(s))

## TC-API-019 - Ui work items in progress equals api

- **Priority:** P2   **Type:** Data consistency
- **Module:** test_api
- **What it checks:** In-progress count equals the API.
- **Steps:**
  1. Open the project overview
  2. Read the In progress count
  3. Compare with the work-items API
- **Expected result:** Counts are equal.
- **Automated as:** `test_ui_work_items_in_progress_equals_api` (1 run(s))

## TC-API-020 - Unknown api route is a clean 404 not a server error

- **Priority:** P2   **Type:** API
- **Module:** test_api
- **What it checks:** An unknown API address must not crash the server.
- **Steps:**
  1. Call a route that does not exist
- **Expected result:** The status is not 5xx (a clean 404).
- **Automated as:** `test_unknown_api_route_is_a_clean_404_not_a_server_error` (1 run(s))

## TC-CTL-001 - Add member dialog validation

- **Priority:** P3   **Type:** UI controls
- **Module:** test_every_control
- **What it checks:** Add-member dialog only enables Add when valid.
- **Steps:**
  1. Open Team
  2. Open Add member
  3. Check Add is disabled
  4. Pick a role
- **Expected result:** Add is disabled until a role is chosen; it is never clicked.
- **Automated as:** `test_add_member_dialog_validation` (1 run(s))

## TC-CTL-002 - Add skill dialog

- **Priority:** P3   **Type:** UI controls
- **Module:** test_every_control
- **What it checks:** Add-skill dialog opens and shows its form.
- **Steps:**
  1. Open Skills
  2. Click Add skill
  3. Check the form fields
  4. Close
- **Expected result:** Dialog opens with its fields and closes with Cancel; nothing is saved.
- **Automated as:** `test_add_skill_dialog` (1 run(s))

## TC-CTL-003 - Agent model dialog

- **Priority:** P3   **Type:** UI controls
- **Module:** test_every_control
- **What it checks:** Agent model dialog opens.
- **Steps:**
  1. Open Agents
  2. Open an agent's model dialog
  3. Close it
- **Expected result:** Dialog appears with model options and closes cleanly.
- **Automated as:** `test_agent_model_dialog` (1 run(s))

## TC-CTL-004 - Context graph controls and search

- **Priority:** P3   **Type:** UI controls
- **Module:** test_every_control
- **What it checks:** Graph controls and search work.
- **Steps:**
  1. Open Context graph
  2. Use zoom controls and the search box
- **Expected result:** Controls respond and search highlights or filters nodes without errors.
- **Automated as:** `test_context_graph_controls_and_search` (1 run(s))

## TC-CTL-005 - Every internal link opens

- **Priority:** P3   **Type:** UI controls
- **Module:** test_every_control
- **What it checks:** Internal links on key pages open real pages.
- **Steps:**
  1. For traces, audit, playbooks and the LMS project: click each internal link
- **Expected result:** Each link opens a page with content (no blank or error page).
- **Automated as:** `test_every_internal_link_opens` (4 run(s))

## TC-CTL-006 - Every safe button works

- **Priority:** P3   **Type:** UI controls
- **Module:** test_every_control
- **What it checks:** Clicks every safe button on every page (18 routes).
- **Steps:**
  1. Open the route
  2. Click each button not on the unsafe list
  3. Close any dialog
- **Expected result:** Page stays alive, no JavaScript errors, no write request is attempted.
- **Automated as:** `test_every_safe_button_works` (18 run(s))

## TC-CTL-007 - New project wizard step two is reachable

- **Priority:** P3   **Type:** UI controls
- **Module:** test_every_control
- **What it checks:** New-project wizard moves to step 2.
- **Steps:**
  1. Open New project
  2. Type a name
  3. Click Next
- **Expected result:** Step 2 appears; Create is never clicked.
- **Automated as:** `test_new_project_wizard_step_two_is_reachable` (1 run(s))

## TC-CTL-008 - Playbook evaluation and skills tabs

- **Priority:** P3   **Type:** UI controls
- **Module:** test_every_control
- **What it checks:** Playbook Evaluation and Skills tabs open.
- **Steps:**
  1. Open a playbook
  2. Click the Evaluation tab
  3. Click the Skills tab
- **Expected result:** Each tab shows its content; Evaluate is not clicked.
- **Automated as:** `test_playbook_evaluation_and_skills_tabs` (1 run(s))

## TC-CTL-009 - Register connector dialog tabs

- **Priority:** P3   **Type:** UI controls
- **Module:** test_every_control
- **What it checks:** Register-connector dialog tabs work.
- **Steps:**
  1. Open Connectors
  2. Open Register
  3. Switch tabs
- **Expected result:** Each tab shows; Register is visible but never clicked.
- **Automated as:** `test_register_connector_dialog_tabs` (1 run(s))

## TC-CTL-010 - Sidebar and topbar controls

- **Priority:** P3   **Type:** UI controls
- **Module:** test_every_control
- **What it checks:** Sidebar and top bar controls work.
- **Steps:**
  1. Click every sidebar item and top-bar control
- **Expected result:** Each opens its page or popup without errors.
- **Automated as:** `test_sidebar_and_topbar_controls` (1 run(s))

## TC-CTL-011 - Steering edit mode opens and cancels

- **Priority:** P3   **Type:** UI controls
- **Module:** test_every_control
- **What it checks:** Steering edit mode opens and can be cancelled.
- **Steps:**
  1. Open Steering
  2. Click Edit
  3. Check Add value and Save are shown
  4. Cancel
- **Expected result:** Edit mode shows its controls; nothing is saved.
- **Automated as:** `test_steering_edit_mode_opens_and_cancels` (1 run(s))

## TC-CTL-012 - Team role and rule editors open

- **Priority:** P3   **Type:** UI controls
- **Module:** test_every_control
- **What it checks:** Team role and rule editors open.
- **Steps:**
  1. Open Team
  2. Open the role editor and the rule editor
  3. Close them
- **Expected result:** Both open and close without saving.
- **Automated as:** `test_team_role_and_rule_editors_open` (1 run(s))

## TC-CTL-013 - Trace row detail

- **Priority:** P3   **Type:** UI controls
- **Module:** test_every_control
- **What it checks:** A trace row opens its detail.
- **Steps:**
  1. Open Traces
  2. Click a row
- **Expected result:** Detail panel shows the trace information.
- **Automated as:** `test_trace_row_detail` (1 run(s))

## TC-CTL-014 - Work item page tabs

- **Priority:** P3   **Type:** UI controls
- **Module:** test_every_control
- **What it checks:** Finished work item page: every tab opens.
- **Steps:**
  1. Open finished ticket ACME-101
  2. Click each tab
  3. Check the Message box state
- **Expected result:** All tabs open; Message box is disabled/enabled correctly; nothing is sent.
- **Automated as:** `test_work_item_page_tabs` (1 run(s))

## TC-DSH-001 - Dashboard defines every function it needs

- **Priority:** P3   **Type:** Dashboard
- **Module:** test_studio_ui
- **What it checks:** QA Studio page has all its JavaScript functions.
- **Steps:**
  1. Load the dashboard
  2. Check each function it calls exists
- **Expected result:** No missing function.
- **Automated as:** `test_dashboard_defines_every_function_it_needs` (1 run(s))

## TC-DSH-002 - Dashboard loads without javascript errors

- **Priority:** P3   **Type:** Dashboard
- **Module:** test_studio_ui
- **What it checks:** QA Studio loads cleanly.
- **Steps:**
  1. Open the dashboard in a browser
- **Expected result:** No JavaScript error appears in the console.
- **Automated as:** `test_dashboard_loads_without_javascript_errors` (1 run(s))

## TC-DSH-003 - Failure reasons are explained in plain language

- **Priority:** P3   **Type:** Dashboard
- **Module:** test_studio_ui
- **What it checks:** Technical errors get a plain-English explanation.
- **Steps:**
  1. Feed known error messages to the explainer
- **Expected result:** The plain-language text matches the expected wording.
- **Automated as:** `test_failure_reasons_are_explained_in_plain_language` (15 run(s))

## TC-DSH-004 - Project card click opens the project

- **Priority:** P3   **Type:** Dashboard
- **Module:** test_studio_ui
- **What it checks:** Clicking a project card opens it.
- **Steps:**
  1. Open Projects
  2. Click a card
- **Expected result:** The project's page opens.
- **Automated as:** `test_project_card_click_opens_the_project` (1 run(s))

## TC-DSH-005 - Result tabs switch

- **Priority:** P3   **Type:** Dashboard
- **Module:** test_studio_ui
- **What it checks:** Result tabs switch.
- **Steps:**
  1. Open Results
  2. Click each tab
- **Expected result:** The matching content shows.
- **Automated as:** `test_result_tabs_switch` (1 run(s))

## TC-DSH-006 - Sidebar views switch

- **Priority:** P3   **Type:** Dashboard
- **Module:** test_studio_ui
- **What it checks:** Sidebar views switch.
- **Steps:**
  1. Click each sidebar item
- **Expected result:** The matching view becomes visible.
- **Automated as:** `test_sidebar_views_switch` (3 run(s))

## TC-DSH-007 - Unknown error falls back gracefully

- **Priority:** P3   **Type:** Dashboard
- **Module:** test_studio_ui
- **What it checks:** Unknown errors still get a sensible message.
- **Steps:**
  1. Feed an unrecognised error to the explainer
- **Expected result:** A generic readable fallback is shown, no crash.
- **Automated as:** `test_unknown_error_falls_back_gracefully` (1 run(s))

## TC-DSH-008 - A post from another website is blocked

- **Priority:** P1   **Type:** Dashboard
- **Module:** test_studio_ui
- **What it checks:** The dashboard has no login, so a page from another website must not be able to start runs or delete data.
- **Steps:**
  1. Send a POST with the header Origin set to a foreign site
- **Expected result:** The dashboard answers HTTP 403 and does nothing.
- **Automated as:** `test_a_post_from_another_website_is_blocked` (1 run(s))

## TC-DSH-009 - A post with a foreign host name is blocked

- **Priority:** P1   **Type:** Dashboard
- **Module:** test_studio_ui
- **What it checks:** Stop DNS rebinding: a request that reaches the local dashboard under a foreign host name is not trusted.
- **Steps:**
  1. Send a POST with a foreign Host header
- **Expected result:** The dashboard answers HTTP 403 and does nothing.
- **Automated as:** `test_a_post_with_a_foreign_host_name_is_blocked` (1 run(s))

## TC-DSH-010 - The dashboard can still post to itself

- **Priority:** P2   **Type:** Dashboard
- **Module:** test_studio_ui
- **What it checks:** The protection must not break the dashboard or scripts that call it.
- **Steps:**
  1. Send a POST with no Origin header
  2. Send a POST with the dashboard's own Origin
- **Expected result:** Both get a clean 4xx validation error, never 403 and never 500.
- **Automated as:** `test_the_dashboard_can_still_post_to_itself` (1 run(s))

## TC-DSH-011 - Dashboard without a password setting stays open

- **Priority:** P2   **Type:** Dashboard
- **Module:** test_studio_dashboard_features
- **What it checks:** On a personal computer the dashboard opens without a password, as before.
- **Steps:**
  1. Start the dashboard without DASHBOARD_PASSWORD
  2. Open the status address
- **Expected result:** The page answers normally and asks for no login.
- **Automated as:** `test_dashboard_without_a_password_setting_stays_open` (1 run(s))

## TC-DSH-012 - Dashboard asks for the password when one is set

- **Priority:** P1   **Type:** Security
- **Module:** test_studio_dashboard_features
- **What it checks:** When a password is set, nobody can read or change anything without it.
- **Steps:**
  1. Start the dashboard with DASHBOARD_PASSWORD
  2. Call it with no login and with a wrong password
  3. Call it with the right password
  4. Call the health address
- **Expected result:** No login or a wrong one gets 401; the right one gets 200; only the health address stays open.
- **Automated as:** `test_dashboard_asks_for_the_password_when_one_is_set` (1 run(s))

## TC-DSH-013 - Manual case needs a title steps and an expected result

- **Priority:** P2   **Type:** Dashboard
- **Module:** test_studio_dashboard_features
- **What it checks:** A hand-written test case must be complete before it is saved.
- **Steps:**
  1. Try to save a case with no title
  2. no steps
  3. no expected result
  4. priority P9
- **Expected result:** Each attempt is refused with a clear message and nothing is saved.
- **Automated as:** `test_manual_case_needs_a_title_steps_and_an_expected_result` (1 run(s))

## TC-DSH-014 - Manual case full cycle create mark and delete

- **Priority:** P2   **Type:** Dashboard
- **Module:** test_studio_dashboard_features
- **What it checks:** A manual test case can be created, marked and deleted safely.
- **Steps:**
  1. Create a case
  2. Mark it Failed without a note
  3. Mark it Failed with a note
  4. Delete it without confirming
  5. Delete it with confirmation
- **Expected result:** Failed needs a note; delete only works when confirmed; the case is gone afterwards.
- **Automated as:** `test_manual_case_full_cycle_create_mark_and_delete` (1 run(s))

## TC-DSH-015 - Every delete needs the confirmed flag

- **Priority:** P1   **Type:** Security
- **Module:** test_studio_dashboard_features
- **What it checks:** No delete can happen by accident or from a script that skips the 2-step confirmation.
- **Steps:**
  1. Call each delete address without the confirmed flag
- **Expected result:** Every one is refused and nothing is deleted.
- **Automated as:** `test_every_delete_needs_the_confirmed_flag` (8 run(s))

## TC-DSH-016 - Tests that can cost money are told apart from free ones

- **Priority:** P1   **Type:** Dashboard
- **Module:** test_studio_dashboard_features
- **What it checks:** Tests that spend AI money or write data must be marked so nobody runs them by mistake.
- **Steps:**
  1. Feed plain, paid, real-run and write tests to the classifier
- **Expected result:** Plain is free, AI is paid, real run is paid and told apart, write is marked as writing data.
- **Automated as:** `test_tests_that_can_cost_money_are_told_apart_from_free_ones` (1 run(s))

## TC-DSH-017 - The reason of a skipped test is kept

- **Priority:** P2   **Type:** Dashboard
- **Module:** test_studio_dashboard_features
- **What it checks:** A skipped or known-issue test must say why, so the tester knows what to do.
- **Steps:**
  1. Give the plugin a skipped result and a known-issue result
- **Expected result:** The reason text is kept, without the Skipped prefix.
- **Automated as:** `test_the_reason_of_a_skipped_test_is_kept` (1 run(s))

## TC-DSH-018 - The cost switches of a run are always set and default to off

- **Priority:** P1   **Type:** Security
- **Module:** test_studio_dashboard_features
- **What it checks:** A Studio run can never spend money unless the tester switches it on for that run.
- **Steps:**
  1. Build the run switches with nothing on
  2. with AI on
  3. for the PDLC project
- **Expected result:** All three switches are 0 by default, only the chosen one becomes 1, and PDLC is untouched.
- **Automated as:** `test_the_cost_switches_of_a_run_are_always_set_and_default_to_off` (1 run(s))

## TC-DSH-019 - A report delete only removes listed studio reports

- **Priority:** P1   **Type:** Security
- **Module:** test_studio_dashboard_features
- **What it checks:** Deleting a written report must never reach any other file.
- **Steps:**
  1. Ask to delete README.md
  2. Ask with a ../ path trick
  3. Ask to delete a docs file that is not a Studio report
- **Expected result:** Every request is refused with 404 and no file disappears.
- **Automated as:** `test_a_report_delete_only_removes_listed_studio_reports` (4 run(s))

## TC-DSH-020 - Fail card names the place in the product

- **Priority:** P2   **Type:** Dashboard
- **Module:** test_studio_ui
- **What it checks:** A tester must see where in the product a bug is (the playbook step, the API call), not only where the test is written.
- **Steps:**
  1. Show the fail card for a playbook-step error
  2. for an API error
  3. for an error with no readable place
- **Expected result:** The card names the playbook, step and missing skill, or the API call and its answer, and shows no place when none can be read.
- **Automated as:** `test_fail_card_names_the_place_in_the_product` (1 run(s))

## TC-DSH-021 - Fail card gives steps to reproduce on the real site

- **Priority:** P2   **Type:** Dashboard
- **Module:** test_studio_ui
- **What it checks:** A tester can repeat a failure by hand on the real website, without reading code.
- **Steps:**
  1. Build the reproduce steps for a playbook-step error
  2. for an API error
  3. for a vague error
- **Expected result:** Playbook errors give menu steps with expected and found, API errors give the call, a curl example with a placeholder token and the expected and found status, and a vague error gives no invented steps.
- **Automated as:** `test_fail_card_gives_steps_to_reproduce_on_the_real_site` (1 run(s))

## TC-DSH-022 - Every fail card has a how to reproduce button

- **Priority:** P2   **Type:** Dashboard
- **Module:** test_studio_ui
- **What it checks:** Every failure can be repeated by hand: each fail card has a button that opens the steps, whether or not the error could be read.
- **Steps:**
  1. Build the card for a playbook error, an API error and an unknown error
  2. Press the button on the first
  3. Close it with Esc
  4. Open the unknown one
- **Expected result:** All three cards have the button, the popup shows the product place, the steps and what was found, Esc closes it, and the unknown error says no steps could be built.
- **Automated as:** `test_every_fail_card_has_a_how_to_reproduce_button` (1 run(s))

## TC-DSH-023 - The bug report text has the jira sections and no secret

- **Priority:** P2   **Type:** Dashboard
- **Module:** test_studio_ui
- **What it checks:** The copied bug report can be pasted into Jira as it is and never carries a secret.
- **Steps:**
  1. Build the bug report for a playbook failure with its test case
  2. Check each Jira section
  3. Check that no token is in it
  4. Build one for an unreadable error
- **Expected result:** Summary, type, priority, component, environment, labels, numbered steps, expected, actual, where in the product, evidence and technical details are all there, no token appears, and every report states its type.
- **Automated as:** `test_the_bug_report_text_has_the_jira_sections_and_no_secret` (1 run(s))

## TC-DSH-024 - How to reproduce can be read in hinglish and the copy stays english

- **Priority:** P3   **Type:** Dashboard
- **Module:** test_studio_ui
- **What it checks:** A tester who reads Hinglish understands the steps, while the report sent to the team stays in English.
- **Steps:**
  1. Build the steps in Hinglish and in English
  2. Open the popup in Hinglish
  3. Read the copy text
  4. Switch to English
- **Expected result:** Hinglish steps use words like kholo and karo with the same menu names, English steps do not, the heading hints show only in Hinglish, and the copied report is English.
- **Automated as:** `test_how_to_reproduce_can_be_read_in_hinglish_and_the_copy_stays_english` (1 run(s))

## TC-DSH-025 - The how to reproduce popup text is hinglish end to end

- **Priority:** P3   **Type:** Dashboard
- **Module:** test_studio_ui
- **What it checks:** The whole popup (title, steps, expected and actual result) can be read in Hinglish, not only the headings.
- **Steps:**
  1. Fetch a test case from the dashboard server
  2. Build the bug report in Hinglish
  3. Build it in English
  4. Compare the title, steps, expected and actual result
- **Expected result:** The Hinglish report uses the Hinglish test-case text and the Hinglish failure wording, and the English report is unchanged.
- **Automated as:** `test_the_how_to_reproduce_popup_text_is_hinglish_end_to_end` (1 run(s))

## TC-DSH-026 - Generated tests are collected for a project folder with a hyphen

- **Priority:** P1   **Type:** Dashboard
- **Module:** test_studio_dashboard_features
- **What it checks:** A project whose folder name has a hyphen (like elv-tender-ai) still gets its generated test cases collected.
- **Steps:**
  1. Make a folder with a hyphen in its name
  2. Put a common.py and a generated-style test in it
  3. Run pytest on the folder
- **Expected result:** The generated test is collected and passes; without the fix nothing is collected and the project shows no test cases.
- **Automated as:** `test_generated_tests_are_collected_for_a_project_folder_with_a_hyphen` (1 run(s))

## TC-FLW-001 - Add skill form validation unlocks only when filled

- **Priority:** P2   **Type:** Functional
- **Module:** test_flows
- **What it checks:** Add-skill submit unlocks only when filled.
- **Steps:**
  1. Open Add skill
  2. Check submit is disabled
  3. Fill the fields
- **Expected result:** Submit is disabled when empty, enabled when filled; never clicked.
- **Automated as:** `test_add_skill_form_validation_unlocks_only_when_filled` (1 run(s))

## TC-FLW-002 - Connectors project scope buttons

- **Priority:** P2   **Type:** Functional
- **Module:** test_flows
- **What it checks:** Project scope buttons change the connector view.
- **Steps:**
  1. Open Connectors
  2. Click each project scope button
- **Expected result:** The list updates for each scope.
- **Automated as:** `test_connectors_project_scope_buttons` (1 run(s))

## TC-FLW-003 - Connectors sort and group keep all

- **Priority:** P3   **Type:** Functional
- **Module:** test_flows
- **What it checks:** Sort/group never drop connectors.
- **Steps:**
  1. Open Connectors
  2. Apply each sort and group
- **Expected result:** The total number of connectors stays the same.
- **Automated as:** `test_connectors_sort_and_group_keep_all` (7 run(s))

## TC-FLW-004 - Connectors status and mode filters

- **Priority:** P3   **Type:** Functional
- **Module:** test_flows
- **What it checks:** Connector Status and Mode filters work.
- **Steps:**
  1. Open Connectors
  2. Apply Status and Mode filters
- **Expected result:** Results narrow correctly and can be reset.
- **Automated as:** `test_connectors_status_and_mode_filters` (7 run(s))

## TC-FLW-005 - Every connector card offers the four modes but none is clicked

- **Priority:** P2   **Type:** Functional
- **Module:** test_flows
- **What it checks:** Each connector offers four access modes.
- **Steps:**
  1. Open Connectors
  2. Inspect each card
- **Expected result:** Every card shows Off, Read-only, Draft-only and Write; none is clicked.
- **Automated as:** `test_every_connector_card_offers_the_four_modes_but_none_is_clicked` (1 run(s))

## TC-FLW-006 - Graph node click shows details

- **Priority:** P2   **Type:** Functional
- **Module:** test_flows
- **What it checks:** Clicking a graph node shows its details.
- **Steps:**
  1. Open Context graph
  2. Click a node on each tab
- **Expected result:** A detail panel for that node appears.
- **Automated as:** `test_graph_node_click_shows_details` (3 run(s))

## TC-FLW-007 - Graph tabs have different graphs

- **Priority:** P2   **Type:** Functional
- **Module:** test_flows
- **What it checks:** Each graph tab shows a different graph.
- **Steps:**
  1. Open Context graph
  2. Switch tabs
- **Expected result:** The graphs differ between tabs.
- **Automated as:** `test_graph_tabs_have_different_graphs` (1 run(s))

## TC-FLW-008 - Home attach opens file chooser and input rules

- **Priority:** P2   **Type:** Functional
- **Module:** test_flows
- **What it checks:** Home attach button offers a file chooser.
- **Steps:**
  1. Open Home
  2. Click Attach
- **Expected result:** A multi-file chooser opens accepting .pdf, .docx, .csv, .xlsx, .json.
- **Automated as:** `test_home_attach_opens_file_chooser_and_input_rules` (1 run(s))

## TC-FLW-009 - Home work box accepts multiline without sending

- **Priority:** P2   **Type:** Functional
- **Module:** test_flows
- **What it checks:** Work box accepts multi-line text.
- **Steps:**
  1. Type text
  2. Press Shift+Enter
  3. Type more
- **Expected result:** Text stays in the box on several lines; Send is enabled but never clicked.
- **Automated as:** `test_home_work_box_accepts_multiline_without_sending` (1 run(s))

## TC-FLW-010 - Inbox item opens its work item

- **Priority:** P2   **Type:** Functional
- **Module:** test_flows
- **What it checks:** An inbox item opens its work item.
- **Steps:**
  1. Open Inbox
  2. Click an item (mark-read request is blocked)
- **Expected result:** The matching work item page opens.
- **Automated as:** `test_inbox_item_opens_its_work_item` (1 run(s))

## TC-FLW-011 - Phone width menu opens navigation

- **Priority:** P2   **Type:** Functional
- **Module:** test_flows
- **What it checks:** Phone-size menu opens the navigation.
- **Steps:**
  1. Resize to 390 px wide
  2. Click the menu button
- **Expected result:** The navigation links appear.
- **Automated as:** `test_phone_width_menu_opens_navigation` (1 run(s))

## TC-FLW-012 - Playbook card opens detail and use for new work link points home

- **Priority:** P2   **Type:** Functional
- **Module:** test_flows
- **What it checks:** Playbook card opens details with working links.
- **Steps:**
  1. Open Playbooks
  2. Click a card
- **Expected result:** Detail shows a 'Use for new work' link to Home (#/?pb=) and an 'All playbooks' link.
- **Automated as:** `test_playbook_card_opens_detail_and_use_for_new_work_link_points_home` (1 run(s))

## TC-FLW-013 - Playbooks search with no match shows empty state and clears

- **Priority:** P3   **Type:** Functional
- **Module:** test_flows
- **What it checks:** Playbook search with no match shows an empty state.
- **Steps:**
  1. Search for nonsense
  2. Clear the search
- **Expected result:** Empty message appears, then the full list returns.
- **Automated as:** `test_playbooks_search_with_no_match_shows_empty_state_and_clears` (1 run(s))

## TC-FLW-014 - Playbooks single filter narrows or keeps

- **Priority:** P3   **Type:** Functional
- **Module:** test_flows
- **What it checks:** Playbook filters behave.
- **Steps:**
  1. Apply Category, Status and Regulation filters one by one
- **Expected result:** Total narrows or stays the same, never grows.
- **Automated as:** `test_playbooks_single_filter_narrows_or_keeps` (11 run(s))

## TC-FLW-015 - Playbooks sort and group keep every playbook

- **Priority:** P3   **Type:** Functional
- **Module:** test_flows
- **What it checks:** Playbook sort/group keep every playbook.
- **Steps:**
  1. Apply each sort and group
- **Expected result:** The number of playbooks is unchanged.
- **Automated as:** `test_playbooks_sort_and_group_keep_every_playbook` (7 run(s))

## TC-FLW-016 - Register connector external agent form fields

- **Priority:** P2   **Type:** Functional
- **Module:** test_flows
- **What it checks:** Register external agent form has its fields.
- **Steps:**
  1. Open Register connector
  2. Choose external agent / MCP
- **Expected result:** The expected fields appear; nothing is submitted.
- **Automated as:** `test_register_connector_external_agent_form_fields` (1 run(s))

## TC-FLW-017 - Skill search no match

- **Priority:** P3   **Type:** Functional
- **Module:** test_flows
- **What it checks:** Skill search with no match.
- **Steps:**
  1. Search for nonsense in Skills
- **Expected result:** Empty state is shown.
- **Automated as:** `test_skill_search_no_match` (1 run(s))

## TC-FLW-018 - Skills single filter narrows or keeps

- **Priority:** P3   **Type:** Functional
- **Module:** test_flows
- **What it checks:** Skill filters behave.
- **Steps:**
  1. Apply Agent, Data, Connector and Retrieval filters
- **Expected result:** Total narrows or stays the same.
- **Automated as:** `test_skills_single_filter_narrows_or_keeps` (11 run(s))

## TC-FLW-019 - Skills sort and group keep every skill

- **Priority:** P3   **Type:** Functional
- **Module:** test_flows
- **What it checks:** Skill sort/group keep every skill.
- **Steps:**
  1. Apply each sort and group
- **Expected result:** Skill count unchanged.
- **Automated as:** `test_skills_sort_and_group_keep_every_skill` (6 run(s))

## TC-FLW-020 - Steering edit mode changes are discarded by cancel

- **Priority:** P2   **Type:** Functional
- **Module:** test_flows
- **What it checks:** Cancel discards steering edits.
- **Steps:**
  1. Edit mode
  2. Add and remove a guardrail, edit, reorder
  3. Click Cancel
- **Expected result:** Original steering is back; nothing saved.
- **Automated as:** `test_steering_edit_mode_changes_are_discarded_by_cancel` (1 run(s))

## TC-FLW-021 - Steering floor and decision type controls

- **Priority:** P2   **Type:** Functional
- **Module:** test_flows
- **What it checks:** Floor and decision-type controls respond.
- **Steps:**
  1. Edit mode
  2. Change floor and decision types
- **Expected result:** Controls respond; nothing is saved.
- **Automated as:** `test_steering_floor_and_decision_type_controls` (1 run(s))

## TC-FLW-022 - Switching organisation changes the projects

- **Priority:** P2   **Type:** Functional
- **Module:** test_flows
- **What it checks:** Switching organisation changes projects.
- **Steps:**
  1. Pick another organisation
- **Expected result:** The project list changes to that organisation's projects.
- **Automated as:** `test_switching_organisation_changes_the_projects` (1 run(s))

## TC-FLW-023 - Switching project updates the page

- **Priority:** P2   **Type:** Functional
- **Module:** test_flows
- **What it checks:** Switching project updates the page.
- **Steps:**
  1. Open the project switcher
  2. Pick each of 8 projects
- **Expected result:** The page heading shows the chosen project.
- **Automated as:** `test_switching_project_updates_the_page` (8 run(s))

## TC-FLW-024 - Team add member dialog choices

- **Priority:** P3   **Type:** Functional
- **Module:** test_flows
- **What it checks:** Add-member dialog choices work.
- **Steps:**
  1. Open Add member
  2. Choose roles
- **Expected result:** Choosing a role enables Add; never clicked.
- **Automated as:** `test_team_add_member_dialog_choices` (1 run(s))

## TC-FLW-025 - Team filters

- **Priority:** P3   **Type:** Functional
- **Module:** test_flows
- **What it checks:** Team Role and Availability filters work.
- **Steps:**
  1. Apply each filter
- **Expected result:** Member list narrows correctly.
- **Automated as:** `test_team_filters` (5 run(s))

## TC-FLW-026 - Team sort by most roles

- **Priority:** P3   **Type:** Functional
- **Module:** test_flows
- **What it checks:** Team can be sorted by most roles.
- **Steps:**
  1. Choose sort 'Most roles'
- **Expected result:** Members with most roles come first.
- **Automated as:** `test_team_sort_by_most_roles` (1 run(s))

## TC-FLW-027 - Team what if simulator responds to a fact

- **Priority:** P2   **Type:** Functional
- **Module:** test_flows
- **What it checks:** What-if simulator reacts to a fact.
- **Steps:**
  1. Open the simulator
  2. Enter a fact (e.g. an RBI fact)
- **Expected result:** Simulator output changes accordingly.
- **Automated as:** `test_team_what_if_simulator_responds_to_a_fact` (1 run(s))

## TC-FLW-028 - Traces filters add up

- **Priority:** P2   **Type:** Functional
- **Module:** test_flows
- **What it checks:** Trace filters add up.
- **Steps:**
  1. Open Traces
  2. Count All, Model calls and Tool calls
- **Expected result:** Model + Tool equals All.
- **Automated as:** `test_traces_filters_add_up` (1 run(s))

## TC-FLW-029 - Traces scope and run filter

- **Priority:** P3   **Type:** Functional
- **Module:** test_flows
- **What it checks:** Trace scope and run filter work.
- **Steps:**
  1. Change scope
  2. Pick a run
- **Expected result:** The list narrows accordingly.
- **Automated as:** `test_traces_scope_and_run_filter` (1 run(s))

## TC-FLW-030 - Work item page shows steps and artifacts

- **Priority:** P2   **Type:** Functional
- **Module:** test_flows
- **What it checks:** Work item shows its steps and artifacts.
- **Steps:**
  1. Open a work item
- **Expected result:** Steps and artifacts are listed.
- **Automated as:** `test_work_item_page_shows_steps_and_artifacts` (1 run(s))

## TC-HOM-001 - Home loads with correct title

- **Priority:** P1   **Type:** Functional
- **Module:** test_home
- **What it checks:** Home page loads with the right title.
- **Steps:**
  1. Open the home page
  2. Read the title and heading
- **Expected result:** Title equals the expected title in test data and the heading is visible.
- **Automated as:** `test_home_loads_with_correct_title` (1 run(s))

## TC-HOM-002 - No login gate on staging

- **Priority:** P1   **Type:** Functional
- **Module:** test_home
- **What it checks:** Staging has no login wall.
- **Steps:**
  1. Open the home page
  2. Look for a password field
- **Expected result:** No password field exists.
- **Automated as:** `test_no_login_gate_on_staging` (1 run(s))

## TC-HOM-003 - Empty work input keeps send disabled

- **Priority:** P1   **Type:** Functional
- **Module:** test_home_controls
- **What it checks:** Send stays disabled with an empty work box.
- **Steps:**
  1. Open Home
  2. Leave the box empty
- **Expected result:** The Send button is disabled.
- **Automated as:** `test_empty_work_input_keeps_send_disabled` (1 run(s))

## TC-HOM-004 - Project switcher lists projects

- **Priority:** P2   **Type:** Functional
- **Module:** test_home_controls
- **What it checks:** Home project switcher lists projects.
- **Steps:**
  1. Open the project switcher
- **Expected result:** It lists projects including 'Banking Loan Management System'.
- **Automated as:** `test_project_switcher_lists_projects` (1 run(s))

## TC-HOM-005 - Typing enables send and clearing disables

- **Priority:** P1   **Type:** Functional
- **Module:** test_home_controls
- **What it checks:** Send follows the work box content.
- **Steps:**
  1. Type text
  2. Clear the box
- **Expected result:** Send enables when typing, disables when cleared; never clicked.
- **Automated as:** `test_typing_enables_send_and_clearing_disables` (1 run(s))

## TC-HOM-006 - User switcher changes viewer

- **Priority:** P2   **Type:** Functional
- **Module:** test_home_controls
- **What it checks:** User switcher changes the viewer.
- **Steps:**
  1. Open the user switcher
  2. Choose another user
- **Expected result:** The viewer shown changes.
- **Automated as:** `test_user_switcher_changes_viewer` (1 run(s))

## TC-MOD-001 - Agents table has effort controls

- **Priority:** P2   **Type:** Functional
- **Module:** test_modules
- **What it checks:** Agents table shows agents and controls.
- **Steps:**
  1. Open Agents
- **Expected result:** At least 6 rows, Orchestrator shows 'High' effort, add-external-agent button exists.
- **Automated as:** `test_agents_table_has_effort_controls` (1 run(s))

## TC-MOD-002 - Apps popup offers jira and ide

- **Priority:** P2   **Type:** Functional
- **Module:** test_modules
- **What it checks:** Apps popup lists integrations.
- **Steps:**
  1. Click the apps icon
- **Expected result:** Jira and IDE options appear.
- **Automated as:** `test_apps_popup_offers_jira_and_ide` (1 run(s))

## TC-MOD-003 - Audit log table

- **Priority:** P2   **Type:** Functional
- **Module:** test_modules
- **What it checks:** Audit log has the right columns and rows.
- **Steps:**
  1. Open Audit log
- **Expected result:** Expected columns and rows are shown.
- **Automated as:** `test_audit_log_table` (1 run(s))

## TC-MOD-004 - Connectors search and filters

- **Priority:** P3   **Type:** Functional
- **Module:** test_modules
- **What it checks:** Connector search and filters work.
- **Steps:**
  1. Search and filter on Connectors
- **Expected result:** Results narrow accordingly.
- **Automated as:** `test_connectors_search_and_filters` (1 run(s))

## TC-MOD-005 - Context graph tabs

- **Priority:** P3   **Type:** Functional
- **Module:** test_modules
- **What it checks:** Context graph tabs show their graph.
- **Steps:**
  1. Open Context graph
  2. Switch tabs
- **Expected result:** Size text and Zoom in control appear on each tab.
- **Automated as:** `test_context_graph_tabs` (3 run(s))

## TC-MOD-006 - Cost and savings page

- **Priority:** P2   **Type:** Functional
- **Module:** test_modules
- **What it checks:** Cost & savings page shows its sections.
- **Steps:**
  1. Open Cost & savings
- **Expected result:** All sections are present.
- **Automated as:** `test_cost_and_savings_page` (1 run(s))

## TC-MOD-007 - Developer access dialog

- **Priority:** P3   **Type:** Functional
- **Module:** test_modules
- **What it checks:** Developer access dialog works.
- **Steps:**
  1. Open Developer access
- **Expected result:** MCP URL and IDE buttons are shown.
- **Automated as:** `test_developer_access_dialog` (1 run(s))

## TC-MOD-008 - Every persona can open inbox and team

- **Priority:** P1   **Type:** Functional
- **Module:** test_modules
- **What it checks:** Every persona can open Inbox and Team.
- **Steps:**
  1. For each of 20 personas open Inbox and Team
- **Expected result:** No page errors.
- **Automated as:** `test_every_persona_can_open_inbox_and_team` (20 run(s))

## TC-MOD-009 - Inbox all tab lists notifications

- **Priority:** P2   **Type:** Functional
- **Module:** test_modules
- **What it checks:** Inbox 'All' tab lists notifications.
- **Steps:**
  1. Open Inbox
  2. Click All
- **Expected result:** Notifications are listed.
- **Automated as:** `test_inbox_all_tab_lists_notifications` (1 run(s))

## TC-MOD-010 - Inbox tabs and actions

- **Priority:** P2   **Type:** Functional
- **Module:** test_modules
- **What it checks:** Inbox tabs exist.
- **Steps:**
  1. Open Inbox
- **Expected result:** 'Needs you' and 'All' tabs are present.
- **Automated as:** `test_inbox_tabs_and_actions` (1 run(s))

## TC-MOD-011 - Model gateway tiers and routing

- **Priority:** P2   **Type:** Functional
- **Module:** test_modules
- **What it checks:** Model gateway shows tiers and routing.
- **Steps:**
  1. Open Models
- **Expected result:** Tiers and routing sections appear.
- **Automated as:** `test_model_gateway_tiers_and_routing` (1 run(s))

## TC-MOD-012 - New project wizard requires name

- **Priority:** P1   **Type:** Functional
- **Module:** test_modules
- **What it checks:** New-project wizard needs a name.
- **Steps:**
  1. Open New project
  2. Leave name empty
  3. Type a name
- **Expected result:** Next is disabled when empty and enabled when filled; never clicked.
- **Automated as:** `test_new_project_wizard_requires_name` (1 run(s))

## TC-MOD-013 - Organisation switcher lists every organisation

- **Priority:** P2   **Type:** Functional
- **Module:** test_modules
- **What it checks:** Organisation switcher lists all organisations.
- **Steps:**
  1. Open the organisation switcher
- **Expected result:** Every organisation is listed.
- **Automated as:** `test_organisation_switcher_lists_every_organisation` (1 run(s))

## TC-MOD-014 - Persona switch changes inbox owner

- **Priority:** P2   **Type:** Functional
- **Module:** test_modules
- **What it checks:** Switching persona changes the inbox owner.
- **Steps:**
  1. Switch persona
  2. Open Inbox
- **Expected result:** Inbox owner changes.
- **Automated as:** `test_persona_switch_changes_inbox_owner` (1 run(s))

## TC-MOD-015 - Playbook detail tabs

- **Priority:** P3   **Type:** Functional
- **Module:** test_modules
- **What it checks:** Playbook detail tabs open.
- **Steps:**
  1. Open a playbook
  2. Click Flow, Skills, Evaluation
- **Expected result:** Each tab shows; Evaluate is not clicked.
- **Automated as:** `test_playbook_detail_tabs` (1 run(s))

## TC-MOD-016 - Playbook flow diagram renders on medium screen

- **Priority:** P3   **Type:** Functional
- **Module:** test_modules
- **What it checks:** Flow diagram renders on a 1026 px screen (known bug, xfail).
- **Steps:**
  1. Resize to 1026 px
  2. Open playbook Flow
- **Expected result:** Diagram should render; currently fails (KNOWN BUG).
- **Automated as:** `test_playbook_flow_diagram_renders_on_medium_screen` (1 run(s))

## TC-MOD-017 - Playbooks list and search

- **Priority:** P3   **Type:** Functional
- **Module:** test_modules
- **What it checks:** Playbook list and search.
- **Steps:**
  1. Open Playbooks
  2. Search
- **Expected result:** At least 5 cards; search narrows the list.
- **Automated as:** `test_playbooks_list_and_search` (1 run(s))

## TC-MOD-018 - Project overview regulations and live services

- **Priority:** P2   **Type:** Functional
- **Module:** test_modules
- **What it checks:** Project overview shows tags and tabs.
- **Steps:**
  1. Open a project
- **Expected result:** Title, regulation and service tags and the In progress / Finished / All tabs appear.
- **Automated as:** `test_project_overview_regulations_and_live_services` (1 run(s))

## TC-MOD-019 - Project settings dialog opens and closes without saving

- **Priority:** P3   **Type:** Functional
- **Module:** test_modules
- **What it checks:** Project settings opens and closes.
- **Steps:**
  1. Open Project settings
  2. Close
- **Expected result:** Industries and GitHub are shown; nothing saved.
- **Automated as:** `test_project_settings_dialog_opens_and_closes_without_saving` (1 run(s))

## TC-MOD-020 - Project switcher lists the organisations projects

- **Priority:** P2   **Type:** Functional
- **Module:** test_modules
- **What it checks:** Switcher lists the organisation's projects.
- **Steps:**
  1. Open the project switcher
- **Expected result:** Projects of the organisation appear.
- **Automated as:** `test_project_switcher_lists_the_organisations_projects` (1 run(s))

## TC-MOD-021 - Project triggers are listed not fired

- **Priority:** P2   **Type:** Functional
- **Module:** test_modules
- **What it checks:** Triggers are listed, never fired.
- **Steps:**
  1. Open project triggers
- **Expected result:** 2 'Simulate event' and 1 'Run now' are shown; none clicked.
- **Automated as:** `test_project_triggers_are_listed_not_fired` (1 run(s))

## TC-MOD-022 - Skill detail dialog

- **Priority:** P3   **Type:** Functional
- **Module:** test_modules
- **What it checks:** Skill detail dialog shows its content.
- **Steps:**
  1. Open 'Task & sprint planning'
- **Expected result:** Prompt, Org guardrails and promptfoo sections appear.
- **Automated as:** `test_skill_detail_dialog` (1 run(s))

## TC-MOD-023 - Skill library lists skills

- **Priority:** P2   **Type:** Functional
- **Module:** test_modules
- **What it checks:** Skill library lists skills.
- **Steps:**
  1. Open Skills
- **Expected result:** At least 10 cards and an Add skill button.
- **Automated as:** `test_skill_library_lists_skills` (1 run(s))

## TC-MOD-024 - Steering design decisions tab

- **Priority:** P3   **Type:** Functional
- **Module:** test_modules
- **What it checks:** Design decisions tab shows decisions.
- **Steps:**
  1. Open Steering
  2. Design decisions
- **Expected result:** D1 and 'Agent pick' appear.
- **Automated as:** `test_steering_design_decisions_tab` (1 run(s))

## TC-MOD-025 - Steering files open

- **Priority:** P2   **Type:** Functional
- **Module:** test_modules
- **What it checks:** Steering files open.
- **Steps:**
  1. Click each of the 7 steering file buttons
- **Expected result:** Each becomes pressed (aria-pressed) and shows content.
- **Automated as:** `test_steering_files_open` (7 run(s))

## TC-MOD-026 - Steering precedence and guardrails

- **Priority:** P2   **Type:** Functional
- **Module:** test_modules
- **What it checks:** Steering shows heading and guardrails.
- **Steps:**
  1. Open Steering
- **Expected result:** Heading, precedence and guardrails are visible.
- **Automated as:** `test_steering_precedence_and_guardrails` (1 run(s))

## TC-MOD-027 - Suggestion chip fills work box

- **Priority:** P2   **Type:** Functional
- **Module:** test_modules
- **What it checks:** A suggestion chip fills the work box. AI (paid, off by default) - runs only with -m ai_e2e - it calls POST /api/intake.
- **Steps:**
  1. Open Home
  2. Click a suggestion chip
- **Expected result:** The chip text appears in the work box. Deselected by default because the backend call may be paid.
- **Automated as:** `test_suggestion_chip_fills_work_box` (AI (paid, off by default))

## TC-MOD-028 - Team permissions and members

- **Priority:** P2   **Type:** Functional
- **Module:** test_modules
- **What it checks:** Team page shows permissions and members.
- **Steps:**
  1. Open Team
- **Expected result:** Permissions, members, add-member button and people count appear.
- **Automated as:** `test_team_permissions_and_members` (1 run(s))

## TC-MOD-029 - Team search filters members

- **Priority:** P3   **Type:** Functional
- **Module:** test_modules
- **What it checks:** Team search filters members.
- **Steps:**
  1. Type in the team search
- **Expected result:** List narrows to matches.
- **Automated as:** `test_team_search_filters_members` (1 run(s))

## TC-MOD-030 - Traces page filters

- **Priority:** P3   **Type:** Functional
- **Module:** test_modules
- **What it checks:** Traces filters exist.
- **Steps:**
  1. Open Traces
  2. Use All, Model calls, Tool calls
- **Expected result:** Filters work and a Cost column is shown.
- **Automated as:** `test_traces_page_filters` (1 run(s))

## TC-MOD-031 - Value dashboard metrics

- **Priority:** P2   **Type:** Functional
- **Module:** test_modules
- **What it checks:** Value dashboard shows its metrics.
- **Steps:**
  1. Open Value dashboard
- **Expected result:** Each metric is present.
- **Automated as:** `test_value_dashboard_metrics` (6 run(s))

## TC-NAV-001 - Sidebar navigation

- **Priority:** P1   **Type:** Navigation
- **Module:** test_navigation
- **What it checks:** Every sidebar link goes to its page.
- **Steps:**
  1. Click each link from test_data/navigation.json
- **Expected result:** URL ends with the route and the page heading is visible.
- **Automated as:** `test_sidebar_navigation` (15 run(s))

## TC-QLT-001 - Every button and link has an accessible name

- **Priority:** P2   **Type:** Accessibility
- **Module:** test_site_health
- **What it checks:** Buttons and links have names for screen readers.
- **Steps:**
  1. Open each route
  2. Check every button and link
- **Expected result:** Each has an accessible name.
- **Automated as:** `test_every_button_and_link_has_an_accessible_name` (18 run(s))

## TC-QLT-002 - Every form field has a label

- **Priority:** P2   **Type:** Accessibility
- **Module:** test_site_health
- **What it checks:** Form fields are labelled.
- **Steps:**
  1. Open each route
  2. Check each field
- **Expected result:** Each has a label.
- **Automated as:** `test_every_form_field_has_a_label` (18 run(s))

## TC-QLT-003 - Images have alt text

- **Priority:** P2   **Type:** Accessibility
- **Module:** test_site_health
- **What it checks:** Images have alt text.
- **Steps:**
  1. Open each route
  2. Check images
- **Expected result:** Every image has alt text.
- **Automated as:** `test_images_have_alt_text` (18 run(s))

## TC-QLT-004 - Keyboard escape closes dialogs

- **Priority:** P3   **Type:** Accessibility
- **Module:** test_site_health
- **What it checks:** Escape closes dialogs.
- **Steps:**
  1. Open Project settings
  2. Press Escape
- **Expected result:** The dialog closes.
- **Automated as:** `test_keyboard_escape_closes_dialogs` (1 run(s))

## TC-QLT-005 - Keyboard tab reaches navigation and shows focus

- **Priority:** P3   **Type:** Accessibility
- **Module:** test_site_health
- **What it checks:** Keyboard Tab reaches many controls.
- **Steps:**
  1. Press Tab 14 times
- **Expected result:** At least 8 distinct controls get focus.
- **Automated as:** `test_keyboard_tab_reaches_navigation_and_shows_focus` (1 run(s))

## TC-QLT-006 - Page basics title lang single h1

- **Priority:** P2   **Type:** SEO / Basics
- **Module:** test_site_health
- **What it checks:** Page basics are present.
- **Steps:**
  1. Open each route
- **Expected result:** Title, lang attribute and a visible h1 exist.
- **Automated as:** `test_page_basics_title_lang_single_h1` (18 run(s))

## TC-QLT-007 - Page has no console or network errors

- **Priority:** P1   **Type:** Quality
- **Module:** test_site_health
- **What it checks:** No browser errors on any page.
- **Steps:**
  1. Open each route
  2. Watch console and network
- **Expected result:** No console, network or JavaScript errors and no blocked writes.
- **Automated as:** `test_page_has_no_console_or_network_errors` (18 run(s))

# Prompt test cases (run from the dashboard Prompt lab)

Each case sends one prompt through the real PDLC cycle. They are paid/AI runs and are never part of the normal test run.

| ID | Priority | Title | Project | Must stop at | Must contain | Cost limit |
|---|---|---|---|---|---|---|
| TC-AI-002 | P2 | EMI request reaches product gate | site default | Prioritised? | EMI | 20.0 |

## TC-AI-002 - EMI request reaches product gate

- **Prompt:** Show the EMI breakdown on the loan statement
- **Steps:** 1. Open the site and pick the project. 2. Send the prompt. 3. Wait for the site's plan and press Kick off. 4. Follow the work item step by step (the tool never approves a gate).
- **Expected result:** the site understands the prompt, a work item is created, the cycle stops at "Prioritised?", the result contains: EMI, total cost stays under 20.0.
