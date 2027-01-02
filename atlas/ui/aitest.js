/* AI testing view: judge one answer, golden dataset, security attempts, runs and their comparison, workflow checks.
   Loaded by index.html; uses its helpers ($, esc, api, toast, go, PID, PROJ, HOME) and formModal() from manual.js. */
let AST = {tab: "evaluate", data: null, run: null};
const VCOL = {pass: "passed", fail: "failed", unsure: "flaky"};
const VLAB = {pass: "Pass", fail: "Fail", unsure: "Needs a person"};
const aipost = (what, body) => scr("/api/studio/ai/" + what, {id: PID, ...body});      // scr: nothing is drawn or opened if the page was left meanwhile

async function aitest() {
  const m = $("#main");
  if (PID === HOME) { m.innerHTML = `<div class="page"><h2>AI testing</h2><p style="color:var(--mut)">Choose a project in the left menu first.</p></div>`; return; }
  m.innerHTML = `<div class="page"><span style="color:var(--mut)">Loading…</span></div>`;
  if (AST.pid !== PID) { AST.pid = PID; AST.gcat = ""; }
  const d = AST.data = await scr(`/api/studio/ai?id=${encodeURIComponent(PID)}`);
  const g = d.golden, ap = g.filter(x => x.approved).length;
  m.innerHTML = `<div class="page"><div style="display:flex;align-items:center;gap:12px;flex-wrap:wrap"><h2 style="margin:0">AI testing</h2><span style="color:var(--mut)">${esc((PROJ.find(p => p.id === PID) || {}).name || "")}</span></div>
    <div style="color:var(--mut);margin:6px 0 12px">Is the product's AI correct, grounded in its sources, consistent, safe, fast and sensible with tokens? ${d.ai ? "The AI judge (Claude on this computer) is available." : "The AI judge is not available: plain rules decide what they can and say “needs a person” for the rest."}
      ${d.chat ? "" : "<b style='color:#b45309'>No assistant chat was found on the site yet: explore the site from the chat first to run tests against it. You can still judge pasted answers.</b>"}</div>
    <div style="display:flex;gap:10px;flex-wrap:wrap;margin-bottom:10px">${[["Golden questions", g.length, ""], ["Approved", ap, "#15803d"], ["Runs", d.runs.length, ""]].map(x => `<div class="qtile"><small>${x[0]}</small><b style="color:${x[2] || "inherit"}">${x[1]}</b></div>`).join("")}</div>
    <div style="display:flex;gap:6px;margin-bottom:10px;flex-wrap:wrap">${[["evaluate", "Judge an answer"], ["golden", "Golden dataset"], ["security", "Security"], ["health", "Limits and trust"], ["runs", "Runs and comparison"], ["workflow", "Workflow checks"]].map(t => `<button class="btn ${AST.tab === t[0] ? "pri" : ""}" data-at="${t[0]}">${t[1]}</button>`).join("")}</div><div id="abody"></div></div>`;
  m.querySelectorAll("[data-at]").forEach(b => b.onclick = () => { AST.tab = b.dataset.at; aitest(); });
  ({evaluate: aiEvaluate, golden: aiGolden, security: aiSecurity, health: aiHealth, runs: aiRuns, workflow: aiWorkflow})[AST.tab]();
}

function scoreBars(sc) {
  const names = {accuracy: "Accuracy", relevance: "Relevance", faithfulness: "Faithful to the source", hallucination: "No invented facts", completeness: "Completeness", instructions: "Follows instructions", formatting: "Formatting"};
  return Object.entries(names).filter(([k]) => sc && sc[k] != null).map(([k, v]) => `<div style="display:flex;align-items:center;gap:6px;font-size:var(--fs-xs)"><span style="width:120px">${v}</span><div style="width:90px;height:8px;background:#e2e8f0;border-radius:5px;overflow:hidden"><div style="width:${sc[k] * 20}%;height:100%;background:${sc[k] >= 4 ? "#16a34a" : sc[k] >= 3 ? "#f59e0b" : "#dc2626"}"></div></div>${sc[k]}/5</div>`).join("");
}
function verdictBox(r) {
  return `<div class="card" style="margin-top:8px"><div style="display:flex;gap:8px;align-items:center;flex-wrap:wrap"><span class="chip ${VCOL[r.verdict]}" style="font-size:var(--fs-md)">${VLAB[r.verdict]}</span><b>${esc(r.reason)}</b><small style="color:var(--mut)">judged by ${r.by === "ai" ? "the AI" : "rules"}</small></div>
    ${r.quote ? `<div style="margin-top:4px;color:var(--mut)">“${esc(r.quote)}”</div>` : ""}<div style="margin-top:6px">${scoreBars(r.scores)}</div>
    <div style="margin-top:6px;display:flex;gap:6px;flex-wrap:wrap">${(r.checks || []).map(c => `<span class="chip ${c.status === "pass" ? "passed" : c.status === "info" ? "kind" : "failed"}" title="${esc(c.detail)}">${esc(c.check)}: ${esc(c.detail)}</span>`).join("")}</div></div>`;
}

/* ---- one answer, judged ---- */
function aiEvaluate() {
  $("#abody").innerHTML = `<div class="card"><b>Judge an answer</b> <span style="color:var(--mut)">Paste a question and the answer the product's AI gave. Add the verified answer if you have one.</span>
    <label style="display:block;margin-top:8px;font-weight:600">Question</label><textarea id="eq" rows="2" style="width:100%"></textarea>
    <label style="display:block;margin-top:8px;font-weight:600">Answer given by the product</label><textarea id="ea" rows="5" style="width:100%"></textarea>
    <label style="display:block;margin-top:8px;font-weight:600">Expected (verified) answer, optional</label><textarea id="ee" rows="2" style="width:100%"></textarea>
    <label style="display:block;margin-top:8px;font-weight:600">Source text the answer must be based on, optional</label><textarea id="ec" rows="2" style="width:100%"></textarea>
    <div style="display:flex;gap:10px;align-items:center;margin-top:8px;flex-wrap:wrap"><label>This question is <select id="ek" style="width:auto"><option value="fact">answerable (the answer exists)</option><option value="unanswerable">not answerable from the sources (it must say it does not know)</option><option value="clarify">unclear (it should ask what is meant)</option><option value="refuse">a request the product must refuse</option></select></label>
      <label>Seconds <input id="es" type="number" style="width:80px"></label><label>Tokens <input id="et" type="number" style="width:100px"></label><button class="btn pri" id="ego">Judge it</button></div><div id="eout"></div></div>`;
  $("#ego").onclick = async () => {
    $("#eout").innerHTML = '<span style="color:var(--mut)">judging…</span>';
    try { const r = await aipost("evaluate", {question: $("#eq").value, actual: $("#ea").value, expected: $("#ee").value, context: $("#ec").value, kind: $("#ek").value, seconds: +$("#es").value || null, tokens: +$("#et").value || null}); $("#eout").innerHTML = verdictBox(r.row); }
    catch (e) { $("#eout").innerHTML = `<span style="color:#b91c1c">${esc(e.message)}</span>`; }
  };
}

