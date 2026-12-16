# ELV Tender AI - test cases

56 test cases, written from the ELV Tender AI Documentation (16 Dec 2026).

## Access and sign-in

### TC-TND-ACC-001 - Sign-in page has e-mail, password and a Sign in button
- **Priority:** P1 | **Type:** Functional | **Test:** `test_login_page_has_email_password_and_sign_in_button`
- **Objective:** Confirm a visitor sees the login form first.
- **Steps:**
  1. Open the site address
  2. Look at the page
- **Expected result:** The heading Sign in, an e-mail box, a password box and a Sign in button are visible.

### TC-TND-ACC-002 - Wrong password shows an error and stays on the login page
- **Priority:** P1 | **Type:** Validation | **Test:** `test_wrong_password_shows_an_error_and_stays_on_login`
- **Objective:** A wrong password must never start a session.
- **Steps:**
  1. Open the login page
  2. Type an e-mail that does not exist and a wrong password
  3. Press Sign in
- **Expected result:** The message 'Email or password is not correct.' appears, the page stays on /login and no session cookie is created.

### TC-TND-ACC-003 - Login error does not reveal which e-mails exist
- **Priority:** P2 | **Type:** Security | **Test:** `test_login_error_does_not_reveal_whether_the_email_exists`
- **Objective:** Prevent user enumeration.
- **Steps:**
  1. Log in with the Admin e-mail and a wrong password
  2. Log in with an e-mail that does not exist
  3. Compare the status and the message
- **Expected result:** Both answers are HTTP 401 with exactly the same message.

### TC-TND-ACC-004 - Every screen sends a visitor to the login page
- **Priority:** P1 | **Type:** Security | **Test:** `test_every_screen_sends_a_visitor_to_the_login_page`
- **Objective:** None of the 15 screens may open without a login.
- **Steps:**
  1. Without signing in, open each screen address (Dashboard, Tenders, Inbox ... Account)
  2. Look at the address and the page
- **Expected result:** Each one lands on /login with the password box.

### TC-TND-ACC-005 - Every API read needs a login
- **Priority:** P1 | **Type:** Security | **Test:** `test_every_api_read_needs_a_login`
- **Objective:** The documented read calls must refuse anonymous callers.
- **Steps:**
  1. Without a login, GET each endpoint of section 11.2 (auth/me, projects, tender workspace, approval, inbox, learning, agents, chat, dashboards)
  2. Read the status and the message
- **Expected result:** Each answers HTTP 401 with 'Sign in to continue.'

### TC-TND-ACC-006 - Forgot-password form asks only for an e-mail
- **Priority:** P2 | **Type:** Functional | **Test:** `test_forgot_password_form_asks_only_for_an_email`
- **Objective:** A visitor can ask for a reset link without a password.
- **Steps:**
  1. Open the login page
  2. Press Forgot password?
  3. Look at the form
  4. Press Back to sign in
- **Expected result:** Heading 'Forgot your password?', one e-mail box, a Send reset link button and no password box; Back to sign in returns to the login form.

### TC-TND-ACC-007 - Sign-up form states the password rule
- **Priority:** P1 | **Type:** Validation | **Test:** `test_sign_up_form_states_the_password_rule`
- **Objective:** Documentation 9: a password has at least 10 characters with a letter and a number or symbol.
- **Steps:**
  1. Open the login page
  2. Press No account? Sign up
  3. Read the form
- **Expected result:** The text 'At least 10 characters, with a letter and a number or symbol', two password boxes (password and confirm) and a Sign up button.

### TC-TND-ACC-008 - Password box hides what is typed
- **Priority:** P1 | **Type:** Security | **Test:** `test_password_box_hides_what_is_typed`
- **Objective:** Passwords must not be shown on screen.
- **Steps:**
  1. Open the login page
  2. Inspect the password box
- **Expected result:** The box is of type password with autocomplete current-password.

## Sign-in page quality

### TC-TND-UIQ-001 - Sign-in page has a title, heading, language and viewport
- **Priority:** P2 | **Type:** Functional | **Test:** `test_login_page_has_title_heading_language_and_viewport`
- **Objective:** Basic page quality.
- **Steps:**
  1. Open the login page
  2. Read the title, the heading and the page settings
