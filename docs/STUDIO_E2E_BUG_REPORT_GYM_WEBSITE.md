# Bug report: gym website built by Studio (end-to-end run + live site test)

Environment: studio.xccelera.ai · Project: ACME Cloud SaaS Platform · Date: 2026-12-14
Run: `bb862427-e790-4b3e-82c0-00585761f6bc` ("Gym website (QA E2E)") · Workflow: Frontend change + Vercel deploy · Jira: MT-107 · PR: #11
Live site: https://gym-7z9ma2se1-xceelera.vercel.app (also https://gym-liart-eight.vercel.app), site name "IronPulse Fitness"
Studio status: **Succeeded** (11:47 to 12:21 UTC; about 15 minutes of that were lost to a crash of the test driver, not Studio)

## 1. Requirement

"Create a modern, responsive gym website with an attractive homepage, membership plans, workout programs, trainer profiles, class schedules, pricing and contact information. Include a BMI calculator, membership registration form and clear call-to-action buttons. Professional fitness theme, bold colours, high-quality gym images, clean design. Works smoothly on desktop and mobile."

Intake classified it as New build (frontend website), size M, risk low, data public and PII, and recommended the Frontend + Vercel deploy workflow.

## 2. Result in short

This time the whole chain worked: Build, Test (52 browser tests by the agent), Deploy to Vercel (live URL, HTTP 200), and the site matches the brief well. I tested the live site myself with 31 checks on desktop (1366px), tablet (768px) and phones (375px and 320px). **No blocking defect was found.** The issues below are medium and low.

Earlier bug BUG-07 ("connector shows connected but the agent cannot use it") did not happen here, because Vercel was connected **before** the run started. That supports the guess that a connector added in the middle of a run is not picked up.

## 3. Bugs in the website (found by testing the live site)

### GYM-01 · Medium · The registration form does not register anyone, but the confirmation says it does
- A valid submit makes **no network request**. Nothing is sent or stored.
- The confirmation reads "Thanks, Test! Your Standard membership request is in", and the section says "our team will contact you". The only warning is a small line under the button: "This form is not connected to a server yet: your details are not sent or stored."
- The Build step also states this openly, so the agent was honest. But a visitor would think they signed up.
- Cause (part of it is the test): the agent asked "Where should membership registrations be sent?". The test driver answered with a general text, so the agent left it unconnected.
- Fix: connect the form to an endpoint or CRM, or change the confirmation wording until it is connected.

### GYM-02 · Low · BMI shows 25.0 but the category says "Healthy weight"
- Height 200 cm, weight 99.9 kg: the exact BMI is 24.975. The page shows **25.0** and the label **"Healthy weight"**, although the page's own legend says healthy is "18.5 to 24.9" and overweight starts at "25".
- Cause: the category uses the unrounded value, the display uses the rounded one. Only values from 24.95 to 24.999 are affected.
- The other 8 BMI cases were correct, including boundaries 18.5, 25.0 and 30.0 and imperial units.

### GYM-03 · Low · Contact details are placeholders
- The contact section uses a fake phone (555), an "example.com" email and a sample street number.
- Cause (part of it is the test): the agent asked for the real address, phone and email, and the driver could not provide them.
- The site is **live on the public internet** with these values, see clean-up below.

### GYM-04 · Low · No favicon
- The page declares no favicon, so browsers show a default icon.

## 4. Platform observations from this run

| ID | Severity | Observation |
|---|---|---|
| PB-01 (again) | High | The verifier ran after every step but again gave no valid verdict. Test: "did not give a valid result" (12:02:00). Monitor: "could not decide: it could not settle 1 check(s)" (12:21:23). Build and Deploy: no verdict logged. |
| PB-05 | Medium | The "Site up" gate passed by the rule `checks_failed == 0 or monitored == 0 -> pass` (12:21:25), while the Monitor step said "Not monitored: NEW_RELIC_API_KEY is not set". The site was in fact up, but the gate passed because nothing was monitored. Same loophole as before (PB-03 in the ACME report). |
| PB-06 | Low | The Build step says the image generator "failed with 'Invalid credential'". The agent used 9 free Unsplash photos instead. The image tool credential in the sandbox needs fixing. |
| PB-07 | Low | Monitor step is "done" although it did not monitor (New Relic is not connected in ACME). |

What worked: intake choice, Vercel deploy with a real URL (I checked: both addresses return HTTP 200), 52 agent browser tests, honest reporting ("The form is not connected to a server", "Not monitored"), and the agent asked sensible questions (real class schedule, address, where to send registrations, and whether to keep the tests in CI).

## 5. What was tested on the live site (31 checks, 4 bugs, rest passed)

- **Load and quality:** HTTP 200, no console errors, no failed requests, 9 of 9 images load with alt text and good resolution and size, all in-page links have targets, nav links land below the sticky header.
- **Plans:** monthly/yearly toggle works; yearly prices and "Billed $x yearly" add up; the "Save 20%" claim is within 1.5 points for all 3 plans; "Choose Premium" pre-selects Premium in the form.
- **Schedule:** 12 classes, the day filter shows exactly the 2 classes of each day.
- **BMI calculator:** correct numbers and categories (except GYM-02), rejects empty, zero, negative and out-of-range values with a clear message, unit labels switch to in/lb, old result clears on unit switch.
- **Registration form:** an empty submit shows an error on all 7 required fields; rejects bad email, bad phone, past date, empty name and unticked terms; HTML typed into the name is not executed (no XSS); valid submit shows a confirmation (but see GYM-01).
- **Responsive:** no horizontal scrolling at 320, 375 and 768px; the mobile menu opens and closes; buttons are at least 40px.
- **Basics:** `lang` attribute, a single h1, skip link, meta description, every form field has a label.

## 6. Clean-up needed on staging

- **Vercel:** project `gym` was created and is **live and public** (both URLs), with placeholder contact details. Delete it if it should not stay online.
- **GitHub:** PR #11 (branch `feat/gym-website`), not merged. PR numbers continue after the debit-card PR #10, so it is probably the same repo; I did not open it.
- **Jira:** MT-107. **Studio:** this run in ACME.

## 7. Limits of this test

- One run, one requirement. Colour contrast, keyboard focus order, screen readers and slow networks were not tested.
- The test driver approved every gate and answered agent questions with a general text (it knew no real address or CRM). GYM-01 and GYM-03 are partly a result of that.
- The registration form was tested with made-up data only, and all non-GET requests were blocked, so nothing was sent from my side.
