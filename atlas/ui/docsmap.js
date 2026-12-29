// The "Documents & data" and "App map" pages, written for someone who is not a tester.
// Documents & data: what the product should do (documents), the words Atlas types (test data), and what Atlas left on the site (clean-up list).
// App map: every page Atlas saw, grouped by area, with what is on it and whether a test uses it.
(function () {
  const css = `
  .dm .steps{display:grid;grid-template-columns:repeat(auto-fit,minmax(220px,1fr));gap:10px;margin-bottom:14px}
  .dm .step{border:1px solid #fed7aa;background:#fff7ed;border-radius:12px;padding:12px 14px;font-size:var(--fs-sm,13px);line-height:1.45}
  .dm .step b{display:block;font-size:14px;margin-bottom:2px;color:#9a3412}
  .dm .doc{display:flex;align-items:center;gap:10px;border:1px solid #eef2f7;border-radius:10px;padding:9px 12px;margin-bottom:8px;background:#fcfcfd}
  .dm .doc .ic{width:30px;height:30px;border-radius:8px;background:#ffedd5;color:#c2410c;display:grid;place-items:center;font-weight:700;flex:none}
  .dm .doc .nm{flex:1;min-width:0}
  .dm .doc .nm b{display:block;white-space:nowrap;overflow:hidden;text-overflow:ellipsis}
  .dm .doc a{color:#b91c1c;text-decoration:none;font-size:var(--fs-xs,12px)}
  .dm td.when{white-space:nowrap;color:#64748b;width:110px}
  .dm td.what{width:150px}
  .dm td .long{display:block;max-width:640px;overflow:hidden;text-overflow:ellipsis;white-space:nowrap}
  .dm .tdrow{display:grid;grid-template-columns:1fr 2fr;gap:8px;margin-bottom:8px}
  .dm .tdhead{display:grid;grid-template-columns:1fr 2fr;gap:8px;margin-bottom:4px;font-size:var(--fs-xs,12px);color:#64748b;font-weight:600}
  .dm details.more>summary{cursor:pointer;color:#c2410c;margin-top:8px;font-size:var(--fs-sm,13px)}
  .dm .area{font-size:var(--fs-xs,12px);text-transform:uppercase;letter-spacing:.06em;color:#64748b;font-weight:700;margin:16px 0 6px}
  .dm details.kgrp>summary{display:flex;gap:8px;align-items:center;flex-wrap:wrap}
  .dm details.kgrp>summary .t{flex:1;min-width:200px}
  .dm details.kgrp>summary .addr{color:#94a3b8;font-size:var(--fs-xs,12px);margin-left:6px}
  .dm .pgbody{padding:4px 16px 14px 30px;display:grid;grid-template-columns:repeat(auto-fit,minmax(260px,1fr));gap:10px 18px;font-size:var(--fs-sm,13px)}
  .dm .pgbody h4{margin:0 0 3px;font-size:var(--fs-xs,12px);text-transform:uppercase;letter-spacing:.05em;color:#64748b}
  .dm .pgbody .wide{grid-column:1/-1}
  .dm .chips span{display:inline-block;border:1px solid #e2e8f0;border-radius:999px;padding:1px 8px;margin:2px 4px 2px 0;font-size:var(--fs-xs,12px);background:#fff}
  `;
  kit.css(css);

  const DOCKIND = {user_guide: "User guide", requirements: "Requirements", api_doc: "List of the site's data calls", tech_doc: "Technical document", test_cases: "Test cases", design: "Design", other: "Other document"};
  const DID = {"file added": "Added a file", "file made": "Made a sample file", "button pressed": "Pressed a button", "text typed": "Typed text", "playbook run": "Started an agent run", "golden run": "Asked the site's AI the test questions", "agent run": "Started an agent run", "workflow run": "Ran the workflow",
    "record": "Created a record", "api record": "Created a record", "upload": "Uploaded a file"};
  const did = k => DID[k] || (k ? k.charAt(0).toUpperCase() + k.slice(1) : "Something");
  const {plural} = kit;

  // ------------------------------------------------------------------ Documents & data
  window.docsPageHtml = function (sv, td, gap) {
    const docs = sv.docs || [], created = td.created || [];
    const steps = `<div class="steps">
      <div class="step"><b>1. Documents</b>Guides or requirements that say what the site should do. Atlas writes tests from them and checks the site against them.</div>
      <div class="step"><b>2. Test data</b>Names, numbers and words Atlas types into forms. Passwords never go here: they go in Credentials.</div>
      <div class="step"><b>3. What Atlas created</b>Everything Atlas added on the site while testing. Atlas never deletes, so this is the list to clean up.</div></div>`;

    const docHtml = `<div class="kcard"><h3>Documents <span class="n">${docs.length}</span></h3>
      <p class="lead">What the site is supposed to do. The more Atlas knows, the better its tests: a user guide is the most useful.</p>
      ${docs.map(d => `<div class="doc"><div class="ic">${esc((d.name.split(".").pop() || "?").slice(0, 3).toUpperCase())}</div><div class="nm"><b title="${esc(d.name)}">${esc(d.name)}</b><span class="muted" style="font-size:var(--fs-xs,12px)">${esc(DOCKIND[d.kind] || String(d.kind || "").replace(/_/g, " "))}</span></div>
        <a href="#" data-deldoc="${esc(d.name)}" title="Remove this document from the project">Remove</a></div>`).join("") || '<p class="muted" style="margin:0 0 10px">No documents yet.</p>'}
      <button class="btn ${docs.length ? "" : "pri"}" data-dmgo="add documents">＋ Add documents</button> <span class="muted" style="font-size:var(--fs-xs,12px)">Opens the Playground, where you pick the files.</span></div>`;

    const GST = {tested: ["Tested", "p-ok"], not_tested: ["No test yet", "p-warn"], missing_in_app: ["Not found on the site", "p-bad"]};
    const gapHtml = gap && gap.features && gap.features.length ? `<div class="kcard"><h3>Do the documents and the site match? <span class="muted" style="font-weight:400;font-size:var(--fs-xs,12px)">checked ${ago(gap.at)}</span></h3>
      <p class="lead">Every feature the documents describe, and whether Atlas found it on the site and tested it.</p>
      <div class="tiles"><div class="tile"><b>${gap.features.length}</b><span>features in the documents</span></div><div class="tile"><b style="color:#166534">${gap.counts.tested}</b><span>tested</span></div>
        <div class="tile"><b style="color:#92400e">${gap.counts.not_tested}</b><span>found, no test yet</span></div><div class="tile"><b style="color:#991b1b">${gap.counts.missing_in_app}</b><span>described but not found on the site</span></div>
        ${gap.undocumented.length ? `<div class="tile"><b>${gap.undocumented.length}</b><span>pages on the site the documents never mention</span></div>` : ""}</div>
      <table><thead><tr><th>Feature in the documents</th><th>On the site</th><th>Notes</th></tr></thead><tbody>${gap.features.map(f => `<tr><td><b>${esc(f.name)}</b></td><td><span class="pill ${GST[f.status][1]}">${GST[f.status][0]}</span></td>
        <td class="muted">${esc(f.note || "")}${f.screen ? ` Page: ${esc(f.screen)}.` : ""}${f.covered_by.length ? ` ${plural(f.covered_by.length, "test")} check it.` : ""}</td></tr>`).join("")}</tbody></table>
      ${gap.undocumented.length ? `<p style="margin:10px 0 0"><b>On the site but not in the documents:</b> ${gap.undocumented.map(x => esc(x.name)).join(", ")}</p>` : ""}</div>` : "";

    const tdHtml = `<div class="kcard"><h3>Your test data <span class="n">${td.values.length}</span></h3>
      <p class="lead">Values you want Atlas to type when it fills a form, for example a project name your team will recognise. Leave it empty and Atlas makes up safe values that start with “ATLAS-TEST”.</p>
      <div class="tdhead"><span>What it is</span><span>Value to type</span></div>
      <div id="tdrows">${[...td.values, {key: "", value: ""}, {key: "", value: ""}].map(v => `<div class="tdrow"><input class="tdk" placeholder="e.g. Project name" value="${esc(v.key)}"><input class="tdv" placeholder="e.g. ATLAS-TEST Tower" value="${esc(v.value)}"></div>`).join("")}</div>
      <button class="btn pri" id="tdsave">Save test data</button> <span class="muted" style="font-size:var(--fs-xs,12px)">New test cases use these values by themselves.</span>
      <div style="margin-top:18px;padding-top:14px;border-top:1px solid #f1f5f9"><b>Sample values for every form on the site</b>
        <p class="lead" style="margin:2px 0 8px">Atlas looks at each form and suggests good values, wrong values the site should refuse, and anything it still needs from you (for example a real file).</p>
        <button class="btn" id="tdgen">Make sample values</button> <span id="tdgenn" class="muted"></span><div id="tdgenout"></div></div></div>`;

    // group the clean-up list: the same thing done again right after is one row with a count
    const rows = [];
    created.slice().reverse().forEach(c => { const last = rows[rows.length - 1]; if (last && last.kind === c.kind && last.name === c.name) { last.n++; } else rows.push({...c, n: 1}); });
    const byKind = {};
    created.forEach(c => byKind[c.kind] = (byKind[c.kind] || 0) + 1);
    const row = c => `<tr><td class="when">${ago(c.at)}</td><td class="what"><span class="pill">${esc(did(c.kind))}</span></td><td><span class="long" title="${esc(c.name + " " + (c.note || ""))}"><b>${esc(c.name)}</b>${c.n > 1 ? ` <span class="pill">×${c.n}</span>` : ""} <span class="muted">${esc(c.note || "")}</span></span></td></tr>`;
    const madeHtml = `<div class="kcard"><h3>What Atlas created on the site <span class="n">${created.length}</span>
        ${created.length ? `<a class="btn" style="text-decoration:none;font-size:var(--fs-xs,12px);margin-left:auto" href="/api/studio/testdata.csv?id=${encodeURIComponent(PID)}" download="${esc(PID)}-created-data.csv">⬇ Download the list</a>` : ""}</h3>
      <p class="lead">Atlas never deletes anything on the site. Use this list to remove test records afterwards; everything it typed starts with “ATLAS-TEST”.</p>
      ${created.length ? `<div class="tiles">${Object.entries(byKind).sort((a, b) => b[1] - a[1]).map(([k, n]) => `<div class="tile"><b>${n}</b><span>${esc(did(k))}</span></div>`).join("")}</div>
        <table><thead><tr><th>When</th><th>What Atlas did</th><th>Details</th></tr></thead><tbody>${rows.slice(0, 12).map(row).join("")}</tbody></table>
        ${rows.length > 12 ? `<details class="more"><summary>Show all ${rows.length} rows</summary><table><tbody>${rows.slice(12).map(row).join("")}</tbody></table></details>` : ""}`
        : '<p class="muted" style="margin:0">Nothing yet: Atlas has not created anything on the site.</p>'}</div>`;

    return `<div class="dm kit">${steps}${docHtml}${gapHtml}${tdHtml}${madeHtml}</div>`;
  };

  // ------------------------------------------------------------------ App map
  const first = p => (p.path || "/").split("/").filter(Boolean)[0] || "";
  const areaName = a => a ? a.charAt(0).toUpperCase() + a.slice(1).replace(/[-_]/g, " ") : "Main pages";

  window.mapPageHtml = function (amap) {
    if (!amap.pages.length) return `<div class="dm kit"><div class="kcard"><h3>Nothing explored yet</h3><p class="lead">Open the Playground and press “Build my test suite”. Atlas opens every page (only looking, never submitting) and draws the map here.</p></div></div>`;
    const t = amap.totals;
    const tiles = [[t.pages, "pages"], [t.forms, "forms that open from a button"], [t.tabs, "tabs inside pages"], [t.workflows, t.workflows === 1 ? "page with stages (a workflow)" : "pages with stages (workflows)"],
      [t.uploads, "places to upload a file"], [t.apis, "data calls behind the pages"]];
    const size = {};                                                  // an area is a first part of the address shared by two pages or more; the rest are main pages
    amap.pages.forEach(p => size[first(p)] = (size[first(p)] || 0) + 1);
    const areaOf = p => size[first(p)] > 1 ? first(p) : "";
    const areas = {};
    amap.pages.forEach(p => (areas[areaOf(p)] = areas[areaOf(p)] || []).push(p));
    const order = Object.keys(areas).sort((a, b) => (a === "" ? -1 : b === "" ? 1 : 0));
    const list = vals => vals.length ? `<div class="chips">${vals.map(v => `<span>${esc(v)}</span>`).join("")}</div>` : "";
    const page = p => `<details class="kgrp"><summary><span class="t"><b class="ar">${esc(p.name)}</b><span class="addr">${esc(p.path)}</span></span>
        ${p.error ? `<span class="pill p-bad">${esc(p.error)}</span>` : ""}${p.forms.length ? `<span class="pill">${plural(p.forms.length, "form")}</span>` : ""}${p.tabs.length ? `<span class="pill">${plural(p.tabs.length, "tab")}</span>` : ""}
        ${p.stages.length ? `<span class="pill">workflow of ${p.stages.length} stages</span>` : ""}${p.uploads.length || p.forms.some(f => f.files.length) ? '<span class="pill">file upload</span>' : ""}
        ${p.undocumented ? '<span class="pill p-warn" title="No document mentions this page">not in the documents</span>' : ""}
        ${p.tests.length ? `<span class="pill p-ok">${plural(p.tests.length, "test")}</span>` : '<span class="pill p-warn">no test yet</span>'}</summary>
      <div class="pgbody">
        ${p.documented ? `<div class="wide"><h4>What the documents call it</h4>${esc(p.documented)}</div>` : ""}
        ${p.buttons.length ? `<div><h4>Buttons</h4>${list(p.buttons)}</div>` : ""}
        ${p.fields.length ? `<div><h4>Boxes to fill</h4>${list(p.fields)}</div>` : ""}
        ${p.uploads.length ? `<div><h4>File uploads</h4>${list(p.uploads)}</div>` : ""}
        ${p.forms.length ? `<div class="wide"><h4>Forms (they open when you press a button)</h4>${p.forms.map(f => `<div style="margin:3px 0">“<b>${esc(f.opener)}</b>” asks for ${f.fields.length ? f.fields.map(x => esc(x) + (f.required.includes(x) ? " (must fill)" : "")).join(", ") : "nothing"}${f.files.length ? `, files: ${f.files.map(esc).join(", ")}` : ""}${f.buttons.length ? `<span class="muted">, then: ${f.buttons.map(esc).join(" or ")}</span>` : ""}</div>`).join("")}</div>` : ""}
        ${p.tabs.length ? `<div class="wide"><h4>Tabs</h4>${p.tabs.map(x => `<div style="margin:3px 0"><b>${esc(x.name)}</b> <span class="muted">${[...x.buttons, ...x.fields].map(esc).slice(0, 8).join(", ")}</span></div>`).join("")}</div>` : ""}
        ${p.stages.length ? `<div class="wide"><h4>Stages, in order</h4>${p.stages.map((g, i) => `${i + 1}. ${esc(g.name)}`).join("  →  ")}</div>` : ""}
        <div class="wide"><h4>Tested by</h4>${p.tests.length ? p.tests.map(x => esc(x.title)).join(" · ") : '<span class="muted">No test opens this page yet.</span>'}</div>
        ${p.apis.length ? `<div class="wide"><details><summary class="muted" style="cursor:pointer;font-size:var(--fs-xs,12px)">Data calls this page makes (${p.apis.length}), for developers</summary><div class="muted" style="font-size:var(--fs-xs,12px);margin-top:4px">${p.apis.map(esc).join(" · ")}</div></details></div>` : ""}
      </div></details>`;
    return `<div class="dm kit"><div class="kcard"><h3>What Atlas found on the site</h3>
        <p class="lead">Atlas opened every page it could reach ${ago(amap.at)}. It only looked: nothing was saved or sent. Click a page to see what is on it and which tests use it.</p>
        <div class="tiles">${tiles.map(([n, l]) => `<div class="tile"><b>${n || 0}</b><span>${esc(l)}</span></div>`).join("")}
          <div class="tile"><b style="color:${t.untested ? "#92400e" : "#166534"}">${t.untested ? t.untested : "✓"}</b><span>${t.untested ? "pages with no test yet" : "every page has a test"}</span></div></div>
        <button class="btn" id="preexplore">↻ Explore the site again</button> <span class="muted" style="font-size:var(--fs-xs,12px)">Looks at every page again (only looking) and tells you what changed.</span></div>
      ${order.map(a => `<div class="area">${esc(areaName(a))} <span style="font-weight:400">· ${plural(areas[a].length, "page")}</span></div>${areas[a].map(page).join("")}`).join("")}</div>`;
  };

  // the "Add documents" button: go to the Playground and ask there
  document.addEventListener("click", e => {
    const b = e.target.closest("[data-dmgo]"); if (!b) return;
    toAtlas({type: "text", text: b.dataset.dmgo});
  });
})();
