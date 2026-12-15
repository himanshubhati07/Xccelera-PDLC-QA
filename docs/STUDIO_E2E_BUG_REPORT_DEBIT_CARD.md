# Bug report: debit card block feature (Studio end-to-end run)

Environment: studio.xccelera.ai · Project: ACME Cloud SaaS Platform · Date: 2026-12-14
Run: `03c91c9f-9553-441b-9ab7-f9c130150f8a` ("Debit card block in mobile app (QA E2E)") · Workflow: Enhancement v1 · Jira: MT-104 · PR: #10
Run time: 09:36 to 10:43 UTC (68 minutes) · Status shown by Studio: **Succeeded, 19 of 19 steps**

## 1. What was tested

A retail-bank requirement: customers block a lost or stolen debit card from the mobile app.
1. "Block card" option in the Cards screen.
2. 6-digit OTP, valid 5 minutes, at most 3 wrong attempts.
3. Card and phone numbers masked to the last 4 digits.
4. Unblock only at a branch, never in the app.
5. SMS and in-app confirmation within 1 minute.
Non-functional: effective in the card system within 30 seconds, 99.9% available.

The platform classified it correctly as **Enhancement, size M, risk high, PII and confidential data, rules PCI-DSS and RBI**, and chose the Enhancement workflow itself.

## 2. Summary

| | Count |
|---|---|
| Platform bugs (workflow, verifier, gates) | 4 |
| Blocking defects in the feature the platform built | 4 (3 code defects and 1 PII leak) |
| Warnings in the feature | 6 |
| Studio shows | "Succeeded", although nothing was released |

---

## 3. Platform bugs

### BUG-01 · High · The verifier never gives a valid pass or fail
- The verifier runs after every agent step, as the PDF says ("a verifier checking every step"). But it returns no verdict.
- 9 of 9 verified steps: **0 valid verdicts**. Each one reads "Verifier needs a person: The verifier did not give a valid result" or "could not decide: it asked for a person".
  - Analyse request 09:39:46 · PRD & user stories 09:43:14 · UI/UX design 09:47:03 · Design update 09:51:04 · Task & sprint planning · Development 10:08:02 · Code review · Regression and QA. Release: no verdict logged.
- Effect: every verification becomes a human question "Accept '<step>' as it is?". The verifier does not reduce human work and did not catch the failing tests or the leaked phone number.
- Expected: a clear pass or fail with a reason.
- Test case: TC-STU-FUN-011.

### BUG-02 · High · The run is "Succeeded" although nothing was released
- Release step (10:43): "**Nothing was deployed.** Pre-flight failed ... QA has 7 of 64 tests failing, matching blocking findings CR-01, CR-02 and CR-03 ... PR #10 is open and not merged."
- Studio still ended the run: "Run finished: Monitor adoption", status **Succeeded**.
- Expected: failed or blocked when the Release step did not release.
- Test case: TC-STU-FUN-003.

### BUG-03 · Medium · Failing QA and blocking review findings do not stop the flow
- Code review (started 10:31): "changes requested, 3 blocking findings". Regression and QA: "**QA does not pass. Do not merge PR #10.**"
- The flow continued to "PRs approved?", "Tests passed?", "PO accepted?", "Release" and "Release healthy?". Only a human gate stands in the way, and the verifier (BUG-01) gave no help.
- Expected: a failed QA verdict blocks the "Tests passed?" gate, or at least shows a warning on it.
- Note: these gates were approved by the test driver. A real reviewer would have rejected, so part of this is an effect of the test.

### BUG-04 · Medium · A step is "done" although it says part of its work is NOT DONE
- UI/UX design (status done, 2 tries): "Created draft Figma file ... but built no frames: the Starter plan MCP tool-call limit blocked the first write. ... visual design is NOT DONE. The Figma build is NOT DONE."
- The "Design approved?" gate was still offered and passed.
- Expected: a step that reports NOT DONE is blocked or marked partial.

### To confirm with the team (not yet bugs)
1. **Role check:** the admin account approved gates as `product`, `ba`, `pm` and others. In ACME its project role is only `pm`. May be an admin override; a normal user must not be able to do this.
2. **Gate quorum:** "Prioritised?" lists four roles (product, sec, compliance, cab). One approval ("Admin (product)") was enough to continue. The PDF says the role named at the gate approves. Please confirm the intended rule.
3. **UI/UX design ran twice:** it asked for answers at 09:45:17 and restarted at 09:45:28 (2 tries). Please confirm that this is normal.

---

## 4. Defects in the feature the platform built

These come from the platform's own documents for PR #10: `out/07-code-review.md` and `out/08-regression-and-qa.md`. QA added 11 end-to-end tests: **4 pass, 7 fail**. The PR's own 53 tests pass, so the defects were not caught by the PR's tests.

### Blocking