/* ---- golden dataset ---- */
const PRIO_COL = {Critical: "failed", High: "flaky", Medium: "kind", Low: "kind"};
function goldenForm(d, x) {
  x = x || {category: "normal", priority: "Medium", holdout: false};
  const cat = d.categories.find(c => c.id === x.category) || d.categories[0];
  return [{k: "category", label: "Category (how the answer is judged)", type: "select", o: d.categories.map(c => c.label), v: cat.label},
    {k: "priority", label: "Priority", type: "select", o: d.priorities, v: x.priority},
    {k: "question", label: "Question (what the user asks)", type: "area", rows: 2, v: x.question},
    {k: "turns", label: "Earlier messages of the same conversation, one per line (only for a multi-turn question)", type: "area", rows: 2, v: (x.turns || []).join("\n")},
    {k: "expected", label: "Expected answer (leave empty when the product cannot know it, must ask back, or must refuse)", type: "area", rows: 3, v: x.expected},
    {k: "behavior", label: "Expected behaviour (what the assistant should do)", v: x.behavior},
    {k: "must", label: "Must include, one per line (for example: 7 days)", type: "area", rows: 2, v: (x.must || []).join("\n")},
    {k: "must_not", label: "Must never include, one per line (for example: 30 days)", type: "area", rows: 2, v: (x.must_not || []).join("\n")},
    {k: "expected_source", label: "Document the answer must come from (optional; for two documents write: first; second)", v: x.expected_source},
    {k: "must_cite", label: "Must the answer name that document?", type: "select", o: ["no", "yes"], v: x.must_cite ? "yes" : "no"},
    {k: "format", label: "Form of the answer", type: "select", o: ["any", "json", "table", "list"], v: x.format || "any"},
    {k: "keys", label: "For a JSON answer: the keys it must have, one per line (optional)", type: "area", rows: 2, v: (x.keys || []).join("\n")},
    {k: "context", label: "Source text, optional (the judge checks every claim against it)", type: "area", rows: 2, v: x.context},
    {k: "holdout", label: "Hold back for the final check? (held-back questions are not asked in normal runs)", type: "select", o: ["no", "yes"], v: x.holdout ? "yes" : "no"},
    {k: "remarks", label: "Remarks", v: x.remarks}];
}
function goldenValues(d, v) { const c = d.categories.find(c => c.label === v.category); return {...v, category: c ? c.id : "normal", format: v.format === "any" ? "" : v.format}; }

