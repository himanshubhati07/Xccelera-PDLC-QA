/* Manual testing: cases, execution (Pass / Fail / Blocked / N/A), review and approval, bug reports with annotated screenshots, exploratory sessions, requirement matrix.
   Loaded by index.html; uses its helpers ($, esc, api, toast, go, PID, PROJ, HOME). */
const MRES = {pass: "Pass", fail: "Fail", blocked: "Blocked", na: "Not applicable"};
const MAPP = {draft: "Draft", in_review: "In review", approved: "Approved", rejected: "Rejected"};
const MCOL = {pass: "passed", fail: "failed", blocked: "blocked", na: "skipped"};
const ACOL = {draft: "kind", in_review: "flaky", approved: "passed", rejected: "failed"};
let MSTATE = {tab: "cases", filter: {q: "", module: "", approval: "", result: "", priority: "", review: false}, api: false, open: null, data: null};
const who = () => (localStorage.getItem("atlas_name") || "").trim();
const mpost = (what, body) => scr("/api/studio/manual/" + what, {id: PID, by: who(), ...body});

/* ---------- screenshot annotation: pen, rectangle, arrow, text. Returns a PNG data URL, or null when cancelled. ---------- */
function annotate(first) {
  return new Promise(resolve => {
    const bg = document.createElement("div");
    bg.className = "modalbg";
    bg.innerHTML = `<div class="modal" style="max-width:1000px;width:96vw"><h3>Screenshot</h3>
      <div style="display:flex;gap:6px;flex-wrap:wrap;align-items:center;margin-bottom:8px"><input type="file" id="anf" accept="image/*"> <span style="color:var(--mut)">or press Ctrl+V to paste a screenshot</span>
      <span style="flex:1"></span><button class="btn pri" data-tool="pen">✏ Pen</button><button class="btn" data-tool="rect">▭ Box</button><button class="btn" data-tool="arrow">➜ Arrow</button><button class="btn" data-tool="text">T Text</button><button class="btn" id="anu">↶ Undo</button></div>
      <div style="overflow:auto;max-height:62vh;border:1px solid var(--line);background:#f1f5f9"><canvas id="anc" width="800" height="450" style="cursor:crosshair;max-width:100%"></canvas></div>
      <div style="display:flex;gap:8px;justify-content:flex-end;margin-top:10px"><button class="btn" id="anx">Cancel</button><button class="btn pri" id="ano">Use this screenshot</button></div></div>`;
    document.body.appendChild(bg);
    const cv = bg.querySelector("#anc"), cx = cv.getContext("2d");
    let img = null, tool = "pen", shapes = [], cur = null;
    const draw = () => {
      cx.clearRect(0, 0, cv.width, cv.height);
      if (img) cx.drawImage(img, 0, 0);
      else { cx.fillStyle = "#e2e8f0"; cx.fillRect(0, 0, cv.width, cv.height); cx.fillStyle = "#64748b"; cx.font = "20px sans-serif"; cx.fillText("Choose a file or paste a screenshot (Ctrl+V)", 150, 225); }
      cx.strokeStyle = cx.fillStyle = "#ef4444"; cx.lineWidth = Math.max(3, cv.width / 400); cx.lineCap = "round";
      [...shapes, ...(cur ? [cur] : [])].forEach(s => {
        if (s.t === "pen") { cx.beginPath(); s.p.forEach((q, i) => i ? cx.lineTo(q[0], q[1]) : cx.moveTo(q[0], q[1])); cx.stroke(); }
        else if (s.t === "rect") cx.strokeRect(s.a[0], s.a[1], s.b[0] - s.a[0], s.b[1] - s.a[1]);
        else if (s.t === "arrow") { const [x1, y1] = s.a, [x2, y2] = s.b, ang = Math.atan2(y2 - y1, x2 - x1), h = 22 + cv.width / 100; cx.beginPath(); cx.moveTo(x1, y1); cx.lineTo(x2, y2); cx.stroke();
          cx.beginPath(); cx.moveTo(x2, y2); cx.lineTo(x2 - h * Math.cos(ang - .4), y2 - h * Math.sin(ang - .4)); cx.lineTo(x2 - h * Math.cos(ang + .4), y2 - h * Math.sin(ang + .4)); cx.closePath(); cx.fill(); }
        else if (s.t === "text") { cx.font = `bold ${Math.max(20, cv.width / 40)}px sans-serif`; cx.fillText(s.x, s.a[0], s.a[1]); }
      });
    };
    const load = src => { const i = new Image(); i.onload = () => { img = i; cv.width = i.width; cv.height = i.height; shapes = []; draw(); }; i.src = src; };
    const pos = e => { const r = cv.getBoundingClientRect(); return [(e.clientX - r.left) * cv.width / r.width, (e.clientY - r.top) * cv.height / r.height]; };
    cv.onmousedown = e => { const p = pos(e); if (tool === "text") { const x = prompt("Text to write on the screenshot:"); if (x) { shapes.push({t: "text", a: p, x}); draw(); } return; } cur = tool === "pen" ? {t: "pen", p: [p]} : {t: tool, a: p, b: p}; };
    cv.onmousemove = e => { if (!cur) return; const p = pos(e); if (cur.t === "pen") cur.p.push(p); else cur.b = p; draw(); };
    const up = () => { if (cur) { shapes.push(cur); cur = null; draw(); } };
    window.addEventListener("mouseup", up);
    bg.querySelectorAll("[data-tool]").forEach(b => b.onclick = () => { tool = b.dataset.tool; bg.querySelectorAll("[data-tool]").forEach(x => x.classList.toggle("pri", x === b)); });
    bg.querySelector("#anu").onclick = () => { shapes.pop(); draw(); };
    bg.querySelector("#anf").onchange = e => { const f = e.target.files[0]; if (f) { const r = new FileReader(); r.onload = () => load(r.result); r.readAsDataURL(f); } };
    const paste = e => { const it = [...(e.clipboardData || {}).items || []].find(x => x.type.startsWith("image/")); if (it) { const r = new FileReader(); r.onload = () => load(r.result); r.readAsDataURL(it.getAsFile()); } };
    document.addEventListener("paste", paste);
    const done = v => { document.removeEventListener("paste", paste); window.removeEventListener("mouseup", up); bg.remove(); resolve(v); };
    bg.querySelector("#anx").onclick = () => done(null);
    bg.querySelector("#ano").onclick = () => done(img ? cv.toDataURL("image/png") : null);
    if (first) load(first); else draw();
  });
}

