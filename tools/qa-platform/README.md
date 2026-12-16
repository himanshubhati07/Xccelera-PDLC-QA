# QA platform tools (Studio)

Two free, open-source tools wired to https://studio.xccelera.ai. Everything here is **read-only (GET only)** and costs **$0** (no AI calls).

| Tool | What it catches |
|---|---|
| **EvalView** (Apache-2.0) | A playbook's shape changes: a phase or gate disappears or moves, or an approver role changes. |
| **Schemathesis** | API bugs found by sending odd-but-valid inputs from Studio's public OpenAPI (for example, `GET /audit?limit=-1` returns HTTP 500 instead of 422). |

What they do **not** do: check that the verifier ran, that the right role approved a gate, or that a real run produced correct output. That needs a recorded real run (about $8 to $9) and is planned separately.

## One-time setup (own virtual env)

```
python -m venv .qatools
.qatools\Scripts\pip install -r tools\qa-platform\requirements.txt
```

Credentials come from the repo-root `.env` (`STUDIO_ADMIN_EMAIL`, `STUDIO_ADMIN_PASSWORD`). Never commit it. Always set `EVALVIEW_TELEMETRY_DISABLED=1` (EvalView sends usage data by default) and never give it an AI key (use `--no-judge`).

## Playbook regression check (EvalView)

1. Start the local bridge (reads Studio, listens on 127.0.0.1:8777 only):
   `.venv\Scripts\python tools\qa-platform\studio_shim.py`
2. In another terminal, from `tools\qa-platform`:
   `set EVALVIEW_TELEMETRY_DISABLED=1`
   `..\..\.qatools\Scripts\evalview check tests --no-judge`
   Result per playbook: unchanged, `tools_changed` (for example an approver role changed) or `regression` (a step or gate is missing). Exit code 1 on regression.
3. When a change is intended, run `evalview snapshot --path tests --no-judge` to accept the new shape as the baseline.
4. If Studio gains or loses a playbook, run `python gen_tests.py` (shim must be running) to regenerate `tests/`.

Each playbook takes about 20 seconds, so a full check of all 36 takes about 12 minutes. Use `--test playbook-bugfix` for one.

To see detection work without touching Studio, start the shim with `SHIM_SIMULATE=drop_step` or `SHIM_SIMULATE=gate_role`.

## API fuzzing (Schemathesis)

`.venv\Scripts\python tools\qa-platform\run_schemathesis.py` runs 47 GET operations, a few examples each, one worker, about 40 seconds. The report goes to `tools\qa-platform\reports\`. The login token is never printed or saved.

How to read it: **ST101 Server error** is a real bug. **ST103 Undocumented status** with 404 only means the OpenAPI spec does not list 404 (a documentation gap, not a bug).

## Known findings (December 2026)

- `GET /audit?limit=-1` returns HTTP 500 (should be 422). Test: `TC-STU-AUD-002` (marked as a known issue).
- Playbook `bugfix`, step `reproduce` uses a skill `reproduce` that does not exist. Test: `TC-STU-PLB-004` (fails until fixed).

## Baselines

`.evalview/golden/` holds one baseline per playbook taken on 2026-12-16. They describe the playbooks as they were that day. Re-take them after a deliberate playbook change.
