/* Project Atlas — generic renderer over dashboard/data/*.json (see SCHEMA.md). Vanilla JS, no build step. */
"use strict";

// repo specifics (title, data root, sibling repo prefixes, map bands) come from dashboard/atlas.config.json via /api/config
const S = { data: null, cfg: { title: "Project Atlas", siblings: [], map: {} }, ent: {}, rel: {}, threads: [], byAnchor: {}, cy: null, author: localStorage.getItem("atlas.author") || "", drawer: null,
  scope: "", scopes: [], dstate: null, drawerStack: [], drawerFwd: [] };
const sibRe = () => new RegExp(`^(${(S.cfg.siblings || []).map((p) => p.replace(/[^\w-]/g, "")).join("|") || "\\b\\B"}):`);
try { if (window.cytoscapeDagre) cytoscape.use(window.cytoscapeDagre); } catch (e) { /* already registered */ }

// Levels ("scopes"): every same-origin request carries ?scope=<id> for the current level, so the views
// (explore.js /api/tree, experiments.js /api/experiments, file links) need no scope code of their own.
const _fetch = window.fetch.bind(window);
window.fetch = (u, o) => _fetch(typeof u === "string" && S.scope && u.startsWith("/") && !u.startsWith("/api/scopes")
  ? u + (u.includes("?") ? "&" : "?") + "scope=" + encodeURIComponent(S.scope) : u, o);