/* ---------- bug report: the tester's few words become a full report (AI when available), with an annotated screenshot ---------- */
async function bugModal(c, note, shot) {
  return new Promise(resolve => {
    const bg = document.createElement("div");
    bg.className = "modalbg";
    bg.innerHTML = `<div class="modal" style="max-width:760px;width:94vw;max-height:92vh;overflow:auto"><h3>Report a bug${c ? ` for ${esc(c.id)}` : ""}</h3>
      <label>What did you see? (a few words are enough)</label><textarea id="bn" rows="3" style="width:100%">${esc(note || "")}</textarea>
      <button class="btn" id="bd" style="margin:6px 0">✨ Write the bug report for me</button> <span id="bds" style="color:var(--mut)"></span>
      <label>Title</label><input id="bt" style="width:100%"><label>Steps to reproduce (one per line)</label><textarea id="bs" rows="4" style="width:100%">${esc((c && c.steps || []).join("\n"))}</textarea>
      <label>Expected result</label><textarea id="be" rows="2" style="width:100%">${esc(c ? c.expected : "")}</textarea><label>Actual result</label><textarea id="ba" rows="2" style="width:100%"></textarea>
      <div style="display:flex;gap:10px;align-items:center;margin-top:6px"><label>Severity <select id="bv"><option>Critical</option><option>High</option><option selected>Medium</option><option>Low</option></select></label>
      <button class="btn" id="bsh">📷 Screenshot…</button><span id="bshs" style="color:var(--mut)">${shot ? "screenshot attached" : "none"}</span></div>
      <div style="display:flex;gap:8px;justify-content:flex-end;margin-top:12px"><button class="btn" id="bx">Cancel</button><button class="btn pri" id="bok">Create the bug</button></div></div>`;
    document.body.appendChild(bg);
    const q = s => bg.querySelector(s);
    const fill = d => { q("#bt").value = d.title || q("#bt").value; q("#bs").value = (d.steps || []).join("\n"); q("#be").value = d.expected || ""; q("#ba").value = d.actual || ""; q("#bv").value = d.severity || "Medium"; };
    if (!note && c) { q("#bt").value = ""; }
    q("#bd").onclick = async () => { q("#bds").textContent = "writing…"; try { const d = await api("/api/studio/bug/draft", {id: PID, case: c ? c.id : "", note: q("#bn").value}); fill(d); q("#bds").textContent = d.by === "ai" ? "written by the AI from your words: please read it" : "filled from the test case (the AI is not available)"; } catch (e) { q("#bds").textContent = e.message; } };
    q("#bsh").onclick = async () => { const r = await annotate(shot); if (r) { shot = r; q("#bshs").textContent = "screenshot attached"; } };
    q("#bx").onclick = () => { bg.remove(); resolve(null); };
    q("#bok").onclick = async () => {
      if (!q("#bt").value.trim()) { toast("Give the bug a title"); return; }
      try { const b = await scr("/api/studio/bug/new", {id: PID, by: who(), case: c ? c.id : "", module: c ? c.module : "", title: q("#bt").value, steps: q("#bs").value, expected: q("#be").value, actual: q("#ba").value || q("#bn").value, severity: q("#bv").value, shot_b64: shot || ""});
        bg.remove(); toast(b.id + " created"); resolve(b); } catch (e) { toast(e.message); }
    };
    if (note) q("#bd").click();
  });
}