- **Expected result:** The title names ELV Tender AI, there is a heading, lang is en and a viewport tag exists.

### TC-TND-UIQ-002 - Sign-in page has no JavaScript errors
- **Priority:** P2 | **Type:** Functional | **Test:** `test_login_page_has_no_javascript_errors`
- **Objective:** No script crashes on the first page a user sees.
- **Steps:**
  1. Open the login page
  2. Wait two seconds
  3. Collect page errors
- **Expected result:** No JavaScript error.

### TC-TND-UIQ-003 - Sign-in page does not scroll sideways on a phone
- **Priority:** P2 | **Type:** Usability | **Test:** `test_login_page_does_not_scroll_sideways_on_a_phone`
- **Objective:** The login works on a 375px phone screen.
- **Steps:**
  1. Set the screen to 375 x 740
  2. Open the login page
  3. Compare the page width with the screen
- **Expected result:** The page is not wider than the screen.

### TC-TND-UIQ-004 - Brand logo is served from the brand folder
- **Priority:** P3 | **Type:** Functional | **Test:** `test_brand_logo_is_served_from_the_brand_folder`
- **Objective:** Documentation 11.1: the light and dark logos come from /brand/.
- **Steps:**
  1. Open the login page
  2. Find the logo image
  3. Request its address
- **Expected result:** The logo address contains /brand/ and answers HTTP 200.

## Screens

### TC-TND-SCR-001 - Every screen opens without errors
- **Priority:** P1 | **Type:** Functional | **Test:** `test_every_screen_opens_without_errors`
- **Objective:** The 15 sidebar screens of documentation section 3 all open.
- **Steps:**
  1. Sign in as the Admin (credentials from .env)
  2. Open each screen: Dashboard, Tenders, Inbox, Activity, Learning loop, Library chat, Documents, Review queue, Vendors, Rules and standards, Team, Company, Model configuration, AI usage, Account
  3. Look at the page
- **Expected result:** Each screen stays signed in, shows content and raises no JavaScript error.

### TC-TND-SCR-002 - Sidebar has the Work, Knowledge and Admin sections
- **Priority:** P1 | **Type:** Functional | **Test:** `test_sidebar_has_the_work_knowledge_and_admin_sections`
- **Objective:** Documentation 3: three sidebar sections.
- **Steps:**
  1. Sign in as the Admin (credentials from .env)
  2. Open the Dashboard
  3. Read the sidebar
- **Expected result:** The sections Work, Knowledge and Admin are shown.

### TC-TND-SCR-003 - Top bar has search, inbox, theme and the account menu
- **Priority:** P2 | **Type:** Functional | **Test:** `test_top_bar_has_search_inbox_theme_and_account_menu`
- **Objective:** Documentation 3: top bar controls (the app now shows a Search button with Ctrl K, and Sign out inside the Account menu).
- **Steps:**
  1. Sign in as the Admin (credentials from .env)
  2. Open the Dashboard
  3. Read the top bar
  4. Open the Account menu
- **Expected result:** Search, Inbox and the theme switch are visible, and the Account menu offers Sign out.

### TC-TND-SCR-004 - Tenders list shows the status chips, filters and New tender
- **Priority:** P1 | **Type:** Functional | **Test:** `test_tenders_list_shows_the_status_chips_filters_and_new_tender`
- **Objective:** Documentation 3: the tender list.
- **Steps:**
  1. Sign in as the Admin (credentials from .env)
  2. Open Tenders
  3. Read the top of the list
- **Expected result:** Chips Waiting for inputs, At Gate 1, At Gate 2 and Due within 7 days, and a New tender button.

### TC-TND-SCR-005 - Activity page offers the documented filters
- **Priority:** P2 | **Type:** Functional | **Test:** `test_activity_page_offers_the_documented_filters`
- **Objective:** Documentation 3: the audit trail can be filtered.
- **Steps:**
  1. Sign in as the Admin (credentials from .env)
  2. Open Activity
  3. Read the filters
