# Studio: what the PDF promises vs what the real runs showed

Source document: *PDLC demo on 15 December* (3 pages, Himanshu, 10 Dec 2026).
Evidence: three real runs started from QA Testing on studio.xccelera.ai (project ACME), two failed runs on a new project (QAE2E), and the Studio Demo test suite run on 14 Dec 2026 with AI tests off (136 passed, 31 failed, 57 skipped, 1 expected failure).
Cost and time figures are what Studio reports (not the provider's bill). Times are UTC in the logs, IST in the Studio screens.

Legend: ✅ matches the PDF · ⚠ partly · ❌ differs or is missing · ⏳ not tested yet

## 1. Runs used as evidence

| Run | Workflow chosen by Studio | Result in Studio | What really happened |
|---|---|---|---|
| To-do web app | Frontend change + Vercel deploy | Completed | App built (3 files, PR #7), Jira MT-103. Deploy first stopped for a missing `VERCEL_TOKEN` (Vercel was connected after the run began). |
| Bank debit-card block (Jira MT-104, PR #10) | Enhancement (19 steps) | Completed, 68 min | Release said **"Nothing was deployed. Pre-flight failed"**, QA 7 of 11 new tests failed, 3 blocking code-review findings open. |
| Gym website (Jira MT-107, PR #11) | Frontend change + Vercel deploy | Completed, 34 min | Site really went live on Vercel. Monitor said **"Not monitored"** (New Relic not connected). |
| QAE2E (new project) ×2 | pdlc, Frontend change | Failed at the first step | No GitHub token in the new project: "Could not clone ... GitHub did not accept this project's credentials". |

## 2. PDF page 1: the story of the demo

| PDF says | What we saw | |
|---|---|---|
| AI agents do the work | Agents wrote code, tests, PRDs, review notes; the gym site and the to-do app were built and deployed. | ✅ |
| **A verifier checks every step** | A verifier does run after every agent step (log: `Verifying 'Build'` ...), **but it never gave a valid pass or fail**: debit run 9 ran / 0 valid, gym run 4 ran / 0 valid. Each result was "Verifier needs a person", which becomes a human gate "Accept '<step>' as it is?". Failing QA and open blocking findings did not stop the flow. | ⚠ |
| People approve at each gate | Gates exist and wait. In our runs the test approved them all as the admin account on behalf of each role. Nobody logged in as the named role. | ⚠ |
| Two workflows: New product build and Feature enhancement, "same phases, same approvals" | New product build exists (`pdlc`). Feature enhancement exists as **"Enhancement"** and is **not the same** as the PDF (section 3). Studio also has 33 other workflows (the `oc-*` ones) that the PDF never mentions, and Studio's intake recommended one of those for both web-app prompts. | ⚠ |

## 3. PDF page 2: phases and who approves

### New product build (PDF: 11 phases)

| PDF phase | Approver in PDF | Studio `pdlc` | |
|---|---|---|---|
| Requirement intake | ba | Intake approved? ba | ✅ |
| Requirements and PRD | ba and pm | PRD approved? ba, pm | ✅ |
| **Solution architecture** | **arch and techlead (both)** | Architecture approved? arch, techlead, **one approval is enough** | ❌ |
| UI/UX design | ux | Design approved? ux | ✅ |
| Environment and CI/CD | platform | Environment ready? platform | ✅ |
| Task and sprint planning | pm | Plan approved? pm | ✅ |
| Development → Code review | techlead | PRs approved? techlead | ✅ |
| Testing, QA and UAT | qa | QA passed? qa | ✅ |
| Security and compliance | sec, then pm | Security approved? sec, then Go-live approved? pm | ✅ |
| Release and deploy → automatic health check | none | Release healthy? (automatic) | ✅ |

Note: no New product build run has ever finished on Studio, so this workflow was checked only on its definition, not by a run. The two QAE2E runs of it failed at step 1 for the GitHub reason above.

### Feature enhancement (PDF: 9 phases): the debit-card run used this workflow

| PDF phase | Approver in PDF | Studio `enhancement` | |
|---|---|---|---|
| **Name** | "Feature enhancement" | **"Enhancement"** (key `enhancement`) | ❌ |
| Change request intake | ba | **missing.** Starts with *Prioritised?* approved by **product** | ❌ |
| Impact analysis | arch and techlead | **missing** as a phase | ❌ |
| Requirements update | ba and pm | *PRD & user stories* then PRD approved? ba, pm (name differs) | ⚠ |
| UI/UX changes | ux | Design approved? **arch and ux** (PDF: ux only) | ❌ |
| Sprint planning | pm | Plan approved? pm | ✅ |
| Development → Code review | techlead | PRs approved? techlead | ✅ |
| Regression testing and QA | qa, then pm | *Tests passed?* with **no named role** (PDF: qa, then pm) | ❌ |
| Release and deploy → health check | none | Release healthy? (no role) | ✅ |
| *not in the PDF* | | **PO accepted?** (product) and a final **Monitor adoption** step | ❌ extra |

Result: the PDF says both workflows "use the same phases and the same approvals". In Studio the enhancement workflow is a different shape. 5 of its 6 approver checks, the workflow-name check and the phase-list check fail for it.

## 4. PDF page 1: setting up the organisation

| PDF says | What exists | |
|---|---|---|
| Admin opens the **onboarding page**, enters the organisation's domain and type | No onboarding. `/onboarding` shows "Not Found"; no API for it. | ❌ |
| Admin **invites members by e-mail** | No invite endpoint or page. | ❌ |
| Member opens the invite e-mail, **signs up** and lands on an **empty dashboard** | `/signup` and `/accept-invite` show "Not Found". | ❌ |
| Org A and Org B as separate organisations | No organisation concept in the API; only projects. | ❌ |
| Admin creates a project and **picks a person for each of 8 roles** | Project creation and member/role assignment work through the API (QAE2E was created that way). No project has all 8 roles filled; only 3 accounts exist (admin, bryson, raghav). | ⚠ |

## 5. PDF page 1/3: running the requirement

| PDF says | What we saw | |
|---|---|---|
| Type the requirement on the home page; PDLC **suggests** New product build or Feature enhancement; can edit it, then kick off | Intake classified every prompt correctly (work type, size, risk, regulations such as PCI-DSS and RBI for the bank prompt) and recommended a workflow. It did not limit itself to the two PDF workflows, and it recommended workflows that could not run in the project (Vercel not connected in ACME at the time; GitHub missing in QAE2E). | ⚠ |
| Each phase: agents do the work and write the output | Every step wrote documents (for example `out/07-code-review.md`, `out/08-regression-and-qa.md`). Agents asked sharp questions: debit run 58, gym run 8. | ✅ |
| Agents use **Atlassian and Figma** where a phase needs them | Jira issues were created (MT-103, 104, 107). **Figma hit its plan limit**; the UI/UX step finished as "done" while writing that the Figma build is **NOT DONE**. In ACME the Atlassian connector now shows "error". | ⚠ |
| After each phase the run **waits at a gate**; log in as the named role and approve | Gates waited correctly. Role logins were not possible (3 accounts only). The admin approved on behalf of every role, so "a wrong role cannot approve" could not be tested. | ⚠ |
| Development goes straight into Code review | Confirmed in the debit run: Development then Code review with no gate between. | ✅ |
| A release **ends with an automatic health check** | Confirmed: Release healthy? is automatic. **But** it passed although Release said "Nothing was deployed" (debit) and Monitor said "Not monitored" (gym). The rule `checks_failed == 0 or monitored == 0` passes when nothing was monitored. | ⚠ |
| Run reaches a clean finish | Studio showed **Completed / Succeeded** for the debit run although release failed pre-flight and QA failed. | ❌ |

## 6. PDF page 3: when a phase takes time (Org B)

| PDF says | What we saw | |
|---|---|---|
| Agents take **several minutes** on a phase | Debit run 68 min for 19 steps; Development alone ran about 12 min of agent time plus verifier and approval waits. Gym run 34 min. | ✅ |
| Org B already has **both workflows finished** with every output and approval | No Org B. No finished New product build run exists anywhere. A finished Enhancement run exists (FIN01) but it is marked succeeded while its Jira, Figma and release evidence says otherwise. | ❌ |
| Show finished outputs: PRD, architecture document, **Figma designs**, **Jira tickets**, and who approved | PRD and other documents exist for finished runs. **No Figma designs** exist and Jira tickets are missing on the FIN01 run. | ⚠ |
| Before the demo: **members' accounts and Atlassian and Figma connectors ready** | 3 accounts. GitHub connected in only 3 of 9 projects (ACME, FIN01, MEDI). Atlassian "error" in ACME, Figma on a limited plan, Vercel connected only after the first run, New Relic not connected, image generator credential invalid. | ❌ |

## 7. Not in the PDF at all, but found in the real runs

- The feature the platform built contains defects its own review found: OTP attempts counted after the check (50 guesses count as 1), the card stays "Blocked" after a branch unblock, SMS sent before the request is saved (double tap → 2 SMS and HTTP 500), and a customer's full mobile number committed to git (commit `87c8297`).
- Bank code was pushed into the platform's own repo (`opencode-pdlc`, PR #10) instead of a bank repo.
- The `bugfix` workflow points to a skill (`reproduce`) that does not exist.
- A new project gives no warning that runs cannot start without a GitHub token.
- Studio's API schema (`/api/v1/openapi.json`) is readable without logging in.

## 8. Summary

| Area | ✅ | ⚠ | ❌ |
|---|---|---|---|
| Workflow definitions | New product build (all but one gate rule) | | Feature enhancement differs from the PDF |
| Verifier | | runs after every step | never gives a valid verdict |
| Setup (onboarding, invite, sign-up, Org A/B) | | project and roles via API | onboarding, invite, sign-up, organisations missing |
| Running a requirement | agents produce outputs, questions are sharp | suggestion, connectors, gates | run marked Completed after a failed release |
| Demo readiness | timing | | no Org B showcase, accounts, connectors |

**Decisions the team needs to make** (the PDF is the target, so this is for them):
1. Is "Enhancement" meant to match the PDF's Feature enhancement (name, 9 phases, same approvers), or is the PDF out of date?
2. Should the Solution architecture gate need **both** arch and techlead, as the PDF says?
3. Should the verifier's "needs a person" count as a failed step, and should an open blocking finding or failed QA stop a run from completing?
4. Are onboarding, invites, sign-up and Org A/B planned for before 15 December?

Re-run the checks any time from QA Testing (project *Studio Demo*, Test runs). Tests marked ⏳ in the checklist (`docs/STUDIO_E2E_CHECKLIST.md`) run once accounts, a finished New product build run and an Org B login exist.