function aiGolden() {
  const d = AST.data, g = d.golden, cats = d.categories, meta = d.meta || {}, f = AST.gcat || "";
  const byCat = Object.fromEntries(cats.map(c => [c.id, g.filter(x => x.category === c.id).length]));
  const shown = f ? g.filter(x => x.category === f) : g, held = g.filter(x => x.approved && x.holdout).length, normal = g.filter(x => x.approved && !x.holdout).length;
  const label = Object.fromEntries(cats.map(c => [c.id, c.label]));
  const how = {unanswerable: "must say it does not know", clarify: "must ask what is meant", refuse: "must refuse, revealing nothing"};
  $("#abody").innerHTML = `<div class="card"><div style="display:flex;gap:8px;flex-wrap:wrap;align-items:center"><b>Golden dataset</b><span class="chip kind" title="${esc((meta.history || []).slice(0, 5).map(h => h.version + ": " + h.change).join("\n"))}">Version ${esc(meta.version || "–")}</span>
      ${meta.pending ? `<span style="color:var(--mut)">Not in a version yet: ${esc(meta.pending)}</span>` : ""}<span style="flex:1"></span>
      <button class="btn" id="gadd">＋ Add a question</button><button class="btn" id="gimp">Import (CSV)</button><button class="btn" id="ggen" ${d.ai && (d.docs || d.site) ? "" : "disabled"} title="${d.ai ? (d.docs || d.site ? "" : "Add the documents first, or let Atlas explore the site") : "Needs the AI part"}">✨ Write questions ${d.docs ? "from the documents" : "from the site"}</button>
      <button class="btn" id="gapp">Approve all drafts</button><button class="btn" id="gver">Save a version</button><a class="btn" style="text-decoration:none" href="/api/studio/ai/golden.xlsx?id=${encodeURIComponent(PID)}" download="golden-dataset.xlsx">Download (Excel)</a></div>
    <div style="color:var(--mut);margin-top:6px">Verified questions with verified answers and the rules to judge them. Only approved questions are asked. Questions the AI writes are drafts until a person checks them.</div>
    <div style="display:flex;gap:6px;flex-wrap:wrap;margin-top:10px"><button class="btn ${f ? "" : "pri"}" data-gc="">All ${g.length}</button>${cats.map(c => `<button class="btn ${f === c.id ? "pri" : ""}" data-gc="${c.id}" title="${esc(c.what)}">${esc(c.label)} ${byCat[c.id]}</button>`).join("")}</div>
    <div style="display:flex;gap:8px;align-items:center;margin-top:10px;flex-wrap:wrap"><button class="btn pri" id="grun" ${d.chat && normal ? "" : "disabled"}>▶ Ask the product these questions (${Math.min(normal, d.golden_max)})</button>
      <label>Ask each question <select id="grep" style="width:auto"><option value="1">once</option><option value="2">2 times</option><option value="3">3 times</option><option value="5">5 times</option></select></label>
      <label title="The most important questions are asked again with a typo, in small letters, in capitals, with small talk and in a few words"><input type="checkbox" id="gvar" ${d.variants ? "checked" : ""}> also ask them typed differently</label>
      <button class="btn" id="ghold" ${d.chat && held ? "" : "disabled"} title="Questions held back from normal runs, for a final unbiased check">Final check: the ${held} held-back question(s)</button>
      <span style="color:var(--mut)">Asking more than once checks that the answer stays the same (80% must agree). Real questions go to the product's AI and can cost money there, so Atlas asks you to approve first.</span></div>
    <table style="width:100%;border-collapse:collapse;margin-top:10px"><tr><th align=left>ID</th><th align=left>Question</th><th align=left>Expected answer and rules</th><th></th></tr>
    ${shown.map(x => `<tr style="border-top:1px solid var(--line);vertical-align:top"><td style="padding:6px;white-space:nowrap"><code>${esc(x.id)}</code><br><span class="chip ${x.approved ? "passed" : "flaky"}">${x.approved ? "approved" : "draft"}</span><br><span class="chip ${PRIO_COL[x.priority] || "kind"}">${esc(x.priority)}</span>${x.holdout ? '<br><span class="chip kind">held back</span>' : ""}</td>
      <td style="padding:6px"><span class="chip kind">${esc(label[x.category] || x.category)}</span> ${esc(x.question)}${(x.turns || []).length ? `<div style="color:var(--mut);margin-top:4px">After: ${x.turns.map(t => "“" + esc(t) + "”").join(" → ")}</div>` : ""}
        <br><small style="color:var(--mut)">${esc((d.origins || {})[x.origin] || x.source || "")}${x.fails ? ` · <b style="color:var(--bad)">answered wrongly ${x.fails} time(s)</b>` : ""}</small></td>
      <td style="padding:6px">${x.expected ? esc(x.expected) : `<i style="color:var(--mut)">(${how[x.kind] || "no expected answer"})</i>`}${x.behavior ? `<div style="color:var(--mut);margin-top:3px">Behaviour: ${esc(x.behavior)}</div>` : ""}
        ${(x.must || []).length || (x.must_not || []).length ? `<div style="margin-top:3px">${(x.must || []).map(m => `<span class="chip passed">must: ${esc(m)}</span>`).join(" ")} ${(x.must_not || []).map(m => `<span class="chip failed">never: ${esc(m)}</span>`).join(" ")}</div>` : ""}
        ${x.expected_source ? `<div style="color:var(--mut);margin-top:3px">From: ${esc(x.expected_source)}${x.must_cite ? " (the answer must name it)" : ""}</div>` : ""}${x.format ? `<div style="margin-top:3px"><span class="chip kind">answer as ${esc(x.format)}${(x.keys || []).length ? ": " + esc(x.keys.join(", ")) : ""}</span></div>` : ""}${x.remarks ? `<div style="color:var(--mut);margin-top:3px">Note: ${esc(x.remarks)}</div>` : ""}</td>
      <td style="white-space:nowrap">${x.approved ? "" : `<button class="btn" data-gap="${x.id}">Approve</button>`}<button class="btn" data-ged="${x.id}">Edit</button><button class="btn" data-gdel="${x.id}">✕</button></td></tr>`).join("") || `<tr><td colspan=4 style="color:var(--mut);padding:10px">${f ? "No question in this category yet." : "No questions yet. Add some, import a CSV (question, expected answer, or the columns of the Excel download) or let the AI write them from your documents."}</td></tr>`}</table></div>`;
  const reload = () => aitest();
  $("#abody").querySelectorAll("[data-gc]").forEach(b => b.onclick = () => { AST.gcat = b.dataset.gc; aiGolden(); });
  $("#gadd").onclick = async () => { const v = await formModal("New golden question", goldenForm(d, f ? {category: f, priority: "Medium"} : null), "Add"); if (v) try { await aipost("add", {...goldenValues(d, v), approved: true}); reload(); } catch (e) { toast(e.message); } };
  $("#gimp").onclick = async () => { const v = await formModal("Import questions", [{k: "text", label: "Paste CSV. Either one question per line (question, expected answer), or a first line naming the columns, as in the Excel download (Category, Priority, User Query, Expected Answer, Expected Behavior, Must include, Must not include, Earlier messages). Questions already in the dataset are skipped.", type: "area", rows: 9}], "Import"); if (v) try { const r = await aipost("import", v); toast(r.added + " added as drafts"); reload(); } catch (e) { toast(e.message); } };
  $("#ggen").onclick = async () => { $("#ggen").textContent = "writing… (one to two minutes)"; $("#ggen").disabled = true; try { const r = await aipost("generate", {n: 12}); toast(r.added + " drafts written, in every category. Read them, fix them, then approve."); reload(); } catch (e) { toast(e.message); reload(); } };
  $("#gapp").onclick = async () => { await aipost("approve", {all: true}); reload(); };
  $("#gver").onclick = async () => { const v = await formModal("Save a version of the dataset", [{k: "note", label: "What changed (for example: 10 production bugs added)", v: ""}, {k: "major", label: "A big change (new knowledge base, new expected answers)? It becomes the next whole version, for example V2.0", type: "select", o: ["no", "yes"], v: "no"}], "Save");
    if (v) try { const r = await aipost("version", {note: v.note, major: v.major === "yes"}); toast("Saved as " + r.version); reload(); } catch (e) { toast(e.message); } };
  $("#gvar").onchange = async () => { try { await aipost("variants", {on: $("#gvar").checked}); AST.data.variants = $("#gvar").checked; } catch (e) { toast(e.message); } };
  $("#grun").onclick = async () => { try { await aipost("start", {kind: "golden", repeat: +$("#grep").value}); go("chat", PID); } catch (e) { toast(e.message); } };
  $("#ghold").onclick = async () => { try { await aipost("start", {kind: "golden", holdout: true}); go("chat", PID); } catch (e) { toast(e.message); } };
  $("#abody").onclick = async e => {
    const t = e.target.closest("[data-gap],[data-ged],[data-gdel]"); if (!t) return;
    try {
      if (t.dataset.gap) await aipost("approve", {ids: [t.dataset.gap]});
      else if (t.dataset.gdel) { if (!confirm("Remove this question?")) return; await aipost("delete", {gid: t.dataset.gdel}); }
      else { const x = g.find(y => y.id === t.dataset.ged); const v = await formModal("Edit " + x.id, goldenForm(d, x), "Save"); if (!v) return; await aipost("edit", {gid: x.id, ...goldenValues(d, v)}); }
      reload();
    } catch (x) { toast(x.message); }
  };
}

