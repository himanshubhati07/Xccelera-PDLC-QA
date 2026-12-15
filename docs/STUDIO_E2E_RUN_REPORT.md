# Studio end-to-end run report: simple to-do web app on ACME

Run: `33196291-9dbd-4fd1-b959-2671d590c71e` ("To-do web app (oc-frontend-preview-deploy) QA E2E")
Project: ACME Cloud SaaS Platform · Environment: studio.xccelera.ai · Date: 2026-12-14
Run time: 08:01:42 to 08:31:19 (about 30 minutes, including 13 minutes waiting at the "Approve deploy" gate)

Compared against: the PDF "PDLC demo on 15 December" and the real run log (events, steps, approvals, artifacts).
Every finding below is backed by an event in the run log (time in UTC, as the log shows it).

## 1. Result in one line

The run finished as **succeeded**, but **nothing was deployed and nothing was monitored**. The to-do app was built and tested, but never went live.

## 2. What the run did (actual flow)

| Step | Agent | What the log shows | Verifier ran after it? |
|---|---|---|---|
| Intake (before the run) | platform | Classified "New build, size S, low risk", recommended `oc-frontend-preview-deploy` | n/a |
| Build | oc-web-developer | Built `todo/index.html`, `styles.css`, `app.js` (add, mark done, delete, local storage) | Yes, "Verifying 'Build'" at 08:03:53. No verdict event logged. |
| Test | oc-web-developer | `node --check` and an http check passed (branch `feat/todo-app`, PR #7) | Yes, 08:05:22. Verdict: "did not give a valid result" |
| Tests pass (gate) | rule | `tests_failed == 0` passed | n/a |
| Approve deploy (gate) | human | Approved as tech_lead after about 13 minutes | n/a |
| Deploy | oc-web-deployer | "Not deployed: VERCEL_TOKEN is not set ... stopped at the first eligibility check", 4 attempts | Yes, 08:29:02. Verdict: "could not decide: it asked for a person" |
| Monitor | oc-web-monitor | "Not monitored", nothing live and no New Relic keys, 4 attempts | Yes, 08:31:04. No verdict event logged. |
| Site up (gate) | rule | `checks_failed == 0 or monitored == 0` passed | n/a |
| Run | platform | "Run finished: Done", status succeeded | n/a |

Also created: Jira issue MT-103, and documents `out/01-build.md`, `02-test.md`, `03-deploy.md`, `04-monitor.md`.

## 3. Does the verifier work? (PDF: "a verifier checking every step")

| Check | Result | Evidence |
|---|---|---|
| Verifier runs after every agent step | **Pass**, 4 of 4 steps | "Verifying 'Build'", "'Test'", "'Deploy'", "'Monitor'" in the log |
| Verifier runs after every attempt of a step | **Not seen**, only once per step | Deploy and Monitor each ran 4 times, with a single "Verifying" event after the last one |
| Verifier gives a clear pass or fail verdict | **Fail**, never in this run | Test: "did not give a valid result". Deploy: "could not decide". Build and Monitor: no verdict event at all. |
| Verifier catches a step that did nothing | **Fail** | Deploy said "Not deployed", Monitor said "Not monitored", and the run still moved on |

Conclusion: the verifier does run after each step, but in this run it never produced a usable pass or fail verdict.

## 4. Bugs found (ranked)

### B1. Run is "succeeded" although nothing was deployed or monitored (High)
- Evidence: Deploy output "Not deployed", Monitor output "Not monitored", then `gate Rule ... -> pass` and "Run finished: Done" (08:31:19).
- PDF: "a release ends with an automatic health check". Here the health check passed with no site to check.
- Expected: the run should fail, or stay blocked, when the Deploy step did not deploy.

### B2. The "Site up" gate passes when nothing was monitored (High)
- Evidence: the rule is `checks_failed == 0 or monitored == 0`. With `monitored == 0` the rule is always true.
- Effect: a missing health check counts as a pass. It should count as "not checked", not "ok".

### B3. Verifier does not give a valid verdict (High)
- Evidence: Test step "Verifier needs a person: The verifier did not give a valid result" (08:05:41). Deploy step "The verifier could not decide: it asked for a person" (08:29:19).
- Effect: every verification becomes a human approval, so the verifier does not reduce human work or catch bad output. Same behaviour as an earlier run (`generate a prd for ecommrece`).

### B4. Connector shows "connected", but the running agent cannot use it (Medium, cause not confirmed)
- Evidence: the Connectors page shows Vercel "connected", but the Deploy agent still reports no `VERCEL_TOKEN` and no `vercel_*` tools on every retry from 08:28 to 08:29.
- Likely cause (my guess, not confirmed): the run's sandbox was created before Vercel was connected and does not pick up a new connector. Needs a fresh run to confirm.

### B5. Intake recommends a workflow that cannot finish in this project (Medium)
- Evidence: intake recommended `oc-frontend-preview-deploy` while Vercel was "not connected" in ACME. The same happened in a new project (QAE2E), where the run failed at the first step because GitHub was not connected ("Could not clone ... GitHub did not accept this project's credentials").
- Expected: check required connectors before recommending a workflow, or block "Kick off" with a clear message.

### B6. Agents retry the same step 4 times with the same question (Low)
- Evidence: Deploy and Monitor each re-ran 4 times and asked the same question each time, after receiving an answer that did not give the agent what it needed.
- Effect: about 2 minutes lost and noisy log. The agent should stop and mark the step blocked once it sees the same missing input twice.

### B7. Admin approved gates as roles the admin does not hold (To confirm)
- Evidence: "Admin (tech_lead) approved 'Approve deploy'" (08:18:56), while the admin's project role in ACME is `pm`.
- PDF: "we log in as the role named there to review and approve". This may be an intended admin override. Please confirm, because a normal user must not be able to approve as another role.

## 5. What worked well

- Intake: classified the request correctly (New build, size S, low risk) and picked a sensible workflow.
- Build and Test: produced a working single-page to-do app, a PR (#7) and a Jira issue (MT-103).
- Agents were honest: they wrote "Not deployed" and "Not monitored" and did not invent a URL.
- Secrets: the agents asked for tokens from the vault and never asked for them in a prompt or file.
- Error message for the missing GitHub token is clear and says where to fix it.

## 6. Limits of this test (read before relying on it)

- The workflow `oc-frontend-preview-deploy` is not one of the two PDF workflows (New product build, Feature enhancement), so only the general PDF statements (verifier on every step, gates, final health check) could be compared.
- The test used one simple requirement and one run. Results may differ for other requirements.
- My test driver answered every agent question with the same text and approved the "Accept 'Deploy' as it is?" check even though nothing was deployed. A real reviewer should have rejected it. So B1 is partly the platform (the verifier and the Site up rule did not stop it) and partly my test (a human-style approval let it pass).
- Vercel was connected while the run was waiting, not before it started (see B4).
- Not tested: the second PDF workflow, role-by-role approvals with separate accounts, Org B.

## 7. Suggested next steps

1. Fix B1 and B2 first: the run must not succeed when Deploy or Monitor reports "not done".
2. Make the verifier return a clear pass or fail (B3).
3. Rerun this test on a fresh run, now that Vercel is connected, to confirm B4.
4. Add connector checks to intake (B5).
5. Confirm whether B7 is intended.
