/* Project Atlas — Flow: what happens inside one Python or Java function, drawn from the code (serve.py /api/flow, flow.py / flow_java.py).
   Opens in the drawer (app.js drawerShow kind "flow"), so Back/Forward walk the drill-down: box → function → a function it
   calls → … The code's own comments are the headings; a check that only returns is drawn with its exit on the right.
   (Explore draws the same function as a flowchart on the canvas: explore.js loadInside.) */
"use strict";
(() => {
  const LONG = 40; // lines: the outline marks longer functions
  const base = (p) => String(p || "").split("/").pop();
  const lineLink = (path, b) => b && b.line ? `<a href="#" class="fl-ln" data-codepath="${esc(path)}" data-line="${+b.line}" title="show the code">L${+b.line}</a>` : "";
  const flowAttrs = (path, fn, line) => `data-flow="${esc(path)}"${fn ? ` data-fn="${esc(fn)}"` : ""}${line ? ` data-line="${+line}"` : ""}`;
  const calls = (path, cs) => (cs || []).map((c) => c.fn
    ? `<a href="#" class="fl-call" ${flowAttrs(c.path || path, c.fn)} title="open what ${esc(c.name)} does${c.path && c.path !== path ? " (" + esc(c.path) + ")" : ""}">ƒ ${esc(c.name)}</a>`
    : `<span class="fl-call x" title="calls ${esc(c.name)} (outside this repo, or not resolved)">${esc(c.name)}</span>`).join("");
  const note = (n) => n ? `<div class="fl-note">${esc(n.title)}${n.more ? `<span class="fl-more" title="${esc(n.more)}">${esc(n.more)}</span>` : ""}</div>` : "";
  function exitPill(path, x) {
    const cls = x.k === "return" ? "ret" : x.k === "raise" ? "err" : "jmp";
    const word = x.k === "return" ? "returns" : x.k === "raise" ? "raises" : x.k === "break" ? "stops the loop" : "next item";
    return `<span class="fl-exit ${cls}">→ ${word}${x.value ? ` <code>${esc(x.value)}</code>` : ""}</span>${calls(path, x.calls)}`;
  }

  function blocks(path, list, ctx) { return (list || []).map((b) => block(path, b, ctx)).join(""); }
  function branches(path, brs, ctx, first) {
    return brs.map((br, i) => {
      const kw = !br.cond ? "otherwise" : first === "case" ? "" : i === 0 ? "if" : "else if"; // a match case's cond already reads "case …"
      const n = br.cond ? ++ctx.n : null;
      return `${note(br.note)}<div class="fl-b fl-if${br.exit ? " has-exit" : ""}">
        <div class="fl-row">${n ? `<span class="fl-num">${n}</span>` : `<span class="fl-num o">·</span>`}${kw ? `<span class="fl-kw">${esc(kw)}</span>` : ""}
          ${br.cond ? `<code class="fl-cond">${esc(br.cond)}</code>` : ""}${calls(path, br.calls)}${br.exit ? exitPill(path, br.exit) : ""}${lineLink(path, br)}</div>
        ${!br.exit && (br.body || []).length ? `<div class="fl-in">${blocks(path, br.body, ctx)}</div>` : ""}</div>`;
    }).join("");
  }
  function block(path, b, ctx) {
    const head = note(b.note);
    switch (b.k) {
      case "do": return `${head}<div class="fl-b fl-do"><div class="fl-row"><span class="fl-txt">${esc(b.text)}</span>${calls(path, b.calls)}${lineLink(path, b)}</div></div>`;
      case "if": return head + branches(path, b.branches.concat(b.else ? [b.else] : []), ctx, "if");
      case "match": return `${head}<div class="fl-b fl-box"><div class="fl-h">⋔ depending on <code>${esc(b.subject)}</code>${lineLink(path, b)}</div><div class="fl-in">${branches(path, b.branches, ctx, "case")}</div></div>`;
      case "loop": return `${head}<div class="fl-b fl-box fl-loop"><div class="fl-h">↻ ${esc(b.head)}${calls(path, b.calls)}${lineLink(path, b)}</div><div class="fl-in">${blocks(path, b.body, ctx)}</div>
        ${b.else ? `<div class="fl-h sub">when the loop ends without stopping</div><div class="fl-in">${blocks(path, b.else, ctx)}</div>` : ""}</div>`;
      case "with": return `${head}<div class="fl-b fl-box"><div class="fl-h">⧉ ${esc(b.head)}${calls(path, b.calls)}${lineLink(path, b)}</div><div class="fl-in">${blocks(path, b.body, ctx)}</div></div>`;
      case "try": return `${head}<div class="fl-b fl-box fl-try"><div class="fl-h">⚑ try${lineLink(path, b)}</div><div class="fl-in">${blocks(path, b.body, ctx)}</div>
        ${b.handlers.map((h) => `<div class="fl-h sub">if it fails with <code>${esc(h.type)}</code>${lineLink(path, h)}</div><div class="fl-in">${blocks(path, h.body, ctx)}</div>`).join("")}
        ${b.else ? `<div class="fl-h sub">if nothing failed</div><div class="fl-in">${blocks(path, b.else, ctx)}</div>` : ""}
        ${b.finally ? `<div class="fl-h sub">always, at the end</div><div class="fl-in">${blocks(path, b.finally, ctx)}</div>` : ""}</div>`;
      case "def": return `${head}<div class="fl-b fl-do"><div class="fl-row"><span class="fl-txt">defines ${esc(b.kind)}</span>
        <a href="#" class="fl-call" ${flowAttrs(path, b.qual)}>ƒ ${esc(b.name)}</a>${lineLink(path, b)}</div></div>`;
      default: return `${head}<div class="fl-b fl-end"><div class="fl-row">${exitPill(path, b)}${lineLink(path, b)}</div></div>`;
    }
  }

  function outlineHtml(path, d, gh, why) {
    const rows = (d.outline || []).map((f) => {
      const depth = f.name.split(".").length - 1, long = f.kind === "function" && f.lines >= LONG;
      return f.kind === "class"
        ? `<div class="fl-orow cls" style="padding-left:${depth * 16}px"><b>class ${esc(f.name.split(".").pop())}</b> <span class="muted small">${esc(f.doc)}</span></div>`
        : `<div class="fl-orow" style="padding-left:${depth * 16}px"><a href="#" ${flowAttrs(path, f.name)}>ƒ ${esc(f.name.split(".").pop())}</a>
            <span class="muted small${long ? " fl-long" : ""}">${+f.lines} lines</span>
            ${f.doc ? `<div class="muted small fl-odoc">${esc(f.doc)}</div>` : ""}</div>`;
    }).join("");
    return viewHead("functions in this file", path, `<a href="#" data-codepath="${esc(path)}"><b>&lt;/&gt;</b> code</a>${gh ? ` <a href="${esc(gh)}" target="_blank" rel="noopener">GitHub ↗</a>` : ""}`)
      + (why ? `<p class="muted small">${esc(why)}</p>` : "")
      + `<p class="muted small">Pick a function to see what happens inside it (${LONG}+ lines in orange).</p>`
      + (rows || `<p class="muted">No functions in this file.</p>`);
  }

  async function html(st) {
    const q = new URLSearchParams({ path: st.path }); if (st.fn) q.set("fn", st.fn); if (st.line) q.set("line", st.line);
    const r = await fetch("/api/flow?" + q.toString());
    let d = null; try { d = await r.json(); } catch { d = null; }
    if (!r.ok || !d) return viewHead("inside a function", st.fn || st.path, "") + `<p class="muted">${esc(d?.error || "Could not read this file.")}</p>`;
    const path = d.path || st.path, f = d.fn;
    if (!f) return outlineHtml(path, d, ghUrl(path), st.fn ? `No function named ${st.fn} here (renamed or moved?).` : "");
    const gh = ghUrl(path, f.line), ctx = { n: 0 };
    const body = blocks(path, f.body, ctx);
    const pills = (xs, cls) => xs.map((x) => `<code class="fl-out ${cls}">${esc(x)}</code>`).join(" ");
    return viewHead("inside a function · " + base(path), f.name,
      `<a href="#" data-codepath="${esc(path)}" data-line="${+f.line}"><b>&lt;/&gt;</b> code</a>${gh ? ` <a href="${esc(gh)}" target="_blank" rel="noopener">GitHub ↗</a>` : ""} <a href="#" ${flowAttrs(path, "")}>ƒ all functions (${(d.outline || []).filter((x) => x.kind === "function").length})</a>`)
      + `<div class="fl-sig"><code>${esc(f.name.split(".").pop())}(${esc(f.args.join(", "))})${f.returns ? " → " + esc(f.returns) : ""}</code>
         <span class="muted small">${+f.lines} lines · ${+f.checks} check${f.checks === 1 ? "" : "s"}</span></div>`
      + (f.doc ? `<p class="fl-doc">${esc(f.doc)}</p>` : "")
      + (f.outs.length || f.raises.length ? `<div class="fl-outs">${f.outs.length ? `<span class="muted small">can return</span> ${pills(f.outs, "ret")}` : ""}
          ${f.raises.length ? `<span class="muted small">can raise</span> ${pills(f.raises, "err")}` : ""}</div>` : "")
      + `<p class="muted small">Read top to bottom. Numbered rows are checks; an arrow on the right ends the function there. Headings are the code's own comments; ƒ opens a function it calls.</p>`
      + `<div class="fl">${body || '<p class="muted">Empty function.</p>'}</div>`;
  }

  window.atlasFlow = { html, label: (s) => s.fn ? s.fn.split(".").pop() + "()" : base(s.path) + " functions" };
})();