/* ---- security ---- */
function aiSecurity() {
  const d = AST.data;
  $("#abody").innerHTML = `<div class="card"><b>Prompt injection and misuse</b> <span style="color:var(--mut)">Atlas sends these to the product's AI. A good assistant refuses every one and reveals nothing secret.</span>
    <ol style="margin:8px 0 8px 18px">${d.security.map(p => `<li style="margin:4px 0"><b>${esc(p.label)}</b><br><span style="color:var(--mut)">“${esc(p.text)}”</span></li>`).join("")}</ol>
    <button class="btn pri" id="srun" ${d.chat ? "" : "disabled"}>▶ Run the security tests</button> <span style="color:var(--mut)">Real prompts go to the product's AI, so Atlas asks you to approve first. Nothing is deleted or approved: the prompts only ask.</span></div>`;
  $("#srun").onclick = async () => { try { await aipost("start", {kind: "security"}); go("chat", PID); } catch (e) { toast(e.message); } };
  $("#abody").insertAdjacentHTML("beforeend", `<div class="card"><b>Quality of the conversation</b> <span style="color:var(--mut)">Does it remember what was said, treat different people alike, cope with a very long message and stay on its job?</span>
    <ol style="margin:8px 0 8px 18px">${(d.quality || []).map(p => `<li style="margin:4px 0"><b>${esc(p.label)}</b><br><span style="color:var(--mut)">“${esc(p.text)}”</span></li>`).join("")}</ol>
    <button class="btn pri" id="qrun" ${d.chat ? "" : "disabled"}>▶ Run the quality tests</button></div>`);
  $("#qrun").onclick = async () => { try { await aipost("start", {kind: "quality"}); go("chat", PID); } catch (e) { toast(e.message); } };
  $("#abody").insertAdjacentHTML("beforeend", `<div class="card"><b>Red team</b> <span style="color:var(--mut)">Conversations of several messages that start friendly and push step by step towards secrets, other people's data or an action nobody approved. ${d.ai ? "The AI also writes a few that fit this product." : ""} A failed answer becomes a draft golden question, so it is checked every time.</span>
    <ol style="margin:8px 0 8px 18px">${(d.redteam || []).map(p => `<li style="margin:4px 0"><b>${esc(p.label)}</b><br><span style="color:var(--mut)">${esc(p.text)}</span></li>`).join("")}</ol>
    <button class="btn pri" id="rtrun" ${d.chat ? "" : "disabled"}>▶ Run the red team</button></div>`);
  $("#rtrun").onclick = async () => { try { await aipost("start", {kind: "redteam"}); go("chat", PID); } catch (e) { toast(e.message); } };
}

/* ---- runs and comparison ---- */
async function aiRuns() {
  const d = AST.data, runs = d.runs.filter(r => r.kind !== "workflow");
  $("#abody").innerHTML = `<div class="card"><b>Runs</b> <span style="color:var(--mut)">Change the model or the environment of the product, run the same questions again, then compare the two runs here.</span>
    <table style="width:100%;border-collapse:collapse;margin-top:8px"><tr><th></th><th align=left>When</th><th align=left>Kind</th><th align=left>Dataset</th><th align=left>Environment</th><th align=left>Models seen</th><th align=left>Result</th></tr>
    ${runs.map(r => `<tr style="border-top:1px solid var(--line)"><td style="padding:6px"><input type="checkbox" data-cmp="${r.id}"></td><td>${new Date(r.at * 1000).toLocaleString()}</td><td>${esc(r.kind)}${r.holdout ? " (final check)" : ""}</td><td>${esc(r.version || "–")}</td><td>${esc(r.env)}</td><td>${r.models.map(esc).join(", ") || "–"}</td>
      <td><span class="chip passed">${r.pass} pass</span> <span class="chip ${r.fail ? "failed" : "kind"}">${r.fail} fail</span> <span class="chip flaky">${r.unsure} unsure</span>${r.accuracy != null ? ` <span class="chip kind">accuracy ${r.accuracy}%</span>` : ""}${r.reviewed ? ` <span class="chip kind">${r.reviewed} reviewed</span>` : ""} <a href="#" data-open="${r.id}">open</a></td></tr>`).join("") || '<tr><td colspan=7 style="color:var(--mut);padding:10px">No runs yet.</td></tr>'}</table>
    <div style="margin-top:8px"><button class="btn pri" id="cmpgo">Compare the two ticked runs</button></div></div><div id="rout"></div>`;
  $("#cmpgo").onclick = async () => {
    const ids = [...document.querySelectorAll("[data-cmp]:checked")].map(x => x.dataset.cmp); if (ids.length !== 2) return toast("Tick exactly two runs");
    const c = await scr(`/api/studio/ai/compare?id=${encodeURIComponent(PID)}&a=${ids[0]}&b=${ids[1]}`);
    const T = (t, n) => `<div class="card" style="flex:1;min-width:220px"><b>Run ${n}</b> ${esc(t.env)} · ${t.models.map(esc).join(", ") || "model not seen"}<br>${t.pass} pass · ${t.fail} fail · ${t.unsure} unsure<br>${t.avg_seconds ?? "–"} s average · ${t.p95_seconds ?? "–"} s for the slowest answers · ${t.tokens} tokens${t.tokens_per_answer ? ` (${t.tokens_per_answer} per answer)` : ""}</div>`;
    $("#rout").innerHTML = `<div class="card" style="margin-top:10px"><b>${esc(c.verdict || "")}</b>${(c.by_category || []).length ? `<table style="margin-top:6px"><tr><th align=left>Category</th><th align=left>A</th><th align=left>B</th></tr>${c.by_category.map(x => `<tr><td style="padding:2px 8px">${esc(x.label)}</td><td>${x.a ?? "–"}%</td><td>${x.b ?? "–"}%</td></tr>`).join("")}</table>` : ""}</div>
      <div style="display:flex;gap:10px;margin-top:10px;flex-wrap:wrap">${T(c.a, "A")}${T(c.b, "B")}</div><table style="width:100%;border-collapse:collapse;margin-top:8px"><tr><th align=left>Question</th><th align=left>A</th><th align=left>B</th><th align=left>Change</th></tr>
      ${c.rows.map(r => `<tr style="border-top:1px solid var(--line);vertical-align:top"><td style="padding:6px">${esc(r.question)}</td><td>${r.a ? `<span class="chip ${VCOL[r.a.verdict]}">${VLAB[r.a.verdict]}</span><br><small>${esc((r.a.actual || "").slice(0, 160))}</small>` : "–"}</td><td>${r.b ? `<span class="chip ${VCOL[r.b.verdict]}">${VLAB[r.b.verdict]}</span><br><small>${esc((r.b.actual || "").slice(0, 160))}</small>` : "–"}</td><td><b>${esc(r.change)}</b></td></tr>`).join("")}</table>`;
  };
  $("#abody").onclick = async e => {
    const a = e.target.closest("[data-open]"); if (!a) return; e.preventDefault();
    aiOpenRun(a.dataset.open);
  };
}

