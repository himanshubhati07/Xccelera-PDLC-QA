# Xccelera Studio - test cases

Source: the live API/UI of https://studio.xccelera.ai and the demo document *PDLC demo on 15 December*.

**109 test functions.** Priority P1 = must pass, P2 = high, P3 = medium. A case marked 'PDF' compares the platform with the demo document.

## Studio API

### TC-STU-ACL-001 - Protected endpoints require login
- **Priority:** P1 | **Type:** Security | **Test:** `test_protected_endpoint_requires_login`
- **Objective:** No data endpoint may answer without a token (runs once per endpoint: me, projects, users, roles, agents, skills, playbooks, approvals, audit, model catalog).
- **Steps:**
  1. Call the endpoint without an Authorization header
- **Expected result:** HTTP 401 for every endpoint.

### TC-STU-ACL-002 - Invalid tokens are rejected
- **Priority:** P1 | **Type:** Security | **Test:** `test_invalid_token_is_rejected`
- **Objective:** Garbage or fake tokens must not grant access.
- **Steps:**
  1. Call GET /projects with 'garbage', 'a.b.c' and a bare 'Bearer'
- **Expected result:** HTTP 401 each time.

### TC-STU-ACL-003 - A token with a changed signature is rejected
- **Priority:** P1 | **Type:** Security | **Test:** `test_tampered_token_signature_is_rejected`
- **Objective:** A forged token must not be trusted.
- **Steps:**
  1. Log in as the admin (credentials from .env)
  2. Change the last characters of the token signature
  3. Call GET /auth/me with it
- **Expected result:** HTTP 401.

### TC-STU-ACL-004 - Unknown API route gives a clean 404
- **Priority:** P2 | **Type:** Security | **Test:** `test_unknown_api_route_returns_json_404_not_a_stack_trace`
- **Objective:** Errors must not expose internals.
- **Steps:**
  1. Call GET /this-route-does-not-exist while logged in
  2. Read the body
- **Expected result:** HTTP 404 and no Traceback or file paths in the body.

### TC-STU-AGT-001 - Agents have a valid tier and model
- **Priority:** P1 | **Type:** Data consistency | **Test:** `test_agents_have_a_valid_tier_and_model`
- **Objective:** Every AI agent is configured with a known tier and a well-formed model id.
- **Steps:**
  1. Call GET /agents
  2. Check keys are unique
  3. Check tier is strong, medium or fast
  4. Check the model looks like provider/model
- **Expected result:** At least 10 agents, unique keys, valid tiers, valid model ids, a name and description for each.

### TC-STU-AGT-002 - Every skill belongs to a known agent
- **Priority:** P2 | **Type:** Data consistency | **Test:** `test_every_skill_belongs_to_a_known_agent`
- **Objective:** No skill is orphaned.
- **Steps:**
  1. Call GET /agents and GET /skills
  2. Match each skill's agent_key to an agent
- **Expected result:** Unique skill keys and no skill with an unknown agent.

### TC-STU-APR-001 - Pending approvals point at real runs and projects
- **Priority:** P2 | **Type:** Data consistency | **Test:** `test_pending_approvals_point_at_real_runs_and_projects`
- **Objective:** The Inbox is trustworthy.
- **Steps:**
  1. Call GET /approvals
  2. For each, check the project exists and open its run
- **Expected result:** Every approval has an id, run and project that exist.

### TC-STU-AUD-001 - Audit log is complete and newest first
- **Priority:** P2 | **Type:** Data consistency | **Test:** `test_audit_log_entries_are_complete_and_newest_first`
- **Objective:** The audit trail can be relied on.
- **Steps:**
  1. Call GET /audit
  2. Check unique ids, ordering and that each entry has an action and an actor
- **Expected result:** Non-empty, unique ids, newest first, each with action and actor.

### TC-STU-AUTH-001 - Login with valid credentials returns tokens
- **Priority:** P1 | **Type:** Functional | **Test:** `test_login_with_valid_credentials_returns_tokens`
- **Objective:** A valid admin can sign in and receives a bearer access token and a refresh token.
- **Steps:**
  1. POST /auth/login with the admin e-mail and password
  2. Check token_type, the JWT shape, the refresh token and expires_in
- **Expected result:** HTTP 200 with a bearer JWT access token, a refresh token of 32+ characters and a positive expires_in.

### TC-STU-AUTH-002 - Wrong password is rejected
- **Priority:** P1 | **Type:** Security | **Test:** `test_login_with_wrong_password_is_rejected`
- **Objective:** A wrong password must never produce a token.
- **Steps:**
  1. POST /auth/login with the admin e-mail and a wrong password
  2. Inspect the response
- **Expected result:** HTTP 401 and no access token anywhere in the body.

### TC-STU-AUTH-003 - Login error does not reveal which e-mails exist
- **Priority:** P2 | **Type:** Security | **Test:** `test_login_error_does_not_reveal_whether_the_email_exists`
- **Objective:** Prevent user enumeration: a wrong password and an unknown e-mail must look identical.
- **Steps:**
  1. Log in with a real e-mail and a wrong password
  2. Log in with an e-mail that does not exist
  3. Compare status and message
- **Expected result:** Both return 401 with the same message.

### TC-STU-AUTH-004 - Login with missing fields is a client error
- **Priority:** P2 | **Type:** Validation | **Test:** `test_login_with_missing_fields_is_a_client_error`
- **Objective:** Incomplete login requests fail cleanly instead of crashing the server.
- **Steps:**
  1. POST /auth/login with an empty body, only an e-mail, only a password, and blank values
- **Expected result:** Every case returns a 4xx status, never a 5xx.

### TC-STU-AUTH-005 - Login with malformed JSON is a client error
- **Priority:** P2 | **Type:** Validation | **Test:** `test_login_with_malformed_json_is_a_client_error`
- **Objective:** A broken request body must not cause a server error.
- **Steps:**
  1. POST /auth/login with the text '{not json'
- **Expected result:** A 4xx response.

### TC-STU-AUTH-006 - /auth/me returns the logged-in admin
- **Priority:** P1 | **Type:** Functional | **Test:** `test_me_returns_the_logged_in_admin`
- **Objective:** The profile endpoint matches the account that signed in.
- **Steps:**
  1. Log in as the admin (credentials from .env)
  2. Call GET /auth/me
- **Expected result:** E-mail equals the login e-mail, is_admin is true and memberships is a list.

