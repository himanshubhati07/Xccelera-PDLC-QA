// Insights tab: how the project's quality changes over time, from the saved runs and bugs.
// The pass rate of every run (bars), bugs found and fixed per week (two series), tests whose result keeps changing (flaky),
// tests that fail most often, and what changed since the run before. Every chart has a hover tooltip and a table of its numbers.
(function () {
  // colours: categorical slots 1 and 2 of the validated default palette (blue, orange); text stays in the page's own inks
  const C1 = "#257de0", C2 = "#f47230";
  kit.css(`
  #insbox .ihead li{margin:3px 0;line-height:1.5}
  #insbox .chart{position:relative}
  #insbox .chart svg{display:block;width:100%;height:auto;overflow:visible}
  #insbox .chart .grid line{stroke:#eef2f7}
  #insbox .chart .ax{fill:#64748b;font-size:15px}
  #insbox .chart .hit{fill:transparent;cursor:default}
  #insbox .chart .lab{fill:#191919;font-size:15px;font-weight:600}
  #insbox .tip{position:absolute;pointer-events:none;background:#191919;color:#fff;border-radius:8px;padding:7px 10px;font-size:12px;line-height:1.45;white-space:nowrap;
    transform:translate(-50%,-100%);margin-top:-8px;display:none;z-index:5;box-shadow:0 4px 14px rgba(0,0,0,.18)}
  #insbox .lg{display:flex;gap:14px;font-size:12px;color:#475569;margin:2px 0 6px}
  #insbox .lg i{display:inline-block;width:10px;height:10px;border-radius:3px;margin-right:5px;vertical-align:-1px}
  #insbox .hist{display:inline-flex;gap:3px;vertical-align:middle}
  #insbox .hist i{width:10px;height:10px;border-radius:50%;display:inline-block}
  #insbox .two{display:grid;grid-template-columns:1fr 1fr;gap:14px}
  @media (max-width:1100px){#insbox .two{grid-template-columns:1fr}}
  #insbox .rev{display:flex;gap:10px;align-items:flex-start;padding:8px 0;border-top:1px solid #eef2f7}
  #insbox .rev .what{flex:1;min-width:0}#insbox .rev .what small{display:block;color:#64748b;margin-top:2px;overflow-wrap:anywhere}
  #insbox .rev .btns{display:flex;gap:6px;flex-shrink:0}#insbox .rev .btn.on{background:#191919;color:#fff;border-color:#191919}
  #insbox .stp{display:inline-block;padding:1px 8px;border-radius:999px;font-size:12px;background:#f1f5f9;color:#334155}
  #insbox .stp.failed{background:#fee2e2;color:#991b1b}#insbox .stp.passed{background:#dcfce7;color:#166534}#insbox .stp.test_problem{background:#fef3c7;color:#92400e}
  #insbox details.tbl{margin-top:8px}#insbox details.tbl summary{cursor:pointer;color:#64748b;font-size:12px}
  `);
  const day = t => t ? new Date(t * 1000).toLocaleDateString(undefined, {day: "numeric", month: "short"}) : "";

  function tipOn(box, html, x, y) { const t = box.querySelector(".tip"); t.innerHTML = html; t.style.left = x + "px"; t.style.top = y + "px"; t.style.display = "block"; }
  function tipOff(box) { const t = box.querySelector(".tip"); if (t) t.style.display = "none"; }

  // one bar per run: its pass rate. Small runs (fewer than 5 tests) are drawn lighter and say so in the tooltip.
  function passChart(runs) {
    const W = 640, H = 210, L = 44, B = 26, T = 14, n = runs.length, cw = (W - L) / Math.max(n, 1), bw = Math.min(28, cw - 6);
    const y = v => T + (H - T - B) * (1 - v / 100);
    let g = `<g class="grid">${[0, 50, 100].map(v => `<line x1="${L}" x2="${W}" y1="${y(v)}" y2="${y(v)}"/><text class="ax" x="${L - 6}" y="${y(v) + 4}" text-anchor="end">${v}%</text>`).join("")}</g>`;
    runs.forEach((r, i) => {
      const x = L + i * cw + (cw - bw) / 2, v = r.pass_rate ?? 0, top = y(v), h = Math.max(H - B - top, r.pass_rate === null ? 0 : 1.5);
      const small = r.total < 5;
      g += `<path d="M${x},${H - B} V${top + Math.min(4, h)} q0,-4 4,-4 h${bw - 8} q4,0 4,4 V${H - B} Z" fill="${C1}" opacity="${small ? 0.35 : 1}"/>`;
      if (i === n - 1 && r.pass_rate !== null) g += `<text class="lab" x="${x + bw / 2}" y="${top - 5}" text-anchor="middle">${v}%</text>`;
      if (n <= 12 || i % Math.ceil(n / 12) === 0) g += `<text class="ax" x="${x + bw / 2}" y="${H - 8}" text-anchor="middle">${esc(day(r.at))}</text>`;
      g += `<rect class="hit" data-i="${i}" x="${L + i * cw}" y="${T}" width="${cw}" height="${H - T - B}"/>`;
    });
    return `<div class="chart" data-chart="pass"><svg viewBox="0 0 ${W} ${H}" role="img" aria-label="Pass rate of each run">${g}</svg><div class="tip"></div></div>`;
  }

  // bugs found and fixed per week: two bars per week with a 2px gap
  function bugChart(weeks) {
    const W = 640, H = 190, L = 34, B = 26, T = 12, n = weeks.length, cw = (W - L) / n, bw = Math.min(16, (cw - 10) / 2);
    const max = Math.max(1, ...weeks.map(w => Math.max(w.found, w.fixed)));
    const y = v => T + (H - T - B) * (1 - v / max);
    const bar = (x, v, c) => v ? `<path d="M${x},${H - B} V${y(v) + 3} q0,-3 3,-3 h${bw - 6} q3,0 3,3 V${H - B} Z" fill="${c}"/>` : "";
    let g = `<g class="grid">${[0, max].map(v => `<line x1="${L}" x2="${W}" y1="${y(v)}" y2="${y(v)}"/><text class="ax" x="${L - 6}" y="${y(v) + 4}" text-anchor="end">${v}</text>`).join("")}</g>`;
    weeks.forEach((w, i) => {
      const x = L + i * cw + (cw - 2 * bw - 2) / 2;
      g += bar(x, w.found, C1) + bar(x + bw + 2, w.fixed, C2);
      g += `<text class="ax" x="${L + i * cw + cw / 2}" y="${H - 8}" text-anchor="middle">${esc(new Date(w.week + "T00:00").toLocaleDateString(undefined, {day: "numeric", month: "short"}))}</text>`;
      g += `<rect class="hit" data-i="${i}" x="${L + i * cw}" y="${T}" width="${cw}" height="${H - T - B}"/>`;
    });
    return `<div class="lg"><span><i style="background:${C1}"></i>Bugs found</span><span><i style="background:${C2}"></i>Bugs fixed</span></div>
      <div class="chart" data-chart="bugs"><svg viewBox="0 0 ${W} ${H}" role="img" aria-label="Bugs found and fixed per week">${g}</svg><div class="tip"></div></div>`;
  }

  const STW = {passed: "passed", failed: "failed", test_problem: "the test's own fault"};
  const rn = r => r.name || (r.no ? "Run " + r.no : r.id);
  const pct = v => v === null || v === undefined ? "–" : v + "%";

  // Can the results be believed? Bugs marked "not a bug", failures that were the test's fault, and 10 results per run a person checks.
  function trustCard(t, pick) {
    const run = t.runs.find(r => r.id === pick) || t.runs.find(r => r.sample.length >= 5) || t.runs[0], T = t.total;      // first the newest run with enough results to check
    return `<div class="kcard" id="trust"><h3>Can we trust these results?</h3>
      <ul class="ihead" style="margin:4px 0 8px;padding-left:20px">${t.headline.map(x => `<li>${esc(x)}</li>`).join("")}</ul>
      <div class="tiles">
        <div class="tile"><b>${pct(T.false_alarm_pct)}</b><span>false alarms: ${T.invalid} of ${T.bugs} bugs marked “not a bug”</span></div>
        <div class="tile"><b>${pct(T.test_problem_pct)}</b><span>of failures were the test's own fault (${T.test_problems} of ${T.failures})</span></div>
        <div class="tile"><b>${pct(T.right_pct)}</b><span>right when a person checked (${T.right} of ${T.checked})</span></div>
      </div>
      ${t.runs.length ? `<details class="tbl"><summary>Per run, as a table</summary><table><tr><th>Run</th><th>Date</th><th>Bugs found</th><th>Marked “not a bug”</th><th>False alarms seen again</th><th>Failures</th><th>Test's own fault</th><th>Checked by a person</th><th>Atlas wrong</th></tr>
        ${t.runs.map(r => `<tr><td>${esc(rn(r))}</td><td>${esc(day(r.at))}</td><td>${r.bugs_found}</td><td>${r.bugs_invalid}</td><td>${r.false_alarms_again}</td><td>${r.failed + r.test_problems}</td><td>${r.test_problems}</td><td>${r.checked} of ${r.sample.length}</td><td>${r.wrong}</td></tr>`).join("")}</table></details>` : ""}
      ${run ? `<h4 style="margin:14px 0 4px">Check ${run.sample.length} result${run.sample.length === 1 ? "" : "s"} yourself</h4>
        <p class="lead">Atlas picked these results of the run at random. Open the site, look, and say whether Atlas was right. Your answers make the number above honest.</p>
        <label>Run <select id="trustrun">${t.runs.map(r => `<option value="${esc(r.id)}" ${r.id === run.id ? "selected" : ""}>${esc(rn(r))} · ${esc(day(r.at))} · ${r.checked} of ${r.sample.length} checked</option>`).join("")}</select></label>
        ${run.sample.map(x => `<div class="rev"><div class="what"><code>${esc(x.item)}</code> ${esc(x.title)} <span class="stp ${esc(x.status)}">Atlas said: ${esc(STW[x.status] || x.status)}</span><small>${esc(x.summary)}</small>${x.note ? `<small>Note: ${esc(x.note)}</small>` : ""}</div>
          <div class="btns"><button class="btn ${x.verdict === "right" ? "on" : ""}" data-rev="right" data-revrun="${esc(run.id)}" data-item="${esc(x.item)}">Atlas was right</button>
          <button class="btn ${x.verdict === "wrong" ? "on" : ""}" data-rev="wrong" data-revrun="${esc(run.id)}" data-item="${esc(x.item)}">Atlas was wrong</button>
          ${x.verdict ? `<button class="btn" data-rev="" data-revrun="${esc(run.id)}" data-item="${esc(x.item)}" title="Take the answer back">Undo</button>` : ""}</div></div>`).join("") || '<p class="muted">This run has no passed or failed results to check.</p>'}` : '<p class="muted">No runs yet.</p>'}
    </div>`;
  }

  const dot = s => `<i title="${esc(s)}" style="background:${s === "passed" ? "#16a34a" : "#dc2626"}"></i>`;

  function draw(box, d) {
    const runs = d.runs, last = [...runs].reverse().find(r => r.total >= 5) || runs[runs.length - 1];
    const ch = d.changes;
    box.innerHTML = `
      <div class="kcard"><h3>What this means</h3><ul class="ihead" style="margin:4px 0 0;padding-left:20px">${d.headline.map(x => `<li>${esc(x)}</li>`).join("")}</ul></div>
      ${d.trust ? trustCard(d.trust, box.dataset.trustrun) : ""}
      <div class="tiles">
        <div class="tile"><b>${runs.length}</b><span>runs saved</span></div>
        <div class="tile"><b>${last && last.pass_rate !== null ? last.pass_rate + "%" : "–"}</b><span>passed in the latest bigger run</span></div>
        <div class="tile"><b style="color:${ch.new_failures.length ? "#dc2626" : "inherit"}">${ch.new_failures.length}</b><span>newly failing since the run before</span></div>
        <div class="tile"><b>${d.flaky.length}</b><span>flaky tests (result keeps changing)</span></div>
        <div class="tile"><b>${d.bugs.open}</b><span>open bugs</span></div>
      </div>
      <div class="two">
        <div class="kcard"><h3>Pass rate of each run <span class="n">${runs.length}</span></h3>
          <p class="lead">Of the tests a run could judge, how many passed. Lighter bars are small runs (fewer than 5 tests): they say little about the whole product.</p>
          ${runs.length ? passChart(runs) : '<p class="muted">No runs yet.</p>'}
          ${runs.length ? `<details class="tbl"><summary>Numbers as a table</summary><table><tr><th>Run</th><th>Date</th><th>Tests</th><th>Passed</th><th>Failed</th><th>Skipped</th><th>Not proven</th><th>Other</th><th>Pass rate</th></tr>
            ${[...runs].reverse().map(r => `<tr><td>${esc(r.name || r.id)}</td><td>${esc(day(r.at))}</td><td>${r.total}</td><td>${r.passed}</td><td>${r.failed}</td><td>${r.skipped}</td><td>${r.unproven || 0}</td><td>${r.other || 0}</td><td>${r.pass_rate ?? "–"}${r.pass_rate !== null ? "%" : ""}</td></tr>`).join("")}</table></details>` : ""}</div>
        <div class="kcard"><h3>Bugs found and fixed per week</h3>
          <p class="lead">${esc(Object.entries(d.bugs.by_severity).map(([k, v]) => `${v} ${k}`).join(", ") || "No open bugs")} open now.</p>
          ${bugChart(d.bugs.weeks)}
          <details class="tbl"><summary>Numbers as a table</summary><table><tr><th>Week of</th><th>Found</th><th>Fixed</th></tr>${d.bugs.weeks.map(w => `<tr><td>${esc(w.week)}</td><td>${w.found}</td><td>${w.fixed}</td></tr>`).join("")}</table></details></div>
      </div>
      <div class="two">
        <div class="kcard"><h3>Since the run before <span class="n">${ch.new_failures.length + ch.fixed.length}</span></h3>
          ${ch.compared ? `<p class="lead">${esc(ch.compared[0])} → ${esc(ch.compared[1])}</p>` : '<p class="lead">Two runs are needed to compare.</p>'}
          ${ch.new_failures.length ? `<b>Newly failing (look at these first)</b><table>${ch.new_failures.map(x => `<tr><td><code>${esc(x.item)}</code></td><td>${esc(x.title)}</td></tr>`).join("")}</table>` : ""}
          ${ch.fixed.length ? `<b style="display:block;margin-top:8px">Fixed</b><table>${ch.fixed.map(x => `<tr><td><code>${esc(x.item)}</code></td><td>${esc(x.title)}</td></tr>`).join("")}</table>` : ""}
          ${ch.compared && !ch.new_failures.length && !ch.fixed.length ? '<p class="muted">No test changed between passed and failed.</p>' : ""}</div>
        <div class="kcard"><h3>Flaky tests <span class="n">${d.flaky.length}</span></h3>
          <p class="lead">Tests whose result changed between passed and failed at least twice in the last runs, without anyone changing them. Their result cannot be trusted until the cause is found.</p>
          ${d.flaky.length ? `<table><tr><th>Test</th><th>Last results (old → new)</th></tr>${d.flaky.map(x => `<tr><td><code>${esc(x.item)}</code> ${esc(x.title)}</td><td><span class="hist">${x.history.map(dot).join("")}</span></td></tr>`).join("")}</table>` : '<p class="muted">None: every test that ran several times kept the same result.</p>'}</div>
      </div>
      <div class="kcard"><h3>Failing most often <span class="n">${d.failing.length}</span></h3>
        <p class="lead">In the last 10 runs. A test that fails again and again is usually one real problem, or a test that needs fixing.</p>
        ${d.failing.length ? `<table><tr><th>Test</th><th>Failed</th><th>Ran</th></tr>${d.failing.map(x => `<tr><td><code>${esc(x.item)}</code> ${esc(x.title)}</td><td>${x.failed}</td><td>${x.ran}</td></tr>`).join("")}</table>` : '<p class="muted">No test failed in the last runs.</p>'}</div>`;
    const hover = (sel, html) => {
      const c = box.querySelector(sel); if (!c) return;
      c.onmousemove = e => { const h = e.target.closest(".hit"); if (!h) return tipOff(c); const r = c.getBoundingClientRect(), b = h.getBoundingClientRect(); tipOn(c, html(+h.dataset.i), b.left - r.left + b.width / 2, b.top - r.top + 10); };
      c.onmouseleave = () => tipOff(c);
    };
    hover('[data-chart="pass"]', i => { const r = runs[i]; return `<b>${esc(r.name || r.id)}</b><br>${esc(day(r.at))} · ${r.total} test${r.total === 1 ? "" : "s"}${r.total < 5 ? " (a small run)" : ""}<br>${r.passed} passed · ${r.failed} failed · ${r.skipped} skipped${r.unproven ? " · " + r.unproven + " not proven" : ""}${r.other ? " · " + r.other + " other" : ""}<br>Pass rate: <b>${r.pass_rate ?? "–"}${r.pass_rate !== null ? "%" : ""}</b>`; });
    const tr = box.querySelector("#trustrun");
    if (tr) tr.onchange = () => { box.dataset.trustrun = tr.value; draw(box, d); };
    box.querySelectorAll("[data-rev]").forEach(bt => bt.onclick = async () => {
      let note = "";
      if (bt.dataset.rev === "wrong") note = prompt("What did Atlas get wrong? (optional)", "") || "";
      bt.disabled = true;
      try {
        await api("/api/studio/review", {id: PID, run: bt.dataset.revrun, item: bt.dataset.item, verdict: bt.dataset.rev, note});
        box.dataset.trustrun = bt.dataset.revrun;
        await window.insights();
      } catch (e) { bt.disabled = false; alert("Could not save: " + e.message); }
    });
    hover('[data-chart="bugs"]', i => { const w = d.bugs.weeks[i]; return `<b>Week of ${esc(w.week)}</b><br>${w.found} found · ${w.fixed} fixed`; });
  }

  window.insights = async function () {
    const box = $("#insbox"); if (!box) return;
    const pid = PID;
    try {
      const d = await api("/api/studio/insights?id=" + encodeURIComponent(pid));
      if (pid === PID) draw(box, d);
    } catch (e) { box.innerHTML = `<div class="empty">Could not load: ${esc(e.message)}</div>`; }
  };
})();
