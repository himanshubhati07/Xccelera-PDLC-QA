// Shared look and helpers for the project pages (Understanding, Coverage, Agent flows, Documents & data, App map).
// A page puts class="kit" on its box and uses these classes instead of styling its own cards, labels, number boxes and bars.
//   .kcard (h3 .n = a count)   .lead  .muted
//   .pill + .p-ok / .p-info / .p-warn / .p-bad      (a small coloured label; plain grey without a colour class)
//   .tiles > .tile (b = the number, span or small = what it counts; a button.tile can be picked: .on)
//   kit.bar(parts, total, "sm")                      (a bar made of coloured parts)
//   details.kgrp > summary .ar                        (a box that opens, with a turning arrow before .ar)
(function () {
  const css = `
  .kit .kcard{background:#fff;border:1px solid var(--line,#e2e8f0);border-radius:12px;padding:16px 18px;margin-bottom:14px}
  .kit .kcard h3{margin:0 0 6px;font-size:var(--fs-md,15px);display:flex;align-items:center;gap:8px;flex-wrap:wrap}
  .kit .kcard h3 .n{background:#f1f5f9;color:#475569;border-radius:999px;padding:0 9px;font-size:var(--fs-xs,12px);font-weight:600}
  .kit .lead{color:#64748b;margin:0 0 12px;font-size:var(--fs-sm,13px);line-height:1.5}
  .kit .muted{color:#64748b}
  .kit .small{font-size:var(--fs-xs,12px)}
  .kit .pill{display:inline-block;border-radius:999px;padding:1px 9px;font-size:var(--fs-xs,12px);font-weight:600;white-space:nowrap;background:#f1f5f9;color:#475569}
  .kit .p-ok{background:#dcfce7;color:#166534}.kit .p-info{background:#dbeafe;color:#1e40af}
  .kit .p-warn{background:#fef3c7;color:#92400e}.kit .p-bad{background:#fee2e2;color:#991b1b}
  .kit .tiles{display:grid;grid-template-columns:repeat(auto-fill,minmax(140px,1fr));gap:10px;margin:4px 0 12px}
  .kit .tile{display:flex;flex-direction:column;align-items:flex-start;justify-content:flex-start;border:1px solid #eef2f7;background:#fcfcfd;border-radius:10px;padding:9px 12px;text-align:left;font:inherit;color:inherit}
  .kit .tile b{font-size:20px;line-height:1.3}
  .kit .tile span,.kit .tile small{font-size:var(--fs-xs,12px);color:#475569;line-height:1.4}
  .kit button.tile{cursor:pointer;background:#fff;border-color:var(--line,#e2e8f0);transition:border-color .15s,box-shadow .15s}
  .kit button.tile small{color:#64748b;margin-top:2px}
  .kit button.tile:hover{box-shadow:0 2px 8px rgba(15,23,42,.06)}
  .kit button.tile.on{border-color:#ea580c;box-shadow:0 0 0 2px #ea580c22}
  .kit .bar{height:10px;background:#f1f5f9;border-radius:99px;overflow:hidden;margin:8px 0 6px;display:flex}
  .kit .bar i{display:block;height:100%}
  .kit .bar.sm{height:6px;margin:5px 0 0}
  .kit details.kgrp{border:1px solid var(--line,#e2e8f0);border-radius:10px;background:#fff;margin-bottom:8px}
  .kit details.kgrp>summary{list-style:none;cursor:pointer;padding:10px 14px}
  .kit details.kgrp>summary::-webkit-details-marker{display:none}
  .kit details.kgrp>summary .ar::before{content:"▸";display:inline-block;width:16px;color:#94a3b8;transition:transform .15s}
  .kit details.kgrp[open]>summary .ar::before{transform:rotate(90deg)}
  .kit table{width:100%;border-collapse:collapse;font-size:var(--fs-sm,13px)}
  .kit th,.kit td{text-align:left;padding:8px;border-bottom:1px solid #eef2f7;vertical-align:top}
  .kit th{color:#64748b;font-weight:600}
  `;
  const st = document.createElement("style"); st.textContent = css; document.head.appendChild(st);

  window.kit = {
    css(text) { const s = document.createElement("style"); s.textContent = text; document.head.appendChild(s); },   // a page's own extra styles
    plural: (n, one, many) => `${n} ${n === 1 ? one : (many || one + "s")}`,
    pct: (a, b) => b ? Math.round(a / b * 100) : 0,
    bar: (parts, total, cls) => `<div class="bar ${cls || ""}">${parts.filter(([n]) => n).map(([n, c]) => `<i style="width:${n / (total || 1) * 100}%;background:${c}"></i>`).join("")}</div>`,
  };
})();
