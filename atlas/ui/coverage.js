// Coverage tab: everything about what is tested and what is not, in one place.
// Top: two plain progress bars. Below, three views: every kind of testing, every page and button, and the tests Atlas thought of.
(function () {
  const css = `
  #covbox .hero{display:grid;grid-template-columns:1fr 1fr;gap:18px}
  #covbox .meter b{font-size:26px;display:block;line-height:1.2}
  #covbox .meter .lab{font-weight:600;margin-bottom:2px}
  #covbox .key{display:flex;gap:12px;flex-wrap:wrap;font-size:var(--fs-xs,12px);color:#475569}
  #covbox .key span::before{content:"";display:inline-block;width:9px;height:9px;border-radius:2px;margin-right:5px;background:var(--c)}
  #covbox .seg{display:inline-flex;border:1px solid var(--line,#e2e8f0);border-radius:10px;overflow:hidden;margin:2px 0 14px;background:#fff}
  #covbox .seg button{font:inherit;border:0;background:none;padding:8px 16px;cursor:pointer;color:#334155;transition:background .15s}
  #covbox .seg button+button{border-left:1px solid var(--line,#e2e8f0)}
  #covbox .seg button.on{background:#fff7ed;color:#c2410c;font-weight:600}
  #covbox .kinds{display:grid;grid-template-columns:repeat(auto-fill,minmax(150px,1fr));gap:10px;margin-bottom:12px}
  #covbox .kind{border:1px solid #eef2f7;border-radius:10px;padding:8px 12px;background:#fcfcfd;font-size:var(--fs-sm,13px)}
  #covbox details.kgrp>summary{display:grid;grid-template-columns:1fr 160px 110px;gap:12px;align-items:center}
  #covbox .row{display:grid;grid-template-columns:1fr auto;gap:12px;padding:8px 14px 8px 30px;border-top:1px solid #f1f5f9;font-size:var(--fs-sm,13px)}
  #covbox .row .sub{color:#64748b;font-size:var(--fs-xs,12px);margin-top:2px}
  #covbox .tag{display:inline-block;margin-left:6px;font-size:var(--fs-xs,12px);color:#854d0e;background:#fef9c3;border-radius:999px;padding:0 7px;font-weight:600}
  @media (max-width:900px){#covbox .hero{grid-template-columns:1fr}#covbox details.kgrp>summary{grid-template-columns:1fr 90px}#covbox details.kgrp>summary .bar{display:none}}
  `;
  kit.css(css);

  const C = {tested: "#22c55e", planned: "#60a5fa", missing: "#f87171", needs: "#fbbf24", blocked: "#fbbf24", grey: "#e2e8f0"};
  const KIND_ST = {tested: ["Tested", "p-ok"], planned: ["In the suite, not proven yet", "p-info"], missing: ["Not covered yet", "p-bad"], needs: ["Needs something from you", "p-warn"],
    inside: ["Only from inside the product", ""], atlas: ["Atlas does this itself", ""], "n/a": ["Does not apply", ""], concept: ["Background idea", ""]};
  const KIND_TILES = [["open", "Still to do", "Not covered yet, or waiting for something from you"], ["tested", "Tested", "A test of this kind ran"],
    ["planned", "Not proven yet", "Tests exist, but none has run and looked at this"], ["missing", "Not covered", "No test of this kind yet"],
    ["needs", "Needs you", "Atlas needs a login, a file or a yes from you"], ["inside", "Inside only", "Can only be checked from inside the product"], ["all", "Everything", "The whole list"]];
  const PART_ST = {tested: ["Tested", "p-ok", "tested"], not_run: ["Not run yet", "p-info", "planned"], no_test: ["No test yet", "p-bad", "missing"], blocked: ["Could not reach", "p-warn", "blocked"]};
  const PART_TILES = [["all", "Found", "Everything exploring found on the site"], ["tested", "Tested", "A test really used it"], ["not_run", "Not run yet", "A test exists but has not run"],
    ["no_test", "No test yet", "Nothing tests it yet"], ["blocked", "Could not reach", "The test could not get to it"]];
  const PART_KIND = {page: "Pages", button: "Buttons", field: "Fields to fill", tab: "Tabs", upload: "File uploads", api: "Data calls behind the pages"};
  const ONE_KIND = {page: "page", button: "button", field: "field", tab: "tab", upload: "file upload", api: "data call"};
  const V = {view: "kinds", kf: "open", pf: "all", map: null, cov: null, pid: null};

  const {pct, bar} = kit;

  function hero() {
    const m = V.map && V.map.summary, c = V.cov && V.cov.totals;
    const kinds = m ? `<div class="meter"><div class="lab">Kinds of testing</div><b>${m.tested} of ${m.applicable} tested</b>
        ${bar([[m.tested, C.tested], [m.planned, C.planned], [m.needs, C.needs], [m.missing, C.missing]], m.applicable || 1)}
        <div class="key"><span style="--c:${C.tested}">${m.tested} tested</span><span style="--c:${C.planned}">${m.planned} not proven yet</span><span style="--c:${C.needs}">${m.needs} need you</span><span style="--c:${C.missing}">${m.missing} not covered</span></div>
        <div class="muted" style="margin-top:6px;font-size:var(--fs-xs,12px)">Of every kind of testing that fits this site (login, forms, AI answers, roles, speed…).</div></div>`
      : `<div class="meter"><div class="lab">Kinds of testing</div><div class="muted">Atlas has not worked out what this site is yet, so it cannot say which kinds of testing fit. Press “Work out what the site is”.</div></div>`;
    const parts = c && c.all ? `<div class="meter"><div class="lab">Parts of the site</div><b>${c.tested} of ${c.all} tested (${pct(c.tested, c.all)}%)</b>
        ${bar([[c.tested, C.tested], [c.not_run, C.planned], [c.blocked, C.blocked], [c.no_test, C.missing]], c.all)}
        <div class="key"><span style="--c:${C.tested}">${c.tested} tested</span><span style="--c:${C.planned}">${c.not_run} not run yet</span><span style="--c:${C.blocked}">${c.blocked} could not reach</span><span style="--c:${C.missing}">${c.no_test} no test</span></div>
        <div class="muted" style="margin-top:6px;font-size:var(--fs-xs,12px)">Every page, button, field and upload exploring found. Only opening a page does not count as testing it.</div></div>`
      : `<div class="meter"><div class="lab">Parts of the site</div><div class="muted">Nothing explored yet. Open the Playground and press “Build my test suite”.</div></div>`;
    return `<div class="kcard"><div class="hero">${kinds}${parts}</div>
      <div style="display:flex;gap:8px;flex-wrap:wrap;margin-top:14px">${V.map ? '<button class="btn pri" data-cact="ideas">Think of more tests</button>' : '<button class="btn pri" data-cact="understand">Work out what the site is</button>'}
      ${c && c.all ? `<a class="btn" style="text-decoration:none" href="/api/studio/coverage.csv?id=${encodeURIComponent(PID)}">Download the list</a>` : ""}</div></div>`;
  }

  function seg() {
    const n = ((V.map || {}).ideas || []).length;
    const opts = [["kinds", "By kind of testing"], ["parts", "By page and button"], ["ideas", `Tests Atlas thought of${n ? ` (${n})` : ""}`]];
    return `<div class="seg">${opts.map(([k, l]) => `<button data-cview="${k}" class="${V.view === k ? "on" : ""}">${esc(l)}</button>`).join("")}</div>`;
  }

  function hid(rows) {
    const n = st => rows.filter(r => st.includes(r.status)).length, parts = [[n(["tested"]), "tested"], [n(["planned"]), "in the suite, not proven yet"], [n(["missing", "needs"]), "still to do"],
      [n(["inside", "atlas", "n/a", "concept"]), "need no test here (do not apply, only from inside the product, or Atlas does it itself)"]];
    return parts.filter(([k]) => k).map(([k, t]) => `${k} ${t}`).join(", ");
  }

  function kindsView() {
    const m = V.map;
    if (!m) return `<div class="kcard muted">This list appears once Atlas has worked out what the site is.</div>`;
    const s = m.summary, count = {open: s.missing + s.needs, tested: s.tested, planned: s.planned, missing: s.missing, needs: s.needs, inside: s.inside, all: m.rows.length};
    const pick = r => V.kf === "all" || (V.kf === "open" ? ["missing", "needs"].includes(r.status) : r.status === V.kf);
    const groups = [];
    m.rows.forEach(r => { let g = groups.find(x => x.id === r.group); if (!g) groups.push(g = {id: r.group, name: r.group_name, rows: []}); g.rows.push(r); });
    const body = groups.map(g => {
      const shown = g.rows.filter(pick); if (!shown.length) return "";
      const hidden = g.rows.length - shown.length, tile = (KIND_TILES.find(t => t[0] === V.kf) || [, ""])[1];
      const fit = g.rows.filter(r => r.applies !== "no" && !["n/a", "concept", "atlas", "inside"].includes(r.status)), done = fit.filter(r => r.status === "tested").length;
      return `<details class="kgrp" ${V.kf !== "all" ? "open" : ""}><summary><b class="ar">${esc(g.name)}</b>${fit.length ? bar([[done, C.tested], [fit.length - done, C.grey]], fit.length, "sm") : "<span></span>"}
          <span class="muted" style="font-size:var(--fs-xs,12px);text-align:right">${fit.length ? `${done} of ${fit.length} tested` : "nothing to test"}${hidden ? ` · showing ${shown.length}` : ""}</span></summary>
        ${shown.map(r => `<div class="row"><div><b>${esc(r.name)}</b>${r.applies === "likely" ? '<span class="tag" title="Exploring only saw a hint of this">may apply</span>' : ""}
            <div class="sub">${esc(r.what)}</div>${r.detail ? `<div class="sub">${esc(r.detail)}</div>` : ""}</div>
          <div><span class="pill ${(KIND_ST[r.status] || [, ""])[1]}">${esc((KIND_ST[r.status] || [r.status])[0])}</span></div></div>`).join("")}
        ${hidden ? `<div class="row hiddenrow"><div class="sub">Only “${esc(tile)}” is shown. Hidden here: ${hid(g.rows.filter(r => !pick(r)))}.</div><div><button class="btn sm" data-ckf="all">Show all</button></div></div>` : ""}</details>`;
    }).join("");
    return `<div class="tiles">${KIND_TILES.map(([k, l, d]) => `<button class="tile ${V.kf === k ? "on" : ""}" data-ckf="${k}"><b>${count[k]}</b>${esc(l)}<small>${esc(d)}</small></button>`).join("")}</div>
      ${body || '<div class="kcard muted">Nothing here.</div>'}`;
  }

  function partsView() {
    const c = V.cov;
    if (!c || !c.items.length) return `<div class="kcard muted">Nothing explored yet. Open the Playground and press “Build my test suite”.</div>`;
    const kinds = Object.entries(c.by_kind).filter(([, v]) => v.all).map(([k, v]) => `<div class="kind"><b>${esc(PART_KIND[k] || k)}</b> <span class="muted">${v.tested} of ${v.all}</span>${bar([[v.tested, C.tested], [v.all - v.tested, C.grey]], v.all, "sm")}</div>`).join("");
    const rows = c.items.filter(i => V.pf === "all" || i.status === V.pf), pages = {};
    rows.forEach(i => (pages[i.page] = pages[i.page] || []).push(i));
    const name = p => p === "(api)" ? "Data calls behind the pages" : p === "(menu)" ? "Menu and header (on every page)" : p;
    const list = Object.entries(pages).map(([p, xs]) => {
      const all = c.items.filter(i => i.page === p), done = all.filter(i => i.status === "tested").length;
      return `<details class="kgrp" ${V.pf !== "all" ? "open" : ""}><summary><b class="ar">${esc(name(p))}</b>${bar([[done, C.tested], [all.length - done, C.grey]], all.length, "sm")}
          <span class="muted" style="font-size:var(--fs-xs,12px);text-align:right">${done} of ${all.length} tested</span></summary>
        ${xs.map(i => `<div class="row"><div>${esc(i.label)}${i.count > 1 ? ` <span class="muted">and ${i.count - 1} more like it</span>` : ""}
            <div class="sub">${esc([ONE_KIND[i.kind] || i.kind, i.via && "inside " + i.via, i.reason, i.tests.length && "checked by " + i.tests.join(", ")].filter(Boolean).join(" · "))}</div></div>
          <div><span class="pill ${PART_ST[i.status][1]}">${PART_ST[i.status][0]}</span></div></div>`).join("")}</details>`;
    }).join("");
    return `<div class="tiles">${PART_TILES.map(([k, l, d]) => `<button class="tile ${V.pf === k ? "on" : ""}" data-cpf="${k}"><b>${c.totals[k]}</b>${esc(l)}<small>${esc(d)}</small></button>`).join("")}</div>
      <div class="kinds">${kinds}</div>
      ${c.pages_left.length ? `<details class="kgrp"><summary><b class="ar">${c.pages_left.length} page${c.pages_left.length === 1 ? "" : "s"} seen but not fully explored</b><span></span><span></span></summary>${c.pages_left.map(p => `<div class="row"><div>${esc(p.path)}<div class="sub">${esc(p.why)}</div></div><div></div></div>`).join("")}</details>` : ""}
      ${list || '<div class="kcard muted">Nothing with this status.</div>'}
      <p class="muted" style="font-size:var(--fs-xs,12px)">A button repeated on every row of a table is listed once.</p>`;
  }

  function ideasView() {
    const ideas = (V.map || {}).ideas || [];
    if (!ideas.length) return `<div class="kcard"><h3>No ideas yet</h3><p class="muted" style="margin:6px 0 10px">Atlas reads what the site is and what is already tested, then suggests tests nobody wrote yet. They are added to the suite for you to check.</p><button class="btn pri" data-cact="ideas">Think of more tests</button></div>`;
    const how = {scenario: "Atlas runs it in the browser", check: "A check Atlas has built in", api: "Atlas sends a data call", question: "A question for the site's AI", manual: "A person tests it by hand"};
    return `<div class="kcard"><table><thead><tr><th>Test</th><th>Why it matters</th><th>How it is tested</th><th>Priority</th></tr></thead><tbody>${ideas.slice(0, 60).map(x => `<tr><td><b>${esc(x.title)}</b></td><td>${esc(x.why)}</td><td>${esc(how[x.how] || x.how)}</td><td>${esc(x.priority)}</td></tr>`).join("")}</tbody></table></div>`;
  }

  function draw() {
    const box = $("#covbox"); if (!box) return;
    box.innerHTML = hero() + seg() + (V.view === "parts" ? partsView() : V.view === "ideas" ? ideasView() : kindsView());
  }

  window.coverage = async function () {
    const box = $("#covbox"); if (!box) return;
    const pid = PID;
    if (V.pid !== pid) Object.assign(V, {view: "kinds", kf: "open", pf: "all", pid});
    const [cov, und] = await Promise.all([api("/api/studio/coverage?id=" + encodeURIComponent(pid)).catch(() => null), api("/api/studio/understanding?id=" + encodeURIComponent(pid)).catch(() => null)]);
    if (pid !== PID || !box.isConnected) return;
    V.cov = cov; V.map = und && und.map;
    if (!V.map && V.view === "kinds" && cov && cov.items.length) V.view = "parts";
    draw();
    box.onclick = e => {
      const t = e.target.closest("[data-cview],[data-ckf],[data-cpf],[data-cact]"); if (!t) return;
      if (t.dataset.cview) V.view = t.dataset.cview;
      else if (t.dataset.ckf) V.kf = t.dataset.ckf;
      else if (t.dataset.cpf) V.pf = t.dataset.cpf;
      else { toAtlas({type: "action", action: t.dataset.cact}); return; }
      draw();
    };
  };
})();