/* ---------- the view ---------- */
async function manual() {
  const m = $("#main");
  if (PID === HOME) { m.innerHTML = `<div class="page"><h2>Manual testing</h2><p style="color:var(--mut)">Choose a project in the left menu first.</p></div>`; return; }
  m.innerHTML = `<div class="page"><span style="color:var(--mut)">Loading…</span></div>`;
  if (MSTATE.pid !== PID) Object.assign(MSTATE, {pid: PID, open: null, filter: {q: "", module: "", approval: "", result: "", priority: "", review: false}});      // one project's choices mean nothing in another
  const d = MSTATE.data = await scr(`/api/studio/manual?id=${encodeURIComponent(PID)}&api=${MSTATE.api ? 1 : 0}`);
  const s = d.summary;
  const tab = MSTATE.tab;
  m.innerHTML = `<div class="page"><div style="display:flex;align-items:center;gap:12px;flex-wrap:wrap"><h2 style="margin:0">Manual testing</h2><span style="color:var(--mut)">${esc((PROJ.find(p => p.id === PID) || {}).name || "")}</span><span style="flex:1"></span>
    <label>Your name <input id="mwho" value="${esc(who())}" placeholder="who is testing" style="width:150px"></label></div>
    <div style="display:flex;gap:10px;flex-wrap:wrap;margin:12px 0">${[["Cases", s.total, ""], ["Approved", s.approved, "#15803d"], ["Pass", s.pass, "#15803d"], ["Fail", s.fail, "#dc2626"], ["Blocked", s.blocked, "#475569"], ["N/A", s.na, ""], ["Not run", s.not_run, "#b45309"]].map(x => `<div class="qtile"><small>${x[0]}</small><b style="color:${x[2] || "inherit"}">${x[1]}</b></div>`).join("")}</div>
    <div class="tabs" style="display:flex;gap:6px;margin-bottom:10px">${[["cases", "Test cases"], ["explore", "Exploratory"], ["rtm", "Requirements"]].map(t => `<button class="btn ${tab === t[0] ? "pri" : ""}" data-mt="${t[0]}">${t[1]}</button>`).join("")}</div>
    <div id="mbody"></div></div>`;
  $("#mwho").onchange = e => localStorage.setItem("atlas_name", e.target.value.trim());
  m.querySelectorAll("[data-mt]").forEach(b => b.onclick = () => { MSTATE.tab = b.dataset.mt; manual(); });
  if (tab === "cases") manualCases(); else if (tab === "explore") manualExplore(); else manualRtm();
}

/* the review queue: P0 and P1 cases nobody has approved yet, most important first */
const PRANK = {P0: 0, P1: 1, P2: 2, P3: 3};
const toReview = () => MSTATE.data.cases.filter(c => (c.priority === "P0" || c.priority === "P1") && ["draft", "in_review"].includes(c.approval))
  .sort((a, b) => PRANK[a.priority] - PRANK[b.priority] || String(a.id).localeCompare(String(b.id)));
/* approving or rejecting needs the reviewer's name, so the file says who approved what */
const needName = () => { if (who()) return true; toast("Write your name at the top first (Your name), so it shows who approved"); const n = $("#mwho"); if (n) n.focus(); return false; };

