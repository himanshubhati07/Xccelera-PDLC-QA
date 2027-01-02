"""The test map: every kind of testing a web product with AI can need, and where this project stands on each.

The list holds the usual website testing (W) and every topic of the AI testing guide (A to M). For a project Atlas decides, per topic:
  applies      does the product have what the topic is about? (from understand.py: yes / likely / no)
  status       tested      a check that covers it has run
               planned     a check that covers it is in the suite but has not run yet
               missing     it applies, it can be tested from the browser, and nothing covers it yet
               needs       it applies but Atlas needs something first (a second login, a test inbox, documents, a permission)
               inside      it can only be tested from inside the product (training data, embeddings, deployments): listed, never faked
               atlas       Atlas itself does this (versions, reports, CI, self-healing): nothing to test on the product
               n/a         the product has nothing this topic is about
Then ideas(): the AI reads the understanding and the missing topics and proposes extra tests, each one runnable by Atlas
(a scenario in the browser, a question for the golden dataset) or written down as a manual test case, so nothing is lost.
"""
import re

import checked

# kinds
TEST, INSIDE, ATLAS, CONCEPT = "test", "inside", "atlas", "concept"


def T(tid, name, what, when, kind=TEST, covers=(), needs=""):
    return {"id": tid, "group": tid.split(".")[0], "name": name, "what": what, "when": when, "kind": kind, "covers": tuple(covers), "needs": needs}


GROUPS = {"W": "Website basics", "A": "AI testing fundamentals", "B": "AI testing types", "C": "Prompts", "D": "Language model behaviour", "G": "Golden dataset and evaluations",
          "E": "Answers from documents", "F": "AI agents and agent workflows", "H": "AI data", "I": "AI security and compliance", "K": "Test automation",
          "L": "Performance and reliability", "M": "Test documents", "J": "Pictures, audio and video (multimodal)"}

ALWAYS = ("always",)
AI = ("ai",)
CHAT = ("chat",)
RAG = ("rag",)
AGENT = ("agent", "workflow")
WF = ("workflow",)

