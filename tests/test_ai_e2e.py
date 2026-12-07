"""AI end-to-end tests (REAL agents = real paise lagte hain).

Ye tests default band hain. Chalane ke liye dashboard me "AI tests: ON" karo (budget cap ke saath),
ya terminal me:  $env:RUN_AI_E2E="1"; pytest -m ai_e2e

Rules (cost kam rakhne ke liye):
  * Sirf 3-5 zaroori flows. Baaki sab UI tests (free).
  * Chhota, saaf request (Size S, low risk) - bhaari playbooks bar-bar nahi.
  * Test sirf STRUCTURE check kare (step aaya, status badla, approval gate dikha),
    kisi doosre AI se output "judge" nahi karwana.
  * Kick off naya ticket banata hai (staging me data banta hai) - isliye alag test project
    pe hi chalao, aur pehle team se pooch lo.
"""
import pytest


@pytest.mark.ai_e2e
@pytest.mark.skip(reason="TEMPLATE: backend ready hone aur test project tay hone ke baad enable karo")
def test_small_enhancement_reaches_first_approval_gate(home):
    # 1. test project select karo (jahan data banana allowed ho)
    # 2. "Show the EMI breakdown on the loan statement" jaisa chhota request likho
    # 3. Kick off dabao
    # 4. expect(): ticket ban gaya, aur workflow pehle approval gate par "Awaiting approval" dikhata hai
    # 5. Yahin ruk jao: approve mat karo, taaki aage ki (mehngi) calls na chalein
    ...