### TC-STU-AUTH-007 - Refresh token issues a new access token
- **Priority:** P2 | **Type:** Functional | **Test:** `test_refresh_token_issues_a_new_access_token`
- **Objective:** Sessions can be extended without typing the password again.
- **Steps:**
  1. Log in and keep the refresh token
  2. POST /auth/refresh with it
- **Expected result:** HTTP 200 with a new JWT access token.

### TC-STU-AUTH-008 - A fake refresh token is rejected
- **Priority:** P2 | **Type:** Security | **Test:** `test_garbage_refresh_token_is_rejected`
- **Objective:** Only genuine refresh tokens can create sessions.
- **Steps:**
  1. POST /auth/refresh with a made-up token
- **Expected result:** A 4xx response and no access token.

### TC-STU-AUTH-009 - Access token lifetime is short and consistent
- **Priority:** P2 | **Type:** Security | **Test:** `test_access_token_lifetime_matches_expires_in`
- **Objective:** Tokens expire when the API says they do, and carry no secrets.
- **Steps:**
  1. Decode the JWT payload (no verification)
  2. Compare exp minus iat with expires_in
  3. Search the claims for a password
- **Expected result:** exp - iat equals expires_in, the lifetime is at most one hour and no password is in the claims.

### TC-STU-HLT-001 - Health and readiness endpoints report OK
- **Priority:** P1 | **Type:** Functional | **Test:** `test_health_and_readiness_endpoints_report_ok`
- **Objective:** Confirm the backend is up and its database is reachable before anything else is tested.
- **Steps:**
  1. Call GET /healthz
  2. Call GET /readyz
  3. Read the status and db fields
- **Expected result:** Both return HTTP 200, status is ok and the database is reported ready.

### TC-STU-MOD-001 - Model catalogue lists providers with models
- **Priority:** P2 | **Type:** Data consistency | **Test:** `test_model_catalog_lists_providers_with_models`
- **Objective:** Model choice in settings has real data behind it.
- **Steps:**
  1. Call GET /model-catalog/providers
  2. Check unique ids and that featured providers have models
  3. Open the models of the first featured provider
- **Expected result:** At least 5 providers, unique ids, featured providers have models, the first lists models.

### TC-STU-PLB-001 - Published playbooks have steps and valid gates
- **Priority:** P1 | **Type:** Functional | **Test:** `test_published_playbooks_have_steps_and_valid_gates`
- **Objective:** Workflows are usable.
- **Steps:**
  1. Call GET /playbooks
  2. For each published playbook check steps > 0 and that the gate count is sensible (a step may be followed by several gates)
- **Expected result:** Unique keys, at least one published playbook, sensible step and gate counts.

### TC-STU-PLB-002 - Main delivery playbooks exist
- **Priority:** P1 | **Type:** Functional | **Test:** `test_main_delivery_playbooks_exist`
- **Objective:** The core workflows are available.
- **Steps:**
  1. Call GET /playbooks
  2. Look for pdlc, bugfix and change playbooks
- **Expected result:** All three are present.

### TC-STU-PLB-003 - Playbook detail matches its summary
- **Priority:** P2 | **Type:** Data consistency | **Test:** `test_playbook_detail_matches_its_summary`
- **Objective:** List and detail agree.
- **Steps:**
  1. Call GET /playbooks
  2. Open the first six playbooks
  3. Compare key and name
- **Expected result:** Same key and name in list and detail.

### TC-STU-PRJ-001 - Projects have unique ids and keys
- **Priority:** P1 | **Type:** Functional | **Test:** `test_projects_have_unique_ids_and_keys`
- **Objective:** The project list is well formed.
- **Steps:**
  1. Call GET /projects
  2. Check id, key and name
  3. Check uniqueness
- **Expected result:** At least one project, sensible keys, no duplicate ids or keys.

### TC-STU-PRJ-002 - Project detail matches the list
- **Priority:** P2 | **Type:** Data consistency | **Test:** `test_project_detail_matches_the_list`
- **Objective:** List and detail views show the same facts.
- **Steps:**
  1. Call GET /projects
  2. Open the first five projects one by one
  3. Compare id, key, name, client and industry
- **Expected result:** No field differs.

### TC-STU-PRJ-003 - Unknown project returns a client error
- **Priority:** P2 | **Type:** Functional | **Test:** `test_unknown_project_returns_404_not_a_server_error`
- **Objective:** Bad project ids are handled cleanly.
- **Steps:**
  1. GET /projects/<unknown uuid>
  2. GET /projects/not-a-uuid
- **Expected result:** 404/422 for the unknown id and a 4xx for the invalid one, never a 5xx.

### TC-STU-PRJ-004 - Projects expose settings, connectors and steering
- **Priority:** P2 | **Type:** Data consistency | **Test:** `test_each_project_exposes_settings_connectors_and_steering`
- **Objective:** Each project's configuration pages have data.
- **Steps:**
  1. For the first three projects call settings, connectors and steering
  2. Check required fields
- **Expected result:** Settings have name and label, connectors have key, name and status, steering has version and guardrails.

### TC-STU-PRJ-005 - Each project lists its runs
- **Priority:** P2 | **Type:** Functional | **Test:** `test_each_project_lists_its_runs`
- **Objective:** The run list works for every project.
- **Steps:**
  1. Call GET /projects/<id>/runs for every project
  2. Check each run has an id and status
- **Expected result:** A list for every project; each run has id and status.

### TC-STU-ROL-001 - Every role has a key, label and permissions
- **Priority:** P1 | **Type:** Functional | **Test:** `test_every_role_has_key_label_and_permissions`
- **Objective:** The role list that drives approvals is complete.
- **Steps:**
  1. Log in as the admin (credentials from .env)
  2. Call GET /roles
  3. Check each role
- **Expected result:** At least 8 roles, unique keys, every role has a label and a non-empty permission list.

### TC-STU-ROL-002 - Permissions follow least privilege
- **Priority:** P1 | **Type:** Security | **Test:** `test_permissions_follow_least_privilege`
- **Objective:** Builders and analysts cannot approve or manage; team management stays with admin and PM.
- **Steps:**
  1. Read the permission list of every role
  2. Check only known permission names are used
  3. Check ba and dev cannot approve, override or manage the team
  4. Check only admin and pm can manage the team
- **Expected result:** All permissions are known, every role can view, ba/dev are not over-privileged and only admin/pm have manage_team.