function manualCases() {
  const d = MSTATE.data, f = MSTATE.filter, box = $("#mbody");
  const mods = [...new Set(d.cases.map(c => c.module))].sort();
  box.innerHTML = `<div class="mflt" style="display:flex;gap:8px;flex-wrap:wrap;align-items:center;margin-bottom:8px"><input id="mq" placeholder="Search…" value="${esc(f.q)}" style="width:200px">
    <select id="mm"><option value="">all modules</option>${mods.map(x => `<option ${f.module === x ? "selected" : ""}>${esc(x)}</option>`).join("")}</select>
    <select id="ma"><option value="">any approval</option>${Object.entries(MAPP).map(([k, v]) => `<option value="${k}" ${f.approval === k ? "selected" : ""}>${v}</option>`).join("")}</select>
    <select id="mp"><option value="">any priority</option>${["P0", "P1", "P2", "P3"].map(x => `<option ${f.priority === x ? "selected" : ""}>${x}</option>`).join("")}</select>
    <select id="mr"><option value="">any result</option><option value="none" ${f.result === "none" ? "selected" : ""}>not run by hand</option>${Object.entries(MRES).map(([k, v]) => `<option value="${k}" ${f.result === k ? "selected" : ""}>${v}</option>`).join("")}</select>
    <label><input type="checkbox" id="mapi" ${MSTATE.api ? "checked" : ""}> show API checks</label><span style="flex:1"></span>
    <label title="Atlas runs only the browser test cases that a reviewer approved"><input type="checkbox" id="mreq" ${d.settings.require_approval ? "checked" : ""}> run approved cases only</label>
    <button class="btn ${f.review ? "pri" : ""}" id="mrev" title="The most important cases (P0 and P1) that nobody has approved yet, most important first">To review: ${toReview().length} important</button>
    <button class="btn" id="mappall" title="Approve the cases in the list below that are still a draft or in review">Approve the cases shown</button><button class="btn pri" id="mnew">＋ New test case</button></div>
    <div id="mrows"></div>`;
  const rows = () => (f.review ? toReview() : d.cases).filter(c => (!f.q || (c.id + " " + c.scenario + " " + c.module).toLowerCase().includes(f.q.toLowerCase())) && (!f.module || c.module === f.module) && (!f.approval || c.approval === f.approval)
    && (!f.priority || c.priority === f.priority) && (!f.result || (f.result === "none" ? !c.manual : c.manual && c.manual.status === f.result)));
  const draw = () => {
    const rs = rows();
    $("#mrows").innerHTML = rs.length ? rs.slice(0, 200).map(c => {
      const open = MSTATE.open === c.id, last = c.manual;
      return `<div class="card" style="margin-top:6px;padding:8px 12px"><div data-mopen="${esc(c.id)}" style="display:flex;gap:8px;align-items:center;flex-wrap:wrap;cursor:pointer"><code style="color:var(--acc)">${esc(c.id)}</code><b style="flex:1;min-width:220px">${esc(c.scenario)}</b>
        <span class="chip kind">${esc(c.module)}</span><span class="chip kind">${esc(c.priority)}</span><span class="chip ${ACOL[c.approval]}">${MAPP[c.approval]}</span>${c.edited ? '<span class="chip flaky" title="A person changed the wording">edited</span>' : ""}
        ${c.auto ? `<span class="chip ${esc(c.auto.status)}" title="Latest automatic run. ${esc(c.auto.summary || "")}">auto: ${esc(stText(c.auto.status))}</span>` : ""}
        ${last ? `<span class="chip ${MCOL[last.status]}" title="${esc(last.comment)}">by hand: ${MRES[last.status]}</span>` : '<span class="chip skipped">not run by hand</span>'}</div>
        ${open ? caseBody(c) : ""}</div>`;
    }).join("") + (rs.length > 200 ? `<div style="color:var(--mut);margin-top:6px">Showing the first 200 of ${rs.length}. Use the filters.</div>` : "") : '<div style="color:var(--mut);padding:12px">No test cases match.</div>';
  };
  const caseBody = c => `<div style="margin-top:10px;display:grid;grid-template-columns:1fr 1fr;gap:14px">
    <div><b>Steps</b><ol style="margin:4px 0 8px;padding-left:20px">${(c.steps || []).map(x => `<li style="margin:3px 0"><label><input type="checkbox"> ${esc(x)}</label></li>`).join("")}</ol>
      ${c.preconditions ? `<div><b>Before you start:</b> ${esc(c.preconditions)}</div>` : ""}${c.test_data ? `<div><b>Test data:</b> ${esc(c.test_data)}</div>` : ""}<div style="margin-top:4px"><b>Expected result:</b> ${esc(c.expected || "(not written)")}</div>
      ${c.auto ? `<div style="margin-top:6px"><b>Latest automatic run:</b> ${esc(stText(c.auto.status))}. ${esc(c.auto.summary || "")}</div>` : ""}
      ${c.priority_why ? `<div style="margin-top:6px;color:var(--mut)"><b>Why ${esc(c.priority)}:</b> ${esc(c.priority_why.replace(/^P\d[^:]*:\s*/, ""))}</div>` : ""}
      ${(c.req || []).length ? `<div style="color:var(--mut)"><b>Tests:</b> ${esc(c.req.join(", "))}${c.req_auto ? " (linked by Atlas from what it understood about the site)" : ""}</div>` : ""}</div>
    <div><b>Your result</b><div style="display:flex;gap:6px;flex-wrap:wrap;margin:6px 0">${Object.entries(MRES).map(([k, v]) => `<button class="btn ${k === "pass" ? "" : ""}" data-mres="${k}" data-c="${esc(c.id)}">${v}</button>`).join("")}</div>
      <input id="mc-${esc(c.id)}" placeholder="Comment (what you saw)" style="width:100%"><div style="margin-top:6px"><button class="btn" data-mshot="${esc(c.id)}">📷 Attach screenshot</button><span id="ms-${esc(c.id)}" style="color:var(--mut);margin-left:6px"></span></div>
      <div style="margin-top:10px"><b>Review</b> <span class="chip ${ACOL[c.approval]}">${MAPP[c.approval]}</span>${c.reviewer ? ` <small style="color:var(--mut)">by ${esc(c.reviewer)}${c.approval_note ? ": " + esc(c.approval_note) : ""}</small>` : ""}
      <div style="display:flex;gap:6px;flex-wrap:wrap;margin-top:4px"><button class="btn" data-mapp="in_review" data-c="${esc(c.id)}">Send for review</button><button class="btn pri" data-mapp="approved" data-c="${esc(c.id)}">Approve</button><button class="btn" data-mapp="rejected" data-c="${esc(c.id)}">Reject</button><button class="btn" data-medit="${esc(c.id)}">✎ Edit the wording</button></div></div></div></div>
    ${c.manual ? `<div style="margin-top:8px;color:var(--mut);font-size:var(--fs-sm)">Last by hand: <b>${MRES[c.manual.status]}</b> · ${new Date(c.manual.at * 1000).toLocaleString()} · ${esc(c.manual.by || "")} ${esc(c.manual.comment)} ${c.manual.bug ? `· bug <code>${esc(c.manual.bug)}</code> (${esc(d.bugs[c.manual.bug] || "")})` : ""} ${c.manual.shot ? `· <a target="_blank" href="/api/studio/evidence?id=${encodeURIComponent(PID)}&file=${encodeURIComponent(c.manual.shot)}">screenshot</a>` : ""} (${c.manual_runs} run${c.manual_runs === 1 ? "" : "s"} by hand)</div>` : ""}`;
  draw();
  const shots = {};
  $("#mq").oninput = e => { f.q = e.target.value; draw(); };
  $("#mm").onchange = e => { f.module = e.target.value; draw(); };
  $("#ma").onchange = e => { f.approval = e.target.value; draw(); };
  $("#mr").onchange = e => { f.result = e.target.value; draw(); };
  $("#mp").onchange = e => { f.priority = e.target.value; draw(); };
  $("#mrev").onclick = () => { f.review = !f.review; manualCases(); };
  $("#mapi").onchange = e => { MSTATE.api = e.target.checked; manual(); };
  $("#mreq").onchange = async e => { await mpost("settings", {require_approval: e.target.checked}); toast(e.target.checked ? "Atlas runs approved browser cases only" : "Atlas runs all cases"); };
  $("#mappall").onclick = async () => {
    const ids = rows().filter(c => ["draft", "in_review"].includes(c.approval)).map(c => c.id);
    if (!ids.length) return toast("Nothing in the list needs approving");
    if (!needName()) return;
    if (!confirm(`Approve the ${ids.length} cases in the list as ${who()}?`)) return;
    await mpost("approve", {ids, state: "approved", note: "approved together from the list"}); manual();
  };
  $("#mnew").onclick = () => newCase();
  box.onclick = async e => {
    const t = e.target;
    const op = t.closest("[data-mopen]"); if (op && !t.closest("input,button,a")) { MSTATE.open = MSTATE.open === op.dataset.mopen ? null : op.dataset.mopen; draw(); return; }
    const sh = t.closest("[data-mshot]"); if (sh) { const r = await annotate(null); if (r) { shots[sh.dataset.mshot] = r; $("#ms-" + sh.dataset.mshot).textContent = "screenshot attached"; } return; }
    const rs = t.closest("[data-mres]");
    if (rs) {
      const c = d.cases.find(x => x.id === rs.dataset.c), comment = ($("#mc-" + c.id) || {}).value || "";
      try {
        let bug = "";
        if (rs.dataset.mres === "fail") { const b = await bugModal(c, comment, shots[c.id] || null); if (b) bug = b.id; else if (!confirm("Save the Fail result without a bug report?")) return; }
        await mpost("result", {case: c.id, status: rs.dataset.mres, comment, shot_b64: bug ? "" : (shots[c.id] || ""), bug}); delete shots[c.id]; toast(`${c.id}: ${MRES[rs.dataset.mres]}`); manual();
      } catch (x) { toast(x.message); }
      return;
    }
    const ap = t.closest("[data-mapp]"); if (ap) { if (ap.dataset.mapp !== "in_review" && !needName()) return; const note = ap.dataset.mapp === "rejected" ? prompt("Why is it rejected? (the author will see this)", "") : ""; if (note === null) return; try { await mpost("approve", {case: ap.dataset.c, state: ap.dataset.mapp, note}); manual(); } catch (x) { toast(x.message); } return; }
    const ed = t.closest("[data-medit]"); if (ed) return editCase(d.cases.find(x => x.id === ed.dataset.medit));
  };
}

