# Xccelera Studio - end-to-end readiness checklist

Source: *PDLC demo on 15 December* (3 pages). Tests: `suites/studio-demo/` (94 cases, IDs `TC-STU-*`, see `suites/studio-demo/TEST_CASES.md`).
Run them from the QA Studio dashboard (project **Studio Demo**) or:
`TARGET_PROJECT=studio-demo .venv/Scripts/python.exe -m pytest suites/studio-demo --base-url https://studio.xccelera.ai`

## 1. What each PDF requirement is checked by

| PDF requirement | Test cases | Runs today? | Needs |
|---|---|---|---|
| New product build: 11 phases, order, names | TC-STU-WF-001/002 | Yes | - |
| Feature enhancement: 9 phases, order, names | TC-STU-WF-001/002 | Yes | - |
| Who approves after each phase ("A and B" = both) | TC-STU-WF-003 (one per phase) | Yes | - |
| Development goes straight into Code review | TC-STU-WF-004 | Yes | - |
| Release ends with an automatic health check | TC-STU-WF-005 | Yes | - |
| Same pattern in both workflows | TC-STU-WF-006/007 | Yes | - |
| AI agents do the work, a **verifier** checks every step | TC-STU-VER-001/002 | Yes | - |
| Organisation sign-up, domain and type, invite by e-mail | TC-STU-SET-001/002, TC-STU-UI-008, TC-STU-JNY-001 | Existence: yes. Journey: opt-in | `STUDIO_E2E_WRITE=1` |
| Member signs up from the invite, lands on an empty dashboard | TC-STU-SET-003, TC-STU-JNY-002 | Existence: yes. Journey: opt-in | invite link + password |
| Admin creates a project and picks a person per role | TC-STU-SET-004, TC-STU-E2E-001 | Existence: yes. Real: opt-in | `STUDIO_E2E_WRITE=1` |
| Requirement on the home page, suggested workflow, edit, kick off | TC-STU-SET-005, TC-STU-UI-004/005, TC-STU-E2E-002 | Existence: yes. AI: opt-in | `STUDIO_E2E_AI=1` |
| Atlassian and Figma used where a phase needs them | TC-STU-INT-001/002, TC-STU-RDY-003 | Yes | - |
| Each gate approved by the named role (log in as that role) | TC-STU-SET-006, TC-STU-ROLE-001/002/003, TC-STU-E2E-010 | Partly | one account per role |
| Whole run, phase by phase, to the health check | TC-STU-E2E-010 (both workflows) | Opt-in | `STUDIO_E2E_FULL=1`, accounts, project key |
| Org B: both workflows finished, every output and approval | TC-STU-RDY-004/005/006, TC-STU-OUT-001/002/003, TC-STU-ORG-002 | Org A data: yes | Org B login for ORG-002 |
| Org B is only a read-only showcase; Org A / Org B stay separate; switching is nice to have | TC-STU-ORG-001 (P2), TC-STU-ORG-003 (P3) | Opt-in | `STUDIO_ORGB_EMAIL/PASSWORD` |
| Agents can take several minutes on a phase | TC-STU-TIME-001, timeouts in TC-STU-E2E-010 | Yes | - |
| Team accounts and 8 roles ready | TC-STU-RDY-001/002 | Yes | - |

## 2. What the team must provide (so every skipped test can run)

1. **One account per role** (ba, pm, arch, techlead, ux, platform, qa, sec, and `product` if a gate names it) with that role in the demo project. Put them in `.env` as `STUDIO_ROLE_<ROLE>_EMAIL` / `_PASSWORD`.
2. **A demo project** you accept new runs in, its key in `STUDIO_E2E_PROJECT_KEY`, with **Atlassian and Figma connected** (sandbox accounts).
3. **Org B** is only used to show finished data, nothing is created there. It needs a read access login (`STUDIO_ORGB_EMAIL/PASSWORD`) and both workflows run to the end, with every phase output and every approval (and who approved) in place. No test creates a run, a project or an approval in Org B.
4. **Invite e-mail:** a real test inbox. Copy the link from the e-mail into `STUDIO_INVITE_LINK` (automatic mailbox reading can be added if a test inbox service is chosen).
5. **Permission and budget** for the full run: an AI run costs money. Cost is reported by the platform, not billed by this tool; set `STUDIO_PHASE_TIMEOUT_MIN` and `STUDIO_RUN_TIMEOUT_MIN`.
6. The onboarding, sign-up and invite pages. Their form labels are assumed from the PDF wording (domain, type, invite e-mail); adjust `TC-STU-JNY-001/002` once the pages exist.

## 3. Findings of the first run (11 Dec 2026)
- No organisation, onboarding, invite or sign-up in the API or UI (`/onboarding`, `/signup`, `/accept-invite` show "Not Found").
- "Feature enhancement" differs from the PDF: name, phases and approvers. Architecture gate accepts one approver, the PDF says both.
- No verifier agent, skill or step exists.
- FIN01's finished run is marked succeeded although Atlassian answered 401, an agent lost its connection, no Jira ticket and no Figma design exist, and the release says no-go.
- Only 3 accounts exist; no project has all 8 roles; no finished New product build run exists.