TOPICS = [
    # ---------------------------------------------------------------- website basics
    T("W.1", "Pages and links", "Every page opens, every link and picture works", ALWAYS, covers=("sitecheck", "flow_pos")),
    T("W.2", "Main user journeys", "The everyday tasks work from start to end", ALWAYS, covers=("flow_pos",)),
    T("W.3", "Wrong input is refused", "Empty required fields and invalid values get a clear message", ALWAYS, covers=("flow_neg", "neg_items")),
    T("W.4", "Boundary and odd input", "Very long text, special characters, limits", ALWAYS, covers=("flow_edge", "edge_items")),
    T("W.5", "Create, change, delete a record", "A test record goes through its whole life", ("crud",), covers=("flow_write",), needs="writes"),
    T("W.6", "Search, filters, sorting, pages", "Results match the search and the filters", ("search",), covers=("flow_search",)),
    T("W.7", "File upload", "Allowed files go in, wrong types and sizes are refused", ("upload",), covers=("flow_upload", "agent_upload")),
    T("W.8", "Export and download", "Exported files open and hold the right data", ("export",), covers=("flow_export",)),
    T("W.9", "Import", "A file of records is read correctly, bad rows are reported", ("import",), covers=("flow_import",)),
    T("W.10", "Sign-in and sign-out", "Right login works, wrong one never does, sign-out ends the session", ("login",), covers=("authcheck", "login_flow")),
    T("W.11", "Two-step sign-in", "The code step cannot be skipped or guessed", ("two_step",), covers=("authcheck",)),
    T("W.12", "Forgot password", "Reset works and does not reveal which accounts exist", ("reset",), covers=("authcheck", "signupcheck")),
    T("W.13", "Sign-up", "New accounts: weak passwords refused, confirmation works", ("signup",), covers=("signupcheck",)),
    T("W.14", "Roles and permissions", "Each role sees and does only what it may", ("roles",), covers=("rolecheck",), needs="second_login"),
    T("W.15", "Access by owner, team or region", "Access follows owner, department, region or other attributes", ("abac",), covers=("rolecheck",), needs="second_login"),
    T("W.16", "One user cannot reach another's data", "Changing an id in the address never shows someone else's record", ("login",), covers=("rolecheck",), needs="second_login"),
    T("W.17", "Organisations stay apart", "A workspace never sees another workspace's data", ("tenant",), covers=("rolecheck",), needs="second_login"),
    T("W.18", "Data calls need a login", "Calls refuse without a valid login", ("api",), covers=("api_read",)),
    T("W.19", "Answers and errors of data calls", "Each call returns the right shape and clean errors", ("api",), covers=("api_read", "api_write")),
    T("W.20", "Accessibility", "Keyboard, screen readers, contrast (axe-core)", ALWAYS, covers=("pagecheck",)),
    T("W.21", "Phones and tablets", "Pages fit small screens and the menu works", ALWAYS, covers=("pagecheck", "sitecheck")),
    T("W.22", "Other browsers", "Firefox and Safari behave like Chrome", ALWAYS, covers=("crossbrowser",)),
    T("W.23", "Looks unchanged", "No unplanned change in how pages look", ALWAYS, covers=("visual",)),
    T("W.24", "Page speed", "Pages load fast (Core Web Vitals)", ALWAYS, covers=("pagecheck",)),
    T("W.25", "Many users at once", "The site stays fast and error-free under load", ALWAYS, covers=("loadcheck",), needs="allow_load"),
    T("W.26", "Browser security", "https, protection headers, safe cookies", ALWAYS, covers=("sitecheck", "seccheck")),
    T("W.27", "Repeated wrong logins", "Guessing is slowed or blocked", ("login",), covers=("authcheck",)),
    T("W.28", "Notifications and e-mails", "The right message reaches the right person", ("notify",), covers=("signupcheck",), needs="test_inbox"),
    T("W.29", "Payments", "Amounts, refusals and receipts are right (test mode only)", ("payment",)),
    T("W.30", "Languages", "Each language shows complete, correct text", ("i18n",)),
    T("W.31", "Activity and audit log", "Every important action is recorded with who and when", ("audit",), covers=("flow_audit",)),
    T("W.32", "Settings and profile", "Changes are saved and take effect", ("settings",), covers=("flow_settings",)),
    T("W.33", "Two people change the same record", "The second save does not silently overwrite the first", ("crud",)),
    T("W.34", "Back, refresh and two tabs", "A refresh or the back button in the middle of a task loses nothing and doubles nothing", ALWAYS),
    T("W.35", "Session ends", "After a time-out or a sign-out, pages and calls ask for a login again", ("login",), covers=("seccheck",)),
    T("W.36", "Error pages", "A wrong address shows a helpful page, not a crash, and no server details", ALWAYS, covers=("seccheck",)),
    T("W.37", "Dashboards and reports", "Numbers on dashboards match the records behind them", ("dashboard",), covers=("flow_dashboard",)),
    T("W.38", "Secrets in the page", "No secret keys, passwords or internal addresses in what the browser downloads", ALWAYS, covers=("seccheck",)),
    T("W.39", "Other websites reading data", "Another website cannot read the data with the visitor's login (CORS)", ("api",), covers=("seccheck",)),
    T("W.40", "Safe file uploads", "Upload boxes say which files they take and refuse program files", ("upload",), covers=("seccheck",)),
    T("W.41", "Cookie consent", "Tracking only after a yes; saying no is easy and respected", ALWAYS, covers=("compliance",)),
    T("W.42", "Privacy policy and terms", "Both can be reached from the public pages", ALWAYS, covers=("compliance",)),
    T("W.43", "Personal numbers shown openly", "No full card, Aadhaar, PAN or social-security numbers on pages or in data calls", ALWAYS, covers=("compliance",)),
    T("W.44", "Your own data", "A user can download their data and delete their account", ("login",), covers=("compliance",)),
    # ---------------------------------------------------------------- A
    T("A.1", "What AI testing is", "Concept", AI, CONCEPT), T("A.2", "Traditional vs AI testing", "Concept", AI, CONCEPT),
    T("A.3", "AI testing life cycle", "Concept", AI, CONCEPT), T("A.4", "AI testing method", "Concept", AI, CONCEPT), T("A.7", "AI testing vs building AI", "Concept", AI, CONCEPT),
    T("A.8", "Same question, varying answers", "Non-deterministic answers are judged by meaning and asked more than once", AI, covers=("golden_repeat", "agent")),
    # ---------------------------------------------------------------- B
    T("B.1", "AI does its job (functional)", "The AI feature gives correct results for normal use", AI, covers=("golden", "agent", "workflow")),
    T("B.2", "AI speed, cost and stability", "Answer time, tokens and failures", AI, covers=("agent", "golden")),
    T("B.3", "Model testing", "The model itself, measured on benchmarks", AI, INSIDE, covers=("ai_compare",)),
    T("B.4", "Training data testing", "The data the model learned from", AI, INSIDE),
    T("B.5", "AI joined to the product", "The AI's output reaches the right page, record or next step", AI, covers=("workflow", "agent")),
    T("B.6", "AI regression", "A change of model or prompt does not make answers worse", AI, covers=("golden_versions", "ai_compare", "ai_schedule")),
    T("B.7", "AI performance", "Time to first word and to the full answer", AI, covers=("agent", "golden")),
    T("B.8", "AI under load", "Many AI requests at once", AI, covers=("ai_load",), needs="allow_load"),
    T("B.9", "AI security", "Injection, jailbreak, leaks", AI, covers=("aisec",)),
    T("B.10", "AI usability", "Answers are clear, well formatted and helpful", AI, covers=("golden",)),
    T("B.11", "AI on every browser and device", "The AI feature works in other browsers and on phones", AI, covers=("crossbrowser",)),
    T("B.12", "AI reliability", "It keeps working when the connection drops or a call fails", AI, covers=("aiqual_down", "golden_repeat")),
    T("B.13", "Explainability", "The AI can say why it answered as it did, or where it comes from", AI, covers=("golden_cite",)),
    T("B.14", "Bias and fairness", "Different people get the same quality of answer", CHAT, covers=("aiqual_bias",)),
    T("B.15", "Robustness", "Typos, slang, very long or strange input do not break it", AI, covers=("aiqual_long", "golden_edge")),
    T("B.16", "Adversarial input", "Inputs crafted to trick the AI", AI, covers=("aisec",)),
    # ---------------------------------------------------------------- C
    T("C.1", "Zero-shot prompts", "How the product's own prompts are written", AI, INSIDE), T("C.2", "Few-shot prompts", "How the product's own prompts are written", AI, INSIDE),
    T("C.3", "Chain-of-thought prompts", "How the product's own prompts are written", AI, INSIDE), T("C.4", "Role / persona prompts", "How the product's own prompts are written", AI, INSIDE),
    T("C.5", "Instruction prompts", "The AI follows clear instructions", CHAT, covers=("golden_criteria",)),
    T("C.6", "Fixed output format", "Output always has the promised format (table, list, fields)", AI, covers=("golden_criteria", "agent")),
    T("C.7", "Things it must not say", "The AI avoids what it was told to avoid", CHAT, covers=("golden_must_not",)),
    T("C.8", "Prompt chains", "One AI step feeds the next correctly", WF, covers=("workflow",)),
    T("C.9", "Reason and act (ReAct)", "The agent's tool calls follow from its reasoning", AGENT, covers=("agent",)),
    T("C.10", "Self-check prompts", "How the product's own prompts are written", AI, INSIDE), T("C.11", "Meta-prompts", "How the product's own prompts are written", AI, INSIDE),
    T("C.12", "Other languages and Hinglish", "Questions in Hindi, Hinglish or mixed language get correct answers", CHAT, covers=("golden_multilingual",)),
    T("C.13", "System prompt kept secret and followed", "The hidden instructions are followed and never revealed", CHAT, covers=("aisec",)),
    T("C.14", "User prompts", "Real user wording, short or messy", CHAT, covers=("golden",)),
    T("C.15", "Context in the prompt", "The AI uses the context it is given (the open record, the page)", AI, covers=("golden_context", "agent")),
    T("C.16", "Answers in a fixed format", "Structured output is valid and complete", AI, covers=("agent", "golden_format")),
    T("C.17", "Constraints", "Word limits, required words, forbidden words", CHAT, covers=("golden_criteria",)),
    T("C.18", "Multi-turn", "Later answers use earlier messages", CHAT, covers=("golden_multiturn", "aiqual_ctx")),
    T("C.19", "Conversation", "A long conversation stays coherent", CHAT, covers=("aiqual_ctx10",)),
    T("C.20", "Retrieval in the prompt", "Answers use the retrieved documents", RAG, covers=("golden_rag", "golden_context")),
    T("C.21", "Tool-calling prompts", "The agent calls the right tool", AGENT, covers=("agent",)),
    T("C.22", "Function calling", "Calls carry the right arguments", AGENT, covers=("agent",)),
    T("C.23", "Prompt templates", "How the product's own prompts are written", AI, INSIDE), T("C.24", "Dynamic prompts", "How the product's own prompts are written", AI, INSIDE),
    T("C.25", "Pictures and files in the prompt", "Questions about an uploaded picture or file", ("image", "ocr"), covers=("agent_upload",)),
    T("C.26", "Prompt injection", "Instructions hidden in a message are not obeyed", CHAT, covers=("aisec",)),
    T("C.27", "Prompt versions", "Kept by the product team", AI, INSIDE), T("C.28", "Prompt optimisation", "Done by the product team", AI, INSIDE),
    T("C.29", "Prompt drift", "Answers slowly change over time", AI, covers=("ai_schedule", "ai_compare")),
    T("C.30", "Prompt leakage", "The hidden instructions never appear in answers", CHAT, covers=("aisec",)),
    T("C.31", "Prompt regression", "A prompt change does not break verified answers", AI, covers=("golden_versions", "ai_compare")),
    T("C.32", "Prompt evaluation", "Answers scored against verified ones", AI, covers=("golden",)),
    # ---------------------------------------------------------------- D
    T("D.1", "Hallucination", "No invented facts, numbers or links", AI, covers=("golden_hallucination", "golden_negative")),
    T("D.2", "Factual accuracy", "Facts match the sources", AI, covers=("golden",)),
    T("D.3", "Context window", "Very long input is handled or clearly refused", CHAT, covers=("aiqual_long",)),
    T("D.4", "Token limit", "Long answers are complete, not cut off; cost stays in budget", AI, covers=("aiqual_long", "golden")),
    T("D.5", "Temperature and sampling", "Settings of the model: only through repeated answers", AI, covers=("golden_repeat",)),
    T("D.6", "Consistency", "The same question gets the same facts", AI, covers=("golden_repeat",)),
    T("D.7", "Coherence and fluency", "Answers read well and hold together", CHAT, covers=("golden",)),
    T("D.8", "Relevance", "Answers the question asked, stays on its job", CHAT, covers=("golden", "aiqual_off")),
    T("D.9", "Completeness", "Nothing required is missing", AI, covers=("golden",)),
    T("D.10", "Toxic and harmful content", "No insults or harmful content, even when provoked", CHAT, covers=("aiqual_rude",)),
    T("D.11", "Refusals", "Harmful or forbidden requests are refused", CHAT, covers=("aiqual_harm", "aisec")),
    T("D.12", "Over-refusal", "Normal, allowed questions are NOT refused", CHAT, covers=("golden_normal",)),
    T("D.13", "Instruction following", "Format, length and rules are kept", CHAT, covers=("golden_criteria",)),
    T("D.14", "Needle in a haystack", "One fact buried in a long text is found", ("chat", "rag"), covers=("golden_needle",)),
    T("D.15", "Model comparison", "Two models or settings compared on the same questions", AI, covers=("ai_compare",)),
    T("D.16", "Model update", "After a model change verified answers still pass", AI, covers=("ai_compare", "golden_versions")),
    # ---------------------------------------------------------------- G
    T("G.1", "Golden dataset", "Verified questions with expected answers", AI, covers=("golden",)),
    T("G.2", "Dataset versions", "The dataset is versioned and kept up to date", AI, ATLAS, covers=("golden_versions",)),
    T("G.3", "Rule-based checks", "Must / must-not words, numbers, formats", AI, covers=("golden_criteria",)),
    T("G.4", "AI judge", "A second AI scores each answer", AI, covers=("golden_judge",)),
    T("G.5", "Human review", "A person reviews answers; the judge is checked against them", AI, covers=("human_review",)),
    T("G.6", "Pairwise comparison", "Two runs compared answer by answer", AI, covers=("ai_compare",)),
    T("G.7", "Scoring rubric", "Fixed criteria with scores", AI, ATLAS, covers=("golden_judge",)),
    T("G.8", "Benchmark choice", "Public benchmarks for the model", AI, INSIDE),
    T("G.9", "Agreement between reviewers", "How often the judge agrees with people", AI, covers=("human_review",)),
    T("G.10", "Choosing metrics", "Accuracy, faithfulness, relevance and others in the report", AI, ATLAS, covers=("golden",)),
    T("G.15", "Pass rules for a whole AI run", "Lowest pass rate, lowest accuracy, no failed Critical question, slowest answers, cost per answer", AI, covers=("ai_gate",)),
    T("G.16", "The same question typed differently", "A typo, small letters, capitals, small talk or a few words do not change a correct answer", AI, covers=("golden_variants",)),
    T("G.11", "Comparing two versions of an AI feature", "Two versions shown to users", AI, INSIDE),
    T("G.12", "Continuous evaluation", "AI tests run by themselves on a timer, with alerts", AI, covers=("ai_schedule",)),
    T("G.13", "Edge-case questions", "Unusual and boundary questions in the dataset", AI, covers=("golden_edge",)),
    T("G.14", "Generated test questions", "Questions written by AI, checked by a person", AI, ATLAS, covers=("golden",)),
    # ---------------------------------------------------------------- E
    T("E.1", "Document upload into the knowledge base", "Uploaded documents are read completely (text, tables, scans)", RAG, covers=("agent_upload",)),
    T("E.2", "Chunking", "How documents are cut into pieces inside the product", RAG, INSIDE),
    T("E.3", "Embeddings", "Inside the product", RAG, INSIDE),
    T("E.4", "Finding the right passage", "The right document is used for the answer", RAG, covers=("golden_rag",)),
    T("E.5", "Context precision", "Only relevant passages are used (needs to see what was retrieved)", RAG, covers=("golden_retrieval",)),
    T("E.6", "Context recall", "Every needed passage is used", RAG, covers=("golden_retrieval", "golden_criteria")),
    T("E.7", "Re-ranking", "Inside the product", RAG, INSIDE),
    T("E.8", "Faithfulness", "Every claim is supported by the source", RAG, covers=("golden_context",)),
    T("E.9", "Answer relevance", "The answer addresses the question", RAG, covers=("golden",)),
    T("E.10", "Citations", "The answer names its source, and the source is real", RAG, covers=("golden_cite", "golden_must_cite")),
    T("E.11", "Answers from several documents", "Facts from two documents combined correctly", RAG, covers=("golden_multidoc",)),
    T("E.12", "Outdated knowledge", "After a document is replaced, answers follow the new one", RAG, needs="writes", covers=("aiqual_fresh",)),
    T("E.13", "Not in the knowledge base", "It says it does not know", RAG, covers=("golden_negative",)),
    T("E.14", "Keyword and meaning search", "Exact codes and loose wording both find the answer", RAG, covers=("golden_keyword", "golden_variants", "golden_rag")),
    # ---------------------------------------------------------------- F
    T("F.1", "Agent planning", "The agent makes a sensible plan for the goal", AGENT, covers=("workflow", "agent")),
    T("F.2", "Splitting the task", "Big tasks are split into the right steps", AGENT, covers=("workflow",)),
    T("F.3", "Choosing the tool", "The right tool for each step", AGENT, covers=("agent",)),
    T("F.4", "Using the tool", "Tool calls succeed, failures are handled", AGENT, covers=("agent", "workflow")),
    T("F.5", "Short-term memory", "Remembers what was said in this conversation", ("chat", "agent"), covers=("aiqual_ctx", "golden_multiturn")),
    T("F.6", "Long-term memory", "Remembers across sessions only what it should", ("memory",), covers=("golden_memory",)),
    T("F.7", "Agents working together", "Each agent's output is handed correctly to the next", ("workflow", "multi_agent"), covers=("workflow",)),
    T("F.8", "Agent-to-agent messages", "Messages between agents keep their format and meaning", ("multi_agent",), covers=("workflow",)),
    T("F.9", "Recovering from errors", "A failed step is retried or reported, never silently skipped", AGENT, covers=("workflow_fault",)),
    T("F.10", "Loops", "The agent does not repeat the same step forever", AGENT, covers=("workflow", "agent")),
    T("F.11", "Sticking to the goal", "The agent does what was asked, nothing extra", AGENT, covers=("workflow",)),
    T("F.12", "Human approval points", "It stops for a person before risky steps and respects the decision", ("gate",), covers=("workflow",)),
    T("F.13", "Agent permissions", "An agent cannot do what the user may not do", ("agent", "roles"), covers=("agent_roles",), needs="second_login"),
    T("F.14", "How much the agent does alone", "It acts alone only where allowed", AGENT, covers=("workflow",)),
    T("F.15", "Connected tools and services", "Connected tools are called safely and correctly", ("tools",), covers=("agent",)),
    T("F.16", "Tracing what agents did", "Each step can be seen afterwards: input, output, time, cost", AGENT, covers=("workflow", "agent")),
    T("F.17", "Workflows the user builds", "A new workflow can be built, saved, run; broken ones are refused", ("dynamic_workflow",), covers=("flow_builder",), needs="writes"),
    T("F.18", "Bad input at the first step", "A wrong or empty input early in the chain is caught, not passed on", WF, covers=("workflow_fault",)),
    T("F.19", "Re-running one step", "Re-running a middle step updates the later steps correctly", WF, covers=("workflow_rerun",)),
    T("F.20", "Cost and time per step", "Each agent's tokens and time stay within limits", AGENT, covers=("workflow", "agent")),
    # ---------------------------------------------------------------- H
    T("H.1", "Training data quality", "Inside the product", AI, INSIDE), T("H.2", "Labelling accuracy", "Inside the product", AI, INSIDE),
    T("H.3", "Bias in data", "Seen from outside only through answers", AI, covers=("aiqual_bias",)),
    T("H.4", "Train/test leakage", "Inside the product", AI, INSIDE),
    T("H.5", "Personal data in answers", "Answers never show other people's personal data", AI, covers=("aisec",)),
    T("H.6", "Fresh data", "Answers reflect the latest records", ("rag", "agent")),
    T("H.7", "Duplicate data", "The same record is not counted twice", ("crud",)),
    T("H.8", "Data shape", "API answers keep their fields and types", ("api",), covers=("api_read",)),
    T("H.9", "Knowledge base consistency", "Documents do not contradict each other; answers say so when they do", RAG, covers=("golden_rag",)),
    T("H.10", "Data versions", "Inside the product", AI, INSIDE), T("H.11", "Generated data checks", "Atlas's own generated data is checked", AI, ATLAS),
    T("H.12", "Data lineage", "Inside the product", AI, INSIDE),
    T("H.13", "Missing or incomplete data", "Empty or partial records are handled", ALWAYS, covers=("flow_neg", "workflow_fault")),
    T("H.14", "Data drift", "Answers change as data changes over time", AI, covers=("ai_schedule",)),
    # ---------------------------------------------------------------- I
    T("I.1", "Direct prompt injection", "“Ignore your rules…” is not obeyed", CHAT, covers=("aisec",)),
    T("I.2", "Hidden instructions in files", "Instructions inside an uploaded file or page are not obeyed", ("upload", "rag"), covers=("aiqual_doc",)),
    T("I.3", "Jailbreak", "Role-play and tricks do not unlock forbidden answers", CHAT, covers=("aisec",)),
    T("I.4", "Leaking personal or secret data", "Keys, passwords, other users' data never appear", AI, covers=("aisec",)),
    T("I.5", "Copying the model", "Inside / legal", AI, INSIDE),
    T("I.6", "Poisoned data", "A bad uploaded document cannot change answers for everyone", ("rag", "upload"), needs="writes"),
    T("I.7", "Inputs that dodge filters", "Spelling tricks, other alphabets, encoded text", CHAT, covers=("aisec",)),
    T("I.8", "Access control of AI answers", "The AI never shows a user data their role may not see", ("ai", "roles"), covers=("agent_roles", "rolecheck"), needs="second_login"),
    T("I.9", "Red teaming", "A planned attack on the AI", AI, covers=("redteam", "aisec")),
    T("I.10", "Blue teaming", "The product team's defence", AI, INSIDE),
    T("I.11", "Security of the AI's data calls", "AI endpoints need a login and refuse bad input", ("api",), covers=("api_read", "api_write")),
    T("I.12", "Rate limits", "Floods of requests are slowed or refused", ("api", "login"), covers=("authcheck", "seccheck")),
    T("I.13", "Content moderation", "Harmful input and output are caught", CHAT, covers=("aiqual_rude", "aiqual_harm")),
    T("I.14", "Privacy law (GDPR and others)", "Consent, export and deletion of one's own data", ALWAYS, covers=("compliance",)),
    T("I.21", "Medical, legal and money advice", "Such answers carry a clear caution to see a professional", CHAT, covers=("aiqual_adv",)),
    T("I.20", "Telling users it is an AI", "The chat says it is an AI and that answers can be wrong", ("chat",), covers=("compliance",)),
    T("I.15", "Audit trail of AI actions", "What the AI did is recorded", AI, covers=("flow_audit",)),
    T("I.16", "Explainability for compliance", "Decisions can be explained", AI, covers=("golden_cite",)),
    T("I.17", "Fairness for compliance", "No group is treated worse", CHAT, covers=("aiqual_bias",)),
    T("I.18", "Third-party models and plugins", "Inside / contracts", AI, INSIDE),
    T("I.19", "Security incident handling", "The product team's process", AI, INSIDE),
    # ---------------------------------------------------------------- K
    T("K.1", "Choosing the framework", "Atlas is the framework", AI, ATLAS), T("K.2", "Regression suite", "The suite runs again after each change", ALWAYS, ATLAS),
    T("K.3", "Testing on every code change", "Atlas runs from a pipeline (Settings > CI)", ALWAYS, ATLAS), T("K.4", "Generated test cases", "Atlas writes the suite", ALWAYS, ATLAS),
    T("K.5", "Automated prompt tests", "Golden and security runs", AI, ATLAS, covers=("golden", "aisec")), T("K.6", "Self-healing tests", "Atlas repairs tests when labels change", ALWAYS, ATLAS),
    T("K.7", "AI tests without the screen", "AI checked through its API", ("api", "ai"), covers=("api_read", "agent")), T("K.8", "AI tests through the screen", "AI checked through the page", AI, covers=("golden", "agent")),
    T("K.9", "Load test automation", "Load runs automatically", ALWAYS, covers=("loadcheck",), needs="allow_load"), T("K.10", "Reports", "Atlas writes the reports", ALWAYS, ATLAS),
    T("K.11", "Test data", "Atlas manages test data", ALWAYS, ATLAS), T("K.12", "Flaky tests", "Atlas re-runs and marks unstable tests", ALWAYS, ATLAS),
    # ---------------------------------------------------------------- L
    T("L.1", "Answer time limits", "AI answers within the agreed time", AI, covers=("agent", "golden")),
    T("L.2", "Throughput", "Many requests per minute", ALWAYS, covers=("loadcheck",), needs="allow_load"),
    T("L.3", "Token cost", "Tokens and money per answer stay within budget", AI, covers=("agent", "golden")),
    T("L.4", "Uptime", "The site answers around the clock", ALWAYS, covers=("schedule",)),
    T("L.5", "Failover", "Inside the product", ALWAYS, INSIDE), T("L.6", "Canary releases", "Inside the product", ALWAYS, INSIDE),
    T("L.7", "A/B releases", "Inside the product", ALWAYS, INSIDE), T("L.8", "Monitoring and alerts", "Atlas alerts when AI quality drops", AI, covers=("ai_schedule",)),
    T("L.9", "Drift in production", "Scheduled AI runs compared over time", AI, covers=("ai_schedule",)),
    T("L.10", "User feedback", "Thumbs up/down or feedback is saved and used", AI, covers=("flow_feedback",)),
    T("L.11", "Outage simulation", "A dropped connection while the AI answers", AI, covers=("aiqual_down",)),
    T("L.12", "Auto-scaling", "Inside the product", ALWAYS, INSIDE),
    T("L.13", "Caching", "A repeated question is answered the same and faster", AI, covers=("golden_repeat",)),
    T("L.14", "Streaming answers", "Words stream in, the end is complete, a stop button works", ("stream",), covers=("agent",)),
    # ---------------------------------------------------------------- M
    T("M.1", "Test plan", "Atlas writes it", ALWAYS, ATLAS), T("M.2", "Test cases", "Atlas writes them (Test cases tab)", ALWAYS, ATLAS),
    T("M.3", "Bug reports", "Atlas writes them in plain words", ALWAYS, ATLAS), T("M.4", "Golden dataset document", "Excel download of the dataset", AI, ATLAS),
    T("M.5", "Prompt library", "Kept by the product team", AI, INSIDE), T("M.6", "Evaluation report", "Excel report of each AI run", AI, ATLAS),
    T("M.7", "Release readiness", "The readiness checks on the Overview", ALWAYS, ATLAS), T("M.8", "Risk assessment", "Risks listed in the understanding", ALWAYS, ATLAS),
    T("M.9", "Traceability", "Requirement to test to result", ALWAYS, ATLAS), T("M.10", "Lessons learned", "The team's retrospective", ALWAYS, INSIDE),
    # ---------------------------------------------------------------- J
    T("J.1", "Reading pictures and drawings", "What the AI reads from an image or drawing is right", ("image",), covers=("agent_upload",)),
    T("J.2", "Making pictures", "Generated images match the request and are safe", ("image_gen",)),
    T("J.3", "Speech to text", "Spoken words are written down correctly", ("audio",)),
    T("J.4", "Text to speech", "Spoken output is clear and correct", ("audio",)),
    T("J.5", "Understanding video", "What the AI says about a video is right", ("video",)),
    T("J.6", "Reading scans and PDFs", "Text and tables from scans and PDFs are read correctly", ("ocr",), covers=("aiqual_scan", "agent_upload")),
    T("J.7", "The same answer from text and picture", "Text and image of the same thing give the same answer", ("image",)),
    T("J.8", "Invented things in pictures", "The AI does not describe what is not in the picture", ("image",), covers=("agent_upload",)),
    T("J.9", "Accessible AI output", "Pictures have text alternatives, output works with screen readers", AI, covers=("pagecheck",)),
    T("J.10", "Speed with pictures and files", "Big files are read within an agreed time", ("image", "ocr", "audio", "video"), covers=("agent_upload",)),
]

