/* Project Atlas — Docs: the registry in data/docs.json (Notion / Google / repo docs, SCHEMA.md "docs.json").
   Notion and Google stay the source of truth (editing, history); the registry holds links + metadata, and
   importers/docs.py keeps a local, git-ignored text cache so a doc reads inline in the drawer (app.js drawerShow). */
"use strict";
(() => {
  const SRC = { notion: ["N", "Notion"], gdoc: ["D", "Google Doc"], gsheet: ["S", "Google Sheet"], gslides: ["P", "Google Slides"], repo: ["R", "repo"], url: ["↗", "link"] };
  const docs = () => items("docs");
  const byId = (id) => docs().find((d) => d.id === id);
  const label = (d) => (SRC[d.source] || SRC.url)[1];
  const icon = (d) => `<span class="src src-${esc(d.source || "url")}" title="${esc(label(d))}">${esc((SRC[d.source] || SRC.url)[0])}</span>`;
  const areaTitle = (a) => S.cfg.areas?.[a]?.title || S.ent["story:" + a]?.title || a || "—";
  const isGoogle = (d) => /^g(doc|sheet|slides)$/.test(d.source);
  const srcUrl = (d) => (d.source === "repo" ? ghUrl(d.path || d.url) : /^https:\/\//.test(d.url || "") ? d.url : ""); // https only: no javascript: links from data
  const stale = (d) => !!(d.fetched && d.last_edited && Date.parse(d.last_edited) > Date.parse(d.fetched));
  function ago(iso) {
    const t = Date.parse(iso || ""); if (isNaN(t)) return "";
    const d = Math.floor((Date.now() - t) / 864e5);
    return d <= 0 ? "today" : d === 1 ? "yesterday" : d < 45 ? `${d} d ago` : d < 400 ? `${Math.round(d / 30)} mo ago` : `${(d / 365).toFixed(1)} y ago`;
  }
  const edited = (d) => d.last_edited ? `<span title="${esc(d.last_edited)}">${esc(ago(d.last_edited))}</span>${d.last_edited_by ? " · " + esc(d.last_edited_by) : ""}` : "";
  const embedUrl = (u) => { const m = String(u || "").match(/\/(document|spreadsheets|presentation)\/d\/([\w-]+)/); return m ? `https://docs.google.com/${m[1]}/d/${m[2]}/preview` : ""; };

  // ------------------------------------------------------------------ entities (search, comments) + drawer
  (window.atlasHooks ||= []).push(() => docs().forEach((d) => addEnt("doc:" + d.id, "doc", d, d.title, null)));
  const prevSpecial = window.drawerSpecial;
  window.drawerSpecial = (e) => (prevSpecial ? prevSpecial(e) || "" : "") + special(e);
  function special(e) {
    if (e.type === "doc") {
      const d = e.obj, src = srcUrl(d);
      return `<div class="section"><button class="btn primary" data-doc="${esc(d.id)}">📖 Read inline</button>
        ${src ? ` <a class="btn" href="${esc(src)}" target="_blank" rel="noopener">Open in ${esc(d.source === "repo" ? "GitHub" : label(d))} ↗</a>` : ""}
        ${stale(d) ? ' <span class="pill s-held" title="edited after the cached copy was fetched">stale</span>' : ""}</div>`;
    }
    const area = e.type === "story" ? e.obj?.id : e.type === "map frame" ? e.obj?.area : null;
    const list = area ? docs().filter((d) => d.area === area) : [];
    if (!list.length) return "";
    return `<div class="section"><h4>Docs (${list.length})</h4>${list.slice(0, 8).map((d) => `<div class="doc-mini"><a href="#" data-doc="${esc(d.id)}">${icon(d)} ${esc(d.title)}</a> <span class="muted small">${esc(d.kind || "")}</span></div>`).join("")}
      ${list.length > 8 ? `<a class="small" href="#/docs/${esc(area)}">all ${list.length} →</a>` : ""}</div>`;
  }

  // ------------------------------------------------------------------ viewer (one drawer state: {kind: "doc", id})
  async function html(st) {
    const d = byId(st.id); if (!d) return `<p class="muted">Unknown doc ${esc(st.id)}</p>`;
    const src = srcUrl(d);
    const head = `<div class="dv-head"><div class="muted small">${icon(d)} ${esc(label(d))} · ${esc(d.kind || "doc")} · ${esc(areaTitle(d.area))}${d.hub ? " · " + esc(d.hub) : ""}</div>
      <h2 class="dv-t">${esc(d.title)} ${fromPill(d)}</h2>
      <div class="dv-links">${src ? `<a href="${esc(src)}" target="_blank" rel="noopener">Open in ${esc(d.source === "repo" ? "GitHub" : label(d))} ↗</a>` : ""}<a href="#" data-expand="1" title="full screen">⤢ Expand</a><a href="#" data-open="doc:${esc(d.id)}">💬 Details</a></div>
      ${d.last_edited ? `<div class="muted small">edited ${edited(d)}</div>` : ""}</div>${d.summary ? `<p>${md(d.summary)}</p>` : ""}`;
    if (d.source === "repo") {
      const r = await fetch("/repo/" + (d.path || d.url)), t = await r.text();
      return head + (!r.ok ? `<p class="muted">${esc(t)}</p>` : /\.md$/i.test(d.path || "") ? `<div class="md">${mdToHtml(t)}</div>` : codeHtml(t, d.path));
    }
    if (!isGoogle(d) && d.source !== "notion") return head;
    if (d.source === "gslides") { // Slides cannot be cached by the importer: embed only
      const e = embedUrl(d.url);
      return head + (e ? `<div class="dv-embed"><iframe class="gframe" src="${esc(e)}" loading="lazy" allow="fullscreen"></iframe></div>` : "")
        + (src ? `<div class="section"><a class="btn primary" href="${esc(src)}" target="_blank" rel="noopener">Open in Google ↗</a></div>` : "");
    }
    // Notion / Google: the cached copy first (private Notion pages refuse iframes; Google embeds need third-party cookies)
    let cached = null;
    try { const r = await fetch("/api/doc-cache/" + encodeURIComponent(d.id)); if (r.ok) cached = await r.text(); } catch { /* no cache endpoint */ }
    const who = d.source === "notion" ? "Notion" : "Google";
    let body = cached != null
      ? `<div class="dv-cache">cached ${esc(d.fetched || "?")} · ${who} edited ${esc(d.last_edited || "?")}${stale(d) ? ' <span class="pill s-held">stale</span>' : ""}</div>
         <div class="md">${d.source === "gsheet" ? `<pre class="plain">${esc(cached)}</pre>` : mdToHtml(cached)}</div>`
      : `<div class="card dv-empty"><b>No cached copy</b><p class="small">Run <code>make atlas-docs</code> (with ${d.source === "notion" ? "NOTION_TOKEN" : "GOOGLE_OAUTH_TOKEN"} set) or ask Claude to refresh it via the ${d.source === "notion" ? "Notion" : "Google Drive"} connector.</p>
         ${src ? `<a class="btn primary" href="${esc(src)}" target="_blank" rel="noopener">Open in ${esc(label(d))} ↗</a>` : ""}</div>`;
    const emb = isGoogle(d) && embedUrl(d.url);
    if (emb) body += `<div class="section"><button class="btn" data-embed="${esc(emb)}">Try live embed</button> <span class="muted small">works when this browser is signed in to the company Google account</span><div class="dv-embed"></div></div>`;
    return head + body;
  }
  window.atlasDocs = { html };
  document.addEventListener("click", (e) => {
    const b = e.target.closest("[data-embed]"); if (!b) return;
    e.preventDefault();
    const host = b.parentElement.querySelector(".dv-embed");
    if (host) host.innerHTML = `<iframe class="gframe" src="${esc(b.dataset.embed)}" loading="lazy" allow="fullscreen"></iframe>`;
  });

  // ------------------------------------------------------------------ Docs tab
  VIEWS_FN.docs = (param) => {
    const all = docs(), D = S.data.docs || {};
    if (!all.length) { $("#main").innerHTML = head("Docs", "No docs registry at this level yet: run <code>make atlas-docs</code> (writes <code>data/docs.json</code>; schema in SCHEMA.md)."); return; }
    const order = [...new Set([...(S.cfg.map?.area_order || []), ...Object.keys(S.cfg.areas || {}), ...all.map((d) => d.area || "—")])].filter((a) => all.some((d) => (d.area || "—") === a));
    const uniq = (k) => [...new Set(all.map((d) => d[k]).filter(Boolean))].sort();
    const F = { area: order.includes(param) ? param : "", kind: "", source: "", q: "" };
    const opt = (k, v, t) => `<option value="${esc(v)}" ${F[k] === v ? "selected" : ""}>${esc(t)}</option>`;
    $("#main").innerHTML = `${head("Docs", `Every design doc, runbook and reference this level points at. Notion and Google stay the source of truth (editing, history); <code>data/docs.json</code> keeps links and metadata, and <code>make atlas-docs</code> refreshes a local cache so they read inline here. Registry updated ${esc(String(D.updated || "?").slice(0, 10))}.`)}
      <div class="toolbar"><select id="d-area">${opt("area", "", "all areas")}${order.map((a) => opt("area", a, areaTitle(a))).join("")}</select>
        <select id="d-kind">${opt("kind", "", "all kinds")}${uniq("kind").map((k) => opt("kind", k, k)).join("")}</select>
        <select id="d-src">${opt("source", "", "all sources")}${uniq("source").map((k) => opt("source", k, (SRC[k] || [0, k])[1])).join("")}</select>
        <input id="d-q" placeholder="filter…"><span class="muted small" id="d-n"></span></div><div id="d-body"></div>`;
    const draw = () => {
      const q = F.q.toLowerCase();
      const l = all.filter((d) => (!F.area || (d.area || "—") === F.area) && (!F.kind || d.kind === F.kind) && (!F.source || d.source === F.source)
        && (!q || `${d.title} ${d.path || ""} ${d.summary || ""} ${d.last_edited_by || ""} ${d.hub || ""}`.toLowerCase().includes(q)));
      $("#d-n").textContent = `${l.length} of ${all.length}`;
      $("#d-body").innerHTML = order.map((a) => {
        const g = l.filter((d) => (d.area || "—") === a).sort((x, y) => String(y.last_edited || "").localeCompare(String(x.last_edited || "")));
        if (!g.length) return "";
        return `<div class="group-h"><h3>${esc(areaTitle(a))}</h3><span class="muted small">${g.length}</span></div>
          ${g.map((d) => `<div class="doc-row" data-doc="${esc(d.id)}">${icon(d)}<span class="dt">${esc(d.title)}${d.source === "repo" ? ` <span class="muted small mono">${esc(d.path || "")}</span>` : ""} ${fromPill(d)}</span>
            <span class="kpill">${esc(d.kind || "doc")}</span>${stale(d) ? '<span class="pill s-held" title="edited after the cached copy was fetched">stale</span>' : ""}<span class="muted small de">${edited(d)}</span></div>`).join("")}`;
      }).join("") || '<p class="muted">No docs match.</p>';
    };
    $("#d-area").onchange = (e) => { F.area = e.target.value; draw(); };
    $("#d-kind").onchange = (e) => { F.kind = e.target.value; draw(); };
    $("#d-src").onchange = (e) => { F.source = e.target.value; draw(); };
    $("#d-q").oninput = (e) => { F.q = e.target.value; draw(); };
    draw();
  };
})();
