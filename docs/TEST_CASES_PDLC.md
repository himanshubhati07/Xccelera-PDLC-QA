# Test case catalogue - Xccelera AI PDLC Suite

Priority: **P1** critical (must always pass), **P2** high, **P3** medium. Run only critical tests: `pytest -m p1`.

| ID | Module | Priority | Type | Title | Runs |
|---|---|---|---|---|---|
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
| TC-MOD-027 | ? | P2 | Functional | Suggestion chip fills work box | 0 |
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

## TC-API-001 - Api sends no secret looking values

- **Priority:** P1   **Type:** Security
- **Module:** test_api
- **What it checks:** Cheap safety net: nothing in the public JSON should look like a key, token or password.
- **Automated as:** `test_api_sends_no_secret_looking_values` (1 run(s))

## TC-API-002 - Connector count matches between platform and connectors list

- **Priority:** P2   **Type:** API
- **Module:** test_api
- **What it checks:** Connector count matches between platform and connectors list
- **Automated as:** `test_connector_count_matches_between_platform_and_connectors_list` (1 run(s))

## TC-API-003 - Cost numbers add up

- **Priority:** P1   **Type:** API
- **Module:** test_api
- **What it checks:** Cost numbers add up
- **Automated as:** `test_cost_numbers_add_up` (1 run(s))

## TC-API-004 - Endpoint answers quickly with expected fields

- **Priority:** P1   **Type:** API
- **Module:** test_api
- **What it checks:** Endpoint answers quickly with expected fields
- **Automated as:** `test_endpoint_answers_quickly_with_expected_fields` (19 run(s))

## TC-API-005 - Every work item belongs to a known project

- **Priority:** P1   **Type:** API
- **Module:** test_api
- **What it checks:** Every work item belongs to a known project
- **Automated as:** `test_every_work_item_belongs_to_a_known_project` (1 run(s))

## TC-API-006 - Steering document is complete

- **Priority:** P2   **Type:** API
- **Module:** test_api
- **What it checks:** Steering document is complete
- **Automated as:** `test_steering_document_is_complete` (1 run(s))

## TC-API-007 - Ui agent names all exist in api

- **Priority:** P2   **Type:** Data consistency
- **Module:** test_api
- **What it checks:** Ui agent names all exist in api
- **Automated as:** `test_ui_agent_names_all_exist_in_api` (1 run(s))

## TC-API-008 - Ui audit rows match api for the current organisation

- **Priority:** P2   **Type:** Data consistency
- **Module:** test_api
- **What it checks:** Ui audit rows match api for the current organisation
- **Automated as:** `test_ui_audit_rows_match_api_for_the_current_organisation` (1 run(s))

## TC-API-009 - Ui connector total equals api

- **Priority:** P2   **Type:** Data consistency
- **Module:** test_api
- **What it checks:** Ui connector total equals api
- **Automated as:** `test_ui_connector_total_equals_api` (1 run(s))

## TC-API-010 - Ui cost numbers equal api

- **Priority:** P1   **Type:** Data consistency
- **Module:** test_api
- **What it checks:** Reads the API before and after the screen; the shown number must lie between them
- **Automated as:** `test_ui_cost_numbers_equal_api` (1 run(s))

## TC-API-011 - Ui graph size equals api

- **Priority:** P2   **Type:** Data consistency
- **Module:** test_api
- **What it checks:** Ui graph size equals api
- **Automated as:** `test_ui_graph_size_equals_api` (1 run(s))

## TC-API-012 - Ui organisations and projects equal api

- **Priority:** P2   **Type:** Data consistency
- **Module:** test_api
- **What it checks:** Ui organisations and projects equal api
- **Automated as:** `test_ui_organisations_and_projects_equal_api` (1 run(s))

## TC-API-013 - Ui playbook total equals api for the current organisation

- **Priority:** P2   **Type:** Data consistency
- **Module:** test_api
- **What it checks:** 30 playbooks exist in the backend, but the default organisation must show only its own (org == None).
- **Automated as:** `test_ui_playbook_total_equals_api_for_the_current_organisation` (1 run(s))