function formModal(title, fields, ok) {
  return new Promise(resolve => {
    const bg = document.createElement("div");
    bg.className = "modalbg";
    bg.innerHTML = `<div class="modal" style="max-width:700px;width:94vw;max-height:90vh;overflow:auto"><h3>${esc(title)}</h3>${fields.map(f => `<label>${esc(f.label)}</label>${f.type === "area" ? `<textarea data-k="${f.k}" rows="${f.rows || 3}" style="width:100%">${esc(f.v || "")}</textarea>` : f.type === "select" ? `<select data-k="${f.k}">${f.o.map(o => `<option ${o === f.v ? "selected" : ""}>${esc(o)}</option>`).join("")}</select>` : `<input data-k="${f.k}" value="${esc(f.v || "")}" style="width:100%">`}`).join("")}
      <div style="display:flex;gap:8px;justify-content:flex-end;margin-top:12px"><button class="btn" id="fx">Cancel</button><button class="btn pri" id="fo">${esc(ok)}</button></div></div>`;
    document.body.appendChild(bg);
    bg.querySelector("#fx").onclick = () => { bg.remove(); resolve(null); };
    bg.querySelector("#fo").onclick = () => { const v = {}; bg.querySelectorAll("[data-k]").forEach(e => v[e.dataset.k] = e.value); bg.remove(); resolve(v); };
  });
}
async function newCase(pre) {
  const v = await formModal("New test case", [{k: "scenario", label: "Title (what is being checked)", v: (pre || {}).scenario}, {k: "module", label: "Module / page", v: (pre || {}).module || ""}, {k: "preconditions", label: "Before you start (optional)", v: (pre || {}).preconditions},
    {k: "steps", label: "Steps (one per line)", type: "area", rows: 5, v: ((pre || {}).steps || []).join("\n")}, {k: "expected", label: "Expected result", type: "area", v: (pre || {}).expected}, {k: "priority", label: "Priority", type: "select", o: ["P0", "P1", "P2", "P3"], v: (pre || {}).priority || "P2"}, {k: "test_data", label: "Test data (optional)", v: ""}], "Add the test case");
  if (!v) return;
  try { const r = await mpost("own", v); toast(r.id + " added"); MSTATE.open = r.id; manual(); } catch (e) { toast(e.message); }
}
async function editCase(c) {
  const v = await formModal("Edit the wording of " + c.id, [{k: "scenario", label: "Title", v: c.scenario}, {k: "preconditions", label: "Before you start", v: c.preconditions}, {k: "steps", label: "Steps (one per line)", type: "area", rows: 6, v: (c.steps || []).join("\n")},
    {k: "expected", label: "Expected result", type: "area", v: c.expected}, {k: "priority", label: "Priority", type: "select", o: ["P0", "P1", "P2", "P3"], v: c.priority}, {k: "test_data", label: "Test data", v: c.test_data}], "Save");
  if (!v) return;
  try { await mpost("edit", {case: c.id, fields: v}); toast("Saved (the automatic steps of this test are not changed)"); manual(); } catch (e) { toast(e.message); }
}

