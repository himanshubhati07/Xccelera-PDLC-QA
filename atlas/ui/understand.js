// Understanding tab: what Atlas understood about the site, and where testing stands on every kind of testing.
(function () {
  const css = `
  #undbox .urow{display:flex;gap:10px;flex-wrap:wrap;align-items:center}
  #undbox .ulist{margin:6px 0 0;padding-left:18px}
  #undbox .ulist li{margin:3px 0}
  #undbox .guess{color:#94a3b8;font-size:var(--fs-xs,12px);margin-left:6px}
  #undbox .uchain{display:flex;flex-wrap:wrap;align-items:stretch;gap:6px;margin-top:8px}
  #undbox .ustep{border:1px solid #cbd5e1;border-radius:10px;padding:8px 10px;min-width:140px;max-width:240px;background:#f8fafc;font-size:var(--fs-sm,13px)}
  #undbox .ustep b{display:block;margin-bottom:3px}
  #undbox .ustep .gate{display:inline-block;margin-top:4px;background:#fef3c7;color:#92400e;border-radius:999px;padding:1px 8px;font-size:var(--fs-xs,12px);font-weight:600}
  #undbox .uarrow{align-self:center;color:#94a3b8;font-size:18px}
  #undbox .usig{display:inline-block;border-radius:999px;padding:2px 10px;margin:3px 4px 3px 0;font-size:var(--fs-xs,12px);font-weight:600;cursor:help}
  #undbox .usig.yes{background:#dcfce7;color:#166534}#undbox .usig.likely{background:#fef9c3;color:#854d0e}
  #undbox .upurpose{margin:0;font-size:15px;line-height:1.6}
  #undbox .ufacts{display:grid;grid-template-columns:repeat(auto-fill,minmax(170px,1fr));gap:10px;margin-top:14px}
  #undbox .ufact{border:1px solid #eef2f7;background:#fcfcfd;border-radius:10px;padding:9px 12px}
  #undbox .ufact b{display:block;font-size:19px;color:#c2410c}
  #undbox .ufact span{font-size:var(--fs-sm,13px);color:#334155}
  #undbox .ugrid{display:grid;grid-template-columns:repeat(auto-fill,minmax(260px,1fr));gap:10px}
  #undbox .ubox{border:1px solid #eef2f7;border-radius:10px;padding:10px 12px;background:#fcfcfd;font-size:var(--fs-sm,13px);line-height:1.5}
  #undbox .ubox b{display:inline-block;margin-bottom:3px;font-size:14px}
  #undbox .upage{margin-top:6px;color:#64748b;font-size:var(--fs-xs,12px)}
  `;
  kit.css(css);


  const g = x => x && x.guess ? `<span class="guess">(a guess)</span>` : "";
  const send = action => toAtlas({type: "action", action});

  const pages = w => String(w || "").split(/,\s*/).filter(x => /^\//.test(x) && !/^\/api\//.test(x));   // page addresses only, no data-call names
  function summaryHtml(u) {
    const p = u.profile || {}, a = p.access || {}, ai = p.ai || {}, wf = p.workflow || {}, facts = [];
    if ((p.users || []).length) facts.push([p.users.length, p.users.length === 1 ? "kind of user" : "kinds of users"]);
    if ((p.features || []).length) facts.push([p.features.length, "main features"]);
    if (wf.exists && (wf.steps || []).length) facts.push([wf.steps.length, "steps in its workflow"]);
    const gates = (wf.steps || []).filter(x => x.human_gate);
    if (gates.length) facts.push(["✋", "a person approves at " + gates.map(x => x.name).join(", ")]);
    if (a.model && a.model !== "none") facts.push(["🔒", {rbac: "what you see depends on your role", abac: "what you see depends on owner, team or region", "rbac+abac": "what you see depends on role, owner and team", unknown: "some pages are limited, rule not clear yet"}[a.model] || a.model]);
    if (ai.has_ai) facts.push(["AI", "the site uses AI" + ((ai.models || []).length ? ` (${ai.models.slice(0, 3).join(", ")})` : "")]);
    return `<div class="kcard"><h3>What the site is</h3>${p.purpose ? `<p class="upurpose">${esc(p.purpose)}${g(p)}</p>` : `<p class="muted">The AI part did not describe the site${u.error ? ` (${esc(u.error)})` : ""}. What follows comes from the pages only.</p>`}
      ${facts.length ? `<div class="ufacts">${facts.map(([n, t]) => `<div class="ufact"><b>${esc(String(n))}</b><span>${esc(t)}</span></div>`).join("")}</div>` : ""}
      ${a.model && a.model !== "none" && ((a.roles || []).length || a.rules) ? `<p class="muted" style="margin:10px 0 0">${(a.roles || []).length ? `Roles: ${esc(a.roles.join(", "))}. ` : ""}${esc(a.rules || "")}${g(a)}</p>` : ""}
      ${ai.has_ai && ai.what ? `<p class="muted" style="margin:6px 0 0">AI in the site: ${esc(ai.what)}${g(ai)}</p>` : ""}</div>`;
  }

  function usersHtml(u) {
    const us = (u.profile || {}).users || [];
    if (!us.length) return "";
    return `<div class="kcard"><h3>Who uses it</h3><div class="ugrid">${us.map(x => `<div class="ubox"><b>${esc(x.who || "")}</b>${g(x)}<div>${esc(x.does || "")}</div></div>`).join("")}</div></div>`;
  }

  function featuresHtml(u) {
    const fs = (u.profile || {}).features || [];
    if (!fs.length) return "";
    return `<div class="kcard"><h3>Main features</h3><div class="ugrid">${fs.slice(0, 18).map(x => { const pg = pages(x.where);
      return `<div class="ubox"><b>${esc(x.name || "")}</b>${g(x)}<div>${esc(x.what || "")}</div>${pg.length ? `<div class="upage">Page: ${pg.map(esc).join(", ")}</div>` : ""}</div>`; }).join("")}</div></div>`;
  }

  function workflowHtml(u) {
    const wf = (u.profile || {}).workflow || {};
    if (!wf.exists || !(wf.steps || []).length) return "";
    const kind = {static: "Fixed steps", dynamic: "Steps the user builds", both: "Fixed steps and steps the user builds"}[wf.kind] || "Steps";
    const steps = wf.steps.map(s => `<div class="ustep"><b>${esc(s.name || "")}</b>${s.agent ? `<div class="muted">${esc(s.agent)}</div>` : ""}${s.gets ? `<div>Gets: ${esc(s.gets)}</div>` : ""}${s.gives ? `<div>Gives: ${esc(s.gives)}</div>` : ""}${s.human_gate ? `<span class="gate">a person approves</span>` : ""}</div>`).join(`<span class="uarrow">→</span>`);
    return `<div class="kcard"><h3>Workflow: ${esc(kind)}${wf.multi_agent ? ", several AI agents hand work to each other" : ""}${g(wf)}</h3>${wf.how_it_runs ? `<p style="margin:0">${esc(wf.how_it_runs)}</p>` : ""}<div class="uchain">${steps}</div></div>`;
  }

  function signalsHtml(u, labels) {
    const f = u.flags || {}, sig = u.signals || {};
    const chip = k => `<span class="usig ${f[k]}" title="${esc(((sig[k] || {}).evidence || []).slice(0, 4).join("\n") || "")}">${esc(labels[k] || (sig[k] || {}).label || k)}</span>`;
    const yes = Object.keys(sig).filter(k => f[k] === "yes"), maybe = Object.keys(sig).filter(k => f[k] === "likely");
    return `<div class="kcard"><h3>What exploring saw on the pages</h3><div><b>Seen for sure</b> <span class="muted">(point at one to see where)</span><br>${yes.map(chip).join("") || '<span class="muted">nothing</span>'}</div>
      ${maybe.length ? `<div style="margin-top:8px"><b>Maybe</b> <span class="muted">(only a word on a page, or only the AI thinks so)</span><br>${maybe.map(chip).join("")}</div>` : ""}
      <div class="muted" style="margin-top:8px">${u.pages} pages and ${u.apis} data calls looked at. Worked out ${u.by === "ai" ? "by the AI, from this evidence" : "from the pages only"} on ${new Date(u.at * 1000).toLocaleString()}.</div></div>`;
  }

  function risksHtml(u) {
    const p = u.profile || {}, r = p.risks || [], un = p.unknowns || [];
    if (!r.length && !un.length) return "";
    return `<div class="kcard"><h3>Risks and open questions</h3>${r.length ? `<b>What could go badly wrong</b><ul class="ulist">${r.map(x => `<li>${esc(x.risk || "")}${x.why ? ` <span class="muted">(${esc(x.why)})</span>` : ""}${g(x)}</li>`).join("")}</ul>` : ""}
      ${un.length ? `<b>Could not be seen from outside</b><ul class="ulist">${un.map(x => `<li>${esc(x)}</li>`).join("")}</ul>` : ""}</div>`;
  }

  function testingHtml(m) {
    if (!m) return "";
    const sm = m.summary;
    return `<div class="kcard"><h3>Where testing stands</h3><p style="margin:0 0 10px">${sm.applicable} kinds of testing fit this site: ${sm.tested} tested, ${sm.planned} not run yet, ${sm.missing + sm.needs} still to do.</p>
      <button class="btn pri" data-ugo="coverage">See the full list in Coverage</button></div>`;
  }

  window.understanding = async function () {
    const box = $("#undbox"); if (!box) return;
    const pid = PID; let v;
    try { v = await api("/api/studio/understanding?id=" + encodeURIComponent(pid)); } catch (e) { box.innerHTML = `<div class="empty">Could not load: ${esc(e.message)}</div>`; return; }
    if (pid !== PID) return;
    draw(box, v);
  };

  function draw(box, v) {
    const u = v.understanding;
    const actions = `<div class="urow" style="margin-bottom:14px"><button class="btn" data-uact="understand">Work it out again</button><span class="muted" style="font-size:var(--fs-xs,12px)">Reads what exploring saw again; nothing new is opened.</span></div>`;
    if (!u) {
      box.innerHTML = `<div class="kcard"><h3>Atlas has not worked out what this site is yet</h3><p class="muted">It happens by itself when the test suite is built. You can also start it now: it reads what exploring saw (no new browsing).</p><button class="btn pri" data-uact="understand">Work out what the site is</button></div>`;
    } else {
      box.innerHTML = actions + summaryHtml(u) + workflowHtml(u) + usersHtml(u) + featuresHtml(u) + signalsHtml(u, v.labels || {}) + risksHtml(u) + testingHtml(v.map);
    }
    box.onclick = e => {
      const t = e.target.closest("[data-ugo]"); if (t) { go(t.dataset.ugo, PID); return; }
      const a = e.target.closest("[data-uact]"); if (a) send(a.dataset.uact);
    };
  }
})();
