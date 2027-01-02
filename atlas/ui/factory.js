// Test Factory: on the Projects page, every project in one table, and a queue that updates the suites or runs the tests of many projects,
// one project after the other, without asking anything (like a scheduled run).
(function () {
  kit.css(`
  #facbox{margin:0 0 18px}
  #facbox .fhead{display:flex;align-items:center;gap:10px;flex-wrap:wrap;margin-bottom:6px}
  #facbox .fhead h3{margin:0}
  #facbox table td{vertical-align:middle}
  #facbox .spark{display:inline-flex;align-items:flex-end;gap:2px;height:22px}
  #facbox .spark i{width:6px;border-radius:2px 2px 0 0;background:#257de0;display:inline-block}
  #facbox .fbtns{display:flex;gap:8px;flex-wrap:wrap;margin:10px 0 4px}
  #facbox .q{display:flex;gap:8px;align-items:center;padding:5px 0;border-bottom:1px solid #eef2f7;font-size:13px}
  #facbox a.fopen{cursor:pointer;font-weight:600;color:inherit}
  #facbox a.fopen:hover{text-decoration:underline}
  `);
  const QS = {waiting: ["Waiting", ""], running: ["Running now", "p-info"], done: ["Finished", "p-ok"], skipped: ["Skipped", "p-warn"]};
  const pick = new Set();
  let timer = null;

  const spark = t => t.length ? `<span class="spark" title="Pass rate of the last bigger runs: ${t.map(v => v + "%").join(", ")}">${t.map(v => `<i style="height:${Math.max(2, v / 100 * 22)}px"></i>`).join("")}</span>` : '<span class="muted">–</span>';

  function draw(box, d) {
    const live = d.queue.some(q => q.state === "waiting" || q.state === "running");
    box.innerHTML = `<div class="kcard">
      <div class="fhead"><h3>Test Factory <span class="n">${d.projects.length}</span></h3><span class="muted small">Every project at a glance. Choose projects and update their suites or run their tests one after the other.</span></div>
      <table><tr><th><input type="checkbox" data-fall title="Choose all"></th><th>Project</th><th>Tests</th><th>Latest run</th><th>Trend</th><th>Newly failing</th><th>Flaky</th><th>Open bugs</th><th>Now</th></tr>
      ${d.projects.map(p => p.error ? `<tr><td></td><td>${esc(p.name)}</td><td colspan="7" class="muted">${esc(p.error)}</td></tr>` : `<tr>
        <td><input type="checkbox" data-fpick="${esc(p.id)}" ${pick.has(p.id) ? "checked" : ""}></td>
        <td><a class="fopen" data-fopen="${esc(p.id)}">${esc(p.name)}</a><div class="muted small">${esc((p.url || "").replace(/^https?:\/\//, ""))}</div></td>
        <td>${p.items}</td>
        <td>${p.last ? `<b>${p.last.pass_rate == null ? "–" : p.last.pass_rate + "%"}</b> <span class="muted small">${p.last.passed} passed, ${p.last.failed} failed${p.last.unproven ? `, ${p.last.unproven} not proven` : ""}${p.last.total - p.last.passed - p.last.failed - (p.last.unproven || 0) > 0 ? `, ${p.last.total - p.last.passed - p.last.failed - (p.last.unproven || 0)} not judged` : ""} · ${esc(ago(p.last.at))}${p.last.total < 5 ? ` · a small run of ${p.last.total} test${p.last.total === 1 ? "" : "s"}` : ""}</span>` : '<span class="muted">not run yet</span>'}</td>
        <td>${spark(p.trend || [])}</td>
        <td>${p.new_failures ? `<span class="pill p-bad">${p.new_failures}</span>` : "0"}</td>
        <td>${p.flaky ? `<span class="pill p-warn">${p.flaky}</span>` : "0"}</td>
        <td>${p.open_bugs}${p.high_bugs ? ` <span class="pill p-bad" title="Critical or High">${p.high_bugs} high</span>` : ""}</td>
        <td>${p.busy ? '<span class="pill p-info">busy</span>' : '<span class="muted small">idle</span>'}</td></tr>`).join("")}</table>
      <div class="fbtns"><button class="btn" data-fact="update">Update the suites of the chosen projects</button><button class="btn pri" data-fact="run">Run the tests of the chosen projects</button>
        <span class="muted small" style="align-self:center">${pick.size ? `${pick.size} chosen` : "Choose projects first"}. Nothing asks you anything: tests that need a decision or a file are skipped, as in a scheduled run. One project at a time.</span></div>
      ${d.queue.length ? `<div style="margin-top:10px"><div class="fhead"><b>Queue</b>${live ? '<span class="pill p-info">working</span>' : ""}<span style="flex:1"></span><button class="btn" data-fclear>Clear finished</button></div>
        ${d.queue.map(q => `<div class="q"><span class="pill ${QS[q.state][1]}">${QS[q.state][0]}</span><b>${esc(q.name)}</b><span>${q.action === "run" ? "run the tests" : "update the suite"}</span><span class="muted small">${esc(q.note || "")}</span></div>`).join("")}</div>` : ""}
    </div>`;
    clearTimeout(timer);
    if (live) timer = setTimeout(() => { if (document.body.contains(box)) load(box); }, 5000);
  }

  async function load(box) {
    try { draw(box, await api("/api/factory")); } catch (e) { box.innerHTML = `<div class="kcard muted">The Test Factory could not load: ${esc(e.message)}</div>`; }
  }

  window.factoryPanel = function (box) {
    if (!box) return;
    box.onclick = async e => {
      e.stopPropagation();                                            // the Projects page opens a project on any click inside a card
      const t = e.target;
      const o = t.closest("[data-fopen]"); if (o) { localStorage.setItem("atlas_pid", o.dataset.fopen); go("overview", o.dataset.fopen); return; }
      const a = t.closest("[data-fact]");
      if (a) {
        if (!pick.size) return toast("Choose one or more projects first");
        try { await api("/api/factory/queue", {ids: [...pick], action: a.dataset.fact}); toast(a.dataset.fact === "run" ? "The tests are queued" : "The suite updates are queued"); pick.clear(); }
        catch (x) { toast(x.message); }
        return load(box);
      }
      if (t.closest("[data-fclear]")) { await api("/api/factory/queue", {clear: true}); return load(box); }
    };
    box.onchange = e => {
      const t = e.target;
      if (t.matches("[data-fall]")) { box.querySelectorAll("[data-fpick]").forEach(c => { c.checked = t.checked; t.checked ? pick.add(c.dataset.fpick) : pick.delete(c.dataset.fpick); }); }
      else if (t.matches("[data-fpick]")) { t.checked ? pick.add(t.dataset.fpick) : pick.delete(t.dataset.fpick); }
      const n = box.querySelector(".fbtns .muted"); if (n) n.textContent = `${pick.size ? `${pick.size} chosen` : "Choose projects first"}. Nothing asks you anything: tests that need a decision or a file are skipped, as in a scheduled run. One project at a time.`;
    };
    load(box);
  };
})();
