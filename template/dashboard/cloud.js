/* Project Atlas — Cloud: a read-only snapshot of the cloud account (importers/cloud.py → <level data>/cloud_cache/cloud.json,
   served by /api/cloud; SCHEMA.md "cloud"). Three sub-views: Graph (architecture, aggregated from `counts`, never one node per
   resource), Explore (searchable inventory over `items`, filters in the hash) and Dashboard (counts + cost). The snapshot is
   MBs, so it is fetched once per level, after the page loads, and never put in /api/data. */
"use strict";
(() => {
  const SUBS = [["graph", "Graph"], ["explore", "Explore"], ["dashboard", "Dashboard"]];
  const MAX_GROUPS = 30, PAGE = 300, DRAWER_MAX = 200;
  const C = { snap: null, loading: null, seq: 0, byArn: null, limit: PAGE,
    ui: { group: localStorage.getItem("atlas.cloud.group") || "", churn: false, off: new Set() } };
  const nf = new Intl.NumberFormat("en-US");
  const num = (n) => nf.format(n || 0);
  const usd = (n, d = 0) => (n == null ? "—" : "$" + Number(n).toLocaleString("en-US", { minimumFractionDigits: d, maximumFractionDigits: d }));
  const cfg = () => S.cfg.cloud || {};
  const has = () => !!(C.snap && Array.isArray(C.snap.counts));
  const groups = () => C.snap?.group_tags || (cfg().group_tags || []).map((g) => ({ id: g.id, label: g.label || g.id }));
  const tkey = (o) => `${o.service}:${o.type}`;
  const churnPats = () => new Set(C.snap?.count_only || cfg().count_only || []);
  const isChurn = (svc, type, pats = churnPats()) => pats.has(`${svc}:${type}`) || pats.has(`${svc}:*`);
  const total = () => (has() ? C.snap.counts.reduce((a, c) => a + c.n, 0) : 0);
  const compact = (n) => (n >= 1e4 ? Math.round(n / 1e3) + "k" : num(n));
  const params = () => { const p = new URLSearchParams(hashParts().query); p.delete("scope"); return Object.fromEntries(p); };
  const qs = (F) => Object.entries(F).filter(([, v]) => v !== "" && v != null).map(([k, v]) => `${encodeURIComponent(k)}=${encodeURIComponent(v).replace(/!/g, "%21")}`).join("&");
  function ago(iso) {
    const t = Date.parse(iso || ""); if (isNaN(t)) return "?";
    const m = Math.max(0, Math.round((Date.now() - t) / 6e4));
    return m < 60 ? `${m} min ago` : m < 2880 ? `${Math.round(m / 60)} h ago` : `${Math.round(m / 1440)} d ago`;
  }
  function consoleUrl(it) { // only from the configured https:// template, with the region and ARN URL-encoded
    const tpl = String(cfg().console || ""); if (!tpl.startsWith("https://") || !it?.arn) return "";
    const region = !it.region || it.region === "global" ? cfg().global_region || "" : it.region;
    if (!region && tpl.includes("{region}")) return "";
    const u = tpl.replace(/\{region\}/g, encodeURIComponent(region)).replace(/\{arn\}/g, encodeURIComponent(it.arn));
    return u.startsWith("https://") ? u : "";
  }
  const consoleA = (it, text = "console ↗") => { const u = consoleUrl(it); return u ? `<a href="${esc(u)}" target="_blank" rel="noopener noreferrer">${esc(text)}</a>` : ""; };

  // ------------------------------------------------------------------ loading (once per level; a level switch reloads the page)
  function load() {
    if (C.loading) return C.loading;
    C.loading = fetch("/api/cloud").then((r) => (r.ok ? r.json() : {})).catch(() => ({})).then((j) => {
      C.snap = j && typeof j === "object" ? j : {};
      C.byArn = new Map((C.snap.items || []).map((it) => [it.arn, it]));
      if (has()) { addEnts(); const el = $("#nav-cloud .cnt"); if (el) el.textContent = compact(total()); }
      return C.snap;
    });
    return C.loading;
  }
  window.atlasCloud = { count: () => (has() ? compact(total()) : ""), html: drawerHtml, load };

  // ------------------------------------------------------------------ entities: regions + clusters only (global search)
  function addEnts() {
    const by = {};
    C.snap.counts.forEach((c) => { const r = (by[c.region] ||= { n: 0, types: new Set() }); r.n += c.n; r.types.add(tkey(c)); });
    Object.entries(by).forEach(([r, v]) => addEnt("cloud:region:" + r, "cloud region", { region: r, resources: num(v.n), types: v.types.size,
      vpcs: (C.snap.vpcs || []).filter((x) => x.region === r).length, clusters: (C.snap.clusters || []).filter((x) => x.region === r).length }, `${r} (cloud region)`, null));
    (C.snap.clusters || []).forEach((c) => addEnt(`cloud:cluster:${c.region}/${c.name}`, "cloud cluster",
      { name: c.name, region: c.region, version: c.version, vpc: c.vpc, created: c.created, arn: c.arn }, c.name, c.status));
  }
  (window.atlasHooks ||= []).push(() => { if (has()) addEnts(); else if (cfg().provider || cfg().regions) setTimeout(load, 600); });
  const prevSpecial = window.drawerSpecial;
  window.drawerSpecial = (e) => (prevSpecial ? prevSpecial(e) || "" : "") + special(e);
  function special(e) {
    if (e.type === "cloud region") {
      const r = e.obj.region;
      return `<div class="section"><a class="btn" href="#" data-go="#/cloud/graph?${esc(qs({ region: r }))}">Graph of ${esc(r)} →</a> <a class="btn" href="#" data-go="#/cloud/explore?${esc(qs({ region: r }))}">Explore →</a></div>`;
    }
    if (e.type === "cloud cluster") {
      const o = e.obj;
      return `<div class="section"><a class="btn" href="#" data-cloud="${esc("r:" + o.arn)}">Resource details</a> <a class="btn" href="#" data-go="#/cloud/explore?${esc(qs({ region: o.region, q: o.name }))}">Explore →</a> ${consoleA(o)}</div>`;
    }
    return "";
  }
  document.addEventListener("click", (ev) => {
    const b = ev.target.closest("[data-cloud]"); if (!b || ev.target.closest("a[href^='http']")) return; // console links open normally
    ev.preventDefault(); ev.stopPropagation();
    drawerShow({ kind: "cloud", id: b.dataset.cloud, title: b.dataset.title || "" });
  });

  // ------------------------------------------------------------------ filtering (Explore, drawer lists)
  // `<group id>__not` = JSON list of values to leave out: the folded "(N more)" box of the Graph (every value but the largest)
  const NOT = new Map();
  const notSet = (v) => { if (!NOT.has(v)) { let l = []; try { l = JSON.parse(v); } catch { /* bad hash: no exclusion */ } NOT.set(v, new Set(Array.isArray(l) ? l.map(String) : [])); } return NOT.get(v); };
  function match(it, F, skip = "") {
    if (F.region && skip !== "region" && it.region !== F.region) return false;
    if (F.type && skip !== "type" && tkey(it) !== F.type) return false;
    for (const g of groups()) {
      if (skip === g.id) continue;
      if (F[g.id] && (it.g || {})[g.id] !== F[g.id]) return false;
      if (F[g.id + "__not"] && notSet(F[g.id + "__not"]).has((it.g || {})[g.id])) return false;
    }
    if (F.q && skip !== "q") {
      const h = (it._h ||= `${it.name} ${it.arn} ${Object.values(it.tags || {}).join(" ")}`.toLowerCase());
      if (!h.includes(String(F.q).toLowerCase())) return false;
    }
    return true;
  }
  const countFor = (F) => (C.snap.counts || []).filter((c) => match({ ...c, name: "", arn: "" }, { ...F, q: "" })).reduce((a, c) => a + c.n, 0);
  const gChips = (it) => groups().map((g) => ((it.g || {})[g.id] && it.g[g.id] !== "(untagged)" ? `<span class="chip" title="${esc(g.label)}">${esc(it.g[g.id])}</span>` : "")).join("");

  // ------------------------------------------------------------------ drawer: {kind: "cloud", id: "f:<filters>" | "r:<arn>"}
  async function drawerHtml(st) {
    await load();
    if (!has()) return '<p class="muted">No cloud snapshot at this level.</p>';
    const id = String(st.id || "");
    if (id.startsWith("r:")) return resHtml(id.slice(2));
    const F = Object.fromEntries(new URLSearchParams(id.slice(2)));
    const list = (C.snap.items || []).filter((it) => match(it, F)), n = countFor(F);
    const [svc, type] = String(F.type || ":").split(":");
    const churn = F.type && isChurn(svc, type);
    const what = [F.type, F.region, ...groups().filter((g) => F[g.id]).map((g) => `${g.label}: ${F[g.id]}`),
      ...groups().filter((g) => F[g.id + "__not"]).map((g) => `${g.label}: all but the ${notSet(F[g.id + "__not"]).size} largest`)].filter(Boolean).join(" · ") || "all resources";
    const capped = F.type && (F.region ? C.snap.capped_by_region?.[F.type]?.[F.region] : C.snap.capped?.[F.type]);
    return `<div class="dv-head"><div class="muted small">cloud resources</div><h2 class="dv-t">${esc(what)}</h2>
      <div class="dv-links"><a href="#" data-go="#/cloud/explore?${esc(qs(F))}">Open in Explore →</a><a href="#" data-expand="1" title="full screen">⤢ Expand</a></div></div>
      <p class="small">${num(n)} resource${n === 1 ? "" : "s"}${churn ? " · <b>count only</b> (churn type: not itemized in the snapshot)" : ` · ${num(list.length)} itemized`}${capped ? ` · ${num(capped)} more dropped by max_items_per_type` : ""}</p>
      ${list.length ? `<table class="t"><tr><th>name</th><th>type</th><th>region</th><th>groups</th><th></th></tr>${list.slice(0, DRAWER_MAX).map((it) => `<tr class="click" data-cloud="${esc("r:" + it.arn)}" data-title="${esc(it.name)}">
        <td>${esc(it.name)}</td><td class="mono small">${esc(tkey(it))}</td><td class="small">${esc(it.region)}</td><td>${gChips(it)}</td><td class="small">${consoleA(it, "↗")}</td></tr>`).join("")}</table>
        ${list.length > DRAWER_MAX ? `<p class="muted small">first ${DRAWER_MAX} of ${num(list.length)}; <a href="#" data-go="#/cloud/explore?${esc(qs(F))}">all in Explore →</a></p>` : ""}` : ""}`;
  }
  function resHtml(arn) {
    const it = C.byArn.get(arn);
    if (!it) return `<p class="muted">Not itemized in the snapshot (a count-only type, or dropped by max_items_per_type).</p><p class="mono small">${esc(arn)}</p>`;
    const kv = (o) => { const rows = Object.entries(o || {}).filter(([, v]) => v != null && v !== ""); return rows.length ? `<div class="kv">${rows.map(([k, v]) => `<div class="k">${esc(k)}</div><div class="v">${esc(typeof v === "object" ? JSON.stringify(v) : v)}</div>`).join("")}</div>` : '<p class="muted small">none</p>'; };
    const gl = Object.fromEntries(groups().map((g) => [g.label, (it.g || {})[g.id]]));
    return `<div class="dv-head"><div class="muted small">cloud resource · ${esc(tkey(it))} · ${esc(it.region)}</div><h2 class="dv-t">${esc(it.name)}</h2>
      <div class="dv-links">${consoleA(it, "Open in console ↗")}<a href="#" data-go="#/cloud/explore?${esc(qs({ type: tkey(it), region: it.region }))}">Same type in Explore →</a></div></div>
      <div class="section"><h4>ARN</h4><div class="mono small" style="word-break:break-all">${esc(it.arn)}</div></div>
      <div class="section"><h4>Groups</h4>${kv(gl)}</div><div class="section"><h4>Tags (kept)</h4>${kv(it.tags)}</div><div class="section"><h4>Details</h4>${kv(it.extra)}</div>`;
  }

  // ------------------------------------------------------------------ the tab
  VIEWS_FN.cloud = (param) => {
    const sub = SUBS.some(([s]) => s === param) ? param : "graph", tok = ++C.seq;
    const seg = `<div class="seg">${SUBS.map(([s, t]) => `<button class="${s === sub ? "on" : ""}" data-go="#/cloud/${s}">${esc(t)}</button>`).join("")}</div>`;
    $("#main").innerHTML = `${head("Cloud", `${esc(cfg().label || C.snap?.label || "Cloud account")}: a read-only snapshot (<code>make atlas-cloud</code>).`)}
      <div class="toolbar">${seg}<span class="muted small" id="cl-stamp">${C.snap ? "" : "loading snapshot…"}</span></div><div id="cl-body"></div>`;
    load().then(() => {
      if (tok !== C.seq || curView() !== "cloud") return; // the user moved on
      if (!has()) { $("#cl-body").innerHTML = empty(); $("#cl-stamp").textContent = ""; return; }
      const s = C.snap, errs = (s.errors || []).length;
      $("#cl-stamp").innerHTML = `snapshot <span title="${esc(s.generated)}">${esc(ago(s.generated))}</span> · ${num((s.regions || []).length)} regions · ${num(total())} resources`
        + (errs ? ` · <a href="#" data-go="#/cloud/dashboard" class="pill s-held" title="calls that failed during the snapshot">${errs} error${errs > 1 ? "s" : ""}</a>` : "");
      ({ graph: drawGraph, explore: drawExplore, dashboard: drawDash })[sub]($("#cl-body"));
    });
  };
  function empty() {
    const c = cfg();
    if (!c.provider && !c.regions) return `<div class="card"><h3>No cloud configured at this level</h3><p>Add a <code>cloud</code> block to <code>dashboard/atlas.config.json</code>
      (or a level's <code>.atlas/scope.json</code> <code>config</code>): provider, profile, regions, group_tags, keep_tags, count_only. See <a href="#" data-ref="dashboard/SCHEMA.md">SCHEMA.md</a> (cloud).
      Then run <code>make atlas-cloud</code>.</p></div>`;
    return `<div class="card"><h3>No snapshot yet</h3><p>Run <code>make atlas-cloud</code> (read-only; writes <code>data/cloud_cache/cloud.json</code>, git-ignored).
      ${c.profile ? `If the AWS login has expired: <code>aws sso login --profile ${esc(c.profile)}</code>.` : ""} Add <code>--no-cost</code> to skip Cost Explorer.</p></div>`;
  }

  // ------------------------------------------------------------------ Graph
  function palette() {
    const cs = getComputedStyle(document.documentElement);
    return Array.from({ length: 8 }, (_, i) => cs.getPropertyValue(`--cl${i + 1}`).trim() || "#7aa2ff");
  }
  const hash = (s) => [...String(s)].reduce((a, c) => (a * 31 + c.charCodeAt(0)) >>> 0, 7);
  function drawGraph(el) {
    const s = C.snap, G = groups(), P = params(), pats = churnPats(), pal = palette();
    let gid = C.ui.group; if (gid !== "none" && !G.some((g) => g.id === gid)) gid = G[0]?.id || "none";
    const allRegions = [...new Set([...(s.regions || []), ...s.counts.map((c) => c.region)])];
    if (P.region && allRegions.includes(P.region)) { C.ui.off = new Set(allRegions.filter((r) => r !== P.region)); setHash("#/cloud/graph"); render._last = location.hash.split("!")[0]; }
    el.innerHTML = `<div class="toolbar"><label class="small muted">group by <select id="cl-group">${[...G.map((g) => [g.id, g.label]), ["none", "none"]].map(([v, t]) => `<option value="${esc(v)}" ${v === gid ? "selected" : ""}>${esc(t)}</option>`).join("")}</select></label>
        <label class="small"><input type="checkbox" id="cl-churn" ${C.ui.churn ? "checked" : ""}> show churn</label>
        <span class="cl-chips">${allRegions.map((r) => `<button class="chip ${C.ui.off.has(r) ? "off" : "on"}" data-region="${esc(r)}">${esc(r)}</button>`).join("")}</span>
        <span class="legend"><span><i style="border:1px dashed var(--fg2)"></i>count only</span><span>⬡ VPC</span><span>⯃ cluster</span></span></div>
      <div id="cl-cy" class="graph"></div><div class="muted small" id="cl-note" style="margin-top:6px"></div>`;
    $("#cl-group").onchange = (e) => { C.ui.group = e.target.value; localStorage.setItem("atlas.cloud.group", C.ui.group); drawGraph(el); };
    $("#cl-churn").onchange = (e) => { C.ui.churn = e.target.checked; drawGraph(el); };
    el.querySelectorAll("[data-region]").forEach((b) => (b.onclick = () => { const r = b.dataset.region; C.ui.off.has(r) ? C.ui.off.delete(r) : C.ui.off.add(r); drawGraph(el); }));
    // aggregate: region -> group value -> svc:type -> n
    const R = new Map(); let hidden = 0;
    for (const c of s.counts) {
      if (C.ui.off.has(c.region)) continue;
      const churn = isChurn(c.service, c.type, pats);
      if (churn && !C.ui.churn) { hidden += c.n; continue; }
      const gv = gid === "none" ? "" : (c.g || {})[gid] || "(untagged)";
      const r = R.get(c.region) || R.set(c.region, { n: 0, g: new Map() }).get(c.region);
      const g = r.g.get(gv) || r.g.set(gv, { n: 0, t: new Map() }).get(gv);
      const k = tkey(c); r.n += c.n; g.n += c.n; g.t.set(k, (g.t.get(k) || 0) + c.n);
    }
    const els = [], CW = 170, CH = 92, GAP = 70;
    const acct = s.label || s.account || "account";
    els.push({ data: { id: "acct", label: `${acct} · ${num([...R.values()].reduce((a, r) => a + r.n, 0))}` }, classes: "acct" });
    const leaf = (id, parent, key, n, x, y, F) => {
      const [svc, type] = key.split(":"), churn = isChurn(svc, type, pats);
      els.push({ data: { id, parent, label: `${key}\n${num(n)}`, n, size: Math.round(18 + 11 * Math.log10(n + 1)), color: pal[hash(svc) % pal.length], f: qs(F), tip: key, churn },
        classes: "leaf" + (churn ? " churn" : ""), position: { x, y } });
    };
    // lay out: leaves in a grid per group, groups shelf-packed per region, regions shelf-packed in the account
    let rx = 0, ry = 0, rowH = 0; const ROW_W = 5200;
    for (const region of allRegions.filter((r) => R.has(r))) {
      const r = R.get(region), rid = "r|" + region, start = els.length;
      els.push({ data: { id: rid, parent: "acct", label: `${region} · ${num(r.n)}`, f: qs({ region }) }, classes: "region" });
      let gs = [...r.g.entries()].sort((a, b) => b[1].n - a[1].n);
      if (gs.length > MAX_GROUPS) { // the long tail of a group tag becomes one box
        const rest = gs.slice(MAX_GROUPS - 1), t = new Map(); let n = 0;
        rest.forEach(([, g]) => { n += g.n; g.t.forEach((v, k) => t.set(k, (t.get(k) || 0) + v)); });
        const top = JSON.stringify(gs.slice(0, MAX_GROUPS - 1).map(([gv]) => gv));
        gs = [...gs.slice(0, MAX_GROUPS - 1), [`(${rest.length} more)`, { n, t, other: { [gid + "__not"]: top } }]];
      }
      const boxes = gs.map(([gv, g]) => { const k = g.t.size, cols = Math.min(6, Math.max(1, Math.ceil(Math.sqrt(k * 1.5)))); return { gv, g, cols, w: cols * CW, h: Math.ceil(k / cols) * CH }; });
      const struct = { vpcs: (s.vpcs || []).filter((v) => v.region === region), cls: (s.clusters || []).filter((c) => c.region === region) };
      const sn = struct.vpcs.length + struct.cls.length;
      if (sn) { const cols = Math.min(6, Math.max(1, Math.ceil(Math.sqrt(sn * 1.5)))); boxes.unshift({ struct: true, cols, w: cols * CW, h: Math.ceil(sn / cols) * CH }); }
      const maxW = Math.max(1400, ...boxes.map((b) => b.w));
      let gx = 0, gy = 0, gRow = 0, regW = 0;
      for (const b of boxes) {
        if (gx && gx + b.w > maxW) { gx = 0; gy += gRow + GAP; gRow = 0; }
        const ox = gx, oy = gy; // relative to the region; moved into place below
        if (b.struct) {
          const sid = "s|" + region;
          els.push({ data: { id: sid, parent: rid, label: "network & clusters" }, classes: "group struct" });
          const all = [...struct.vpcs.map((v) => ({ kind: "vpc", o: v })), ...struct.cls.map((c) => ({ kind: "cluster", o: c }))];
          all.forEach((x, i) => {
            const id = x.kind === "vpc" ? `v|${region}|${x.o.id}` : `c|${region}|${x.o.name}`;
            const label = x.kind === "vpc" ? `${x.o.name || x.o.id}\n${x.o.cidr || ""}${x.o.is_default ? " · default" : ""}` : `${x.o.name}\nEKS ${x.o.version || ""}`;
            els.push({ data: { id, parent: sid, label, arn: x.o.arn, tip: x.kind === "vpc" ? `VPC ${x.o.id}` : `EKS cluster ${x.o.name} (${x.o.status || "?"})` }, classes: x.kind, position: { x: ox + (i % b.cols) * CW + CW / 2, y: oy + Math.floor(i / b.cols) * CH + 30 } });
          });
          struct.cls.forEach((c) => { const v = struct.vpcs.find((x) => x.id === c.vpc); if (v) els.push({ data: { id: `e|${region}|${c.name}`, source: `c|${region}|${c.name}`, target: `v|${region}|${v.id}` } }); });
        } else {
          const gnode = gid === "none" ? rid : `g|${region}|${b.gv}`;
          if (gid !== "none") {
            const gl = G.find((g) => g.id === gid)?.label || gid;
            els.push({ data: { id: gnode, parent: rid, label: `${b.gv} · ${num(b.g.n)}`, tip: `${gl}: ${b.gv}`, f: qs(b.g.other ? { region, ...b.g.other } : { region, [gid]: b.gv }) }, classes: "group" + (b.g.other ? " other" : "") });
          }
          [...b.g.t.entries()].sort((a, c) => c[1] - a[1]).forEach(([k, n], i) => {
            const F = { region, type: k, ...(gid === "none" ? {} : b.g.other || { [gid]: b.gv }) };
            leaf(`t|${region}|${b.gv}|${k}`, gnode, k, n, ox + (i % b.cols) * CW + CW / 2, oy + Math.floor(i / b.cols) * CH + 30, F);
          });
        }
        gx += b.w + GAP; gRow = Math.max(gRow, b.h); regW = Math.max(regW, gx);
      }
      const regH = gy + gRow;
      if (rx && rx + regW > ROW_W) { rx = 0; ry += rowH + 2 * GAP + 60; rowH = 0; }
      els.slice(start).forEach((e) => { if (e.position) e.position = { x: e.position.x + rx, y: e.position.y + ry }; });
      rowH = Math.max(rowH, regH); rx += regW + 2 * GAP;
    }
    $("#cl-note").textContent = `${R.size} region${R.size === 1 ? "" : "s"} shown${hidden ? ` · ${num(hidden)} churn resources hidden (show churn)` : ""} · click a box for its resources`;
    if (S.cy) { S.cy.destroy(); S.cy = null; }
    S.cy = cytoscape({ container: $("#cl-cy"), elements: els, layout: { name: "preset" }, minZoom: 0.03, maxZoom: 3, wheelSensitivity: 0.3, style: graphStyle() });
    S.cy.fit(undefined, 30);
    const tip = $("#cy-tip") || Object.assign(document.body.appendChild(document.createElement("div")), { id: "cy-tip" });
    tip.style.display = "none";
    S.cy.on("mouseover", "node", (ev) => { const d = ev.target.data(); tip.innerHTML = `<b>${esc(d.tip || d.label)}</b>${d.n != null ? `<br>${num(d.n)} resources${d.churn ? " · count only" : ""}` : ""}`; tip.style.display = "block"; });
    S.cy.on("mousemove", (ev) => { if (!ev.originalEvent) return; tip.style.left = ev.originalEvent.clientX + 14 + "px"; tip.style.top = ev.originalEvent.clientY + 12 + "px"; });
    S.cy.on("mouseout", "node", () => (tip.style.display = "none"));
    S.cy.on("tap", "node", (ev) => {
      const d = ev.target.data();
      if (d.arn) drawerShow({ kind: "cloud", id: "r:" + d.arn, title: d.tip });
      else if (d.f != null) drawerShow({ kind: "cloud", id: "f:" + d.f, title: d.tip || d.label });
    });
  }
  function graphStyle() {
    const cs = getComputedStyle(document.documentElement), v = (k, d) => cs.getPropertyValue(k).trim() || d;
    const fg = v("--fg", "#d7dee7"), fg2 = v("--fg2", "#9aa7b5"), line = v("--line2", "#33404f"), bg = v("--bg", "#0b0f14");
    return [
      { selector: "node", style: { label: "data(label)", color: fg, "font-size": 11, "text-wrap": "wrap", "text-max-width": 150, "text-outline-color": bg, "text-outline-width": 2 } },
      { selector: "node.leaf", style: { width: "data(size)", height: "data(size)", "background-color": "data(color)", "text-valign": "bottom", "text-margin-y": 4, "border-width": 2, "border-color": bg } },
      { selector: "node.churn", style: { "background-opacity": 0.25, "border-style": "dashed", "border-color": "data(color)" } },
      { selector: "node.vpc", style: { shape: "hexagon", width: 34, height: 30, "background-color": v("--cl-net", "#39c5cf"), "text-valign": "bottom", "text-margin-y": 4 } },
      { selector: "node.cluster", style: { shape: "octagon", width: 38, height: 38, "background-color": v("--cl-k8s", "#b48cff"), "text-valign": "bottom", "text-margin-y": 4 } },
      { selector: ":parent", style: { "background-opacity": 0.05, "background-color": fg2, "border-width": 1, "border-color": line, "text-valign": "top", "text-halign": "center", "text-margin-y": -4, padding: 18, shape: "round-rectangle", color: fg2 } },
      { selector: "node.acct", style: { "font-size": 30, "font-weight": 700, padding: 40, "background-opacity": 0.02, color: fg } },
      { selector: "node.region", style: { "font-size": 22, "font-weight": 700, padding: 30, color: fg, "border-width": 2 } },
      { selector: "node.group", style: { "font-size": 13 } }, { selector: "node.other", style: { "border-style": "dashed" } },
      { selector: "node:selected", style: { "border-color": v("--accent", "#7aa2ff"), "border-width": 3 } },
      { selector: "edge", style: { width: 1.5, "line-color": fg2, "target-arrow-color": fg2, "target-arrow-shape": "triangle", "curve-style": "bezier", "arrow-scale": 0.8, opacity: 0.7 } },
    ];
  }

  // ------------------------------------------------------------------ Explore
  function drawExplore(el) {
    const all = C.snap.items || [], G = groups(), P = params();
    const SORTS = ["name", "type", "region", "group", "created"];
    const F = { region: P.region || "", type: P.type || "", q: P.q || "", sort: SORTS.includes(P.sort) ? P.sort : "name", dir: P.dir === "desc" ? "desc" : "asc" };
    G.forEach((g) => { F[g.id] = P[g.id] || ""; F[g.id + "__not"] = P[g.id + "__not"] || ""; });
    const gcol = G.find((g) => g.id === C.ui.group) || G[0];
    const facets = [["region", "all regions", (it) => it.region], ["type", "all types", tkey], ...G.map((g) => [g.id, `all ${g.label.toLowerCase()}`, (it) => (it.g || {})[g.id]])];
    C.limit = PAGE;
    el.innerHTML = `<div class="toolbar" id="cl-facets"></div><div class="muted small" id="cl-n" style="margin-bottom:6px"></div><div id="cl-table"></div>`;
    const sync = () => { setHash("#/cloud/explore" + (qs(F) ? "?" + qs(F) : "")); render._last = location.hash.split("!")[0]; };
    const facetsHtml = () => facets.map(([k, lab, get]) => {
      const cnt = new Map(); all.forEach((it) => { if (match(it, F, k)) { const v = get(it) ?? ""; cnt.set(v, (cnt.get(v) || 0) + 1); } });
      if (F[k] && !cnt.has(F[k])) cnt.set(F[k], 0);
      const opts = [...cnt.entries()].sort((a, b) => b[1] - a[1] || String(a[0]).localeCompare(String(b[0]))).slice(0, 500);
      return `<select data-facet="${esc(k)}"><option value="">${esc(lab)}</option>${opts.map(([v, n]) => `<option value="${esc(v)}" ${F[k] === v ? "selected" : ""}>${esc(v)} (${num(n)})</option>`).join("")}</select>`;
    }).join("") + `<input id="cl-q" placeholder="search name, ARN, tag values…" value="${esc(F.q)}" style="min-width:240px">`
      + (facets.some(([k]) => F[k]) || F.q || G.some((g) => F[g.id + "__not"]) ? ' <a href="#" id="cl-clear" class="small">clear</a>' : "");
    const val = { name: (it) => it.name, type: tkey, region: (it) => it.region, group: (it) => (gcol ? (it.g || {})[gcol.id] : ""), created: (it) => it.extra?.created || "" };
    const table = () => {
      const l = all.filter((it) => match(it, F)), get = Object.hasOwn(val, F.sort) ? val[F.sort] : val.name, d = F.dir === "desc" ? -1 : 1;
      l.sort((a, b) => d * String(get(a) || "").localeCompare(String(get(b) || "")));
      const capped = Object.values(C.snap.capped || {}).reduce((a, n) => a + n, 0);
      const folded = G.filter((g) => F[g.id + "__not"]).map((g) => ` · ${esc(g.label)}: all but the ${notSet(F[g.id + "__not"]).size} largest values (folded Graph box)`).join("");
      $("#cl-n").innerHTML = `${num(l.length)} of ${num(all.length)} itemized resources${capped ? ` (${num(capped)} more dropped by max_items_per_type)` : ""}; count-only types are in Graph and Dashboard${folded}`;
      const th = (k, t) => `<th class="sortable" data-sort="${k}">${esc(t)}${F.sort === k ? (F.dir === "desc" ? " ▾" : " ▴") : ""}</th>`;
      $("#cl-table").innerHTML = `<table class="t cl-t"><tr>${th("name", "name")}${th("type", "type")}${th("region", "region")}${th("group", gcol ? gcol.label : "group")}${th("created", "created")}<th></th></tr>
        ${l.slice(0, C.limit).map((it) => `<tr class="click" data-cloud="${esc("r:" + it.arn)}" data-title="${esc(it.name)}"><td>${esc(it.name)}</td><td class="mono small">${esc(tkey(it))}</td><td class="small">${esc(it.region)}</td>
          <td class="small">${esc(gcol ? (it.g || {})[gcol.id] || "" : "")}</td><td class="small mono">${esc(String(it.extra?.created || "").slice(0, 10))}</td><td class="small">${consoleA(it, "↗")}</td></tr>`).join("")}</table>
        ${l.length > C.limit ? `<div class="section"><button class="btn" id="cl-more">show more (${num(Math.min(PAGE, l.length - C.limit))} of ${num(l.length - C.limit)} left)</button></div>` : ""}`;
      $("#cl-table").querySelectorAll("[data-sort]").forEach((h) => (h.onclick = () => { const k = h.dataset.sort; F.dir = F.sort === k && F.dir === "asc" ? "desc" : "asc"; F.sort = k; sync(); table(); }));
      const more = $("#cl-more"); if (more) more.onclick = () => { C.limit += PAGE; table(); };
    };
    let t = null;
    const draw = () => {
      $("#cl-facets").innerHTML = facetsHtml();
      $("#cl-facets").querySelectorAll("[data-facet]").forEach((s) => (s.onchange = () => { F[s.dataset.facet] = s.value; C.limit = PAGE; sync(); draw(); }));
      const q = $("#cl-q"); q.oninput = () => { clearTimeout(t); t = setTimeout(() => { F.q = q.value.trim(); C.limit = PAGE; sync(); table(); }, 180); };
      q.onchange = () => draw(); // refresh facet counts when the search is committed
      const cl = $("#cl-clear"); if (cl) cl.onclick = (e) => { e.preventDefault(); facets.forEach(([k]) => (F[k] = "")); G.forEach((g) => (F[g.id + "__not"] = "")); F.q = ""; C.limit = PAGE; sync(); draw(); };
      table();
    };
    draw();
  }

  // ------------------------------------------------------------------ Dashboard
  const kpi = (label, value, sub, color = "var(--info)") => `<div class="card kpi" style="--c:${color}"><div class="l">${esc(label)}</div><div class="v">${value}</div><div class="t">${sub || ""}</div></div>`;
  function hbars(rows, fmt, color = "var(--cl1)") { // rows: [label, value, title?, cls?]
    const max = Math.max(1, ...rows.map((r) => r[1]));
    return `<div class="cl-hb">${rows.map(([l, v, t, cls]) => `<div class="cl-hr ${cls || ""}" title="${esc(t || `${l}: ${fmt(v)}`)}"><span class="l">${esc(l)}</span><span class="b"><i style="width:${(100 * v) / max}%;background:${color}"></i></span><span class="v">${esc(fmt(v))}</span></div>`).join("")}</div>`;
  }
  function stackedMonths(months) {
    const tot = {}; months.forEach((m) => Object.entries(m.by_service || {}).forEach(([k, v]) => (tot[k] = (tot[k] || 0) + v)));
    const top = Object.entries(tot).sort((a, b) => b[1] - a[1]).slice(0, 8).map(([k]) => k), keys = [...top, "other"];
    const W = 640, H = 240, pad = { l: 56, r: 8, t: 10, b: 28 }, bw = (W - pad.l - pad.r) / Math.max(1, months.length);
    const pos = (m) => Object.values(m.by_service || {}).filter((v) => v > 0).reduce((a, v) => a + v, 0);
    const max = Math.max(1, ...months.map(pos)); // refunds/credits are negative: bars stack charges only
    const y = (v) => pad.t + (H - pad.t - pad.b) * (1 - v / max);
    let svg = `<svg viewBox="0 0 ${W} ${H}" class="cl-svg" role="img" aria-label="monthly cost by service">`;
    for (let i = 0; i <= 4; i++) { const v = (max * i) / 4; svg += `<line x1="${pad.l}" x2="${W - pad.r}" y1="${y(v)}" y2="${y(v)}" class="grid"/><text x="${pad.l - 6}" y="${y(v) + 4}" text-anchor="end" class="ax">${esc(usd(v))}</text>`; }
    months.forEach((m, i) => {
      let acc = 0; const x = pad.l + i * bw + bw * 0.15, w = bw * 0.7;
      const parts = keys.map((k) => [k, k === "other" ? Object.entries(m.by_service || {}).filter(([s, v]) => !top.includes(s) && v > 0).reduce((a, [, v]) => a + v, 0) : (m.by_service || {})[k] || 0]);
      const credits = Object.values(m.by_service || {}).filter((v) => v < 0).reduce((a, v) => a + v, 0);
      parts.forEach(([k, v], j) => { if (v <= 0) return; const y0 = y(acc + v), h = y(acc) - y0; acc += v;
        svg += `<rect x="${x}" y="${y0}" width="${w}" height="${Math.max(0, h)}" style="fill:var(${k === "other" ? "--cl-other" : "--cl" + (j + 1)})${m.partial ? ";opacity:.55" : ""}"><title>${esc(m.month)} · ${esc(k)}: ${esc(usd(v, 2))}</title></rect>`; });
      svg += `<text x="${x + w / 2}" y="${H - 10}" text-anchor="middle" class="ax">${esc(m.month)}${m.partial ? "*" : ""}<title>${esc(m.month)}: ${esc(usd(m.total, 2))} net${credits ? ` (credits/refunds ${esc(usd(credits, 2))} not drawn)` : ""}</title></text>`;
    });
    svg += "</svg>";
    const legend = `<div class="legend">${keys.map((k, j) => `<span><i style="background:var(${k === "other" ? "--cl-other" : "--cl" + (j + 1)})"></i>${esc(k)}</span>`).join("")}</div>`;
    return svg + legend;
  }
  function spark(days) {
    if (!days.length) return '<p class="muted small">no daily data</p>';
    const W = 640, H = 90, max = Math.max(1, ...days.map((d) => d.total)), min = Math.min(...days.map((d) => d.total));
    const x = (i) => 6 + (i * (W - 12)) / Math.max(1, days.length - 1), y = (v) => 8 + (H - 22) * (1 - v / max);
    const pts = days.map((d, i) => `${x(i)},${y(d.total)}`).join(" ");
    return `<svg viewBox="0 0 ${W} ${H}" class="cl-svg" role="img" aria-label="daily spend"><polygon points="${x(0)},${y(0)} ${pts} ${x(days.length - 1)},${y(0)}" style="fill:var(--cl1);opacity:.15"/>
      <polyline points="${pts}" style="fill:none;stroke:var(--cl1);stroke-width:2"/>${days.map((d, i) => `<circle cx="${x(i)}" cy="${y(d.total)}" r="4" class="pt"><title>${esc(d.date)}: ${esc(usd(d.total, 2))}</title></circle>`).join("")}
      <text x="6" y="${H - 2}" class="ax">${esc(days[0].date)}</text><text x="${W - 6}" y="${H - 2}" text-anchor="end" class="ax">${esc(days[days.length - 1].date)} · min ${esc(usd(min))} · max ${esc(usd(max))}</text></svg>`;
  }
  function drawDash(el) {
    const s = C.snap, cost = s.cost, months = cost?.months || [], full = months.filter((m) => !m.partial), mtd = months.find((m) => m.partial);
    const last = full[full.length - 1], prev = full[full.length - 2];
    const mom = last && prev && prev.total ? (100 * (last.total - prev.total)) / prev.total : null;
    const cappedN = Object.values(s.capped || {}).reduce((a, n) => a + n, 0);
    const noCost = '<p class="muted small">Cost not collected in this snapshot (run <code>make atlas-cloud</code> without <code>--no-cost</code>).</p>';
    const pats = churnPats(), bySvc = {};
    s.counts.forEach((c) => { const b = (bySvc[c.service] ||= { n: 0, churn: 0 }); b.n += c.n; if (isChurn(c.service, c.type, pats)) b.churn += c.n; });
    const svcRows = Object.entries(bySvc).sort((a, b) => b[1].n - a[1].n).slice(0, 15);
    const maxS = Math.max(1, ...svcRows.map(([, b]) => b.n));
    const byGroup = last?.by_group || mtd?.by_group;
    el.innerHTML = `<div class="grid g4 ekpis">
        ${kpi("Resources", num(total()), "tagged resources plus VPCs, EKS clusters, SageMaker endpoints, RDS clusters and buckets (untagged resources of other types are not included)")}
        ${kpi("Itemized", num((s.items || []).length), cappedN ? `${num(cappedN)} dropped by the per-type cap` : "the rest are count-only types", "var(--active)")}
        ${kpi("Regions", num((s.regions || []).length), esc((s.regions || []).join(", ")), "var(--planned)")}
        ${kpi("Last full month", cost && last ? usd(last.total) : "—", last ? esc(last.month) : "no cost data", "var(--held)")}
        ${kpi("Month over month", mom == null ? "—" : `${mom >= 0 ? "+" : ""}${mom.toFixed(1)}%`, prev ? `vs ${esc(prev.month)}` : "", mom == null ? "var(--info)" : mom > 5 ? "var(--bad)" : mom < -5 ? "var(--ok)" : "var(--info)")}
        ${kpi("Month to date", cost && mtd ? usd(mtd.total) : "—", mtd ? esc(mtd.month) : "", "var(--accent2)")}</div>
      <div class="grid g2">
        <div class="card"><h3>Monthly cost by service</h3>${cost && months.length ? stackedMonths(months) + '<div class="muted small">* month to date (partial). Bars stack charges; credits and refunds are in each month\'s hover title.</div>' : noCost}</div>
        <div class="card"><h3>Daily spend, last 30 days</h3>${cost ? spark(cost.daily || []) : noCost}</div>
        <div class="card"><h3>Cost by region ${last ? `<span class="muted small">${esc(last.month)}</span>` : ""}</h3>${cost && last ? hbars(Object.entries(last.by_region || {}).sort((a, b) => b[1] - a[1]).slice(0, 15), (v) => usd(v, 2)) : noCost}</div>
        <div class="card"><h3>Cost by ${esc(cost?.group_tag || "group tag")} ${last && byGroup ? `<span class="muted small">${esc(last.by_group ? last.month : mtd.month)}</span>` : ""}</h3>${!cost ? noCost : byGroup ? hbars(Object.entries(byGroup).sort((a, b) => b[1] - a[1]).slice(0, 15), (v) => usd(v, 2), "var(--cl2)") : `<p class="muted small">${esc(cost.note || (cost.group_tag ? `cost by ${cost.group_tag} not available (see snapshot errors)` : "no group tag configured"))}</p>`}</div>
        <div class="card"><h3>Resources by service <span class="muted small">top 15 · hatched = count-only (churn)</span></h3><div class="cl-hb">${svcRows.map(([k, b]) => `<div class="cl-hr" title="${esc(`${k}: ${num(b.n)} (${num(b.churn)} count-only)`)}"><span class="l">${esc(k)}</span>
          <span class="b"><i style="width:${(100 * (b.n - b.churn)) / maxS}%;background:var(--cl1)"></i><i class="churn" style="width:${(100 * b.churn) / maxS}%"></i></span><span class="v">${esc(num(b.n))}</span></div>`).join("")}</div></div>
        <div class="card"><h3>Snapshot errors (${(s.errors || []).length})</h3>${(s.errors || []).length ? `<table class="t"><tr><th>region</th><th>call</th><th>error</th></tr>${s.errors.map((e) => `<tr><td class="small">${esc(e.region)}</td><td class="mono small">${esc(e.call)}</td><td class="small">${esc(e.error)}</td></tr>`).join("")}</table>` : '<p class="muted small">none: every call succeeded</p>'}
          ${cost?.note ? `<p class="muted small">cost: ${esc(cost.note)}</p>` : ""}</div>
      </div>`;
  }
})();