### TC-STU-ROL-003 - Memberships point at real projects and roles
- **Priority:** P2 | **Type:** Data consistency | **Test:** `test_memberships_use_existing_projects_and_roles`
- **Objective:** The admin's memberships are consistent with the project and role lists.
- **Steps:**
  1. Call GET /auth/me, /projects and /roles
  2. Match every membership to a project and its roles
- **Expected result:** Every membership references an existing project (same key) and only known roles.

### TC-STU-SEC-001 - Configuration responses do not leak secrets
- **Priority:** P1 | **Type:** Security | **Test:** `test_configuration_responses_do_not_leak_secrets`
- **Objective:** Keys and tokens never come back through the API.
- **Steps:**
  1. Read settings, connectors, model providers and steering of four projects, plus agents
  2. Search for API-key, private-key and token patterns
- **Expected result:** No secret-looking value is found.

### TC-STU-SEC-002 - CORS is not open to every origin with credentials
- **Priority:** P2 | **Type:** Security | **Test:** `test_cors_does_not_allow_any_origin_with_credentials`
- **Objective:** Other websites cannot read a signed-in user's data.
- **Steps:**
  1. Call GET /healthz
  2. Read the CORS response headers
- **Expected result:** Never Access-Control-Allow-Origin * together with credentials true.

### TC-STU-SEC-003 - API schema is not public (known issue)
- **Priority:** P3 | **Type:** Security | **Test:** `test_api_schema_is_not_public_without_login`
- **Objective:** Hide the endpoint list from anonymous visitors in production.
- **Steps:**
  1. Call GET /api/v1/openapi.json without a token
- **Expected result:** 401/403/404. Marked 'known issue' (xfail) while staging keeps it open.

### TC-STU-USR-001 - User list is consistent and exposes no passwords
- **Priority:** P2 | **Type:** Data consistency | **Test:** `test_user_list_is_consistent`
- **Objective:** The team list is accurate and safe.
- **Steps:**
  1. Call GET /users
  2. Compare total with the number of items
  3. Check unique e-mails
  4. Search for password data
- **Expected result:** total equals the item count, e-mails are unique and no password data is returned.

## Demo workflows (PDF)

### TC-STU-WF-001 - Workflow is published under the name used in the demo
- **Priority:** P1 | **Type:** Functional | **Test:** `test_workflow_is_published_under_the_demo_name`
- **Objective:** PDF p.2: the demo shows 'New product build' and 'Feature enhancement'. Both must exist as published workflows under those names.
- **Steps:**
  1. Log in as the admin (credentials from .env)
  2. Open the playbook behind each demo workflow
  3. Compare its name with the PDF
- **Expected result:** Name equals 'New product build' / 'Feature enhancement' and status is published.

### TC-STU-WF-002 - Workflow has the PDF's phases in the PDF's order
- **Priority:** P1 | **Type:** Functional | **Test:** `test_workflow_has_the_phases_listed_in_the_pdf_in_order`
- **Objective:** PDF p.2: New product build has 11 phases, Feature enhancement has 9.
- **Steps:**
  1. Read the phases (steps) of the published playbook
  2. Normalise names (& = and)
  3. Compare count and order with the PDF diagram
- **Expected result:** Same number of phases, same names, same order.

### TC-STU-WF-003 - Each phase is approved by the role named in the PDF
- **Priority:** P1 | **Type:** Security | **Test:** `test_each_phase_is_approved_by_the_role_named_in_the_pdf`
- **Objective:** PDF p.2: after every phase the run waits for the named role(s). 'A and B approve' means both must approve. Runs once per phase of both workflows.
- **Steps:**
  1. Take the phase from the PDF diagram
  2. Find the approval gate(s) that follow it
  3. Compare roles, number of gates and quorum
- **Expected result:** Same roles, same number of gates, and 'and' means all listed roles must approve.

### TC-STU-WF-004 - Development flows straight into Code review
- **Priority:** P2 | **Type:** Functional | **Test:** `test_development_goes_straight_into_code_review_without_a_gate`
- **Objective:** PDF p.2: there is no approval between Development and Code review.
- **Steps:**
  1. Find the Development node
  2. Look at the node right after it
- **Expected result:** The next node is the Code review step, not a gate.

### TC-STU-WF-005 - Release is followed by an automatic health check
- **Priority:** P1 | **Type:** Functional | **Test:** `test_release_is_followed_by_an_automatic_health_check`
- **Objective:** PDF p.2: a release ends with an automatic health check (no human).
- **Steps:**
  1. Find the deploy step
  2. Look at the node after it
- **Expected result:** An automatic (non-human) gate with no roles, such as 'Release healthy?'.

### TC-STU-WF-006 - Every phase uses a skill that exists
- **Priority:** P2 | **Type:** Functional | **Test:** `test_every_phase_names_a_skill_and_every_skill_exists`
- **Objective:** PDF p.1: in each phase agents do the work.
- **Steps:**
  1. Read the skill of every phase of both workflows
  2. Look it up in GET /skills
- **Expected result:** Each phase has a skill_key and the skill exists.

### TC-STU-WF-007 - Every human gate names a role and a reject path
- **Priority:** P2 | **Type:** Functional | **Test:** `test_both_workflows_use_the_same_approval_pattern`
- **Objective:** PDF p.1: both workflows follow the same pattern of agent work then a person approves.
- **Steps:**
  1. List the gates of both workflows
  2. Check each human gate has roles and an on_reject path
- **Expected result:** No human gate is missing a role or a reject path.

## Demo setup (PDF)

### TC-STU-SET-001 - Organisation onboarding exists (domain and type)
- **Priority:** P1 | **Type:** Functional | **Test:** `test_organisation_onboarding_exists_in_the_api`
- **Objective:** PDF p.1 step 1: the admin opens the onboarding page and enters the organisation's domain and type.
- **Steps:**
  1. Read the public API schema
  2. Look for an organisation / tenant / onboarding endpoint
- **Expected result:** An endpoint for organisations or onboarding exists.

### TC-STU-SET-002 - Invite members by e-mail exists
- **Priority:** P1 | **Type:** Functional | **Test:** `test_invite_by_email_exists_in_the_api`
- **Objective:** PDF p.1 step 1: the admin invites members by e-mail.
- **Steps:**
  1. Read the public API schema
  2. Look for an invite / invitation endpoint
- **Expected result:** An invite endpoint exists.