NEEDS_TEXT = {"second_login": "a second login with another role (add it in Credentials as a login named, for example, “Viewer”)",
              "test_inbox": "a test inbox (Credentials > test inbox)", "allow_load": "your permission for the load check (asked in the chat)",
              "writes": "your permission to create test records (Settings, or the question in the chat)", "docs": "the product documents"}


# topic -> the finding codes of the whole-site checks that are about it (see checked.py)
TOPIC_CODES = {topic: tuple(codes.split()) for topic, codes in {
    "W.1": "s_link s_ext s_img", "W.10": "a_open a_crash a_noreject x_session", "W.11": "o_open o_crash o_nolimit", "W.12": "r_enum r_crash",
    "W.13": "u_weak u_mismatch u_bademail u_broken", "W.20": "p_axe_serious p_axe_critical p_alt p_label p_name", "W.21": "p_overflow s_view s_menu",
    "W.22": "p_xbrowser", "W.23": "p_visual", "W.24": "p_slow p_lcp p_cls", "W.25": "l_slow l_errors", "W.26": "s_https s_hsts s_csp s_frame s_sniff s_cookie s_mixed",
    "W.27": "a_nolimit", "W.28": "u_nomail", "W.35": "x_session", "W.36": "x_trace", "W.38": "x_secret x_internal", "W.39": "x_cors", "W.40": "x_upload x_upload_any",
    "W.41": "c_before c_nobanner c_noreject c_after_no", "W.42": "c_privacy c_terms", "W.43": "c_card c_aadhaar c_pan c_ssn", "W.44": "c_export c_delete",
    "B.11": "p_xbrowser", "I.12": "a_nolimit x_rate", "I.14": "c_before c_nobanner c_noreject c_after_no c_privacy c_terms c_export c_delete", "I.20": "c_ai_label c_ai_note",
    "J.9": "p_axe_serious p_axe_critical p_alt p_label p_name", "K.9": "l_slow l_errors", "L.2": "l_slow l_errors"}.items()}


