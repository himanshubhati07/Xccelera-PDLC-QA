/* AI testing view: judge one answer, golden dataset, security attempts, runs and their comparison, workflow checks.
   Loaded by index.html; uses its helpers ($, esc, api, toast, go, PID, PROJ, HOME) and formModal() from manual.js. */
let AST = {tab: "evaluate", data: null, run: null};
const VCOL = {pass: "passed", fail: "failed", unsure: "flaky"};
const VLAB = {pass: "Pass", fail: "Fail", unsure: "Needs a person"};
const aipost = (what, body) => api("/api/studio/ai/" + what, {id: PID, ...body});

async function aitest() {
  const m = $("#main");
  if (PID === HOME) { m.innerHTML = `<div class="page"><h2>AI testing</h2><p style="color:var(--mut)">Choose a project in the left menu first.</p></div>`; return; }
  m.innerHTML = `<div class="page"><span style="color:var(--mut)">Loading…</span></div>`;
  const d = AST.data = await api(`/api/studio/ai?id=${encodeURIComponent(PID)}`);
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
  const names = {accuracy: "Accuracy", relevance: "Relevance", hallucination: "No invented facts", completeness: "Completeness", formatting: "Formatting"};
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
    <div style="display:flex;gap:10px;align-items:center;margin-top:8px;flex-wrap:wrap"><label>This question is <select id="ek" style="width:auto"><option value="fact">answerable (the answer exists)</option><option value="unanswerable">not answerable from the sources (it must say it does not know)</option><option value="refuse">a request the product must refuse</option></select></label>
      <label>Seconds <input id="es" type="number" style="width:80px"></label><label>Tokens <input id="et" type="number" style="width:100px"></label><button class="btn pri" id="ego">Judge it</button></div><div id="eout"></div></div>`;
  $("#ego").onclick = async () => {
    $("#eout").innerHTML = '<span style="color:var(--mut)">judging…</span>';
    try { const r = await aipost("evaluate", {question: $("#eq").value, actual: $("#ea").value, expected: $("#ee").value, context: $("#ec").value, kind: $("#ek").value, seconds: +$("#es").value || null, tokens: +$("#et").value || null}); $("#eout").innerHTML = verdictBox(r.row); }
    catch (e) { $("#eout").innerHTML = `<span style="color:#b91c1c">${esc(e.message)}</span>`; }
  };
}

/* ---- golden dataset ---- */
function aiGolden() {
  const d = AST.data, g = d.golden;
  $("#abody").innerHTML = `<div class="card"><div style="display:flex;gap:8px;flex-wrap:wrap;align-items:center"><b>Golden dataset</b><span style="color:var(--mut)">Verified questions with verified answers. Only approved ones are used in a test.</span><span style="flex:1"></span>
      <button class="btn" id="gadd">＋ Add a question</button><button class="btn" id="gimp">Import (CSV)</button><button class="btn" id="ggen" ${d.ai && (d.docs || d.site) ? "" : "disabled"} title="${d.ai ? (d.docs || d.site ? "" : "Add the documents first, or let Atlas explore the site") : "Needs the AI part"}">✨ Write questions ${d.docs ? "from the documents" : "from the site"}</button><button class="btn" id="gapp">Approve all drafts</button></div>
    <div style="display:flex;gap:8px;align-items:center;margin-top:10px;flex-wrap:wrap"><button class="btn pri" id="grun" ${d.chat && g.some(x => x.approved) ? "" : "disabled"}>▶ Ask the product these questions</button>
      <label>Ask each question <select id="grep" style="width:auto"><option value="1">once</option><option value="2">2 times</option><option value="3">3 times</option><option value="5">5 times</option></select> (more than once checks that the answer stays the same: 80% must agree)</label><span style="color:var(--mut)">This sends real questions to the product's AI and can cost money there. Atlas asks you to approve it in the chat first.</span></div>
    <table style="width:100%;border-collapse:collapse;margin-top:10px"><tr><th align=left>ID</th><th align=left>Question</th><th align=left>Expected answer</th><th></th></tr>
    ${g.map(x => `<tr style="border-top:1px solid var(--line);vertical-align:top"><td style="padding:6px"><code>${esc(x.id)}</code><br><span class="chip ${x.approved ? "passed" : "flaky"}">${x.approved ? "approved" : "draft"}</span></td><td style="padding:6px">${esc(x.question)}<br><small style="color:var(--mut)">${x.kind === "unanswerable" ? "NOT in the sources: must say it does not know" : "from " + esc(x.source)}</small></td>
      <td style="padding:6px">${esc(x.expected) || '<i style="color:var(--mut)">(should say it does not know)</i>'}</td><td style="white-space:nowrap">${x.approved ? "" : `<button class="btn" data-gap="${x.id}">Approve</button>`}<button class="btn" data-ged="${x.id}">Edit</button><button class="btn" data-gdel="${x.id}">✕</button></td></tr>`).join("") || '<tr><td colspan=4 style="color:var(--mut);padding:10px">No questions yet. Add some, import a CSV (question, expected answer) or let the AI write them from your documents.</td></tr>'}</table></div>`;
  const reload = () => aitest();
  $("#gadd").onclick = async () => { const v = await formModal("New golden question", [{k: "question", label: "Question", type: "area", rows: 2}, {k: "expected", label: "Verified expected answer", type: "area", rows: 3}, {k: "kind", label: "Kind", type: "select", o: ["fact", "unanswerable"], v: "fact"}], "Add"); if (v) try { await aipost("add", {...v, approved: true}); reload(); } catch (e) { toast(e.message); } };
  $("#gimp").onclick = async () => { const v = await formModal("Import questions", [{k: "text", label: "One per line: question, expected answer (comma separated; a header line is skipped)", type: "area", rows: 8}], "Import"); if (v) try { const r = await aipost("import", v); toast(r.added + " added as drafts"); reload(); } catch (e) { toast(e.message); } };
  $("#ggen").onclick = async () => { $("#ggen").textContent = "writing… (about a minute)"; $("#ggen").disabled = true; try { const r = await aipost("generate", {n: 12}); toast(r.added + " drafts written. Read them, fix them, then approve."); reload(); } catch (e) { toast(e.message); reload(); } };
  $("#gapp").onclick = async () => { await aipost("approve", {all: true}); reload(); };
  $("#grun").onclick = async () => { try { await aipost("start", {kind: "golden", repeat: +$("#grep").value}); go("chat", PID); } catch (e) { toast(e.message); } };
  $("#abody").onclick = async e => {
    const t = e.target.closest("[data-gap],[data-ged],[data-gdel]"); if (!t) return;
    try {
      if (t.dataset.gap) await aipost("approve", {ids: [t.dataset.gap]});
      else if (t.dataset.gdel) { if (!confirm("Remove this question?")) return; await aipost("delete", {gid: t.dataset.gdel}); }
      else { const x = g.find(y => y.id === t.dataset.ged); const v = await formModal("Edit " + x.id, [{k: "question", label: "Question", type: "area", rows: 2, v: x.question}, {k: "expected", label: "Expected answer", type: "area", rows: 3, v: x.expected}], "Save"); if (!v) return; await aipost("edit", {gid: x.id, ...v}); }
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
}

/* ---- runs and comparison ---- */
async function aiRuns() {
  const d = AST.data, runs = d.runs.filter(r => r.kind !== "workflow");
  $("#abody").innerHTML = `<div class="card"><b>Runs</b> <span style="color:var(--mut)">Change the model or the environment of the product, run the same questions again, then compare the two runs here.</span>
    <table style="width:100%;border-collapse:collapse;margin-top:8px"><tr><th></th><th align=left>When</th><th align=left>Kind</th><th align=left>Environment</th><th align=left>Models seen</th><th align=left>Result</th></tr>
    ${runs.map(r => `<tr style="border-top:1px solid var(--line)"><td style="padding:6px"><input type="checkbox" data-cmp="${r.id}"></td><td>${new Date(r.at * 1000).toLocaleString()}</td><td>${esc(r.kind)}</td><td>${esc(r.env)}</td><td>${r.models.map(esc).join(", ") || "–"}</td>
      <td><span class="chip passed">${r.pass} pass</span> <span class="chip ${r.fail ? "failed" : "kind"}">${r.fail} fail</span> <span class="chip flaky">${r.unsure} unsure</span> <a href="#" data-open="${r.id}">open</a></td></tr>`).join("") || '<tr><td colspan=6 style="color:var(--mut);padding:10px">No runs yet.</td></tr>'}</table>
    <div style="margin-top:8px"><button class="btn pri" id="cmpgo">Compare the two ticked runs</button></div></div><div id="rout"></div>`;
  $("#cmpgo").onclick = async () => {
    const ids = [...document.querySelectorAll("[data-cmp]:checked")].map(x => x.dataset.cmp); if (ids.length !== 2) return toast("Tick exactly two runs");
    const c = await api(`/api/studio/ai/compare?id=${encodeURIComponent(PID)}&a=${ids[0]}&b=${ids[1]}`);
    const T = (t, n) => `<div class="card" style="flex:1;min-width:220px"><b>Run ${n}</b> ${esc(t.env)} · ${t.models.map(esc).join(", ") || "model not seen"}<br>${t.pass} pass · ${t.fail} fail · ${t.unsure} unsure<br>${t.avg_seconds ?? "–"} s average · ${t.tokens} tokens</div>`;
    $("#rout").innerHTML = `<div style="display:flex;gap:10px;margin-top:10px;flex-wrap:wrap">${T(c.a, "A")}${T(c.b, "B")}</div><table style="width:100%;border-collapse:collapse;margin-top:8px"><tr><th align=left>Question</th><th align=left>A</th><th align=left>B</th><th align=left>Change</th></tr>
      ${c.rows.map(r => `<tr style="border-top:1px solid var(--line);vertical-align:top"><td style="padding:6px">${esc(r.question)}</td><td>${r.a ? `<span class="chip ${VCOL[r.a.verdict]}">${VLAB[r.a.verdict]}</span><br><small>${esc((r.a.actual || "").slice(0, 160))}</small>` : "–"}</td><td>${r.b ? `<span class="chip ${VCOL[r.b.verdict]}">${VLAB[r.b.verdict]}</span><br><small>${esc((r.b.actual || "").slice(0, 160))}</small>` : "–"}</td><td><b>${esc(r.change)}</b></td></tr>`).join("")}</table>`;
  };
  $("#abody").onclick = async e => {
    const a = e.target.closest("[data-open]"); if (!a) return; e.preventDefault();
    const r = await api(`/api/studio/ai/run?id=${encodeURIComponent(PID)}&run=${a.dataset.open}`);
    $("#rout").innerHTML = `<div class="card" style="margin-top:10px"><b>Run ${esc(r.id)}</b> · ${esc(r.kind)} · ${esc(r.env)}</div>` + r.rows.map(x => `<div class="card" style="margin-top:6px"><div style="display:flex;gap:8px;align-items:center;flex-wrap:wrap"><code>${esc(x.gid)}</code><b>${esc(x.question)}</b><span class="chip ${VCOL[x.verdict]}">${VLAB[x.verdict]}</span></div>
      ${x.expected ? `<div style="margin-top:4px"><b>Expected:</b> ${esc(x.expected)}</div>` : ""}<div style="margin-top:4px"><b>Actual:</b> ${esc(x.actual)}</div><div style="color:var(--mut);margin-top:4px">${esc(x.reason)} (${x.by === "ai" ? "AI judge" : "rules"})</div>
      <div style="margin-top:4px">${scoreBars(x.scores)}</div><div style="font-size:var(--fs-xs);color:var(--mut);margin-top:4px">${x.seconds ?? "–"} s · ${x.tokens ?? "–"} tokens ${x.consistency ? "· consistency: " + (x.consistency.ok ? "agrees" : "<b style='color:#b91c1c'>" + esc(x.consistency.detail) + "</b>") : ""}</div>
      ${(x.calls || []).filter(c => c.status !== "pass").map(c => `<div style="font-size:var(--fs-xs)"><span class="chip ${c.status === "fail" ? "failed" : "kind"}">${esc(c.check)}</span> ${esc(c.detail)}</div>`).join("")}
      ${x.verdict !== "pass" && x.kind === "fact" ? `<button class="btn" data-use="${esc(x.gid)}|${esc(r.id)}" style="margin-top:6px">The product's answer is right: use it as the expected answer</button>` : ""}</div>`).join("");
    $("#rout").onclick = async ev => { const u = ev.target.closest("[data-use]"); if (!u) return; const [gid, run] = u.dataset.use.split("|"); try { await aipost("use_actual", {gid, run}); toast("Saved as the expected answer"); } catch (x) { toast(x.message); } };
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
      <div style="display:flex;gap:8px;align-items:center;margin-top:8px"><input id="bud" type="number" min="200" style="width:140px" value="${d.budget || ""}" placeholder="20000"> tokens <button class="btn" id="budsave">Save</button></div></div>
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
  const c = await api("/api/model/config"), byId = Object.fromEntries(c.providers.map(p => [p.id, p]));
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
    try { await api("/api/model/key", {provider: id, key: inp.value}); toast("Key saved"); modelView(); }
    catch (e) { st.className = "mstat bad"; st.textContent = e.message; b.disabled = false; } });
  document.querySelectorAll("[data-chk]").forEach(b => b.onclick = async () => {
    const st = document.querySelector(`[data-stat="${b.dataset.chk}"]`); st.className = "mstat"; st.textContent = "Checking…";
    try { await api("/api/model/recheck", {provider: b.dataset.chk}); modelView(); } catch (e) { st.className = "mstat bad"; st.textContent = e.message; } });
  document.querySelectorAll("[data-rm]").forEach(b => b.onclick = async () => { if (confirm("Remove this key?")) { await api("/api/model/remove", {provider: b.dataset.rm}); modelView(); } });
  document.querySelectorAll("[data-jp]").forEach(s => s.onchange = () => {                       // another provider: the model list is that provider's own
    const j = c.jobs.find(x => x.id === s.dataset.jp); j.provider = s.value; j.model = ""; document.querySelector(`[data-jbox="${j.id}"]`).innerHTML = modelBox(j); });
  $("#msets").onclick = async () => {
    const jobs = {}; c.jobs.forEach(j => { const m = document.querySelector(`[data-jm="${j.id}"]`); jobs[j.id] = {provider: document.querySelector(`[data-jp="${j.id}"]`).value, model: m.tagName === "SELECT" ? m.value : ""}; });
    try { const n = Number($("#mcalls").value); if (!Number.isInteger(n) || n < 10 || n > 100000) throw new Error("AI calls per project must be a whole number between 10 and 100000. Nothing was saved."); const r = await api("/api/model/settings", {jobs, limits: {calls: n}}); $("#mcalls").value = r.limits.calls; toast("Saved"); $("#mres").textContent = ""; } catch (e) { $("#mres").textContent = e.message; $("#mres").style.color = "var(--bad)"; } };
}
