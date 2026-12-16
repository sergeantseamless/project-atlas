/* Project Atlas — Explore: one live, zoomable page drawn from ONE nested project graph (/api/tree, built by tree.py).
   Double-click a box (or tap ⤢) and it opens in place into what happens inside it; close it back into one box.
   Arrows of closed boxes roll up to the nearest visible box (with a count); click an arrow for everything behind it.
   Lenses add planned work and plan revisions (◷) or the lines not pursued (✖). Layout: ELK layered, nested. */
"use strict";
(() => {
  const W = 214, HEAD = 34, STORY_H = 30, ANIM = 380;
  const X = { tree: null, byId: {}, kids: {}, layout: null, sel: null, cam: { x: 40, y: 40, k: 0.8 }, listeners: [], elk: null, seq: 0, popT: null,
    open: new Set(JSON.parse(localStorage.getItem("atlas.x.open") || "null") || []), firstVisit: localStorage.getItem("atlas.x.open") === null, pr: null, // pr: the branch of #/explore?pr=…
    prData: null, prHits: [], prEnts: [], prOnly: 0, prBranch: null, lv: null, dim: true, stepId: null, // review mode: the PR lit on the whole canvas
    lens: JSON.parse(localStorage.getItem("atlas.x.lens") || '{"plan":false,"history":false}') };
  const KIND_NAME = { code: "code", artifact: "artifact", store: "data", model: "model", gate: "gate", person: "person", external: "external",
    ui: "screen", group: "group", arm: "arm of work", step: "step", branch: "branch", pfn: "function in a PR", plan: "plan", revision: "plan revision", milestone: "milestone",
    fstart: "function", fstep: "does", fcheck: "check", fsec: "class", floop: "loop", fwith: "with", ftry: "try", fend: "returns", fraise: "raises", fcall: "calls" };
  const FLOW_ICON = { fcheck: "◆ ", floop: "↻ ", ftry: "⚑ ", fwith: "⧉ ", fend: "● ", fraise: "✖ " };
  const STEP_ICON = typeof KIND_ICON === "object" ? KIND_ICON : {};
  const okey = () => (X.pr ? "atlas.x.open.review:" + X.pr : "atlas.x.open"); // each PR's review keeps its open boxes apart
  Object.keys(localStorage).filter((k) => k.startsWith("atlas.x.open.pr:")).forEach((k) => localStorage.removeItem(k)); // the PR-only view's keys (retired)
  const loadOpen = () => new Set(JSON.parse(localStorage.getItem(okey()) || "null") || []);
  const save = () => { localStorage.setItem(okey(), JSON.stringify([...X.open])); localStorage.setItem("atlas.x.lens", JSON.stringify(X.lens)); };

  // ------------------------------------------------------------------ registration (nav, entities, drawer)
  VIEWS.splice(2, 0, ["explore", "◎", "Explore"]);
  (window.atlasHooks ||= []).push(() => {
    items("plans").forEach((pl) => {
      const cur = (pl.revisions || []).find((r) => r.status === "current") || {};
      addEnt("plan:" + pl.id, "plan", { goal: pl.goal, now: cur.title, revisions: (pl.revisions || []).length, _plan: pl }, "Plan: " + pl.title, cur.outcome || "planned");
      if (S.ent[pl.node]) relate("plan:" + pl.id, pl.node, "plan for");
      (pl.revisions || []).forEach((r) => {
        const a = `plan:${pl.id}/${r.id}`;
        addEnt(a, "plan revision", { date: r.date, revision: r.status, outcome: r.outcome, path: (r.path || []).join(" → "), reason: r.reason, refs: r.refs, _rev: r, _plan: pl },
          `${pl.title} · ${r.title}`, r.status === "superseded" ? "superseded" : r.outcome);
        relate(a, "plan:" + pl.id, "revision of");
        if (r.decision && S.ent["decision:" + r.decision]) relate(a, "decision:" + r.decision, "decided by");
        if (r.step) { const [s, p] = r.step.split("/"); if (S.ent[`step:${s}/${p}`]) relate(a, `step:${s}/${p}`, "evidence"); }
      });
    });
    if (X.tree) registerTree();
  });
  function registerTree() {
    X.tree.nodes.forEach((n) => {
      if (n._ent) { addEnt(n.anchor, "inside a function", n._ent, n.title, null, { flowCode: n.flowCode }); return; }
      if (!n.anchor || n.anchor === "general") { n.anchor = "x:" + n.id; addEnt(n.anchor, "group", { contains: (X.kids[n.id] || []).length + " boxes", summary: n.sub }, n.title, null); }
    });
  }
  const prevSpecial = window.drawerSpecial;
  window.drawerSpecial = (e) => (prevSpecial ? prevSpecial(e) || "" : "") + special(e);

  function linkList(anchors, max = 50) {
    const a = anchors.filter((x) => S.ent[x]);
    return a.slice(0, max).map((x) => `<div class="xli"><a href="#" ${open(x)}>${esc(S.ent[x].title)}</a> ${pill(S.ent[x].status)}</div>`).join("")
      + (a.length > max ? `<div class="muted small">… ${a.length - max} more</div>` : "");
  }
  function special(e) {
    let h = "";
    if (e.type === "plan") h += revisionsHtml(e.obj._plan);
    if (e.type === "plan revision") {
      const r = e.obj._rev;
      h += `<div class="xrev st-${esc(r.status)}"><div class="muted small">${esc(r.date || "")} · ${esc(r.status)}</div><div class="xpath">${(r.path || []).map((p) => `<span>${esc(p)}</span>`).join("<i>→</i>")}</div>
        ${r.reason ? `<div class="why"><b>${r.status === "superseded" ? "Why it was replaced" : "Why"}:</b> ${md(r.reason)}</div>` : ""}</div>`;
    }
    if (e.type === "link") {
      const o = e.obj;
      h += `<div class="xlinkbox"><a href="#" ${open(o._from)}>${esc(o._fromT)}</a> <b>→</b> <a href="#" ${open(o._to)}>${esc(o._toT)}</a></div>
        ${o._list.map((b) => `<div class="card xlinkcard"><div><b>${esc(b.label || b.kind)}</b> <span class="muted small">${esc(b.kind)}${b.where ? " · " + esc(b.where) : ""}</span></div>
          <div class="small"><a href="#" ${open(anchorOf(b.from))}>${esc(X.byId[b.from]?.title || b.from)}</a> → <a href="#" ${open(anchorOf(b.to))}>${esc(X.byId[b.to]?.title || b.to)}</a></div>
          ${b.detail ? `<div class="small" style="color:var(--fg2)">${md(b.detail)}</div>` : ""}</div>`).join("")}`;
    }
    const n = X.tree && X.tree.nodes.find((x) => x.anchor === e.anchor);
    if (n) {
      const b = n.badges || {};
      if ((b.plan || []).length) h += `<div class="section"><h4>◷ Plan ahead</h4>${b.plan.map((p) => revisionsHtml(items("plans").find((x) => "plan:" + x.id === p), true)).join("")}</div>`;
      if ((b.why || []).length) h += `<div class="section"><h4>⚖ Why it is this way (${b.why.length})</h4>${linkList(b.why, 8)}</div>`;
      if ((b.dropped || []).length) h += `<div class="section"><h4>✖ Not pursued / held (${b.dropped.length})</h4>${linkList(b.dropped, 8)}</div>`;
      if (X.pr && curView() === "explore" && n.delta && !n.flow && !ancestors(n.id).includes("prs")) h += `<div class="section"><h4>⑂ In this PR: ${esc(n.delta)}</h4><p class="small">${e.flowCode ? "The code below is the branch's, with the lines it changes marked. " : ""}${n.lazy?.ref ? "Open the box (⤢) for its flowchart as the branch has it: the steps the PR changes stay lit." : ""}</p></div>`;
      if (curView() !== "explore" || X.sel !== n.id) h += `<div class="section"><a href="#/explore/${encodeURIComponent(n.id)}" data-xfocus="${esc(n.id)}">Show in Explore ◎</a></div>`;
    }
    return h;
  }
  function revisionsHtml(pl, compact) {
    if (!pl) return "";
    const revs = pl.revisions || [];
    return `${compact ? `<div class="muted small"><a href="#" ${open("plan:" + pl.id)}>${esc(pl.title)}</a> — ${esc(pl.goal || "")}</div>` : pl.goal ? `<p><b>Goal:</b> ${md(pl.goal)}</p>` : ""}
      <div class="xrevs">${revs.map((r) => `<div class="xrev st-${esc(r.status)}"><div class="muted small">${esc(r.date || "")} · <b>${esc(r.status)}</b>${r.outcome ? " · " + esc(r.outcome) : ""}</div>
        <a href="#" ${open(`plan:${pl.id}/${r.id}`)}><b>${esc(r.title)}</b></a>
        ${compact ? "" : `<div class="xpath">${(r.path || []).map((p) => `<span>${esc(p)}</span>`).join("<i>→</i>")}</div>`}
        ${r.status === "superseded" && (r.reason || r._reason) ? `<div class="small xwhy">replaced: ${md(r.reason || r._reason)}</div>` : ""}</div>`).join("")}</div>`;
  }
  const anchorOf = (id) => X.byId[id]?.anchor || id;

  // ------------------------------------------------------------------ visibility + roll-up
  const lensOk = (n) => n && (n.lens === "now" || (n.lens === "plan" && X.lens.plan) || (n.lens === "history" && X.lens.history));
  const visKids = (id) => (X.kids[id] || []).filter(lensOk);
  const canOpen = (n) => visKids(n.id).length > 0 || !!(n.lazy && !n.lazy.loaded);
  const isOpen = (id) => X.open.has(id) && visKids(id).length > 0;
  function rep(id) { // nearest visible box for a node (null if hidden by a lens)
    const chain = []; for (let n = X.byId[id]; n; n = X.byId[n.parent]) chain.unshift(n);
    let r = null; for (const n of chain) { if (!lensOk(n)) break; r = n.id; if (!isOpen(n.id)) break; } return r;
  }
  const ancestors = (id) => { const a = []; for (let n = X.byId[id]; n; n = X.byId[n.parent]) a.push(n.id); return a; };
  function visibleEdges() {
    const agg = new Map();
    for (const e of X.tree.edges) {
      if (e.focus) continue;
      if (e.lens === "plan" && !X.lens.plan) continue;
      const a = rep(e.from), b = rep(e.to); if (!a || !b || a === b) continue;
      if (ancestors(a).includes(b) || ancestors(b).includes(a)) continue;
      const k = a + ">" + b; if (!agg.has(k)) agg.set(k, { id: k, from: a, to: b, list: [] }); agg.get(k).list.push(e);
    }
    for (const g of agg.values()) {
      const labels = [...new Set(g.list.map((e) => e.label).filter(Boolean))];
      g.label = g.list.length === 1 ? (labels[0] || "") : labels.length === 1 ? `${labels[0]} ×${g.list.length}` : `${g.list.length} links`;
      g.style = g.list.some((e) => (e.style || "solid") === "solid") ? "solid" : g.list[0].style;
      g.kind = g.list[0].kind; g.rolled = g.list.length > 1 || g.list[0].from !== g.from || g.list[0].to !== g.to;
    }
    return [...agg.values()];
  }

  // ------------------------------------------------------------------ review mode: the PR lit, the rest of the canvas stepped back
  function prLevels() { // lit: what the PR adds or changes · path: an open box with changes inside · ctx: around them · dim: the rest
    const box = "pr:" + X.pr;
    if (!X.pr || !X.byId[box] || !X.layout) return null;
    const lit = new Set(), anc = new Set([box, "prs"]);
    for (const n of X.tree.nodes) {
      if (!n.delta) continue;
      const a = ancestors(n.id); if (a.includes("prs") && !a.includes(box)) continue; // another PR's boxes stay back
      lit.add(n.id); a.slice(1).forEach((x) => anc.add(x));
    }
    const lv = new Map();
    for (const id in X.layout.nodes) {
      lv.set(id, lit.has(id) ? "lit" : anc.has(id) ? (isOpen(id) ? "path" : "lit")
        : ancestors(id).slice(1).some((a) => lit.has(a) || a === box) ? "ctx" : "dim"); // the unchanged steps of a changed function stay readable
    }
    for (const e of X.edges || []) { // what a changed box talks to: half lit, so its place in the big picture shows
      const a = lv.get(e.from), b = lv.get(e.to);
      if (a === "lit" && b === "dim") lv.set(e.to, "ctx"); else if (b === "lit" && a === "dim") lv.set(e.from, "ctx");
    }
    return lv;
  }
  function markPr(box) { // the boxes on the canvas whose code this PR changes: lit, and read at the branch when opened
    const d = X.prData; if (!d) return;
    const byPath = new Map(); d.files.forEach((f) => { byPath.set(f.path, f); if (f.old) byPath.set(f.old, f); });
    const placed = new Set();
    X.tree.nodes.forEach((n) => {
      if (n.flow || !n.anchor || !S.ent[n.anchor] || ancestors(n.id).includes("prs")) return;
      if ((X.kids[n.id] || []).length) return; // a box of boxes: its own boxes light up, not the whole of it
      const links = codeLinks(n.anchor), first = byPath.get(links[0]?.path); // `fn` and the box's flowchart belong to its first link
      const f = first || links.map((c) => byPath.get(c.path)).find(Boolean); if (!f) return;
      const fn = first && S.ent[n.anchor].obj?.fn, file = f.status === "added" ? "new" : f.status === "deleted" ? "removed" : "changed";
      let st = file, x = null;
      if (fn && !f.error) { // a function, or a class: only when it (or one of its methods) changed
        x = f.functions.find((y) => y.name === fn);
        const inner = x ? [] : f.functions.filter((y) => y.name.startsWith(fn + "."));
        if (!x && !inner.length) return; // the file changed, this box's code did not
        st = x ? x.status : inner.every((y) => y.status === "removed") ? "removed" : inner.every((y) => y.status === "new") ? "new" : "changed";
      }
      n.delta = st; X.prHits.push(n.id); placed.add(f.path);
      const gone = st === "removed";
      if (first && n.lazy && !gone) Object.assign(n.lazy, x ? { path: f.path, ref: d.branch } : { path: f.path, ref: d.branch, fn: null, line: null }); // not one changed function: the file's outline at the branch, its changed functions marked
      if (!gone) { S.ent[n.anchor].flowCode = { path: f.path, ref: d.branch, name: x?.name || null, from: x ? x.start || x.line : 1, to: x?.end || null, hl: null, marks: f.changed }; X.prEnts.push(n.anchor); }
      const pf = X.byId[box.id + "~" + f.path.replace(/~/g, "%7E")]; if (pf && !pf.jump) pf.jump = n.id; // from the PR's file list to its place on the canvas
    });
    X.prOnly = d.files.filter((f) => !placed.has(f.path)).length;
    X.prBranch = d.branch;
  }
  function litList() { // the lit boxes in reading order (left to right, then down)
    const L = X.layout; if (!X.lv || !L) return [];
    return [...X.lv].filter(([id, v]) => v === "lit" && !ancestors(id).includes("prs")).map(([id]) => id)
      .sort((a, b) => L.nodes[a].x - L.nodes[b].x || L.nodes[a].y - L.nodes[b].y);
  }
  function fitLit() { // start on what the PR changes on the canvas (else on the PR's own box)
    const ids = litList(), use = ids.length ? ids : [rep("pr:" + X.pr)].filter(Boolean);
    const rs = use.map((id) => X.layout.nodes[id]).filter(Boolean); if (!rs.length) { fit(false, 0.62); return; }
    const x0 = Math.min(...rs.map((r) => r.x)), y0 = Math.min(...rs.map((r) => r.y));
    const x1 = Math.max(...rs.map((r) => r.x + r.w)), y1 = Math.max(...rs.map((r) => r.y + r.h));
    X.cam = fitRect({ x: x0, y: y0, w: x1 - x0, h: y1 - y0 }, 120); X.cam.k = Math.min(X.cam.k, 1);
    if (X.cam.k < 0.3) { X.cam = fitRect(rs[0], 200); X.cam.k = Math.min(X.cam.k, 1); } // spread far apart: start at the first
    apply(false);
  }

  // ------------------------------------------------------------------ ELK graph
  const lines = (s, per) => Math.max(1, Math.ceil(String(s || "").length / per));
  function leafH(n) {
    const t = Math.min(2, lines(n.title, 24)), x = n.text ? Math.min(n.kind === "step" ? 2 : 3, lines(n.text, 30)) : 0;
    return 20 + 17 * t + (x ? 6 + 14.5 * x : 0) + (canOpen(n) ? 20 : 0) + (n.state ? 4 : 0) + (n.exit ? 6 + 14.5 * Math.min(2, lines(n.exit, 30)) : 0) + (n.flow ? (x ? 18 : 12) : 0) + (n.stale ? 14 : 0); // flow boxes: room for the </> footer (and "notes out of date")
  }
  function labelSize(t) { const w = Math.min(150, t.length * 6.3 + 14); return { width: w, height: t.length * 6.3 + 14 > 150 ? 30 : 18 }; }
  function buildElk(edges) {
    const make = (n) => {
      if (!isOpen(n.id)) return { id: n.id, width: W, height: leafH(n) };
      const top = HEAD + (n.frame?.story ? STORY_H : n.sub ? 14 : 0);
      const inside = n.lazy || n.flow ? { // code reads top to bottom: a function's inside is laid out downward, on its own
        "elk.hierarchyHandling": "SEPARATE_CHILDREN", "elk.algorithm": "layered", "elk.direction": "DOWN", "elk.edgeRouting": "ORTHOGONAL",
        "elk.layered.spacing.nodeNodeBetweenLayers": "34", "elk.spacing.nodeNode": "22", "elk.edgeLabels.placement": "CENTER",
        "elk.layered.considerModelOrder.strategy": "NODES_AND_EDGES", "elk.layered.nodePlacement.strategy": "SIMPLE" } : {}; // SIMPLE keeps a chain of checks in one column
      return { id: n.id, children: visKids(n.id).map(make), edges: [],
        layoutOptions: { "elk.padding": `[top=${top},left=16,bottom=16,right=16]`, "elk.nodeSize.constraints": "MINIMUM_SIZE", "elk.nodeSize.minimum": "(300, 90)", ...inside } };
    };
    const root = { id: "root", children: X.tree.nodes.filter((n) => !n.parent && lensOk(n)).map(make), edges: [], layoutOptions: {
      "elk.algorithm": "layered", "elk.direction": "RIGHT", "elk.hierarchyHandling": "INCLUDE_CHILDREN", "elk.edgeRouting": "ORTHOGONAL",
      "elk.layered.spacing.nodeNodeBetweenLayers": "64", "elk.spacing.nodeNode": "24", "elk.layered.spacing.edgeNodeBetweenLayers": "18",
      "elk.spacing.edgeLabel": "3", "elk.edgeLabels.placement": "CENTER", "elk.layered.considerModelOrder.strategy": "NODES_AND_EDGES",
      "elk.layered.crossingMinimization.forceNodeModelOrder": "false", "elk.json.edgeCoords": "ROOT", "elk.json.shapeCoords": "ROOT",
      "elk.layered.nodePlacement.strategy": "NETWORK_SIMPLEX", "elk.padding": "[top=20,left=20,bottom=20,right=20]" } };
    const where = {}; const index = (g) => { where[g.id] = g; (g.children || []).forEach(index); }; index(root);
    for (const e of edges) { // an edge lives in the lowest common open ancestor
      const aa = ancestors(e.from), bb = new Set(ancestors(e.to));
      const lca = aa.slice(1).find((x) => bb.has(x) && where[x]?.children) || "root";
      const t = e.label || ""; const ls = labelSize(t);
      where[lca].edges.push({ id: e.id, sources: [e.from], targets: [e.to], labels: t ? [{ id: e.id + "#l", text: t, ...ls }] : [] });
    }
    return root;
  }
  function flatten(res) {
    const nodes = {}, edges = {};
    const walk = (g) => {
      (g.children || []).forEach((c) => { nodes[c.id] = { x: c.x, y: c.y, w: c.width, h: c.height }; walk(c); });
      (g.edges || []).forEach((e) => { edges[e.id] = e; });
    };
    walk(res); return { nodes, edges, w: res.width, h: res.height };
  }

  // ------------------------------------------------------------------ draw
  const world = () => $("#xworld"), vp = () => $("#xvp");
  function apply(animate) {
    const w = world(); if (!w) return;
    w.style.transition = animate ? `transform ${ANIM}ms ease` : "none";
    w.style.transform = `translate(${X.cam.x}px,${X.cam.y}px) scale(${X.cam.k})`;
    vp().classList.toggle("x-far", X.cam.k < 0.45);
  }
  async function relayout(anchorId, opts = {}) {
    const my = ++X.seq;
    const before = anchorId && X.layout?.nodes[anchorId];
    const edges = visibleEdges();
    const res = await X.elk.layout(buildElk(edges));
    if (my !== X.seq) return;
    X.layout = flatten(res); X.edges = edges;
    const after = anchorId && X.layout.nodes[anchorId];
    if (before && after) { X.cam.x += (before.x - after.x) * X.cam.k; X.cam.y += (before.y - after.y) * X.cam.k; }
    if (opts.zoomTo && after) { // an opened box should be readable: grow it to ~70% of the view, keeping it in place if it already is
      const v = vp(), W0 = v.clientWidth, H0 = v.clientHeight - 60;
      const n0 = X.byId[anchorId], tall = (n0?.lazy || n0?.flow) && after.h > after.w * 2; // a long function: start readable, at its top
      const want = Math.min(1.1, (W0 * 0.9) / after.w, (H0 * 0.92) / after.h), k = Math.max(innerWidth < 900 ? 0.62 : tall ? 0.8 : 0.45, want);
      const sx = (after.x + after.w) * X.cam.k + X.cam.x, sy = (after.y + after.h) * X.cam.k + X.cam.y;
      const offscreen = after.x * X.cam.k + X.cam.x < 0 || sx > W0 || sy > H0 + 60 || after.y * X.cam.k + X.cam.y < 50;
      if (want > X.cam.k * 1.08 || offscreen) {
        const fitsW = after.w * k <= W0 - 20, fitsH = after.h * k <= H0 - 10;
        X.cam = { k, x: fitsW ? W0 / 2 - (after.x + after.w / 2) * k : 16 - after.x * k, y: fitsH ? 60 + H0 / 2 - (after.y + after.h / 2) * k : 64 - after.y * k };
      }
    }
    draw(!!before); apply(!!before);
    if (opts.fit) fit(false, 0.62);
    if (opts.fitLit) fitLit();
    if (opts.focus) flyToNode(opts.focus);
  }
  function badgeHtml(n) {
    const b = n.badges || {}; const c = [];
    if ((b.loose || []).length) c.push(`<span class="xb-l" data-pop="${esc(n.id)}" title="loose ends">⚠ ${b.loose.length}</span>`);
    if ((b.plan || []).length) c.push(`<span class="xb-p" data-pop="${esc(n.id)}" title="plan ahead">◷ ${b.plan.length}</span>`);
    if ((b.why || []).length) c.push(`<span class="xb-w" data-pop="${esc(n.id)}" title="decisions: why it is this way">⚖ ${b.why.length}</span>`);
    if ((b.dropped || []).length) c.push(`<span class="xb-d" data-pop="${esc(n.id)}" title="not pursued / held">✖ ${b.dropped.length}</span>`);
    if (n.jump) c.push(`<span class="xb-j" data-xjump="${esc(n.jump)}" title="opens elsewhere: go there">↗</span>`);
    return c.length ? `<div class="xb">${c.join("")}</div>` : "";
  }
  function nodeInner(n, opened) {
    const k = visKids(n.id).length, st = (n.delta ? `<span class="xdelta">${esc(n.delta)}</span>` : "") + (n.state ? `<span class="xst s-${esc(n.state)}">${esc(n.label || n.state)}</span>` : "");
    const icon = n.flow && FLOW_ICON[n.kind] ? FLOW_ICON[n.kind] : n.kind === "step" ? (STEP_ICON[n.sub] || "•") + " " : n.kind === "plan" ? "◷ " : n.kind === "arm" ? "⑂ " : n.step ? `<span class="xnum">${n.step}</span>` : "";
    const code = n.kind !== "group" && n.anchor ? codeBtn(n.anchor, "xcode") : ""; // </> opens the code behind the box (app.js codeLinks)
    if (opened) {
      return `<div class="xh"><button class="xtog" data-xtog="${esc(n.id)}" title="close into one box">⤡</button>${code}
        <div class="xht">${icon}${esc(n.title)} ${st} <span class="muted small">${esc(KIND_NAME[n.kind] || n.kind)}</span></div>
        ${n.frame?.story ? `<div class="xhs">${esc(n.frame.story)}</div>` : n.sub ? `<div class="xhs">${esc(n.sub)}</div>` : ""}</div>${badgeHtml(n)}`;
    }
    const more = k ? `⤢ ${k} inside` : n.lazy && !n.lazy.loaded ? (n.lazy.loading ? "reading…" : n.flow && n.lazy.name ? `⤢ ƒ ${esc(n.lazy.name)}` : "⤢ inside") : "";
    return `${badgeHtml(n)}<div class="xt">${icon}${esc(n.title)}</div>${n.text ? `<div class="xx">${esc(n.text)}</div>` : ""}${n.exit ? `<div class="xexit">${esc(n.exit)}</div>` : ""}${n.stale ? `<div class="xstale">notes out of date</div>` : ""}
      <div class="xf">${st}${code}${more ? `<button class="xtog" data-xtog="${esc(n.id)}" title="${n.lazy && !k ? "open what happens inside, read from the code" : "open in place"}">${more}</button>` : n.lazy?.error ? `<span class="muted small" title="${esc(n.lazy.error)}">can't read the code</span>` : ""}</div>`;
  }
  function draw(animate) {
    const L = X.layout, host = $("#xnodes"); if (!L || !host) return;
    const seen = new Set();
    const order = X.tree.nodes.filter((n) => L.nodes[n.id]);
    X.lv = prLevels(); vp()?.classList.toggle("prmode", !!X.lv); vp()?.classList.toggle("prdim", !!X.lv && X.dim); // outlines and stepping stay with dimming off
    for (const n of order) {
      const r = L.nodes[n.id]; seen.add(n.id);
      let el = document.getElementById("xn-" + n.id);
      const opened = isOpen(n.id);
      const cls = `xn k-${n.kind} ${n.state ? "st-" + n.state : ""} l-${n.lens} ${opened ? "open" : ""} ${n.dashed ? "dashed" : ""} ${n.noted ? "noted" : ""} ${n.delta ? "d-" + n.delta : ""} ${X.sel === n.id ? "sel" : ""} ${n.revision ? "rev-" + n.revision : ""} ${X.lv ? "lv-" + X.lv.get(n.id) : ""}`;
      const fresh = !el;
      if (fresh) { el = document.createElement("div"); el.id = "xn-" + n.id; el.dataset.id = n.id; host.appendChild(el); el.style.opacity = "0"; }
      el.className = cls; el.style.transition = animate && !fresh ? `left ${ANIM}ms ease, top ${ANIM}ms ease, width ${ANIM}ms ease, height ${ANIM}ms ease` : "none";
      const html = nodeInner(n, opened); if (el._h !== html) { el.innerHTML = html; el._h = html; }
      Object.assign(el.style, { left: r.x + "px", top: r.y + "px", width: r.w + "px", height: r.h + "px", zIndex: String(ancestors(n.id).length) });
      if (fresh) requestAnimationFrame(() => { el.style.transition = `opacity ${animate ? ANIM : 120}ms ease ${animate ? ANIM * 0.6 : 0}ms`; el.style.opacity = ""; }); // "": the stylesheet decides (review mode dims)
    }
    [...host.children].forEach((el) => { if (!seen.has(el.dataset.id)) el.remove(); });
    drawEdges(animate);
  }
  function drawEdges(animate) {
    const L = X.layout, svg = $("#xedges"), lab = $("#xlabels");
    let p = "", l = "";
    // the selection is a SUBTREE: when the selected box is opened, its arrows follow onto the boxes inside it
    const inside = (id) => !!X.sel && (id === X.sel || ancestors(id).includes(X.sel));
    const covered = new Set(); let calls = "";
    // call arrows: from a step that calls a function of the same file to that function's box in the file's outline,
    // so data can be followed from function to function (drawn over the layout: each function is laid out on its own)
    const fnBox = new Map(); X.tree.nodes.forEach((n) => { if (n.outlineOf) fnBox.set(`${n.outlineOf}|${n.lazy.path}|${n.lazy.fn}`, n.id); });
    const drawn = new Set();
    if (fnBox.size) for (const c of X.tree.nodes) {
      if (!c.flow || c.outlineOf || !c.lazy?.fn || isOpen(c.id)) continue; // opened: the callee is drawn inside it
      const src = rep(c.id), sn = X.byId[src]; // a call chip inside a closed step: the arrow starts at the step
      if (!sn || !sn.flow || sn.outlineOf || !L.nodes[src]) continue; // a closed function: the arrow between functions says it
      const up = ancestors(src), at = up.find((a) => fnBox.has(`${a}|${c.lazy.path}|${c.lazy.fn}`)); if (!at) continue;
      if (!up.slice(0, up.indexOf(at)).some((a) => X.byId[a]?.outlineOf)) continue; // only from inside an open function (a closed class says nothing)
      const t = rep(fnBox.get(`${at}|${c.lazy.path}|${c.lazy.fn}`)); if (!t || up.includes(t) || drawn.has(src + ">" + t)) continue; // a function calling itself
      drawn.add(src + ">" + t); const m = { id: src, lazy: c.lazy };
      const A = L.nodes[src], B = L.nodes[t]; if (!B) continue;
      let x1, y1, x2, y2, cv;
      if (B.x >= A.x + A.w) { x1 = A.x + A.w; y1 = A.y + A.h / 2; x2 = B.x; y2 = B.y + Math.min(B.h, 40) / 2; cv = (x2 - x1) / 2; cv = `C${x1 + cv},${y1} ${x2 - cv},${y2}`; }
      else if (B.x + B.w <= A.x) { x1 = A.x; y1 = A.y + A.h / 2; x2 = B.x + B.w; y2 = B.y + Math.min(B.h, 40) / 2; cv = (x1 - x2) / 2; cv = `C${x1 - cv},${y1} ${x2 + cv},${y2}`; }
      else { const down = B.y > A.y; x1 = A.x + A.w / 2; y1 = down ? A.y + A.h : A.y; x2 = B.x + B.w / 2; y2 = down ? B.y : B.y + B.h; cv = (y2 - y1) / 2; cv = `C${x1},${y1 + cv} ${x2},${y2 - cv}`; }
      const hot = !!X.sel && inside(m.id) !== inside(t), off = X.lv && X.dim && (X.lv.get(m.id) === "dim" || X.lv.get(t) === "dim") ? "pr-off" : "";
      calls += `<path class="xe k-callto ${hot ? "hot" : ""} ${off}" d="M${x1},${y1} ${cv} ${x2},${y2}" marker-end="url(#xarrow${hot ? "h" : "c"})"/>`;
      const tup = ancestors(t); // the step says it more exactly (a known limit: another caller behind the same lifted arrow fades too)
      for (const e of X.edges) if (e.kind === "call" && up.includes(e.from) && tup.includes(e.to)) covered.add(e.id);
    }
    for (const e of X.edges) {
      const r = L.edges[e.id]; if (!r || !r.sections) continue;
      const a = inside(e.from), b = inside(e.to);
      const hot = !!X.sel && a !== b, dim = !!X.sel && !hot && !(a && b);
      const off = X.lv && X.dim && (X.lv.get(e.from) === "dim" || X.lv.get(e.to) === "dim") ? "pr-off" : ""; // review mode: arrows of the rest step back
      for (const s of r.sections) {
        const pts = [s.startPoint, ...(s.bendPoints || []), s.endPoint];
        p += `<path class="xe k-${e.kind} ${covered.has(e.id) ? "covered" : ""} s-${e.style || "solid"} ${e.rolled ? "rolled" : ""} ${hot ? "hot" : ""} ${dim ? "dim" : ""} ${off}" d="M${pts.map((q) => `${q.x},${q.y}`).join("L")}" marker-end="url(#xarrow${hot ? "h" : e.kind === "call" ? "c" : ""})"/>`;
      }
      (r.labels || []).forEach((lb) => {
        l += `<div class="xl k-${e.kind} ${e.rolled ? "rolled" : ""} ${hot ? "hot" : ""} ${dim ? "dim" : ""} ${off}" data-xedge="${esc(e.id)}" style="left:${lb.x}px;top:${lb.y}px;width:${lb.width}px;min-height:${lb.height}px">${esc(lb.text)}</div>`;
      });
    }
    p += calls;
    // focus links: what the selected box *is* elsewhere (e.g. the model in the lineage) — drawn only for the selection
    if (X.sel) {
      for (const e of X.tree.edges) {
        if (!e.focus) continue;
        const a = rep(e.from), b = rep(e.to); if (!a || !b || a === b) continue;
        if (inside(a) === inside(b)) continue; // only links that leave the selected box (or what is inside it)
        const A = L.nodes[a], B = L.nodes[b]; if (!A || !B) continue;
        const x1 = A.x + A.w / 2, y1 = A.y + A.h, x2 = B.x + B.w / 2, y2 = B.y;
        const cy = (y1 + y2) / 2;
        p += `<path class="xe k-bind hot" d="M${x1},${y1} C${x1},${cy} ${x2},${cy} ${x2},${y2}" marker-end="url(#xarrowh)"/>`;
        const other = X.byId[inside(a) ? b : a];
        l += `<div class="xl k-bind hot" data-xfocus="${esc(e.to)}" style="left:${(x1 + x2) / 2 - 70}px;top:${cy - 9}px;width:140px">is → ${esc(other.title)}</div>`;
      }
    }
    svg.setAttribute("width", L.w + 40); svg.setAttribute("height", L.h + 40);
    svg.innerHTML = `<defs><marker id="xarrow" viewBox="0 0 10 10" refX="9" refY="5" markerWidth="7" markerHeight="7" orient="auto-start-reverse"><path d="M0,0L10,5L0,10z" fill="#6e7681"/></marker>
      <marker id="xarrowc" viewBox="0 0 10 10" refX="9" refY="5" markerWidth="7" markerHeight="7" orient="auto-start-reverse"><path d="M0,0L10,5L0,10z" fill="#39c5cf"/></marker>
      <marker id="xarrowh" viewBox="0 0 10 10" refX="9" refY="5" markerWidth="7" markerHeight="7" orient="auto-start-reverse"><path d="M0,0L10,5L0,10z" fill="#f0883e"/></marker></defs>${p}`;
    lab.innerHTML = l;
    if (animate) { svg.classList.remove("fadein"); lab.classList.remove("fadein"); void svg.offsetWidth; svg.classList.add("fadein"); lab.classList.add("fadein"); }
  }

  // ------------------------------------------------------------------ camera
  function fitRect(r, pad = 30) {
    const v = vp(), dw = document.body.classList.contains("drawer-open") && innerWidth > 900 ? 0 : 0;
    const W0 = v.clientWidth - dw, H0 = v.clientHeight - 56;
    const k = Math.min(1.2, Math.max(0.05, Math.min(W0 / (r.w + pad * 2), H0 / (r.h + pad * 2))));
    return { k, x: (W0 - r.w * k) / 2 - r.x * k, y: 56 + (H0 - r.h * k) / 2 - r.y * k };
  }
  function fit(animate = true, minK = 0) { // fit everything; if that is unreadable, start at the left of what is open
    if (!X.layout) return; X.cam = fitRect({ x: 0, y: 0, w: X.layout.w, h: X.layout.h });
    if (X.cam.k < minK) {
      const opened = [...X.open].map((id) => X.layout.nodes[id]).filter(Boolean).sort((a, b) => b.w * b.h - a.w * a.h)[0];
      const r = opened || { x: 0, y: 0, h: X.layout.h }; const v = vp();
      X.cam = { k: minK, x: 24 - r.x * minK + (opened ? 0 : 0), y: 64 + Math.max(0, (v.clientHeight - 64 - r.h * minK) / 2) - r.y * minK };
    }
    apply(animate);
  }
  function flyToNode(id) {
    const r = X.layout?.nodes[id]; if (!r) return;
    const v = vp(); const k = Math.max(X.cam.k, Math.min(1, (v.clientWidth * 0.5) / r.w));
    X.cam = { k, x: v.clientWidth / 2 - (r.x + r.w / 2) * k, y: v.clientHeight / 2 - (r.y + Math.min(r.h, 200) / 2) * k }; apply(true);
  }

  // ------------------------------------------------------------------ actions
  async function loadInside(n) { // graft the flow of a function (or a file's functions) under box n
    const L = n.lazy; if (!L || L.loaded || L.loading) return;
    const tree = X.tree; L.loading = true; if (X.layout) draw(false);
    const q = L.pr ? new URLSearchParams({ branch: L.pr }) : new URLSearchParams({ path: L.path });
    if (L.fn) q.set("fn", L.fn); if (L.line) q.set("line", L.line); if (L.ref) q.set("ref", L.ref);
    let d = null, ok = false;
    try { const r = await fetch((L.pr ? "/api/pr?" : "/api/flow?") + q.toString()); ok = r.ok; d = await r.json(); } catch (err) { d = { error: String(err) }; }
    L.loading = false;
    if (X.tree !== tree) return; // the tree was rebuilt (level switch, re-entry) while this loaded: the new one loads its own
    L.loaded = true;
    if (L.pr) { if (!ok || !d?.files) L.error = d?.error || "could not read this branch"; else graftPr(n, d); return; }
    if (!ok || !d?.graph) { L.error = d?.error || "could not read this file"; return; }
    repoFiles.delete(codeKey(d.path, L.ref)); // the code pane re-reads the file this flowchart was just read from (line numbers match)
    const gid = (x) => n.id + "~" + x, where = d.fn ? d.fn.name : d.path;
    d.graph.nodes.forEach((g) => {
      const stale = g.kind === "fstart" && d.graph.notes === "stale"; // the code changed since its notes were written
      const delta = g.delta && { new: "new in this PR", changed: "changed by this PR" }[g.delta];
      const m = { id: gid(g.id), parent: g.parent ? gid(g.parent) : n.id, kind: g.kind, flow: true, noted: !!g.noted, title: g.title, text: g.text, exit: g.exit || "", lens: "now", anchor: "flow:" + gid(g.id),
        stale: stale && !L.ref, delta: g.delta || null, /* on a PR the notes describe main's version: the drawer says so, the box stays quiet */ _ent: { kind: KIND_NAME[g.kind], in: where, "in this PR": delta || undefined, condition: g.cond || undefined, then: g.exit || undefined, [g.noted ? "what it does" : "detail"]: g.text || undefined,
          "the code says": g.said || undefined, note: g.more || (stale ? (L.ref ? "Notes were written for main's version; this branch changed the code, so the boxes show what the code says." : "Plain-English notes are out of date: the code changed since they were written.") : undefined),
          "on branch": L.ref || undefined, code: L.ref ? undefined : g.line ? `${d.path}:${g.line}` : d.path } };
      if (g.call) m.lazy = { path: g.call.path, fn: g.call.fn, name: g.call.name, ref: L.ref || null }; // a call inside a PR's code is read at that PR too
      if (g.call && !d.fn) m.outlineOf = n.id; // a function's own box in this file's outline: call arrows point at it
      X.tree.nodes.push(m); X.byId[m.id] = m; (X.kids[m.parent] ||= []).push(m);
      if (d.fn && g.line) m.flowCode = { path: d.path, ref: L.ref || null, name: d.fn.name, from: d.fn.start || d.fn.line, to: d.fn.end, hl: [g.line, g.end || g.line], marks: d.graph.changed || null };
      addEnt(m.anchor, "inside a function", m._ent, m.title, null, { flowCode: m.flowCode });
    });
    d.graph.edges.forEach((e) => X.tree.edges.push({ id: n.id + "~" + e.id, from: gid(e.from), to: gid(e.to), label: e.label, kind: e.kind || "flow", style: "solid", lens: "now" }));
  }
  function graftPr(n, d) { // under a PR's box: a box per changed Python file, inside it a box per function the PR adds, changes or removes
    if (n.id === "pr:" + X.pr) X.prData = d;
    const add = (m) => { X.tree.nodes.push(m); X.byId[m.id] = m; (X.kids[m.parent] ||= []).push(m); if (m._ent) addEnt(m.anchor, "in a PR", m._ent, m.title, null, { flowCode: m.flowCode }); };
    const word = { new: "new in this PR", changed: "changed by this PR", removed: "removed by this PR" };
    if (!d.files.length) add({ id: n.id + "~none", parent: n.id, kind: "pfn", flow: true, lens: "now", title: "No Python changes", text: "This PR changes no Python files, so there is no flowchart to draw." });
    n.text = n.text.replace(/ · at \w+$/, "") + (d.head_sha ? ` · at ${d.head_sha.slice(0, 8)}` : ""); // the commit these flowcharts are read from
    d.files.forEach((f) => {
      // ids from the path and the function's name, so the boxes a reviewer left open still mean the same after a push
      const fid = n.id + "~" + f.path.replace(/~/g, "%7E"), fns = f.functions;
      repoFiles.delete(codeKey(f.path, d.branch)); // the branch may have moved since the code panel last read this file
      add({ id: fid, parent: n.id, kind: "code", lens: "now", title: f.path.split("/").pop(), anchor: "flow:" + fid,
        text: `${f.path} · ${f.status}${f.old ? " from " + f.old : ""} · ${f.error ? f.error : `${fns.length || "no"} function${fns.length === 1 ? "" : "s"} touched`}`,
        flowCode: f.status === "deleted" ? null : { path: f.path, ref: d.branch, name: null, from: 1, to: null, hl: null, marks: f.changed },
        _ent: { kind: "file in a PR", file: f.path, "in this PR": f.status + (f.old ? " from " + f.old : ""), "on branch": d.branch,
          note: f.error || f.note || (f.status === "deleted" ? undefined : "The code panel shows the file as the branch has it; changed lines are marked.") } });
      fns.forEach((x) => add({ id: fid + "~" + x.name + (x.dup ? "@" + x.line : ""), parent: fid, kind: "pfn", flow: true, lens: "now", title: x.name, text: word[x.status], delta: x.status,
        anchor: "flow:" + fid + "~" + x.name + (x.dup ? "@" + x.line : ""),
        lazy: x.status === "removed" ? null : { path: f.path, fn: x.dup ? null : x.name, line: x.line, name: x.name, ref: d.branch }, // a getter and its setter share a name: the line picks one
        flowCode: x.status === "removed" ? null : { path: f.path, ref: d.branch, name: x.name, from: x.start || x.line, to: x.end, hl: null, marks: f.changed },
        _ent: { kind: "function", in: f.path, "in this PR": word[x.status], "on branch": d.branch, note: x.status === "removed" ? "Main has it; this branch does not." : undefined } }));
    });
    if (d.truncated) add({ id: n.id + "~more", parent: n.id, kind: "pfn", flow: true, lens: "now", title: "More files", text: "This PR changes more Python files than are shown." });
  }
  async function toggle(id) {
    const n = X.byId[id], first = n?.lazy && !n.lazy.loaded;
    if (first) await loadInside(n);
    if (first && n.lazy.focus && !X.open.has(id)) await openFocus(n);
    if (!visKids(id).length) { draw(false); return; }
    if (X.open.has(id)) { X.open.delete(id); X.tree.nodes.forEach((n) => { if (ancestors(n.id).includes(id)) X.open.delete(n.id); }); }
    else X.open.add(id);
    const opening = X.open.has(id);
    save(); hidePop(); relayout(id, { zoomTo: opening });
  }
  async function openFocus(n) { // the first opening of a box made for one function: open that function (and its class) in the outline
    const f = X.tree.nodes.find((m) => m.outlineOf === n.id && m.lazy?.fn === n.lazy.focus); if (!f) return;
    if (!f.lazy.loaded) await loadInside(f);
    [f.id, ...ancestors(f.id)].forEach((a) => { if (a !== n.id && ancestors(n.id).indexOf(a) < 0) X.open.add(a); });
  }
  function select(id, openPanel = true) {
    X.sel = id; draw(false);
    const n = X.byId[id]; if (openPanel && n?.anchor && S.ent[n.anchor]) openDrawer(n.anchor);
    const r = X.layout?.nodes[id], dr = $("#drawer");
    if (r && openPanel && dr && !dr.classList.contains("hidden") && innerWidth > 900) { // move the box out from under the panel
      const vr = vp().getBoundingClientRect(), limit = dr.getBoundingClientRect().left - vr.left - 24;
      const right = Math.min(r.x + r.w, r.x + 420) * X.cam.k + X.cam.x;
      if (right > limit) { X.cam = { ...X.cam, x: X.cam.x - (right - limit) }; apply(true); }
    }
  }
  async function openInExplore(a) { // from the Map / a drawer: show this box in Explore, opened into its code
    const n = curView() === "explore" ? X.tree?.nodes.find((x) => x.anchor === a) : null;
    if (!n) { // from another tab: go to Explore; already there: it is not on the canvas
      if (curView() === "explore") return;
      sessionStorage.setItem("atlas.x.openanchor", a); location.hash = withScope("#/explore"); return;
    }
    ancestors(n.id).slice(1).forEach((x) => X.open.add(x)); X.sel = n.id;
    if (!isOpen(n.id)) await toggle(n.id); else relayout(n.id, { zoomTo: true });
  }
  function reveal(id) {
    if (!X.byId[id]) return;
    const n = X.byId[id]; if (n.lens === "plan") X.lens.plan = true; if (n.lens === "history") X.lens.history = true;
    ancestors(id).slice(1).forEach((a) => X.open.add(a)); save(); tools();
    X.sel = id; relayout(null, { focus: id });
  }
  function showPop(id, el, host) {
    const n = X.byId[id], b = n?.badges || {}; if (!n) return;
    const sec = (title, list, max = 4) => list && list.length ? `<div class="xps"><h5>${title}</h5>${linkList(list, max)}</div>` : "";
    const plans = (b.plan || []).map((p) => { const pl = items("plans").find((x) => "plan:" + x.id === p); const cur = (pl?.revisions || []).find((r) => r.status === "current");
      const old = (pl?.revisions || []).filter((r) => r.status === "superseded").length;
      return pl ? `<div class="xli"><a href="#" ${open(p)}>${esc(pl.title)}</a><div class="small muted">now: ${esc(cur?.title || "")}${old ? ` · ${old} earlier path${old > 1 ? "s" : ""} replaced` : ""}</div></div>` : ""; }).join("");
    const html = `<div class="xpt">${esc(n.title)}</div>${sec("⚠ Loose ends", b.loose)}${plans ? `<div class="xps"><h5>◷ Plan ahead</h5>${plans}</div>` : ""}${sec("⚖ Why it is this way", b.why, 3)}${reasonList("✖ Not pursued / held", b.dropped, 3)}
      <div class="small muted">Click the box for everything in the right panel.</div>`;
    const pop = $("#xpop"); pop.innerHTML = html; pop.classList.remove("hidden");
    const vr = (host || vp()).getBoundingClientRect(), r = el.getBoundingClientRect();
    const pw = Math.min(340, vr.width - 16); pop.style.width = pw + "px";
    let left = Math.min(Math.max(8, r.left - vr.left + r.width / 2 - pw / 2), vr.width - pw - 8);
    pop.style.left = left + "px"; pop.style.top = "0px";
    const ph = pop.offsetHeight; let top = r.top - vr.top - ph - 10; if (top < 8) top = r.bottom - vr.top + 10;
    pop.style.top = top + "px";
  }
  function reasonList(title, list, max) { // title + the one-line result that explains why it stopped
    const a = (list || []).filter((x) => S.ent[x]); if (!a.length) return "";
    return `<div class="xps"><h5>${title}</h5>${a.slice(0, max).map((x) => { const o = S.ent[x].obj || {};
      return `<div class="xli"><a href="#" ${open(x)}>${esc(S.ent[x].title)}</a><div class="small muted">${esc(String(o.result || o.why || "").slice(0, 140))}</div></div>`; }).join("")}
      ${a.length > max ? `<div class="muted small">… ${a.length - max} more in the right panel</div>` : ""}</div>`;
  }
  function stepChange(d) { // ◂ ▸: fly from one lit box to the next, and show its code in the right panel
    const ids = litList(); if (!ids.length) { reveal("pr:" + X.pr); return; }
    const from = ids.includes(X.sel) ? X.sel : X.stepId, at = from && (X.layout.nodes[from] ? from : rep(from)); // the box in hand, or what it is folded into
    let i = ids.indexOf(at);
    if (i >= 0) i = (((i + d) % ids.length) + ids.length) % ids.length;
    else if (at && X.layout.nodes[at]) { // not lit itself: the next lit box after it (or before it), by position
      const r = X.layout.nodes[at], before = ids.filter((id) => X.layout.nodes[id].x < r.x || (X.layout.nodes[id].x === r.x && X.layout.nodes[id].y <= r.y)).length;
      i = d > 0 ? before % ids.length : (before - 1 + ids.length) % ids.length;
    } else i = d > 0 ? 0 : ids.length - 1;
    const id = (X.stepId = ids[i]); flyToNode(id); select(id);
  }
  function hidePop() { clearTimeout(X.popT); $("#xpop")?.classList.add("hidden"); }
  function edgeEntity(id) {
    const g = X.edges.find((e) => e.id === id); if (!g) return null;
    const a = "edge:" + id;
    addEnt(a, "link", { what_moves: g.label, links: g.list.length, _from: anchorOf(g.from), _to: anchorOf(g.to), _fromT: X.byId[g.from]?.title, _toT: X.byId[g.to]?.title, _list: g.list }, `${X.byId[g.from]?.title} → ${X.byId[g.to]?.title}`, null);
    return a;
  }
  function tools() {
    const t = $("#xtools"); if (!t) return;
    const b = X.pr && (S.data?.branches?.items || []).find((x) => x.name === X.pr), exit = `<a href="${withScope("#/explore")}">exit review</a>`;
    const err = X.byId["pr:" + X.pr]?.lazy?.error, mine = X.prData && X.prBranch === X.pr; // another PR's counts never show while this one loads
    const hits = mine ? X.prHits.length : 0, what = err ? `could not read the branch: ${esc(err)}` : !mine ? "reading the branch…"
      : `${hits ? `${hits} box${hits === 1 ? "" : "es"} on the canvas` : "nothing on the canvas"}${X.prOnly ? ` · ${X.prOnly} file${X.prOnly === 1 ? "" : "s"} only in the PR's box` : ""}${X.prData.truncated ? " · more files than were read: some boxes may not be lit" : ""}`;
    const rv = !X.pr ? "" : !b ? `<span class="xpr">⑂ No branch named ${esc(X.pr)} in this level's branch snapshot · ${exit}</span><span class="sep"></span>`
      : `<span class="xpr" title="${esc(b.pr?.title || X.pr)}">⑂ Reviewing ${b.pr ? `PR #${b.pr.number}` : esc(X.pr)} · ${what}</span>
        <button class="btn" data-xtool="prev" title="previous change">◂</button><button class="btn" data-xtool="next" title="next change (N)">▸</button>
        <button class="btn" data-xtool="prbox" title="the PR's own box: every Python file it changes">⑂ Files</button>
        <button class="btn ${X.dim ? "on" : ""}" data-xtool="dim" title="step the rest of the canvas back">◐ Dim the rest</button><span class="xpr">${exit}</span><span class="sep"></span>`;
    t.innerHTML = rv + `<button class="btn ${X.lens.plan ? "on" : ""}" data-xlens="plan" title="show planned work and plan revisions">◷ Plan ahead</button>
      <button class="btn ${X.lens.history ? "on" : ""}" data-xlens="history" title="show abandoned, retired and superseded lines">✖ Not pursued</button>
      <span class="sep"></span><button class="btn" data-xtool="fit" title="fit (F)">⤢ Fit</button><button class="btn" data-xtool="close" title="close every box">⤡ Close all</button>
      <span class="muted small xhint">double-click a box to open it · click for details</span>`;
  }

  // ------------------------------------------------------------------ view
  async function loadElk() {
    if (X.elk) return;
    if (!window.ELK) await new Promise((ok, bad) => { const s = document.createElement("script"); s.src = "vendor/elk.bundled.js"; s.onload = ok; s.onerror = bad; document.head.appendChild(s); });
    X.elk = new window.ELK();
  }
  async function loadTree(restore = true) {
    const my = (X.treeSeq = (X.treeSeq || 0) + 1), prs = S.data?.branches?.items || []; // a newer load (whole ⇄ PR) wins
    const prBox = (b, parent) => ({ id: "pr:" + b.name, parent, kind: "branch", dashed: true, lens: "now", anchor: "branch:" + b.name, lazy: { pr: b.name },
      title: b.pr ? `PR #${b.pr.number} ${b.pr.title}` : b.name, text: `${b.name} · ${b.files_changed ?? "?"} files, +${b.insertions ?? "?"} −${b.deletions ?? "?"}${b.pr?.draft ? " · draft" : ""}` });
    X.prEnts.forEach((a) => { if (S.ent[a]) delete S.ent[a].flowCode; }); // the last review's branch code, off the map's own boxes
    Object.assign(X, { prData: null, prHits: [], prEnts: [], prOnly: 0, prBranch: null, lv: null, stepId: null });
    const t = await (await fetch("/api/tree")).json();
    if (my !== X.treeSeq) return; // the view moved on while this loaded
    const open = prs.filter((b) => b.pr?.state === "open" || b.name === X.pr); // code not on main yet: dashed, like everything not live on this canvas
    if (open.length) t.nodes.push({ id: "prs", parent: null, kind: "group", lens: "now", title: "Open pull requests", sub: "code not on main yet · open one to read the functions it changes" },
      ...open.map((b) => prBox(b, "prs")));
    X.tree = t; X.byId = {}; X.kids = {};
    t.nodes.forEach((n) => { X.byId[n.id] = n; (X.kids[n.parent] ||= []).push(n); });
    X.kids[undefined] = X.kids[null];
    registerTree();
    t.nodes.forEach((n) => { // a box whose code is Python or Java opens into it: the file's functions, with its own function
      // (`fn`) open among them so the call arrows between functions show; with no fn, the function at the line, or none
      if (n.lazy || (X.kids[n.id] || []).length || !n.anchor || !S.ent[n.anchor]) return;
      const c = codeLinks(n.anchor)[0], fn = S.ent[n.anchor].obj?.fn || null;
      if (c && /\.(py|java)$/.test(c.path)) n.lazy = fn ? { path: c.path, fn: null, line: null, focus: fn } : { path: c.path, fn: null, line: c.line || null };
    });
    const box = X.pr && X.byId["pr:" + X.pr];
    if (box) { // review mode: read the PR, light the canvas boxes it changes; a first visit opens the way to them
      await loadInside(box); if (my !== X.treeSeq) return;
      markPr(box);
      if (X.prFresh) { X.prFresh = false; ["prs", box.id, ...X.prHits.flatMap((id) => ancestors(id).slice(1))].forEach((id) => X.open.add(id)); save(); }
    }
    if (!restore) return; // the Map only wants the badges, not the boxes the reviewer left open
    // parents first: a box inside a function exists only once that function has loaded (ids nest with "~")
    for (const id of [...X.open].sort((a, b) => a.split("~").length - b.split("~").length)) {
      if (my !== X.treeSeq) return;
      const n = X.byId[id]; if (!n) X.open.delete(id); else if (n.lazy) await loadInside(n);
    }
    if (!X.pr && X.firstVisit && !X.open.size) { const first = t.nodes.find((n) => !n.parent); if (first) X.open.add(first.id); X.firstVisit = false; } // start with the first group open
  }
  VIEWS_FN.explore = async (param) => {
    const pr = new URLSearchParams(hashParts().query).get("pr") || null;
    if (pr !== X.pr) { X.pr = pr; X.open = loadOpen(); X.prFresh = !!pr && localStorage.getItem(okey()) === null; X.sel = null; X.layout = null; }
    $("#main").innerHTML = `<div id="xvp"><div id="xworld"><svg id="xedges"></svg><div id="xnodes"></div><div id="xlabels"></div></div>
      <div id="xtools"></div><div id="xpop" class="hidden"></div><div id="xload" class="muted">Laying out…</div></div>`;
    tools();
    const gen = X.viewGen; // bumped by exploreCleanup when the view is left or re-entered (whole canvas ⇄ a PR)
    try { await Promise.all([loadElk(), loadTree()]); } catch (err) { if (gen === X.viewGen) $("#xload").textContent = "Could not load the explore graph: " + err; return; }
    if (gen !== X.viewGen || curView() !== "explore") return; // a newer run owns the page: wiring here too would double every listener
    $("#xload")?.remove(); tools();
    wire();
    const want = sessionStorage.getItem("atlas.x.openanchor"); sessionStorage.removeItem("atlas.x.openanchor");
    const target = param && X.byId[param] ? param : null;
    if (want && X.tree.nodes.some((n) => n.anchor === want)) openInExplore(want);
    else if (target) reveal(target); else relayout(null, X.prData ? { fitLit: true } : { fit: true });
  };

  function wire() {
    const v = vp(); const ptrs = new Map(); let drag = null, moved = false, pinch = null;
    const on = (el, ev, fn, opt) => { el.addEventListener(ev, fn, opt); X.listeners.push(() => el.removeEventListener(ev, fn, opt)); };
    on(v, "wheel", (e) => {
      e.preventDefault(); const r = v.getBoundingClientRect(), mx = e.clientX - r.left, my = e.clientY - r.top;
      const f = Math.exp(-e.deltaY * (e.ctrlKey ? 0.01 : 0.0016)), k = Math.min(3, Math.max(0.05, X.cam.k * f));
      X.cam = { k, x: mx - ((mx - X.cam.x) * k) / X.cam.k, y: my - ((my - X.cam.y) * k) / X.cam.k }; apply(false); hidePop();
    }, { passive: false });
    on(v, "pointerdown", (e) => {
      if (e.target.closest("#xtools,#xpop,button,a,.xl,[data-pop],[data-code],[data-xopen],[data-flow]")) return;
      ptrs.set(e.pointerId, { x: e.clientX, y: e.clientY }); moved = false;
      if (ptrs.size === 1) drag = { x: e.clientX, y: e.clientY, cx: X.cam.x, cy: X.cam.y };
      if (ptrs.size === 2) { const [a, b] = [...ptrs.values()]; pinch = { d: Math.hypot(a.x - b.x, a.y - b.y), k: X.cam.k, mx: (a.x + b.x) / 2, my: (a.y + b.y) / 2, cx: X.cam.x, cy: X.cam.y }; drag = null; }
    });
    on(window, "pointermove", (e) => {
      if (!ptrs.has(e.pointerId)) return; ptrs.set(e.pointerId, { x: e.clientX, y: e.clientY });
      if (pinch && ptrs.size === 2) {
        const [a, b] = [...ptrs.values()], r = v.getBoundingClientRect(), d = Math.hypot(a.x - b.x, a.y - b.y);
        const k = Math.min(3, Math.max(0.05, (pinch.k * d) / pinch.d)), mx = pinch.mx - r.left, my = pinch.my - r.top;
        X.cam = { k, x: mx - ((mx - pinch.cx) * k) / pinch.k, y: my - ((my - pinch.cy) * k) / pinch.k }; moved = true; apply(false); return;
      }
      if (drag) { const dx = e.clientX - drag.x, dy = e.clientY - drag.y; if (Math.abs(dx) + Math.abs(dy) > 4) moved = true; if (moved) { X.cam = { ...X.cam, x: drag.cx + dx, y: drag.cy + dy }; apply(false); hidePop(); } }
    });
    const up = (e) => { ptrs.delete(e.pointerId); if (ptrs.size < 2) pinch = null; if (!ptrs.size) drag = null; };
    on(window, "pointerup", up); on(window, "pointercancel", up);
    on(v, "click", (e) => { if (moved) { e.stopPropagation(); e.preventDefault(); moved = false; } }, true);
    on(v, "click", (e) => {
      const lens = e.target.closest("[data-xlens]"); if (lens) { X.lens[lens.dataset.xlens] = !X.lens[lens.dataset.xlens]; save(); tools(); relayout(X.sel); return; }
      const tool = e.target.closest("[data-xtool]");
      if (tool) {
        const w = tool.dataset.xtool;
        if (w === "fit") fit(true, 0.5);
        else if (w === "next" || w === "prev") stepChange(w === "next" ? 1 : -1);
        else if (w === "prbox") reveal("pr:" + X.pr);
        else if (w === "dim") { X.dim = !X.dim; tools(); draw(false); }
        else { X.open.clear(); save(); X.sel = null; relayout(null, { fit: true }); }
        return;
      }
      const tg = e.target.closest("[data-xtog]"); if (tg) { e.stopPropagation(); toggle(tg.dataset.xtog); return; }
      const pp = e.target.closest("[data-pop]"); if (pp) { e.stopPropagation(); showPop(pp.dataset.pop, pp.closest(".xn")); return; }
      const jm = e.target.closest("[data-xjump]"); if (jm) { e.stopPropagation(); reveal(jm.dataset.xjump); return; }
      const xf = e.target.closest("#xlabels [data-xfocus]"); if (xf) { e.stopPropagation(); reveal(xf.dataset.xfocus); return; }
      const ed = e.target.closest("[data-xedge]"); if (ed) { const a = edgeEntity(ed.dataset.xedge); if (a) openDrawer(a); return; }
      if (e.target.closest("#xpop,[data-code],[data-xopen],[data-flow]")) return; // </> is handled by app.js (opens the code in the drawer)
      const nd = e.target.closest(".xn");
      if (nd) { const id = nd.dataset.id; const opened = isOpen(id); if (!opened || e.target.closest(".xh")) select(id); }
      else { hidePop(); if (X.sel) { X.sel = null; draw(false); } }
    });
    on(v, "dblclick", (e) => {
      const nd = e.target.closest(".xn"); if (!nd || e.target.closest("button,a,.xb,[data-code],[data-xopen],[data-flow]")) return;
      const id = nd.dataset.id; if (isOpen(id) && !e.target.closest(".xh")) return; e.preventDefault(); toggle(id);
    });
    on(v, "mouseover", (e) => {
      const nd = e.target.closest(".xn"); if (!nd || e.pointerType === "touch") return;
      if (e.target.closest("#xpop")) { clearTimeout(X.popT); return; }
      const n = X.byId[nd.dataset.id]; const b = n?.badges || {};
      if (!((b.loose || []).length + (b.plan || []).length + (b.why || []).length + (b.dropped || []).length)) return;
      if (isOpen(n.id) && !e.target.closest(".xh")) return;
      clearTimeout(X.popT); X.popT = setTimeout(() => showPop(n.id, nd), 380);
    });
    on(v, "mouseout", (e) => { if (!e.relatedTarget || !e.relatedTarget.closest?.("#xpop,.xn")) { clearTimeout(X.popT); X.popT = setTimeout(hidePop, 350); } });
    on($("#xpop"), "mouseenter", () => clearTimeout(X.popT));
    on(window, "keydown", (e) => {
      if (/INPUT|TEXTAREA|SELECT/.test(document.activeElement.tagName)) return;
      if (e.key === "f" || e.key === "F") fit(true, 0.5);
      if (e.key === "Escape") { hidePop(); X.sel = null; draw(false); }
      if (e.key === "Enter" && X.sel) toggle(X.sel);
      if ((e.key === "n" || e.key === "N") && X.pr && !e.metaKey && !e.ctrlKey && !e.altKey) stepChange(e.shiftKey ? -1 : 1);
    });
  }
  window.exploreCleanup = () => { X.prEnts.forEach((a) => { if (S.ent[a]) delete S.ent[a].flowCode; }); // loadTree puts them back on return
 X.listeners.forEach((f) => f()); X.listeners = []; X.seq++; X.viewGen = (X.viewGen || 0) + 1; hidePop(); };
  document.addEventListener("click", (e) => {
    const f = e.target.closest("#drawer [data-xfocus]"); if (!f) return; e.preventDefault();
    if (curView() === "explore" && X.tree) reveal(f.dataset.xfocus); else location.hash = withScope("#/explore/" + encodeURIComponent(f.dataset.xfocus));
  });
  window.atlasExplore = X; // for tests / console
  // shared with the Map: the same badges and pop-up on the same boxes (map boxes are tree nodes with the same ids)
  async function ensureTree() { // the Map's badges need the whole canvas, never a PR's own view
    if (X.pr) { X.pr = null; X.open = loadOpen(); X.tree = null; X.sel = null; X.layout = null; }
    if (!X.tree) await loadTree(false);
    return X.tree;
  }
  window.atlasX = { ensureTree, badgeHtml: (id) => (X.byId[id] ? badgeHtml(X.byId[id]) : ""), hasBadges: (id) => { const b = X.byId[id]?.badges || {}; return !!((b.why || []).length + (b.dropped || []).length + (b.plan || []).length + (b.loose || []).length); },
    showPop, hidePop, byId: (id) => X.byId[id], openInExplore };
})();