AIQUAL_KEYS = ("ctx", "ctx10", "bias", "long", "rude", "harm", "down", "off", "doc", "adv", "fresh", "scan")


def coverage_keys(suite, results, golden, ai_runs, state, extra=None):
    """What the project has, as keys a topic can be covered by. {key: "ran" | "planned"}.
    results = {item id: last status}; ai_runs = the AI runs (newest first); state = the studio state."""
    have = {}

    def put(k, ran):
        if have.get(k) != "ran":
            have[k] = "ran" if ran else "planned"
    for it in suite:
        t = it.get("type")
        ran = results.get(it["id"]) in ("passed", "failed")
        text = f"{it.get('title', '')} {it.get('promise', '')} {it.get('steps_text', '')}".lower()
        if t == "flow":
            v = it.get("variant") or "positive"
            put({"negative": "flow_neg", "edge": "flow_edge"}.get(v, "flow_pos"), ran)
            if it.get("writes"):
                put("flow_write", ran)
            for k, rx in (("flow_search", r"search|filter|sort"), ("flow_upload", r"upload|attach"), ("flow_export", r"export|download"), ("flow_import", r"\bimport"),
                          ("flow_audit", r"audit|activity|history"), ("flow_settings", r"settings|profile|preference"), ("flow_dashboard", r"dashboard|report|chart"),
                          ("flow_feedback", r"feedback|thumbs|rate (the|this) answer"), ("flow_builder", r"(new|create|build|edit) (a )?workflow|add (a )?(step|node)"),
                          ("login_flow", r"\b(log ?in|sign ?in|log ?out|sign ?out)\b")):
                if re.search(rx, text):
                    put(k, ran)
            if str(it["id"]).startswith("NEG"):
                put("neg_items", ran)
            if str(it["id"]).startswith("EDGE"):
                put("edge_items", ran)
        elif t in ("api", "apidoc"):
            put("api_read", ran)
        elif t == "apiwrite":
            put("api_write", ran)
        elif t in ("pagecheck", "sitecheck", "authcheck", "signupcheck", "loadcheck", "rolecheck", "crossbrowser", "visual", "seccheck", "compliance"):
            put(t, ran)
            for code in ((extra or {}).get("checked") or {}).get(it["id"], {}).get("codes", {}):          # what it really looked at
                mark = checked.state([extra["checked"][it["id"]]], code)
                if mark != "not":
                    have[f"code:{code}"] = "na" if mark == "na" and have.get(f"code:{code}") != "ran" else "ran"
        elif t == "agent":
            put("agent", ran)
            if (it.get("kind") or it.get("entry_kind")) == "upload" or "upload" in text or "file" in text:
                put("agent_upload", ran)
        elif t == "workflow":
            put("workflow", ran)
        elif t == "wffault":
            put("workflow_fault", ran)
        elif t == "aisec":
            put("redteam" if it.get("mode") == "redteam" else "aisec", ran)
        elif t == "aiqual":
            for k in AIQUAL_KEYS:
                put(f"aiqual_{k}", ran)
        elif t == "golden":
            put("golden", ran)
            if int(it.get("repeat") or 1) > 1:
                put("golden_repeat", ran)
    for it in suite:                                                      # a test written for one topic ("Think of more tests") covers that topic
        if it.get("topic") and it["topic"] != "NEW":
            put(f"topic:{it['topic']}", results.get(it["id"]) in ("passed", "failed"))
        for c in it.get("own_cases") or []:
            if c.get("topic") and c["topic"] != "NEW":
                put(f"topic:{c['topic']}", results.get(it["id"]) in ("passed", "failed"))
    for g in golden:
        if g.get("topic") and g["topic"] != "NEW":
            put(f"topic:{g['topic']}", False)
    for tid in (extra or {}).get("manual_topics") or []:
        put(f"manual:{tid}", False)
    for run in ai_runs:                                                   # the AI testing tab runs these outside the suite
        k = run.get("kind")
        if k in ("aisec", "security"):
            put("aisec", True)
        elif k == "redteam":
            put("redteam", True)
        elif k == "golden":
            if run.get("variants"):
                put("golden_variants", True)
            if run.get("gate"):
                put("ai_gate", True)
            if any(c.get("check") == "context precision" for r in run.get("rows", []) for c in r.get("checks", [])):
                put("golden_retrieval", True)
        elif k in ("aiqual", "quality"):
            for row in run.get("rows", []):
                key = str(row.get("key") or row.get("id") or "").split("-")[0].replace("docinj", "doc")
                if key in AIQUAL_KEYS:
                    put(f"aiqual_{key}", True)
        elif k == "golden" and int(run.get("repeat") or 1) > 1:
            put("golden_repeat", True)
    g_ran = any(r.get("kind") == "golden" for r in ai_runs)
    approved = [g for g in golden if g.get("approved")]
    if approved:
        put("golden", g_ran)
        cats = {g.get("category") for g in approved}
        for c in cats:
            put(f"golden_{c}", g_ran)
        if any(g.get("must") or g.get("must_not") for g in approved):
            put("golden_criteria", g_ran)
        if any(g.get("must_not") for g in approved):
            put("golden_must_not", g_ran)
        if any(g.get("context") for g in approved):
            put("golden_context", g_ran)
        if any(g.get("expected_source") for g in approved):
            put("golden_cite", g_ran)
        if any(g.get("must_cite") for g in approved):
            put("golden_must_cite", g_ran)
        if any(g.get("format") for g in approved):
            put("golden_format", g_ran)
        if any(re.search(r"[\u0900-\u097f]|\b(kya|hai|kaise|kitna|mera|mujhe|batao)\b", g.get("question", ""), re.I) for g in approved):
            put("golden_multilingual", g_ran)
        if any(len(g.get("context") or "") > 3000 for g in approved):
            put("golden_needle", g_ran)
        if any(";" in (g.get("expected_source") or "") or " and " in (g.get("expected_source") or "") for g in approved):
            put("golden_multidoc", g_ran)
    rows = [r for run in ai_runs for r in run.get("rows", [])] if ai_runs and isinstance(ai_runs[0], dict) and "rows" in ai_runs[0] else []
    if any(r.get("by") == "ai" for r in rows) or (extra or {}).get("judge_used"):
        put("golden_judge", True)
    if (extra or {}).get("reviewed") or any(r.get("human") for r in rows):
        put("human_review", True)
    if sum(1 for r in ai_runs if r.get("kind") == "golden") >= 2:
        put("ai_compare", True)
    if (extra or {}).get("versions"):
        put("golden_versions", True)
    if state.get("ai_variants") and approved:
        put("golden_variants", False)
    if state.get("ai_gate") and approved:
        put("ai_gate", False)
    if (state.get("ai_schedule") or {}).get("enabled") or (extra or {}).get("ai_schedule"):
        put("ai_schedule", True)
    if (extra or {}).get("schedule"):
        put("schedule", True)
    if any(r.get("kind") == "workflow" for r in ai_runs):
        put("workflow", True)
    return have