## TC-API-014 - Ui skill names all exist in api

- **Priority:** P2   **Type:** Data consistency
- **Module:** test_api
- **What it checks:** Ui skill names all exist in api
- **Automated as:** `test_ui_skill_names_all_exist_in_api` (1 run(s))

## TC-API-015 - Ui steering matches api

- **Priority:** P2   **Type:** Data consistency
- **Module:** test_api
- **What it checks:** Ui steering matches api
- **Automated as:** `test_ui_steering_matches_api` (1 run(s))

## TC-API-016 - Ui team size equals api

- **Priority:** P2   **Type:** Data consistency
- **Module:** test_api
- **What it checks:** Ui team size equals api
- **Automated as:** `test_ui_team_size_equals_api` (1 run(s))

## TC-API-017 - Ui value dashboard numbers equal api

- **Priority:** P1   **Type:** Data consistency
- **Module:** test_api
- **What it checks:** Ui value dashboard numbers equal api
- **Automated as:** `test_ui_value_dashboard_numbers_equal_api` (1 run(s))

## TC-API-018 - Ui viewing as lists known people only

- **Priority:** P2   **Type:** Data consistency
- **Module:** test_api
- **What it checks:** Ui viewing as lists known people only
- **Automated as:** `test_ui_viewing_as_lists_known_people_only` (1 run(s))

## TC-API-019 - Ui work items in progress equals api

- **Priority:** P2   **Type:** Data consistency
- **Module:** test_api
- **What it checks:** Ui work items in progress equals api
- **Automated as:** `test_ui_work_items_in_progress_equals_api` (1 run(s))

## TC-API-020 - Unknown api route is a clean 404 not a server error

- **Priority:** P2   **Type:** API
- **Module:** test_api
- **What it checks:** Unknown api route is a clean 404 not a server error
- **Automated as:** `test_unknown_api_route_is_a_clean_404_not_a_server_error` (1 run(s))

## TC-CTL-001 - Add member dialog validation

- **Priority:** P3   **Type:** UI controls
- **Module:** test_every_control
- **What it checks:** Add member dialog validation
- **Automated as:** `test_add_member_dialog_validation` (1 run(s))

## TC-CTL-002 - Add skill dialog

- **Priority:** P3   **Type:** UI controls
- **Module:** test_every_control
- **What it checks:** Add skill dialog
- **Automated as:** `test_add_skill_dialog` (1 run(s))

## TC-CTL-003 - Agent model dialog

- **Priority:** P3   **Type:** UI controls
- **Module:** test_every_control
- **What it checks:** Agent model dialog
- **Automated as:** `test_agent_model_dialog` (1 run(s))

## TC-CTL-004 - Context graph controls and search

- **Priority:** P3   **Type:** UI controls
- **Module:** test_every_control
- **What it checks:** Context graph controls and search
- **Automated as:** `test_context_graph_controls_and_search` (1 run(s))

## TC-CTL-005 - Every internal link opens

- **Priority:** P3   **Type:** UI controls
- **Module:** test_every_control
- **What it checks:** Every internal link opens
- **Automated as:** `test_every_internal_link_opens` (4 run(s))

## TC-CTL-006 - Every safe button works

- **Priority:** P3   **Type:** UI controls
- **Module:** test_every_control
- **What it checks:** Every safe button works
- **Automated as:** `test_every_safe_button_works` (18 run(s))

## TC-CTL-007 - New project wizard step two is reachable

- **Priority:** P3   **Type:** UI controls
- **Module:** test_every_control
- **What it checks:** New project wizard step two is reachable
- **Automated as:** `test_new_project_wizard_step_two_is_reachable` (1 run(s))

## TC-CTL-008 - Playbook evaluation and skills tabs

- **Priority:** P3   **Type:** UI controls
- **Module:** test_every_control
- **What it checks:** Playbook evaluation and skills tabs
- **Automated as:** `test_playbook_evaluation_and_skills_tabs` (1 run(s))