/* ---------- exploratory testing: a session with a goal, quick notes, then a write-up ---------- */
function manualExplore() {
  const box = $("#mbody");
  box.innerHTML = `<div class="card"><b>Start an exploratory session</b><div style="color:var(--mut);margin:4px 0">Explore the application by hand with a goal. Write quick notes as you go (what you did, what looked wrong, ideas). At the end Atlas turns the notes into bug reports and test cases.</div>
    <div style="display:flex;gap:8px"><input id="ech" placeholder="Goal, e.g. Try to break the sign-up form" style="flex:1"><button class="btn pri" id="est">Start session</button></div></div><div id="eses"></div>`;
  $("#est").onclick = async () => { try { await mpost("session_start", {charter: $("#ech").value}); reloadSessions(); } catch (e) { toast(e.message); } };
  drawSessions();
}
async function reloadSessions() { MSTATE.data = await scr(`/api/studio/manual?id=${encodeURIComponent(PID)}&api=${MSTATE.api ? 1 : 0}`); drawSessions(); }
function drawSessions() {
  const box = $("#eses");
  if (!box) return;
  const sess = ((MSTATE.data || {}).sessions || []).slice().reverse();
  box.innerHTML = sess.map(s => `<div class="card" style="margin-top:10px"><div style="display:flex;gap:8px;align-items:center;flex-wrap:wrap"><code style="color:var(--acc)">${esc(s.id)}</code><b>${esc(s.charter)}</b><span class="chip ${s.ended ? "kind" : "flaky"}">${s.ended ? "finished" : "running"}</span><small style="color:var(--mut)">${new Date(s.started * 1000).toLocaleString()} · ${esc(s.by || "")} · ${s.notes.length} notes</small></div>
    ${s.ended ? "" : `<div style="display:flex;gap:6px;margin-top:8px;flex-wrap:wrap"><select data-ek="${s.id}"><option value="note">Note</option><option value="bug">Possible bug</option><option value="question">Question</option><option value="idea">Test idea</option></select><input data-et="${s.id}" placeholder="What did you do or see?" style="flex:1;min-width:260px"><button class="btn" data-esh="${s.id}">📷</button><button class="btn pri" data-ead="${s.id}">Add</button><button class="btn" data-een="${s.id}">Finish and write it up</button></div>`}
    ${s.notes.map(n => `<div style="margin-top:4px;font-size:var(--fs-sm)"><span style="color:var(--mut)">${new Date(n.at * 1000).toLocaleTimeString()}</span> <span class="chip ${n.kind === "bug" ? "failed" : n.kind === "idea" ? "passed" : "kind"}">${esc(n.kind)}</span> ${esc(n.text)} ${n.shot ? `<a target="_blank" href="/api/studio/evidence?id=${encodeURIComponent(PID)}&file=${encodeURIComponent(n.shot)}">📷</a>` : ""}</div>`).join("")}
    ${s.ended ? `<div style="margin-top:8px"><button class="btn" data-esum="${s.id}">✨ Write up what was found</button><div id="esum-${s.id}"></div></div>` : ""}</div>`).join("") || '<div style="color:var(--mut);margin-top:10px">No sessions yet.</div>';
  const shots = {};
  box.onclick = async e => {
    const t = e.target;
    if (t.dataset.esh) { const r2 = await annotate(null); if (r2) { shots[t.dataset.esh] = r2; t.textContent = "📷 ✓"; } return; }
    if (t.dataset.ead) { const s = t.dataset.ead, txt = box.querySelector(`[data-et="${s}"]`).value; if (!txt.trim()) return; try { await mpost("session_note", {session: s, kind: box.querySelector(`[data-ek="${s}"]`).value, text: txt, shot_b64: shots[s] || ""}); delete shots[s]; reloadSessions(); } catch (x) { toast(x.message); } return; }
    if (t.dataset.een) { await mpost("session_end", {session: t.dataset.een}); reloadSessions(); return; }
    if (t.dataset.esum) { const s = t.dataset.esum, out = $("#esum-" + s); out.innerHTML = "writing…"; const r2 = await scr(`/api/studio/manual/session_summary?id=${encodeURIComponent(PID)}&session=${s}`);
      out.innerHTML = `<p>${esc(r2.summary)} <small style="color:var(--mut)">(${r2.by === "ai" ? "written by the AI from your notes" : "from your notes as they are"})</small></p>${r2.bugs.map((b, i) => `<div class="card" style="margin-top:4px"><b>Bug:</b> ${esc(b.title)} <span class="chip kind">${esc(b.severity)}</span><br><small>${esc(b.actual)}</small> <button class="btn" data-esb="${i}">Create this bug</button></div>`).join("")}${r2.cases.map((b, i) => `<div class="card" style="margin-top:4px"><b>Test case:</b> ${esc(b.scenario)} <button class="btn" data-esc="${i}">Add this test case</button></div>`).join("")}`;
      out.onclick = async ev => { const x = ev.target; if (x.dataset.esb !== undefined) { const b = r2.bugs[+x.dataset.esb]; const made = await bugModal({id: "", module: "Exploratory", steps: b.steps, expected: b.expected}, b.actual, null); if (made) x.textContent = made.id + " created"; } if (x.dataset.esc !== undefined) { await newCase({...r2.cases[+x.dataset.esc], module: "Exploratory"}); } };
      return; }
  };
}