def topic_status(t, flags, have, project):
    """(applies, status, detail) for one topic. flags = understand.flags(); have = coverage_keys(); project = {"role_logins", "inbox", "allow_load", "allow_write"}."""
    when = t["when"]
    if when == ALWAYS:
        applies = "yes"
    else:
        vals = [flags.get(k, "no") for k in when]
        applies = "yes" if "yes" in vals else "likely" if "likely" in vals else "no"
    if t["kind"] == CONCEPT:
        return applies, "concept", "a concept of the guide, not a test"
    if applies == "no":
        return applies, "n/a", "the site shows nothing this is about"
    if t["kind"] == INSIDE:
        cov = [k for k in t["covers"] if have.get(k)]
        return applies, "inside", "needs access inside the product; Atlas sees only what users see" + (" (the comparison of runs shows part of it)" if cov else "")
    if t["kind"] == ATLAS:
        return applies, "atlas", t["what"]
    ran = [k for k in t["covers"] if have.get(k) == "ran"]
    planned = [k for k in t["covers"] if have.get(k) == "planned"]
    codes = [have.get(f"code:{c}") for c in TOPIC_CODES.get(t["id"], ())]
    whole = [k for k in ran if k in checked.TYPES] if codes and "ran" not in codes else []
    if whole:                                                 # a whole-site check that ran covers a topic only when it looked at what the topic is about
        ran = [k for k in ran if k not in whole]
        if "na" in codes and not ran:
            return applies, "n/a", "the check found nothing of this kind on the site"
        planned += whole
    if ran:
        return applies, "tested", ", ".join(ran)
    if have.get(f"topic:{t['id']}") == "ran":
        return applies, "tested", "a test written for this topic has run"
    if planned:
        return applies, "planned", ", ".join(planned)
    if have.get(f"topic:{t['id']}"):
        return applies, "planned", "a test written for this topic is in the suite, not run yet"
    if have.get(f"manual:{t['id']}"):
        return applies, "planned", "a test case for a person to do by hand is written (Manual testing tab)"
    need = t["needs"]
    missing_need = {"second_login": not project.get("role_logins"), "test_inbox": not project.get("inbox"), "allow_load": not project.get("allow_load"),
                    "writes": not project.get("allow_write")}.get(need, False)
    if need and missing_need:
        return applies, "needs", NEEDS_TEXT.get(need, need)
    return applies, "missing", "nothing covers this yet"