- **Expected result:** Filters Gates & approvals and Status changes (besides Everything and Work on a tender).

### TC-TND-SCR-006 - Learning loop has its three tabs
- **Priority:** P2 | **Type:** Functional | **Test:** `test_learning_loop_has_its_three_tabs`
- **Objective:** Documentation 8: Lessons and rules, Engineer reviews and Change history.
- **Steps:**
  1. Sign in as the Admin (credentials from .env)
  2. Open Learning loop
  3. Read the tabs
- **Expected result:** All three tabs are shown.

### TC-TND-SCR-007 - Review queue has its six tabs
- **Priority:** P2 | **Type:** Functional | **Test:** `test_review_queue_has_its_six_tabs`
- **Objective:** Documentation 3: the human approval queue.
- **Steps:**
  1. Sign in as the Admin (credentials from .env)
  2. Open Review queue
  3. Read the tabs
- **Expected result:** Conflicts, Rules and limits, New vendors and systems, Calculators, New attributes and Unmatched prices.

### TC-TND-SCR-008 - Team page has People, Roles and Permissions
- **Priority:** P2 | **Type:** Functional | **Test:** `test_team_page_has_people_roles_and_permissions`
- **Objective:** Documentation 9.
- **Steps:**
  1. Sign in as the Admin (credentials from .env)
  2. Open Team
  3. Read the tabs
- **Expected result:** People, Roles and Permissions tabs.

### TC-TND-SCR-009 - AI usage offers 7, 30 and 90 day periods
- **Priority:** P2 | **Type:** Functional | **Test:** `test_ai_usage_offers_7_30_and_90_day_periods`
- **Objective:** Documentation 3 and 10.
- **Steps:**
  1. Sign in as the Admin (credentials from .env)
  2. Open AI usage
  3. Read the period choices
- **Expected result:** 7, 30 and 90 days can be chosen.

### TC-TND-SCR-010 - Account page states the password rule
- **Priority:** P2 | **Type:** Functional | **Test:** `test_account_page_states_the_password_rule`
- **Objective:** Documentation 3: a new password needs at least 10 characters.
- **Steps:**
  1. Sign in as the Admin (credentials from .env)
  2. Open Account
  3. Read the password section
- **Expected result:** The 10 character rule is stated.

### TC-TND-SCR-011 - Chat page names the model and says it cannot approve a gate
- **Priority:** P1 | **Type:** Security | **Test:** `test_chat_page_names_the_model_and_says_it_cannot_approve_a_gate`
- **Objective:** Documentation 1: the assistant can never approve a gate.
- **Steps:**
  1. Sign in as the Admin (credentials from .env)
  2. Open Library chat
  3. Read the page
- **Expected result:** The page shows the answering model and states that the assistant never approves a gate.

## Tender pipeline and gates

### TC-TND-PIP-001 - Tender page shows the seven steps in order
- **Priority:** P1 | **Type:** Functional | **Test:** `test_tender_page_shows_the_seven_steps_in_order`
- **Objective:** Documentation 2: Inputs, CAD extraction, BOQ reconciliation, Specifications, System design, Engineer review, Quotation.
- **Steps:**
  1. Sign in as the Admin (credentials from .env)
  2. Open the test tender (TENDER_TEST_ID)
  3. Read the step tabs
- **Expected result:** All seven steps, in that order, and no JavaScript error.

### TC-TND-PIP-002 - Steps 4 to 7 stay locked until Gate 1 is approved
- **Priority:** P1 | **Type:** Functional | **Test:** `test_steps_4_to_7_stay_locked_until_gate_1_is_approved`
- **Objective:** Documentation 2: nothing after the quantity baseline can be used before Gate 1.
- **Steps:**
  1. Sign in as the Admin (credentials from .env)
  2. Open a tender that is still at Gate 1
  3. Look at the tabs Specifications, System design, Engineer review and Quotation
- **Expected result:** All four are locked.