## TC-CTL-009 - Register connector dialog tabs

- **Priority:** P3   **Type:** UI controls
- **Module:** test_every_control
- **What it checks:** Register connector dialog tabs
- **Automated as:** `test_register_connector_dialog_tabs` (1 run(s))

## TC-CTL-010 - Sidebar and topbar controls

- **Priority:** P3   **Type:** UI controls
- **Module:** test_every_control
- **What it checks:** Sidebar and topbar controls
- **Automated as:** `test_sidebar_and_topbar_controls` (1 run(s))

## TC-CTL-011 - Steering edit mode opens and cancels

- **Priority:** P3   **Type:** UI controls
- **Module:** test_every_control
- **What it checks:** Steering edit mode opens and cancels
- **Automated as:** `test_steering_edit_mode_opens_and_cancels` (1 run(s))

## TC-CTL-012 - Team role and rule editors open

- **Priority:** P3   **Type:** UI controls
- **Module:** test_every_control
- **What it checks:** Team role and rule editors open
- **Automated as:** `test_team_role_and_rule_editors_open` (1 run(s))

## TC-CTL-013 - Trace row detail

- **Priority:** P3   **Type:** UI controls
- **Module:** test_every_control
- **What it checks:** Trace row detail
- **Automated as:** `test_trace_row_detail` (1 run(s))

## TC-CTL-014 - Work item page tabs

- **Priority:** P3   **Type:** UI controls
- **Module:** test_every_control
- **What it checks:** Finished ticket (ACME-101) ka page: har tab khulta hai, Message box disabled/enabled check, kuch bheja nahi.
- **Automated as:** `test_work_item_page_tabs` (1 run(s))

## TC-DSH-001 - Dashboard defines every function it needs

- **Priority:** P3   **Type:** Dashboard
- **Module:** test_studio_ui
- **What it checks:** Dashboard defines every function it needs
- **Automated as:** `test_dashboard_defines_every_function_it_needs` (1 run(s))

## TC-DSH-002 - Dashboard loads without javascript errors

- **Priority:** P3   **Type:** Dashboard
- **Module:** test_studio_ui
- **What it checks:** Dashboard loads without javascript errors
- **Automated as:** `test_dashboard_loads_without_javascript_errors` (1 run(s))

## TC-DSH-003 - Failure reasons are explained in plain language

- **Priority:** P3   **Type:** Dashboard
- **Module:** test_studio_ui
- **What it checks:** Failure reasons are explained in plain language
- **Automated as:** `test_failure_reasons_are_explained_in_plain_language` (15 run(s))

## TC-DSH-004 - Project card click opens the project

- **Priority:** P3   **Type:** Dashboard
- **Module:** test_studio_ui
- **What it checks:** Project card click opens the project
- **Automated as:** `test_project_card_click_opens_the_project` (1 run(s))

## TC-DSH-005 - Result tabs switch

- **Priority:** P3   **Type:** Dashboard
- **Module:** test_studio_ui
- **What it checks:** Result tabs switch
- **Automated as:** `test_result_tabs_switch` (1 run(s))

## TC-DSH-006 - Sidebar views switch

- **Priority:** P3   **Type:** Dashboard
- **Module:** test_studio_ui
- **What it checks:** Sidebar views switch
- **Automated as:** `test_sidebar_views_switch` (3 run(s))

## TC-DSH-007 - Unknown error falls back gracefully

- **Priority:** P3   **Type:** Dashboard
- **Module:** test_studio_ui
- **What it checks:** Unknown error falls back gracefully
- **Automated as:** `test_unknown_error_falls_back_gracefully` (1 run(s))

## TC-FLW-001 - Add skill form validation unlocks only when filled

- **Priority:** P2   **Type:** Functional
- **Module:** test_flows
- **What it checks:** Add skill form validation unlocks only when filled
- **Automated as:** `test_add_skill_form_validation_unlocks_only_when_filled` (1 run(s))