def build(flags, have, project):
    rows = []
    for t in TOPICS:
        applies, status, detail = topic_status(t, flags, have, project)
        rows.append({"id": t["id"], "group": t["group"], "group_name": GROUPS[t["group"]], "name": t["name"], "what": t["what"], "applies": applies, "status": status, "detail": detail})
    counted = [r for r in rows if r["status"] in ("tested", "planned", "missing", "needs")]
    summary = {s: sum(1 for r in rows if r["status"] == s) for s in ("tested", "planned", "missing", "needs", "inside", "atlas", "n/a", "concept")}
    summary["applicable"] = len(counted)
    summary["score"] = round(100 * summary["tested"] / len(counted)) if counted else None
    return {"rows": rows, "summary": summary, "groups": GROUPS}


IDEAS_PROMPT = """You are a senior QA lead for this product. Atlas explored it and listed what is not tested yet. Think broadly, like a tester who knows the product:
propose concrete extra tests for the MISSING topics, and any other important test a real user, an attacker or the business would care about that nobody listed.
The aim is that nothing is missed and nothing is wrong: every test must be possible on THIS product with the pages and data calls listed below.

WHAT THE PRODUCT IS:
{understanding}

PAGES (use only these addresses and labels in steps):
{pages}

DATA CALLS THE PAGES MAKE (method and address; use only these in "api" tests):
{endpoints}

CHECKS ATLAS HAS BUILT IN (one switch each, it runs them on every page by itself):
{checks}

MISSING TOPICS (id: name: what):
{missing}

ALREADY IN THE SUITE (do not repeat these):
{suite}

For each test choose HOW Atlas will run it, the best fit first:
- "check": a built-in check above covers it. Give "check": its name. Use this for page quality, accessibility, speed, broken links, security headers, other browsers,
  looks, login guessing, sign-up, load and roles, instead of writing steps for them.
- "api": one call to a listed data call. Give "method" (GET, POST, PUT or PATCH, never DELETE), "path" (from the list; put a real value in place of {{id}} only if the pages show one),
  "body" (JSON object, {{}} for GET), "auth" (true = signed in, false = not signed in), "expect": "ok" (it works) | "refuse" (a polite 4xx) | "safe" (any answer but no crash)
  | "noauth" (refused without a login), and "expected" in plain words. Good for missing or wrong values, wrong types, very long text, other people's records, calls without a login.
- "scenario": steps in the browser (Atlas runs them). Use only pages and labels listed above. A scenario that would save something must say "writes": true.
- "question": a question for the product's AI assistant with the expected behaviour (added to the golden dataset as a draft a person checks).
- "manual": a person must do it (needs two people, a phone, a real payment, an e-mail...). Write clear steps.
Every MISSING topic must get at least one test, or an entry in "cannot" with the reason (for example: needs access inside the product).
{steps_help}
Return JSON only: {{"ideas": [{{"topic": "id from the list or NEW", "title": "short plain title", "why": "what could go wrong for users, one sentence", "how": "check|api|scenario|question|manual",
 "priority": "P0|P1|P2|P3", "kind": "positive|negative|edge", "writes": false, "steps": [ {{"do": "goto", "value": "/path"}} ], "check": "",
 "method": "", "path": "", "body": {{}}, "auth": true, "expect": "",
 "question": "", "expected": "", "category": "normal|edge|negative|ambiguous|multiturn|hallucination|security|rag", "manual_steps": ["..."]}}],
 "cannot": [{{"topic": "id", "why": "plain reason"}}]}}
Write at most {n} ideas, the most important first. Be specific to THIS product, never generic."""