### TC-TND-PIP-003 - Approve quantity baseline is disabled while blockers remain
- **Priority:** P1 | **Type:** Functional | **Test:** `test_approve_quantity_baseline_is_disabled_while_blockers_remain`
- **Objective:** Documentation 2 step 3: unmapped BOQ lines or unknown symbols block Gate 1.
- **Steps:**
  1. Sign in as the Admin (credentials from .env)
  2. Open a tender with unmapped lines or unknown symbols
  3. Go to BOQ reconciliation
  4. Look at Approve quantity baseline
- **Expected result:** The button is disabled.

### TC-TND-PIP-004 - Inputs step accepts the documented file types
- **Priority:** P2 | **Type:** Functional | **Test:** `test_inputs_step_accepts_the_documented_file_types`
- **Objective:** Documentation 2 step 1: drawings DXF, DWG, PDF up to 200 MB; BOQ CSV, Excel, Word, PDF up to 50 MB.
- **Steps:**
  1. Sign in as the Admin (credentials from .env)
  2. Open the test tender (TENDER_TEST_ID)
  3. Open Inputs
  4. Read the file boxes and the limits
- **Expected result:** DXF, DWG and PDF, XLSX and CSV are offered and the 200 MB and 50 MB limits are stated.

### TC-TND-PIP-005 - CAD extraction shows its counters and Re-run
- **Priority:** P2 | **Type:** Functional | **Test:** `test_cad_extraction_shows_its_counters_and_rerun`
- **Objective:** Documentation 2 step 2.
- **Steps:**
  1. Sign in as the Admin (credentials from .env)
  2. Open the test tender (TENDER_TEST_ID)
  3. Open CAD extraction
  4. Read the page
- **Expected result:** Devices counted, symbols to map and the Compare legend with BOQ control are shown.

### TC-TND-PIP-006 - BOQ reconciliation uses the documented statuses and choices
- **Priority:** P1 | **Type:** Functional | **Test:** `test_boq_reconciliation_uses_the_documented_statuses_and_choices`
- **Objective:** Documentation 2 step 3: Match, Quantity differs, Drawing only, BOQ only; Clarification letter; Gate 1 button.
- **Steps:**
  1. Sign in as the Admin (credentials from .env)
  2. Open the test tender (TENDER_TEST_ID)
  3. Open BOQ reconciliation
  4. Read the rows and the controls
- **Expected result:** A row status, the Clarification letter and the Approve quantity baseline button are shown.

### TC-TND-PIP-007 - Specifications are marked as read by the model (advisory)
- **Priority:** P2 | **Type:** Functional | **Test:** `test_specifications_are_marked_as_read_by_the_model_in_advisory`
- **Objective:** Documentation 2 step 4: engineers must check the model's reading.
- **Steps:**
  1. Sign in as the Admin (credentials from .env)
  2. Open a tender past Gate 1
  3. Open Specifications
  4. Read the requirements
- **Expected result:** The reading is marked Model (advisory).

### TC-TND-PIP-008 - System design lists the vendor pack, checks and a selected design
- **Priority:** P2 | **Type:** Functional | **Test:** `test_system_design_lists_vendor_pack_checks_and_a_selected_design`
- **Objective:** Documentation 2 step 5.
- **Steps:**
  1. Sign in as the Admin (credentials from .env)
  2. Open a tender past Gate 1
  3. Open System design
  4. Read the designs
- **Expected result:** Vendor pack, bitrate or storage and the validation checks are shown.

### TC-TND-PIP-009 - Quotation is marked DRAFT until Gate 2 and offers all exports
- **Priority:** P1 | **Type:** Functional | **Test:** `test_quotation_is_marked_draft_until_gate_2_and_offers_all_exports`
- **Objective:** Documentation 2 step 7 and 11.4: exports carry DRAFT until the design is signed off.
- **Steps:**
  1. Sign in as the Admin (credentials from .env)
  2. Open a tender at Gate 2
  3. Open Quotation
- **Expected result:** DRAFT is shown while Gate 2 is open, and PDF, Excel, CSV and Email exports exist.