## TC-FLW-002 - Connectors project scope buttons

- **Priority:** P2   **Type:** Functional
- **Module:** test_flows
- **What it checks:** Connectors project scope buttons
- **Automated as:** `test_connectors_project_scope_buttons` (1 run(s))

## TC-FLW-003 - Connectors sort and group keep all

- **Priority:** P3   **Type:** Functional
- **Module:** test_flows
- **What it checks:** Connectors sort and group keep all
- **Automated as:** `test_connectors_sort_and_group_keep_all` (7 run(s))

## TC-FLW-004 - Connectors status and mode filters

- **Priority:** P3   **Type:** Functional
- **Module:** test_flows
- **What it checks:** Connectors status and mode filters
- **Automated as:** `test_connectors_status_and_mode_filters` (7 run(s))

## TC-FLW-005 - Every connector card offers the four modes but none is clicked

- **Priority:** P2   **Type:** Functional
- **Module:** test_flows
- **What it checks:** Every connector card offers the four modes but none is clicked
- **Automated as:** `test_every_connector_card_offers_the_four_modes_but_none_is_clicked` (1 run(s))

## TC-FLW-006 - Graph node click shows details

- **Priority:** P2   **Type:** Functional
- **Module:** test_flows
- **What it checks:** Graph node click shows details
- **Automated as:** `test_graph_node_click_shows_details` (3 run(s))

## TC-FLW-007 - Graph tabs have different graphs

- **Priority:** P2   **Type:** Functional
- **Module:** test_flows
- **What it checks:** Graph tabs have different graphs
- **Automated as:** `test_graph_tabs_have_different_graphs` (1 run(s))

## TC-FLW-008 - Home attach opens file chooser and input rules

- **Priority:** P2   **Type:** Functional
- **Module:** test_flows
- **What it checks:** Home attach opens file chooser and input rules
- **Automated as:** `test_home_attach_opens_file_chooser_and_input_rules` (1 run(s))

## TC-FLW-009 - Home work box accepts multiline without sending

- **Priority:** P2   **Type:** Functional
- **Module:** test_flows
- **What it checks:** Home work box accepts multiline without sending
- **Automated as:** `test_home_work_box_accepts_multiline_without_sending` (1 run(s))

## TC-FLW-010 - Inbox item opens its work item

- **Priority:** P2   **Type:** Functional
- **Module:** test_flows
- **What it checks:** Opening a notification normally marks it read (POST /api/notifications/read). We ABORT that request so
- **Automated as:** `test_inbox_item_opens_its_work_item` (1 run(s))

## TC-FLW-011 - Phone width menu opens navigation

- **Priority:** P2   **Type:** Functional
- **Module:** test_flows
- **What it checks:** Phone width menu opens navigation
- **Automated as:** `test_phone_width_menu_opens_navigation` (1 run(s))

## TC-FLW-012 - Playbook card opens detail and use for new work link points home

- **Priority:** P2   **Type:** Functional
- **Module:** test_flows
- **What it checks:** Playbook card opens detail and use for new work link points home
- **Automated as:** `test_playbook_card_opens_detail_and_use_for_new_work_link_points_home` (1 run(s))

## TC-FLW-013 - Playbooks search with no match shows empty state and clears

- **Priority:** P3   **Type:** Functional
- **Module:** test_flows
- **What it checks:** Playbooks search with no match shows empty state and clears
- **Automated as:** `test_playbooks_search_with_no_match_shows_empty_state_and_clears` (1 run(s))

## TC-FLW-014 - Playbooks single filter narrows or keeps

- **Priority:** P3   **Type:** Functional
- **Module:** test_flows
- **What it checks:** Playbooks single filter narrows or keeps
- **Automated as:** `test_playbooks_single_filter_narrows_or_keeps` (11 run(s))

## TC-FLW-015 - Playbooks sort and group keep every playbook

- **Priority:** P3   **Type:** Functional
- **Module:** test_flows
- **What it checks:** Playbooks sort and group keep every playbook
- **Automated as:** `test_playbooks_sort_and_group_keep_every_playbook` (7 run(s))

