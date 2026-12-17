# Atlas Studio - a chat that builds and runs a complete test suite

Idea: a tester gives a website's documents (user guide, technical doc, anything useful). A single chat window creates the project, builds a
complete suite (static API tests, step-by-step flow tests, agentic tests), runs it one item at a time, stops at the first problem, explains it and
asks "continue?". A live panel shows the browser and every call while it runs.

Screen: left = sidebar (projects, Studio chat, reports, advanced tabs) | middle = chat | right = Watch live.

Brain: no API key. The backend calls `claude -p` (Claude Code, headless) so it runs on the user's Claude subscription. It is used only to
(1) read documents into a brief + scenarios, (2) turn scenarios into executable steps, (3) diagnose a failed step in plain words, (4) answer chat questions.
Everything that runs (browser steps, API checks, agent runs) is deterministic code, so a run is cheap and repeatable.

Pipeline: create project (chat form) -> upload docs -> explore site (existing Atlas discovery) -> brain: brief + scenarios -> suite
(API per tab, flows from docs, agent runs) -> run one by one -> on a problem: stop, explain, wait for Continue / Retry / Skip / Stop -> report.

Safety: flows are read-only (clicks on delete/pay/send/approve/sign-off/submit are skipped and said so); agent runs and workflows need an explicit OK in chat
because they cost money / write data; passwords stay in memory; documents are stored under atlas/data (git-ignored).
