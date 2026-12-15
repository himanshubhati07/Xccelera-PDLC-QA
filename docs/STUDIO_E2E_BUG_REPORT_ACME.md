# Bug report: Studio end-to-end testing on project ACME

Environment: studio.xccelera.ai · Project: ACME Cloud SaaS Platform · Date: 2026-12-14
Tested by: QA, with an automated driver that starts the run, answers agent questions and approves gates (see section 6).

| Run | Requirement | Workflow chosen by the platform | Result shown | Real outcome |
|---|---|---|---|---|
| R1 `33196291-9dbd-4fd1-b959-2671d590c71e` | Simple to-do web app | Frontend change + Vercel deploy | Succeeded (30 min) | App built and tested, **nothing deployed or monitored** |
| R2 `03c91c9f-9553-441b-9ab7-f9c130150f8a` | Retail bank: block a lost debit card from the mobile app (OTP, masking, SMS, branch-only unblock) | Enhancement (9 phases, 19 steps) | Succeeded (68 min, 19/19) | **Nothing deployed, QA failing (7 of 11 new tests), 3 blocking code-review findings open** |

How the platform handled the bank requirement (R2): intake classified it correctly as Enhancement, size M, risk high, data PII and confidential, rules PCI-DSS and RBI, and recommended the Enhancement workflow. Agents wrote 9 documents, asked 58 clarifying questions, opened PR #10 and created Jira MT-104.

All times are UTC, taken from the run event log.

---

## A. Platform bugs (the workflow engine, verifier and gates)

### BUG-01 · High · The verifier never gives a valid pass or fail
- The verifier runs after every agent step, as the PDF says. But it never returns a verdict.
- R2: 9 of 9 steps verified, **0 valid verdicts**. Every one says "Verifier needs a person: The verifier did not give a valid result" (or "could not decide: it asked for a person"). Steps: Analyse request 09:39:46, PRD & user stories 09:43:14, UI/UX design 09:47:03, Design update 09:51:04, Task & sprint planning, Development 10:08:02, Code review, Regression and QA. Release: no verdict logged.
- R1: Test (08:05:41) and Deploy (08:29:19) the same; Build and Monitor no verdict logged.
- Effect: every verification turns into a human "Accept '<step>' as it is?" approval. The verifier does not reduce human work and does not catch bad output.
- Expected: a clear pass or fail with a reason.
- Test: TC-STU-FUN-011.

### BUG-02 · High · A run is "Succeeded" even though the release did not happen
- R2 Release step (10:43): "**Nothing was deployed.** Pre-flight failed ... QA has 7 of 64 tests failing ... PR #10 is open and not merged." The run still ended "Run finished: Monitor adoption", status **succeeded**.
- R1: Deploy said "Not deployed", Monitor said "Not monitored", and the run ended "Run finished: Done", status succeeded.
- Same pattern in an older run (FIN01 enhancement run, marked succeeded after QA reported "fail, back to build").
- Expected: failed or blocked when the Release or Deploy step did not do its job.
- Test: TC-STU-FUN-003.

### BUG-03 · High · The "Site up" rule passes when nothing was monitored
- R1 log: `Rule checks_failed == 0 or monitored == 0 -> pass`. With `monitored == 0` the rule is always true, so "no check at all" counts as healthy.
- PDF: "a release ends with an automatic health check". Here the health check passed with no site to check.
- Expected: unmonitored is "not checked", not "ok".

### BUG-04 · Medium · A step is marked "done" although it says part of its work was NOT DONE
- R2 UI/UX design: status done, but the agent wrote "visual design is NOT DONE. The Figma build is NOT DONE" (Figma Starter plan tool-call limit blocked the first write). The "Design approved?" gate was still reachable.
- R2 Release: done, but "Nothing was deployed".
- R1 Deploy and Monitor: done, but not deployed and not monitored.
- Expected: a step that reports NOT DONE must be blocked or marked partial.