## TC-FLW-016 - Register connector external agent form fields

- **Priority:** P2   **Type:** Functional
- **Module:** test_flows
- **What it checks:** Register connector external agent form fields
- **Automated as:** `test_register_connector_external_agent_form_fields` (1 run(s))

## TC-FLW-017 - Skill search no match

- **Priority:** P3   **Type:** Functional
- **Module:** test_flows
- **What it checks:** Skill search no match
- **Automated as:** `test_skill_search_no_match` (1 run(s))

## TC-FLW-018 - Skills single filter narrows or keeps

- **Priority:** P3   **Type:** Functional
- **Module:** test_flows
- **What it checks:** Skills single filter narrows or keeps
- **Automated as:** `test_skills_single_filter_narrows_or_keeps` (11 run(s))

## TC-FLW-019 - Skills sort and group keep every skill

- **Priority:** P3   **Type:** Functional
- **Module:** test_flows
- **What it checks:** Skills sort and group keep every skill
- **Automated as:** `test_skills_sort_and_group_keep_every_skill` (6 run(s))

## TC-FLW-020 - Steering edit mode changes are discarded by cancel

- **Priority:** P2   **Type:** Functional
- **Module:** test_flows
- **What it checks:** Steering edit mode changes are discarded by cancel
- **Automated as:** `test_steering_edit_mode_changes_are_discarded_by_cancel` (1 run(s))

## TC-FLW-021 - Steering floor and decision type controls

- **Priority:** P2   **Type:** Functional
- **Module:** test_flows
- **What it checks:** Steering floor and decision type controls
- **Automated as:** `test_steering_floor_and_decision_type_controls` (1 run(s))

## TC-FLW-022 - Switching organisation changes the projects

- **Priority:** P2   **Type:** Functional
- **Module:** test_flows
- **What it checks:** Switching organisation changes the projects
- **Automated as:** `test_switching_organisation_changes_the_projects` (1 run(s))

## TC-FLW-023 - Switching project updates the page

- **Priority:** P2   **Type:** Functional
- **Module:** test_flows
- **What it checks:** Switching project updates the page
- **Automated as:** `test_switching_project_updates_the_page` (8 run(s))

## TC-FLW-024 - Team add member dialog choices

- **Priority:** P3   **Type:** Functional
- **Module:** test_flows
- **What it checks:** Team add member dialog choices
- **Automated as:** `test_team_add_member_dialog_choices` (1 run(s))

## TC-FLW-025 - Team filters

- **Priority:** P3   **Type:** Functional
- **Module:** test_flows
- **What it checks:** Team filters
- **Automated as:** `test_team_filters` (5 run(s))

## TC-FLW-026 - Team sort by most roles

- **Priority:** P3   **Type:** Functional
- **Module:** test_flows
- **What it checks:** Team sort by most roles
- **Automated as:** `test_team_sort_by_most_roles` (1 run(s))

## TC-FLW-027 - Team what if simulator responds to a fact

- **Priority:** P2   **Type:** Functional
- **Module:** test_flows
- **What it checks:** Picking a fact (e.g. regulation RBI) asks the server 'who would approve?': a calculation, nothing is saved.
- **Automated as:** `test_team_what_if_simulator_responds_to_a_fact` (1 run(s))

## TC-FLW-028 - Traces filters add up

- **Priority:** P2   **Type:** Functional
- **Module:** test_flows
- **What it checks:** Traces filters add up
- **Automated as:** `test_traces_filters_add_up` (1 run(s))

## TC-FLW-029 - Traces scope and run filter

- **Priority:** P3   **Type:** Functional
- **Module:** test_flows
- **What it checks:** Traces scope and run filter
- **Automated as:** `test_traces_scope_and_run_filter` (1 run(s))

## TC-FLW-030 - Work item page shows steps and artifacts