// URL hash: #/<view>[/<param>][?scope=<id>][!<anchor>]. The scope is sticky: a link without ?scope= keeps the current level.
const hashParts = (h = location.hash) => { const [a, ...rest] = h.replace(/^#\/?/, "").split("!"); const [p, q = ""] = a.split("?"); return { path: p, query: q, anchor: rest.join("!") }; };
const hashScope = (h) => { const m = hashParts(h).query.match(/(?:^|&)scope=([^&]*)/); if (!m) return null; try { return decodeURIComponent(m[1]); } catch { return null; } };
const withScope = (h, sid = S.scope) => { // other query params (view filters, e.g. #/cloud/explore?type=…) are kept after the scope
  const { path, query, anchor } = hashParts(h), q = [...(sid ? ["scope=" + encodeURIComponent(sid)] : []), ...query.split("&").filter((x) => x && !/^scope=/.test(x))];
  return "#/" + path + (q.length ? "?" + q.join("&") : "") + (anchor ? "!" + anchor : "");
};
const setHash = (h) => history.replaceState({ ...(history.state || {}), scope: S.scope }, "", withScope(h)); // keeps the level in the URL and the history entry

const VIEWS = [
  ["overview", "◉", "Overview"], ["mindmap", "✺", "Work map"], ["branches", "⑂", "Branches"], ["tickets", "▶", "Tickets"], ["pipeline", "⇢", "Pipeline & modes"],
  ["stories", "☍", "Stories"], ["models", "▣", "Models"], ["data", "⛁", "Data & labels"],
  ["performance", "📈", "Performance"], ["experiments", "⚗", "Experiments"], ["decisions", "⚖", "Decisions"], ["docs", "📚", "Docs"], ["cloud", "☁", "Cloud"],
  ["loose", "⚑", "Loose ends"], ["comments", "💬", "Comments"],
];
const STATUS_COLOR = { deployed: "#3fb950", active: "#58a6ff", held: "#d29922", rollback: "#a371f7", retired: "#6e7681",
  stranded: "#f0883e", abandoned: "#f85149", planned: "#39c5cf", reference: "#8b949e", unknown: "#6e7681",
  pass: "#3fb950", fail: "#f85149", info: "#58a6ff", pending: "#d29922", adopted: "#3fb950", inconclusive: "#d29922",
  ongoing: "#58a6ff", running: "#58a6ff", done: "#3fb950", open: "#58a6ff", binding: "#3fb950", superseded: "#6e7681", "n/a": "#6e7681" };
const KIND_ICON = { start: "▶", observation: "👁", experiment: "⚗", decision: "⚖", deploy: "🚀", hold: "⏸", abandon: "✖", pivot: "↪", milestone: "★" };

// ------------------------------------------------------------------------------------------ utils
const $ = (s, r = document) => r.querySelector(s);
const esc = (s) => String(s ?? "").replace(/[&<>"']/g, (c) => ({ "&": "&amp;", "<": "&lt;", ">": "&gt;", '"': "&quot;", "'": "&#39;" }[c]));
const md = (s) => esc(s).replace(/`([^`]+)`/g, "<code>$1</code>").replace(/\*\*([^*]+)\*\*/g, "<b>$1</b>").replace(/\n/g, "<br>");
const items = (k) => (S.data?.[k]?.items) || [];
const norm = (s) => String(s || "unknown").toLowerCase().trim().replace(/\s+/g, "-");
const pill = (s) => s ? `<span class="pill s-${esc(norm(s))}">${esc(s)}</span>` : "";
const ppill = (p) => p ? `<span class="pill p-${esc(p)}">${esc(p)}</span>` : "";
const toast = (m) => { const t = $("#toast"); t.textContent = m; t.classList.remove("hidden"); clearTimeout(toast._t); toast._t = setTimeout(() => t.classList.add("hidden"), 2200); };
const dateKey = (d) => { const m = String(d || "").match(/(\d{4})(?:-(\d{1,2}))?(?:-(\d{1,2}))?/); return m ? +m[1] * 10000 + (+(m[2] || 6)) * 100 + (+(m[3] || 15)) : null; };
const dataRoot = () => ((S.data?.meta?.locations || []).find((l) => /data.?root/i.test(l.id + " " + l.label))?.path) || S.cfg.data_root || "";
const open = (anchor) => `data-open="${esc(anchor)}"`;
const cnt = (anchor) => { const n = (S.byAnchor[anchor] || []).filter((t) => t.status === "open").length; return n ? `<span class="cbadge" ${open(anchor)} title="open comments">💬${n}</span>` : ""; };
const asList = (v) => (v == null ? [] : Array.isArray(v) ? v : [v]);
// items a level inherits from a level above carry _from + _from_title (the root's id is "", so test the type, not truthiness).
// Test _from_title: map arrows and Explore links use _from for their source node.
const fromPill = (o) => (typeof o?._from_title === "string" ?`<span class="from" title="inherited from the level above">from ${esc(o._from_title || o._from || "top level")}</span>` : "");

// refs: {label, href} | "string"
function refHtml(r) {
  if (!r) return "";
  const o = typeof r === "string" ? { label: r, href: r } : r;
  const href = String(o.href || o.path || o.url || o.label || "");
  const label = o.label || href;
  if (/^https?:\/\//.test(href)) return `<div class="ref">↗ <a href="${esc(href)}" target="_blank" rel="noopener">${esc(label)}</a>${label !== href ? ` <span class="p">${esc(href.replace(/^https?:\/\//, "").slice(0, 70))}</span>` : ""}</div>`;
  return `<div class="ref">${refIcon(href)} <a href="#" data-ref="${esc(href)}">${esc(label)}</a>${label !== href ? ` <span class="p">${esc(href)}</span>` : ""}</div>`;
}
const refIcon = (h) => (/commit:/.test(h) ? "⎇" : /^data:/.test(h) ? "⛁" : sibRe().test(h) ? "◆" : "📄");
function linkify(v) { // inline path/commit-ish strings → clickable
  const s = String(v ?? "");
  if (/^(https?:\/\/)/.test(s)) return `<a href="${esc(s)}" target="_blank" rel="noopener">${esc(s)}</a>`;
  if (/^(commit:|data:)/.test(s) || sibRe().test(s) || /^[\w.-]+\/[\w./-]+\.(md|json|py|yaml|yml|txt|sh)$/.test(s) || /^Makefile$/.test(s)) return `<a href="#" data-ref="${esc(s)}"><code>${esc(s)}</code></a>`;
  return md(s);
}
async function openRef(href) { // files, commits and sibling-repo files open inside the drawer (its back/forward stack)
  href = String(href).trim();
  if (/^data:/.test(href) || href.startsWith("/")) {
    const abs = href.startsWith("/") ? href : dataRoot() + "/" + href.slice(5).replace(/^\/+/, "");
    try { await navigator.clipboard.writeText(abs); toast("Path copied: " + abs); } catch { toast(abs); }
    return;
  }
  drawerShow({ kind: "file", href });
}

// ---------------------------------------------------------------------------------- code links
// "path", "path:12", "path:12-30", "path#L12" → {path, line}
function parseCode(s) {
  const m = String(s).trim().match(/^(.*?)(?::(\d+)(?:-\d+)?|#L(\d+)(?:-L?\d+)?)?$/);
  return { path: m[1].replace(/^\.?\//, "").replace(/#.*$/, ""), line: +(m[2] || m[3]) || null };
}
// a plain repo path: no scheme / commit: / data: / sibling prefix, no spaces, looks like a file or folder
const isRepoPath = (h) => typeof h === "string" && !!h && !/^[a-z][\w-]*:(?!\d)/i.test(h) && !h.startsWith("/") && !/\s/.test(h) && /[/.]/.test(h);
const ghUrl = (path, line) => !S.cfg.github_repo || !path ? "" : `https://github.com/${S.cfg.github_repo}/${/\/$/.test(path) ? "tree" : "blob"}/${String(S.cfg.github_ref || "main").replace(/^origin\//, "")}/${path.replace(/\/$/, "")}${line ? "#L" + line : ""}`;
function areaOfEnt(e) { // area-level boxes fall back to the area's first configured path
  const m = e.anchor.match(/^map:([^/]+)\/(.+)$/);
  if (m && (S.data?.map?.frames || []).find((f) => f.id === m[1])?.level === 0) return m[2];
  if (e.type === "map frame") return e.obj?.area;
  if (e.type === "story") return e.obj?.id;
  return null;
}
// the code behind an item: own repo refs → `code` → own path/card → the bound item's (refs, code, path, card) → the area's first path
function codeLinks(anchor) {
  const e = S.ent[anchor]; if (!e) return [];
  const out = [], seen = new Set();
  const add = (s) => { if (!isRepoPath(s)) return; const c = parseCode(s), k = c.path + ":" + (c.line || ""); if (c.path && !seen.has(k)) { seen.add(k); out.push(c); } };
  const own = (o) => {
    asList(o.refs).forEach((r) => add(typeof r === "string" ? r : r?.href || r?.path || ""));
    if (!out.length) asList(o.code).forEach(add);
    if (!out.length) [o.path, o.card].forEach(add);
  };
  const o = e.obj || {};
  own(o);
  if (!out.length && o.bind && S.ent[o.bind]) own(S.ent[o.bind].obj || {});
  if (!out.length) { const a = areaOfEnt(e); add((S.cfg.areas?.[a]?.paths || [])[0]); }
  return out;
}
const openCode = (path, line) => drawerShow({ kind: "file", href: path, line: line || null });
const codeBtn = (anchor, cls) => { const c = codeLinks(anchor)[0]; return c ? `<span class="${cls}" data-code="${esc(anchor)}" title="Code: ${esc(c.path)}${c.line ? ":" + c.line : ""}">&lt;/&gt;</span>` : ""; };
// ƒ: what happens inside the Python or Java function behind a box, read from the code: in the drawer (flow.js), or as a flowchart
// that opens in place in Explore (explore.js loadInside). An item's `fn` names the function; else its code line does.
const hasPy = (anchor) => !String(anchor).startsWith("flow:") && /\.(py|java)$/.test(codeLinks(anchor)[0]?.path || "");
const flowAttrs = (anchor) => { const c = codeLinks(anchor)[0], fn = S.ent[anchor]?.obj?.fn;
  return `data-flow="${esc(c.path)}"${fn ? ` data-fn="${esc(fn)}"` : c.line ? ` data-line="${+c.line}"` : ""}`; };
const fnBtn = (anchor, cls) => hasPy(anchor) ? `<span class="${cls}" ${flowAttrs(anchor)} title="What happens inside: its checks, loops and exits, read from the code">ƒ</span>` : "";
function mdToHtml(src) { // small markdown: headings, fences, tables, lists, quotes, inline
  const lines = src.split("\n"); let out = "", i = 0;
  const inl = (s) => esc(s).replace(/`([^`]+)`/g, "<code>$1</code>").replace(/\*\*([^*]+)\*\*/g, "<b>$1</b>")
    .replace(/\[([^\]]+)\]\(([^)]+)\)/g, (m, t, u) => /^https?:/.test(u) ? `<a href="${u}" target="_blank" rel="noopener noreferrer">${t}</a>` : `<a href="#" data-ref="${u}">${t}</a>`);
  while (i < lines.length) {
    const l = lines[i];
    if (/^```/.test(l)) { const k = l.slice(3).trim().split(/\s/)[0].toLowerCase(), lang = Object.hasOwn(LANG_OF, k) ? LANG_OF[k] : null; let b = []; i++; while (i < lines.length && !/^```/.test(lines[i])) b.push(lines[i++]); i++; out += `<pre>${hlLines(b.join("\n"), lang).join("\n")}</pre>`; continue; }
    const h = l.match(/^(#{1,6})\s+(.*)/); if (h) { out += `<h${Math.min(h[1].length + 1, 4)}>${inl(h[2])}</h${Math.min(h[1].length + 1, 4)}>`; i++; continue; }
    if (/^\s*\|/.test(l) && i + 1 < lines.length && /^\s*\|?\s*:?-{2,}/.test(lines[i + 1])) {
      const row = (x) => x.trim().replace(/^\||\|$/g, "").split("|").map((c) => c.trim());
      out += "<table><tr>" + row(l).map((c) => `<th>${inl(c)}</th>`).join("") + "</tr>"; i += 2;
      while (i < lines.length && /^\s*\|/.test(lines[i])) out += "<tr>" + row(lines[i++]).map((c) => `<td>${inl(c)}</td>`).join("") + "</tr>";
      out += "</table>"; continue;
    }
    if (/^\s*([-*]|\d+\.)\s+/.test(l)) { out += "<ul>"; while (i < lines.length && /^\s*([-*]|\d+\.)\s+/.test(lines[i])) out += `<li>${inl(lines[i++].replace(/^\s*([-*]|\d+\.)\s+/, ""))}</li>`; out += "</ul>"; continue; }
    if (/^>\s?/.test(l)) { out += `<blockquote>${inl(l.replace(/^>\s?/, ""))}</blockquote>`; i++; continue; }
    out += l.trim() ? `<p>${inl(l)}</p>` : ""; i++;
  }
  return out;
}

// ------------------------------------------------------------------------------------- entity index
function addEnt(anchor, type, obj, title, status, extra = {}) {
  S.ent[anchor] = { anchor, type, obj, title: title || obj?.title || obj?.name || obj?.id || anchor, status, ...extra };
}
function relate(a, b, label) {
  if (!a || !b || a === b) return;
  (S.rel[a] ||= []).push({ to: b, label }); (S.rel[b] ||= []).push({ to: a, label });
}
function buildIndex() {
  S.ent = {}; S.rel = {};
  const d = S.data, arch = d.architecture || {};
  addEnt("general", "general", { id: "general" }, "General / whole atlas");
  (arch.stages || []).forEach((s) => addEnt("stage:" + s.id, "stage", s, s.name, s.status || (s.required ? "deployed" : "active")));
  (arch.modes || []).forEach((m) => addEnt("mode:" + m.id, "run mode", m, m.name));
  (arch.engine_modes || []).forEach((m) => addEnt("engine-mode:" + m.id, "engine mode", m, m.name));
  (arch.components || []).forEach((c) => addEnt("component:" + c.id, "component", c, c.name, c.status));
  items("models").forEach((m) => addEnt("model:" + m.id, "model", m, `${m.name || m.id}${m.version && !(m.name || "").includes(m.version) ? " " + m.version : ""}`, m.status));
  items("data").forEach((x) => addEnt("data:" + x.id, "dataset", x, x.name, x.status));
  (d.data?.labeling || []).forEach((x) => addEnt("labeling:" + x.id, "labeling", x, x.title, x.status));
  items("stories").forEach((st) => {
    addEnt("story:" + st.id, "story", st, st.title, st.status);
    (st.steps || []).forEach((p) => addEnt(`step:${st.id}/${p.id}`, "story step", p, p.title, p.outcome, { story: st.id }));
  });
  items("experiments").forEach((x) => addEnt("exp:" + x.id, "experiment", x, x.title, x.outcome));
  items("decisions").forEach((x) => addEnt("decision:" + x.id, "decision", x, `${x.id.toUpperCase().startsWith("D") ? x.id.toUpperCase() + " · " : ""}${x.title}`, x.status));
  items("loose_ends").forEach((x) => addEnt("loose:" + x.id, "loose end", x, x.title, x.status, { priority: x.priority }));
  (d.performance?.acceptance || []).forEach((x) => addEnt("ac:" + x.id, "acceptance criterion", x, `${x.id.toUpperCase()} · ${x.title}`, x.status));
  (d.performance?.components || []).forEach((x) => addEnt("perf:" + x.id, "component performance", x, x.name, null));
  (d.meta?.milestones || []).forEach((x) => addEnt("milestone:" + x.id, "milestone", x, x.title, x.status));
  (d.meta?.kpis || []).forEach((x) => addEnt("kpi:" + x.id, "kpi", x, x.label, x.status));
  // relations
  const mid = (id) => (S.ent["model:" + id] ? "model:" + id : null);
  const anyId = (id) => ["model:", "data:", "exp:", "story:", "stage:", "perf:"].map((p) => p + id).find((a) => S.ent[a]);
  (arch.stages || []).forEach((s) => (s.engines || []).forEach((e) => relate("stage:" + s.id, mid(e.model), "engine " + (e.role || ""))));
  items("models").forEach((m) => {
    if (m.stage) relate("model:" + m.id, S.ent["stage:" + m.stage] ? "stage:" + m.stage : null, "stage");
    asList(m.data_ids).forEach((x) => relate("model:" + m.id, S.ent["data:" + x] ? "data:" + x : null, "trained on"));
    if (m.replaced_by) relate("model:" + m.id, mid(m.replaced_by), "replaced by");
  });
  items("data").forEach((x) => {
    asList(x.derived_from).forEach((y) => relate("data:" + x.id, S.ent["data:" + y] ? "data:" + y : null, "derived from"));
    asList(x.used_by).forEach((y) => relate("data:" + x.id, anyId(y), "used by"));
  });
  (d.data?.labeling || []).forEach((l) => asList(l.outputs).forEach((y) => relate("labeling:" + l.id, S.ent["data:" + y] ? "data:" + y : null, "produced")));
  items("stories").forEach((st) => {
    if (st.component) relate("story:" + st.id, S.ent["stage:" + st.component] ? "stage:" + st.component : null, "component");
    (st.steps || []).forEach((p) => {
      relate(`step:${st.id}/${p.id}`, "story:" + st.id, "step of");
      asList(p.models).forEach((m) => relate(`step:${st.id}/${p.id}`, mid(m), "model"));
      asList(p.experiments).forEach((x) => relate(`step:${st.id}/${p.id}`, S.ent["exp:" + x] ? "exp:" + x : null, "experiment"));
    });
  });
  items("experiments").forEach((x) => relate("exp:" + x.id, S.ent["story:" + x.story] ? "story:" + x.story : null, "story"));
  items("loose_ends").forEach((x) => relate("loose:" + x.id, anyId(x.area), "area"));
  (window.atlasHooks || []).forEach((f) => f());
  // dedupe rel
  for (const k in S.rel) { const seen = new Set(); S.rel[k] = S.rel[k].filter((r) => (seen.has(r.to) ? false : seen.add(r.to))); }
}

// ------------------------------------------------------------------------------------------ comments
async function loadComments() {
  try {
    const r = await fetch("/api/comments"); S.threads = await r.json();
  } catch { S.threads = []; }
  S.byAnchor = {};
  S.threads.forEach((t) => (S.byAnchor[t.anchor] ||= []).push(t));
  const open = S.threads.filter((t) => t.status === "open").length;
  $("#inbox-count").textContent = open;
  const navc = $("#nav-comments .cnt"); if (navc) navc.textContent = open || "";
}
function threadHtml(t, showAnchor) {
  const e = S.ent[t.anchor];
  const msg = (m) => `<div class="msg ${m.author === "claude" ? "claude" : ""}"><div class="who"><b>${esc(m.author)}</b> · ${esc((m.ts || "").replace("T", " ").slice(0, 16))}</div><div class="body">${esc(m.text)}</div></div>`;
  return `<div class="thread ${t.status}" data-thread="${t.id}">
    ${showAnchor ? `<div class="small"><a href="#" ${open(t.anchor)}>${esc(e ? e.title : t.title || t.anchor)}</a> <span class="muted mono">${esc(t.anchor)}</span></div>` : ""}
    ${msg(t)}${t.replies.map((r) => `<div class="reply">${msg(r)}</div>`).join("")}
    <div class="row" style="display:flex;gap:6px;align-items:center">${pill(t.status)}<span class="spacer"></span>
      <button class="btn small" data-replyto="${t.id}">Reply</button>
      <button class="btn small" data-setstatus="${t.id}" data-status="${t.status === "open" ? "resolved" : "open"}">${t.status === "open" ? "Resolve" : "Reopen"}</button></div>
    <div class="composer hidden" data-composer-for="${t.id}"><textarea placeholder="Reply…"></textarea><div class="row"><button class="btn primary small" data-post-reply="${t.id}" data-anchor="${esc(t.anchor)}">Send</button></div></div>
  </div>`;
}
function composerHtml(anchor, title) {
  return `<div class="composer" data-composer="${esc(anchor)}"><textarea placeholder="Comment to Claude about “${esc(title)}”… (Ctrl+Enter to send)"></textarea>
    <div class="row"><span class="muted small">as</span><input class="author" value="${esc(S.author)}" style="width:110px"><span class="spacer"></span>
    <button class="btn primary" data-post="${esc(anchor)}" data-title="${esc(title)}">Comment</button></div>
    <div class="muted small" style="margin-top:4px">${commentsPath() ? `Saved to <code>${esc(commentsPath())}</code> — Claude reads open threads at the start of each session.` : "This level has no comment store (no atlas files of its own)."}</div></div>`;
}
// each level keeps its own comments file; null = this level has none (a synthesized top level)
const commentsPath = () => (S.data?._scope ? S.data._scope.comments || null : "dashboard/comments.jsonl");
async function postComment(anchor, text, parent, title) {
  if (!text.trim()) return;
  const r = await fetch("/api/comments", { method: "POST", headers: { "Content-Type": "application/json" }, body: JSON.stringify({ anchor, text, parent, author: S.author, title }) });
  if (!r.ok) { let m = ""; try { m = (await r.json()).error || ""; } catch { /* not json */ } toast("Could not save comment" + (m ? ": " + m : " (is serve.py running?)")); return; }
  await loadComments(); toast("Comment saved"); refreshDrawer(); if (curView() === "comments") render();
}
async function setStatus(id, status) {
  await fetch(`/api/comments/${id}/status`, { method: "POST", headers: { "Content-Type": "application/json" }, body: JSON.stringify({ status, author: S.author }) });
  await loadComments(); refreshDrawer(); if (curView() === "comments") render();
}

// ------------------------------------------------------------------------------------------- drawer
function fieldsHtml(o, skip) {
  const rows = [];
  for (const [k, v] of Object.entries(o || {})) {
    if (skip.includes(k) || k.startsWith("_") || v == null || v === "" || (Array.isArray(v) && !v.length)) continue;
    rows.push(`<div class="k">${esc(k.replace(/_/g, " "))}</div><div class="v">${valHtml(v, k)}</div>`);
  }
  return rows.length ? `<div class="kv">${rows.join("")}</div>` : "";
}
function valHtml(v, k) {
  if (Array.isArray(v)) {
    if (v.every((x) => typeof x !== "object")) {
      const ids = v.map((x) => { const a = ["model:", "data:", "exp:", "story:", "stage:"].map((p) => p + x).find((a) => S.ent[a]); return a ? `<span class="chip" ${open(a)}>${esc(S.ent[a].title)}</span>` : null; });
      if (ids.every(Boolean)) return ids.join("");
      return v.length > 1 ? `<ul class="clean">${v.map((x, i) => `<li>${ids[i] || linkify(x)}</li>`).join("")}</ul>` : (ids[0] || linkify(v[0]));
    }
    const keys = [...new Set(v.flatMap((x) => Object.keys(x || {})))].filter((x) => !["refs"].includes(x)).slice(0, 6);
    return `<table class="t">${"<tr>" + keys.map((x) => `<th style="position:static">${esc(x)}</th>`).join("") + "</tr>"}${v.map((x) => "<tr>" + keys.map((kk) => `<td>${typeof x?.[kk] === "object" ? esc(JSON.stringify(x[kk])) : linkify(x?.[kk] ?? "")}</td>`).join("") + "</tr>").join("")}</table>`;
  }
  if (typeof v === "object") return fieldsHtml(v, []);
  if (typeof v === "boolean") return v ? "yes" : "no";
  if (["model", "replaced", "replaced_by"].includes(k) && S.ent["model:" + v]) return `<span class="chip" ${open("model:" + v)}>${esc(S.ent["model:" + v].title)}</span>`;
  return linkify(v);
}
function openDrawer(anchor, push = true) {
  if (!S.ent[anchor]) { toast("Unknown item " + anchor); return; }
  drawerShow({ kind: "item", id: anchor }, push);
}
const safeDecode = (s) => { try { return decodeURIComponent(s); } catch { return s; } };
function openAnchor(a) { // a shared `!doc:<id>` link opens the inline reader; anything else the details drawer
  if (a.startsWith("doc:")) drawerShow({ kind: "doc", id: a.slice(4) }, false); else openDrawer(a, false);
}
function closeDrawer() {
  S.drawer = null; S.dstate = null; S.drawerStack = []; S.drawerFwd = [];
  $("#drawer").classList.add("hidden"); document.body.classList.remove("drawer-open"); setHash(location.hash.split("!")[0]);
}

// The drawer keeps a history: every item, file, folder and doc shown in it is a state {kind, id|href|path, line};
// showing a new one while it is open pushes the current one (with its scroll position). ← / → (Alt+←/→) walk it.
const dkey = (s) => (s ? `${s.kind}:${s.id ?? s.href ?? s.path}:${s.fn || ""}:${s.line || ""}:${s.raw == null ? "" : s.raw ? "raw" : "md"}` : "");
const dlabel = (s) => !s ? "" : s.kind === "item" ? S.ent[s.id]?.title || s.id : s.kind === "doc" ? S.ent["doc:" + s.id]?.title || s.id : s.kind === "cloud" ? s.title || s.id : s.kind === "flow" ? window.atlasFlow?.label(s) || s.path : String(s.href || s.path).split("/").filter(Boolean).pop();
function drawerShow(state, push = true) {
  const dr = $("#drawer");
  if (!dr.classList.contains("hidden") && S.dstate && dkey(S.dstate) !== dkey(state)) { S.drawerStack.push({ ...S.dstate, scrollTop: dr.scrollTop }); S.drawerFwd = []; }
  showState(state, push, null);
}
function drawerStep(dir) { // -1 back, +1 forward
  const from = dir < 0 ? S.drawerStack : S.drawerFwd, to = dir < 0 ? S.drawerFwd : S.drawerStack;
  if (!from.length) return;
  to.push({ ...S.dstate, scrollTop: $("#drawer").scrollTop });
  const s = from.pop(); showState(s, true, s.scrollTop || 0);
}
async function showState(state, push, scrollTop) {
  const dr = $("#drawer"), body = $("#drawer-body");
  S.dstate = state; S.drawer = state.kind === "item" ? state.id : null;
  dr.classList.remove("hidden"); document.body.classList.add("drawer-open");
  const nb = (id, list, word) => { const b = $(id); b.disabled = !list.length; b.title = list.length ? `${word}: ${dlabel(list[list.length - 1])} (Alt+${word === "Back" ? "←" : "→"})` : word; };
  nb("#drawer-back", S.drawerStack, "Back"); nb("#drawer-fwd", S.drawerFwd, "Forward");
  if (state.kind === "item") { S.flowScrolled = scrollTop == null ? null : state.id; refreshDrawer(); if (push) setHash(location.hash.split("!")[0] + "!" + state.id); }
  else {
    if (state.kind === "doc" && push && S.ent["doc:" + state.id]) setHash(location.hash.split("!")[0] + "!doc:" + state.id);
    body.innerHTML = '<div class="muted" style="padding:24px 0">Loading…</div>';
    const fn = { file: fileHtml, dir: dirHtml, doc: (s) => (window.atlasDocs ? window.atlasDocs.html(s) : ""), cloud: (s) => (window.atlasCloud ? window.atlasCloud.html(s) : ""), flow: (s) => (window.atlasFlow ? window.atlasFlow.html(s) : "") }[state.kind];
    let html; try { html = fn ? await fn(state) : ""; } catch (e) { html = `<p class="muted">Could not load: ${esc(e.message || e)}</p>`; }
    if (S.dstate !== state) return; // the user moved on while this loaded
    body.innerHTML = html;
  }
  const ln = scrollTop == null && state.line && body.querySelector("#L" + state.line);
  if (ln) { ln.classList.add("hl"); dr.scrollTop += ln.getBoundingClientRect().top - dr.getBoundingClientRect().top - dr.clientHeight / 3; }
  else dr.scrollTop = scrollTop || 0;
}
const viewHead = (kind, title, links) => `<div class="dv-head"><div class="muted small">${esc(kind)}</div><h2 class="dv-t">${esc(title)}</h2>
  <div class="dv-links">${links}<a href="#" data-expand="1" title="full screen">⤢ Expand</a></div></div>`;
// ---- syntax colours: one small regex tokenizer per language, chosen by the file's extension (else a #! line, else a
// quick look at the text). Tokens: c comment, s string, k keyword, b builtin/constant, n number, f defined name,
// d decorator/variable, y key. A token over several lines is wrapped line by line, so each line is valid HTML on its own.
const R = String.raw, words = (s) => new Set(s.split(" "));
// Token patterns must not capture (only (?: and lookarounds): hlLines tells tokens apart by group number.
// An unterminated block comment or string runs to the end of the text (EOT), as in an editor, so it is scanned once.
const EOT = R`$(?![\s\S])`, DQ = R`"(?:\\.|[^"\\\n])*"`, SQ = R`'(?:\\.|[^'\\\n])*'`, SLASH_CMT = R`//[^\n]*|/\*[\s\S]*?(?:\*/|${EOT})`;
const NUM = R`\b(?:0[xob][\da-fA-F_]+|\d[\d_]*(?:\.\d[\d_]*)?(?:[eE][+-]?\d+)?)[jJlLfFdDn]?\b`;
const LANGS = {
  python: { tok: [["c", R`#[^\n]*`], ["s", R`(?:\b[rRbBuUfF]{1,2})?(?:"""[\s\S]*?(?:"""|${EOT})|'''[\s\S]*?(?:'''|${EOT})|${DQ}|${SQ})`], ["d", R`@[A-Za-z_][\w.]*`]],
    kw: words("and as assert async await break class continue def del elif else except finally for from global if import in is lambda match case nonlocal not or pass raise return try while with yield"),
    bi: words("True False None self cls print len range int str float bool list dict set tuple object isinstance super open enumerate zip map filter sorted reversed min max sum any all abs round type getattr setattr hasattr iter next repr Exception ValueError KeyError TypeError RuntimeError NotImplementedError"),
    def: words("def class") },
  js: { tok: [["c", SLASH_CMT], ["s", R`${DQ}|${SQ}|\x60(?:\\[\s\S]|[^\x60\\])*(?:\x60|${EOT})`]],
    kw: words("async await break case catch class const continue debugger default delete do else export extends finally for from function if import in instanceof let new of return static super switch this throw try typeof var void while with yield interface type enum implements private public protected readonly as"),
    bi: words("true false null undefined NaN Infinity console window document Promise Array Object String Number Boolean Map Set JSON Math Date Error"), def: words("function class") },
  clike: { tok: [["c", SLASH_CMT], ["s", R`${DQ}|${SQ}`], ["d", R`@[A-Za-z_][\w.]*`]],
    kw: words("abstract break case catch class const continue default do else enum extends final finally for func go if implements import interface new package private protected public return static struct super switch this throw throws try var val def object trait match fn let mut impl pub use mod type while yield override sealed"),
    bi: words("true false null nil int long float double char boolean bool string void String"), def: words("class def fun func fn struct trait interface object") },
  sql: { ci: true, tok: [["c", R`--[^\n]*|/\*[\s\S]*?(?:\*/|${EOT})`], ["s", SQ], ["y", R`"[^"\n]*"|\x60[^\x60\n]*\x60`]],
    kw: words("select from where and or not in is null as join left right inner outer full cross on group by order having limit offset union all distinct insert into values update set delete create table view replace with case when then else end over partition window asc desc exists between like ilike cast interval qualify using drop alter add primary key"),
    bi: words("count sum avg min max row_number rank dense_rank lag lead coalesce nullif date timestamp true false current_date current_timestamp") },
  sh: { tok: [["c", R`(?:^|(?<=\s))#[^\n]*`], ["s", R`${DQ}|${SQ}`], ["d", R`\$\{?[\w@#?*!]+\}?`]],
    kw: words("if then else elif fi for while until do done case esac in function return exit local export source set unset readonly shift break continue"),
    bi: words("echo printf cd ls cat grep sed awk python python3 pip uv make git docker kubectl aws sudo true false") },
  yaml: { tok: [["c", R`(?:^|(?<=\s))#[^\n]*`], ["y", R`^[ \t-]*[\w.$/-]+(?=[ \t]*:(?:\s|$))`], ["s", R`${DQ}|${SQ}`]], kw: new Set(), bi: words("true false null yes no on off") },
  json: { tok: [["y", R`${DQ}(?=\s*:)`], ["s", DQ]], kw: new Set(), bi: words("true false null") },
  ini: { tok: [["c", R`^[ \t]*[#;][^\n]*`], ["y", R`^[ \t]*\[[^\]\n]*\]|^[ \t]*[\w.-]+(?=[ \t]*=)`], ["s", R`${DQ}|${SQ}`]], kw: new Set(), bi: words("true false") },
};
const LANG_OF = { py: "python", pyi: "python", python: "python", js: "js", mjs: "js", cjs: "js", jsx: "js", ts: "js", tsx: "js", javascript: "js", typescript: "js",
  java: "clike", go: "clike", scala: "clike", kt: "clike", kts: "clike", c: "clike", h: "clike", cc: "clike", cpp: "clike", hpp: "clike", cs: "clike", rs: "clike", swift: "clike", groovy: "clike", tf: "clike", rust: "clike",
  sql: "sql", sh: "sh", bash: "sh", zsh: "sh", shell: "sh", console: "sh", makefile: "sh", dockerfile: "sh", yml: "yaml", yaml: "yaml", json: "json", jsonl: "json", ipynb: "json",
  toml: "ini", ini: "ini", cfg: "ini", conf: "ini", properties: "ini", md: "", markdown: "", txt: "", rst: "", csv: "" }; // "": plain text
function langOf(path, text = "") { // by extension or name (Makefile, Dockerfile), else the #! line, else a look at the text
  const name = String(path || "").split("/").pop().toLowerCase(), ext = name.includes(".") ? name.split(".").pop() : name;
  if (Object.hasOwn(LANG_OF, ext)) return LANG_OF[ext] || null;
  const bang = /^#!.*\b(python[\d.]*|node|bash|sh|zsh)\b/.exec(text);
  if (bang) return bang[1].startsWith("python") ? "python" : bang[1] === "node" ? "js" : "sh";
  return /^\s*(def |class \w+[:(]|import \w|from [\w.]+ import )/m.test(text.slice(0, 4000)) ? "python" : null;
}
function hlLines(text, lang) { // the text as HTML lines, coloured when the language is known
  const L = LANGS[lang]; if (!L || text.length > 500000) return String(text).split("\n").map(esc); // big files stay plain
  try { L.re ||= new RegExp(L.tok.map(([, p]) => `(${p})`).join("|") + `|([A-Za-z_$][\\w$]*)|(${NUM})`, L.ci ? "gmi" : "gm"); } catch { L.re = null; } // an engine without lookbehind: plain text
  const re = L.re; if (!re) return String(text).split("\n").map(esc);
  const word = L.tok.length + 1, wrap = (cls, w) => w.split("\n").map((p) => (p ? `<span class="tk-${cls}">${esc(p)}</span>` : "")).join("\n");
  let out = "", last = 0, prev = "", m; re.lastIndex = 0;
  while ((m = re.exec(text))) {
    if (!m[0]) { re.lastIndex++; continue; }
    out += esc(text.slice(last, m.index)); last = re.lastIndex;
    let i = 1; while (m[i] === undefined) i++;
    let cls = i < word ? L.tok[i - 1][0] : i === word ? null : "n";
    if (i === word) { const w = L.ci ? m[0].toLowerCase() : m[0]; cls = L.def?.has(prev) ? "f" : L.kw.has(w) ? "k" : L.bi.has(w) ? "b" : null; prev = w; } else prev = "";
    out += cls ? wrap(cls, m[0]) : esc(m[0]);
  }
  return (out + esc(text.slice(last))).split("\n");
}
// A file (or the lines from..to of it) with line numbers and colours; hl = [first, last] line to mark.
function codeHtml(text, path, o = {}) {
  const lines = hlLines(text, langOf(path, text)), to = Math.min(o.to || lines.length, lines.length);
  let h = ""; for (let i = o.from || 1; i <= to; i++) { // hl: the lines a box stands for; marks: line ranges a PR changed
    const m = o.marks || [], del = m.some(([a, b]) => a === b && a % 1 && Math.floor(a) === i); // [n.5, n.5]: lines deleted after line n
    const c = `${o.hl && i >= o.hl[0] && i <= o.hl[1] ? "hl" : ""}${m.some(([a, b]) => a !== b || a % 1 === 0 ? i >= a && i <= b : false) ? " chg" : ""}${del ? " del" : ""}`.trim();
    h += `<div id="L${i}"${c ? ` class="${c}"` : ""}><i>${i}</i>${lines[i - 1] || " "}</div>`;
  }
  return `<div class="code">${h}</div>`;
}
async function fileHtml(st) {
  const href = st.href, sha = href.match(/^(?:[\w-]+:)?commit:([0-9a-f]{6,40})/), sib = href.match(sibRe());
  if (sha) { const r = await fetch("/api/commit/" + sha[1]); return viewHead("commit", sha[1], "") + `<pre class="plain">${esc(await r.text())}</pre>`; }
  if (sib) {
    const r = await fetch(`/${sib[1]}/` + href.slice(sib[0].length).replace(/^\/+/, "").replace(/[#:].*$/, "")), t = await r.text();
    return viewHead(`${sib[1]} repo file`, href, "") + (r.ok && /\.md(#|$)/.test(href) ? `<div class="md">${mdToHtml(t)}</div>` : r.ok ? codeHtml(t, href.replace(/[#:].*$/, "")) : `<p class="muted">${esc(t)}</p>`);
  }
  const c = parseCode(href), line = st.line || c.line;
  if (/\/$/.test(c.path)) return dirHtml({ path: c.path });
  const r = await fetch("/repo/" + c.path);
  if (!r.ok && !/\.[\w-]+$/.test(c.path)) return dirHtml({ path: c.path }); // a folder
  const t = await r.text(), gh = ghUrl(c.path, line);
  if (line && !st.line) st.line = line; // scroll target for showState
  const fl = r.ok && /\.(py|java)$/.test(c.path) ? ` <a href="#" data-flow="${esc(c.path)}"${line ? ` data-line="${+line}"` : ""}><b>ƒ</b> ${line ? "inside this function" : "functions"}</a>` : "";
  const isMd = r.ok && /\.(md|markdown)$/i.test(c.path), view = isMd && (st.raw != null ? !st.raw : !line); // Markdown reads as a page (a link to a line shows the source there); "source" toggles
  const toggle = isMd ? ` <a href="#" data-mdsrc="${esc(c.path)}" data-raw="${view ? 1 : ""}" data-line="${+line || ""}">${view ? "source" : "preview"}</a>` : "";
  return viewHead("file", c.path + (line ? ":" + line : ""), (gh ? `<a href="${esc(gh)}" target="_blank" rel="noopener">GitHub ↗</a>` : "") + fl + toggle)
    + (!r.ok ? `<p class="muted">${esc(t)}</p>` : view ? `<div class="md">${mdToHtml(t)}</div>` : codeHtml(t, c.path));
}
async function dirHtml(st) {
  const p = String(st.path).replace(/\/+$/, ""), gh = ghUrl(p + "/");
  const r = await fetch("/repo-dir/" + p.split("/").map(encodeURIComponent).join("/"));
  let d = null; try { d = r.ok ? await r.json() : null; } catch { d = null; }
  const up = p.includes("/") ? `<div class="dirent"><a href="#" data-dir="${esc(p.split("/").slice(0, -1).join("/"))}">📁 ..</a></div>` : "";
  const rows = d ? (d.entries || []).map((x) => x.type === "dir" ? `<div class="dirent"><a href="#" data-dir="${esc(p + "/" + x.name)}">📁 ${esc(x.name)}/</a></div>`
    : `<div class="dirent"><a href="#" data-ref="${esc(p + "/" + x.name)}">📄 ${esc(x.name)}</a> <span class="muted small">${x.size != null ? (x.size > 2048 ? Math.round(x.size / 1024) + " KB" : x.size + " B") : ""}</span></div>`).join("") : "";
  return viewHead("folder", p + "/", gh ? `<a href="${esc(gh)}" target="_blank" rel="noopener">GitHub ↗</a>` : "")
    + (!d ? `<p class="muted">Folder not viewable (missing, outside the repo, or the server has no /repo-dir/).</p>` : up + (rows || '<p class="muted">empty</p>'));
}
function refreshDrawer() {
  if (S.dstate?.kind !== "item") return;
  const a = S.drawer; if (!a) return; const e = S.ent[a]; if (!e) return;
  const o = e.obj || {};
  let special = "";
  if (e.type === "story") {
    special = `<p>${md(o.summary)}</p>${o.now ? `<div class="card now-box"><h4>Now</h4>${md(o.now)}</div>` : ""}${o.next ? `<div class="section"><h4>Next</h4>${md(o.next)}</div>` : ""}
      <div class="section"><a href="#/stories/${esc(o.id)}">Open the full story timeline →</a></div>`;
  }
  if (e.type === "story step") {
    special = `${o.why ? `<div class="why"><b>Why:</b> ${md(o.why)}</div>` : ""}<div class="section"><a href="#/stories/${esc(e.story)}" data-flash="${esc(o.id)}">Show in story timeline →</a></div>`;
  }
  if (window.drawerSpecial) special += window.drawerSpecial(e) || "";
  if (e.flowCode) special += `<div class="section" id="flowcode"><span class="muted small">Reading the code…</span></div>`;
  const skip = ["id", "title", "name", "refs", "status", "steps", "summary", "now", "next", "why", "_file", "text", "_frame", "_node", "code", "fn"];
  const rel = (S.rel[a] || []).map((r) => S.ent[r.to] ? `<div><span class="muted small" style="display:inline-block;min-width:92px">${esc(r.label)}</span> <a href="#" ${open(r.to)}>${esc(S.ent[r.to].title)}</a> <span class="muted small">${esc(S.ent[r.to].type)}</span> ${pill(S.ent[r.to].status)}</div>` : "").join("");
  const thr = (S.byAnchor[a] || []);
  const code = codeLinks(a);
  $("#drawer-body").innerHTML = `
    <div class="muted small">${esc(e.type)} · <span class="mono">${esc(a)}</span> ${fromPill(o)}</div>
    <h2>${esc(e.title)} ${pill(e.status)} ${e.priority ? ppill(e.priority) : ""}</h2>
    ${code.length ? `<div class="codelinks">${code.slice(0, 6).map((c) => { const gh = ghUrl(c.path, c.line);
      return `<div><a href="#" data-codepath="${esc(c.path)}" data-line="${c.line || ""}"><b>&lt;/&gt;</b> ${esc(c.path)}${c.line ? ":" + c.line : ""}</a>${gh ? ` <a class="muted small" href="${esc(gh)}" target="_blank" rel="noopener">GitHub ↗</a>` : ""}${hasPy(a) && c === code[0] ? ` <a href="#" class="small" ${flowAttrs(a)}><b>ƒ</b> ${o.fn ? "inside " + esc(o.fn.split(".").pop()) + "()" : "inside"}</a> <a href="#" class="small" data-xopen="${esc(a)}" title="the same function as a flowchart, opened in place in Explore">⤢ flowchart</a>` : ""}</div>`; }).join("")}</div>` : ""}
    ${special}
    ${fieldsHtml(o, skip)}
    ${asList(o.refs).length ? `<div class="section"><h4>Sources</h4><div class="refs">${asList(o.refs).map(refHtml).join("")}</div></div>` : ""}
    ${rel ? `<div class="section"><h4>Related</h4>${rel}</div>` : ""}
    <div class="section"><h4>Comments (${thr.length})</h4>${thr.map((t) => threadHtml(t, false)).join("")}${composerHtml(a, e.title)}</div>`;
  if (e.flowCode) showFlowCode(a, e.flowCode);
}
// A box inside a function (explore.js loadInside): its function's code under the details, the box's own lines marked and
// scrolled to, so clicking down a flowchart walks the code beside it.
const repoFiles = new Map(); // path (@branch) → Promise<text|null>, for this page view
const codeKey = (path, ref) => (ref ? path + "@" + ref : path);
async function showFlowCode(a, fc) {
  const key = codeKey(fc.path, fc.ref);
  if (!repoFiles.has(key)) repoFiles.set(key, fetch("/repo/" + fc.path + (fc.ref ? "?ref=" + encodeURIComponent(fc.ref) : "")).then((r) => (r.ok ? r.text() : null)).catch(() => null));
  const t = await repoFiles.get(key), box = $("#flowcode");
  if (t == null) repoFiles.delete(key); // try again next time
  if (S.drawer !== a || !box) return; // the drawer moved on
  const where = `${esc(fc.path)}${fc.to ? `:${+fc.from}–${+fc.to}` : ""}`;
  box.innerHTML = t == null ? `<span class="muted small">Can't read ${esc(fc.path)}${fc.ref ? " on " + esc(fc.ref) : ""}.</span>`
    : `<div class="flowcode-h muted small">${fc.name ? esc(fc.name) + "() · " : ""}${fc.ref ? `${where} on <code>${esc(fc.ref)}</code>${fc.marks?.length ? ' · <span class="chg-key">changed lines</span>' : ""}`
      : `<a href="#" data-codepath="${esc(fc.path)}" data-line="${+(fc.hl || [fc.from])[0]}">${where}</a>`}</div>`
      + codeHtml(t, fc.path, { from: fc.from, to: fc.to, hl: fc.hl, marks: fc.marks });
  const ln = box.querySelector(".hl") || box.querySelector(".chg, .del"), dr = $("#drawer");
  if (ln && S.flowScrolled !== a) S.flowScrolled = a, dr.scrollTop += ln.getBoundingClientRect().top - dr.getBoundingClientRect().top - dr.clientHeight / 3;
}

// -------------------------------------------------------------------------------------------- views
const curView = () => hashParts().path.split("/")[0] || "overview";
const curParam = () => decodeURIComponent(hashParts().path.split("/").slice(1).join("/") || "");
function nav() {
  const counts = { models: items("models").length, data: items("data").length, stories: items("stories").length, experiments: items("experiments").length,
    decisions: items("decisions").length, loose: items("loose_ends").filter((x) => x.status !== "done").length, docs: items("docs").length || "",
    branches: (S.data?.branches?.items || []).filter((b) => /active|idle/.test(b.state)).length || "", tickets: (S.data?.linear?.items || []).filter((t) => t.state_type === "started").length || "", cloud: window.atlasCloud?.count() || "" };
  const dataDir = S.data?._scope ? S.data._scope.data_dir : "dashboard/data";
  $("#sidebar").innerHTML = VIEWS.map(([id, ico, label]) => `${id === "stories" || id === "comments" ? '<div class="sep"></div>' : ""}<a href="#/${id}" id="nav-${id}" class="${curView() === id ? "on" : ""}"><span class="ico">${ico}</span>${label}<span class="cnt">${counts[id] ?? ""}</span></a>`).join("")
    + `<div class="sep"></div><div class="muted small" style="padding:4px 10px">Data: ${dataDir ? `<code>${esc(dataDir)}/</code>` : "none at this level"}<br>Schema: <a href="#" data-ref="dashboard/SCHEMA.md">SCHEMA.md</a><br><a href="#" data-ref="dashboard/README.md">How to update</a></div>`;
}
function render() {
  if (window.mapCleanup) window.mapCleanup();
  if (window.exploreCleanup) window.exploreCleanup();
  document.body.classList.toggle("view-map", curView() === "map" || curView() === "explore");
  if (S.cy) { S.cy.destroy(); S.cy = null; } const tipEl = $("#cy-tip"); if (tipEl) tipEl.style.display = "none";
  nav(); loadComments();
  const v = curView(), fn = VIEWS_FN[v] || VIEWS_FN.overview;
  $("#main").innerHTML = ""; fn(curParam());
  const a = safeDecode(hashParts().anchor || ""); // reopen the hash's item unless the drawer already shows it (or a file it linked)
  if (a && S.ent[a] && !(S.dstate && (a.startsWith("doc:") || S.dstate.kind !== "item" || S.dstate.id === a))) openAnchor(a);
  window.scrollTo(0, 0);
}
const head = (title, sub, anchor = null) => `<div class="page-head"><div><h1>${esc(title)} ${anchor ? cnt(anchor) : ""}</h1>${sub ? `<p>${sub}</p>` : ""}</div></div>`;

const VIEWS_FN = {};

// ---- overview
VIEWS_FN.overview = () => {
  const m = S.data.meta || {}, arch = S.data.architecture || {};
  const kpis = (m.kpis || []).map((k) => `<div class="card kpi click" style="--c:${({ ok: "var(--ok)", warn: "var(--warn)", bad: "var(--bad)" })[k.status] || "var(--info)"}" ${open("kpi:" + k.id)}>
     <div class="l">${esc(k.label)} ${cnt("kpi:" + k.id)}</div><div class="v">${esc(k.value)}</div><div class="t">${k.target ? "target " + esc(k.target) : "&nbsp;"}</div></div>`).join("");
  const stack = (arch.stages || []).slice().sort((a, b) => (a.order ?? 99) - (b.order ?? 99)).map((s) => {
    const deployed = items("models").filter((x) => x.stage === s.id && norm(x.status) === "deployed");
    const engines = (s.engines || []).filter((e) => /primary/.test(e.role || ""));
    const chips = deployed.length ? deployed.map((x) => `<span class="chip" ${open("model:" + x.id)}>${esc(S.ent["model:" + x.id].title)}</span>`).join("")
      : engines.map((e) => e.model && S.ent["model:" + e.model] ? `<span class="chip" ${open("model:" + e.model)}>${esc(S.ent["model:" + e.model].title)}</span>` : `<span class="chip">${esc(e.name)}</span>`).join("");
    return `<tr class="click" ${open("stage:" + s.id)}><td><b>${esc(s.name)}</b> ${s.required ? '<span class="muted small">required</span>' : '<span class="muted small">optional</span>'} ${cnt("stage:" + s.id)}</td><td>${chips || '<span class="muted">—</span>'}</td></tr>`;
  }).join("");
  const byStatus = {}; items("models").forEach((x) => (byStatus[norm(x.status)] = (byStatus[norm(x.status)] || 0) + 1));
  const loose = items("loose_ends").filter((x) => x.status !== "done" && /P0|P1/.test(x.priority || "")).sort((a, b) => (a.priority || "").localeCompare(b.priority || ""));
  const stories = items("stories").map((st) => `<div class="card click" ${open("story:" + st.id)}><h3>${esc(st.title)} ${pill(st.status)} ${fromPill(st)} ${cnt("story:" + st.id)}</h3><div class="sub">${md(st.now || st.summary || "")}</div></div>`).join("");
  const nowNext = (m.now || []).length + (m.next || []).length;
  const kids = S.scopes.filter((s) => s.parent === S.scope);
  $("#main").innerHTML = `${head(S.cfg.title, md(m.headline || ""))}
    ${m.updated || m.commit ? `<div class="muted small" style="margin:-8px 0 14px">updated ${esc(m.updated || "?")}${m.commit ? ` · commit <a href="#" data-ref="commit:${esc(m.commit)}"><code>${esc(m.commit)}</code></a>` : ""}</div>` : ""}
    ${(S.data.map?.frames || []).length ? `<a class="card click mapcta" href="#/map/overview">
      <span style="font-size:34px">▦</span><span><b style="font-size:16px;color:var(--fg)">Architecture map — walk through every component</b><br><span class="muted">${S.data.map.frames.length} frames: the whole system on one page, one frame per area, opened-up drill-downs · ▶ guided walk-throughs · loose ends pinned where they live</span></span><span class="spacer"></span><span class="btn primary">Open the map →</span></a>` : ""}
    ${kpis ? `<div class="grid g4">${kpis}</div>` : ""}
    ${kids.length ? `<h2 style="margin-top:18px">Levels below</h2><div class="grid g3">${kids.map(levelCard).join("")}</div>` : ""}
    ${nowNext || stack ? `<div class="grid g2" style="margin-top:14px">
      ${nowNext ? `<div class="card"><h3>Now</h3><ul class="clean">${(m.now || []).map((x) => `<li>${md(x)}</li>`).join("")}</ul>
        <h3 style="margin-top:12px">Next</h3><ol class="clean">${(m.next || []).map((x) => `<li>${md(x)}</li>`).join("")}</ol></div>` : ""}
      ${stack ? `<div class="card"><h3>Deployed stack <span class="muted small">— what runs by default, stage by stage</span></h3><table class="t">${stack}</table>
        <div class="legend" style="margin-top:10px">${Object.entries(byStatus).map(([k, v]) => `<span><i style="background:${STATUS_COLOR[k] || "#666"}"></i>${v} ${esc(k)}</span>`).join("")} <a href="#/models">all models →</a></div></div>` : ""}
    </div>` : ""}
    <div class="card" id="live-review" style="margin-top:14px"></div>
    ${(m.milestones || []).length ? `<h2 style="margin-top:22px">Milestones</h2><div id="ms"></div>` : ""}
    ${stories ? `<h2 style="margin-top:22px">Story arms</h2><div class="grid g3">${stories}</div>` : ""}
    <div class="grid g2" style="margin-top:22px">
      <div class="card"><h3>Top loose ends (P0/P1) <a class="small" href="#/loose">all →</a></h3>${loose.slice(0, 12).map((x) => `<div class="click" style="padding:4px 0;cursor:pointer" ${open("loose:" + x.id)}>${ppill(x.priority)} ${esc(x.title)} <span class="muted small">${esc(x.kind || "")} · ${esc(x.area || "")}</span> ${fromPill(x)} ${cnt("loose:" + x.id)}</div>`).join("") || '<span class="muted">none</span>'}</div>
      <div class="card"><h3>Recent commits</h3><div id="gitlog" class="small muted">loading…</div></div>
    </div>
    <div class="grid g2" style="margin-top:14px">${(m.locations || []).length ? `<div class="card"><h3>Where things live</h3>${m.locations.map((l) => `<div style="margin:4px 0"><b>${esc(l.label)}</b> — ${linkify(l.path)} ${l.notes ? `<span class="muted small">${md(l.notes)}</span>` : ""}</div>`).join("")}</div>` : ""}
      <div class="card"><h3>Open comments <a class="small" href="#/comments">inbox →</a></h3>${S.threads.filter((t) => t.status === "open").slice(-6).reverse().map((t) => threadHtml(t, true)).join("") || '<span class="muted">No open comments. Click any item, then write in the drawer.</span>'}</div></div>`;
  if ($("#ms")) $("#ms").innerHTML = milestonesHtml(m.milestones || []); liveReview($("#live-review"));
  fetch("/api/git").then((r) => r.json()).then((g) => { $("#gitlog").innerHTML = (Array.isArray(g) ? g : []).slice(0, 14).map((c) => `<div><a href="#" data-ref="commit:${c.sha}"><code>${c.sha}</code></a> <span class="muted">${c.date}</span> <span style="color:var(--fg2)">${esc(c.subject)}</span></div>`).join("") || "none at this level"; }).catch(() => { $("#gitlog").textContent = "—"; });
};
function levelCard(s) { // a child level, from its own scope.json + meta.json only (/api/scopes): click to switch to it
  const m = s.summary || {};
  return `<div class="card click level" data-scope="${esc(s.id)}" title="Open this level">
    <h3>${esc(s.title)}${m.open_loose ? ` <span class="pill p-P1" title="open loose ends at this level">⚑ ${m.open_loose}</span>` : ""}</h3>
    <div class="muted small mono">${esc(s.id)}/${m.updated ? " · updated " + esc(m.updated) : ""}</div>
    ${m.headline ? `<div class="sub" style="margin-top:4px">${md(m.headline)}</div>` : ""}
    ${(m.now || []).length ? `<h4 style="margin-top:10px">Now</h4><ul class="clean small">${m.now.map((x) => `<li>${md(x)}</li>`).join("")}</ul>` : ""}
    ${(m.next || []).length ? `<h4 style="margin-top:8px">Next</h4><ul class="clean small">${m.next.map((x) => `<li>${md(x)}</li>`).join("")}</ul>` : ""}
    ${(m.kpis || []).length ? `<div class="small" style="margin-top:6px">${m.kpis.slice(0, 4).map((k) => `<span class="chip">${esc(k.label)}: <b>${esc(k.value)}</b></span>`).join("")}</div>` : ""}
    ${(s.children || []).length ? `<div class="muted small" style="margin-top:6px">${s.children.length} level${s.children.length > 1 ? "s" : ""} below</div>` : ""}</div>`;
}
async function liveReview(el) {
  if (!el) return; if (!S.cfg.review) { el.remove(); return; }
  try {
    const r = await fetch("/api/review-progress"); const p = await r.json(); if (!r.ok) throw new Error(p.error);
    const pct = (d, n) => (n ? Math.round((100 * d) / n) : 0);
    el.innerHTML = `<h3>Review session — live <span class="pill s-active">${p.done}/${p.total} · ${pct(p.done, p.total)}%</span></h3>
      <div class="bar" style="margin:6px 0 10px"><i style="width:${pct(p.done, p.total)}%"></i></div>
      ${Object.entries(p.sections || {}).map(([k, s]) => `<div class="small" style="display:grid;grid-template-columns:1fr 80px 140px 70px;gap:8px;align-items:center;margin:3px 0"><span>${esc(k)}</span><span class="muted mono">${s.done}/${s.items}</span><div class="bar"><i style="width:${pct(s.done, s.items)}%"></i></div><span class="muted small">${Math.round(s.est_min_left || 0)} min</span></div>`).join("")}
      <div class="muted small" style="margin-top:6px">~${Math.round(p.est_min_left || 0)} min left · session ${esc(p.session?.id || "")} · ${p.session?.actions ?? 0} actions · from the review UI</div>`;
  } catch (e) { el.innerHTML = `<h3>Review session — live</h3><span class="muted small">Review UI not reachable. ${esc(e.message || "")}</span>`; }
}
function milestonesHtml(ms) {
  return `<div style="display:flex;gap:10px;overflow-x:auto;padding-bottom:6px">${ms.map((x) => `<div class="card click" style="min-width:220px;max-width:280px;border-top:3px solid ${STATUS_COLOR[norm(x.status)] || "#555"}" ${open("milestone:" + x.id)}>
    <div class="muted small mono">${esc(x.date || "")}</div><b>${esc(x.title)}</b> ${cnt("milestone:" + x.id)}<div class="small" style="color:var(--fg2);margin-top:4px">${md((x.summary || "").slice(0, 220))}${(x.summary || "").length > 220 ? "…" : ""}</div></div>`).join("")}</div>`;
}

// ---- cytoscape helpers
const CY_STYLE = [
  { selector: "node", style: { "background-color": "data(color)", color: "#d7dee7", "font-size": 11, "text-wrap": "wrap", "text-max-width": 140,
    "text-valign": "bottom", "text-margin-y": 5, width: 22, height: 22, "border-width": 2, "border-color": "#0b0f14", "text-outline-color": "#0b0f14", "text-outline-width": 2 } },
  { selector: "node[label]", style: { label: "data(label)" } }, { selector: "node[size]", style: { width: "data(size)", height: "data(size)" } },
  { selector: "node[shape]", style: { shape: "data(shape)" } },
  { selector: "node.box", style: { shape: "round-rectangle", width: 168, height: 50, "text-max-width": 156, "text-valign": "center", "text-margin-y": 0, "background-color": "#151b23", "border-color": "data(color)", "border-width": 2, "font-size": 12 } },
  { selector: "node.hub", style: { "font-size": 15, "font-weight": 700, "text-valign": "center", "text-margin-y": 0, color: "#fff" } },
  { selector: "node.dim", style: { opacity: 0.15 } }, { selector: "edge.dim", style: { opacity: 0.05 } },
  { selector: "node:selected", style: { "border-color": "#7aa2ff", "border-width": 3 } },
  { selector: "edge", style: { width: 1.4, "line-color": "data(color)", "target-arrow-color": "data(color)", "target-arrow-shape": "triangle", "curve-style": "bezier", "arrow-scale": 0.8, opacity: 0.75,
    "font-size": 9, color: "#8b98a7", "text-rotation": "autorotate", "text-outline-color": "#0b0f14", "text-outline-width": 2, "text-opacity": 0 } },
  { selector: "edge.show, edge:selected", style: { "text-opacity": 1, opacity: 1, width: 2.4, "z-index": 9 } },
  { selector: "edge[label]", style: { label: "data(label)" } },
  { selector: "edge.dashed", style: { "line-style": "dashed" } }, { selector: "edge.faint", style: { opacity: 0.22, "target-arrow-shape": "none" } },
];
function mountCy(el, elements, layout) {
  S.cy = cytoscape({ container: el, elements, style: CY_STYLE, layout, minZoom: 0.1, maxZoom: 3 });
  S.cy.on("mouseover", "edge", (ev) => ev.target.addClass("show")); S.cy.on("mouseout", "edge", (ev) => ev.target.removeClass("show"));
  S.cy.on("mouseover", "node", (ev) => ev.target.connectedEdges().addClass("show")); S.cy.on("mouseout", "node", (ev) => ev.target.connectedEdges().removeClass("show"));
  S.cy.on("tap", "node", (ev) => { const a = ev.target.data("anchor"); if (a) openDrawer(a); });
  const tip = $("#cy-tip") || Object.assign(document.body.appendChild(document.createElement("div")), { id: "cy-tip" });
  tip.style.display = "none";
  S.cy.on("mouseover", "node", (ev) => { const e = S.ent[ev.target.data("anchor")]; if (!e) return; tip.innerHTML = `<b>${esc(e.title)}</b><br><span class="muted">${esc(e.type)}</span> ${pill(e.status)}${e.obj?.count ? `<br><span class="muted">${esc(e.obj.count)}</span>` : ""}`; tip.style.display = "block"; });
  S.cy.on("mousemove", (ev) => { if (!ev.originalEvent) return; tip.style.left = ev.originalEvent.clientX + 14 + "px"; tip.style.top = ev.originalEvent.clientY + 12 + "px"; });
  S.cy.on("mouseout", "node", () => (tip.style.display = "none"));
  return S.cy;
}
const scol = (s) => STATUS_COLOR[norm(s)] || "#6e7681";

// ---- pipeline
VIEWS_FN.pipeline = () => {
  const arch = S.data.architecture || {};
  const stages = (arch.stages || []).slice().sort((a, b) => (a.order ?? 99) - (b.order ?? 99));
  $("#main").innerHTML = `${head("Pipeline, data flow & run modes", "Stages in execution order with the data that passes between them. Toggle engines to see each stage's primary / fallback / optional engines and the model behind them. Click anything for details, fallback chains and failure semantics.")}
    <div class="toolbar"><div class="seg" id="pl-eng"><button data-v="0" class="on">Stages</button><button data-v="1">+ Engines & fallbacks</button></div>
      <div class="seg" id="pl-dir"><button data-v="TB" class="on">↓</button><button data-v="LR">→</button></div>
      <div class="legend"><span><i style="background:#3fb950"></i>required</span><span><i style="background:#58a6ff"></i>optional</span><span><i style="background:#d29922"></i>fallback</span><span>— data · ┄ control/optional · hover a node to read its edges</span></div></div>
    <div id="cy" class="graph"></div>
    <h2 style="margin-top:22px">Fallback chains & failure semantics</h2>
    <div class="grid g3">${stages.map((s) => `<div class="card click" ${open("stage:" + s.id)}><h3>${esc(s.name)} ${s.required ? pill("required") : '<span class="pill s-info">optional</span>'} ${cnt("stage:" + s.id)}</h3>
      <div class="sub">${md(s.summary || "")}</div>
      ${(s.fallbacks || []).length ? `<h4 style="margin-top:8px">Fallbacks</h4><ol class="clean small">${s.fallbacks.map((f) => `<li>${md(f)}</li>`).join("")}</ol>` : ""}
      ${s.failure ? `<div class="small" style="margin-top:6px"><span class="muted">on failure:</span> ${md(s.failure)}</div>` : ""}</div>`).join("")}</div>
    <h2 style="margin-top:22px">Engine modes</h2>
    <div class="grid g3">${(arch.engine_modes || []).map((x) => `<div class="card click" ${open("engine-mode:" + x.id)}><h3>${esc(x.name)} ${cnt("engine-mode:" + x.id)}</h3><div class="sub">${md(x.summary || "")}</div>${(x.routes || []).length ? `<ul class="clean small">${x.routes.map((r) => `<li>${md(r)}</li>`).join("")}</ul>` : ""}</div>`).join("")}</div>
    <h2 style="margin-top:22px">Ways to run things</h2>
    <table class="t"><tr><th>Mode</th><th>Command</th><th>When</th></tr>${(arch.modes || []).map((x) => `<tr class="click" ${open("mode:" + x.id)}><td><b>${esc(x.name)}</b> ${cnt("mode:" + x.id)}</td><td><code>${esc(x.command || "")}</code></td><td class="small">${md(x.when || x.notes || "")}</td></tr>`).join("")}</table>
    <h2 style="margin-top:22px">Supporting components</h2>
    <div class="grid g4">${(arch.components || []).map((c) => `<div class="card click" ${open("component:" + c.id)}><b>${esc(c.name)}</b> ${pill(c.status)} ${cnt("component:" + c.id)}<div class="muted small">${esc(c.kind || "")} · <code>${esc(c.path || "")}</code></div><div class="sub small">${md(c.summary || "")}</div></div>`).join("")}</div>`;
  let withEng = false, dir = "TB";
  const draw = () => {
    if (S.cy) S.cy.destroy();
    const els = stages.map((s) => ({ data: { id: "s_" + s.id, anchor: "stage:" + s.id, label: s.name, color: s.required ? "#3fb950" : "#58a6ff" }, classes: "box" }));
    const ids = new Set(stages.map((s) => s.id));
    (arch.flows || []).forEach((f, i) => { if (ids.has(f.from) && ids.has(f.to)) els.push({ data: { id: "f" + i, source: "s_" + f.from, target: "s_" + f.to, label: (f.label || "").slice(0, 40), color: f.kind === "fallback" ? "#d29922" : "#5b6b7d" }, classes: /control|optional|fallback/.test(f.kind || "") ? "dashed" : "" }); });
    if (withEng) stages.forEach((s) => (s.engines || []).forEach((e, j) => {
      const id = `e_${s.id}_${j}`; const m = e.model && S.ent["model:" + e.model];
      const role = e.role || "";
      els.push({ data: { id, anchor: m ? "model:" + e.model : "stage:" + s.id, label: `${e.name}${role ? "\n(" + role + ")" : ""}`, color: /fallback/.test(role) ? "#d29922" : /primary/.test(role) ? scol(m?.status || "deployed") : "#8b949e", size: 16 } });
      els.push({ data: { id: id + "_x", source: "s_" + s.id, target: id, label: "", color: "#3a4655" }, classes: "dashed faint" });
    }));
    mountCy($("#cy"), els, { name: "dagre", rankDir: dir, nodeSep: 30, rankSep: withEng ? 90 : 70, padding: 20 });
  };
  draw();
  $("#pl-eng").onclick = (ev) => { const b = ev.target.closest("button"); if (!b) return; withEng = b.dataset.v === "1"; $("#pl-eng").querySelectorAll("button").forEach((x) => x.classList.toggle("on", x === b)); draw(); };
  $("#pl-dir").onclick = (ev) => { const b = ev.target.closest("button"); if (!b) return; dir = b.dataset.v; $("#pl-dir").querySelectorAll("button").forEach((x) => x.classList.toggle("on", x === b)); draw(); };
};

// ---- mind map: see work.js (Work map)

// ---- stories
VIEWS_FN.stories = (param) => {
  const list = items("stories"); const st = list.find((s) => s.id === param) || list[0];
  if (!st) { $("#main").innerHTML = head("Stories", "No stories yet."); return; }
  $("#main").innerHTML = `${head("Stories — the arms of the project", "Each arm is the history of one effort: where it started, what we saw, why we decided what we did, and where it stands now. The chart shows every arm on one time axis (click a dot).")}
    <div class="swim" id="swim"></div>
    <div class="story-layout"><div class="story-list">${list.map((s) => `<a href="#/stories/${esc(s.id)}" class="${s === st ? "on" : ""}">${esc(s.title)} ${fromPill(s)} ${cnt("story:" + s.id)}<div>${pill(s.status)} <span class="n">${(s.steps || []).length} steps</span></div></a>`).join("")}</div>
    <div>${storyHtml(st)}</div></div>`;
  $("#swim").innerHTML = swimlane(list, st.id);
  const fl = sessionStorage.getItem("atlas.flash"); if (fl) { sessionStorage.removeItem("atlas.flash"); const el = document.getElementById("step-" + fl); if (el) { el.scrollIntoView({ block: "center" }); el.querySelector(".card")?.classList.add("flash"); } }
};
function storyHtml(st) {
  const steps = (st.steps || []).slice();
  return `<div class="card" style="margin-bottom:14px"><h2>${esc(st.title)} ${pill(st.status)} ${fromPill(st)} ${cnt("story:" + st.id)} <button class="btn small" ${open("story:" + st.id)}>💬 comment on this arm</button></h2>
      <p style="color:var(--fg2)">${md(st.summary || "")}</p>
      <div class="grid g2">${st.now ? `<div class="card now-box"><h4>Where we are now</h4>${md(st.now)}</div>` : ""}${st.next ? `<div class="card"><h4>Next</h4>${md(st.next)}</div>` : ""}</div>
      ${asList(st.refs).length ? `<div class="refs" style="margin-top:8px">${asList(st.refs).map(refHtml).join("")}</div>` : ""}</div>
    <div class="timeline">${steps.map((p) => {
      const a = `step:${st.id}/${p.id}`; const br = p.branch && p.branch !== "main";
      const c = scol(p.outcome === "n/a" ? "reference" : p.outcome);
      return `<div class="tl-step ${br ? "branch" : ""}" id="step-${esc(p.id)}"><div class="tl-date">${esc(p.date || "")}</div><div class="tl-rail"><div class="tl-dot" style="--c:${c}">${KIND_ICON[p.kind] || "•"}</div></div>
        <div class="tl-card" data-branch="${esc(p.branch || "")}"><div class="card click" ${open(a)}>
          <div class="head"><span class="kind m-date">${esc(p.date || "")}</span><span class="kind">${esc(p.kind || "")}</span><b>${esc(p.title)}</b>${pill(p.outcome)} ${cnt(a)}</div>
          ${p.detail ? `<div class="detail">${md(p.detail)}</div>` : ""}
          ${p.why ? `<div class="why"><b>Why:</b> ${md(p.why)}</div>` : ""}
          ${p.result ? `<div class="result"><span class="muted">Result:</span> ${md(p.result)}</div>` : ""}
          <div style="margin-top:4px">${asList(p.models).map((m) => S.ent["model:" + m] ? `<span class="chip" ${open("model:" + m)}>▣ ${esc(S.ent["model:" + m].title)}</span>` : `<span class="chip">▣ ${esc(m)}</span>`).join("")}
            ${asList(p.experiments).map((x) => S.ent["exp:" + x] ? `<span class="chip" ${open("exp:" + x)}>⚗ ${esc(S.ent["exp:" + x].title.slice(0, 50))}</span>` : "").join("")}</div>
        </div></div></div>`;
    }).join("")}</div>`;
}
function swimlane(list, sel) {
  // Compressed time axis: only months with activity get width (∝ sqrt(#steps)), empty stretches collapse to a ⋯ break.
  const all = list.flatMap((s) => (s.steps || []).map((p) => dateKey(p.date)).filter(Boolean));
  if (!all.length) return '<span class="muted">no dated steps</span>';
  const mon = (k) => Math.floor(k / 100), cntBy = {};
  all.forEach((k) => (cntBy[mon(k)] = (cntBy[mon(k)] || 0) + 1));
  const months = Object.keys(cntBy).map(Number).sort((a, b) => a - b);
  const W = Math.max(900, ($("#main").clientWidth || 1200) - 40), L = 190, R = 16, rowH = 26, H = list.length * rowH + 40;
  const weights = months.map((m) => 1 + Math.sqrt(cntBy[m]) * 1.6), tot = weights.reduce((a, b) => a + b, 0);
  const start = {}; let acc = L;
  months.forEach((m, i) => { start[m] = [acc, (weights[i] / tot) * (W - L - R)]; acc += start[m][1]; });
  const x = (k) => { const [x0, w] = start[mon(k)]; return x0 + w * (0.08 + 0.84 * (((k % 100) - 1) / 30)); };
  let svg = `<svg width="${W}" height="${H}">`;
  months.forEach((m, i) => {
    const [x0, w] = start[m]; const gap = i > 0 && (m - months[i - 1] > 1 && !(m % 100 === 1 && months[i - 1] % 100 === 12 && Math.floor(m / 100) - Math.floor(months[i - 1] / 100) === 1));
    svg += `<rect x="${x0}" y="18" width="${w}" height="${H - 18}" fill="${i % 2 ? "#121820" : "#0f141b"}"/>`;
    svg += `<text x="${x0 + 4}" y="13">${String(Math.floor(m / 100))}-${String(m % 100).padStart(2, "0")}</text>`;
    if (gap) svg += `<text x="${x0 - 5}" y="${H / 2}" fill="#6b7887" style="font-size:14px">⋯</text><line x1="${x0}" x2="${x0}" y1="18" y2="${H}" stroke="#3a4655" stroke-dasharray="3 3"/>`;
  });
  list.forEach((s, i) => {
    const y = 34 + i * rowH; const ks = (s.steps || []).map((p) => dateKey(p.date)).filter(Boolean);
    svg += `<text x="6" y="${y + 4}" style="cursor:pointer;${s.id === sel ? "fill:#fff;font-weight:600" : ""}" data-go="#/stories/${esc(s.id)}">${esc(s.title.slice(0, 28))}</text>`;
    if (ks.length) svg += `<line x1="${x(Math.min(...ks))}" x2="${x(Math.max(...ks))}" y1="${y}" y2="${y}" stroke="${s.id === sel ? "#4b5d75" : "#2a3442"}" stroke-width="3"/>`;
    (s.steps || []).forEach((p) => { const k = dateKey(p.date); if (!k) return;
      svg += `<circle cx="${x(k)}" cy="${y}" r="${p.kind === "deploy" || p.kind === "decision" ? 6 : 4.5}" fill="${scol(p.outcome)}" stroke="#0b0f14" stroke-width="1.5" style="cursor:pointer" data-step="${esc(s.id)}|${esc(p.id)}"><title>${esc(p.date)} · ${esc(s.title)}: ${esc(p.title)}</title></circle>`; });
  });
  return svg + "</svg>";
}

// ---- models
VIEWS_FN.models = () => {
  const ms = items("models"); const stages = [...new Set(ms.map((m) => m.stage || "other"))];
  const stageName = (id) => S.ent["stage:" + id]?.title || id;
  let fStatus = "all", q = "";
  $("#main").innerHTML = `${head("Model inventory", "Every model we have, per pipeline step — deployed, held, rollback, retired. The chain at the top of each group shows how versions replaced each other.")}
    <div class="toolbar"><div class="seg" id="m-st">${["all", "deployed", "held", "rollback", "retired", "active", "stranded", "reference"].map((s) => `<button data-v="${s}" class="${s === "all" ? "on" : ""}">${s}</button>`).join("")}</div><input id="m-q" placeholder="filter…"></div>
    <div id="m-body"></div>`;
  const draw = () => {
    $("#m-body").innerHTML = stages.map((sg) => {
      const list = ms.filter((m) => (m.stage || "other") === sg && (fStatus === "all" || norm(m.status) === fStatus) && (!q || JSON.stringify(m).toLowerCase().includes(q)))
        .sort((a, b) => (dateKey(b.date) || 0) - (dateKey(a.date) || 0));
      if (!list.length) return "";
      const chain = ms.filter((m) => (m.stage || "other") === sg).sort((a, b) => (dateKey(a.date) || 0) - (dateKey(b.date) || 0))
        .map((m) => `<span class="chip" style="border-color:${scol(m.status)};color:${scol(m.status)}" ${open("model:" + m.id)}>${esc(m.version || m.id)}</span>`).join(" → ");
      return `<div class="group-h"><h2>${esc(stageName(sg))}</h2><span class="muted small">${list.length} models</span></div><div class="small" style="margin-bottom:8px">${chain}</div>
        <table class="t"><tr><th>Model</th><th>Status</th><th>Key metrics</th><th>Where</th><th>Links</th></tr>${list.map((m) => `<tr class="click" ${open("model:" + m.id)}>
          <td><b>${esc(m.name || m.id)}</b> <span class="muted">${esc(m.version || "")}</span> ${cnt("model:" + m.id)}<div class="muted small">${esc(m.arch || "")}${m.date ? " · " + esc(m.date) : ""}</div></td>
          <td>${pill(m.status)}</td>
          <td class="small">${asList(m.metrics).slice(0, 3).map((x) => `<div>${esc(x.name)}: <b>${esc(x.value)}</b> <span class="muted">${esc(x.split || "")}</span></div>`).join("")}</td>
          <td class="small"><code>${esc((m.path || "").slice(0, 60))}</code></td>
          <td class="small">${m.card ? `<a href="#" data-ref="${esc(m.card)}">card</a> ` : ""}${m.report ? `<a href="#" data-ref="${esc(m.report)}">report</a> ` : ""}${m.wandb ? `<a href="${esc(m.wandb)}" target="_blank">W&B↗</a>` : ""}</td></tr>`).join("")}</table>`;
    }).join("") || '<p class="muted">No models match.</p>';
  };
  draw();
  $("#m-st").onclick = (ev) => { const b = ev.target.closest("button"); if (!b) return; fStatus = b.dataset.v; $("#m-st").querySelectorAll("button").forEach((x) => x.classList.toggle("on", x === b)); draw(); };
  $("#m-q").oninput = (e) => { q = e.target.value.toLowerCase(); draw(); };
};

// ---- data
VIEWS_FN.data = (param) => {
  const tab = param || "lineage";
  $("#main").innerHTML = `${head("Data inventory, lineage & labeling", "Where every dataset lives, how raw sources were transformed into crops, labels, gold and synthetic corpora, which models consume them, and how far human labeling has come.")}
    <div class="toolbar"><div class="seg">${["lineage", "inventory", "labeling"].map((t) => `<button data-go="#/data/${t}" class="${t === tab ? "on" : ""}">${t}</button>`).join("")}</div>
    <div class="legend"><span><i style="background:#39c5cf"></i>dataset</span><span><i style="background:#58a6ff;border-radius:0;transform:rotate(45deg)"></i>model</span><span>shape: ● raw · ■ derived · ◆ labels/gold · ⬢ synth</span></div></div><div id="d-body"></div>`;
  const ds = items("data");
  if (tab === "lineage") {
    $("#d-body").innerHTML = `<div id="cy" class="graph"></div>`;
    const shape = (k) => ({ raw: "ellipse", images: "ellipse", external: "ellipse", crops: "round-rectangle", split: "round-rectangle", registry: "round-rectangle", "model-input": "round-rectangle", labels: "diamond", gold: "star", synth: "hexagon" })[k] || "round-rectangle";
    const els = ds.map((x) => ({ data: { id: "data:" + x.id, anchor: "data:" + x.id, label: `${x.name}${x.count ? "\n" + String(x.count).slice(0, 28) : ""}`, color: x.status === "retired" ? "#6e7681" : x.status === "stranded" ? "#f0883e" : x.kind === "gold" ? "#e3b341" : "#39c5cf", size: 26, shape: shape(x.kind) } }));
    const ids = new Set(els.map((e) => e.data.id));
    ds.forEach((x) => asList(x.derived_from).forEach((y) => ids.has("data:" + y) && els.push({ data: { id: `e_${y}_${x.id}`, source: "data:" + y, target: "data:" + x.id, color: "#3d8c96" } })));
    ds.forEach((x) => asList(x.used_by).forEach((y) => { const m = S.ent["model:" + y] ? "model:" + y : null; if (!m) return;
      if (!ids.has(m)) { ids.add(m); els.push({ data: { id: m, anchor: m, label: S.ent[m].title, color: scol(S.ent[m].status), size: 22, shape: "diamond" } }); }
      els.push({ data: { id: `u_${x.id}_${y}`, source: "data:" + x.id, target: m, color: "#4a6ea8" }, classes: "dashed" }); }));
    mountCy($("#cy"), els, { name: "dagre", rankDir: "TB", nodeSep: 24, rankSep: 90, padding: 20 });
    S.cy.style().selector("node").style({ "font-size": 10, "min-zoomed-font-size": 5, "text-max-width": 120 }).update();
  } else if (tab === "inventory") {
    const kinds = [...new Set(ds.map((x) => x.kind || "other"))];
    $("#d-body").innerHTML = kinds.map((k) => `<div class="group-h"><h2>${esc(k)}</h2><span class="muted small">${ds.filter((x) => (x.kind || "other") === k).length}</span></div>
      <table class="t"><tr><th>Dataset</th><th>Count</th><th>Where</th><th>From → used by</th><th>Status</th></tr>${ds.filter((x) => (x.kind || "other") === k).map((x) => `<tr class="click" ${open("data:" + x.id)}>
        <td><b>${esc(x.name)}</b> <span class="muted">${esc(x.version || "")}</span> ${x.pii ? '<span class="pill s-held" title="contains PII — never leaves the machine">PII</span>' : ""} ${cnt("data:" + x.id)}<div class="muted small">${esc(x.format || "")}</div></td>
        <td class="small">${esc(x.count || "")}</td><td class="small"><code>${esc(x.location || "")}</code></td>
        <td class="small">${asList(x.derived_from).map((y) => `<span class="chip" ${S.ent["data:" + y] ? open("data:" + y) : ""}>${esc(y)}</span>`).join("")}${asList(x.used_by).length ? " → " : ""}${asList(x.used_by).map((y) => `<span class="chip" ${S.ent["model:" + y] ? open("model:" + y) : ""}>${esc(y)}</span>`).join("")}</td>
        <td>${pill(x.status)}</td></tr>`).join("")}</table>`).join("");
  } else {
    const lab = S.data.data?.labeling || [];
    $("#d-body").innerHTML = `<div class="card" id="live-review" style="margin-bottom:14px"></div><div class="grid g2">${lab.map((l) => { const tot = (l.sections || []).reduce((a, s) => a + (+s.total || 0), 0), done = (l.sections || []).reduce((a, s) => a + (+s.done || 0), 0);
      return `<div class="card click" ${open("labeling:" + l.id)}><h3>${esc(l.title)} ${pill(l.status)} ${cnt("labeling:" + l.id)}</h3><div class="muted small">${esc(l.date || "")}${tot ? ` · ${done}/${tot} (${Math.round((100 * done) / tot)}%)` : ""}</div>
        ${tot ? `<div class="bar" style="margin:8px 0"><i style="width:${(100 * done) / tot}%"></i></div>` : ""}
        ${(l.sections || []).map((s) => `<div class="small" style="display:grid;grid-template-columns:1fr 90px 120px;gap:8px;align-items:center;margin:3px 0"><span>${esc(s.name)}</span><span class="muted mono">${esc(s.done ?? "?")}/${esc(s.total ?? "?")}</span><div class="bar"><i style="width:${s.total ? (100 * (+s.done || 0)) / s.total : 0}%"></i></div></div>`).join("")}
        ${l.notes ? `<div class="small muted" style="margin-top:6px">${md(l.notes)}</div>` : ""}</div>`; }).join("")}</div>`;
    liveReview($("#live-review"));
  }
};

// ---- performance
function sparkline(hist, w = 90, h = 24) {
  const v = hist.map((p) => +p.value).filter((x) => !isNaN(x)); if (v.length < 2) return "";
  const mn = Math.min(...v), mx = Math.max(...v), r = mx - mn || 1;
  const pts = v.map((y, i) => `${(i / (v.length - 1)) * (w - 4) + 2},${h - 2 - ((y - mn) / r) * (h - 4)}`).join(" ");
  return `<svg class="spark" width="${w}" height="${h}"><polyline points="${pts}" fill="none" stroke="#7aa2ff" stroke-width="1.6"/><circle cx="${pts.split(" ").pop().split(",")[0]}" cy="${pts.split(" ").pop().split(",")[1]}" r="2.5" fill="#7aa2ff"/></svg>`;
}
function lineChart(hist) {
  const pts = hist.filter((p) => !isNaN(+p.value)); if (pts.length < 2) return "";
  const series = {}; pts.forEach((p) => (series[p.metric || "value"] ||= []).push(p));
  const W = 400, H = 150, L = 36, B = 30, all = pts.map((p) => +p.value), mn = Math.min(...all), mx = Math.max(...all), r = mx - mn || 1;
  const cols = ["#7aa2ff", "#3fb950", "#d29922", "#ff7eb6", "#39c5cf", "#b48cff"];
  let s = `<svg width="100%" viewBox="0 0 ${W} ${H}" style="max-width:${W}px"><line x1="${L}" x2="${W - 6}" y1="${H - B}" y2="${H - B}" stroke="#26303c"/>
    <text x="2" y="12" font-size="10" fill="#6b7887">${+mx.toFixed(4)}</text><text x="2" y="${H - B}" font-size="10" fill="#6b7887">${+mn.toFixed(4)}</text>`;
  Object.entries(series).forEach(([name, ps], si) => {
    const xy = ps.map((p, i) => [L + (i / Math.max(1, ps.length - 1)) * (W - L - 14), 8 + (1 - (+p.value - mn) / r) * (H - B - 14)]);
    s += `<polyline points="${xy.map((p) => p.join(",")).join(" ")}" fill="none" stroke="${cols[si % 6]}" stroke-width="1.8"/>`;
    xy.forEach(([x, y], i) => (s += `<circle cx="${x}" cy="${y}" r="3.2" fill="${cols[si % 6]}"><title>${esc(ps[i].label || "")} ${esc(ps[i].date || "")}: ${esc(ps[i].value)} (${esc(name)})</title></circle>`
      + (Object.keys(series).length === 1 ? `<text x="${x}" y="${H - B + 14}" font-size="9" fill="#8b98a7" text-anchor="middle">${esc(String(ps[i].label || ps[i].date || "").slice(0, 12))}</text>` : "")));
  });
  if (Object.keys(series).length > 1) s += Object.keys(series).map((n, i) => `<text x="${L + i * 120}" y="${H - 4}" font-size="10" fill="${cols[i % 6]}">● ${esc(n.slice(0, 18))}</text>`).join("");
  return s + "</svg>";
}
VIEWS_FN.performance = () => {
  const p = S.data.performance || {};
  $("#main").innerHTML = `${head("Performance", "The acceptance criteria and per-component metrics with their history across versions. Hover points for values.")}
    <h2>Acceptance criteria</h2>
    <table class="t"><tr><th>AC</th><th>Metric</th><th>Value</th><th>Target</th><th>Status</th><th>Trend</th></tr>${(p.acceptance || []).map((a) => `<tr class="click" ${open("ac:" + a.id)}>
      <td><b>${esc(a.id.toUpperCase())}</b> ${esc(a.title)} ${cnt("ac:" + a.id)}</td><td class="small">${md(a.metric || "")}</td><td><b>${esc(a.value ?? "")}</b></td><td class="small">${esc(a.target ?? "")}</td><td>${pill(a.status)}</td><td>${sparkline(a.history || [])}</td></tr>`).join("")}</table>
    <h2 style="margin-top:24px">Components</h2>
    <div class="grid g2">${(p.components || []).map((c) => `<div class="card click" ${open("perf:" + c.id)}><h3>${esc(c.name)} ${cnt("perf:" + c.id)}</h3>
      <table class="t small">${asList(c.metrics).map((x) => `<tr><td>${esc(x.name)}</td><td><b>${esc(x.value)}</b></td><td class="muted">${x.target ? "target " + esc(x.target) : ""}</td><td class="muted">${esc(x.split || "")}</td></tr>`).join("")}</table>
      <div style="margin-top:8px">${lineChart(c.history || [])}</div></div>`).join("")}</div>`;
};

// ---- experiments
VIEWS_FN.experiments = () => {
  const xs = items("experiments").slice().sort((a, b) => (dateKey(b.date) || 0) - (dateKey(a.date) || 0));
  const stories = [...new Set(xs.map((x) => x.story).filter(Boolean))];
  let fs = "", fo = "all", q = "";
  $("#main").innerHTML = `${head("Experiments", "Every evaluated attempt — question, result, outcome — with links to the report, the commit and the W&B run when one exists.")}
    <div class="toolbar"><select id="x-s"><option value="">all stories</option>${stories.map((s) => `<option value="${esc(s)}">${esc(S.ent["story:" + s]?.title || s)}</option>`).join("")}</select>
    <div class="seg" id="x-o">${["all", "adopted", "held", "abandoned", "inconclusive", "running"].map((o) => `<button data-v="${o}" class="${o === "all" ? "on" : ""}">${o}</button>`).join("")}</div>
    <input id="x-q" placeholder="filter…"><span class="muted small" id="x-n"></span></div><div id="x-body"></div>`;
  const draw = () => {
    const l = xs.filter((x) => (!fs || x.story === fs) && (fo === "all" || norm(x.outcome) === fo) && (!q || JSON.stringify(x).toLowerCase().includes(q)));
    $("#x-n").textContent = `${l.length} of ${xs.length}`;
    $("#x-body").innerHTML = `<table class="t"><tr><th>Date</th><th>Experiment</th><th>Result</th><th>Outcome</th><th>Links</th></tr>${l.map((x) => `<tr class="click" ${open("exp:" + x.id)}>
      <td class="small mono">${esc(x.date || "")}</td><td><b>${esc(x.title)}</b> ${cnt("exp:" + x.id)}<div class="muted small">${esc(S.ent["story:" + x.story]?.title || x.story || "")}${x.question ? " · " + esc(x.question.slice(0, 120)) : ""}</div></td>
      <td class="small">${md((x.result || "").slice(0, 260))}</td><td>${pill(x.outcome)}</td>
      <td class="small">${x.report ? `<a href="#" data-ref="${esc(x.report)}">report</a> ` : ""}${x.commit ? `<a href="#" data-ref="commit:${esc(x.commit)}">${esc(String(x.commit).slice(0, 8))}</a> ` : ""}${x.wandb ? `<a href="${esc(x.wandb)}" target="_blank">W&B↗</a>` : ""}</td></tr>`).join("")}</table>`;
  };
  draw();
  $("#x-s").onchange = (e) => { fs = e.target.value; draw(); };
  $("#x-o").onclick = (ev) => { const b = ev.target.closest("button"); if (!b) return; fo = b.dataset.v; $("#x-o").querySelectorAll("button").forEach((x) => x.classList.toggle("on", x === b)); draw(); };
  $("#x-q").oninput = (e) => { q = e.target.value.toLowerCase(); draw(); };
};

// ---- decisions
VIEWS_FN.decisions = () => {
  const ds = items("decisions");
  const num = (id) => { const m = String(id).match(/^d(\d+)/i); return m ? +m[1] : 1000; };
  const sorted = ds.slice().sort((a, b) => num(a.id) - num(b.id) || String(a.id).localeCompare(b.id));
  $("#main").innerHTML = `${head("Decisions & rules", "The binding decisions and standing rules. Each card says what was decided and why.")}
    <div class="grid g2">${sorted.map((d) => `<div class="card click" ${open("decision:" + d.id)}><h3><span class="mono" style="color:var(--accent)">${esc(d.id.toUpperCase())}</span> ${esc(d.title)} ${pill(d.status)} ${fromPill(d)} ${cnt("decision:" + d.id)}</h3>
      <div class="muted small">${esc(d.date || "")}</div><div style="margin-top:4px">${md(d.decision || "")}</div>${d.why ? `<div class="why small"><b>Why:</b> ${md(d.why)}</div>` : ""}</div>`).join("")}</div>`;
};

// ---- loose ends
VIEWS_FN.loose = () => {
  const ls = items("loose_ends");
  let by = "priority", showDone = false;
  $("#main").innerHTML = `${head("Loose ends, priorities & stranded work", "Everything open: next steps, held models, stranded efforts, known issues, tech debt, security items and open questions.")}
    <div class="toolbar"><span class="muted small">group by</span><div class="seg" id="l-by">${["priority", "kind", "area"].map((b) => `<button data-v="${b}" class="${b === by ? "on" : ""}">${b}</button>`).join("")}</div>
    <label class="chip"><input type="checkbox" id="l-done"> show done</label></div><div id="l-body" style="display:grid;grid-auto-flow:column;grid-auto-columns:minmax(280px,1fr);gap:12px;overflow-x:auto;align-items:start"></div>`;
  const draw = () => {
    const l = ls.filter((x) => showDone || x.status !== "done");
    const keys = [...new Set(l.map((x) => x[by] || "—"))].sort();
    $("#l-body").innerHTML = keys.map((k) => `<div><div class="group-h" style="margin-top:0"><h3>${by === "priority" ? ppill(k) : esc(S.ent["story:" + k]?.title || k)}</h3><span class="muted small">${l.filter((x) => (x[by] || "—") === k).length}</span></div>
      ${l.filter((x) => (x[by] || "—") === k).sort((a, b) => (a.priority || "").localeCompare(b.priority || "")).map((x) => `<div class="card click" style="margin-bottom:8px;padding:10px 12px" ${open("loose:" + x.id)}>
        <div>${by !== "priority" ? ppill(x.priority) : ""} <b>${esc(x.title)}</b> ${fromPill(x)} ${cnt("loose:" + x.id)}</div><div class="muted small">${esc(x.kind || "")} · ${esc(x.area || "")}${x.status === "done" ? " · done" : ""}</div>
        <div class="small" style="color:var(--fg2);margin-top:3px">${md((x.detail || "").slice(0, 220))}${(x.detail || "").length > 220 ? "…" : ""}</div></div>`).join("")}</div>`).join("");
  };
  draw();
  $("#l-by").onclick = (ev) => { const b = ev.target.closest("button"); if (!b) return; by = b.dataset.v; $("#l-by").querySelectorAll("button").forEach((x) => x.classList.toggle("on", x === b)); draw(); };
  $("#l-done").onchange = (e) => { showDone = e.target.checked; draw(); };
};

// ---- comments inbox
VIEWS_FN.comments = () => {
  const open_ = S.threads.filter((t) => t.status === "open"), res = S.threads.filter((t) => t.status !== "open");
  $("#main").innerHTML = `${head("Comments — talk to Claude", `Comment on any item (open it, write in the drawer) or leave a general note here. Threads live in <code>${esc(commentsPath() || "(no comment store at this level)")}</code>; at the start of a session Claude runs <code>python3 dashboard/serve.py --inbox</code>, answers, and updates the atlas.`)}
    <div class="grid g2"><div><h2>Open (${open_.length})</h2>${open_.slice().reverse().map((t) => threadHtml(t, true)).join("") || '<p class="muted">Nothing open.</p>'}
      <h2 style="margin-top:20px">Resolved (${res.length})</h2>${res.slice().reverse().map((t) => threadHtml(t, true)).join("")}</div>
      <div><div class="card"><h3>New general comment</h3>${composerHtml("general", "the atlas")}</div></div></div>`;
};

// ------------------------------------------------------------------------------------------- search
function searchIndex(q) {
  q = q.toLowerCase().trim(); if (!q) return [];
  const terms = q.split(/\s+/);
  return Object.values(S.ent).map((e) => {
    const hay = (e.title + " " + e.anchor + " " + JSON.stringify(e.obj || {})).toLowerCase();
    if (!terms.every((t) => hay.includes(t))) return null;
    return { e, score: (e.title.toLowerCase().includes(q) ? 10 : 0) + (e.title.toLowerCase().startsWith(q) ? 5 : 0) - hay.length / 5000 };
  }).filter(Boolean).sort((a, b) => b.score - a.score).slice(0, 40).map((x) => x.e);
}
function wireSearch() {
  const inp = $("#search"), box = $("#search-results"); let sel = 0, res = [];
  const show = () => { box.innerHTML = res.map((e, i) => `<div class="sr ${i === sel ? "sel" : ""}" ${open(e.anchor)}><span class="k">${esc(e.type)}</span><span class="t">${esc(e.title)}</span>${pill(e.status)}</div>`).join("") || '<div class="muted small" style="padding:8px">no match</div>'; box.classList.toggle("hidden", !inp.value); };
  inp.oninput = () => { res = searchIndex(inp.value); sel = 0; show(); };
  inp.onkeydown = (e) => {
    if (e.key === "ArrowDown") { sel = Math.min(sel + 1, res.length - 1); show(); e.preventDefault(); }
    if (e.key === "ArrowUp") { sel = Math.max(sel - 1, 0); show(); e.preventDefault(); }
    if (e.key === "Enter" && res[sel]) { openDrawer(res[sel].anchor); box.classList.add("hidden"); }
    if (e.key === "Escape") { inp.value = ""; box.classList.add("hidden"); inp.blur(); }
  };
  document.addEventListener("keydown", (e) => {
    if (e.key === "/" && !/INPUT|TEXTAREA|SELECT/.test(document.activeElement.tagName)) { e.preventDefault(); inp.focus(); }
    if (e.key === "Escape" && !/INPUT|TEXTAREA/.test(document.activeElement.tagName)) { if (!$("#viewer").classList.contains("hidden")) $("#viewer").classList.add("hidden"); else closeDrawer(); }
  });
}

// ------------------------------------------------------------------------------------- global events
document.addEventListener("click", (ev) => {
  const t = ev.target;
  if (!t.closest("#scope-picker")) $("#scope-menu")?.classList.add("hidden");
  const r = t.closest("[data-ref]"); if (r) { ev.preventDefault(); openRef(r.dataset.ref); return; }
  const go = t.closest("[data-go]"); if (go) { ev.preventDefault(); location.hash = withScope(go.dataset.go); return; }
  const sc = t.closest("[data-scope]"); if (sc) { ev.preventDefault(); switchScope(sc.dataset.scope); return; }
  const fw = t.closest("[data-flow]"); if (fw) { ev.preventDefault(); ev.stopPropagation(); drawerShow({ kind: "flow", path: fw.dataset.flow, fn: fw.dataset.fn || null, line: fw.dataset.fn ? null : +fw.dataset.line || null }); return; }
  const xo = t.closest("[data-xopen]"); if (xo) { ev.preventDefault(); ev.stopPropagation(); window.atlasX?.openInExplore(xo.dataset.xopen); return; }
  const cd = t.closest("[data-code]"); if (cd) { ev.preventDefault(); ev.stopPropagation(); const c = codeLinks(cd.dataset.code)[0]; if (c) openCode(c.path, c.line); return; }
  const ms = t.closest("[data-mdsrc]"); if (ms) { ev.preventDefault(); drawerShow({ kind: "file", href: ms.dataset.mdsrc, raw: !!ms.dataset.raw, line: +ms.dataset.line || null }); return; }
  const cp = t.closest("[data-codepath]"); if (cp) { ev.preventDefault(); openCode(cp.dataset.codepath, +cp.dataset.line || null); return; }
  const dd = t.closest("[data-dir]"); if (dd) { ev.preventDefault(); drawerShow({ kind: "dir", path: dd.dataset.dir }); return; }
  const dc = t.closest("[data-doc]"); if (dc) { ev.preventDefault(); drawerShow({ kind: "doc", id: dc.dataset.doc }); return; }
  if (t.closest("[data-expand]")) { ev.preventDefault(); $("#viewer-title").textContent = dlabel(S.dstate); $("#viewer-body").innerHTML = $("#drawer-body").innerHTML; $("#viewer").classList.remove("hidden"); return; }
  const st = t.closest("[data-step]"); if (st) { const [s, p] = st.dataset.step.split("|"); sessionStorage.setItem("atlas.flash", p); if (curView() === "stories" && curParam() === s) render(); else location.hash = "#/stories/" + s; return; }
  const fl = t.closest("[data-flash]"); if (fl) { sessionStorage.setItem("atlas.flash", fl.dataset.flash); }
  const post = t.closest("[data-post]"); if (post) { const c = post.closest(".composer"); S.author = c.querySelector(".author")?.value || S.author; localStorage.setItem("atlas.author", S.author); postComment(post.dataset.post, c.querySelector("textarea").value, null, post.dataset.title); return; }
  const rp = t.closest("[data-replyto]"); if (rp) { document.querySelector(`[data-composer-for="${rp.dataset.replyto}"]`)?.classList.toggle("hidden"); return; }
  const pr = t.closest("[data-post-reply]"); if (pr) { const c = pr.closest(".composer"); postComment(pr.dataset.anchor, c.querySelector("textarea").value, pr.dataset.postReply); return; }
  const ss = t.closest("[data-setstatus]"); if (ss) { setStatus(ss.dataset.setstatus, ss.dataset.status); return; }
  const o = t.closest("[data-open]"); if (o && !t.closest("a[href^='http']")) { ev.preventDefault(); ev.stopPropagation(); openDrawer(o.dataset.open); $("#search-results").classList.add("hidden"); return; }
  if (!t.closest(".search-wrap")) $("#search-results").classList.add("hidden");
});
document.addEventListener("keydown", (e) => { if (e.key === "Enter" && (e.ctrlKey || e.metaKey) && e.target.tagName === "TEXTAREA") { e.target.closest(".composer")?.querySelector("[data-post],[data-post-reply]")?.click(); } });
document.addEventListener("keydown", (e) => { // Alt+← / Alt+→ walk the drawer history while it is open (otherwise the browser's own Back)
  if (!e.altKey || $("#drawer").classList.contains("hidden") || /INPUT|TEXTAREA|SELECT/.test(document.activeElement.tagName)) return;
  if (e.key === "ArrowLeft" && S.drawerStack.length) { e.preventDefault(); drawerStep(-1); }
  if (e.key === "ArrowRight" && S.drawerFwd.length) { e.preventDefault(); drawerStep(1); }
});

// ------------------------------------------------------------------------------------- levels (scopes)
function switchScope(id) { // a level switch reloads the page (no stale view caches), keeping the current tab
  $("#scope-menu")?.classList.add("hidden");
  if (id === S.scope) return;
  history.replaceState({ ...(history.state || {}), scope: S.scope }, "", location.hash || "#/overview"); // so browser Back returns here
  history.pushState({ scope: id }, "", withScope("#/" + curView(), id));
  location.reload();
}
function scopeChain() {
  if (S.data?._scope?.chain) return S.data._scope.chain;
  const by = Object.fromEntries(S.scopes.map((s) => [s.id, s])), out = [];
  for (let s = by[S.scope]; s; s = s.parent != null ? by[s.parent] : null) out.unshift({ id: s.id, title: s.title });
  return out;
}
function renderScopePicker() { // breadcrumb (root › repo › sub-folder) + a menu of every level; hidden when there is only one
  const el = $("#scope-picker"); if (!el) return;
  if (S.scopes.length < 2) { el.classList.add("hidden"); return; }
  const chain = scopeChain(), plain = (s) => String(s || "").replace(/[*`]/g, "");
  el.innerHTML = `${chain.length > 1 ? `<span class="crumbs">${chain.map((c, i) => i < chain.length - 1 ? `<a href="#" data-scope="${esc(c.id)}">${esc(c.title)}</a><span class="sep">›</span>` : `<b>${esc(c.title)}</b>`).join("")}</span>` : ""}
    <button class="btn ghost small" id="scope-btn" title="All levels">${chain.length > 1 ? "▾" : `Levels (${S.scopes.length}) ▾`}</button>
    <div id="scope-menu" class="hidden"><div class="muted small" style="padding:4px 10px">Atlas levels</div>${S.scopes.map((s) => `<a href="#" data-scope="${esc(s.id)}" class="${s.id === S.scope ? "on" : ""}" style="padding-left:${10 + 16 * (s.depth || 0)}px">
      <span class="t">${esc(s.title)}${s.summary?.open_loose ? ` <span class="ol" title="open loose ends">⚑ ${s.summary.open_loose}</span>` : ""}</span>
      <span class="h">${esc(s.id ? s.id + "/" : "(top)")}${s.summary?.headline ? " · " + esc(plain(s.summary.headline).slice(0, 120)) : ""}</span></a>`).join("")}</div>`;
  el.classList.remove("hidden");
  $("#scope-btn").onclick = (e) => { e.stopPropagation(); $("#scope-menu").classList.toggle("hidden"); };
}

async function boot() {
  $("#drawer-close").onclick = closeDrawer; $("#viewer-close").onclick = () => $("#viewer").classList.add("hidden");
  $("#drawer-back").onclick = () => drawerStep(-1); $("#drawer-fwd").onclick = () => drawerStep(1);
  $("#viewer").onclick = (e) => { if (e.target.id === "viewer") $("#viewer").classList.add("hidden"); };
  $("#drawer-link").onclick = async () => { try { await navigator.clipboard.writeText(location.href); toast("Link copied"); } catch { toast(location.href); } };
  $("#inbox-btn").onclick = () => (location.hash = withScope("#/comments"));
  // level: from the hash, else from this history entry (browser Back to a top-level URL), else the top
  S.scope = hashScope() ?? (typeof history.state?.scope === "string" ? history.state.scope : "");
  try { const r = await fetch("/api/scopes"); if (r.ok) S.scopes = (await r.json()).scopes || []; } catch { /* older server: no levels */ }
  const unknown = () => { toast(`Unknown level “${S.scope}” — showing the top level`); S.scope = ""; };
  if (S.scope && S.scopes.length && !S.scopes.some((s) => s.id === S.scope)) unknown();
  try { S.cfg = { ...S.cfg, ...(await (await fetch("/api/config")).json()) }; } catch { /* older server: defaults */ }
  try {
    let r = await fetch("/api/data");
    if (r.status === 404 && S.scope) { unknown(); r = await fetch("/api/data"); S.cfg = { ...S.cfg, ...(await (await fetch("/api/config")).json()) }; }
    S.data = await r.json();
  } catch (e) { $("#main").innerHTML = `<div class="card"><h2>Atlas server not reachable</h2><p>Run <code>make atlas</code> (or <code>python3 dashboard/serve.py</code>) and open <a href="http://127.0.0.1:8790">http://127.0.0.1:8790</a>. Opening index.html as a file cannot load data or save comments.</p></div>`; return; }
  setHash(location.hash || "#/overview");
  S.author = S.author || S.cfg.author || "me"; document.title = S.cfg.title;
  const words = S.cfg.title.split(" "); $(".brand").innerHTML = `<span class="logo">◈</span> ${esc(words.slice(0, -1).join(" "))} <b>${esc(words.slice(-1)[0])}</b>`;
  if ((S.data._errors || []).length) console.warn("data errors", S.data._errors);
  const m = S.data.meta || {}; $("#stamp").textContent = m.updated || m.commit ? `updated ${m.updated || "?"} · ${m.commit || ""}` : "";
  renderScopePicker();
  buildIndex(); await loadComments(); wireSearch();
  window.addEventListener("hashchange", () => {
    // sticky level: no ?scope= keeps this level (or the history entry's); a different one reloads into it
    const hs = hashScope(), st = typeof history.state?.scope === "string" ? history.state.scope : null;
    if ((hs ?? st ?? S.scope) !== S.scope) { location.reload(); return; }
    setHash(location.hash);
    const [v] = location.hash.split("!");
    if (v !== render._last) { render._last = v; render(); } else { const a = hashParts().anchor; if (a && S.ent[safeDecode(a)]) openAnchor(safeDecode(a)); }
  });
  render._last = location.hash.split("!")[0]; render();
  setInterval(async () => { const before = JSON.stringify(S.threads.map((t) => [t.id, t.status, t.replies.length])); await loadComments();
    if (JSON.stringify(S.threads.map((t) => [t.id, t.status, t.replies.length])) !== before) { refreshDrawer(); if (curView() === "comments") render(); } }, 15000);
}
boot();

// ---- resizable side panes: drag the edge of the left menu or of the right drawer; the widths are kept for next time.
// They are the --sidebar / --drawer variables the layout already uses; on a narrow screen the stacked layout wins.
(() => {
  const wide = matchMedia("(min-width: 901px)"), root = document.documentElement.style;
  const px = (name) => parseInt(getComputedStyle(document.documentElement).getPropertyValue("--" + name)) || 0;
  const PANES = { sidebar: { min: 140, max: () => 420 }, drawer: { min: 320, max: () => Math.max(320, innerWidth - px("sidebar") - 360) } };
  const apply = () => {
    for (const [name, p] of Object.entries(PANES)) {
      const w = +localStorage.getItem("atlas.w." + name);
      if (wide.matches && w) root.setProperty("--" + name, Math.min(Math.max(w, p.min), p.max()) + "px"); else root.removeProperty("--" + name);
    }
  };
  for (const name of Object.keys(PANES)) {
    const grip = document.createElement("div"); grip.id = name + "-grip"; grip.className = "pane-grip"; grip.title = "drag to resize · double-click to reset";
    grip.addEventListener("pointerdown", (ev) => {
      ev.preventDefault(); grip.setPointerCapture(ev.pointerId); document.body.classList.add("resizing");
      let moved = false;
      const move = (e) => {
        const p = PANES[name], w = name === "sidebar" ? e.clientX : innerWidth - e.clientX; moved = true;
        root.setProperty("--" + name, Math.min(Math.max(w, p.min), p.max()) + "px");
      };
      const end = () => { // lostpointercapture follows pointerup and pointercancel alike, so a drag never stays stuck
        grip.removeEventListener("pointermove", move); document.body.classList.remove("resizing");
        if (!moved) return;
        localStorage.setItem("atlas.w." + name, px(name));
        dispatchEvent(new Event("resize")); // canvases that size themselves from the window refit
      };
      grip.addEventListener("pointermove", move); grip.addEventListener("lostpointercapture", end, { once: true });
    });
    grip.addEventListener("dblclick", () => { localStorage.removeItem("atlas.w." + name); apply(); dispatchEvent(new Event("resize")); });
    document.body.appendChild(grip);
  }
  wide.addEventListener("change", apply); addEventListener("resize", () => { if (wide.matches) apply(); });
  apply();
})();