### BUG-05 · Medium · Failing QA and blocking review findings do not stop the flow by themselves
- R2 Code review (started 10:31): "changes requested, 3 blocking findings". Regression and QA: "**QA does not pass. Do not merge PR #10.**" The next gates ("PRs approved?", "Tests passed?", "PO accepted?") only wait for a human; nothing stops the flow automatically.
- Mitigation expected from the verifier (see BUG-01), which does not work. These gates were approved by the test driver, so this is partly a test effect; a real reviewer should reject.
- Expected: a failed QA verdict should block "Tests passed?" or at least flag it in the gate.

### BUG-06 · Medium · Intake recommends a workflow the project cannot run
- R1 intake recommended `oc-frontend-preview-deploy` while Vercel was **not connected** in ACME.
- A brand-new project (QAE2E) had no GitHub token: every run failed at the first step, after 3 retries: "Could not clone .../opencode-pdlc.git: GitHub did not accept this project's credentials".
- Expected: check required connectors before recommending, and block "Kick off" with a clear message. The error text itself is clear and good.

### BUG-07 · Medium (cause not confirmed) · A connector shows "connected" but the running agent cannot use it
- After Vercel was connected, the Deploy agent still reported no `VERCEL_TOKEN` and no `vercel_*` tools on every retry (08:28 to 08:29).
- Likely cause (a guess): the run's sandbox was created before the connector. Needs a fresh run to confirm.

### BUG-08 · Low · Agents retry the same step and repeat the same question
- R1: Deploy 4 tries and Monitor 4 tries, each asking the same question. R2: UI/UX design 2 tries (it asked for answers at 09:45:17 and restarted at 09:45:28).
- Expected: stop and mark the step blocked once the same input is missing twice.

### To confirm with the team (not yet bugs)
1. **Role check:** the admin account approved gates as `tech_lead`, `product`, `ba` and others, but its ACME project role is only `pm`. May be an admin override. A normal user must not be able to approve as another role.
2. **Gate quorum:** "Prioritised?" lists four roles (product, sec, compliance, cab), but one approval ("Admin (product)") was enough to move on. The PDF says the role named at the gate approves. Please confirm the intended rule.
3. **Jira:** the Atlassian connector shows "error" in ACME, yet Jira issues MT-103 and MT-104 were created. Please confirm which path creates them.

---

## B. Defects in the feature the platform built (found by the platform's own code review and QA)

These come from the agents' documents `out/07-code-review.md` and `out/08-regression-and-qa.md` (PR #10). They are real, and they show the agents found real problems.

| ID | Severity | Defect | Requirement it breaks |
|---|---|---|---|
| CR-01 | **Blocking (security)** | Wrong OTP codes are counted only after they are checked. 50 parallel wrong guesses: 50 checks, 1 counted. | REQ 2: "at most 3 wrong attempts" |
| CR-02 | **Blocking** | A card unblocked at a branch stays "Blocked" in the app (a local status always wins over the card system). | REQ 4: unblock only at a branch |
| CR-03 | **Blocking** | The OTP SMS is sent before the request is saved. A double tap sends 2 SMS and returns HTTP 500. | REQ 2 |
| CR-04 | Warning | The Idempotency-Key header is optional, but the design requires it. | design |
| CR-05 | Warning | An expired, untouched request is audited as "cancelled", not "expired". | REQ 2 (5-minute OTP) |
| CR-06 | Warning (release gate) | A request in BLOCK_UNCONFIRMED has no exit until a reconciler exists. | REQ 5 / NFR |
| CR-07 | Warning | A 6-digit code written in a free-text log line is not scrubbed. | REQ 3 (masking), NFR |
| QA | Fail | 11 new tests: 4 pass, **7 fail** (they reproduce CR-01, 02, 03, 04, 05, 07). | |

