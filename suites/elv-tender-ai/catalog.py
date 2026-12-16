"""Test case catalogue for the ELV Tender AI suite (https://tender.xccelera.ai).

One row per test function: ID, priority, type, suite, title, objective, steps (separated by |), expected result.
The QA Studio dashboard reads CASES for the Test cases tab and the (i) popup; write_document() builds TEST_CASES.md.
Source: "ELV Tender AI Documentation" (16 Dec 2026), sections 1 to 14.
"""
S_ACC, S_UIQ, S_SCR, S_PIP, S_RUL, S_ROL, S_AIU, S_KNW, S_WRT = (
    "Access and sign-in", "Sign-in page quality", "Screens", "Tender pipeline and gates", "Rules and standards",
    "Roles and permissions", "AI models and usage", "Known issues (documentation 13)", "Write actions (opt-in)")
ADMIN = "Sign in as the Admin (credentials from .env)"
TENDER = "Open the test tender (TENDER_TEST_ID)"

_ROWS = [
    # fn, id, priority, type, suite, title, objective, steps, expected
    ("test_login_page_has_email_password_and_sign_in_button", "TC-TND-ACC-001", "P1", "Functional", S_ACC, "Sign-in page has e-mail, password and a Sign in button",
     "Confirm a visitor sees the login form first.", "Open the site address|Look at the page", "The heading Sign in, an e-mail box, a password box and a Sign in button are visible."),
    ("test_wrong_password_shows_an_error_and_stays_on_login", "TC-TND-ACC-002", "P1", "Validation", S_ACC, "Wrong password shows an error and stays on the login page",
     "A wrong password must never start a session.", "Open the login page|Type an e-mail that does not exist and a wrong password|Press Sign in",
     "The message 'Email or password is not correct.' appears, the page stays on /login and no session cookie is created."),
    ("test_login_error_does_not_reveal_whether_the_email_exists", "TC-TND-ACC-003", "P2", "Security", S_ACC, "Login error does not reveal which e-mails exist",
     "Prevent user enumeration.", "Log in with the Admin e-mail and a wrong password|Log in with an e-mail that does not exist|Compare the status and the message",
     "Both answers are HTTP 401 with exactly the same message."),
    ("test_every_screen_sends_a_visitor_to_the_login_page", "TC-TND-ACC-004", "P1", "Security", S_ACC, "Every screen sends a visitor to the login page",
     "None of the 15 screens may open without a login.", "Without signing in, open each screen address (Dashboard, Tenders, Inbox ... Account)|Look at the address and the page",
     "Each one lands on /login with the password box."),
    ("test_every_api_read_needs_a_login", "TC-TND-ACC-005", "P1", "Security", S_ACC, "Every API read needs a login",
     "The documented read calls must refuse anonymous callers.", "Without a login, GET each endpoint of section 11.2 (auth/me, projects, tender workspace, approval, inbox, learning, agents, chat, dashboards)|Read the status and the message",
     "Each answers HTTP 401 with 'Sign in to continue.'"),
    ("test_forgot_password_form_asks_only_for_an_email", "TC-TND-ACC-006", "P2", "Functional", S_ACC, "Forgot-password form asks only for an e-mail",
     "A visitor can ask for a reset link without a password.", "Open the login page|Press Forgot password?|Look at the form|Press Back to sign in",
     "Heading 'Forgot your password?', one e-mail box, a Send reset link button and no password box; Back to sign in returns to the login form."),
    ("test_sign_up_form_states_the_password_rule", "TC-TND-ACC-007", "P1", "Validation", S_ACC, "Sign-up form states the password rule",
     "Documentation 9: a password has at least 10 characters with a letter and a number or symbol.", "Open the login page|Press No account? Sign up|Read the form",
     "The text 'At least 10 characters, with a letter and a number or symbol', two password boxes (password and confirm) and a Sign up button."),
    ("test_password_box_hides_what_is_typed", "TC-TND-ACC-008", "P1", "Security", S_ACC, "Password box hides what is typed",
     "Passwords must not be shown on screen.", "Open the login page|Inspect the password box", "The box is of type password with autocomplete current-password."),
    ("test_login_page_has_title_heading_language_and_viewport", "TC-TND-UIQ-001", "P2", "Functional", S_UIQ, "Sign-in page has a title, heading, language and viewport",
     "Basic page quality.", "Open the login page|Read the title, the heading and the page settings", "The title names ELV Tender AI, there is a heading, lang is en and a viewport tag exists."),
    ("test_login_page_has_no_javascript_errors", "TC-TND-UIQ-002", "P2", "Functional", S_UIQ, "Sign-in page has no JavaScript errors",
     "No script crashes on the first page a user sees.", "Open the login page|Wait two seconds|Collect page errors", "No JavaScript error."),
    ("test_login_page_does_not_scroll_sideways_on_a_phone", "TC-TND-UIQ-003", "P2", "Usability", S_UIQ, "Sign-in page does not scroll sideways on a phone",
     "The login works on a 375px phone screen.", "Set the screen to 375 x 740|Open the login page|Compare the page width with the screen", "The page is not wider than the screen."),
    ("test_brand_logo_is_served_from_the_brand_folder", "TC-TND-UIQ-004", "P3", "Functional", S_UIQ, "Brand logo is served from the brand folder",
     "Documentation 11.1: the light and dark logos come from /brand/.", "Open the login page|Find the logo image|Request its address", "The logo address contains /brand/ and answers HTTP 200."),

    ("test_every_screen_opens_without_errors", "TC-TND-SCR-001", "P1", "Functional", S_SCR, "Every screen opens without errors",
     "The 15 sidebar screens of documentation section 3 all open.", f"{ADMIN}|Open each screen: Dashboard, Tenders, Inbox, Activity, Learning loop, Library chat, Documents, Review queue, Vendors, Rules and standards, Team, Company, Model configuration, AI usage, Account|Look at the page",
     "Each screen stays signed in, shows content and raises no JavaScript error."),
    ("test_sidebar_has_the_work_knowledge_and_admin_sections", "TC-TND-SCR-002", "P1", "Functional", S_SCR, "Sidebar has the Work, Knowledge and Admin sections",
     "Documentation 3: three sidebar sections.", f"{ADMIN}|Open the Dashboard|Read the sidebar", "The sections Work, Knowledge and Admin are shown."),
    ("test_top_bar_has_search_inbox_theme_and_account_menu", "TC-TND-SCR-003", "P2", "Functional", S_SCR, "Top bar has search, inbox, theme and the account menu",
     "Documentation 3: top bar controls (the app now shows a Search button with Ctrl K, and Sign out inside the Account menu).", f"{ADMIN}|Open the Dashboard|Read the top bar|Open the Account menu", "Search, Inbox and the theme switch are visible, and the Account menu offers Sign out."),
    ("test_tenders_list_shows_the_status_chips_filters_and_new_tender", "TC-TND-SCR-004", "P1", "Functional", S_SCR, "Tenders list shows the status chips, filters and New tender",
     "Documentation 3: the tender list.", f"{ADMIN}|Open Tenders|Read the top of the list", "Chips Waiting for inputs, At Gate 1, At Gate 2 and Due within 7 days, and a New tender button."),
    ("test_activity_page_offers_the_documented_filters", "TC-TND-SCR-005", "P2", "Functional", S_SCR, "Activity page offers the documented filters",
     "Documentation 3: the audit trail can be filtered.", f"{ADMIN}|Open Activity|Read the filters", "Filters Gates & approvals and Status changes (besides Everything and Work on a tender)."),
    ("test_learning_loop_has_its_three_tabs", "TC-TND-SCR-006", "P2", "Functional", S_SCR, "Learning loop has its three tabs",
     "Documentation 8: Lessons and rules, Engineer reviews and Change history.", f"{ADMIN}|Open Learning loop|Read the tabs", "All three tabs are shown."),
    ("test_review_queue_has_its_six_tabs", "TC-TND-SCR-007", "P2", "Functional", S_SCR, "Review queue has its six tabs",
     "Documentation 3: the human approval queue.", f"{ADMIN}|Open Review queue|Read the tabs", "Conflicts, Rules and limits, New vendors and systems, Calculators, New attributes and Unmatched prices."),
    ("test_team_page_has_people_roles_and_permissions", "TC-TND-SCR-008", "P2", "Functional", S_SCR, "Team page has People, Roles and Permissions",
     "Documentation 9.", f"{ADMIN}|Open Team|Read the tabs", "People, Roles and Permissions tabs."),
    ("test_ai_usage_offers_7_30_and_90_day_periods", "TC-TND-SCR-009", "P2", "Functional", S_SCR, "AI usage offers 7, 30 and 90 day periods",
     "Documentation 3 and 10.", f"{ADMIN}|Open AI usage|Read the period choices", "7, 30 and 90 days can be chosen."),
    ("test_account_page_states_the_password_rule", "TC-TND-SCR-010", "P2", "Functional", S_SCR, "Account page states the password rule",
     "Documentation 3: a new password needs at least 10 characters.", f"{ADMIN}|Open Account|Read the password section", "The 10 character rule is stated."),
    ("test_chat_page_names_the_model_and_says_it_cannot_approve_a_gate", "TC-TND-SCR-011", "P1", "Security", S_SCR, "Chat page names the model and says it cannot approve a gate",
     "Documentation 1: the assistant can never approve a gate.", f"{ADMIN}|Open Library chat|Read the page", "The page shows the answering model and states that the assistant never approves a gate."),

    ("test_tender_page_shows_the_seven_steps_in_order", "TC-TND-PIP-001", "P1", "Functional", S_PIP, "Tender page shows the seven steps in order",
     "Documentation 2: Inputs, CAD extraction, BOQ reconciliation, Specifications, System design, Engineer review, Quotation.", f"{ADMIN}|{TENDER}|Read the step tabs", "All seven steps, in that order, and no JavaScript error."),
    ("test_steps_4_to_7_stay_locked_until_gate_1_is_approved", "TC-TND-PIP-002", "P1", "Functional", S_PIP, "Steps 4 to 7 stay locked until Gate 1 is approved",
     "Documentation 2: nothing after the quantity baseline can be used before Gate 1.", f"{ADMIN}|Open a tender that is still at Gate 1|Look at the tabs Specifications, System design, Engineer review and Quotation", "All four are locked."),
    ("test_approve_quantity_baseline_is_disabled_while_blockers_remain", "TC-TND-PIP-003", "P1", "Functional", S_PIP, "Approve quantity baseline is disabled while blockers remain",
     "Documentation 2 step 3: unmapped BOQ lines or unknown symbols block Gate 1.", f"{ADMIN}|Open a tender with unmapped lines or unknown symbols|Go to BOQ reconciliation|Look at Approve quantity baseline", "The button is disabled."),
    ("test_inputs_step_accepts_the_documented_file_types", "TC-TND-PIP-004", "P2", "Functional", S_PIP, "Inputs step accepts the documented file types",
     "Documentation 2 step 1: drawings DXF, DWG, PDF up to 200 MB; BOQ CSV, Excel, Word, PDF up to 50 MB.", f"{ADMIN}|{TENDER}|Open Inputs|Read the file boxes and the limits", "DXF, DWG and PDF, XLSX and CSV are offered and the 200 MB and 50 MB limits are stated."),
    ("test_cad_extraction_shows_its_counters_and_rerun", "TC-TND-PIP-005", "P2", "Functional", S_PIP, "CAD extraction shows its counters and Re-run",
     "Documentation 2 step 2.", f"{ADMIN}|{TENDER}|Open CAD extraction|Read the page", "Devices counted, symbols to map and the Compare legend with BOQ control are shown."),
    ("test_boq_reconciliation_uses_the_documented_statuses_and_choices", "TC-TND-PIP-006", "P1", "Functional", S_PIP, "BOQ reconciliation uses the documented statuses and choices",
     "Documentation 2 step 3: Match, Quantity differs, Drawing only, BOQ only; Clarification letter; Gate 1 button.", f"{ADMIN}|{TENDER}|Open BOQ reconciliation|Read the rows and the controls", "A row status, the Clarification letter and the Approve quantity baseline button are shown."),
    ("test_specifications_are_marked_as_read_by_the_model_in_advisory", "TC-TND-PIP-007", "P2", "Functional", S_PIP, "Specifications are marked as read by the model (advisory)",
     "Documentation 2 step 4: engineers must check the model's reading.", f"{ADMIN}|Open a tender past Gate 1|Open Specifications|Read the requirements", "The reading is marked Model (advisory)."),
    ("test_system_design_lists_vendor_pack_checks_and_a_selected_design", "TC-TND-PIP-008", "P2", "Functional", S_PIP, "System design lists the vendor pack, checks and a selected design",
     "Documentation 2 step 5.", f"{ADMIN}|Open a tender past Gate 1|Open System design|Read the designs", "Vendor pack, bitrate or storage and the validation checks are shown."),
    ("test_quotation_is_marked_draft_until_gate_2_and_offers_all_exports", "TC-TND-PIP-009", "P1", "Functional", S_PIP, "Quotation is marked DRAFT until Gate 2 and offers all exports",
     "Documentation 2 step 7 and 11.4: exports carry DRAFT until the design is signed off.", f"{ADMIN}|Open a tender at Gate 2|Open Quotation", "DRAFT is shown while Gate 2 is open, and PDF, Excel, CSV and Email exports exist."),
    ("test_quotation_margin_is_sell_minus_cost_over_sell", "TC-TND-PIP-010", "P1", "Functional", S_PIP, "Quotation margin is (sell - cost) / sell",
     "Documentation 2 step 7: the summary shows cost, sell price and gross margin %.", f"{ADMIN}|{TENDER}|Open Quotation|Read cost, sell price and margin %", "The shown margin % equals (sell - cost) / sell within 0.6 points."),
    ("test_commercial_terms_offer_markup_currency_and_apply", "TC-TND-PIP-011", "P2", "Functional", S_PIP, "Commercial terms offer markup, currency and Apply terms",
     "Documentation 2 step 7: markup %, USD or EUR with an exchange rate.", f"{ADMIN}|{TENDER}|Open Quotation|Read the commercial terms", "Markup, USD, EUR and Apply terms are shown."),
    ("test_the_tender_page_offers_ask_about_this_tender", "TC-TND-PIP-012", "P3", "Functional", S_PIP, "The tender page offers Ask about this tender",
     "Documentation 3: the chat is also available per tender.", f"{ADMIN}|{TENDER}|Look for the chat entry", "Ask about this tender is shown."),

    ("test_engineering_rules_list_all_ten_rules_as_active", "TC-TND-RUL-001", "P1", "Functional", S_RUL, "Engineering rules list all ten rules as Active",
     "Documentation 5: R-GEN-01, R-CCTV-01 to 06 and R-FA-01 to 03.", f"{ADMIN}|Open Rules and standards|Read the Engineering rules table", "All ten rule IDs are listed and each is Active."),
    ("test_engineering_rule_values_match_the_documentation", "TC-TND-RUL-002", "P1", "Functional", S_RUL, "Engineering rule values match the documentation",
     "The calculation constants must be the documented ones.", f"{ADMIN}|Open Rules and standards|Read the rule settings", "spare_pct 20, loop_reserve_pct 20, max_devices_per_isolation 32, alarm_min 30, standby_h 24, safety_factor 1.25."),
    ("test_eleven_countries_and_nine_standards_are_listed", "TC-TND-RUL-003", "P2", "Functional", S_RUL, "Eleven countries and nine standards are listed",
     "Documentation 5: supported countries and the standards register.", f"{ADMIN}|Open Rules and standards|Open Standards by country|Read the page", "Bahrain, France, Germany, India, Kuwait, Oman, Qatar, Saudi Arabia, UAE, United Kingdom, United States and the nine standards (EN 62676-4 ... UAE FLSC)."),

    ("test_rules_and_standards_has_its_four_tabs", "TC-TND-RUL-004", "P2", "Functional", S_RUL, "Rules and standards has its four tabs",
     "Documentation 3 and 5.", f"{ADMIN}|Open Rules and standards|Read the tabs", "Engineering rules, Standards by country, Symbol library and BOQ memory."),
    ("test_a_sales_user_cannot_use_the_admin_pages", "TC-TND-ROL-001", "P1", "Security", S_ROL, "A Sales user cannot use the admin pages",
     "Documentation 9: administration is for Admins.", "Sign in as the Sales user|Open Team, Company, Model configuration and AI usage by address", "Each one sends the user away or refuses; no admin control is shown."),
    ("test_the_sales_sidebar_has_no_admin_section", "TC-TND-ROL-002", "P1", "Security", S_ROL, "The Sales sidebar has no admin section",
     "A Sales user does not even see the admin links.", "Sign in as the Sales user|Read the sidebar", "Team, Company, Model configuration and AI usage are not listed."),
    ("test_a_sales_user_sees_no_more_tenders_than_the_admin", "TC-TND-ROL-003", "P1", "Security", S_ROL, "A Sales user sees no more tenders than the Admin",
     "Documentation 9: without See every tender a user sees only their own.", "Sign in as the Admin and read /api/projects|Sign in as Sales and read /api/projects|Compare the counts", "Sales sees the same or fewer projects."),
    ("test_the_logged_in_user_is_described_by_auth_me", "TC-TND-ROL-004", "P2", "Functional", S_ROL, "The logged-in user is described by /api/auth/me",
     "Documentation 11.2: the current user and permissions.", "Sign in as the Admin|GET /api/auth/me", "HTTP 200 and the profile lists the Admin role."),

    ("test_model_page_states_that_quote_numbers_never_depend_on_the_ai", "TC-TND-AIU-001", "P1", "Functional", S_AIU, "Model page states that quote numbers never depend on the AI",
     "Documentation 1: the core principle of the product.", f"{ADMIN}|Open Model configuration|Read the page", "The sentence 'Quote numbers never depend on the AI model' is shown."),
    ("test_exactly_one_ai_provider_is_used_for_generation", "TC-TND-AIU-002", "P1", "Functional", S_AIU, "Exactly one AI provider is used for generation",
     "Documentation 10: one provider is marked Used for generation.", f"{ADMIN}|Open Model configuration|Count the providers marked Used for generation", "Exactly one."),
    ("test_ai_keys_are_never_shown_in_clear", "TC-TND-AIU-003", "P1", "Security", S_AIU, "AI keys are never shown in clear",
     "Documentation 10: keys are stored masked.", f"{ADMIN}|Open Model configuration|Look for key or token text", "No API key or token is visible."),

    ("test_no_tender_is_overdue_and_blocked_at_gate_1", "TC-TND-KNW-001", "P1", "Functional", S_KNW, "No tender is overdue and blocked at Gate 1",
     "Documentation 13: many tenders are overdue and blocked at Gate 1 by unknown symbols (Jaroudi 1: 1,066).", f"{ADMIN}|Open Tenders|Look for overdue tenders", "No tender is overdue. Today the list has overdue ones (known issue)."),
    ("test_every_quotation_line_has_a_price_in_the_price_book", "TC-TND-KNW-002", "P1", "Functional", S_KNW, "Every quotation line has a price in the price book",
     "Documentation 13: tender #15 shows $0.00 for six CCTV lines, so the $43,300 sell price understates the total.", f"{ADMIN}|{TENDER}|Open Quotation|Search for 'No price in the price book'", "No unpriced line. Today six lines are unpriced (known issue)."),
    ("test_access_control_and_fire_alarm_are_sized_in_the_quotation", "TC-TND-KNW-003", "P2", "Functional", S_KNW, "Access control and fire alarm are sized in the quotation",
     "Documentation 13: they are not yet sized or quoted in some tenders.", f"{ADMIN}|{TENDER}|Open Quotation|Look for 'not sized in this release'", "Every system is sized. Today some are not (known issue)."),
    ("test_no_test_or_demo_tender_is_mixed_with_real_ones", "TC-TND-KNW-004", "P3", "Functional", S_KNW, "No test or demo tender is mixed with real ones",
     "Documentation 13: tenders named Test, test and abc should be archived.", f"{ADMIN}|Open Tenders|Look for tenders named Test or abc", "None. Today they are in the list (known issue)."),
    ("test_a_fallback_ai_model_is_configured", "TC-TND-KNW-005", "P2", "Functional", S_KNW, "A fallback AI model is configured",
     "Documentation 13: only one provider and model is configured, no fallback.", f"{ADMIN}|Open Model configuration|Look for a fallback", "A fallback is set. Today none is (known issue)."),
    ("test_service_rates_come_from_the_price_book", "TC-TND-KNW-006", "P3", "Functional", S_KNW, "Service rates come from the price book",
     "Documentation 13: installation ($85 per device) and commissioning ($3,800 per system) are fixed engine constants.", f"{ADMIN}|{TENDER}|Open Quotation|Look for the fixed engine rate warning", "Rates are editable price-book entries. Today they are fixed (known issue)."),

    ("test_cad_extraction_offers_rerun_extraction", "TC-TND-PIP-013", "P3", "Functional", S_PIP, "CAD extraction offers Re-run extraction",
     "Documentation 2 step 2 lists a Re-run extraction control.", f"{ADMIN}|{TENDER}|Open CAD extraction|Look for Re-run extraction", "The control is shown. Today it is not shown on a tender whose Gate 1 is approved (known issue)."),
    ("test_a_new_tender_can_be_created_and_receives_a_package", "TC-TND-WRT-001", "P1", "Functional", S_WRT, "A new tender can be created and receives a package",
     "Documentation 14 steps 1 and 2: create a tender and upload drawings, BOQ and specification.", f"{ADMIN}|Tenders > New tender|Upload a drawing, a BOQ and a specification|Continue", "The tender moves from draft to in progress and the files can be downloaded again. (Not wired up yet: needs sample files and a wipeable project.)"),
    ("test_gate_1_can_be_approved_by_the_owner_and_unlocks_steps_4_to_7", "TC-TND-WRT-002", "P1", "Functional", S_WRT, "Gate 1 can be approved by the owner and unlocks steps 4 to 7",
     "Documentation 1 and 2.", "Clear every blocker of a test tender|Press Approve quantity baseline|Look at the tabs", "Gate 1 is signed and steps 4 to 7 open. (Not wired up yet.)"),
    ("test_gate_2_sign_off_removes_the_draft_mark_from_exports", "TC-TND-WRT-003", "P1", "Functional", S_WRT, "Gate 2 sign-off removes the DRAFT mark from exports",
     "Documentation 2 step 6 and 11.4.", "Open a test tender at Gate 2|Press Sign off the design|Export the quotation", "The export no longer says DRAFT. (Not wired up yet.)"),
]