### TC-TND-PIP-010 - Quotation margin is (sell - cost) / sell
- **Priority:** P1 | **Type:** Functional | **Test:** `test_quotation_margin_is_sell_minus_cost_over_sell`
- **Objective:** Documentation 2 step 7: the summary shows cost, sell price and gross margin %.
- **Steps:**
  1. Sign in as the Admin (credentials from .env)
  2. Open the test tender (TENDER_TEST_ID)
  3. Open Quotation
  4. Read cost, sell price and margin %
- **Expected result:** The shown margin % equals (sell - cost) / sell within 0.6 points.

### TC-TND-PIP-011 - Commercial terms offer markup, currency and Apply terms
- **Priority:** P2 | **Type:** Functional | **Test:** `test_commercial_terms_offer_markup_currency_and_apply`
- **Objective:** Documentation 2 step 7: markup %, USD or EUR with an exchange rate.
- **Steps:**
  1. Sign in as the Admin (credentials from .env)
  2. Open the test tender (TENDER_TEST_ID)
  3. Open Quotation
  4. Read the commercial terms
- **Expected result:** Markup, USD, EUR and Apply terms are shown.

### TC-TND-PIP-012 - The tender page offers Ask about this tender
- **Priority:** P3 | **Type:** Functional | **Test:** `test_the_tender_page_offers_ask_about_this_tender`
- **Objective:** Documentation 3: the chat is also available per tender.
- **Steps:**
  1. Sign in as the Admin (credentials from .env)
  2. Open the test tender (TENDER_TEST_ID)
  3. Look for the chat entry
- **Expected result:** Ask about this tender is shown.

### TC-TND-PIP-013 - CAD extraction offers Re-run extraction
- **Priority:** P3 | **Type:** Functional | **Test:** `test_cad_extraction_offers_rerun_extraction`
- **Objective:** Documentation 2 step 2 lists a Re-run extraction control.
- **Steps:**
  1. Sign in as the Admin (credentials from .env)
  2. Open the test tender (TENDER_TEST_ID)
  3. Open CAD extraction
  4. Look for Re-run extraction
- **Expected result:** The control is shown. Today it is not shown on a tender whose Gate 1 is approved (known issue).

## Rules and standards

### TC-TND-RUL-001 - Engineering rules list all ten rules as Active
- **Priority:** P1 | **Type:** Functional | **Test:** `test_engineering_rules_list_all_ten_rules_as_active`
- **Objective:** Documentation 5: R-GEN-01, R-CCTV-01 to 06 and R-FA-01 to 03.
- **Steps:**
  1. Sign in as the Admin (credentials from .env)
  2. Open Rules and standards
  3. Read the Engineering rules table
- **Expected result:** All ten rule IDs are listed and each is Active.

### TC-TND-RUL-002 - Engineering rule values match the documentation
- **Priority:** P1 | **Type:** Functional | **Test:** `test_engineering_rule_values_match_the_documentation`
- **Objective:** The calculation constants must be the documented ones.
- **Steps:**
  1. Sign in as the Admin (credentials from .env)
  2. Open Rules and standards
  3. Read the rule settings
- **Expected result:** spare_pct 20, loop_reserve_pct 20, max_devices_per_isolation 32, alarm_min 30, standby_h 24, safety_factor 1.25.

### TC-TND-RUL-003 - Eleven countries and nine standards are listed
- **Priority:** P2 | **Type:** Functional | **Test:** `test_eleven_countries_and_nine_standards_are_listed`
- **Objective:** Documentation 5: supported countries and the standards register.
- **Steps:**
  1. Sign in as the Admin (credentials from .env)
  2. Open Rules and standards
  3. Open Standards by country
  4. Read the page
- **Expected result:** Bahrain, France, Germany, India, Kuwait, Oman, Qatar, Saudi Arabia, UAE, United Kingdom, United States and the nine standards (EN 62676-4 ... UAE FLSC).

### TC-TND-RUL-004 - Rules and standards has its four tabs
- **Priority:** P2 | **Type:** Functional | **Test:** `test_rules_and_standards_has_its_four_tabs`
- **Objective:** Documentation 3 and 5.
- **Steps:**
  1. Sign in as the Admin (credentials from .env)
  2. Open Rules and standards
  3. Read the tabs