| ID | Defect | What happens | Requirement broken |
|---|---|---|---|
| CR-01 | OTP attempt is counted after the OTP check | 50 parallel wrong guesses: 50 OTP checks, only 1 counted. A correct code that races wrong ones is marked used and rejected (422). Security defect. | REQ 2: "at most 3 wrong attempts" |
| CR-02 | A local "BLOCKED" status always wins over the card system | After a branch unblock the card stays "Blocked" in the app, with no time limit (checked after 24 hours). A new block request is refused. | REQ 4: unblock only at a branch |
| CR-03 | The OTP SMS is sent before the request is saved | A double tap with the same key sends 2 SMS and returns HTTP 201 then **500**. The code in the latest SMS may not be the valid one. | REQ 2 |
| PII | Customer's full mobile number in git history | An early commit `87c8297` on branch `feature/MT-104-card-controls-core` had the test customer's full mobile number in a code comment. It was removed after about a minute, but the commit is "still reachable in an orphaned commit" (CR-14). | REQ 3, PCI-DSS, RBI |

### Warnings

| ID | Defect |
|---|---|
| CR-04 | The Idempotency-Key header is optional, but the design requires it (a request without it returns 201, should be 400). |
| CR-05 | An expired, untouched request is audited as "cancelled/superseded", not "expired". |
| CR-06 | A request in BLOCK_UNCONFIRMED has no exit until the reconciler (T-018) exists. This is a **release gate**. |
| CR-07 | A 6-digit OTP written in a free-text log line is not scrubbed (only 13 to 19 digit runs and phone numbers are). |
| CR-11 | No table for stored idempotent responses. |
| CR-13 | The build report over-claims traceability. |

Also raised as suggestions (not listed in detail): CR-08 (concurrent resend sends 2 SMS), CR-09 (rate limit not atomic), CR-10, CR-12.

### Requirement coverage (from the platform's own QA)

| Requirement | Status |
|---|---|
| 1. "Block card" in the Cards screen | **Not built.** UX spec only; Figma design NOT DONE (plan limit). No app code. |
| 2. OTP: 6 digits, 5 minutes, max 3 wrong attempts | Built in the back end, but CR-01 and CR-03 break the attempt limit and the SMS, and CR-05 the expiry audit. |
| 3. Masked card and phone number | Built for card and phone numbers. CR-07: a free-text 6-digit code is not scrubbed. PII commit above. |
| 4. Unblock only at a branch | No unblock route in the app (good). CR-02: after a branch unblock the card stays blocked in the app. |
| 5. SMS and in-app confirmation within 1 minute | **Not testable**: no app, SMS adapter or database. |
| NFR: 30-second effect, 99.9% available | **Not testable** for the same reason. |

### Process findings
- **Wrong repository (Medium):** the bank back-end code went into the platform's own repo `opencode-pdlc`, folder `card-controls/` (PR #10), not into a repo of its own. The agent asked about this.
- **Review not independent:** the code review was posted as "COMMENT", not "changes requested", because the connector account is also the PR author. The agent said to treat it as "changes requested". A person review is still required.

---

## 5. What worked well

- Intake: correct classification and workflow.
- The platform noticed that the project is set up as "Acme enterprise SaaS" while the request is a retail bank, and asked which rules apply (RBI, PCI-DSS).
- Agents asked sharp questions: "does the 3rd wrong OTP cancel, or is a 4th needed?", "what if the phone is lost with the card?", "do add-on cards count?", "which time zone for the SMS?".
- Agents were honest: "Nothing was deployed", "NOT DONE", and they did not invent results.
- Code review and QA found real security defects (CR-01 to CR-03) and QA reproduced them with tests.
- Documents used masked data (card `XXXX XXXX XXXX 4821`, mobile `+91 XXXXX X3210`).
- The agent reported the PII commit by itself.

## 6. Limits of this test

- The test driver answered every agent question with the same general text. The agent asked four specific questions (who reviews PR #10, folder or new repo, Node.js 22, the leaked commit); they were not answered specifically, so the agent used its own assumptions.
- The driver approved every human gate, including "Tests passed?" and "Release healthy?", where the output showed failures. BUG-02 and BUG-03 are therefore partly an effect of the test. The verifier (BUG-01) was the platform's safety net and did not stop the flow.
- One run, one requirement. Not tested: role-by-role approvals with separate accounts.

## 7. Clean-up on staging

- GitHub, org Xccelera-MCP-Test: **PR #10** (branch `feature/MT-104-card-controls-core`, contains the PII commit) in `opencode-pdlc`. Not merged. Rewrite or delete the branch so the number is gone from history.
- Jira MT-104 and the run above in project ACME.

## 8. Suggested order of fixing

1. BUG-01 (verifier gives a real verdict), then BUG-02 (a run must not succeed when nothing was released).
2. CR-01, CR-02, CR-03 and the PII commit, before this feature goes anywhere near production.
3. BUG-03 and BUG-04 (failing QA and a NOT DONE step must block).
4. Confirm the three items in "To confirm with the team".
