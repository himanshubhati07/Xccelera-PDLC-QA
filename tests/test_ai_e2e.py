"""AI end-to-end tests (REAL agents - they cost real money).

These tests are OFF by default. To run them switch "AI tests: ON" in the dashboard (with a budget cap),
or in a terminal:  $env:RUN_AI_E2E="1"; pytest -m ai_e2e

Rules (to keep the cost low):
  * Only 3-5 essential flows. Everything else stays a free UI test.
  * Small, clear request (Size S, low risk) - never heavy playbooks again and again.
  * The test only checks STRUCTURE (a step appeared, status changed, approval gate shown);
    never ask another AI to "judge" the output.
  * "Kick off" creates a new ticket (data is created on staging) - run it only against a dedicated test project
    and ask the team first.
"""
import pytest


@pytest.mark.ai_e2e
@pytest.mark.skip(reason="TEMPLATE: enable once the backend is ready and a test project is chosen")
def test_small_enhancement_reaches_first_approval_gate(home):
    # 1. test project select karo (jahan data banana allowed ho)
    # 2. "Show the EMI breakdown on the loan statement" jaisa chhota request likho
    # 3. Kick off dabao
    # 4. expect(): ticket ban gaya, aur workflow pehle approval gate par "Awaiting approval" dikhata hai
    # 5. Yahin ruk jao: approve mat karo, taaki aage ki (mehngi) calls na chalein
    ...