- **Expected result:** Engineering rules, Standards by country, Symbol library and BOQ memory.

## Roles and permissions

### TC-TND-ROL-001 - A Sales user cannot use the admin pages
- **Priority:** P1 | **Type:** Security | **Test:** `test_a_sales_user_cannot_use_the_admin_pages`
- **Objective:** Documentation 9: administration is for Admins.
- **Steps:**
  1. Sign in as the Sales user
  2. Open Team, Company, Model configuration and AI usage by address
- **Expected result:** Each one sends the user away or refuses; no admin control is shown.

### TC-TND-ROL-002 - The Sales sidebar has no admin section
- **Priority:** P1 | **Type:** Security | **Test:** `test_the_sales_sidebar_has_no_admin_section`
- **Objective:** A Sales user does not even see the admin links.
- **Steps:**
  1. Sign in as the Sales user
  2. Read the sidebar
- **Expected result:** Team, Company, Model configuration and AI usage are not listed.

### TC-TND-ROL-003 - A Sales user sees no more tenders than the Admin
- **Priority:** P1 | **Type:** Security | **Test:** `test_a_sales_user_sees_no_more_tenders_than_the_admin`
- **Objective:** Documentation 9: without See every tender a user sees only their own.
- **Steps:**
  1. Sign in as the Admin and read /api/projects
  2. Sign in as Sales and read /api/projects
  3. Compare the counts
- **Expected result:** Sales sees the same or fewer projects.

### TC-TND-ROL-004 - The logged-in user is described by /api/auth/me
- **Priority:** P2 | **Type:** Functional | **Test:** `test_the_logged_in_user_is_described_by_auth_me`
- **Objective:** Documentation 11.2: the current user and permissions.
- **Steps:**
  1. Sign in as the Admin
  2. GET /api/auth/me
- **Expected result:** HTTP 200 and the profile lists the Admin role.

## AI models and usage

### TC-TND-AIU-001 - Model page states that quote numbers never depend on the AI
- **Priority:** P1 | **Type:** Functional | **Test:** `test_model_page_states_that_quote_numbers_never_depend_on_the_ai`
- **Objective:** Documentation 1: the core principle of the product.
- **Steps:**
  1. Sign in as the Admin (credentials from .env)
  2. Open Model configuration
  3. Read the page
- **Expected result:** The sentence 'Quote numbers never depend on the AI model' is shown.

### TC-TND-AIU-002 - Exactly one AI provider is used for generation
- **Priority:** P1 | **Type:** Functional | **Test:** `test_exactly_one_ai_provider_is_used_for_generation`
- **Objective:** Documentation 10: one provider is marked Used for generation.
- **Steps:**
  1. Sign in as the Admin (credentials from .env)
  2. Open Model configuration
  3. Count the providers marked Used for generation
- **Expected result:** Exactly one.

### TC-TND-AIU-003 - AI keys are never shown in clear
- **Priority:** P1 | **Type:** Security | **Test:** `test_ai_keys_are_never_shown_in_clear`
- **Objective:** Documentation 10: keys are stored masked.
- **Steps:**
  1. Sign in as the Admin (credentials from .env)
  2. Open Model configuration
  3. Look for key or token text
- **Expected result:** No API key or token is visible.

## Known issues (documentation 13)

### TC-TND-KNW-001 - No tender is overdue and blocked at Gate 1
- **Priority:** P1 | **Type:** Functional | **Test:** `test_no_tender_is_overdue_and_blocked_at_gate_1`
- **Objective:** Documentation 13: many tenders are overdue and blocked at Gate 1 by unknown symbols (Jaroudi 1: 1,066).
- **Steps:**
  1. Sign in as the Admin (credentials from .env)
  2. Open Tenders
  3. Look for overdue tenders
- **Expected result:** No tender is overdue. Today the list has overdue ones (known issue).

