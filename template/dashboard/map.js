/* Project Atlas — Map: a zoomable canvas of frames (overview → areas → opened-up drill-downs).
   Content: dashboard/data/map_*.json (SCHEMA.md "map_*.json"). Layout is automatic from lanes / col / row.
   HTML boxes + an SVG edge layer inside one transformed "world" div; semantic zoom, guided tours, minimap. */
"use strict";
(() => {
  const NW = 224, NH = 128, COL = 380, ROW = 200, LP_X = 34, LANE_TOP = 54, LANE_GAP = 26, PAD = 48, GAP = 280;
  const AREA_ORDER_ = () => S.cfg?.map?.area_order || []; // atlas.config.json → map.area_order / map.bands
  const TYPE_LABEL = { code: "Code that runs", artifact: "A file a step writes", store: "Data at rest", model: "A model", gate: "A check or gate",
    person: "A person who decides", external: "Outside this repo", ui: "A screen" };
  const M = { cam: { x: 0, y: 0, k: 0.3 }, frames: [], byId: {}, tour: null, anim: null, listeners: [] };
  const frames = () => (S.data?.map?.frames || []);
  const codeToLoose = () => Object.fromEntries(items("loose_ends").filter((x) => x.code).map((x) => [x.code, x]));

  // ------------------------------------------------------------------ registration (entities + nav)
  VIEWS.splice(1, 0, ["map", "▦", "Map"]);
  (window.atlasHooks ||= []).push(() => {
    const byCode = codeToLoose();
    frames().forEach((fr) => {
      addEnt("frame:" + fr.id, "map frame", { level: fr.level, area: fr.area, story: fr.story, refs: fr.refs, _from: fr._from, _from_title: fr._from_title }, fr.title, null);
      (fr.lanes || []).forEach((ln) => (ln.nodes || []).forEach((n) => {
        const a = `map:${fr.id}/${n.id}`;
        addEnt(a, "map box", { kind: TYPE_LABEL[n.type] || n.type, text: n.text, frame: fr.title, lane: ln.title, step: n.step, bind: n.bind,
          opens: n.opens, loose: n.loose, refs: n.refs, code: n.code, fn: n.fn, _frame: fr.id, _node: n.id, _from: fr._from, _from_title: fr._from_title }, n.title, n.status || (n.dashed ? "planned" : null));
        if (n.bind && S.ent[n.bind]) relate(a, n.bind, "is");
        (n.loose || []).forEach((c) => byCode[c] && relate(a, "loose:" + byCode[c].id, "loose end"));
      }));
    });
  });
  window.drawerSpecial = (e) => {
    if (e.type === "map box") {
      const o = e.obj, b = o.bind && S.ent[o.bind];
      return `<p style="color:var(--fg2)">${md(o.text || "")}</p>
        <div class="section"><a href="#/map/${esc(o._frame)}" data-mapfocus="${esc(o._frame)}|${esc(o._node)}">Show on the map →</a>
        ${o.opens ? ` · <a href="#/map/${esc(o.opens)}">open “${esc(S.ent["frame:" + o.opens]?.title || o.opens)}” ⤵</a>` : ""}</div>
        ${b ? `<div class="card" style="margin:8px 0"><div class="muted small">${esc(b.type)}</div><a href="#" data-open="${esc(o.bind)}"><b>${esc(b.title)}</b></a> ${pill(b.status)} ${liveText(o.bind)}</div>` : ""}`;
    }
    if (e.type === "map arrow") {
      const o = e.obj, fr = M.byId[o._frame] || {}, nodes = (fr.lanes || []).flatMap((l) => l.nodes || []), nd = (id) => nodes.find((n) => n.id === id) || {};
      const stepOf = (id) => (fr.steps || []).find((s) => s.node === id);
      const sA = stepOf(o._from), sB = stepOf(o._to);
      const STYLE = { solid: "the normal path", dashed: "by hand / planned / not connected yet", fallback: "taken only when the step before fails", fail: "the error path" };
      return `<div class="xlinkbox"><a href="#" ${open(`map:${o._frame}/${o._from}`)}>${esc(nd(o._from).title || o._from)}</a> <b>→</b> <a href="#" ${open(`map:${o._frame}/${o._to}`)}>${esc(nd(o._to).title || o._to)}</a></div>
        <div class="card xlinkcard"><div><b>${esc(o.label || "(unlabelled)")}</b> <span class="muted small">${esc(STYLE[o.style || "solid"] || o.style)}</span></div>
        ${o.detail ? `<div class="small" style="color:var(--fg2)">${md(o.detail)}</div>` : ""}</div>
        ${sA ? `<div class="section"><h4>Step ${sA.n} · ${esc(nd(o._from).title || "")}</h4><p class="small">${md(sA.text)}</p></div>` : ""}
        ${sB ? `<div class="section"><h4>Step ${sB.n} · ${esc(nd(o._to).title || "")}</h4><p class="small">${md(sB.text)}</p></div>` : ""}
        <div class="small muted">${md(nd(o._from).text || "")}</div><div class="small muted" style="margin-top:4px">${md(nd(o._to).text || "")}</div>
        <div class="section"><a href="#/explore/${encodeURIComponent(`map:${o._frame}/${o._from}`)}" data-xfocus="map:${esc(o._frame)}/${esc(o._from)}">Show in Explore ◎</a></div>`;
    }
    if (e.type === "map frame") return `<div class="section"><a href="#/map/${esc(e.anchor.slice(6))}">Open this frame on the map →</a></div>`;
    return "";
  };

  // ------------------------------------------------------------------------------------ helpers
  function liveText(anchor) {
    const e = anchor && S.ent[anchor]; if (!e) return "";
    const o = e.obj || {};
    if (e.type === "model") { const m = asList(o.metrics)[0]; return m ? `<span class="mn-metric">${esc(m.name)}: <b>${esc(m.value)}</b></span>` : ""; }
    if (e.type === "dataset") return o.count ? `<span class="mn-metric">${esc(String(o.count).slice(0, 40))}</span>` : "";
    if (e.type === "labeling") { const t = (o.sections || []).reduce((a, s) => a + (+s.total || 0), 0), d = (o.sections || []).reduce((a, s) => a + (+s.done || 0), 0); return t ? `<span class="mn-metric">${d}/${t}</span>` : ""; }
    return "";
  }
  const lvlName = (l) => ["Overview", "Area", "Opened up"][l] || "Frame";
  function layout(fr) {
    let y = 0, maxCol = 0; const lanes = [], pos = {};
    (fr.lanes || []).forEach((ln) => {
      let maxRow = 0;
      (ln.nodes || []).forEach((n) => { maxRow = Math.max(maxRow, n.row || 0); maxCol = Math.max(maxCol, n.col || 0); });
      const h = LANE_TOP + maxRow * ROW + NH + 40;
      lanes.push({ y, h, title: ln.title, id: ln.id });
      (ln.nodes || []).forEach((n) => (pos[n.id] = { x: LP_X + (n.col || 0) * COL, y: y + LANE_TOP + (n.row || 0) * ROW, w: NW, h: NH, n }));
      y += h + LANE_GAP;
    });
    return { w: Math.max(1900, LP_X * 2 + maxCol * COL + NW), lanesH: Math.max(0, y - LANE_GAP), lanes, pos };
  }
  function route(A, B) {
    // orthogonal path as a list of points; label placement searches its segments for free space
    const acx = A.x + A.w / 2, acy = A.y + A.h / 2, bcx = B.x + B.w / 2, bcy = B.y + B.h / 2;
    let pts;
    if (B.x >= A.x + A.w - 1) { const sx = A.x + A.w, ex = B.x, mx = sx + Math.min(78, (ex - sx) / 2); pts = Math.abs(acy - bcy) < 2 ? [[sx, acy], [ex, acy]] : [[sx, acy], [mx, acy], [mx, bcy], [ex, bcy]]; }
    else if (B.x + B.w <= A.x + 1) {
      if (Math.abs(acy - bcy) < 2) { const yy = Math.max(A.y + A.h, B.y + B.h) + 18; pts = [[acx, A.y + A.h], [acx, yy], [bcx, yy], [bcx, B.y + B.h]]; }
      else { const sx = A.x, ex = B.x + B.w, mx = sx - Math.min(78, (sx - ex) / 2); pts = [[sx, acy], [mx, acy], [mx, bcy], [ex, bcy]]; }
    } else if (B.y > A.y) { const sy = A.y + A.h, ey = B.y, my = sy + (ey - sy) / 2; pts = [[acx, sy], [acx, my], [bcx, my], [bcx, ey]]; }
    else { const sy = A.y, ey = B.y + B.h, my = ey + (sy - ey) / 2; pts = [[acx, sy], [acx, my], [bcx, my], [bcx, ey]]; }
    pts = pts.filter((p, i) => i === 0 || p[0] !== pts[i - 1][0] || p[1] !== pts[i - 1][1]);
    return { d: "M" + pts.map((p) => p.join(",")).join(" L"), pts };
  }
  function placeLabels(edges, L) {
    // greedy: for each labelled edge try segments (longest first) at several positions; avoid boxes (+ loose pills) and placed labels
    const boxes = Object.values(L.pos).map((p) => ({ x: p.x - 6, y: p.y - 6, w: p.w + 12, h: p.h + 12 + ((p.n.loose || []).length ? 26 * p.n.loose.length : 0) }));
    const placed = [], hit = (r, q) => r.x < q.x + q.w && r.x + r.w > q.x && r.y < q.y + q.h && r.y + r.h > q.y;
    edges.forEach((it) => {
      if (!it.e.label) return;
      const tw = it.e.label.length * 7.4, w = Math.min(146, tw + 16), h = tw > 130 ? (tw > 260 ? 62 : 44) : 24, pts = it.r.pts;
      const segs = pts.slice(1).map((p, i) => ({ a: pts[i], b: p, len: Math.hypot(p[0] - pts[i][0], p[1] - pts[i][1]) })).sort((s1, s2) => s2.len - s1.len);
      let best = null;
      for (const sg of segs) {
        for (const t of [0.5, 0.35, 0.65, 0.2, 0.8, 0.1, 0.9]) {
          const cx = sg.a[0] + (sg.b[0] - sg.a[0]) * t, cy = sg.a[1] + (sg.b[1] - sg.a[1]) * t, r = { x: cx - w / 2, y: cy - h / 2, w, h };
          if (!boxes.some((b) => hit(r, b)) && !placed.some((q) => hit(r, q))) { best = { cx, cy, r }; break; }
        }
        if (best) break;
      }
      if (!best) { const sg = segs[0], cx = (sg.a[0] + sg.b[0]) / 2, cy = (sg.a[1] + sg.b[1]) / 2; best = { cx, cy, r: { x: cx - w / 2, y: cy - h / 2, w, h }, crowded: true }; }
      placed.push(best.r); it.lx = best.cx; it.ly = best.cy; it.crowded = !!best.crowded;
    });
  }

  // -------------------------------------------------------------------------------------- render
  function nodeHtml(fid, n, p, byCode) {
    const a = `map:${fid}/${n.id}`, b = n.bind && S.ent[n.bind];
    const loose = (n.loose || []).map((c) => { const it = byCode[c]; return `<span class="lpill" ${it ? open("loose:" + it.id) : ""} title="${esc(it?.title || c)}">${esc(c)}${it ? "  " + esc(it.title.slice(0, 34)) + (it.title.length > 34 ? "…" : "") : ""}</span>`; }).join("");
    return `<div class="mn t-${esc(n.type || "code")} ${n.dashed ? "dashed" : ""}" id="mn-${esc(fid)}-${esc(n.id)}" style="left:${p.x}px;top:${p.y}px;width:${p.w}px;height:${p.h}px" ${open(a)}>
      ${n.step ? `<span class="mn-step">${n.step}</span>` : ""}${codeBtn(a, "mn-code")}${fnBtn(a, "mn-code flowbtn")}
      ${n.opens ? `<span class="mn-open" data-fly="${esc(n.opens)}" title="Open: ${esc(S.ent["frame:" + n.opens]?.title || n.opens)}">⤵</span>` : ""}
      <div class="mn-t">${esc(n.title)}</div><div class="mn-x">${md(n.text || "")}</div>
      <div class="mn-foot">${n.status ? `<span class="spill sp-${esc(n.status)}">${esc(n.status.toUpperCase())}</span>` : ""}${b && b.status && !n.status ? `<span class="spill sp-${esc(norm(b.status))}">${esc(String(b.status).toUpperCase())}</span>` : ""}${liveText(n.bind)}${cnt(a)}${window.atlasNodeExtra ? window.atlasNodeExtra(fid, n) : ""}</div>
      ${loose ? `<div class="mn-loose">${loose}</div>` : ""}
    </div>`;
  }
  function frameHtml(fr, L, byCode) {
    const st = (fr.steps || []).length, kids = frames().filter((f) => f.parent === fr.id);
    const edges = (fr.edges || []).map((e) => {
      const A = L.pos[e.from], B = L.pos[e.to]; if (!A || !B) return null;
      return { e, r: route(A, B) };
    }).filter(Boolean);
    placeLabels(edges, L);
    return `<div class="mf lvl${fr.level || 0}" id="mf-${esc(fr.id)}" style="width:${L.w + PAD * 2}px">
      <div class="mf-head">
        <div class="mf-kicker">${esc(lvlName(fr.level))} · ${esc(fr.area || "")} ${fromPill(fr)} ${cnt("frame:" + fr.id)}</div>
        <h1>${esc(fr.title)}</h1><p>${md(fr.story || "")}</p>
        <div class="mf-actions">${st ? `<button class="btn primary" data-tour="${esc(fr.id)}">▶ Walk through · ${st} steps</button>` : ""}
          ${fr.parent && M.byId[fr.parent] ? `<button class="btn" data-fly="${esc(fr.parent)}">↑ ${esc(M.byId[fr.parent].title)}</button>` : ""}
          ${kids.map((k) => `<button class="btn" data-fly="${esc(k.id)}">⤵ ${esc(k.title)}</button>`).join("")}
          <button class="btn" ${open("frame:" + fr.id)}>💬 comment on this frame</button></div>
      </div>
      <div class="mf-lanes" style="height:${L.lanesH}px">
        ${L.lanes.map((ln) => `<div class="mlane" style="top:${ln.y}px;height:${ln.h}px"><div class="mlane-t">${esc(ln.title || "")}</div></div>`).join("")}
        <svg class="medges" width="${L.w}" height="${L.lanesH}"><defs>
          <marker id="ah-${esc(fr.id)}" viewBox="0 0 10 10" refX="9" refY="5" markerWidth="7" markerHeight="7" orient="auto-start-reverse"><path d="M0,0 L10,5 L0,10 z" fill="#9aa7b5"/></marker>
          <marker id="ahr-${esc(fr.id)}" viewBox="0 0 10 10" refX="9" refY="5" markerWidth="7" markerHeight="7" orient="auto-start-reverse"><path d="M0,0 L10,5 L0,10 z" fill="#f85149"/></marker>
          <marker id="aha-${esc(fr.id)}" viewBox="0 0 10 10" refX="9" refY="5" markerWidth="7" markerHeight="7" orient="auto-start-reverse"><path d="M0,0 L10,5 L0,10 z" fill="#d29922"/></marker></defs>
          ${edges.map(({ e, r }) => `<path class="me me-${esc(e.style || "solid")}" data-from="${esc(e.from)}" data-to="${esc(e.to)}" d="${r.d}" marker-end="url(#${e.style === "fail" ? "ahr" : e.style === "fallback" ? "aha" : "ah"}-${esc(fr.id)})"/>`).join("")}
        </svg>
        ${Object.values(L.pos).map((p) => nodeHtml(fr.id, p.n, p, byCode)).join("")}
        ${edges.filter((it) => it.e.label).map((it) => `<div class="mel mel-${esc(it.e.style || "solid")}${it.crowded ? " crowded" : ""}" data-from="${esc(it.e.from)}" data-to="${esc(it.e.to)}" data-medge="${esc(fr.id)}|${fr.edges.indexOf(it.e)}" style="left:${it.lx}px;top:${it.ly}px" title="click for details">${esc(it.e.label)}</div>`).join("")}
      </div>
      ${(fr.callouts || []).length ? `<div class="mf-callouts">${fr.callouts.map((c) => `<div class="mco mco-${esc(c.kind || "note")}"><h3>${esc(c.title || "")}</h3>${(c.lines || []).map((l) => `<p>${md(l)}</p>`).join("")}</div>`).join("")}</div>` : ""}
    </div>`;
  }
  const BANDS_ = () => S.cfg?.map?.bands || [];
  function placeFrames(world) {
    // overview on top; then one band per group: area frames in a row, their drill-downs stacked underneath
    const all = frames(), size = (f) => { const el = document.getElementById("mf-" + f.id); return { w: el.offsetWidth, h: el.offsetHeight }; };
    const set = (f, x, y) => { const s = size(f); Object.assign(f, { _x: x, _y: y, _w: s.w, _h: s.h }); };
    const l1 = all.filter((f) => f.level === 1), known = new Set(BANDS_().flatMap((b) => b.ids));
    const bands = BANDS_().map((b) => ({ ...b, frames: b.ids.map((id) => M.byId[id]).filter(Boolean) }));
    const extra = l1.filter((f) => !known.has(f.id)); if (extra.length) bands.push({ title: bands.length ? "OTHER AREAS" : "AREAS", frames: extra });
    const kids = (f) => all.filter((k) => (k.level || 0) >= 2 && k.parent === f.id);
    let y = 0; const row0 = all.filter((f) => (f.level || 0) === 0); let x0 = 0, h0 = 0;
    row0.forEach((f) => { set(f, x0, 0); x0 += f._w + GAP; h0 = Math.max(h0, f._h); });
    y = h0 + GAP * 2; M.bandLabels = [];
    let maxW = x0 - GAP;
    bands.forEach((b) => {
      if (!b.frames.length) return;
      M.bandLabels.push({ title: b.title, x: 0, y });
      y += 260; let x = 0, bottom = y;
      b.frames.forEach((f) => {
        set(f, x, y); let cy = y + f._h + GAP;
        kids(f).forEach((k) => { set(k, x, cy); cy += k._h + GAP; });
        const colW = Math.max(f._w, ...kids(f).map((k) => k._w)); x += colW + GAP; bottom = Math.max(bottom, cy);
      });
      maxW = Math.max(maxW, x - GAP); y = bottom + GAP;
    });
    let ox = maxW + GAP; // orphan drill-downs (parent missing)
    all.filter((f) => (f.level || 0) >= 2 && !M.byId[f.parent]).forEach((f) => { set(f, ox, h0 + GAP * 2); ox += f._w + GAP; });
    row0.forEach((f) => (f._x += (maxW - (x0 - GAP)) / 2));
    all.forEach((f) => { const el = document.getElementById("mf-" + f.id); el.style.left = f._x + "px"; el.style.top = f._y + "px"; f._lanesTop = el.querySelector(".mf-lanes").offsetTop; });
    world.insertAdjacentHTML("beforeend", M.bandLabels.map((b) => `<div class="mband" style="left:${b.x}px;top:${b.y}px">${esc(b.title)}</div>`).join(""));
  }

  // -------------------------------------------------------------------------------------- camera
  const vp = () => $("#mapvp");
  function apply() {
    const w = $("#mapworld"); if (!w) return;
    const { x, y, k } = M.cam;
    w.style.transform = `translate(${x}px,${y}px) scale(${k})`;
    w.style.setProperty("--inv", String(Math.max(1, 0.62 / k))); // connection labels stay readable when zoomed out
    const v = vp(); v.classList.toggle("z-far", k < 0.2); v.classList.toggle("z-mid", k >= 0.2 && k < 0.42);
    // far labels
    const far = $("#mapfar");
    if (far) far.innerHTML = k < 0.2 ? frames().filter((f) => f._w * k > 46 && f._w * k < 520).map((f) => `<div class="mfar lvl${f.level || 0}" data-fly="${esc(f.id)}" style="left:${x + (f._x + f._w / 2) * k}px;top:${y + (f._y + 90) * k}px;max-width:${Math.max(60, f._w * k - 8)}px;font-size:${Math.max(10, Math.min(16, f._w * k / 12))}px">${esc(f.title)}</div>`).join("")
      + (M.bandLabels || []).map((b) => `<div class="mbandfar" style="left:${x + b.x * k}px;top:${y + b.y * k}px">${esc(b.title)}</div>`).join("") : "";
    minimap(); curBar();
  }
  function curBar() {
    const v = vp(), bar = $("#mapcur"); if (!v || !bar) return;
    const { x, y, k } = M.cam, cx = (v.clientWidth / 2 - x) / k, cy = (v.clientHeight / 2 - y) / k;
    const f = frames().find((f) => cx >= f._x && cx <= f._x + f._w && cy >= f._y && cy <= f._y + f._h);
    const id = f && f._w * k > 260 ? f.id : null; if (id === M.cur) return; M.cur = id;
    if (!f || !id) { bar.classList.add("hidden"); return; }
    const st = (f.steps || []).length, par = f.parent && M.byId[f.parent];
    bar.innerHTML = `<span class="mc-t">${esc(f.title)}</span>${st ? `<button class="btn primary small" data-tour="${esc(f.id)}">▶ Walk through · ${st}</button>` : ""}${par ? `<button class="btn small" data-fly="${esc(par.id)}" title="${esc(par.title)}">↑ up</button>` : ""}<button class="btn small" ${open("frame:" + f.id)}>💬${(S.byAnchor["frame:" + f.id] || []).length || ""}</button>`;
    bar.classList.remove("hidden"); markPanel(f.id);
  }
  function fitRect(r, pad = 60, maxK = 1.2) {
    const v = vp(); const panel = $("#mappanel"); const L = panel && !panel.classList.contains("closed") && innerWidth >= 900 ? panel.offsetWidth + 24 : 0;
    const W = v.clientWidth - L, H = v.clientHeight;
    const k = Math.min(maxK, (W - pad * 2) / r.w, (H - pad * 2) / r.h);
    return { k, x: L + W / 2 - (r.x + r.w / 2) * k, y: H / 2 - (r.y + r.h / 2) * k };
  }
  function flyTo(target, ms = 480) {
    cancelAnimationFrame(M.anim); const from = { ...M.cam }, t0 = performance.now();
    const ease = (t) => (t < 0.5 ? 4 * t * t * t : 1 - Math.pow(-2 * t + 2, 3) / 2);
    // interpolate in "zoom space" so big zoom changes feel natural
    const step = (now) => {
      const t = Math.min(1, (now - t0) / ms), e = ease(t);
      const k = Math.exp(Math.log(from.k) + (Math.log(target.k) - Math.log(from.k)) * e);
      const v = vp(); const W = v.clientWidth / 2, H = v.clientHeight / 2;
      const cxF = (W - from.x) / from.k, cyF = (H - from.y) / from.k, cxT = (W - target.x) / target.k, cyT = (H - target.y) / target.k;
      const cx = cxF + (cxT - cxF) * e, cy = cyF + (cyT - cyF) * e;
      M.cam = { k, x: W - cx * k, y: H - cy * k }; apply();
      if (t < 1) M.anim = requestAnimationFrame(step);
    };
    M.anim = requestAnimationFrame(step);
  }
  function flyFrame(id) { const f = M.byId[id]; if (!f) return; flyTo(fitRect({ x: f._x, y: f._y, w: f._w, h: f._h }, 30)); setHash("#/map/" + id); markPanel(id); }
  function fitAll() { const fs = frames(); if (!fs.length) return; const x0 = Math.min(...fs.map((f) => f._x)), y0 = Math.min(...fs.map((f) => f._y)), x1 = Math.max(...fs.map((f) => f._x + f._w)), y1 = Math.max(...fs.map((f) => f._y + f._h)); flyTo(fitRect({ x: x0, y: y0, w: x1 - x0, h: y1 - y0 }, 40)); }
  function nodeRect(fid, nid) {
    const f = M.byId[fid]; const p = f && f._layout.pos[nid]; if (!p) return null;
    return { x: f._x + PAD + p.x, y: f._y + f._lanesTop + p.y, w: p.w, h: p.h };
  }

  // ------------------------------------------------------------------------------------- minimap
  function minimap() {
    const mm = $("#mapmini"); if (!mm || !frames().length) return;
    const fs = frames(), x0 = Math.min(...fs.map((f) => f._x)), y0 = Math.min(...fs.map((f) => f._y)), x1 = Math.max(...fs.map((f) => f._x + f._w)), y1 = Math.max(...fs.map((f) => f._y + f._h));
    const s = Math.min(200 / (x1 - x0), 130 / (y1 - y0)), W = (x1 - x0) * s, H = (y1 - y0) * s; mm.style.height = H + "px"; mm.style.width = W + "px";
    const v = vp(), { x, y, k } = M.cam;
    const vx = (-x / k - x0) * s, vy = (-y / k - y0) * s, vw = (v.clientWidth / k) * s, vh = (v.clientHeight / k) * s;
    mm.innerHTML = fs.map((f) => `<i class="lvl${f.level || 0}" style="left:${(f._x - x0) * s}px;top:${(f._y - y0) * s}px;width:${f._w * s}px;height:${f._h * s}px" title="${esc(f.title)}"></i>`).join("")
      + `<b style="left:${vx}px;top:${vy}px;width:${vw}px;height:${vh}px"></b>`;
    mm.onclick = (ev) => { const r = mm.getBoundingClientRect(); const wx = (ev.clientX - r.left) / s + x0, wy = (ev.clientY - r.top) / s + y0; flyTo({ k: M.cam.k, x: v.clientWidth / 2 - wx * M.cam.k, y: v.clientHeight / 2 - wy * M.cam.k }, 300); };
  }

  // ---------------------------------------------------------------------------------------- tour
  function sortedSteps(fr) { return (fr.steps || []).slice().sort((a, b) => a.n - b.n); }
  function tour(fid, i) {
    const fr = M.byId[fid]; if (!fr) return; const st = sortedSteps(fr); if (!st.length) return;
    i = Math.max(0, Math.min(st.length - 1, i)); M.tour = { fid, i };
    const s = st[i], r = nodeRect(fid, s.node);
    document.querySelectorAll(".mf.touring").forEach((el) => el.classList.remove("touring"));
    document.querySelectorAll(".mn.hl,.me.hl,.mel.hl").forEach((el) => el.classList.remove("hl"));
    $("#mf-" + fid)?.classList.add("touring");
    const nEl = document.getElementById(`mn-${fid}-${s.node}`); nEl?.classList.add("hl");
    document.querySelectorAll(`#mf-${CSS.escape(fid)} [data-from="${CSS.escape(s.node)}"], #mf-${CSS.escape(fid)} [data-to="${CSS.escape(s.node)}"]`).forEach((el) => el.classList.add("hl"));
    if (r) { const v = vp(); const box = { x: r.x - NW * 1.4, y: r.y - NH * 1.6, w: NW * 3.8, h: NH * 4.4 }; flyTo(fitRect(box, 20, Math.min(1.25, v.clientWidth / 900))); }
    const bar = $("#maptour");
    bar.innerHTML = `<div class="tb-k">${esc(fr.title)} · step ${s.n} of ${st[st.length - 1].n}</div>
      <div class="tb-t"><b>${esc(fr.lanes.flatMap((l) => l.nodes).find((n) => n.id === s.node)?.title || "")}</b> — ${md(s.text)}</div>
      <div class="tb-b"><button class="btn" data-tourstep="-1" ${i === 0 ? "disabled" : ""}>←</button><button class="btn primary" data-tourstep="1">${i === st.length - 1 ? "Done ✓" : "Next →"}</button><button class="btn ghost" data-tourstop="1">✕</button></div>`;
    bar.classList.remove("hidden");
  }
  function stopTour() { M.tour = null; $("#maptour")?.classList.add("hidden"); document.querySelectorAll(".mf.touring").forEach((el) => el.classList.remove("touring")); document.querySelectorAll(".hl").forEach((el) => el.classList.remove("hl")); }

  // --------------------------------------------------------------------------------------- panel
  function panelHtml() {
    const all = frames(), l0 = all.filter((f) => (f.level || 0) === 0), l1 = all.filter((f) => f.level === 1), byCode = codeToLoose();
    const looseN = (f) => new Set((f.lanes || []).flatMap((l) => l.nodes || []).flatMap((n) => n.loose || []).filter((c) => byCode[c])).size;
    const li = (f, kid) => `<a class="${kid ? "kid" : ""}" data-fly="${esc(f.id)}" id="mp-${esc(f.id)}">${esc(f.title)}<span>${(f.steps || []).length ? "▶" + f.steps.length : ""}${looseN(f) ? ` <em>${looseN(f)}</em>` : ""}</span></a>`;
    const sorted = l1.slice().sort((a, b) => ((AREA_ORDER_().indexOf(a.id) + 1 || 99) - (AREA_ORDER_().indexOf(b.id) + 1 || 99)));
    return `<div class="mp-h">Frames <button class="btn ghost small" id="mp-x" title="hide">⟨</button></div>
      ${l0.map((f) => li(f)).join("")}<div class="mp-s">Areas</div>
      ${sorted.map((f) => li(f) + all.filter((k) => k.parent === f.id && k.level >= 2).map((k) => li(k, true)).join("")).join("")}
      ${all.filter((f) => f.level >= 2 && !M.byId[f.parent]).map((f) => li(f, true)).join("")}
      <div class="mp-s">Legend</div><div class="mp-legend">${Object.entries(TYPE_LABEL).map(([t, l]) => `<div><i class="t-${t}"></i>${l}</div>`).join("")}
        <div><i class="dashed t-code"></i>Dashed: not deployed / manual</div><div><span class="lpill">AMT-3</span> loose end (click)</div><div><span class="mn-step" style="position:static;display:inline-grid">1</span> step order</div><div>⤵ opens a deeper frame</div></div>
      <div class="mp-s">Keys</div><div class="muted small">drag to pan · wheel / pinch to zoom · double-click a frame to fit · F fit all · ←/→ during a walk-through</div>`;
  }
  function markPanel(id) { document.querySelectorAll("#mappanel a.on").forEach((a) => a.classList.remove("on")); document.getElementById("mp-" + id)?.classList.add("on"); }

  // ------------------------------------------------------------------------------------------ view
  VIEWS_FN.map = (param) => {
    const fs = frames(); M.byId = Object.fromEntries(fs.map((f) => [f.id, f]));
    if (!fs.length) { $("#main").innerHTML = head("Map", "No map frames yet — add dashboard/data/map_*.json (SCHEMA.md)."); return; }
    const byCode = codeToLoose();
    fs.forEach((f) => (f._layout = layout(f)));
    $("#main").innerHTML = `<div id="mapvp"><div id="mapworld">${fs.map((f) => frameHtml(f, f._layout, byCode)).join("")}<svg id="mapconn"></svg><div id="mapconnl"></div></div><div id="xpop" class="hidden"></div>
      <div id="mapfar"></div><nav id="mappanel" class="${innerWidth < 900 || localStorage.getItem("atlas.mappanel") === "closed" ? "closed" : ""}">${panelHtml()}</nav>
      <button class="btn" id="mp-open" title="frames">☰ Frames</button>
      <div id="maptools"><button class="btn" data-maptool="fit" title="Fit everything (F)">⤢</button><button class="btn" data-maptool="in">＋</button><button class="btn" data-maptool="out">－</button></div>
      <div id="mapmini"></div><div id="mapcur" class="hidden"></div><div id="maptour" class="hidden"></div></div>`;
    M.cur = undefined; placeFrames($("#mapworld"));
    const target = M.byId[param] ? param : (fs.find((f) => (f.level || 0) === 0)?.id || fs[0].id);
    const f = M.byId[target]; M.cam = fitRect({ x: f._x, y: f._y, w: f._w, h: f._h }, 30); apply(); markPanel(target);
    wire(); decorate();
  };

  // ------------------------------------------------------------------ interaction shared with Explore
  async function decorate() { // why / not pursued / plan chips from the one project graph (same ids as Explore)
    if (!window.atlasX) return;
    try { await window.atlasX.ensureTree(); } catch { return; }
    if (curView() !== "map") return;
    document.querySelectorAll("#mapworld .mn").forEach((el) => {
      const a = el.getAttribute("data-open"), n = window.atlasX.byId(a), b = n?.badges || {};
      const c = [];
      if ((b.plan || []).length) c.push(`<span class="xb-p" data-mpop="${esc(a)}" title="plan ahead">◷ ${b.plan.length}</span>`);
      if ((b.why || []).length) c.push(`<span class="xb-w" data-mpop="${esc(a)}" title="why it is this way">⚖ ${b.why.length}</span>`);
      if ((b.dropped || []).length) c.push(`<span class="xb-d" data-mpop="${esc(a)}" title="not pursued / held">✖ ${b.dropped.length}</span>`);
      if (c.length) el.insertAdjacentHTML("beforeend", `<div class="xb mxb">${c.join("")}</div>`);
    });
  }
  const boxOf = (fid, nid) => (M.byId[fid]?.lanes || []).flatMap((l) => l.nodes || []).find((n) => n.id === nid);
  function frameHead(fid) { const f = M.byId[fid]; return f && { x: f._x, y: f._y, w: f._w, h: Math.min(f._h, 260) }; }
  function connections(fid, nid) {
    const n = boxOf(fid, nid) || {}, out = [];
    if (n.opens && M.byId[n.opens]) out.push({ to: frameHead(n.opens), label: `opens ⤵ ${M.byId[n.opens].title}`, fly: n.opens });
    if (n.bind) frames().forEach((f) => (f.lanes || []).forEach((l) => (l.nodes || []).forEach((m) => {
      if (m.bind === n.bind && !(f.id === fid && m.id === nid)) out.push({ to: nodeRect(f.id, m.id), label: `same ${S.ent[n.bind]?.type || "thing"} · ${f.title}`, go: `${f.id}|${m.id}` });
    })));
    frames().forEach((f) => (f.lanes || []).forEach((l) => (l.nodes || []).forEach((m) => {
      if (m.opens === fid && f.id !== fid && !out.some((o) => o.go === `${f.id}|${m.id}`)) out.push({ to: nodeRect(f.id, m.id), label: `this frame opens from “${m.title}”`, go: `${f.id}|${m.id}`, up: true });
    })));
    return out.filter((o) => o.to);
  }
  function clearSel() {
    M.sel = null; document.querySelectorAll("#mapworld .mn.sel").forEach((x) => x.classList.remove("sel"));
    document.querySelectorAll("#mapworld .mf.focus").forEach((x) => x.classList.remove("focus"));
    document.querySelectorAll("#mapworld .me.sl,#mapworld .mel.sl").forEach((x) => x.classList.remove("sl"));
    const c = $("#mapconn"), l = $("#mapconnl"); if (c) c.innerHTML = ""; if (l) l.innerHTML = "";
  }
  function selectBox(fid, nid) {
    clearSel(); M.sel = { fid, nid };
    document.getElementById(`mn-${fid}-${nid}`)?.classList.add("sel");
    const fr = document.getElementById("mf-" + fid); fr?.classList.add("focus");
    fr?.querySelectorAll(`[data-from="${CSS.escape(nid)}"],[data-to="${CSS.escape(nid)}"]`).forEach((x) => x.classList.add("sl"));
    const A = nodeRect(fid, nid); if (!A) return;
    let p = "", l = "";
    connections(fid, nid).forEach((c, i) => {
      const B = c.to, ax = A.x + A.w / 2, ay = A.y + A.h / 2, bx = B.x + B.w / 2, by = B.y + (c.fly ? 60 : B.h / 2);
      const dx = bx - ax, dy = by - ay, bend = Math.min(900, Math.hypot(dx, dy) * 0.35) * (i % 2 ? -1 : 1);
      const mx = (ax + bx) / 2 - (dy / (Math.hypot(dx, dy) || 1)) * bend, my = (ay + by) / 2 + (dx / (Math.hypot(dx, dy) || 1)) * bend;
      p += `<path d="M${ax},${ay} Q${mx},${my} ${bx},${by}" marker-end="url(#mconn-ah)"/>`;
      l += `<div class="mconnl${c.up ? " up" : ""}" style="left:${(ax + 2 * mx + bx) / 4}px;top:${(ay + 2 * my + by) / 4}px" ${c.fly ? `data-fly="${esc(c.fly)}"` : `data-mapgo="${esc(c.go)}"`}>${esc(c.label)}</div>`;
    });
    const fs = frames(), W = Math.max(...fs.map((f) => f._x + f._w)), H = Math.max(...fs.map((f) => f._y + f._h));
    const svg = $("#mapconn"); svg.setAttribute("width", W); svg.setAttribute("height", H);
    svg.innerHTML = `<defs><marker id="mconn-ah" viewBox="0 0 10 10" refX="8" refY="5" markerWidth="5" markerHeight="5" orient="auto"><path d="M0,0L10,5L0,10z" fill="#f0883e"/></marker></defs>${p}`;
    $("#mapconnl").innerHTML = l;
  }

  function wire() {
    const v = vp(); const ptrs = new Map(); let drag = null, moved = false, pinch = null;
    const on = (el, ev, fn, opt) => { el.addEventListener(ev, fn, opt); M.listeners.push(() => el.removeEventListener(ev, fn, opt)); };
    on(v, "wheel", (e) => {
      e.preventDefault(); cancelAnimationFrame(M.anim);
      const r = v.getBoundingClientRect(), mx = e.clientX - r.left, my = e.clientY - r.top;
      const f = Math.exp(-e.deltaY * (e.ctrlKey ? 0.01 : 0.0016)), k = Math.min(3, Math.max(0.03, M.cam.k * f));
      M.cam = { k, x: mx - ((mx - M.cam.x) * k) / M.cam.k, y: my - ((my - M.cam.y) * k) / M.cam.k }; apply();
    }, { passive: false });
    on(v, "pointerdown", (e) => {
      if (e.target.closest("#mappanel,#maptools,#mapmini,#maptour,#mapcur,button,.mn-open,.mn-code,.lpill,a,.mel,.mconnl,[data-mpop],#xpop")) return;
      ptrs.set(e.pointerId, { x: e.clientX, y: e.clientY }); moved = false; cancelAnimationFrame(M.anim);
      if (ptrs.size === 1) drag = { x: e.clientX, y: e.clientY, cx: M.cam.x, cy: M.cam.y };
      if (ptrs.size === 2) { const [a, b] = [...ptrs.values()]; pinch = { d: Math.hypot(a.x - b.x, a.y - b.y), k: M.cam.k, mx: (a.x + b.x) / 2, my: (a.y + b.y) / 2, cx: M.cam.x, cy: M.cam.y }; drag = null; }
    });
    on(window, "pointermove", (e) => {
      if (!ptrs.has(e.pointerId)) return; ptrs.set(e.pointerId, { x: e.clientX, y: e.clientY });
      if (pinch && ptrs.size === 2) {
        const [a, b] = [...ptrs.values()], r = v.getBoundingClientRect(); const d = Math.hypot(a.x - b.x, a.y - b.y);
        const k = Math.min(3, Math.max(0.03, (pinch.k * d) / pinch.d)), mx = pinch.mx - r.left, my = pinch.my - r.top;
        M.cam = { k, x: mx - ((mx - pinch.cx) * k) / pinch.k, y: my - ((my - pinch.cy) * k) / pinch.k }; moved = true; apply(); return;
      }
      if (drag) { const dx = e.clientX - drag.x, dy = e.clientY - drag.y; if (Math.abs(dx) + Math.abs(dy) > 4) moved = true; if (moved) { M.cam = { ...M.cam, x: drag.cx + dx, y: drag.cy + dy }; apply(); v.classList.add("panning"); } }
    });
    const up = (e) => { ptrs.delete(e.pointerId); if (ptrs.size < 2) pinch = null; if (!ptrs.size) { drag = null; v.classList.remove("panning"); } };
    on(window, "pointerup", up); on(window, "pointercancel", up);
    on(v, "click", (e) => { if (moved) { e.stopPropagation(); e.preventDefault(); moved = false; } }, true);
    on(v, "dblclick", (e) => { const fr = e.target.closest(".mf"); if (fr && !e.target.closest(".mn")) flyFrame(fr.id.slice(3)); });
    on(v, "click", (e) => { // arrows, chips and selection (before the global data-open handler)
      if (moved) return;
      const ml = e.target.closest(".mel[data-medge]");
      if (ml) { e.stopPropagation(); const [fid, i] = ml.dataset.medge.split("|"); const ed = M.byId[fid]?.edges?.[+i]; if (!ed) return;
        const a = `marrow:${fid}/${ed.from}>${ed.to}`; addEnt(a, "map arrow", { label: ed.label, style: ed.style || "solid", detail: ed.detail, frame: M.byId[fid].title, _frame: fid, _from: ed.from, _to: ed.to }, `${boxOf(fid, ed.from)?.title || ed.from} → ${boxOf(fid, ed.to)?.title || ed.to}`, null);
        openDrawer(a); return; }
      const chip = e.target.closest("[data-mpop]");
      if (chip && window.atlasX) { e.stopPropagation(); window.atlasX.showPop(chip.dataset.mpop, chip.closest(".mn"), v); return; }
      const go = e.target.closest("[data-mapgo]");
      if (go) { e.stopPropagation(); const [fid, nid] = go.dataset.mapgo.split("|"); const r = nodeRect(fid, nid); if (r) flyTo(fitRect({ x: r.x - NW, y: r.y - NH, w: NW * 3, h: NH * 3 }, 20, 1.1)); selectBox(fid, nid); return; }
      if (e.target.closest("#xpop")) return;
      const box = e.target.closest(".mn");
      if (box && !e.target.closest(".lpill,.mn-open,.mn-code")) { const a = box.getAttribute("data-open"); const m = a && a.match(/^map:(.+)\/(.+)$/); if (m) selectBox(m[1], m[2]); }
      else if (!box && !e.target.closest("button,a,.mel,.mconnl,#mappanel,#maptools,#mapmini,#mapcur,#maptour")) { clearSel(); window.atlasX?.hidePop(); }
    }, true);
    on(v, "mouseover", (e) => {
      const box = e.target.closest(".mn"); if (!box || !window.atlasX || e.target.closest("#xpop")) return;
      const a = box.getAttribute("data-open"); if (!box.querySelector(".mxb")) return;
      clearTimeout(M.popT); M.popT = setTimeout(() => window.atlasX.showPop(a, box, v), 420);
    });
    on(v, "mouseout", (e) => { if (!e.relatedTarget || !e.relatedTarget.closest?.("#xpop,.mn")) { clearTimeout(M.popT); M.popT = setTimeout(() => window.atlasX?.hidePop(), 350); } });
    on(v, "click", (e) => {
      const fl = e.target.closest("[data-fly]"); if (fl) { e.preventDefault(); e.stopPropagation(); stopTour(); flyFrame(fl.dataset.fly); if (innerWidth < 900) $("#mappanel").classList.add("closed"); return; }
      const t = e.target.closest("[data-tour]"); if (t) { e.stopPropagation(); tour(t.dataset.tour, 0); return; }
      const ts = e.target.closest("[data-tourstep]"); if (ts && M.tour) { e.stopPropagation(); const st = sortedSteps(M.byId[M.tour.fid]); const d = +ts.dataset.tourstep; if (d > 0 && M.tour.i === st.length - 1) stopTour(); else tour(M.tour.fid, M.tour.i + d); return; }
      if (e.target.closest("[data-tourstop]")) { e.stopPropagation(); stopTour(); return; }
      const mt = e.target.closest("[data-maptool]"); if (mt) { e.stopPropagation(); const W = v.clientWidth / 2, H = v.clientHeight / 2, f = mt.dataset.maptool;
        if (f === "fit") fitAll(); else { const k = Math.min(3, Math.max(0.03, M.cam.k * (f === "in" ? 1.4 : 1 / 1.4))); flyTo({ k, x: W - ((W - M.cam.x) * k) / M.cam.k, y: H - ((H - M.cam.y) * k) / M.cam.k }, 220); } return; }
    }, true);
    const remember = () => innerWidth >= 900 && localStorage.setItem("atlas.mappanel", $("#mappanel").classList.contains("closed") ? "closed" : "open");
    on($("#mp-x"), "click", () => { $("#mappanel").classList.add("closed"); remember(); });
    on($("#mp-open"), "click", () => { $("#mappanel").classList.toggle("closed"); remember(); });
    on(window, "keydown", (e) => {
      if (/INPUT|TEXTAREA|SELECT/.test(document.activeElement.tagName)) return;
      if (M.tour && (e.key === "ArrowRight" || e.key === " ")) { e.preventDefault(); const st = sortedSteps(M.byId[M.tour.fid]); if (M.tour.i === st.length - 1) stopTour(); else tour(M.tour.fid, M.tour.i + 1); }
      else if (M.tour && e.key === "ArrowLeft") tour(M.tour.fid, M.tour.i - 1);
      else if (M.tour && e.key === "Escape") stopTour();
      else if (e.key === "f" || e.key === "F") fitAll();
      else if (e.key === "Escape") { clearSel(); window.atlasX?.hidePop(); }
    });
    on(window, "resize", () => apply());
  }
  window.mapCleanup = () => { M.listeners.forEach((f) => f()); M.listeners = []; cancelAnimationFrame(M.anim); M.tour = null; M.sel = null; clearTimeout(M.popT); };
  // "show on map" from a drawer
  document.addEventListener("click", (e) => {
    const f = e.target.closest("[data-mapfocus]"); if (!f) return; e.preventDefault();
    const [fid, nid] = f.dataset.mapfocus.split("|");
    const go = () => { const r = nodeRect(fid, nid); if (r) { flyTo(fitRect({ x: r.x - NW, y: r.y - NH, w: NW * 3, h: NH * 3 }, 20, 1.1)); document.getElementById(`mn-${fid}-${nid}`)?.classList.add("hl"); setTimeout(() => document.getElementById(`mn-${fid}-${nid}`)?.classList.remove("hl"), 2500); } };
    if (curView() === "map") go(); else { location.hash = withScope("#/map/" + fid); setTimeout(go, 400); }
  });
})();