CASES = {}
for _fn, _id, _prio, _typ, _suite, _title, _obj, _steps, _exp in _ROWS:
    CASES[_fn] = (_id, _prio, _typ, _suite, _title, _obj, [s.strip() for s in _steps.split("|")], _exp)


def write_document(path):
    lines = ["# ELV Tender AI - test cases", "", f"{len(CASES)} test cases, written from the ELV Tender AI Documentation (16 Dec 2026).", ""]
    for suite in dict.fromkeys(c[3] for c in CASES.values()):
        lines += [f"## {suite}", ""]
        for fn, (cid, prio, typ, s, title, obj, steps, exp) in CASES.items():
            if s != suite:
                continue
            lines += [f"### {cid} - {title}", f"- **Priority:** {prio} | **Type:** {typ} | **Test:** `{fn}`", f"- **Objective:** {obj}", "- **Steps:**"]
            lines += [f"  {i}. {st}" for i, st in enumerate(steps, 1)]
            lines += [f"- **Expected result:** {exp}", ""]
    open(path, "w", encoding="utf-8").write("\n".join(lines))


# "In simple words": one plain sentence per test for people who do not read code.
_PLAIN = {
    "login_page_has_email_password_and_sign_in_button": "Checks that the first page really is a sign-in form.",
    "wrong_password_shows_an_error_and_stays_on_login": "Checks that a wrong password gives an error and does not let you in.",
    "login_error_does_not_reveal_whether_the_email_exists": "Checks that the error does not tell a stranger which e-mails have accounts.",
    "every_screen_sends_a_visitor_to_the_login_page": "Checks that nobody can open any page of the app without signing in.",
    "every_api_read_needs_a_login": "Checks that the app's data calls refuse anyone who is not signed in.",
    "forgot_password_form_asks_only_for_an_email": "Checks that you can ask for a password reset with just your e-mail.",
    "sign_up_form_states_the_password_rule": "Checks that the sign-up page tells you the password rule.",
    "password_box_hides_what_is_typed": "Checks that the password shows as dots.",
    "login_page_has_title_heading_language_and_viewport": "Checks the basic settings of the first page.",
    "login_page_has_no_javascript_errors": "Checks that nothing breaks behind the scenes on the first page.",
    "login_page_does_not_scroll_sideways_on_a_phone": "Checks that the sign-in page fits a phone screen.",
    "brand_logo_is_served_from_the_brand_folder": "Checks that the company logo loads.",
    "every_screen_opens_without_errors": "Opens all 15 pages of the app and checks each one works.",
    "sidebar_has_the_work_knowledge_and_admin_sections": "Checks that the side menu has its three groups.",
    "top_bar_has_search_inbox_theme_and_account_menu": "Checks the buttons at the top: search, inbox, theme, sign out.",
    "tenders_list_shows_the_status_chips_filters_and_new_tender": "Checks the tender list shows its summary counts and the New tender button.",
    "activity_page_offers_the_documented_filters": "Checks the Activity page can be filtered as promised.",
    "learning_loop_has_its_three_tabs": "Checks the Learning loop page has its three tabs.",
    "review_queue_has_its_six_tabs": "Checks the Review queue has all six tabs.",
    "team_page_has_people_roles_and_permissions": "Checks the Team page has People, Roles and Permissions.",
    "ai_usage_offers_7_30_and_90_day_periods": "Checks AI usage can be viewed for 7, 30 or 90 days.",
    "account_page_states_the_password_rule": "Checks the Account page tells you the password rule.",
    "chat_page_names_the_model_and_says_it_cannot_approve_a_gate": "Checks the chat shows which AI answers and says it can never approve a gate.",
    "cad_extraction_offers_rerun_extraction": "Known difference: the documented Re-run extraction button is not on the page.",
    "tender_page_shows_the_seven_steps_in_order": "Checks a tender shows all seven steps in the right order.",
    "steps_4_to_7_stay_locked_until_gate_1_is_approved": "Checks the later steps cannot be used before the quantities are approved.",
    "approve_quantity_baseline_is_disabled_while_blockers_remain": "Checks the approve button stays off while problems are open.",
    "inputs_step_accepts_the_documented_file_types": "Checks the upload step accepts the file types and sizes promised.",
    "cad_extraction_shows_its_counters_and_rerun": "Checks the drawing-reading step shows its counts and a re-run button.",
    "boq_reconciliation_uses_the_documented_statuses_and_choices": "Checks the quantity comparison page has its statuses, letter and approve button.",
    "specifications_are_marked_as_read_by_the_model_in_advisory": "Checks the AI's reading of the specification is labelled as advice only.",
    "system_design_lists_vendor_pack_checks_and_a_selected_design": "Checks the design step shows the vendor pack, the checks and a chosen design.",
    "quotation_is_marked_draft_until_gate_2_and_offers_all_exports": "Checks the quotation says DRAFT until it is signed off and can be exported.",
    "quotation_margin_is_sell_minus_cost_over_sell": "Checks the profit margin shown is worked out correctly.",
    "commercial_terms_offer_markup_currency_and_apply": "Checks you can set the markup and currency and apply them.",
    "the_tender_page_offers_ask_about_this_tender": "Checks the tender page has its own question box.",
    "engineering_rules_list_all_ten_rules_as_active": "Checks all ten calculation rules are listed and switched on.",
    "engineering_rule_values_match_the_documentation": "Checks the numbers used in the calculation rules are the agreed ones.",
    "rules_and_standards_has_its_four_tabs": "Checks the Rules and standards page has its four tabs.",
    "eleven_countries_and_nine_standards_are_listed": "Checks the supported countries and standards are all there.",
    "a_sales_user_cannot_use_the_admin_pages": "Checks a salesperson cannot open the admin pages.",
    "the_sales_sidebar_has_no_admin_section": "Checks a salesperson does not even see the admin menu.",
    "a_sales_user_sees_no_more_tenders_than_the_admin": "Checks a salesperson cannot see more tenders than an admin.",
    "the_logged_in_user_is_described_by_auth_me": "Checks the app knows who is signed in and their role.",
    "model_page_states_that_quote_numbers_never_depend_on_the_ai": "Checks the page says prices are never decided by the AI.",
    "exactly_one_ai_provider_is_used_for_generation": "Checks exactly one AI provider is switched on for writing.",
    "ai_keys_are_never_shown_in_clear": "Checks the secret AI keys are hidden.",
    "no_tender_is_overdue_and_blocked_at_gate_1": "Known issue: many tenders are overdue and stuck at the first approval.",
    "every_quotation_line_has_a_price_in_the_price_book": "Known issue: some quotation lines show $0.00 because there is no price.",
    "access_control_and_fire_alarm_are_sized_in_the_quotation": "Known issue: access control and fire alarm are not yet worked out in some quotes.",
    "no_test_or_demo_tender_is_mixed_with_real_ones": "Known issue: test tenders sit among the real ones.",
    "a_fallback_ai_model_is_configured": "Known issue: there is no backup AI model if the main one fails.",
    "service_rates_come_from_the_price_book": "Known issue: installation and commissioning rates cannot be edited in the price book.",
    "a_new_tender_can_be_created_and_receives_a_package": "Checks a new tender can be created and files uploaded (not wired up yet).",
    "gate_1_can_be_approved_by_the_owner_and_unlocks_steps_4_to_7": "Checks the first approval unlocks the later steps (not wired up yet).",
    "gate_2_sign_off_removes_the_draft_mark_from_exports": "Checks the final sign-off removes the DRAFT mark (not wired up yet).",
}
PLAIN = {"test_" + k: v for k, v in _PLAIN.items()}


if __name__ == "__main__":
    import pathlib
    write_document(pathlib.Path(__file__).with_name("TEST_CASES.md"))
    print(len(CASES), "cases written")