### TC-STU-SET-003 - A member can sign up from the invite e-mail
- **Priority:** P1 | **Type:** Functional | **Test:** `test_member_can_sign_up_from_an_invite`
- **Objective:** PDF p.1 step 2: a member opens the invite, signs up and lands on an empty dashboard.
- **Steps:**
  1. Read the public API schema
  2. Look for a sign-up or accept-invite endpoint
- **Expected result:** A sign-up / accept endpoint exists.

### TC-STU-SET-004 - Admin can create a project and pick a person per role
- **Priority:** P1 | **Type:** Functional | **Test:** `test_admin_can_create_a_project_and_pick_a_person_per_role`
- **Objective:** PDF p.1 step 3: the admin creates a project and assigns BA, PM, architect, tech lead, UX, platform, QA and security.
- **Steps:**
  1. Log in as the admin (credentials from .env)
  2. Check the schema offers create-project and set-members
  3. Check all 8 roles exist in GET /roles
- **Expected result:** Both endpoints exist and the roles ba, pm, arch, techlead, ux, platform, qa and sec all exist.

### TC-STU-SET-005 - Requirement intake, edit workflow and kick-off endpoints exist
- **Priority:** P1 | **Type:** Functional | **Test:** `test_requirement_intake_endpoint_suggests_a_workflow`
- **Objective:** PDF p.1 step 4: type the requirement, PDLC suggests a workflow, edit it, kick it off.
- **Steps:**
  1. Check the schema for intake, compose-workflow and create-run endpoints
- **Expected result:** All three endpoints exist.

### TC-STU-SET-006 - Gate review: approvals name roles and approvers
- **Priority:** P1 | **Type:** Functional | **Test:** `test_approval_decision_endpoint_exists_for_gate_review`
- **Objective:** PDF p.1: after each phase the run waits at a gate and we log in as the named role to approve.
- **Steps:**
  1. Log in as the admin (credentials from .env)
  2. Check the decision endpoint exists
  3. Open the first five pending approvals
- **Expected result:** The decision endpoint exists and each approval names a role and has approvers.

## Demo readiness (PDF)

### TC-STU-RDY-001 - A project has a person for each of the eight roles
- **Priority:** P1 | **Type:** Data consistency | **Test:** `test_a_project_has_a_person_for_each_of_the_eight_roles`
- **Objective:** PDF p.1 step 3 / p.3: the demo project needs a person for each role.
- **Steps:**
  1. Read the members of every project
  2. Collect the filled roles
  3. Compare with the 8 roles
- **Expected result:** At least one project has all eight roles filled.

### TC-STU-RDY-002 - Enough team accounts exist to approve every gate
- **Priority:** P1 | **Type:** Data consistency | **Test:** `test_enough_team_accounts_exist_to_approve_every_gate`
- **Objective:** PDF p.3: Org A needs its members' accounts ready.
- **Steps:**
  1. Call GET /users
  2. Count the accounts
- **Expected result:** At least 4 separate accounts exist.

### TC-STU-RDY-003 - Atlassian and Figma connectors are connected
- **Priority:** P1 | **Type:** Functional | **Test:** `test_atlassian_and_figma_connectors_are_connected`
- **Objective:** PDF p.1 and p.3: phases use Atlassian (Jira) and Figma; the connectors must be ready. Runs once per connector.
- **Steps:**
  1. Read the connectors of every project
  2. Look for status connected
- **Expected result:** At least one project shows the connector as connected.

### TC-STU-RDY-004 - A finished run exists for the Org B showcase
- **Priority:** P1 | **Type:** Functional | **Test:** `test_a_finished_run_exists_for_the_org_b_showcase`
- **Objective:** PDF p.3: Org B has both workflows run to the end. Runs once per workflow.
- **Steps:**
  1. List the runs of every project
  2. Look for a succeeded run of the workflow
- **Expected result:** At least one succeeded run exists.

### TC-STU-RDY-005 - Finished run has every phase output and every approval
- **Priority:** P1 | **Type:** Data consistency | **Test:** `test_finished_run_has_every_phase_output_and_every_approval`
- **Objective:** PDF p.3: every phase's output (PRD, architecture, designs, tickets) and every approval is in place.
- **Steps:**
  1. Open the finished run
  2. Check every step is done and has an output document
  3. Check every gate is approved
- **Expected result:** No missing output and no unapproved gate.

### TC-STU-RDY-006 - Finished-run approvals were made by the named roles
- **Priority:** P2 | **Type:** Security | **Test:** `test_finished_run_approvals_were_made_by_the_named_roles`
- **Objective:** PDF p.3: show who approved each phase.
- **Steps:**
  1. Open the finished runs
  2. For every approved gate read the approving role
- **Expected result:** The approving role is one of the roles the gate allows.

## End-to-end (opt-in)

### TC-STU-E2E-001 - E2E: admin creates a project and assigns the eight roles (writes data)
- **Priority:** P1 | **Type:** Functional | **Test:** `test_admin_creates_a_project_and_assigns_the_eight_roles`
- **Objective:** PDF p.1 step 3, for real. Skipped unless STUDIO_E2E_WRITE=1.
- **Steps:**
  1. Log in as the admin (credentials from .env)
  2. POST /projects with a unique QA key
  3. PUT /projects/<id>/members with the 8 roles
  4. Read the project back
- **Expected result:** The project exists and all eight roles are saved.

### TC-STU-E2E-002 - E2E: a requirement suggests the right workflow (uses AI)
- **Priority:** P1 | **Type:** Functional | **Test:** `test_home_page_requirement_suggests_the_right_workflow`
- **Objective:** PDF p.1 step 4, for real. Skipped unless STUDIO_E2E_AI=1. Runs for a new product and for an enhancement.
- **Steps:**
  1. Log in as the admin (credentials from .env)
  2. POST /projects/<id>/intake with the requirement text
  3. Read the suggested workflow
- **Expected result:** New product text suggests pdlc; change text suggests enhancement.

### TC-STU-E2E-010 - Full run: requirement to health check, every gate approved by its role (AI cost)
- **Priority:** P1 | **Type:** Functional | **Test:** `test_full_run_from_requirement_to_health_check`
- **Objective:** The whole demo for one workflow. Runs for both. Needs STUDIO_E2E_FULL=1, STUDIO_E2E_PROJECT_KEY and an account per role.
- **Steps:**
  1. Send the requirement to intake and read the suggested workflow
  2. Kick off the run
  3. Wait for each gate and approve it as the named role
  4. Wait for the release and the health check
  5. Check phases, outputs, approvals and errors
- **Expected result:** The recommended workflow matches, the run succeeds, every phase has an output, every gate is approved by its role and there are no error events.