- **Priority:** P2   **Type:** Functional
- **Module:** test_flows
- **What it checks:** Work item page shows steps and artifacts
- **Automated as:** `test_work_item_page_shows_steps_and_artifacts` (1 run(s))

## TC-HOM-001 - Home loads with correct title

- **Priority:** P1   **Type:** Functional
- **Module:** test_home
- **What it checks:** Home loads with correct title
- **Automated as:** `test_home_loads_with_correct_title` (1 run(s))

## TC-HOM-002 - No login gate on staging

- **Priority:** P1   **Type:** Functional
- **Module:** test_home
- **What it checks:** Staging par login form nahi hai: password field nahi hona chahiye.
- **Automated as:** `test_no_login_gate_on_staging` (1 run(s))

## TC-HOM-003 - Empty work input keeps send disabled

- **Priority:** P1   **Type:** Functional
- **Module:** test_home_controls
- **What it checks:** Validation analog: khaali input par Send disabled rehta hai.
- **Automated as:** `test_empty_work_input_keeps_send_disabled` (1 run(s))

## TC-HOM-004 - Project switcher lists projects

- **Priority:** P2   **Type:** Functional
- **Module:** test_home_controls
- **What it checks:** Project switcher lists projects
- **Automated as:** `test_project_switcher_lists_projects` (1 run(s))

## TC-HOM-005 - Typing enables send and clearing disables

- **Priority:** P1   **Type:** Functional
- **Module:** test_home_controls
- **What it checks:** Typing enables send and clearing disables
- **Automated as:** `test_typing_enables_send_and_clearing_disables` (1 run(s))

## TC-HOM-006 - User switcher changes viewer

- **Priority:** P2   **Type:** Functional
- **Module:** test_home_controls
- **What it checks:** User switcher changes viewer
- **Automated as:** `test_user_switcher_changes_viewer` (1 run(s))

## TC-MOD-001 - Agents table has effort controls

- **Priority:** P2   **Type:** Functional
- **Module:** test_modules
- **What it checks:** Agents table has effort controls
- **Automated as:** `test_agents_table_has_effort_controls` (1 run(s))

## TC-MOD-002 - Apps popup offers jira and ide

- **Priority:** P2   **Type:** Functional
- **Module:** test_modules
- **What it checks:** Apps popup offers jira and ide
- **Automated as:** `test_apps_popup_offers_jira_and_ide` (1 run(s))

## TC-MOD-003 - Audit log table

- **Priority:** P2   **Type:** Functional
- **Module:** test_modules
- **What it checks:** Audit log table
- **Automated as:** `test_audit_log_table` (1 run(s))

## TC-MOD-004 - Connectors search and filters

- **Priority:** P3   **Type:** Functional
- **Module:** test_modules
- **What it checks:** Connectors search and filters
- **Automated as:** `test_connectors_search_and_filters` (1 run(s))

## TC-MOD-005 - Context graph tabs

- **Priority:** P3   **Type:** Functional
- **Module:** test_modules
- **What it checks:** Context graph tabs
- **Automated as:** `test_context_graph_tabs` (3 run(s))

## TC-MOD-006 - Cost and savings page

- **Priority:** P2   **Type:** Functional
- **Module:** test_modules
- **What it checks:** Cost and savings page
- **Automated as:** `test_cost_and_savings_page` (1 run(s))

## TC-MOD-007 - Developer access dialog

- **Priority:** P3   **Type:** Functional
- **Module:** test_modules
- **What it checks:** Developer access dialog
- **Automated as:** `test_developer_access_dialog` (1 run(s))

## TC-MOD-008 - Every persona can open inbox and team

- **Priority:** P1   **Type:** Functional
- **Module:** test_modules
- **What it checks:** Every 'Viewing as' person can open the Inbox and the Team page without errors.
- **Automated as:** `test_every_persona_can_open_inbox_and_team` (20 run(s))

## TC-MOD-009 - Inbox all tab lists notifications

- **Priority:** P2   **Type:** Functional
- **Module:** test_modules
- **What it checks:** Inbox all tab lists notifications
- **Automated as:** `test_inbox_all_tab_lists_notifications` (1 run(s))