// Compliance report: every Atlas check placed against OWASP, privacy laws, WCAG and AI rules, with what was found.
async function complianceModal(pid) {
  const bg = document.createElement("div");
  bg.className = "modalbg";
  bg.innerHTML = `<div class="modal kit" style="max-width:980px;width:96vw;max-height:92vh;overflow:auto"><h3>Compliance report</h3><p style="color:var(--mut)">Working it out…</p></div>`;
  document.body.appendChild(bg);
  const box = bg.querySelector(".modal");
  const close = () => bg.remove();
  bg.onclick = e => { if (e.target === bg) close(); };
  let rep;
  try { rep = await api(`/api/studio/compliance?id=${encodeURIComponent(pid)}`); }
  catch (e) { box.innerHTML = `<h3>Compliance report</h3><p>Could not make the report: ${esc(e.message)}</p><button class="btn" id="cpx">Close</button>`; box.querySelector("#cpx").onclick = close; return; }
  const CLS = {"Problem found": "p-bad", "Passed": "p-ok", "Not run yet": "p-warn", "Skipped": "p-warn", "A person checks": ""};
  const t = rep.totals || {};
  const group = g => `<details class="kgrp" ${g.counts["Problem found"] ? "open" : ""}>
    <summary><b class="ar">${esc(g.name)}</b> <span style="color:var(--mut)">· ${Object.entries(g.counts).map(([k, v]) => `${v} ${esc(k.toLowerCase())}`).join(", ")}</span></summary>
    <table><tr><th style="width:90px">Rule</th><th>What it means</th><th style="width:130px">Result</th><th>What was found</th></tr>
      ${g.rows.map(r => `<tr><td style="white-space:nowrap">${esc(r.ref)}</td><td><b>${esc(r.rule)}</b><div style="color:var(--mut)">${esc(r.how)}</div></td>
        <td><span class="pill ${CLS[r.status] || ""}">${esc(r.status)}</span></td><td>${esc(r.detail)}</td></tr>`).join("")}
    </table></details>`;
  box.innerHTML = `<div style="display:flex;justify-content:space-between;align-items:center;gap:10px"><h3 style="margin:0">Compliance report</h3>
      <div style="display:flex;gap:8px"><a class="btn pri" style="text-decoration:none" href="/api/studio/compliance.xlsx?id=${encodeURIComponent(pid)}" download="${esc(pid)}-compliance-report.xlsx">⬇ Download (Excel)</a><button class="btn" id="cpx">Close</button></div></div>
    <p style="background:var(--soft, #f5f3ef);border-radius:8px;padding:8px 10px;margin:10px 0">${esc(rep.note)}</p>
    <div class="tiles">${Object.keys(CLS).map(k => `<div class="tile"><b>${t[k] || 0}</b><span>${esc(k.toLowerCase())}</span></div>`).join("")}</div>
    ${rep.groups.map(group).join("")}`;
  box.querySelector("#cpx").onclick = close;
}