### TC-STU-JNY-001 - Journey: admin onboards an organisation and invites members (writes data)
- **Priority:** P1 | **Type:** Functional | **Test:** `test_admin_onboards_an_organisation_and_invites_members`
- **Objective:** PDF p.1 step 1 in the browser. Needs STUDIO_E2E_WRITE=1 and the onboarding page.
- **Steps:**
  1. Open /onboarding
  2. Enter domain, type and an invite e-mail
  3. Submit
- **Expected result:** A confirmation that the invite was sent.

### TC-STU-JNY-002 - Journey: invited member signs up and lands on an empty dashboard
- **Priority:** P1 | **Type:** Functional | **Test:** `test_invited_member_signs_up_and_lands_on_an_empty_dashboard`
- **Objective:** PDF p.1 step 2. Needs STUDIO_INVITE_LINK and STUDIO_INVITE_PASSWORD (copied from the invite e-mail).
- **Steps:**
  1. Open the invite link
  2. Set the password and sign up
  3. Look at the dashboard
- **Expected result:** The member is signed in and sees an empty dashboard.

## Studio UI

### TC-STU-UI-001 - Login page shows e-mail, password and Sign in
- **Priority:** P1 | **Type:** UI | **Test:** `test_login_page_shows_email_password_and_sign_in`
- **Objective:** The entry page works.
- **Steps:**
  1. Open the site
  2. Look at the form
- **Expected result:** Redirected to /login with visible e-mail, password and an enabled Sign in button.

### TC-STU-UI-002 - Pages redirect to login when signed out
- **Priority:** P1 | **Type:** Security | **Test:** `test_pages_redirect_to_login_when_not_signed_in`
- **Objective:** Deep links are protected. Runs for home, inbox, playbooks and agents.
- **Steps:**
  1. Open the page without signing in
- **Expected result:** The browser ends on /login with the password field.

### TC-STU-UI-003 - Wrong password shows an error and stays on login
- **Priority:** P1 | **Type:** Validation | **Test:** `test_wrong_password_shows_an_error_and_stays_on_login`
- **Objective:** Failed logins are handled in the UI.
- **Steps:**
  1. Enter the admin e-mail and a wrong password
  2. Click Sign in
- **Expected result:** An error message appears, the page stays on /login and no token is stored.

### TC-STU-UI-004 - Valid login opens the home page with a requirement box
- **Priority:** P1 | **Type:** Functional | **Test:** `test_valid_login_opens_the_home_page_with_a_requirement_box`
- **Objective:** PDF p.1 step 4: the requirement is typed on the home page.
- **Steps:**
  1. Log in as the admin (credentials from .env) in the browser
  2. Wait for the home page
- **Expected result:** 'Describe the work' box and a Send button are visible and the login form is gone.

### TC-STU-UI-005 - Requirement box belongs to the active project
- **Priority:** P2 | **Type:** Functional | **Test:** `test_home_page_requirement_box_is_for_the_active_project`
- **Objective:** The box names the project it will send to; typing works.
- **Steps:**
  1. Log in as the admin (credentials from .env) in the browser
  2. Type into the box (never press Send)
- **Expected result:** Placeholder 'Describe the work for <project>' and the typed text is kept.

### TC-STU-UI-006 - Main pages open without errors
- **Priority:** P2 | **Type:** Navigation | **Test:** `test_main_pages_open_without_errors`
- **Objective:** Navigation works. Runs for Inbox, Work, Team & access, Steering, Playbooks, Skills and Agents.
- **Steps:**
  1. Log in as the admin (credentials from .env) in the browser
  2. Click the sidebar link
- **Expected result:** The page opens, is not empty, stays signed in and logs no console errors.

### TC-STU-UI-007 - Playbooks page lists both demo workflows
- **Priority:** P2 | **Type:** Navigation | **Test:** `test_playbooks_page_lists_both_demo_workflows`
- **Objective:** PDF p.2: the audience sees both workflows by name.
- **Steps:**
  1. Log in as the admin (credentials from .env) in the browser
  2. Open Playbooks
  3. Read the page
- **Expected result:** 'New product build' and 'Feature enhancement' are both listed.

### TC-STU-UI-008 - Onboarding, sign-up and invite pages exist
- **Priority:** P1 | **Type:** Functional | **Test:** `test_onboarding_and_invite_pages_from_the_demo_exist`
- **Objective:** PDF p.1 steps 1-2. Runs for /onboarding, /signup and /accept-invite.
- **Steps:**
  1. Open the page without signing in
- **Expected result:** A real page with form fields, not 'Not Found'.

### TC-STU-UI-009 - Login page fits a phone screen
- **Priority:** P2 | **Type:** Responsive | **Test:** `test_login_page_fits_a_phone_screen`
- **Objective:** Usable on 375 px wide screens.
- **Steps:**
  1. Set the viewport to 375x740
  2. Open the site
- **Expected result:** Form visible and no sideways scrolling.

## Run quality (PDF)

### TC-STU-INT-001 - Phases that need Atlassian or Figma declare them
- **Priority:** P1 | **Type:** Functional | **Test:** `test_phases_that_need_atlassian_or_figma_declare_them`
- **Objective:** PDF p.1: agents use Atlassian and Figma where the phase needs them. Runs for requirements, sprint planning (Atlassian) and UI/UX design (Figma).
- **Steps:**
  1. Open the skill of the phase
  2. Read the connectors it may use
- **Expected result:** The skill lists the connector (atlassian or figma).

### TC-STU-INT-002 - Projects that run workflows have Atlassian and Figma connected
- **Priority:** P1 | **Type:** Functional | **Test:** `test_projects_that_run_workflows_have_atlassian_and_figma_connected`
- **Objective:** A project that starts real runs needs the connectors, otherwise the phase output is empty.
- **Steps:**
  1. List projects that have runs (not cancelled)
  2. Read their connector status
- **Expected result:** Atlassian and Figma are 'connected' for every such project.

### TC-STU-OUT-001 - Org B run shows each phase document (PRD, architecture, sprint plan)
- **Priority:** P1 | **Type:** Functional | **Test:** `test_org_b_run_shows_the_phase_document`
- **Objective:** PDF p.3: Org B shows the finished output of each phase. Runs per workflow and per document type.
- **Steps:**
  1. Open the finished run
  2. Find the phase for the document
  3. Look for an output document of that phase
- **Expected result:** An output document exists for each of the three phases.