### TC-TND-KNW-002 - Every quotation line has a price in the price book
- **Priority:** P1 | **Type:** Functional | **Test:** `test_every_quotation_line_has_a_price_in_the_price_book`
- **Objective:** Documentation 13: tender #15 shows $0.00 for six CCTV lines, so the $43,300 sell price understates the total.
- **Steps:**
  1. Sign in as the Admin (credentials from .env)
  2. Open the test tender (TENDER_TEST_ID)
  3. Open Quotation
  4. Search for 'No price in the price book'
- **Expected result:** No unpriced line. Today six lines are unpriced (known issue).

### TC-TND-KNW-003 - Access control and fire alarm are sized in the quotation
- **Priority:** P2 | **Type:** Functional | **Test:** `test_access_control_and_fire_alarm_are_sized_in_the_quotation`
- **Objective:** Documentation 13: they are not yet sized or quoted in some tenders.
- **Steps:**
  1. Sign in as the Admin (credentials from .env)
  2. Open the test tender (TENDER_TEST_ID)
  3. Open Quotation
  4. Look for 'not sized in this release'
- **Expected result:** Every system is sized. Today some are not (known issue).

### TC-TND-KNW-004 - No test or demo tender is mixed with real ones
- **Priority:** P3 | **Type:** Functional | **Test:** `test_no_test_or_demo_tender_is_mixed_with_real_ones`
- **Objective:** Documentation 13: tenders named Test, test and abc should be archived.
- **Steps:**
  1. Sign in as the Admin (credentials from .env)
  2. Open Tenders
  3. Look for tenders named Test or abc
- **Expected result:** None. Today they are in the list (known issue).

### TC-TND-KNW-005 - A fallback AI model is configured
- **Priority:** P2 | **Type:** Functional | **Test:** `test_a_fallback_ai_model_is_configured`
- **Objective:** Documentation 13: only one provider and model is configured, no fallback.
- **Steps:**
  1. Sign in as the Admin (credentials from .env)
  2. Open Model configuration
  3. Look for a fallback
- **Expected result:** A fallback is set. Today none is (known issue).

### TC-TND-KNW-006 - Service rates come from the price book
- **Priority:** P3 | **Type:** Functional | **Test:** `test_service_rates_come_from_the_price_book`
- **Objective:** Documentation 13: installation ($85 per device) and commissioning ($3,800 per system) are fixed engine constants.
- **Steps:**
  1. Sign in as the Admin (credentials from .env)
  2. Open the test tender (TENDER_TEST_ID)
  3. Open Quotation
  4. Look for the fixed engine rate warning
- **Expected result:** Rates are editable price-book entries. Today they are fixed (known issue).

## Write actions (opt-in)

### TC-TND-WRT-001 - A new tender can be created and receives a package
- **Priority:** P1 | **Type:** Functional | **Test:** `test_a_new_tender_can_be_created_and_receives_a_package`
- **Objective:** Documentation 14 steps 1 and 2: create a tender and upload drawings, BOQ and specification.
- **Steps:**
  1. Sign in as the Admin (credentials from .env)
  2. Tenders > New tender
  3. Upload a drawing, a BOQ and a specification
  4. Continue
- **Expected result:** The tender moves from draft to in progress and the files can be downloaded again. (Not wired up yet: needs sample files and a wipeable project.)

### TC-TND-WRT-002 - Gate 1 can be approved by the owner and unlocks steps 4 to 7
- **Priority:** P1 | **Type:** Functional | **Test:** `test_gate_1_can_be_approved_by_the_owner_and_unlocks_steps_4_to_7`
- **Objective:** Documentation 1 and 2.
- **Steps:**
  1. Clear every blocker of a test tender
  2. Press Approve quantity baseline
  3. Look at the tabs
- **Expected result:** Gate 1 is signed and steps 4 to 7 open. (Not wired up yet.)

### TC-TND-WRT-003 - Gate 2 sign-off removes the DRAFT mark from exports
- **Priority:** P1 | **Type:** Functional | **Test:** `test_gate_2_sign_off_removes_the_draft_mark_from_exports`
- **Objective:** Documentation 2 step 6 and 11.4.
- **Steps:**
  1. Open a test tender at Gate 2
  2. Press Sign off the design
  3. Export the quotation
- **Expected result:** The export no longer says DRAFT. (Not wired up yet.)