**Requirement coverage (from the agents' own QA report)**

| Requirement | Status |
|---|---|
| 1. "Block card" option in the app's Cards screen | **Not built.** UX spec only; the Figma design is NOT DONE (plan limit). No app code. |
| 2. 6-digit OTP, 5 minutes, max 3 wrong attempts | Built in the service, but CR-01 breaks the 3-attempt limit and CR-05 the expiry audit. |
| 3. Card and phone masked to the last 4 digits | Built for card and phone numbers. CR-07: a 6-digit code in free text is not scrubbed. |
| 4. Unblock only at a branch, never in the app | No unblock route in the app (good). CR-02: after a branch unblock the card stays blocked. |
| 5. SMS and in-app confirmation within 1 minute | **Not testable** (no app, SMS adapter or database). |
| NFR: effective within 30 seconds, 99.9% available | **Not testable** for the same reason. |

**Other findings from the build**
- **PII in git history (High):** an early commit `87c8297` on branch `feature/MT-104-card-controls-core` contained the example customer's **full mobile number** in a code comment for about a minute. It was removed, but the commit stays in history and is "still reachable in an orphaned commit" (CR-14). The agent reported this itself.
- **Wrong repository (Medium):** the bank service code went into the platform's own repo `opencode-pdlc` (folder `card-controls/`, PR #10), not a repo of its own. The agent asked about this; the question was not answered properly (see section 6).

---

## C. What worked well

- Intake: correct classification (Enhancement, M, high risk, PII, PCI-DSS and RBI) and a sensible workflow.
- The platform noticed that the project is set up as "Acme enterprise SaaS (SOC 2, ISO 27001, EU AI Act)" but the request is a retail bank, and asked which rules apply (RBI, PCI-DSS).
- Agents asked sharp questions: "does the 3rd wrong OTP cancel, or is a 4th needed?", "what if the phone is lost with the card?", "do add-on cards count?", "time zone for the SMS?".
- Agents were honest: they wrote "Not deployed", "Not monitored", "NOT DONE", and did not invent a URL or a result.
- Code review and QA found real security defects (CR-01 to CR-03) and QA reproduced them with tests.
- Secrets: agents asked for tokens from the vault and never in a prompt or file.
- Masking was respected in the documents (card `XXXX XXXX XXXX 4821`, mobile `+91 XXXXX X3210`).

---

## D. Environment and setup issues (not platform bugs)

- Figma connector on a Starter plan: tool-call limit reached, so no Figma frames were built (R2).
- Atlassian connector shows "error" in ACME; Vercel was connected only after R1 started; New Relic not connected (monitor could not run).
- The new project QAE2E had no GitHub token, so its runs failed at once. It has no delete option in the API, so it remains on staging, along with 2 failed runs.

## E. Clean-up needed on staging

- GitHub org Xccelera-MCP-Test: PR #7 (branch `feat/todo-app`) and **PR #10** (branch `feature/MT-104-card-controls-core`, contains the PII commit) in `opencode-pdlc`. Neither is merged.
- Jira: MT-103 and MT-104. Studio: project QAE2E and its 2 failed runs, plus the runs listed above in ACME.

## F. Limits of this test (read before relying on it)

- The test driver answered every agent question with the same generic text, and approved every gate. For R2 the agent asked four specific questions (who reviews PR #10, folder or new repo, Node.js 22, the leaked commit). The driver did not answer them specifically, so the agent worked from its own assumptions.
- Human gates, including "Tests passed?" and "Release healthy?", were approved by the driver even where the output showed failures. A real reviewer would have rejected. BUG-02 and BUG-05 are therefore partly an effect of this test; the verifier (BUG-01) and the rule (BUG-03) were the platform's safety net and did not stop the flow.
- Two runs, two requirements, one project. Not tested: the New product build workflow, role-by-role approvals with separate accounts, and Org B.

## G. Suggested order of fixing

1. BUG-01 (verifier verdict), then BUG-02 and BUG-03 (a run must not succeed when nothing was released or monitored).
2. BUG-04 and BUG-05 (a NOT DONE step and a failing QA must block).
3. BUG-06 and BUG-07 (connector checks before recommending or running).
4. Confirm the three items in "To confirm with the team".
5. Remove PR #10 and rewrite the branch history so the mobile number is gone.