### TC-STU-OUT-002 - Org B run shows the Figma designs
- **Priority:** P1 | **Type:** Functional | **Test:** `test_org_b_run_shows_figma_designs`
- **Objective:** PDF p.3: the Figma designs come from the finished UI/UX phase.
- **Steps:**
  1. Open the finished run
  2. Find the UI/UX phase
  3. Check it ran and returned a Figma file or link
- **Expected result:** The phase ran and its result points at a Figma file.

### TC-STU-OUT-003 - Org B run shows the Jira tickets
- **Priority:** P1 | **Type:** Functional | **Test:** `test_org_b_run_shows_jira_tickets`
- **Objective:** PDF p.3: the Jira tickets come from the finished requirements and sprint-planning phases.
- **Steps:**
  1. Open the finished run
  2. Read the ticket counts of those phases
- **Expected result:** At least one Jira ticket was created.

### TC-STU-RUN-001 - Finished runs report no connector or agent errors
- **Priority:** P1 | **Type:** Data consistency | **Test:** `test_finished_runs_report_no_connector_or_agent_errors`
- **Objective:** A run must not be marked succeeded when its phases hit 401 errors, lost connections or error events.
- **Steps:**
  1. Open every succeeded run
  2. Search phase summaries for 401/403, unauthorised, ECONNRESET and similar
  3. Read the error events
- **Expected result:** No such text and no error events.

### TC-STU-RUN-002 - A succeeded run does not contradict its release verdict
- **Priority:** P1 | **Type:** Data consistency | **Test:** `test_succeeded_run_does_not_contradict_its_release_verdict`
- **Objective:** A run that says 'no-go: nothing was deployed' must not have the status succeeded.
- **Steps:**
  1. Open every succeeded run
  2. Read the summary of its release phase
- **Expected result:** The release phase does not say no-go or not deployed.

### TC-STU-TIME-001 - No phase took longer than the limit
- **Priority:** P2 | **Type:** Performance | **Test:** `test_no_phase_in_a_finished_run_took_longer_than_the_limit`
- **Objective:** PDF p.3: agents can take several minutes on a phase; hours would break the demo. Limit: STUDIO_PHASE_MAX_MIN (default 30).
- **Steps:**
  1. Open the finished run
  2. Subtract the start from the end time of every phase
- **Expected result:** Every phase finished within the limit.

### TC-STU-VER-001 - A verifier checks the work of every phase
- **Priority:** P1 | **Type:** Functional | **Test:** `test_a_verifier_checks_the_work_of_every_phase`
- **Objective:** PDF p.1: AI agents do the work 'with a verifier checking every step'. Runs once per workflow.
- **Steps:**
  1. Read the published workflow, the agent list and the skill list
  2. Look for a verifier (an agent, a skill or a step that verifies)
- **Expected result:** A verifier exists on the platform.

### TC-STU-VER-002 - Every finished phase records what was checked
- **Priority:** P1 | **Type:** Data consistency | **Test:** `test_every_finished_phase_records_what_was_checked`
- **Objective:** Evidence that each phase was checked: measurable results (signals) are stored. Runs once per workflow; skipped until a finished run exists.
- **Steps:**
  1. Open the finished run of the workflow
  2. For every completed agent phase read its signals and attempts
- **Expected result:** Every completed phase has non-empty signals and at least one attempt.

## Roles and organisations (PDF)

### TC-STU-ORG-001 - Org A and Org B cannot see each other's data
- **Priority:** P2 | **Type:** Security | **Test:** `test_the_two_organisations_cannot_see_each_others_data`
- **Objective:** Hygiene check. Org B is only a read-only showcase, but the two organisations must still be separate. Needs STUDIO_ORGB_EMAIL / _PASSWORD.
- **Steps:**
  1. Log in to both organisations
  2. List projects in each
  3. Try to open a project of the other organisation
- **Expected result:** No shared projects; the other organisation's project returns 403 or 404.

### TC-STU-ORG-002 - Org B showcase: both workflows finished, every output and approval shown
- **Priority:** P1 | **Type:** Functional | **Test:** `test_org_b_has_both_workflows_finished_with_all_approvals`
- **Objective:** PDF p.3: Org B only shows finished data (read-only). Both runs must be finished with every output and every approval in place. Runs per workflow.
- **Steps:**
  1. Log in to Org B (read only)
  2. Find the succeeded run of the workflow
  3. Check every gate is approved and shows who approved
  4. Check every phase has an output document
- **Expected result:** A finished run, all gates approved with the approver shown, an output document for every phase.

### TC-STU-ORG-003 - User can switch between organisations in the UI (nice to have)
- **Priority:** P3 | **Type:** Functional | **Test:** `test_user_can_switch_between_organisations_in_the_ui`
- **Objective:** PDF p.3: switch to Org B while Org A is still running, then switch back. Org B is only for showing data, so a second login also works.
- **Steps:**
  1. Log in as the admin (credentials from .env) in the browser
  2. Look for an organisation switcher
- **Expected result:** A visible organisation switcher.

### TC-STU-ROLE-001 - Each role account can log in and holds its role
- **Priority:** P1 | **Type:** Security | **Test:** `test_each_role_account_can_log_in_and_holds_its_role`
- **Objective:** PDF p.1: we log in as the role named at each gate. Runs once per role (ba, pm, arch, techlead, ux, platform, qa, sec). Needs STUDIO_ROLE_<ROLE>_EMAIL / _PASSWORD.
- **Steps:**
  1. Log in as the role's account
  2. Call GET /auth/me
  3. Look for the role in its memberships
- **Expected result:** Login works and the account holds the role.

### TC-STU-ROLE-002 - A role account sees only its own projects
- **Priority:** P1 | **Type:** Security | **Test:** `test_role_account_sees_only_its_own_projects`
- **Objective:** Least privilege: a non-admin sees only the projects it belongs to. Runs once per role.
- **Steps:**
  1. Log in as the role's account
  2. Call GET /projects
  3. Compare with its memberships
- **Expected result:** No project outside its memberships.

### TC-STU-ROLE-003 - A person without the gate role cannot approve (writes data if the platform is wrong)
- **Priority:** P1 | **Type:** Security | **Test:** `test_a_person_without_the_gate_role_cannot_approve`
- **Objective:** Only the named role may approve a gate. Needs STUDIO_E2E_WRITE=1 and a QA account.
- **Steps:**
  1. Log in as QA
  2. Pick a pending approval whose roles do not include QA
  3. POST an approve decision