## TC-MOD-010 - Inbox tabs and actions

- **Priority:** P2   **Type:** Functional
- **Module:** test_modules
- **What it checks:** Inbox tabs and actions
- **Automated as:** `test_inbox_tabs_and_actions` (1 run(s))

## TC-MOD-011 - Model gateway tiers and routing

- **Priority:** P2   **Type:** Functional
- **Module:** test_modules
- **What it checks:** Model gateway tiers and routing
- **Automated as:** `test_model_gateway_tiers_and_routing` (1 run(s))

## TC-MOD-012 - New project wizard requires name

- **Priority:** P1   **Type:** Functional
- **Module:** test_modules
- **What it checks:** New project wizard requires name
- **Automated as:** `test_new_project_wizard_requires_name` (1 run(s))

## TC-MOD-013 - Organisation switcher lists every organisation

- **Priority:** P2   **Type:** Functional
- **Module:** test_modules
- **What it checks:** Organisation switcher lists every organisation
- **Automated as:** `test_organisation_switcher_lists_every_organisation` (1 run(s))

## TC-MOD-014 - Persona switch changes inbox owner

- **Priority:** P2   **Type:** Functional
- **Module:** test_modules
- **What it checks:** Persona switch changes inbox owner
- **Automated as:** `test_persona_switch_changes_inbox_owner` (1 run(s))

## TC-MOD-015 - Playbook detail tabs

- **Priority:** P3   **Type:** Functional
- **Module:** test_modules
- **What it checks:** Playbook detail tabs
- **Automated as:** `test_playbook_detail_tabs` (1 run(s))

## TC-MOD-016 - Playbook flow diagram renders on medium screen

- **Priority:** P3   **Type:** Functional
- **Module:** test_modules
- **What it checks:** Playbook flow diagram renders on medium screen
- **Automated as:** `test_playbook_flow_diagram_renders_on_medium_screen` (1 run(s))

## TC-MOD-017 - Playbooks list and search

- **Priority:** P3   **Type:** Functional
- **Module:** test_modules
- **What it checks:** Playbooks list and search
- **Automated as:** `test_playbooks_list_and_search` (1 run(s))

## TC-MOD-018 - Project overview regulations and live services

- **Priority:** P2   **Type:** Functional
- **Module:** test_modules
- **What it checks:** Project overview regulations and live services
- **Automated as:** `test_project_overview_regulations_and_live_services` (1 run(s))

## TC-MOD-019 - Project settings dialog opens and closes without saving

- **Priority:** P3   **Type:** Functional
- **Module:** test_modules
- **What it checks:** Project settings dialog opens and closes without saving
- **Automated as:** `test_project_settings_dialog_opens_and_closes_without_saving` (1 run(s))

## TC-MOD-020 - Project switcher lists the organisations projects

- **Priority:** P2   **Type:** Functional
- **Module:** test_modules
- **What it checks:** Project switcher lists the organisations projects
- **Automated as:** `test_project_switcher_lists_the_organisations_projects` (1 run(s))

## TC-MOD-021 - Project triggers are listed not fired

- **Priority:** P2   **Type:** Functional
- **Module:** test_modules
- **What it checks:** Project triggers are listed not fired
- **Automated as:** `test_project_triggers_are_listed_not_fired` (1 run(s))

## TC-MOD-022 - Skill detail dialog

- **Priority:** P3   **Type:** Functional
- **Module:** test_modules
- **What it checks:** Skill detail dialog
- **Automated as:** `test_skill_detail_dialog` (1 run(s))

## TC-MOD-023 - Skill library lists skills

- **Priority:** P2   **Type:** Functional
- **Module:** test_modules
- **What it checks:** Skill library lists skills
- **Automated as:** `test_skill_library_lists_skills` (1 run(s))

## TC-MOD-024 - Steering design decisions tab