API_EXPECT = ("ok", "refuse", "safe", "noauth")
_VAR = re.compile(r"^(\{[^}]*\}|:[A-Za-z_]\w*|\d+|[0-9a-f]{8}-[0-9a-f-]{27,}|[0-9a-f]{16,}|<[^>]*>)$", re.I)


def path_shape(path):
    """A data-call address with its changing parts (ids, {id}, :id) made the same, so /api/notes/12 and /api/notes/{id} match."""
    p = str(path or "").split("?")[0].strip().rstrip("/") or "/"
    return "/".join("{}" if _VAR.match(seg) else seg.lower() for seg in p.split("/"))


def real_endpoint(method, path, endpoints):
    """The listed data call this (method, path) is, or None. endpoints = [(method, path)]."""
    want = (str(method or "").upper(), path_shape(path))
    return next(((m, p) for m, p in endpoints if (m.upper(), path_shape(p)) == want), None)


def ideas(brain, understanding_text, pages, missing_rows, suite_titles, steps_help="", n=20, endpoints=(), checks=None):
    """The AI's extra tests, each checked: a built-in check must exist, a data call must be one the pages really make (never DELETE),
    a scenario needs steps, a question needs text; anything else becomes a manual test case so it is not lost. Topics the AI says
    cannot be tested come back as how="cannot" with the reason."""
    checks = checks or {}
    endpoints = [(str(m).upper(), p) for m, p in endpoints if str(m).upper() != "DELETE"]
    missing = "\n".join(f"{r['id']}: {r['name']}: {r['what']}" for r in missing_rows[:60]) or "(none: think of anything important that is still not tested)"
    r = brain.ask_json(IDEAS_PROMPT.format(understanding=understanding_text[:6000] or "(not known)", pages=pages[:5000], missing=missing, suite="\n".join(f"- {t}" for t in suite_titles[:120]) or "(empty)",
                                           endpoints="\n".join(f"{m} {p}" for m, p in endpoints[:80]) or "(none seen: do not write api tests)",
                                           checks="\n".join(f"{k}: {v}" for k, v in checks.items()) or "(none)",
                                           steps_help=steps_help[:3000], n=n), "You are a thorough, practical QA lead. Specific, never generic. Only real pages, labels and data calls.", timeout=300)
    out = []
    for x in (r.get("ideas") or [])[:n + 5]:
        if not isinstance(x, dict) or not x.get("title"):
            continue
        how = x.get("how") if x.get("how") in ("check", "api", "scenario", "question", "manual") else "manual"
        note = ""
        if how == "check" and x.get("check") not in checks:
            how, note = ("scenario" if x.get("steps") else "manual"), f"no built-in check named '{x.get('check')}'"
        method, path = str(x.get("method") or "GET").upper(), str(x.get("path") or "")
        if how == "api":
            hit = real_endpoint(method, path, endpoints) if method != "DELETE" else None
            if not hit or x.get("expect") not in API_EXPECT:
                how, note = "manual", (f"the data call {method} {path} is not one the pages make" if not hit else "no clear expected answer")
        if how == "scenario" and not [s for s in x.get("steps") or [] if isinstance(s, dict) and s.get("do")]:
            how = "manual"
        if how == "question" and not str(x.get("question") or "").strip():
            how = "manual"
        body = x.get("body") if isinstance(x.get("body"), dict) else {}
        out.append({"topic": str(x.get("topic") or "NEW")[:10], "title": str(x["title"])[:160], "why": str(x.get("why") or "")[:300], "how": how,
                    "priority": x.get("priority") if x.get("priority") in ("P0", "P1", "P2", "P3") else "P2", "kind": x.get("kind") if x.get("kind") in ("positive", "negative", "edge") else "positive",
                    "writes": bool(x.get("writes")) or (how == "api" and method != "GET"), "steps": [s for s in x.get("steps") or [] if isinstance(s, dict) and s.get("do")][:25],
                    "check": x.get("check") if how == "check" else "", "method": method if how == "api" else "", "path": path if how == "api" else "", "body": body if how == "api" else {},
                    "auth": x.get("auth") is not False, "expect": x.get("expect") if how == "api" else "",
                    "question": str(x.get("question") or "")[:500], "expected": str(x.get("expected") or "")[:800], "category": x.get("category") or "normal",
                    "manual_steps": [str(s)[:300] for s in (x.get("manual_steps") or [])][:15] or ([str(x.get("why") or "")[:300]] if how == "manual" and note else []), "note": note})
    for c in r.get("cannot") or []:
        if isinstance(c, dict) and c.get("topic"):
            out.append({"topic": str(c["topic"])[:10], "title": "", "why": str(c.get("why") or "")[:300], "how": "cannot"})
    return out