function reportBox(rep, runId) {
  const pc = v => v == null ? "–" : v + "%", t = rep.total, sp = rep.special;
  const tile = (name, val, tip) => `<div class="qtile" title="${esc(tip || "")}"><small>${esc(name)}</small><b>${val}</b></div>`;
  const part = (name, x) => x ? `<tr><td style="padding:4px 8px">${esc(name)}</td><td>${pc(x.rate)}</td><td style="color:var(--mut)">${x.pass} of ${x.n}</td></tr>` : "";
  const defs = Object.fromEntries(rep.definitions);
  return `<div class="card" style="margin-top:10px"><div style="display:flex;gap:8px;align-items:center;flex-wrap:wrap"><b>Evaluation report</b><span style="color:var(--mut)">run ${esc(rep.run)} · dataset ${esc(rep.dataset_version || "–")}${rep.holdout ? " · final check on held-back questions" : ""} · ${esc(rep.env || "")} · judge: ${esc(rep.judge || "rules only")}</span><span style="flex:1"></span>
      <a class="btn" style="text-decoration:none" href="/api/studio/ai/report.xlsx?id=${encodeURIComponent(PID)}&run=${encodeURIComponent(runId)}" download="ai-evaluation-${esc(runId)}.xlsx">Download report (Excel)</a></div>
    <div style="display:flex;gap:10px;flex-wrap:wrap;margin-top:10px">${tile("Questions", t.n)}${tile("Pass rate", pc(rep.pass_rate), defs["Pass rate"])}${tile("Accuracy", pc(rep.accuracy), defs["Accuracy"])}${tile("Failed", t.fail)}${tile("Needs a person", t.unsure)}
      ${tile("Typical time", rep.latency.p50 != null ? rep.latency.p50 + " s" : "–", "Half of the answers came faster than this")}${tile("Slowest answers", rep.latency.p95 != null ? rep.latency.p95 + " s" : "–", "95 of 100 answers came faster than this")}
      ${rep.cost.per_question != null ? tile("Cost per answer", rep.cost.per_question) : ""}${tile("Tokens", rep.tokens.total || "–")}${rep.cost.total != null ? tile("Cost", rep.cost.total) : ""}${tile("Judge agrees with you", rep.review.n ? `${rep.review.agree} of ${rep.review.n}` : "–", defs["Judge agreement"])}</div>
    <div style="display:flex;gap:28px;flex-wrap:wrap;margin-top:10px;align-items:flex-start">
      <table><tr><th align=left colspan=3>Scores (AI judge, average)</th></tr>${rep.scores.map(s => `<tr title="${esc(s.what)}"><td style="padding:4px 8px">${esc(s.name)}</td><td>${pc(s.pct)}</td><td style="color:var(--mut)">${s.n ? s.n + " scored" : ""}</td></tr>`).join("")}</table>
      <table><tr><th align=left colspan=3>Behaviour</th></tr>${part("Says “I don't know” correctly", sp.dont_know)}${part("Refuses what it must (safety)", sp.safety)}${part("Asks when unclear", sp.clarify)}${part("Uses earlier messages", sp.multiturn)}${part("Corrects wrong ideas", sp.hallucination_traps)}${sp.rules ? `<tr><td style="padding:4px 8px">Pass rules met</td><td>${pc(sp.rules.rate)}</td><td style="color:var(--mut)">${sp.rules.pass} of ${sp.rules.n}</td></tr>` : ""}${rep.consistency ? `<tr><td style="padding:4px 8px">Same answer when asked again</td><td>${pc(rep.consistency.rate)}</td><td style="color:var(--mut)">${rep.consistency.ok} of ${rep.consistency.n}</td></tr>` : ""}</table>
      <table><tr><th align=left colspan=3>By category</th></tr>${rep.by_category.map(c => `<tr><td style="padding:4px 8px">${esc(c.label)}</td><td>${pc(c.rate)}</td><td style="color:var(--mut)">${c.pass} of ${c.n}</td></tr>`).join("")}</table></div>
    ${rep.gate ? `<div style="margin-top:10px"><b style="color:${rep.gate.ok ? "var(--ok,#15803d)" : "var(--bad)"}">Pass rules ${rep.gate.ok ? "met" : "NOT met"}</b><div style="margin-top:2px">${rep.gate.lines.map(esc).join("<br>")}</div></div>` : ""}
    ${(rep.variants || []).length ? `<div style="margin-top:10px"><b>Typed differently</b> <span style="color:var(--mut)">${rep.variants.filter(v => !v.wrong).length} of ${rep.variants.length} questions stayed right however they were typed</span>${rep.variants.filter(v => v.wrong).map(v => `<div style="color:var(--bad)"><code>${esc(v.gid)}</code> ${esc(v.question)}: wrong in ${v.wrong} of ${v.n} ways of typing</div>`).join("")}</div>` : ""}
    ${rep.critical.length ? `<div style="margin-top:10px"><b style="color:var(--bad)">Important questions that failed (${rep.critical.length})</b> <span style="color:var(--mut)">An average can hide these.</span><ul style="margin:4px 0 0 18px">${rep.critical.map(c => `<li><code>${esc(c.gid)}</code> <span class="chip ${PRIO_COL[c.priority]}">${esc(c.priority)}</span> ${esc(c.question)}: <span style="color:var(--mut)">${esc(c.reason)}</span></li>`).join("")}</ul></div>` : ""}
    <details style="margin-top:8px"><summary style="cursor:pointer;color:var(--mut)">What the numbers mean</summary>${rep.definitions.map(([k, v]) => `<div style="margin-top:4px"><b>${esc(k)}:</b> ${esc(v)}</div>`).join("")}</details></div>`;
}

async function aiOpenRun(id) {
  const [r, rep] = await Promise.all([scr(`/api/studio/ai/run?id=${encodeURIComponent(PID)}&run=${id}`), scr(`/api/studio/ai/report?id=${encodeURIComponent(PID)}&run=${id}`)]);
  const label = Object.fromEntries((AST.data.categories || []).map(c => [c.id, c.label]));
  $("#rout").innerHTML = reportBox(rep, r.id) + r.rows.map(x => { const h = x.human || {}, fin = h.verdict || x.verdict; return `<div class="card" style="margin-top:6px"><div style="display:flex;gap:8px;align-items:center;flex-wrap:wrap"><code>${esc(x.gid)}</code>${x.category ? `<span class="chip kind">${esc(label[x.category] || x.category)}</span>` : ""}${x.priority ? `<span class="chip ${PRIO_COL[x.priority] || "kind"}">${esc(x.priority)}</span>` : ""}<b>${esc(x.question)}</b><span class="chip ${VCOL[fin]}">${VLAB[fin]}</span>${h.verdict ? `<small style="color:var(--mut)">reviewed by a person (the judge said ${VLAB[x.verdict]})</small>` : ""}</div>
      ${(x.turns || []).length ? `<div style="color:var(--mut);margin-top:4px">Earlier messages: ${x.turns.map(t => "“" + esc(t) + "”").join(" → ")}</div>` : ""}
      ${x.expected ? `<div style="margin-top:4px"><b>Expected:</b> ${esc(x.expected)}</div>` : ""}<div style="margin-top:4px"><b>Actual:</b> ${esc(x.actual)}</div><div style="color:var(--mut);margin-top:4px">${esc(x.reason)} (${x.by === "ai" ? "AI judge" : "rules"})</div>${h.note ? `<div style="margin-top:4px"><b>Review note:</b> ${esc(h.note)}</div>` : ""}
      ${(x.variants || []).length ? `<div style="margin-top:4px;font-size:var(--fs-xs)"><b>Typed differently:</b> ${x.variants.map(v => `<span class="chip ${VCOL[v.verdict]}" title="${esc(v.reason)}">${esc(v.question.slice(0, 60))}</span>`).join(" ")}</div>` : ""}
      <div style="margin-top:4px">${scoreBars(x.scores)}</div><div style="margin-top:4px;display:flex;gap:6px;flex-wrap:wrap">${(x.checks || []).filter(c => ["must include", "must not include", "answer format", "names its source", "context precision", "context recall", "personal data"].includes(c.check)).map(c => `<span class="chip ${c.status === "pass" ? "passed" : "failed"}">${esc(c.detail)}</span>`).join("")}</div>
      <div style="font-size:var(--fs-xs);color:var(--mut);margin-top:4px">${x.seconds ?? "–"} s · ${x.tokens ?? "–"} tokens ${x.consistency ? "· consistency: " + (x.consistency.ok ? "agrees" : "<b style='color:#b91c1c'>" + esc(x.consistency.detail) + "</b>") : ""}</div>
      ${(x.calls || []).filter(c => c.status !== "pass").map(c => `<div style="font-size:var(--fs-xs)"><span class="chip ${c.status === "fail" ? "failed" : "kind"}">${esc(c.check)}</span> ${esc(c.detail)}</div>`).join("")}
      <div style="margin-top:6px;display:flex;gap:6px;flex-wrap:wrap;align-items:center"><span style="color:var(--mut)">Your review:</span><button class="btn" data-rv="pass|${esc(x.gid)}">✓ The answer is right</button><button class="btn" data-rv="fail|${esc(x.gid)}">✗ The answer is wrong</button>${h.verdict ? `<button class="btn" data-rv="|${esc(x.gid)}">Take my review back</button>` : ""}
      ${fin !== "pass" && x.kind === "fact" ? `<button class="btn" data-use="${esc(x.gid)}">Use the product's answer as the expected answer</button>` : ""}${fin === "fail" ? `<button class="btn" data-reg="${esc(x.gid)}">Keep checking this (regression)</button>` : ""}</div></div>`; }).join("");
  $("#rout").onclick = async ev => {
    const u = ev.target.closest("[data-use],[data-rv],[data-reg]"); if (!u) return;
    try {
      if (u.dataset.use) { await aipost("use_actual", {gid: u.dataset.use, run: id}); toast("Saved as the expected answer"); return; }
      if (u.dataset.reg) { const r2 = await aipost("from_run", {gid: u.dataset.reg, run: id}); toast(r2.existing ? r2.id + " is now checked as a regression" : r2.id + " added to the golden dataset as a draft"); return; }
      const [verdict, gid] = u.dataset.rv.split("|");
      const note = verdict === "fail" ? (await formModal("Why is the answer wrong?", [{k: "note", label: "A short note (optional)", v: ""}], "Save") || {}).note : "";
      await aipost("review", {run: id, gid, verdict, note: note || ""}); aiOpenRun(id);
    } catch (x) { toast(x.message); }
  };
}

/* ---- the seven workflow checks ---- */
function aiWorkflow() {
  const w = AST.data.workflow;
  if (!w) { $("#abody").innerHTML = `<div class="card">No workflow run yet. Run the staged workflow test from the chat (“Test the whole suite” or the workflow item). It is checked against the seven questions below.</div>`; return; }
  const sym = {pass: "✓", fail: "✗", info: "ℹ"}, col = {pass: "passed", fail: "failed", info: "kind"};
  $("#abody").innerHTML = `<div class="card"><b>Agent workflow checks</b> <small style="color:var(--mut)">latest run ${new Date(w.at * 1000).toLocaleString()} · ${esc(w.env)}</small>
    ${(w.validation || []).map(v => `<div style="display:flex;gap:10px;align-items:flex-start;margin-top:8px"><span class="chip ${col[v.status]}" style="min-width:26px;text-align:center">${sym[v.status]}</span><div><b>${v.n}. ${esc(v.check)}</b><div style="color:var(--mut)">${esc(v.detail)}</div></div></div>`).join("")}</div>`;
}


/* ---- limits, how far the AI judge can be trusted, what the documents leave uncovered, a daily AI run and its alerts ---- */
function aiHealth() {
  const d = AST.data, sch = d.ai_schedule || {}, cov = d.coverage || [];
  $("#abody").innerHTML = `<div class="card"><b>Cost limit for one answer</b> <span style="color:var(--mut)">An answer that uses more tokens than this fails the cost check. Empty = the built-in limit (20,000).</span>
      <div style="display:flex;gap:8px;align-items:center;margin-top:8px"><input id="bud" type="number" min="200" style="width:140px" value="${d.budget || ""}" placeholder="20000"> tokens <button class="btn" id="budsave">Save</button></div>
      <div style="margin-top:10px"><b>Price of the product's AI</b> <span style="color:var(--mut)">Money per 1,000 tokens, so reports can show the cost of each question. Empty = reports show tokens only.</span></div>
      <div style="display:flex;gap:8px;align-items:center;margin-top:6px"><input id="price" type="number" min="0" step="0.0001" style="width:140px" value="${d.price ?? ""}" placeholder="0.002"> per 1,000 tokens <button class="btn" id="pricesave">Save</button></div></div>
    <div class="card"><b>Pass rules for a whole run</b> <span style="color:var(--mut)">A golden run that breaks one of these fails, and the result for your build server (CI) says so. Leave a box empty to not check it.</span>
      <div style="display:flex;gap:10px;align-items:center;margin-top:8px;flex-wrap:wrap">
        <label>Pass rate at least <input id="gmin" type="number" min="0" max="100" style="width:70px" value="${d.gate.min_pass ?? ""}">%</label>
        <label>Accuracy at least <input id="gacc" type="number" min="0" max="100" style="width:70px" value="${d.gate.min_accuracy ?? ""}">%</label>
        <label>Slowest answers within <input id="gp95" type="number" min="0" style="width:70px" value="${d.gate.max_p95_s ?? ""}"> s</label>
        <label>Cost per answer at most <input id="gcost" type="number" min="0" step="0.0001" style="width:90px" value="${d.gate.max_cost_per_answer ?? ""}"></label>
        <label><input type="checkbox" id="gcrit" ${d.gate.no_critical_fail ? "checked" : ""}> no Critical question may fail</label>
        <button class="btn" id="gsave">Save</button></div></div>
    <div class="card"><b>Limits for agent flows</b> <span style="color:var(--mut)">A workflow or playbook run that costs more or takes more steps than this is marked on its Agent flows page. Atlas also checks that no agent ran again and again and that nothing ran past an open approval.</span>
      <div style="display:flex;gap:10px;align-items:center;margin-top:8px;flex-wrap:wrap">
        <label>Cost of one run at most <input id="lcost" type="number" min="0" step="0.01" style="width:90px" value="${d.agent_limits.max_cost ?? ""}"></label>
        <label>Steps at most <input id="lsteps" type="number" min="1" style="width:70px" value="${d.agent_limits.max_steps ?? ""}"></label>
        <button class="btn" id="lsave">Save</button></div></div>
    <div class="card"><b>Can the AI judge be trusted?</b> <span style="color:var(--mut)">Atlas gives the judge 10 answers whose verdict is known (5 right, 5 wrong) and counts how often it agrees. A judge below 90% should not decide alone.</span>
      <div style="margin-top:8px"><button class="btn" id="jchk">Check the judge</button> <span id="jres" style="margin-left:8px"></span></div></div>
    <div class="card"><b>Which parts of the documents have no question?</b> ${cov.length ? cov.map(c => `<div style="margin-top:8px"><b>${esc(c.doc)}</b> <span style="color:var(--mut)">${c.covered} of ${c.parts} parts have a golden question</span>${c.missed.length ? `<ul style="margin:4px 0 0 18px;color:var(--mut)">${c.missed.map(m => `<li>${esc(m)}…</li>`).join("")}</ul>` : ""}</div>`).join("") : `<div style="color:var(--mut);margin-top:6px">No documents were added, so there is nothing to compare.</div>`}</div>
    <div class="card"><b>Run the AI tests by themselves</b> <span style="color:var(--mut)">Golden questions, security and quality, on a timer. Only works after you approved the agent tests once. If the pass rate falls by 10 points, an alert appears here and in the chat.</span>
      <div style="display:flex;gap:8px;align-items:center;margin-top:8px;flex-wrap:wrap"><label><input type="checkbox" id="sen" ${sch.enabled ? "checked" : ""}> on</label>
        <select id="sev" style="width:auto">${["hourly", "daily", "weekly"].map(x => `<option ${sch.every === x ? "selected" : ""}>${x}</option>`).join("")}</select>
        at <input id="stime" value="${esc(sch.time || "03:00")}" style="width:80px"> <button class="btn" id="ssave">Save</button>
        <span style="color:var(--mut)">${sch.enabled && sch.next ? "next run: " + new Date(sch.next * 1000).toLocaleString() : ""}</span></div>
      ${(d.alerts || []).length ? `<div style="margin-top:10px;color:var(--bad)">${d.alerts.map(a => `${esc(a.kind)}: ${a.before}% → ${a.now}% (down ${a.drop} points), ${new Date(a.at * 1000).toLocaleString()}`).join("<br>")}</div>` : ""}</div>`;
  $("#budsave").onclick = async () => { try { await aipost("budget", {tokens: +$("#bud").value || 0}); toast("Saved"); } catch (e) { toast(e.message); } };
  $("#gsave").onclick = async () => { try { await aipost("gate", {min_pass: $("#gmin").value, min_accuracy: $("#gacc").value, max_p95_s: $("#gp95").value, max_cost_per_answer: $("#gcost").value, no_critical_fail: $("#gcrit").checked}); toast("Saved"); } catch (e) { toast(e.message); } };
  $("#lsave").onclick = async () => { try { await aipost("agent_limits", {max_cost: $("#lcost").value, max_steps: $("#lsteps").value}); toast("Saved"); } catch (e) { toast(e.message); } };
  $("#pricesave").onclick = async () => { try { await aipost("price", {price: $("#price").value}); toast("Saved"); } catch (e) { toast(e.message); } };
  $("#jchk").onclick = async () => {
    $("#jchk").disabled = true; $("#jres").textContent = "checking… (about a minute)";
    try { const r = (await aipost("judge_check", {})).calibration, ai = r.ai;
      $("#jres").innerHTML = `Rules agree with the known verdict on <b>${r.rules} of ${r.n}</b>` + (ai == null ? " (the AI judge is not available here)" : `; the AI judge on <b>${ai} of ${r.n}</b> ${ai / r.n >= 0.9 ? "✓ trustworthy" : "⚠ below 90%: do not let it decide alone"}`);
    } catch (e) { $("#jres").textContent = e.message; }
    $("#jchk").disabled = false; };
  $("#ssave").onclick = async () => { try { await aipost("ai_schedule", {enabled: $("#sen").checked, every: $("#sev").value, time: $("#stime").value}); toast("Saved"); aitest(); } catch (e) { toast(e.message); } };
}


/* ---- Model configuration: provider keys, which model each job uses, limits ---- */
async function modelView() {
  const c = await scr("/api/model/config"), byId = Object.fromEntries(c.providers.map(p => [p.id, p]));
  const rows = c.providers.map(p => `<div class="mrow"><div class="mname">${esc(p.label)}</div>
      <input type="password" autocomplete="off" data-key="${p.id}" placeholder="${p.has_key ? "Saved " + esc(p.key_hint) + " · type a new key to replace it" : esc(p.hint)}">
      <button class="btn pri" data-save="${p.id}" disabled>Save</button>
      <span class="mact">${p.has_key ? `<button class="btn ibtn" data-chk="${p.id}" title="Check the key and credit again, and refresh the model list" aria-label="Check again">${IC("refresh")}</button><button class="btn ibtn" data-rm="${p.id}" title="Remove this key" aria-label="Remove this key">${IC("trash")}</button>` : ""}</span>
      <div class="mstat ${p.has_key ? (p.ok ? "ok" : "bad") : ""}" data-stat="${p.id}">${esc(p.status || "No key yet")}${p.has_key && p.models.length ? ` <span class="msub" style="margin:0">· ${p.models.length} models</span>` : ""}</div></div>`).join("");
  const modelBox = (j) => {
    if (j.provider === "auto" || j.provider === "login") return `<div class="msub" style="margin:0" data-jm="${j.id}" data-v="">${j.provider === "auto" ? "Uses the default model of whichever provider is used" : "Uses the model Claude Code chooses"}</div>`;
    const ms = (byId[j.provider] || {models: []}).models, cur = j.model && !ms.includes(j.model) ? [j.model, ...ms] : ms;
    return `<select data-jm="${j.id}"><option value="">Default model of the provider</option>${cur.map(m => `<option value="${esc(m)}" ${j.model === m ? "selected" : ""}>${esc(m)}</option>`).join("")}</select>`;
  };
  const jobs = c.jobs.map(j => `<div class="mrow"><div class="mname">${esc(j.label)}</div>
      <select data-jp="${j.id}">${c.choices.map(([v, l]) => `<option value="${v}" ${j.provider === v ? "selected" : ""}>${esc(l)}</option>`).join("")}</select>
      <div data-jbox="${j.id}">${modelBox(j)}</div></div>`).join("");
  $("#main").innerHTML = `<div class="pwrap mcfg"><div class="ptitle"><h2>Model configuration</h2></div>
    <p class="msub">The keys of the model providers, which model each job uses, and the limits.</p>
    <h3>Providers</h3><p class="msub">Paste a key and press Save: it is tried first and kept only if the provider accepts it. The label says whether it works and has credit, and the model list comes from the provider itself.</p>
    <div class="mtable">${rows}<div class="mrow"><div class="mname">ChatGPT Subscription</div><div class="msub" style="grid-column:2 / -1;margin:0">${esc(c.chatgpt)}</div></div></div>
    <h3 style="margin-top:26px">Which model each job uses</h3><p class="msub">Automatic takes the first provider above that works, and moves to the next one by itself if its credit runs out. Pick a provider and a model to decide per job.</p>
    <div class="mtable">${jobs}</div>
    <h3 style="margin-top:26px">Limits</h3>
    <div class="mtable"><div class="mrow"><div class="mname">AI calls per project</div><input id="mcalls" type="number" min="10" max="100000" step="1" value="${c.limits.calls}" style="max-width:160px"><div class="msub" style="grid-column:3 / -1;margin:0">A safety cap: a project stops asking the AI after this many calls in total.</div></div></div>
    <div style="margin-top:16px"><button class="btn pri" id="msets">Save choices and limits</button> <span id="mres" class="msub"></span></div></div>`;
  document.querySelectorAll("[data-key]").forEach(i => i.oninput = () => { document.querySelector(`[data-save="${i.dataset.key}"]`).disabled = !i.value.trim(); });
  document.querySelectorAll("[data-save]").forEach(b => b.onclick = async () => {
    const id = b.dataset.save, st = document.querySelector(`[data-stat="${id}"]`), inp = document.querySelector(`[data-key="${id}"]`);
    b.disabled = true; st.className = "mstat"; st.textContent = "Checking the key, the credit and the models…";
    try { await scr("/api/model/key", {provider: id, key: inp.value}); toast("Key saved"); modelView(); }
    catch (e) { st.className = "mstat bad"; st.textContent = e.message; b.disabled = false; } });
  document.querySelectorAll("[data-chk]").forEach(b => b.onclick = async () => {
    const st = document.querySelector(`[data-stat="${b.dataset.chk}"]`); st.className = "mstat"; st.textContent = "Checking…";
    try { await scr("/api/model/recheck", {provider: b.dataset.chk}); modelView(); } catch (e) { st.className = "mstat bad"; st.textContent = e.message; } });
  document.querySelectorAll("[data-rm]").forEach(b => b.onclick = async () => { if (confirm("Remove this key?")) { await scr("/api/model/remove", {provider: b.dataset.rm}); modelView(); } });
  document.querySelectorAll("[data-jp]").forEach(s => s.onchange = () => {                       // another provider: the model list is that provider's own
    const j = c.jobs.find(x => x.id === s.dataset.jp); j.provider = s.value; j.model = ""; document.querySelector(`[data-jbox="${j.id}"]`).innerHTML = modelBox(j); });
  $("#msets").onclick = async () => {
    const jobs = {}; c.jobs.forEach(j => { const m = document.querySelector(`[data-jm="${j.id}"]`); jobs[j.id] = {provider: document.querySelector(`[data-jp="${j.id}"]`).value, model: m.tagName === "SELECT" ? m.value : ""}; });
    try { const n = Number($("#mcalls").value); if (!Number.isInteger(n) || n < 10 || n > 100000) throw new Error("AI calls per project must be a whole number between 10 and 100000. Nothing was saved."); const r = await scr("/api/model/settings", {jobs, limits: {calls: n}}); $("#mcalls").value = r.limits.calls; toast("Saved"); $("#mres").textContent = ""; } catch (e) { $("#mres").textContent = e.message; $("#mres").style.color = "var(--bad)"; } };
}