- **Priority:** P3   **Type:** Functional
- **Module:** test_modules
- **What it checks:** Steering design decisions tab
- **Automated as:** `test_steering_design_decisions_tab` (1 run(s))

## TC-MOD-025 - Steering files open

- **Priority:** P2   **Type:** Functional
- **Module:** test_modules
- **What it checks:** Steering files open
- **Automated as:** `test_steering_files_open` (7 run(s))

## TC-MOD-026 - Steering precedence and guardrails

- **Priority:** P2   **Type:** Functional
- **Module:** test_modules
- **What it checks:** Steering precedence and guardrails
- **Automated as:** `test_steering_precedence_and_guardrails` (1 run(s))

## TC-MOD-027 - Suggestion chip fills work box

- **Priority:** P2   **Type:** Functional
- **Module:** ?
- **What it checks:** Suggestion chip fills work box
- **Automated as:** `test_suggestion_chip_fills_work_box` (0 run(s))

## TC-MOD-028 - Team permissions and members

- **Priority:** P2   **Type:** Functional
- **Module:** test_modules
- **What it checks:** Team permissions and members
- **Automated as:** `test_team_permissions_and_members` (1 run(s))

## TC-MOD-029 - Team search filters members

- **Priority:** P3   **Type:** Functional
- **Module:** test_modules
- **What it checks:** Team search filters members
- **Automated as:** `test_team_search_filters_members` (1 run(s))

## TC-MOD-030 - Traces page filters

- **Priority:** P3   **Type:** Functional
- **Module:** test_modules
- **What it checks:** Traces page filters
- **Automated as:** `test_traces_page_filters` (1 run(s))

## TC-MOD-031 - Value dashboard metrics

- **Priority:** P2   **Type:** Functional
- **Module:** test_modules
- **What it checks:** Value dashboard metrics
- **Automated as:** `test_value_dashboard_metrics` (6 run(s))

## TC-NAV-001 - Sidebar navigation

- **Priority:** P1   **Type:** Navigation
- **Module:** test_navigation
- **What it checks:** Sidebar navigation
- **Automated as:** `test_sidebar_navigation` (15 run(s))

## TC-QLT-001 - Every button and link has an accessible name

- **Priority:** P2   **Type:** Accessibility
- **Module:** test_site_health
- **What it checks:** Every button and link has an accessible name
- **Automated as:** `test_every_button_and_link_has_an_accessible_name` (18 run(s))

## TC-QLT-002 - Every form field has a label

- **Priority:** P2   **Type:** Accessibility
- **Module:** test_site_health
- **What it checks:** Every form field has a label
- **Automated as:** `test_every_form_field_has_a_label` (18 run(s))

## TC-QLT-003 - Images have alt text

- **Priority:** P2   **Type:** Accessibility
- **Module:** test_site_health
- **What it checks:** Images have alt text
- **Automated as:** `test_images_have_alt_text` (18 run(s))

## TC-QLT-004 - Keyboard escape closes dialogs

- **Priority:** P3   **Type:** Accessibility
- **Module:** test_site_health
- **What it checks:** Keyboard escape closes dialogs
- **Automated as:** `test_keyboard_escape_closes_dialogs` (1 run(s))

## TC-QLT-005 - Keyboard tab reaches navigation and shows focus

- **Priority:** P3   **Type:** Accessibility
- **Module:** test_site_health
- **What it checks:** Keyboard tab reaches navigation and shows focus
- **Automated as:** `test_keyboard_tab_reaches_navigation_and_shows_focus` (1 run(s))

## TC-QLT-006 - Page basics title lang single h1

- **Priority:** P2   **Type:** SEO / Basics
- **Module:** test_site_health
- **What it checks:** Page basics title lang single h1
- **Automated as:** `test_page_basics_title_lang_single_h1` (18 run(s))

## TC-QLT-007 - Page has no console or network errors

- **Priority:** P1   **Type:** Quality
- **Module:** test_site_health
- **What it checks:** Page has no console or network errors
- **Automated as:** `test_page_has_no_console_or_network_errors` (18 run(s))