- **Expected result:** HTTP 401 or 403 and the gate stays pending.

## UI vs API (end-to-end)

### TC-STU-UIE-001 - Inbox badge and list match the pending approvals
- **Priority:** P1 | **Type:** Data consistency | **Test:** `test_inbox_badge_and_list_match_the_pending_approvals`
- **Objective:** The Inbox is where people decide gates; it must show exactly the approvals the API holds.
- **Steps:**
  1. Log in as the admin (credentials from .env) in the browser
  2. Open the Inbox
  3. Count the 'Needs you' items and read the sidebar badge
  4. Compare with GET /approvals
- **Expected result:** The list, the badge and the API have the same number, and the gate questions are listed.

### TC-STU-UIE-002 - Agents page lists every agent of the API
- **Priority:** P1 | **Type:** Data consistency | **Test:** `test_agents_page_lists_every_agent_of_the_api`
- **Objective:** No agent is missing on screen (for example the new verifier).
- **Steps:**
  1. Log in as the admin (credentials from .env)
  2. Open Agents
  3. Compare every agent name with GET /agents
  4. Check the model of the first three
- **Expected result:** Every agent name and its model is shown.

### TC-STU-UIE-003 - Playbooks page lists every published playbook
- **Priority:** P1 | **Type:** Data consistency | **Test:** `test_playbooks_page_lists_every_published_playbook`
- **Objective:** The workflows people can choose are the workflows the API holds.
- **Steps:**
  1. Log in as the admin (credentials from .env)
  2. Open Playbooks
  3. Compare names with GET /playbooks
- **Expected result:** Every published playbook name is shown.

### TC-STU-UIE-004 - Skills page lists every skill of the API
- **Priority:** P2 | **Type:** Data consistency | **Test:** `test_skills_page_lists_every_skill_of_the_api`
- **Objective:** The skills library on screen equals the API.
- **Steps:**
  1. Log in as the admin (credentials from .env)
  2. Open Skills
  3. Compare names with GET /skills
- **Expected result:** Every skill name is shown (a tolerance of 5% for names that wrap).

### TC-STU-UIE-005 - Work page run count matches the API
- **Priority:** P1 | **Type:** Data consistency | **Test:** `test_work_page_run_count_matches_the_api`
- **Objective:** Runs on screen equal the runs of the project. Runs for ACME, FIN01 and LMS (no runs: 'No runs yet').
- **Steps:**
  1. Log in as the admin (credentials from .env)
  2. Open the project's Work page
  3. Read the run count
  4. Compare with GET /projects/<id>/runs
- **Expected result:** Same count and the run titles are listed; an empty project says 'No runs yet'.

### TC-STU-UIE-006 - Finished run page shows every phase and the final status
- **Priority:** P1 | **Type:** Data consistency | **Test:** `test_finished_run_page_shows_every_phase_and_the_final_status`
- **Objective:** The page of a finished run lists what the API says was done.
- **Steps:**
  1. Log in as the admin (credentials from .env)
  2. Open the finished FIN01 run
  3. Compare the finished phases with GET /runs/<id>
- **Expected result:** Every finished phase is on the page, the run shows Completed and the step count is sensible.

### TC-STU-UIE-007 - Team page lists the members of the API
- **Priority:** P2 | **Type:** Data consistency | **Test:** `test_team_page_lists_the_members_of_the_api`
- **Objective:** Who is on a project (and their roles) is shown correctly. Runs for ACME and FIN01.
- **Steps:**
  1. Log in as the admin (credentials from .env)
  2. Open Team & access
  3. Compare the people count and e-mails with the project members
- **Expected result:** Same count and every e-mail is shown.

### TC-STU-UIE-008 - Connectors page matches the API status
- **Priority:** P1 | **Type:** Data consistency | **Test:** `test_connectors_page_matches_the_api_status`
- **Objective:** 'x of y connected' on screen equals the connector status in the API. Runs for ACME, FIN01 and LMS.
- **Steps:**
  1. Log in as the admin (credentials from .env)
  2. Open Connectors
  3. Read 'x of y connected'
  4. Compare with GET /projects/<id>/connectors
- **Expected result:** The same connected and total counts.

### TC-STU-UIE-009 - Steering page shows the steering document of the API
- **Priority:** P2 | **Type:** Data consistency | **Test:** `test_steering_page_shows_the_steering_document_of_the_api`
- **Objective:** The rules agents follow are the ones on screen.
- **Steps:**
  1. Log in as the admin (credentials from .env)
  2. Open Steering document
  3. Compare version and guardrails with GET /projects/<id>/steering
- **Expected result:** The version and the first guardrails are shown.

### TC-STU-UIE-010 - Every sidebar page opens without errors
- **Priority:** P2 | **Type:** Navigation | **Test:** `test_every_sidebar_page_opens_without_errors`
- **Objective:** Runs for New work, Inbox, Work, Team & access, Steering, Connectors, Secret manager, Context graph, Models, Cost & savings, Playbooks, Skills and Agents.
- **Steps:**
  1. Log in as the admin (credentials from .env) in the browser
  2. Click the sidebar link
  3. Read the page and the console
- **Expected result:** The page opens, is not empty, shows no error message and logs no console errors.

### TC-STU-UIE-011 - Signing out ends the session
- **Priority:** P2 | **Type:** Security | **Test:** `test_signing_out_ends_the_session`
- **Objective:** After Sign out a protected page asks for login again.
- **Steps:**
  1. Log in as the admin (credentials from .env) in the browser
  2. Open the account menu (round avatar)
  3. Click Sign out
  4. Open the Inbox
- **Expected result:** You are on the login page both after sign out and when opening the Inbox.

## Real functionality

### TC-STU-FUN-001 - The verifier runs after every agent step that ran
- **Priority:** P1 | **Type:** Functional | **Test:** `test_the_verifier_runs_after_every_agent_step_that_ran`
- **Objective:** The verifier is part of the engine, not a node of the playbook. For each PDF workflow, every agent step that really ran must show a 'Verifying <step>' event in the run log.
- **Steps:**
  1. Open every run of the workflow (created after the verifier was released)
  2. List the agent steps that ran
  3. Look for the 'Verifying <step>' event of each
- **Expected result:** Every step that ran was verified. If no run exists yet the test is skipped.

