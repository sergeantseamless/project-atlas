/* Project Atlas — work in flight: Branches (data/branches.json), Tickets (data/linear.json) and the Work map
   (the mind map rebuilt around the questions a team asks: what is live, what is in flight, what is next, what is
   blocked, what shipped). Everything is joined by AREA (atlas.config.json `areas`) and by TICKET ID. */
"use strict";
(() => {
  const W = { person: localStorage.getItem("atlas.w.person") || "", days: +(localStorage.getItem("atlas.w.days") || 14), area: null };
  const cfgAreas = () => S.cfg.areas || {};
  const branches = () => S.data?.branches?.items || [];
  const tickets = () => S.data?.linear?.items || [];
  const TPRI = { 1: "Urgent", 2: "High", 3: "Medium", 4: "Low" };
  const TSTATE = { started: "active", unstarted: "planned", backlog: "reference", completed: "done", canceled: "abandoned", duplicate: "retired", triage: "unknown" };
  const BSTATE = { active: "active", idle: "held", stale: "stranded", merged: "retired" };
  const ago = (d) => { const k = dateKey(d); if (!k) return Infinity; const t = new Date(Math.floor(k / 10000), Math.floor(k / 100) % 100 - 1, k % 100); return Math.round((Date.now() - t) / 864e5); };
  const rules = () => Object.entries(cfgAreas()).flatMap(([a, s]) => (s.paths || []).map((p) => [p, a])).sort((x, y) => y[0].length - x[0].length);
  const areaOfPath = (p) => { p = String(p || "").replace(/^[a-z]+:/, ""); const r = rules().find(([pre]) => p === pre.replace(/\/$/, "") || p.startsWith(pre)); return r ? r[1] : null; };

  // ---------- areas: config order, then the overview box / story title as the label
  function areaList() {
    const order = (S.cfg.map?.area_order || []).concat(Object.keys(cfgAreas())).concat(items("stories").map((s) => s.id));
    return [...new Set(order)].filter((a) => cfgAreas()[a] || S.ent["story:" + a]);
  }
  function areaTitle(a) {
    const box = (S.data.map?.frames || []).find((f) => (f.level || 0) === 0)?.lanes?.flatMap((l) => l.nodes || []).find((n) => n.id === a);
    return cfgAreas()[a]?.title || box?.title || S.ent["story:" + a]?.title || a;
  }
  function ticketArea(t) {
    const A = cfgAreas();
    for (const [a, s] of Object.entries(A)) if ((s.linear_projects || []).includes(t.project)) return [a, "project"];
    const b = branches().find((b) => b.tickets.includes(t.id) && b.areas[0] && b.areas[0] !== "other");
    if (b) return [b.areas[0], "branch"];
    const linked = (S.rel["ticket:" + t.id] || []).map((r) => S.ent[r.to]?.obj?.area || (r.to.startsWith("story:") ? r.to.slice(6) : null)).find((x) => x && A[x]);
    if (linked) return [linked, "linked item"];
    const text = " " + `${t.title} ${t.project || ""}`.toLowerCase() + " ";
    let best = null, n = 0;
    for (const [a, s] of Object.entries(A)) { const k = (s.keywords || []).filter((w) => text.includes(w.toLowerCase())).length; if (k > n) { n = k; best = a; } }
    return best ? [best, "keyword"] : [null, null];
  }
  const branchAreas = (b) => { const tot = b.files_changed || 1; return b.areas.filter((a, i) => a !== "other" && (i === 0 || (b.area_files?.[a] || 0) / tot >= 0.25)); };

  // ---------- index: entities + relations (runs inside buildIndex)
  (window.atlasHooks ||= []).push(() => {
    branches().forEach((b) => addEnt("branch:" + b.name, "branch", b, b.name, BSTATE[b.state] || b.state));
    tickets().forEach((t) => addEnt("ticket:" + t.id, "ticket", t, `${t.id} · ${t.title}`, TSTATE[t.state_type] || t.state_type, { priority: TPRI[t.priority] ? "P" + (t.priority - 1) : null }));
    const tset = new Set(tickets().map((t) => t.id));
    branches().forEach((b) => {
      b.tickets.forEach((id) => tset.has(id) && relate("branch:" + b.name, "ticket:" + id, "ticket"));
      branchAreas(b).forEach((a) => S.ent["story:" + a] && relate("branch:" + b.name, "story:" + a, "area"));
    });
    // any atlas item whose text names a ticket id (loose ends, plans, stories, decisions, experiments …)
    const re = /\b([A-Z][A-Z0-9]{1,5}-\d{1,5})\b/g;
    for (const [a, e] of Object.entries(S.ent)) {
      if (a.startsWith("ticket:") || a.startsWith("branch:") || !e.obj) continue;
      const seen = new Set(); let m; const txt = JSON.stringify(e.obj); re.lastIndex = 0;
      while ((m = re.exec(txt))) if (tset.has(m[1]) && !seen.has(m[1])) { seen.add(m[1]); relate(a, "ticket:" + m[1], "mentions"); }
    }
    tickets().forEach((t) => { const [a, basis] = ticketArea(t); t._area = a; t._area_basis = basis; if (a && S.ent["story:" + a]) relate("ticket:" + t.id, "story:" + a, "area (" + basis + ")"); });
  });

  // ---------- drawer details
  const prevSpecial = window.drawerSpecial;
  window.drawerSpecial = (e) => (prevSpecial ? prevSpecial(e) || "" : "") + special(e);
  function prHtml(pr) { return pr ? `<a href="${esc(pr.url)}" target="_blank">PR #${pr.number}</a> ${pill(pr.draft ? "draft" : pr.state)}` : '<span class="muted">no PR</span>'; }
  function special(e) {
    const o = e.obj || {};
    if (e.type === "branch") {
      const comp = `https://github.com/${esc(S.cfg.github_repo || "")}/compare/${esc((S.data.branches.base || "main").split("/").pop())}...${encodeURIComponent(o.name)}`;
      const shared = (S.data.branches.overlaps || []).filter((x) => x.branches.includes(o.name));
      return `<div class="card"><b>${o.ahead}</b> commits ahead, <b>${o.behind}</b> behind ${esc(S.data.branches.base)} · last commit ${esc(o.last_commit)} (${o.age_days} d) by ${esc(o.author)}
        <br>${prHtml(o.pr)} ${S.cfg.github_repo ? ` · <a href="${comp}" target="_blank">diff on GitHub</a>` : ""} · <a href="${withScope("#/explore?pr=" + encodeURIComponent(o.name).replace(/!/g, "%21"))}">review it on the canvas ⑂</a>
        <br>${o.files_changed} files, <span style="color:#3fb950">+${o.insertions}</span> <span style="color:#f85149">-${o.deletions}</span> · areas: ${o.areas.map((a) => `<a href="#/mindmap/${esc(a)}">${esc(areaTitle(a))}</a> (${o.area_files?.[a] || 0})`).join(", ")}</div>
        ${shared.length ? `<div class="section"><h4>⚠ Files another live branch also changes (${shared.length})</h4>${shared.slice(0, 12).map((x) => `<div class="small"><code>${esc(x.file)}</code> — ${x.branches.filter((n) => n !== o.name).map((n) => `<a href="#" ${open("branch:" + n)}>${esc(n)}</a>`).join(", ")}</div>`).join("")}</div>` : ""}
        <div class="section"><h4>Commits not on ${esc(S.data.branches.base)}</h4>${(o.commits || []).map((c) => `<div class="small"><code>${esc(c.sha)}</code> ${esc(c.date)} ${esc(c.subject)}</div>`).join("") || '<span class="muted">none</span>'}</div>
        <div class="section"><h4>Changed files${o.files_changed > (o.files || []).length ? ` (first ${o.files.length} of ${o.files_changed})` : ""}</h4>${(o.files || []).map((f) => `<div class="small"><code>${esc(f)}</code> <span class="muted">${esc(areaOfPath(f) || "")}</span></div>`).join("")}</div>`;
    }
    if (e.type === "ticket") {
      const bs = branches().filter((b) => b.tickets.includes(o.id));
      return `<div class="card"><a href="${esc(o.url)}" target="_blank">Open in Linear ↗</a> · ${esc(o.state)} · ${esc(o.assignee || "unassigned")} · ${TPRI[o.priority] || "no priority"}${o.project ? " · " + esc(o.project) : ""}
        <br>area: ${o._area ? `<a href="#/mindmap/${esc(o._area)}">${esc(areaTitle(o._area))}</a> <span class="muted small">(from ${esc(o._area_basis)})</span>` : '<span class="muted">none matched</span>'}
        <br>updated ${esc(o.updated)}${o.started ? " · started " + esc(o.started) : ""}${o.completed ? " · completed " + esc(o.completed) : ""}</div>
        ${bs.length ? `<div class="section"><h4>Branches</h4>${bs.map((b) => `<div><a href="#" ${open("branch:" + b.name)}>${esc(b.name)}</a> ${pill(b.state)} ${prHtml(b.pr)}</div>`).join("")}</div>` : ""}`;
    }
    return "";
  }

  // ---------- Branches tab
  VIEWS_FN.branches = () => {
    const B = S.data.branches;
    if (!B) { $("#main").innerHTML = head("Branches", "No snapshot yet: run <code>python3 dashboard/importers/git_branches.py --fetch</code>."); return; }
    const st = new Set(JSON.parse(localStorage.getItem("atlas.b.states") || '["active","idle"]'));
    const counts = branches().reduce((m, b) => ((m[b.state] = (m[b.state] || 0) + 1), m), {});
    $("#main").innerHTML = `${head("Branches", `Every branch on the remote compared with <code>${esc(B.base)}</code> at <code>${esc(B.base_sha)}</code> (snapshot ${esc(B.updated)}): what it changes, which areas, its PR and tickets. <b>active</b> ≤ ${S.cfg.branches?.active_days ?? 14} d since the last commit · <b>idle</b> ≤ ${S.cfg.branches?.stale_days ?? 60} d · <b>stale</b> older · <b>merged</b> = its PR merged or nothing ahead, branch not deleted.`)}
      <div class="toolbar">${["active", "idle", "stale", "merged"].map((s) => `<label class="chip"><input type="checkbox" data-bs="${s}" ${st.has(s) ? "checked" : ""}> ${s} <span class="muted">${counts[s] || 0}</span></label>`).join("")}
        <select id="b-area"><option value="">all areas</option>${areaList().map((a) => `<option value="${esc(a)}">${esc(areaTitle(a))}</option>`).join("")}</select>
        <input id="b-q" placeholder="filter by name, author, ticket…" style="min-width:220px"></div>
      <div id="b-body"></div>
      <div class="section"><h2>Files two or more live branches change <span class="muted small">(merge-conflict risk)</span></h2><div id="b-over"></div></div>`;
    const draw = () => {
      const q = ($("#b-q").value || "").toLowerCase(), fa = $("#b-area").value;
      const list = branches().filter((b) => st.has(b.state) && (!fa || branchAreas(b).includes(fa)) && (!q || `${b.name} ${b.author} ${b.tickets.join(" ")} ${b.pr?.title || ""}`.toLowerCase().includes(q)));
      const groups = {}; list.forEach((b) => (groups[branchAreas(b)[0] || "other"] ||= []).push(b));
      const order = areaList().concat(["other"]).filter((a) => groups[a]);
      $("#b-body").innerHTML = order.map((a) => `<div class="group-h"><h3>${esc(a === "other" ? "Other / unmapped paths" : areaTitle(a))}</h3><span class="muted small">${groups[a].length}</span></div>
        <table class="t"><tr><th>Branch</th><th>Last commit</th><th>Ahead / behind</th><th>Changes</th><th>PR</th><th>Tickets</th></tr>${groups[a].map((b) => `<tr class="click" ${open("branch:" + b.name)}>
          <td>${pill(b.state)} <b>${esc(b.name)}</b><div class="muted small">${esc(b.author)}${branchAreas(b).length > 1 ? " · also " + branchAreas(b).slice(1).map(areaTitle).join(", ") : ""}</div></td>
          <td>${esc(b.last_commit)}<div class="muted small">${b.age_days} d ago</div></td><td>${b.ahead} / ${b.behind}</td>
          <td>${b.files_changed} files <span class="small" style="color:#3fb950">+${b.insertions}</span> <span class="small" style="color:#f85149">-${b.deletions}</span></td>
          <td>${b.pr ? `#${b.pr.number} ${pill(b.pr.draft ? "draft" : b.pr.state)}` : '<span class="muted">—</span>'}</td>
          <td>${b.tickets.map((t) => S.ent["ticket:" + t] ? `<a href="#" ${open("ticket:" + t)}>${esc(t)}</a>` : `<span class="muted">${esc(t)}</span>`).join(" ")}</td></tr>`).join("")}</table>`).join("") || '<p class="muted">No branches match.</p>';
      const live = new Set(list.map((b) => b.name));
      const ov = (B.overlaps || []).filter((x) => x.branches.filter((n) => live.has(n)).length > 1 && (!fa || x.area === fa));
      $("#b-over").innerHTML = ov.length ? `<table class="t"><tr><th>File</th><th>Area</th><th>Branches</th></tr>${ov.slice(0, 80).map((x) => `<tr><td><code>${esc(x.file)}</code></td><td>${esc(x.area ? areaTitle(x.area) : "")}</td><td>${x.branches.map((n) => `<a href="#" ${open("branch:" + n)}>${esc(n)}</a>`).join(", ")}</td></tr>`).join("")}</table>${ov.length > 80 ? `<p class="muted small">${ov.length - 80} more</p>` : ""}` : '<p class="muted">None among the shown branches.</p>';
    };
    $("#main").querySelectorAll("[data-bs]").forEach((i) => (i.onchange = () => { i.checked ? st.add(i.dataset.bs) : st.delete(i.dataset.bs); localStorage.setItem("atlas.b.states", JSON.stringify([...st])); draw(); }));
    $("#b-area").onchange = draw; $("#b-q").oninput = draw; draw();
  };

  // ---------- Tickets tab
  VIEWS_FN.tickets = () => {
    const L = S.data.linear;
    if (!L) { $("#main").innerHTML = head("Tickets", "No Linear snapshot yet: <code>LINEAR_API_KEY=… python3 dashboard/importers/linear.py</code>, or ask Claude to write <code>data/linear.json</code> through the Linear connector."); return; }
    let by = localStorage.getItem("atlas.t.by") || "area";
    const show = new Set(JSON.parse(localStorage.getItem("atlas.t.states") || '["started","unstarted"]'));
    const people = [...new Set(tickets().map((t) => t.assignee).filter(Boolean))].sort();
    $("#main").innerHTML = `${head("Tickets", `Linear tickets (${esc(L.teams?.join(", ") || "")}, snapshot ${esc(L.updated)} via ${esc(L.source)}), joined to branches by ticket id and to atlas items that mention them. Area comes from the Linear project, else the ticket's branch, else a linked atlas item, else title keywords (shown in the drawer).`)}
      <div class="toolbar"><span class="muted small">group by</span><div class="seg" id="t-by">${["area", "state", "assignee", "project"].map((b) => `<button data-v="${b}" class="${b === by ? "on" : ""}">${b}</button>`).join("")}</div>
        ${["started", "unstarted", "backlog", "completed", "canceled"].map((s) => `<label class="chip"><input type="checkbox" data-ts="${s}" ${show.has(s) ? "checked" : ""}> ${s}</label>`).join("")}
        <select id="t-who"><option value="">everyone</option>${people.map((p) => `<option ${p === W.person ? "selected" : ""}>${esc(p)}</option>`).join("")}</select>
        <input id="t-q" placeholder="filter…"></div><div id="t-body"></div>`;
    const CATCHALL = new Set(["— no area matched", "unassigned", "no project"]); // catch-all groups go last
    const key = (t) => by === "area" ? (t._area ? areaTitle(t._area) : "— no area matched") : by === "state" ? t.state : by === "assignee" ? (t.assignee || "unassigned") : (t.project || "no project");
    const draw = () => {
      const q = ($("#t-q").value || "").toLowerCase(), who = $("#t-who").value;
      const list = tickets().filter((t) => show.has(t.state_type) && (!who || t.assignee === who) && (!q || `${t.id} ${t.title} ${t.project || ""}`.toLowerCase().includes(q)));
      const g = {}; list.forEach((t) => (g[key(t)] ||= []).push(t));
      $("#t-body").innerHTML = Object.keys(g).sort((a, b) => CATCHALL.has(a) - CATCHALL.has(b) || g[b].length - g[a].length).map((k) => `<div class="group-h"><h3>${esc(k)}</h3><span class="muted small">${g[k].length}</span></div>
        <table class="t">${g[k].sort((a, b) => (a.priority || 9) - (b.priority || 9) || String(b.updated).localeCompare(String(a.updated))).map((t) => {
          const bs = branches().filter((b) => b.tickets.includes(t.id)), links = (S.rel["ticket:" + t.id] || []).filter((r) => !/^(branch|story):/.test(r.to)).length;
          return `<tr class="click" ${open("ticket:" + t.id)}><td style="width:90px"><b>${esc(t.id)}</b></td><td>${esc(t.title)}<div class="muted small">${esc(t.assignee || "unassigned")}${t.project ? " · " + esc(t.project) : ""}${bs.length ? " · ⑂ " + bs.map((b) => esc(b.name)).join(", ") : ""}${links ? ` · ${links} atlas link${links > 1 ? "s" : ""}` : ""}</div></td>
            <td>${pill(t.state)}</td><td>${TPRI[t.priority] ? ppill("P" + (t.priority - 1)) : ""}</td><td class="muted small">${esc(t.updated)}</td></tr>`; }).join("")}</table>`).join("") || '<p class="muted">No tickets match.</p>';
    };
    $("#t-by").onclick = (e) => { const b = e.target.closest("button"); if (!b) return; by = b.dataset.v; localStorage.setItem("atlas.t.by", by); $("#t-by").querySelectorAll("button").forEach((x) => x.classList.toggle("on", x === b)); draw(); };
    $("#main").querySelectorAll("[data-ts]").forEach((i) => (i.onchange = () => { i.checked ? show.add(i.dataset.ts) : show.delete(i.dataset.ts); localStorage.setItem("atlas.t.states", JSON.stringify([...show])); draw(); }));
    $("#t-who").onchange = draw; $("#t-q").oninput = draw; draw();
  };

  // ---------- Work map (replaces the old all-entities mind map)
  const PRI = { P0: 0, P1: 1, P2: 2, P3: 3 }, SIZE = { L: 0, M: 1, S: 2 };
  function areaWork(a) {
    const who = W.person, days = W.days, mine = (x) => !who || x === who;
    const live = [
      ...items("models").filter((m) => m.status === "deployed" && areaOfPath(m.path) === a).map((m) => ["model:" + m.id, `${m.name || m.id}${m.version ? " " + m.version : ""}`]),
      ...(S.data.architecture?.components || []).filter((c) => /deployed|active/.test(c.status || "") && areaOfPath(c.path) === a).map((c) => ["component:" + c.id, c.name]),
    ];
    const inflight = [
      ...branches().filter((b) => /active|idle/.test(b.state) && branchAreas(b).includes(a) && mine(b.author)).sort((x, y) => x.age_days - y.age_days)
        .map((b) => ["branch:" + b.name, `⑂ ${b.name}`, `${b.pr ? `PR #${b.pr.number} ${b.pr.draft ? "draft" : b.pr.state} · ` : ""}${b.age_days} d · ${b.author}`, b.state === "idle" ? "idle" : ""]),
      ...tickets().filter((t) => t._area === a && t.state_type === "started" && mine(t.assignee)).sort((x, y) => (x.priority || 9) - (y.priority || 9))
        .map((t) => ["ticket:" + t.id, `${t.id} ${t.title}`, `${t.state} · ${t.assignee || "unassigned"}`]),
    ];
    const plans = items("plans").filter((p) => (p.node || "").endsWith("/" + a) || p.area === a);
    const next = [
      ...plans.map((p) => { const r = (p.revisions || []).find((x) => x.status === "current") || {}; return ["plan:" + p.id, `▸ ${p.title}`, (r.path || []).slice(0, 3).join(" → ")]; }),
      ...tickets().filter((t) => t._area === a && t.state_type === "unstarted" && mine(t.assignee)).sort((x, y) => (x.priority || 9) - (y.priority || 9)).slice(0, 8)
        .map((t) => ["ticket:" + t.id, `${t.id} ${t.title}`, `${TPRI[t.priority] || "no priority"} · ${t.assignee || "unassigned"}`]),
    ];
    const loose = items("loose_ends").filter((x) => x.status !== "done" && x.area === a)
      .sort((x, y) => (PRI[x.priority] ?? 9) - (PRI[y.priority] ?? 9) || (SIZE[x.size] ?? 9) - (SIZE[y.size] ?? 9));
    const blockedT = tickets().filter((t) => t._area === a && /block|pause|hold/i.test(`${t.state} ${(t.labels || []).join(" ")}`) && !/completed|canceled/.test(t.state_type) && mine(t.assignee));
    const collide = (S.data.branches?.overlaps || []).filter((x) => x.area === a);
    const blocked = [
      ...blockedT.map((t) => ["ticket:" + t.id, `${t.id} ${t.title}`, t.state, "bad"]),
      ...(collide.length ? [["", `⚠ ${collide.length} file${collide.length > 1 ? "s" : ""} changed on 2+ live branches`, collide.slice(0, 2).map((x) => x.file.split("/").pop()).join(", "), "warn", `#/branches`]] : []),
      ...loose.map((x) => ["loose:" + x.id, `${x.code || ""} ${x.title}`, [x.priority, x.size ? "size " + x.size : ""].filter(Boolean).join(" · ")]),
    ];
    const shipped = [
      ...tickets().filter((t) => t._area === a && t.state_type === "completed" && ago(t.completed) <= days && mine(t.assignee)).map((t) => ["ticket:" + t.id, `${t.id} ${t.title}`, `done ${t.completed}`]),
      ...(S.data.branches?.recent || []).filter((c) => c.areas[0] === a && ago(c.date) <= days && mine(c.author)).map((c) => ["", c.subject, `${c.date} · ${c.author}`, "", c.pr && S.cfg.github_repo ? `https://github.com/${S.cfg.github_repo}/pull/${c.pr}` : ""]),
      ...items("stories").filter((s) => s.id === a).flatMap((s) => (s.steps || []).filter((p) => ago(p.date) <= days).map((p) => [`step:${s.id}/${p.id}`, p.title, `${p.date} · ${p.kind}`])),
    ];
    return { live, inflight, next, blocked, shipped, nLoose: loose.length, hot: loose.filter((x) => /P0|P1/.test(x.priority || "")).length + blockedT.length + tickets().filter((t) => t._area === a && t.priority === 1 && !/completed|canceled/.test(t.state_type)).length };
  }
  const BR = [["live", "Live now", "#3fb950"], ["inflight", "In flight", "#58a6ff"], ["next", "Next", "#39c5cf"], ["blocked", "Blocked / open", "#f0883e"], ["shipped", "Shipped recently", "#b48cff"]];

  VIEWS_FN.mindmap = (param) => {
    if (param && cfgAreas()[param] || S.ent["story:" + param]) W.area = param;
    const areas = areaList(), work = Object.fromEntries(areas.map((a) => [a, areaWork(a)]));
    if (!areas.length) { $("#main").innerHTML = head("Work map", "No areas at this level: add <code>areas</code> to the config (atlas.config.json, or <code>config</code> in .atlas/scope.json)."); return; }
    if (!W.area || !work[W.area]) W.area = areas.slice().sort((x, y) => work[y].inflight.length - work[x].inflight.length)[0];
    const people = [...new Set([...tickets().map((t) => t.assignee), ...branches().filter((b) => b.state !== "stale").map((b) => b.author)].filter(Boolean))].sort();
    const tot = (k) => areas.reduce((n, a) => n + work[a][k].length, 0);
    $("#main").innerHTML = `${head("Work map", `The project at a glance, by area: what is <b>live</b>, what is <b>in flight</b> (branches, PRs, tickets in progress), what is <b>next</b> (current plans, top todo tickets), what is <b>blocked or open</b> (blocked tickets, files two branches change, loose ends) and what <b>shipped</b> in the last ${W.days} days. Click an area to open it; click any leaf for details.`)}
      <div class="toolbar"><select id="w-who"><option value="">everyone</option>${people.map((p) => `<option ${p === W.person ? "selected" : ""}>${esc(p)}</option>`).join("")}</select>
        <div class="seg" id="w-days">${[7, 14, 30].map((d) => `<button data-v="${d}" class="${d === W.days ? "on" : ""}">${d} d</button>`).join("")}</div>
        <span class="muted small">snapshots: branches ${esc(S.data.branches?.updated || "—")} · tickets ${esc(S.data.linear?.updated || "—")}</span></div>
      <div class="wm" id="wm"><svg class="wm-lines" id="wm-lines"></svg>
        <div class="wm-col wm-root"><div class="wm-card root" id="wm-root"><b>${esc(S.cfg.title || "Project")}</b><div class="small muted">${md(S.data.meta?.headline || "")}</div>
          <div class="wm-chips">${BR.map(([k, l, c]) => `<span style="border-color:${c}">${l} <b>${tot(k)}</b></span>`).join("")}</div></div></div>
        <div class="wm-col wm-areas">${areas.map((a) => { const w = work[a]; return `<div class="wm-card area ${a === W.area ? "on" : ""} ${w.hot ? "hot" : ""}" data-area="${esc(a)}" id="wm-a-${esc(a)}">
          <div class="wm-at">${(cfgAreas()[a]?.paths || [])[0] ? `<span class="wm-code" data-codepath="${esc(cfgAreas()[a].paths[0])}" title="Code: ${esc(cfgAreas()[a].paths[0])}">&lt;/&gt;</span>` : ""}${esc(areaTitle(a))}${w.hot ? ` <span class="pill p-P0" title="P0/P1 loose ends, urgent or blocked tickets">${w.hot}</span>` : ""}</div>
          <div class="wm-mini">${BR.map(([k, , c]) => `<i style="--c:${c}" title="${k}">${w[k].length}</i>`).join("")}</div></div>`; }).join("")}</div>
        <div class="wm-col wm-branches" id="wm-br"></div></div>`;
    const drawArea = () => {
      if (!W.area || !work[W.area]) { // fresh atlas: no stories / config areas yet
        $("#wm-br").innerHTML = '<p class="muted">No areas yet: add stories, or <code>areas</code> in atlas.config.json.</p>'; return;
      }
      const w = work[W.area];
      $("#wm-br").innerHTML = `<div class="wm-head"><a href="#/stories/${esc(W.area)}">${esc(areaTitle(W.area))} — story →</a></div>` + BR.map(([k, l, c]) => {
        const list = w[k], cap = k === "blocked" ? 8 : 7;
        return `<div class="wm-card br" id="wm-b-${k}" style="--c:${c}"><div class="wm-bt">${l} <span class="muted">${list.length}</span></div>
          ${list.slice(0, cap).map(([anchor, t, sub, tone, href]) => `<div class="wm-leaf ${tone || ""}" ${anchor && S.ent[anchor] ? open(anchor) : ""}>${anchor ? codeBtn(anchor, "wm-code") : ""}${href ? `<a href="${esc(href)}" ${href.startsWith("http") ? 'target="_blank"' : ""}>${esc(t)}</a>` : esc(t)}${sub ? `<div class="muted small">${esc(sub)}</div>` : ""}</div>`).join("") || '<div class="muted small">nothing</div>'}
          ${list.length > cap ? `<div class="small"><a href="${k === "blocked" ? "#/loose" : k === "inflight" ? "#/branches" : "#/tickets"}">${list.length - cap} more →</a></div>` : ""}</div>`; }).join("");
      document.querySelectorAll(".wm-card.area").forEach((el) => el.classList.toggle("on", el.dataset.area === W.area));
      requestAnimationFrame(lines);
    };
    const lines = () => {
      const svg = $("#wm-lines"), box = $("#wm")?.getBoundingClientRect(); if (!svg || !box) return;
      const pt = (el, side) => { const r = el.getBoundingClientRect(); return [side === "r" ? r.right - box.left : r.left - box.left, r.top - box.top + Math.min(r.height / 2, 26)]; };
      const curve = ([x1, y1], [x2, y2], c, wdt) => `<path d="M${x1},${y1} C${(x1 + x2) / 2},${y1} ${(x1 + x2) / 2},${y2} ${x2},${y2}" stroke="${c}" stroke-width="${wdt}" fill="none" opacity=".55"/>`;
      let p = ""; const root = $("#wm-root"), sel = $(`#wm-a-${CSS.escape(W.area)}`);
      document.querySelectorAll(".wm-card.area").forEach((el) => (p += curve(pt(root, "r"), pt(el, "l"), el === sel ? "#7aa2ff" : "#2b3644", el === sel ? 2.5 : 1)));
      if (sel) BR.forEach(([k, , c]) => { const b = $("#wm-b-" + k); if (b) p += curve(pt(sel, "r"), pt(b, "l"), c, 2); });
      svg.setAttribute("width", box.width); svg.setAttribute("height", $("#wm").scrollHeight); svg.innerHTML = p;
    };
    $("#wm").addEventListener("click", (e) => { const c = e.target.closest(".wm-card.area"); if (c) { W.area = c.dataset.area; setHash("#/mindmap/" + W.area); drawArea(); } });
    $("#w-who").onchange = (e) => { W.person = e.target.value; localStorage.setItem("atlas.w.person", W.person); VIEWS_FN.mindmap(W.area); };
    $("#w-days").onclick = (e) => { const b = e.target.closest("button"); if (!b) return; W.days = +b.dataset.v; localStorage.setItem("atlas.w.days", W.days); VIEWS_FN.mindmap(W.area); };
    window.onresize = () => requestAnimationFrame(lines);
    drawArea();
  };

  // ---------- map badges: branches / tickets in flight on an area's overview box
  window.atlasNodeExtra = (fid, n) => {
    const fr = (S.data.map?.frames || []).find((f) => f.id === fid);
    if (!fr || (fr.level || 0) !== 0 || !(cfgAreas()[n.id] || S.ent["story:" + n.id])) return "";
    const b = branches().filter((x) => /active|idle/.test(x.state) && branchAreas(x).includes(n.id)).length;
    const t = tickets().filter((x) => x._area === n.id && x.state_type === "started").length;
    return b + t ? `<a class="mn-work" href="#/mindmap/${esc(n.id)}" title="in flight: ${b} branches, ${t} tickets in progress">${b ? "⑂ " + b : ""}${b && t ? " · " : ""}${t ? "▶ " + t : ""}</a>` : "";
  };
  window.atlasWork = { areaWork, ticketArea, areaOfPath, areaList }; // for tests / console
})();
