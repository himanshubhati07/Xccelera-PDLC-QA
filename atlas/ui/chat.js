/* Atlas chat, built like a modern assistant chat: one wide centred column, a big composer that grows, quick-action chips that follow what is happening, slash commands, attach
   menu, drag-and-drop, markdown-style text, copy buttons, a "working" indicator, and the live browser view as a drawer that opens by itself while a run is going.
   Loaded after index.html's own script: it replaces chat() and drawChat() and wraps drawLive(); polling, events and the message cards stay as they were. */
(function () {
  const SLASH = [
    {c: "/build", d: "Build the test suite, or add what is new to the one you have", ev: {type: "action", action: "build"}},
    {c: "/startover", d: "Throw the tests away and rebuild them all (many AI calls)", ev: {type: "action", action: "build_fresh"}},
    {c: "/run", d: "Start testing everything", ev: {type: "action", action: "run"}},
    {c: "/new", d: "Is anything new on the site?", ev: {type: "action", action: "check_changes"}},
    {c: "/docs", d: "Compare the documents with the application", ev: {type: "action", action: "gap_report"}},
    {c: "/workflow", d: "Run the staged workflow on a new test record", ev: {type: "text", text: "run the workflow"}},
    {c: "/continue", d: "I approved it: continue the workflow from where it is", ev: {type: "action", action: "wf_resume"}},
    {c: "/playbooks", d: "Find every playbook and role of the product", ev: {type: "action", action: "find_playbooks"}},
    {c: "/roles", d: "Compare what each role may do", ev: {type: "text", text: "test the roles"}},
    {c: "/explore", d: "Give the explorer agent a goal, in your own words", ev: {type: "action", action: "explore_form"}},
    {c: "/pause", d: "Pause the run", ev: {type: "action", action: "pause"}},
    {c: "/resume", d: "Resume the run", ev: {type: "action", action: "resume"}},
    {c: "/stop", d: "Stop the run (results so far are kept)", ev: {type: "action", action: "stop"}},
    {c: "/bugs", d: "Open the project page with the bugs", go: "projects"},
    {c: "/manual", d: "Manual testing", go: "manual"},
    {c: "/ai", d: "AI testing", go: "ai"},
    {c: "/autoapprove", d: "Let Atlas approve workflow gates by itself on a test site (off by default)", ev: {type: "action", action: "autoapprove_info"}},
    {c: "/mail", d: "Write a short e-mail about the open problems", ev: {type: "text", text: "write the e-mail report"}},
    {c: "/report", d: "Open the HTML report", url: () => `/api/studio/report.html?id=${encodeURIComponent(PID)}`},
  ];
  const DOCS = [["user_guide", "User guide"], ["technical", "Technical document"], ["architecture", "Architecture document"], ["api", "API document"], ["other", "Other document"]];

  /* ---------- text: a small markdown (bold, italic, code, links, lists, line breaks) ---------- */
  window.md = function (t) {
    const lines = String(t ?? "").split("\n"), out = [];
    let list = null;
    const inline = s => esc(s).replace(/`([^`]+)`/g, "<code>$1</code>").replace(/\*\*([^*]+)\*\*/g, "<b>$1</b>").replace(/(^|[\s(])_([^_]+)_(?=[\s).,!?]|$)/g, "$1<i>$2</i>")
      .replace(/(https?:\/\/[^\s<)]+)/g, '<a href="$1" target="_blank" rel="noopener">$1</a>');
    const close = () => { if (list) { out.push(`</${list}>`); list = null; } };
    for (const ln of lines) {
      let m;
      if ((m = ln.match(/^\s*[•\-*]\s+(.*)/))) { if (list !== "ul") { close(); out.push("<ul>"); list = "ul"; } out.push(`<li>${inline(m[1])}</li>`); }
      else if ((m = ln.match(/^\s*(\d+)[.)]\s+(.*)/))) { if (list !== "ol") { close(); out.push("<ol>"); list = "ol"; } out.push(`<li>${inline(m[2])}</li>`); }
      else if (!ln.trim()) { close(); out.push('<div class="gap"></div>'); }
      else { close(); out.push(`<p>${inline(ln)}</p>`); }
    }
    close();
    return out.join("");
  };

  /* ---------- context chips (what a person would most likely want next) ---------- */
  function chipsNow() {
    const r = S.run || {}, st = r.state, live = ["running", "paused", "paused_by_user"].includes(st);
    if (PID === HOME) return [{l: "Create a new project", fill: "Create a project called "}];
    if (S.resume && !live) return [{l: "✅ I approved it: continue from where it is", ev: {type: "action", action: "wf_resume"}, strong: true}, {l: "Run the workflow again from the start", ev: {type: "text", text: "run the workflow"}}];
    if (live) return [st === "paused_by_user" ? {l: "▶ Resume", ev: {type: "action", action: "resume"}} : {l: "⏸ Pause", ev: {type: "action", action: "pause"}}, {l: "■ Stop", ev: {type: "action", action: "stop"}, confirm: "Stop this run? The results so far are saved."}, {l: "What is it doing?", ev: {type: "text", text: "what are you doing right now?"}}];
    if (S.resume_run > 0 && !live && !(S.op && !S.op.ended)) return [{l: `▶ Continue the stopped run (${S.resume_run} left)`, ev: {type: "action", action: "resume_run"}, strong: true}, {l: "Run the whole suite again", ev: {type: "action", action: "run"}}];
    if (S.op && !S.op.ended) return [{l: "■ Stop", ev: {type: "action", action: "stop"}, confirm: "Stop this now? What is already saved is kept."}];
    if (!(S.suite > 0)) return [{l: "Explore the site and build my test suite", ev: {type: "action", action: "build"}}, {l: "📎 Add documents", docs: true}];
    return [{l: "Start testing everything", ev: {type: "action", action: "run"}}, {l: "Is anything new on the site?", ev: {type: "action", action: "check_changes"}}, {l: "Run the workflow", ev: {type: "text", text: "run the workflow"}},
      {l: "Compare documents with the app", ev: {type: "action", action: "gap_report"}}, {l: "Update the test suite", ev: {type: "action", action: "build"}}, {l: "Update the suite and run", ev: {type: "action", action: "update_run"}}, {l: "Open bugs", go: "projects"}];
  }
  function drawChips() {
    const box = $("#chips");
    if (!box) return;
    const cs = chipsNow();
    window.__chips = cs;
    box.innerHTML = cs.map((c, i) => `<button class="gchip${c.strong ? " strong" : ""}" data-chip="${i}">${esc(c.l)}</button>`).join("");
  }
  function runChip(c) {
    if (c.confirm && !confirm(c.confirm)) return;
    if (c.fill) { const i = $("#cin"); i.value = c.fill; i.focus(); grow(); return; }
    if (c.docs) return attachMenu();
    if (c.go) return go(c.go, PID);
    if (c.ev) { if (c.ev.type === "text") think(); sendEv(c.ev); }
  }

  /* ---------- composer ---------- */
  function grow() { const i = $("#cin"); if (!i) return; i.style.height = "auto"; i.style.height = Math.min(i.scrollHeight, 220) + "px"; $("#csend").disabled = !i.value.trim(); }
  function send() {
    const i = $("#cin"), v = i.value.trim();
    if (!v) return;
    hideMenu();
    const sl = SLASH.find(x => x.c === v.split(/\s/)[0].toLowerCase());
    i.value = ""; grow();
    if (sl) return runSlash(sl);
    think();
    drawChat();
    sendEv({type: "text", text: v});
  }
  function runSlash(sl) {
    if (sl.go) return go(sl.go, PID);
    if (sl.url) return window.open(sl.url(), "_blank");
    if (sl.ev.type === "text") think();
    sendEv(sl.ev);
  }
  function think() { S.thinking = Date.now(); S.thinkingFrom = S.msgs.length; }
  function hideMenu() { const m = $("#gmenu"); if (m) m.style.display = "none"; }
  function showMenu(items, onPick) {
    const m = $("#gmenu");
    m.innerHTML = items.map((x, i) => `<div class="gm ${i === 0 ? "on" : ""}" data-i="${i}"><b>${esc(x.c || x.l)}</b><span>${esc(x.d || "")}</span></div>`).join("");
    m.style.display = items.length ? "block" : "none";
    m._items = items; m._pick = onPick; m._sel = 0;
  }
  function slashMenu() {
    const i = $("#cin"), v = i.value;
    if (!v.startsWith("/") || v.includes(" ")) return hideMenu();
    showMenu(SLASH.filter(x => x.c.startsWith(v.toLowerCase())), x => { $("#cin").value = ""; grow(); hideMenu(); runSlash(x); });
  }
  function attachMenu() {
    if (PID === HOME) return toast("Create or choose a project first");
    showMenu(DOCS.map(([k, l]) => ({l: "＋ " + l, d: "add a file to the project", k})), x => { hideMenu(); pickFiles(names => sendEv({type: "docs", files: names, kind: x.k})); });
  }

  /* ---------- the thinking indicator and the empty state ---------- */
  function working() {
    const r = S.run || {}, o = S.op;
    if (o && o.ended == null) return o.title;
    if (["running"].includes(r.state)) return "Testing";
    if (S.thinking && Date.now() - S.thinking < 60000) { const last = S.msgs[S.msgs.length - 1]; if (!last || last.who === "user" || S.msgs.length <= (S.thinkingFrom || 0)) return "Thinking"; }
    return "";
  }
  function emptyHtml() {
    const name = PID === HOME ? "" : ((PROJ.find(p => p.id === PID) || {}).name || "");
    const sug = PID === HOME ? [["Create a project", "Create a project called "]] : !(S.suite > 0) ? [["Explore the site and build a test suite", null, {type: "action", action: "build"}], ["Add the product's documents", "docs"]]
      : [["Start testing everything", null, {type: "action", action: "run"}], ["Is anything new on the site?", null, {type: "action", action: "check_changes"}], ["Run the staged workflow", null, {type: "text", text: "run the workflow"}], ["Compare the documents with the application", null, {type: "action", action: "gap_report"}]];
    return `<div class="gempty"><div class="glogo">✦</div><h1>${name ? "What shall we test in " + esc(name) + "?" : "What shall we test?"}</h1>
      <p>Ask in your own words. I explore the site, write the tests, run them and explain what I find. Type <kbd>/</kbd> for commands.</p>
      <div class="gsug">${sug.map((s, i) => `<button data-sug="${i}">${esc(s[0])}</button>`).join("")}</div></div>`;
  }

  /* ---------- drawing the conversation ---------- */
  window.drawChat = function () {
    const box = $("#msgs");
    if (!box) return;
    const near = box.scrollHeight - box.scrollTop - box.clientHeight < 140;
    let last = -1;
    for (let i = S.msgs.length - 1; i >= 0; i--) { const m = S.msgs[i]; if (m.who !== "user" && (m.buttons || m.fields || m.kind === "upload" || m.kind === "need_file")) { last = i; break; } }
    const keep = {};
    box.querySelectorAll("[data-f]").forEach(i => keep[i.dataset.f] = i.type === "checkbox" ? (i.checked ? "1" : "") : i.value);
    const shown = S.msgs.filter(m => !(m.kind === "text" && !m.text && !(m.buttons || []).length));
    const only = shown.length <= 2 && shown.every(m => m.who !== "user");
    let html = shown.map((m, i) => {
      const idx = S.msgs.indexOf(m), mine = m.who === "user";
      const inner = msgHtml(m, idx === last);
      const copy = !mine && (m.text || m.title) ? `<button class="gcopy" data-copy="${idx}" title="Copy">⧉</button>` : "";
      return `<div class="grow ${mine ? "me" : "bot"}">${mine ? "" : '<div class="gav">✦</div>'}<div class="gbody">${inner}${copy}</div></div>`;
    }).join("");
    if (only) html = emptyHtml() + html;
    const w = working();
    if (w) html += `<div class="grow bot"><div class="gav">✦</div><div class="gbody"><div class="gtyping"><i></i><i></i><i></i></div> <span class="gwork">${esc(w)}…</span></div></div>`;
    box.innerHTML = `<div class="gcol">${html}</div>`;
    box.querySelectorAll("[data-f]").forEach(i => { if (keep[i.dataset.f] !== undefined && keep[i.dataset.f] !== "") { if (i.type === "checkbox") i.checked = true; else i.value = keep[i.dataset.f]; } });
    if (near || S.stick) { box.scrollTop = box.scrollHeight; S.stick = false; }
    $("#jump").style.display = "none";
    drawChips();
  };
  /* message text: assistant words become formatted text (no box), the user's stay plain in their own bubble */
  const baseMsgHtml = window.msgHtml;
  window.msgHtml = function (m, live) {
    if ((m.kind === "text" || !m.kind) && m.who !== "user" && !(m.buttons || []).length) return `<div class="gtext">${md(m.text)}</div>`;
    if (m.kind === "text" && m.who === "user") return `<div class="gme">${esc(m.text)}</div>`;
    if (S.resume && (m.buttons || []).some(b => b.action === "wf_resume")) live = true;           // the continue button stays usable while the workflow waits for the tester
    return baseMsgHtml(m, live);
  };

  /* ---------- the live drawer ---------- */
  function liveOpen() { const r = S.run || {}; return S.liveOpen === null || S.liveOpen === undefined ? ["running", "paused", "paused_by_user"].includes(r.state) : S.liveOpen; }
  function applyLive() {
    const open = liveOpen(), p = $("#glive"), b = $("#livetoggle");
    if (!p) return;
    p.classList.toggle("open", open);
    b.textContent = open ? "Hide live" : "Watch live";
    b.classList.toggle("on", open);
  }
  const baseDrawLive = window.drawLive;
  window.drawLive = function (j) {
    baseDrawLive(j);
    const on = !!(j && j.state === "running"), d = $("#ldot2");
    if (d) d.classList.toggle("on", on);
    const pill = $("#gpill"), r = S.run || {};
    if (pill) { const t = r.state === "running" ? "Running" : r.state === "paused" ? "Needs you" : r.state === "paused_by_user" ? "Paused" : ""; pill.textContent = t; pill.className = "gpill " + (r.state || ""); pill.style.display = t ? "inline-block" : "none"; }
    const lp = $("#liveprog");
    if (lp && r.total && r.started && ["running", "paused", "paused_by_user"].includes(r.state)) {
      const el = Date.now() / 1000 + (S.skew || 0) - r.started, done = Math.max(r.idx || 0, 0), left = done > 0 ? Math.round(el / done * Math.max(r.total - done - 1, 0) / 60) : null;
      const lastOne = r.total - done - 1 <= 0;
      lp.textContent = `item ${Math.min(done + 1, r.total)} of ${r.total} · ${Math.floor(el / 60)} min` + (lastOne ? " · last item (its time is not known in advance)" : left !== null && el > 60 ? ` · about ${left} min left` : "");
    }
    /* heartbeat: when did the live picture last change? tells "running" from "stuck" at a glance */
    const sh = j && j.shot ? j.shot.n : null, age = $("#liveage");
    if (sh !== null && sh !== S.shotSeen) { S.shotSeen = sh; S.shotAt = Date.now(); }
    if (age) {
      const running = !!(j && j.state === "running");
      if (!running) { age.textContent = ""; }
      else if (!S.shotAt) { age.textContent = "starting…"; age.className = "liveage"; }
      else { const sec = Math.round((Date.now() - S.shotAt) / 1000); age.textContent = sec < 5 ? "live now" : `picture ${sec}s old`; age.className = "liveage" + (sec > 45 ? " stale" : sec > 15 ? " slow" : ""); age.title = sec > 45 ? "No new picture for a while: the page may be busy or waiting for the product" : "The browser picture updates while Atlas works"; }
    }
    applyLive();
    drawChips();
    if (working() && $("#msgs") && !document.querySelector(".gtyping")) drawChat();
    if (!working() && document.querySelector(".gtyping")) drawChat();
  };

  /* ---------- the page ---------- */
  window.chat = function () {
    S.since = 0; S.jobSince = 0; S.shot = 0; S.msgs = []; S.feed = []; S.run = {}; S.suite = 0; S.liveOpen = null; S.thinking = 0; S.stick = true;
    const name = PID === HOME ? "No project selected" : esc((PROJ.find(p => p.id === PID) || {}).name || "");
    $("#main").innerHTML = `<div class="gpt"><section class="gmain">
      <header class="ghead"><b>${name}</b><span id="gpill" class="gpill" style="display:none"></span><span style="flex:1"></span><button class="gaib" id="gai" type="button"></button><button class="gbtn" id="livetoggle">Watch live</button></header>
      <div id="opbar"></div>
      <div class="gscroll" id="msgs"></div><button id="jump" class="gjump" style="display:none">↓</button>
      <div class="gdock"><div class="gcol"><div class="gchips" id="chips"></div>
        <div class="gmenu" id="gmenu" style="display:none"></div>
        <div class="gcomposer"><button class="gattach" id="gattach" title="Add documents or files">＋</button>
          <textarea id="cin" rows="1" placeholder="${PID === HOME ? "Name your project to start, for example: My web shop" : "Ask or tell Atlas what to test…"}" autocomplete="off"></textarea>
          <button class="gsend" id="csend" disabled title="Send (Enter)">↑</button></div>
        <div class="ghint">Enter to send · Shift+Enter for a new line · <kbd>/</kbd> for commands · drop files here to add them as documents</div></div></div></section>
      <div class="glive" id="glive"><header><span class="livedot" id="ldot"></span><b>Watch live</b><span id="liveage" class="liveage"></span><span style="flex:1"></span><span id="liveprog" style="font-weight:400;font-size:var(--fs-xs);color:var(--mut);margin-right:8px"></span>
        <span id="runctl" style="display:none;gap:6px"><button class="gbtn" data-ctl="pause" id="cpause">⏸ Pause</button><button class="gbtn pri" data-ctl="resume" id="cresume" style="display:none">▶ Resume</button><button class="gbtn bad" data-ctl="stop">■ Stop</button></span></header>
        <div class="livebox" id="livebox">The browser picture appears here while Atlas works</div><div style="height:4px;background:#e2e8f0"><div id="livebar" style="height:4px;width:0;background:var(--acc2);transition:width .4s"></div></div>
        <div id="livemsg" style="padding:8px 12px;font-weight:600;border-bottom:1px solid var(--line)"></div><div class="feed" id="feed"></div></div></div>
      <div class="gdrop" id="gdrop">Drop the files to add them as documents</div>`;
    const box = $("#msgs"), cin = $("#cin");
    box.onclick = ev => {
      const c = ev.target.closest("[data-copy]");
      if (c) { const m = S.msgs[+c.dataset.copy]; navigator.clipboard && navigator.clipboard.writeText([m.title, m.text, ...(m.lines || [])].filter(Boolean).join("\n")); c.textContent = "✓"; setTimeout(() => c.textContent = "⧉", 1200); return; }
      const sg = ev.target.closest("[data-sug]");
      if (sg) { const s = (PID === HOME ? [["Create a project", "Create a project called "]] : !(S.suite > 0) ? [["", null, {type: "action", action: "build"}], ["", "docs"]] : [["", null, {type: "action", action: "run"}], ["", null, {type: "action", action: "check_changes"}], ["", null, {type: "text", text: "run the workflow"}], ["", null, {type: "action", action: "gap_report"}]])[+sg.dataset.sug];
        if (s[1] === "docs") return attachMenu(); if (s[1]) { cin.value = s[1]; cin.focus(); grow(); return; } if (s[2].type === "text") think(); return sendEv(s[2]); }
      const t = ev.target.closest("button"); if (!t || t.disabled) return;
      if (t.dataset.pick) { pickFiles(names => sendEv({type: "docs", files: names, kind: t.dataset.pick})); return; }
      if (t.dataset.needfile) { pickFiles(names => sendEv({type: "need_file", files: names}), t.dataset.accept, t.dataset.multi === "1"); return; }
      if (t.dataset.sub) { const m = S.msgs.find(x => x.n == t.dataset.sub), vals = {}; box.querySelectorAll("[data-f]").forEach(i => vals[i.dataset.f] = i.type === "checkbox" ? i.checked : i.value); t.disabled = true; Promise.resolve(sendEv({type: "form", name: m.name, values: vals})).catch(() => { t.disabled = false; }); return; }
      if (t.dataset.b !== undefined) {
        const m = S.msgs.find(x => x.n == t.dataset.m), b = m.buttons[+t.dataset.b];
        if (b.url && /^mailto:/.test(b.url)) { location.href = b.url; return; }
        if (b.url && /^(https?:\/\/|\/api\/)/.test(b.url)) { window.open(b.url, "_blank", "noopener"); return; }
        if (b.action === "open_report") { go("projects", PID); setTimeout(() => { const r = $("#runs"); if (r) { r.scrollIntoView(); r.querySelector("details") && (r.querySelector("details").open = true); } }, 700); return; }
        if (b.action === "open_tab") { if (b.trace) sessionStorage.setItem("atlas_trace", b.trace); go(b.tab || "overview", PID); return; }
        const {label, style, ...extra} = b;
        sendEv({...extra, type: "action", action: b.action});
      }
    };
    box.onscroll = () => { const far = box.scrollHeight - box.scrollTop - box.clientHeight > 240; $("#jump").style.display = far ? "block" : "none"; };
    $("#jump").onclick = () => { box.scrollTop = box.scrollHeight; };
    $("#chips").onclick = ev => { const b = ev.target.closest("[data-chip]"); if (b) runChip(window.__chips[+b.dataset.chip]); };
    $("#runctl").onclick = ev => { const t = ev.target.closest("[data-ctl]"); if (!t) return; if (t.dataset.ctl === "stop" && !confirm("Stop this run? The results so far are saved.")) return; sendEv({type: "action", action: t.dataset.ctl}); };
    $("#livetoggle").onclick = () => { S.liveOpen = !liveOpen(); applyLive(); };
    $("#gattach").onclick = () => { const m = $("#gmenu"); if (m.style.display === "block") hideMenu(); else attachMenu(); };
    $("#csend").onclick = send;
    cin.oninput = () => { grow(); slashMenu(); };
    cin.onkeydown = e => {
      const m = $("#gmenu");
      if (m.style.display === "block") {
        if (e.key === "ArrowDown" || e.key === "ArrowUp") { e.preventDefault(); m._sel = (m._sel + (e.key === "ArrowDown" ? 1 : m._items.length - 1)) % m._items.length; m.querySelectorAll(".gm").forEach((x, i) => x.classList.toggle("on", i === m._sel)); return; }
        if (e.key === "Enter" || e.key === "Tab") { if ($("#cin").value.startsWith("/")) { e.preventDefault(); m._pick(m._items[m._sel]); return; } }
        if (e.key === "Escape") { hideMenu(); return; }
      }
      if (e.key === "Enter" && !e.shiftKey && !e.isComposing) { e.preventDefault(); send(); }
    };
    $("#gmenu").onclick = e => { const x = e.target.closest("[data-i]"); const m = $("#gmenu"); if (x) m._pick(m._items[+x.dataset.i]); };
    document.addEventListener("click", ev => { if (!ev.target.closest("#gmenu,#gattach,#cin,[data-sug],[data-chip]")) hideMenu(); });
    const dz = $("#gdrop"), main = $(".gpt");
    ["dragenter", "dragover"].forEach(n => main.addEventListener(n, e => { if (e.dataTransfer && [...e.dataTransfer.types].includes("Files")) { e.preventDefault(); dz.style.display = "flex"; } }));
    ["dragleave", "drop"].forEach(n => main.addEventListener(n, e => { if (n === "drop" || e.target === dz) dz.style.display = "none"; }));
    main.addEventListener("drop", async e => {
      e.preventDefault();
      if (PID === HOME) return toast("Create or choose a project first");
      const files = [...(e.dataTransfer.files || [])], names = [];
      for (const f of files) {
        toast(`Uploading ${f.name} (${(f.size / 1048576).toFixed(1)} MB)…`);
        try { const r = await fetch(`/api/upload-raw?id=${encodeURIComponent(PID)}&name=${encodeURIComponent(f.name)}`, {method: "POST", headers: {"Content-Type": "application/octet-stream"}, body: f}); const j = await r.json().catch(() => ({})); if (!r.ok) throw new Error(j.error || r.statusText); names.push(j.file); }
        catch (x) { toast("Upload failed: " + f.name + " (" + x.message + ")"); }
      }
      if (names.length) sendEv({type: "docs", files: names, kind: "other"});
    });
    drawChat(); drawChips(); applyLive(); grow(); cin.focus();
    poll(); T = setInterval(poll, 1300);
  };

  route();
})();