/* ---------- requirement traceability matrix ---------- */
async function manualRtm() {
  const box = $("#mbody");
  box.innerHTML = '<span style="color:var(--mut)">Building the matrix…</span>';
  const r = await scr(`/api/studio/rtm?id=${encodeURIComponent(PID)}`);
  if (!box.isConnected) return;
  const col = {covered_pass: "passed", covered_fail: "failed", covered_not_run: "flaky", untested: "skipped"};
  const lab = {covered_pass: "Covered, passing", covered_fail: "Covered, failing", covered_not_run: "Covered, no pass or fail yet", untested: "NOT TESTED"};
  box.innerHTML = `<div style="display:flex;gap:10px;flex-wrap:wrap;margin-bottom:8px">${[["Requirements", r.summary.total, ""], ["Covered", r.summary.covered, "#15803d"], ["Passing", r.summary.pass, "#15803d"], ["Failing", r.summary.fail, "#dc2626"], ["Not tested", r.summary.untested, "#b45309"]].map(x => `<div class="qtile"><small>${x[0]}</small><b style="color:${x[2] || "inherit"}">${x[1]}</b></div>`).join("")}
    <span style="flex:1"></span><a class="btn" style="text-decoration:none;align-self:center" href="/api/studio/rtm.csv?id=${encodeURIComponent(PID)}">⬇ Matrix (CSV)</a></div>
    <div style="color:var(--mut);margin-bottom:8px">Requirements come from the documents (run “Documents versus the application” in the chat to read them) and from the ones you add here. Links between a requirement and test cases are found by wording; you can add or remove links by hand.</div>
    <div style="display:flex;gap:6px;margin-bottom:8px"><input id="rqt" placeholder="Add a requirement, e.g. A user can export the list as PDF" style="flex:1"><button class="btn pri" id="rqa">Add</button></div>
    <table style="width:100%;border-collapse:collapse"><tr><th align=left>Requirement</th><th align=left>Source</th><th align=left>Test cases</th><th align=left>Result</th><th align=left>Bugs</th></tr>
    ${r.rows.map(x => `<tr style="border-top:1px solid var(--line);vertical-align:top"><td style="padding:6px"><code style="color:var(--acc)">${esc(x.id)}</code> ${esc(x.text)}</td><td style="color:var(--mut)">${esc(x.source)}</td>
      <td>${x.cases.map(c => `<div><code>${esc(c.id)}</code> ${esc(c.title)} <span class="chip ${esc(c.status === "none" ? "skipped" : MCOL[c.status.replace("manual ", "")] || c.status)}">${esc(stText(c.status))}</span> ${c.linked ? `<a href="#" data-rul="${esc(x.id)}|${esc(c.id)}" title="Remove this link">✕</a>` : ""}</div>`).join("") || '<span style="color:#b45309">no test case</span>'}
        <a href="#" data-rl="${esc(x.id)}" style="font-size:var(--fs-xs)">＋ link a case</a></td><td><span class="chip ${col[x.state]}">${lab[x.state]}</span></td><td>${x.bugs.map(b => `<code>${esc(b.id)}</code> <span class="chip st-${esc(b.status)}">${esc(b.status)}</span>`).join("<br>")}</td></tr>`).join("")}</table>`;
  $("#rqa").onclick = async () => { const t = $("#rqt").value; if (!t.trim()) return; try { await mpost("req_add", {text: t}); manualRtm(); } catch (e) { toast(e.message); } };
  box.onclick = async e => {
    const a = e.target.closest("[data-rl],[data-rul]"); if (!a) return; e.preventDefault();
    try {
      if (a.dataset.rl) { const cid = prompt("Test case ID to link (for example TC-TEAM-001 or MT-002):"); if (!cid) return; await mpost("req_link", {case: cid.trim(), req: [...(r.links[cid.trim()] || []), a.dataset.rl]}); }
      else { const [rid, cid] = a.dataset.rul.split("|"); await mpost("req_link", {case: cid, req: (r.links[cid] || []).filter(q => q !== rid)}); }
      manualRtm();
    } catch (x) { toast(x.message); }
  };
}
