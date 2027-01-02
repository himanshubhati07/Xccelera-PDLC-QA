// Agent flows tab: every multi-agent run (staged workflow or playbook) as a diagram with each agent's state, input, output,
// model calls, tokens, cost and time, live while it runs; and two runs side by side to see where an output changed and what changed after it.
(function () {
  const css = `
  #flowbox .fbar{display:flex;gap:10px;flex-wrap:wrap;align-items:center;margin-bottom:12px}
  #flowbox select{font:inherit;padding:6px 10px;border:1px solid var(--line,#e2e8f0);border-radius:8px;background:#fff;max-width:420px}
  #flowbox .tile b{font-size:17px}
  #flowbox .live{display:inline-flex;align-items:center;gap:6px;color:#1d4ed8;font-weight:600;font-size:var(--fs-sm,13px)}
  #flowbox .live i{width:9px;height:9px;border-radius:50%;background:#2563eb;animation:fpulse 1.2s infinite}
  @keyframes fpulse{0%{box-shadow:0 0 0 0 rgba(37,99,235,.6)}100%{box-shadow:0 0 0 9px rgba(37,99,235,0)}}
  #flowbox .canvas{position:relative;overflow:auto;padding:6px 4px 14px}
  #flowbox .canvas svg{position:absolute;left:0;top:0;pointer-events:none}
  #flowbox .fnode{position:absolute;width:210px;height:112px;box-sizing:border-box;overflow:hidden;border:2px solid #cbd5e1;border-radius:12px;background:#fff;padding:9px 11px;cursor:pointer;transition:box-shadow .15s,transform .15s;font-size:var(--fs-sm,13px)}
  #flowbox .fnode:hover{box-shadow:0 4px 14px rgba(15,23,42,.12);transform:translateY(-1px)}
  #flowbox .fnode.sel{box-shadow:0 0 0 3px #2563eb55}
  #flowbox .fnode b{display:block;white-space:nowrap;overflow:hidden;text-overflow:ellipsis}
  #flowbox .fnode .ag{color:#64748b;font-size:var(--fs-xs,12px);white-space:nowrap;overflow:hidden;text-overflow:ellipsis}
  #flowbox .fnode .m{display:flex;gap:8px;flex-wrap:wrap;margin-top:6px;color:#334155;font-size:var(--fs-xs,12px)}
  #flowbox .fnode.gatek{border-style:dashed}
  #flowbox .st{display:inline-block;border-radius:999px;padding:1px 8px;font-size:var(--fs-xs,12px);font-weight:600;margin-top:5px}
  #flowbox .s-waiting{background:#f1f5f9;color:#64748b}#flowbox .s-running{background:#dbeafe;color:#1e40af}#flowbox .s-done{background:#dcfce7;color:#166534}
  #flowbox .s-failed{background:#fee2e2;color:#991b1b}#flowbox .s-gate{background:#fef3c7;color:#92400e}#flowbox .s-skipped{background:#f8fafc;color:#94a3b8}#flowbox .s-stopped{background:#f1f5f9;color:#475569}
  #flowbox .b-waiting{border-color:#cbd5e1}#flowbox .b-running{border-color:#2563eb;animation:fglow 1.4s infinite}#flowbox .b-done{border-color:#22c55e}#flowbox .b-failed{border-color:#ef4444}#flowbox .b-gate{border-color:#f59e0b}
  @keyframes fglow{0%,100%{box-shadow:0 0 0 0 rgba(37,99,235,.35)}50%{box-shadow:0 0 0 6px rgba(37,99,235,.08)}}
  #flowbox .c-changed{border-color:#ea580c!important;background:#fff7ed}#flowbox .c-ripple{border-color:#9333ea!important;background:#faf5ff}
  #flowbox .c-absorbed{border-color:#0d9488!important;background:#f0fdfa}#flowbox .c-same{border-color:#cbd5e1!important;opacity:.85}
  #flowbox .ck{display:inline-block;white-space:nowrap;max-width:190px;overflow:hidden;text-overflow:ellipsis;vertical-align:bottom;border-radius:999px;padding:1px 8px;font-size:var(--fs-xs,12px);font-weight:600;margin-top:5px;margin-left:4px}
  #flowbox .k-changed{background:#ffedd5;color:#9a3412}#flowbox .k-ripple{background:#f3e8ff;color:#6b21a8}#flowbox .k-absorbed{background:#ccfbf1;color:#115e59}#flowbox .k-same{background:#f1f5f9;color:#475569}
  #flowbox .legend .ck{max-width:none}
  #flowbox .legend{display:flex;gap:12px;flex-wrap:wrap;font-size:var(--fs-xs,12px);color:#475569;margin-top:6px}
  #flowbox .wf{display:grid;grid-template-columns:180px 1fr;gap:4px 10px;align-items:center;font-size:var(--fs-xs,12px)}
  #flowbox .wf .lane{position:relative;height:16px;background:#f8fafc;border-radius:4px}
  #flowbox .wf .lane i{position:absolute;top:2px;height:12px;border-radius:3px;min-width:3px}
  #flowbox .wf .lane u{position:absolute;top:0;width:2px;height:16px;background:#0f172a55}
  #flowbox .cols{display:grid;grid-template-columns:1fr 1fr;gap:12px}
  #flowbox pre{white-space:pre-wrap;word-break:break-word;background:#f8fafc;border:1px solid #eef2f7;border-radius:8px;padding:10px;max-height:320px;overflow:auto;margin:6px 0 0;font-size:12.5px}
  #flowbox table{width:100%;border-collapse:collapse;font-size:var(--fs-xs,12px)}
  #flowbox th,#flowbox td{text-align:left;padding:5px 6px;border-bottom:1px solid #eef2f7;vertical-align:top}
  #flowbox th{color:#64748b;font-weight:600}
  #flowbox .dl{font-family:ui-monospace,Consolas,monospace;font-size:12px}
  #flowbox .dl div{white-space:pre-wrap;word-break:break-word;padding:0 6px}
  #flowbox .dl .add{background:#dcfce7}#flowbox .dl .del{background:#fee2e2;text-decoration:line-through;color:#7f1d1d}
  #flowbox .shot{max-width:100%;border:1px solid #e2e8f0;border-radius:8px;margin-top:6px}
  `;
  kit.css(css);

  const STATE = {waiting: "Waiting", running: "Running now", done: "Done", failed: "Failed", gate: "Waiting for a person", skipped: "Skipped", stopped: "Stopped"};
  const KIND = {changed: "Changed first", ripple: "Changed after an earlier step", absorbed: "Same, though an earlier step changed", same: "Same", new: "Only in the newer run", gone: "Only in the older run", "not run": "Not run in one of them"};
  const COLOR = {waiting: "#cbd5e1", running: "#2563eb", done: "#22c55e", failed: "#ef4444", gate: "#f59e0b", skipped: "#e2e8f0"};
  let V = {list: [], tr: null, cmp: null, other: "", sel: null, timer: null, pid: null};

  const money = (c, src) => c == null ? "cost not reported" : "$" + (c < 0.01 ? c.toFixed(4) : c.toFixed(2)) + (src && src !== "reported" ? " (" + src + ")" : "");
  const tok = n => n ? (n >= 1000 ? (n / 1000).toFixed(n >= 10000 ? 0 : 1) + "k" : n) + " tokens" : "";
  const secs = s => s == null ? "" : s >= 90 ? Math.round(s / 60) + " min" : (Math.round(s * 10) / 10) + " s";
  const when = t => t ? new Date(t * 1000).toLocaleString() : "";

  function layout(tr) {
    // a column per hand-over level: a node sits one column right of the furthest node that feeds it
    const ids = tr.nodes.map(n => n.id), lvl = {}, preds = {};
    ids.forEach(i => preds[i] = tr.edges.filter(e => e[1] === i).map(e => e[0]));
    const L = i => lvl[i] != null ? lvl[i] : (lvl[i] = -1, lvl[i] = preds[i].length ? Math.max(...preds[i].map(p => lvl[p] === -1 ? 0 : L(p))) + 1 : 0);
    ids.forEach(L);
    const cols = {}; ids.forEach(i => (cols[lvl[i]] = cols[lvl[i]] || []).push(i));
    const W = 210, H = 112, GX = 56, GY = 22, pos = {};
    const room = Math.max(((document.querySelector("#flowbox") || {}).clientWidth || 1000) - 60, W + 20);
    const chain = Object.values(cols).every(c => c.length === 1), per = Math.max(1, Math.floor((room + GX) / (W + GX)));
    if (chain && Object.keys(cols).length > per)                   // a straight line that does not fit: carry on in the next row, so the whole flow is in one view
      Object.keys(cols).forEach(c => pos[cols[c][0]] = {x: 8 + (c % per) * (W + GX), y: 8 + Math.floor(c / per) * (H + GY + 26)});
    else Object.keys(cols).forEach(c => cols[c].forEach((i, r) => pos[i] = {x: 8 + c * (W + GX), y: 8 + r * (H + GY)}));
    const wide = Math.max(...Object.values(pos).map(p => p.x)) + W + 16, high = Math.max(...Object.values(pos).map(p => p.y)) + H + 16;
    return {pos, W, H, wide, high};
  }

  function diagram(tr, cmp) {
    const {pos, W, H, wide, high} = layout(tr), rows = {};
    (cmp ? cmp.rows : []).forEach(r => rows[r.id] = r);
    const edges = tr.edges.map(([a, b]) => {
      const p = pos[a], q = pos[b]; if (!p || !q) return "";
      const wrap = q.x <= p.x && q.y > p.y;
      const x1 = wrap ? p.x + W / 2 : p.x + W, y1 = wrap ? p.y + H : p.y + H / 2, x2 = wrap ? q.x + W / 2 : q.x, y2 = wrap ? q.y - 6 : q.y + H / 2, mx = (x1 + x2) / 2, my = (y1 + y2) / 2;
      const d = wrap ? `M${x1},${y1} C${x1},${my} ${x2},${my} ${x2},${y2}` : `M${x1},${y1} C${mx},${y1} ${mx},${y2} ${x2 - 6},${y2}`;
      const na = tr.nodes.find(n => n.id === a), live = na && na.status === "done" && tr.nodes.find(n => n.id === b).status === "running";
      return `<path d="${d}" fill="none" stroke="${live ? "#2563eb" : "#94a3b8"}" stroke-width="${live ? 2.5 : 1.6}" ${live ? 'stroke-dasharray="6 4"' : ""} marker-end="url(#arr)"/>`;
    }).join("");
    const nodes = tr.nodes.map(n => {
      const p = pos[n.id], r = rows[n.id], t = (n.tokens.in || 0) + (n.tokens.out || 0);
      const m = [n.models[0] ? esc(n.models[0]) : "", tok(t), n.cost.value != null ? money(n.cost.value, n.cost.source) : "", secs(n.seconds), n.calls.length ? n.calls.length + " calls" : ""].filter(Boolean);
      return `<div class="fnode b-${n.status} ${n.kind === "gate" ? "gatek" : ""} ${r ? "c-" + r.kind.replace(" ", "") : ""} ${V.sel === n.id ? "sel" : ""}" data-fnode="${esc(n.id)}" style="left:${p.x}px;top:${p.y}px">
        <b title="${esc(n.label)}">${esc(n.label)}</b><div class="ag">${esc(n.agent || (n.kind === "stage" ? "stage of the page" : n.kind === "gate" ? "approval step" : "agent"))}</div>
        <span class="st s-${n.status}">${esc(STATE[n.status] || n.status)}</span>${r && KIND[r.kind] && r.kind !== "same" && !(r.kind === "not run" && r.status.every(x => !x || x === "waiting")) ? `<span class="ck k-${r.kind.replace(" ", "")}">${esc(KIND[r.kind])}</span>` : ""}
        <div class="m">${m.map(x => `<span>${x}</span>`).join("") || '<span class="muted">nothing measured yet</span>'}</div></div>`;
    }).join("");
    return `<div class="canvas" style="height:${Math.min(high + 20, 640)}px"><div style="position:relative;width:${wide}px;height:${high}px">
      <svg width="${wide}" height="${high}"><defs><marker id="arr" markerWidth="8" markerHeight="8" refX="7" refY="4" orient="auto"><path d="M0,0 L8,4 L0,8 z" fill="#94a3b8"/></marker></defs>${edges}</svg>${nodes}</div></div>
      <div class="legend">${cmp ? Object.entries({changed: "Changed first", ripple: "Changed after an earlier step", absorbed: "Same, though an earlier step changed", same: "Same"}).map(([k, l]) => `<span><span class="ck k-${k}">${l}</span></span>`).join("")
        : Object.entries(STATE).filter(([k]) => k !== "stopped").map(([k, l]) => `<span><span class="st s-${k}">${l}</span></span>`).join("")}</div>`;
  }

  function timeline(tr) {
    const t0 = Math.min(...tr.nodes.filter(n => n.started).map(n => n.started), tr.started || Infinity);
    const end = Math.max(...tr.nodes.filter(n => n.started).map(n => n.started + (n.seconds || (n.status === "running" ? Date.now() / 1000 - n.started : 0))), t0 + 1);
    if (!isFinite(t0)) return "";
    const span = end - t0, pct = v => Math.max(0, Math.min(100, v / span * 100));
    return `<div class="kcard"><h3>Timeline <span class="muted" style="font-weight:400">(${secs(span)} from the first step to the last; a tick is a call to the product)</span></h3><div class="wf">${tr.nodes.map(n => {
      if (!n.started) return `<span>${esc(n.label)}</span><div class="lane"></div>`;
      const s = n.started - t0, d = n.seconds || (n.status === "running" ? Date.now() / 1000 - n.started : 0.5);
      return `<span title="${esc(n.label)}">${esc(n.label)}</span><div class="lane"><i style="left:${pct(s)}%;width:${pct(d)}%;background:${COLOR[n.status] || "#94a3b8"}"></i>${n.calls.filter(c => c.t != null).slice(0, 60).map(c => `<u style="left:${pct(s + c.t)}%" title="${esc(c.method + " " + c.path)}"></u>`).join("")}</div>`;
    }).join("")}</div></div>`;
  }

  function diffHtml(lines) {
    if (!lines || !lines.length) return '<div class="muted">No difference.</div>';
    return `<div class="dl">${lines.map(l => l.startsWith("+") ? `<div class="add">${esc(l.slice(1))}</div>` : l.startsWith("-") ? `<div class="del">${esc(l.slice(1))}</div>` : l.startsWith("@@") ? `<div class="muted">…</div>` : `<div>${esc(l.slice(1))}</div>`).join("")}</div>`;
  }

  function detail(tr, id, cmp) {
    const n = tr.nodes.find(x => x.id === id); if (!n) return "";
    const from = (n.input.from || []).map(f => (tr.nodes.find(x => x.id === f) || {}).label || f);
    const r = cmp && cmp.rows.find(x => x.id === id);
    const calls = n.calls.length ? `<table><thead><tr><th>When</th><th>Call</th><th>Answer</th><th>Model</th><th>Tokens in / out</th><th>Cost</th></tr></thead><tbody>${n.calls.slice(0, 80).map(c => `<tr title="${esc((c.req ? "Sent: " + c.req + "\n" : "") + (c.resp ? "Got: " + c.resp : ""))}">
      <td>${c.t != null ? "+" + secs(c.t) : ""}</td><td>${esc(c.method)} ${esc(c.path)}</td><td>${esc(c.status == null ? "" : c.status)}</td><td>${esc((c.models || []).join(", "))}</td>
      <td>${c.tokens && (c.tokens.in || c.tokens.out) ? (c.tokens.in || 0) + " / " + (c.tokens.out || 0) : ""}</td><td>${c.cost != null ? money(c.cost, "estimated") : ""}</td></tr>`).join("")}</tbody></table>` : '<div class="muted">No calls were seen for this step.</div>';
    return `<div class="kcard"><h3>${esc(n.label)} <span class="st s-${n.status}">${esc(STATE[n.status] || n.status)}</span></h3>
      <div class="tiles" style="margin-bottom:10px">
        <div class="tile"><b>${esc(n.agent || "—")}</b><span>agent</span></div><div class="tile"><b>${esc(n.models.join(", ") || "not reported")}</b><span>model</span></div>
        <div class="tile"><b>${(n.tokens.in || 0).toLocaleString()} / ${(n.tokens.out || 0).toLocaleString()}</b><span>tokens in / out</span></div>
        <div class="tile"><b>${money(n.cost.value)}</b><span>cost${n.cost.value != null ? " (" + n.cost.source + ")" : ""}</span></div>
        <div class="tile"><b>${secs(n.seconds) || "—"}</b><span>time</span></div><div class="tile"><b>${n.calls.length}</b><span>calls seen</span></div></div>
      ${n.note ? `<p class="muted" style="margin:0 0 8px">${esc(n.note)}</p>` : ""}
      ${r && r.kind !== "same" && r.kind !== "not run" ? `<div class="kcard" style="background:#fffbeb"><b>Compared with the other run: ${esc(KIND[r.kind] || r.kind)}</b>${r.similarity != null ? ` <span class="muted">(${Math.round(r.similarity * 100)}% the same)</span>` : ""}
        ${r.because_of.length ? `<div class="muted">An earlier step changed first: ${r.because_of.map(b => esc((tr.nodes.find(x => x.id === b) || {}).label || b)).join(", ")}</div>` : ""}${diffHtml(r.diff)}</div>` : ""}
      <div class="cols"><div><b>What went in</b>${from.length ? ` <span class="muted">(the output of ${from.map(esc).join(", ")})</span>` : n.input.how ? ` <span class="muted">(${esc(n.input.how)})</span>` : ""}
          ${(n.input.files || []).length ? `<div class="muted">Files: ${n.input.files.map(esc).join(", ")}</div>` : ""}<pre>${esc(n.input.text || "(nothing recorded)")}</pre></div>
        <div><b>What came out</b>${(n.output.files || []).length ? ` <span class="muted">(files: ${n.output.files.map(esc).join(", ")})</span>` : ""}<pre>${esc(n.output.text || "(nothing yet)")}</pre></div></div>
      ${n.expects ? `<p style="margin:10px 0 0"><b>What it should give:</b> ${esc(n.expects)}</p>` : ""}
      ${n.judge ? `<p style="margin:10px 0 0"><b>The AI's reading of the output:</b> ${esc(n.judge.verdict || "")} ${esc(n.judge.reason || n.judge.why || "")}</p>` : ""}
      ${n.findings.length ? `<div style="margin-top:10px"><b>Problems found</b><ul style="margin:4px 0 0">${n.findings.map(f => `<li>${esc(f.title)}${f.detail ? ` <span class="muted">${esc(f.detail)}</span>` : ""}</li>`).join("")}</ul></div>` : ""}
      <div style="margin-top:10px"><b>Calls</b> <span class="muted">(point at a row to see what was sent and what came back)</span>${calls}</div>
      ${n.shot ? `<div style="margin-top:10px"><b>The page after this step</b><br><img class="shot" loading="lazy" src="${esc(n.shot)}"></div>` : ""}</div>`;
  }

  function summary(tr) {
    const t = tr.totals || {}, ai = tr.atlas_ai;
    return `<div class="tiles" style="margin-bottom:12px">
      <div class="tile"><b><span class="st s-${tr.status}">${esc(STATE[tr.status] || tr.status)}</span></b><span>${esc(t.running ? "now: " + t.running : t.waiting_person ? "waiting at: " + t.waiting_person : when(tr.started))}</span></div>
      <div class="tile"><b>${t.done || 0} of ${t.steps || 0}</b><span>steps done</span></div><div class="tile"><b>${secs(t.wall != null ? t.wall : t.seconds) || "—"}</b><span>time</span></div>
      <div class="tile"><b>${((t.tokens_in || 0) + (t.tokens_out || 0)).toLocaleString()}</b><span>tokens (${(t.tokens_in || 0).toLocaleString()} in, ${(t.tokens_out || 0).toLocaleString()} out)</span></div>
      <div class="tile"><b>${money(t.cost)}</b><span>${t.cost != null ? esc(t.cost_source) : "the product shows no cost"}</span></div>
      <div class="tile"><b>${t.llm_calls || 0}</b><span>model calls seen${(t.models || []).length ? ": " + esc(t.models.join(", ")) : ""}</span></div>
      ${ai ? `<div class="tile"><b>${ai.calls} · ${money(ai.cost)}</b><span>Atlas's own AI checking this run</span></div>` : ""}</div>
      ${(tr.checks || []).length ? `<div style="display:flex;gap:6px;flex-wrap:wrap;margin:-4px 0 12px">${tr.checks.map(c => `<span class="pill ${c.status === "pass" ? "p-ok" : "p-bad"}" style="white-space:normal" title="${esc(c.detail)}">${c.status === "pass" ? "✓" : "✗"} ${esc(c.check)}: ${esc(c.detail)}</span>`).join("")}</div>` : ""}`;
  }

  async function load(tid) {                   // scr(): an answer that comes after the page was left is never delivered
    V.tr = await scr(`/api/studio/trace?id=${encodeURIComponent(PID)}&trace=${encodeURIComponent(tid)}`);
    V.cmp = V.other ? await scr(`/api/studio/trace/compare?id=${encodeURIComponent(PID)}&a=${encodeURIComponent(V.other)}&b=${encodeURIComponent(tid)}`).catch(() => null) : null;
  }

  function draw() {
    const box = $("#flowbox"); if (!box) return;
    if (!V.list.length) {
      box.innerHTML = `<div class="kcard"><h3>No agent flow yet</h3><p class="muted" style="margin:0">When Atlas runs a workflow with stages or a playbook of agents, its flow shows here: every agent, what it got, what it gave back, its model calls, tokens and cost, live while it runs.</p></div>`;
      return;
    }
    const tr = V.tr, same = V.list.filter(x => x.id !== tr.id && x.name === tr.name);
    const opt = x => `${esc(x.name)} · ${when(x.started)} · ${esc(STATE[x.status] || x.status)}${x.totals && x.totals.cost != null ? " · " + money(x.totals.cost) : ""}`;
    box.innerHTML = `<div class="fbar"><select data-fpick>${V.list.map(x => `<option value="${esc(x.id)}" ${x.id === tr.id ? "selected" : ""}>${opt(x)}</option>`).join("")}</select>
        <select data-fcmp><option value="">Compare with another run…</option>${same.map(x => `<option value="${esc(x.id)}" ${x.id === V.other ? "selected" : ""}>${opt(x)}</option>`).join("")}</select>
        ${tr.status === "running" ? '<span class="live"><i></i>Live: updates by itself</span>' : ""}</div>
      ${summary(tr)}
      ${V.cmp ? `<div class="kcard" style="background:#fffbeb"><h3>What changed from the other run</h3><ul style="margin:0">${V.cmp.summary.map(l => `<li>${esc(l)}</li>`).join("")}</ul><p class="muted" style="margin:6px 0 0">Click a step to see its output side by side.</p></div>` : ""}
      <div class="kcard"><h3>${esc(tr.name)} <span class="muted" style="font-weight:400">(click a step to see what went in and what came out)</span></h3>${diagram(tr, V.cmp)}</div>
      ${V.sel ? detail(tr, V.sel, V.cmp) : ""}
      ${timeline(tr)}
      ${(tr.notes || []).length ? `<div class="kcard"><h3>Notes</h3><ul style="margin:0">${tr.notes.map(n => `<li>${esc(n)}</li>`).join("")}</ul></div>` : ""}`;
  }

  function poll() {
    clearTimeout(V.timer);
    if (!V.tr || V.tr.status !== "running") return;
    V.timer = setTimeout(async () => {
      if (!$("#flowbox") || PID !== V.pid) return;
      try { await load(V.tr.id); draw(); } catch (e) { /* keep the last picture */ }
      poll();
    }, 3000);
  }

  window.flows = async function () {
    const box = $("#flowbox"); if (!box) return;
    clearTimeout(V.timer); V.pid = PID; V.tr = null; V.list = [];          // nothing of the project shown before is carried over
    try { V.list = await scr("/api/studio/traces?id=" + encodeURIComponent(PID)); } catch (e) { box.innerHTML = `<div class="empty">Could not load: ${esc(e.message)}</div>`; return; }
    if (PID !== V.pid) return;
    const want = sessionStorage.getItem("atlas_trace"); sessionStorage.removeItem("atlas_trace");
    const pick = (want && V.list.find(x => x.id === want)) || V.list[0];
    V.other = ""; V.sel = null;
    if (pick) { await load(pick.id); V.sel = (V.tr.nodes.find(n => n.status === "running") || {}).id || null; }
    draw(); poll();
    box.onclick = e => { const n = e.target.closest("[data-fnode]"); if (n) { V.sel = V.sel === n.dataset.fnode ? null : n.dataset.fnode; draw(); } };
    box.onchange = async e => {
      if (e.target.matches("[data-fpick]")) { V.other = ""; V.sel = null; await load(e.target.value); draw(); poll(); }
      if (e.target.matches("[data-fcmp]")) { V.other = e.target.value; await load(V.tr.id); draw(); }
    };
  };
})();