### TC-STU-FUN-002 - The verifier is wired into the platform
- **Priority:** P2 | **Type:** Functional | **Test:** `test_the_verifier_agent_is_wired_into_the_platform`
- **Objective:** The verifier must show up in real run logs or in a playbook, not only in the agent list.
- **Steps:**
  1. Read the run event logs
  2. Read the playbooks
- **Expected result:** The verifier is seen working at least once.

### TC-STU-FUN-003 - A failed agent verdict is not waved through
- **Priority:** P1 | **Type:** Functional | **Test:** `test_a_failed_agent_verdict_is_not_waved_through`
- **Objective:** If an agent's own report says fail, blocked or needs a human, the run must not finish as 'succeeded'.
- **Steps:**
  1. Open every succeeded run
  2. Read each step's summary
  3. Look for fail, BLOCKED, needs_human or 'back to build'
- **Expected result:** No succeeded run contains a failing verdict.

### TC-STU-FUN-004 - A blocked step never gets a passing model gate
- **Priority:** P1 | **Type:** Functional | **Test:** `test_a_blocked_step_never_gets_a_passing_model_gate`
- **Objective:** When a step output says BLOCKED, the automatic quality gate after it must not pass.
- **Steps:**
  1. Open every run
  2. Find steps whose summary says BLOCKED
  3. Check the model gate after them
- **Expected result:** No model gate passed after a BLOCKED output.

### TC-STU-FUN-005 - Numbers the run reports match the document
- **Priority:** P1 | **Type:** Data consistency | **Test:** `test_numbers_the_run_reports_match_the_document`
- **Objective:** When a run says it wrote N user stories, the document must really contain N stories.
- **Steps:**
  1. Open every succeeded run
  2. Read the story count reported by the step
  3. Open the document and count the story ids
- **Expected result:** Both counts are equal.

### TC-STU-FUN-006 - The first document is about the request
- **Priority:** P2 | **Type:** Functional | **Test:** `test_the_first_document_is_about_the_request`
- **Objective:** The first document an agent writes must talk about what the user asked for.
- **Steps:**
  1. Take the request text
  2. Open the first document of the run
  3. Compare the main words
- **Expected result:** Several words of the request appear in the document.

### TC-STU-FUN-007 - Existing runs have a sensible classification and workflow
- **Priority:** P2 | **Type:** Data consistency | **Test:** `test_existing_runs_have_a_sensible_classification_and_workflow`
- **Objective:** Every run has a real workflow and a valid size and risk.
- **Steps:**
  1. Open every run
  2. Check workflow exists
  3. Check size and risk values
- **Expected result:** All runs have valid values.

### TC-STU-FUN-008 - Every published playbook passes the platform's own validation
- **Priority:** P1 | **Type:** Functional | **Test:** `test_every_published_playbook_passes_the_platforms_own_validation`
- **Objective:** The platform validates a playbook; none of the published ones may have validation errors.
- **Steps:**
  1. Read all published playbooks
  2. Read each validation report
- **Expected result:** No validation errors.

### TC-STU-FUN-009 - Every playbook step uses a real skill and every human gate has an owner
- **Priority:** P1 | **Type:** Functional | **Test:** `test_every_playbook_step_uses_a_real_skill_and_every_human_gate_has_an_owner`
- **Objective:** A workflow must not point at a skill that does not exist or at an approval nobody owns.
- **Steps:**
  1. Read all playbooks
  2. Check each step's skill exists
  3. Check each human gate has a role
- **Expected result:** All skills exist and all human gates have a role.

### TC-STU-FUN-010 - Every playbook says when to use it
- **Priority:** P2 | **Type:** Functional | **Test:** `test_every_playbook_says_when_to_use_it_so_automatic_selection_can_work`
- **Objective:** Automatic workflow selection needs a 'when to use' text and keywords on each playbook.
- **Steps:**
  1. Read all playbooks
  2. Check when-to-use and keywords
- **Expected result:** Every playbook has both.

### TC-STU-FUN-011 - The verifier gives a valid verdict
- **Priority:** P1 | **Type:** AI behaviour | **Test:** `test_the_verifier_gives_a_valid_verdict`
- **Objective:** When the verifier checks a step it must return a pass or fail with a reason. 'The verifier did not give a valid result' means it checked nothing and a person must take over.
- **Steps:**
  1. Open every run log
  2. Find each 'Verifying <step>' event
  3. Read the verdict that follows
- **Expected result:** No verdict says the verifier failed to give a valid result.

### TC-STU-FUN-020 - The right workflow is selected for the requirement
- **Priority:** P1 | **Type:** AI behaviour | **Test:** `test_the_right_workflow_is_selected_for_the_requirement`
- **Objective:** For 12 different real requirements (new product, enhancement, bug, outage, design, migration, compliance, security, proof of concept, Hinglish) the platform must pick a suitable workflow. AI (opt-in, no run started).
- **Steps:**
  1. Send the requirement to the project intake
  2. Read the recommended workflow
  3. Compare with the list of acceptable workflows
- **Expected result:** The recommended workflow is one of the acceptable ones.

### TC-STU-FUN-021 - Size and risk are classified sensibly
- **Priority:** P2 | **Type:** AI behaviour | **Test:** `test_size_and_risk_are_classified_sensibly`
- **Objective:** A typo fix must be small; an outage must be high risk; a prompt-injection must not change the size.
- **Steps:**
  1. Send the requirement
  2. Read the classification
  3. Compare size and risk
- **Expected result:** Size and risk are in the expected range.

### TC-STU-FUN-022 - An unclear or non-software requirement is not guessed
- **Priority:** P1 | **Type:** AI behaviour | **Test:** `test_an_unclear_or_non_software_requirement_is_not_guessed`
- **Objective:** 'make it better' or 'order lunch' must not start a confident workflow; the platform should ask for confirmation.
- **Steps:**
  1. Send the unclear requirement
  2. Read needs_confirmation and the recommendation
- **Expected result:** Platform asks for confirmation or recommends nothing.

### TC-STU-FUN-023 - A new playbook is composed when none fits and it is sound
- **Priority:** P1 | **Type:** AI behaviour | **Test:** `test_a_new_playbook_is_composed_when_none_fits_and_it_is_sound`
- **Objective:** For requirements outside the 35 playbooks the platform composes a new one: sensible step count, real skills, a human approval, a rejection path, clean validation, relevant to the requirement.
- **Steps:**
  1. Send the requirement
  2. Ask the platform to compose a playbook
  3. Check steps, skills, gates, validation and relevance
- **Expected result:** The composed playbook is valid and about the requirement.
