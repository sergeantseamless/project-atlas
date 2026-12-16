#!/usr/bin/env python3
"""Maintain the Atlas docs registry (dashboard/data/docs.json) and its change log (docs_changes.jsonl).

The registry holds links + metadata only; Notion / Google stay the source of truth. Repo markdown is scanned from git.
Notion / Google text is cached in data/docs_cache/<id>.md (git-ignored) when NOTION_TOKEN / GOOGLE_OAUTH_TOKEN is set.

    python3 dashboard/importers/docs.py [--seed TSV] [--no-fetch]
    python3 dashboard/importers/docs.py --write-cache ID FILE     # fill the cache from a markdown file

Without tokens there are no network calls. Editors are stored as names, never emails.
"""

from __future__ import annotations

import argparse
import csv
import json
import os
import re
import shutil
import subprocess
import sys
import urllib.parse
import urllib.request
from datetime import datetime, timezone
from pathlib import Path

HERE = Path(__file__).resolve().parents[1]
REPO = HERE.parent
OUT = HERE / "data" / "docs.json"
CHANGES = HERE / "data" / "docs_changes.jsonl"
CACHE = HERE / "data" / "docs_cache"
NOTION_VERSION = "2022-06-28"
SKIP = re.compile(r"(^|/)(\.[^/]+|vendor|node_modules)/")
ROOT_NAMES = re.compile(r"^(README|CLAUDE|RUNBOOK)\.md$|_PLAN\.md$|DESIGN.*\.md$")


DOC_ID = re.compile(r"[a-z0-9][a-z0-9_-]{0,100}")


def cache_file(doc_id: str) -> Path:
    """The cache file for a doc id; refuses an id that is not a plain name (a hand-edited docs.json)."""
    if not DOC_ID.fullmatch(doc_id or ""):
        raise ValueError(f"invalid doc id {doc_id!r}")
    return CACHE / f"{doc_id}.md"


def open_cache() -> None:
    """Create the cache folder, refusing when git would commit it (private Notion/Google text)."""
    here = str(Path(__file__).resolve().parent)
    if here not in sys.path:
        sys.path.insert(0, here)
    from cloud import git_ignored  # same check the cloud importer makes

    if git_ignored(CACHE / "x.md") is False:
        sys.exit(
            f"{CACHE} is not git-ignored, so its private text could be committed; "
            "add it to .gitignore (new_atlas.py adds the lines)"
        )
    CACHE.mkdir(parents=True, exist_ok=True)


def now_iso() -> str:
    return datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")


def area_of(path: str, rules: list[tuple[str, str]]) -> str:
    for prefix, area in rules:  # sorted longest prefix first
        if path == prefix.rstrip("/") or path.startswith(prefix):
            return area
    return "other"


def git(repo: Path, *args: str) -> str:
    return subprocess.run(
        ["git", *args], cwd=repo, capture_output=True, text=True, check=True
    ).stdout


def slug(text: str) -> str:
    return re.sub(r"[^a-z0-9]+", "-", text.lower()).strip("-")


def person(name: str | None) -> str | None:
    """A display name; if only an email is known, the capitalized part before @."""
    if name and "@" in name:
        name = name.split("@")[0].replace(".", " ").replace("_", " ").title()
    return name or None


def repo_kind(path: str) -> str:
    base = Path(path).name
    if "RUNBOOK" in base:
        return "runbook"
    if "_PLAN" in base:
        return "plan"
    if "DESIGN" in base or "docs/specs/" in path:
        return "design"
    if base in ("README.md", "CLAUDE.md"):
        return "reference"
    return "notes"


def first_heading(repo: Path, path: str) -> str:
    try:
        for line in (repo / path).read_text(errors="replace").splitlines():
            if line.startswith("# "):
                return line[2:].strip()
    except OSError:
        pass
    return Path(path).name


def scan_repo(repo: Path, areas: dict, skip: list[str] | None = None) -> list[dict]:
    """Markdown docs tracked in git. `areas` is the config `areas` map (paths -> area, longest prefix wins);
    `skip` = extra path regexes to leave out (config `docs.skip`, e.g. generated reports).
    """
    extra = [re.compile(x) for x in (skip or [])]
    rules = sorted(
        ((p, a) for a, d in areas.items() for p in d.get("paths", [])),
        key=lambda r: -len(r[0]),
    )
    files = git(repo, "ls-files", "-z", "--", "*.md").split("\0")
    items, seen = [], set()
    for path in sorted(f for f in files if f):
        parts = path.split("/")
        if (
            SKIP.search(path)
            or path.startswith("dashboard/vendor/")
            or any(x.search(path) for x in extra)
        ):
            continue
        if not (
            path.startswith("docs/")
            or (len(parts) <= 4 and ROOT_NAMES.search(parts[-1]))
        ):
            continue
        out = git(repo, "log", "-1", "--format=%cs%x09%an", "--", path).strip()
        edited, _, by = out.partition("\t")
        base = ("repo-" + slug(path[:-3]))[:80].rstrip("-")
        doc_id, n = base, 2
        while doc_id in seen:
            doc_id, n = f"{base}-{n}", n + 1
        seen.add(doc_id)
        item = {
            "id": doc_id,
            "title": first_heading(repo, path),
            "source": "repo",
            "url": path,
            "area": area_of(path, rules),
            "kind": repo_kind(path),
            "path": path,
        }
        if edited:
            item["last_edited"] = edited
            item["last_edited_by"] = person(by)
        items.append(item)
    return items


def diff_registry(old: list[dict], new: list[dict], today: str) -> list[dict]:
    """Change-log lines between two item lists. Only repo items can be `removed`."""
    before = {i["id"]: i for i in old}
    after = {i["id"] for i in new}
    out = []

    def line(item: dict, change: str) -> dict:
        return {
            "date": today,
            "id": item["id"],
            "title": item.get("title") or item["id"],
            "last_edited": item.get("last_edited"),
            "by": item.get("last_edited_by"),
            "change": change,
        }

    for i in new:
        prev = before.get(i["id"])
        if prev is None:
            out.append(line(i, "new"))
        elif prev.get("title") != i.get("title"):
            out.append(line(i, "renamed"))
        elif prev.get("last_edited") != i.get("last_edited"):
            out.append(line(i, "edited"))
    for i in old:
        if i["id"] not in after and i.get("source") == "repo":
            out.append(line(i, "removed"))
    return out


def blocks_to_md(blocks: list[dict], depth: int = 0) -> str:
    """Notion block objects -> plain markdown. Unknown block types fall back to their plain text."""
    lines, num = [], 0
    pad = "  " * depth
    for b in blocks:
        t = b.get("type", "")
        body = b.get(t) or {}
        text = "".join(r.get("plain_text", "") for r in body.get("rich_text", []))
        num = num + 1 if t == "numbered_list_item" else 0
        if t.startswith("heading_"):
            lines.append("#" * int(t[-1]) + " " + text)
        elif t == "bulleted_list_item":
            lines.append(f"{pad}- {text}")
        elif t == "numbered_list_item":
            lines.append(f"{pad}{num}. {text}")
        elif t == "to_do":
            lines.append(f"{pad}- [{'x' if body.get('checked') else ' '}] {text}")
        elif t == "code":
            lines.append(f"```{body.get('language', '')}\n{text}\n```")
        elif t == "quote":
            lines.append("> " + text)
        elif t == "child_page":
            nid = b.get("id", "").replace("-", "")
            lines.append(f"[{body.get('title', '')}](https://www.notion.so/{nid})")
        elif t == "divider":
            lines.append("---")
        else:
            lines.append(text)
        if b.get("children"):
            lines.append(blocks_to_md(b["children"], depth + 1))
    return "\n\n".join(x for x in lines if x != "") + "\n"


def http_json(url: str, headers: dict) -> dict:
    req = urllib.request.Request(url, headers=headers)
    with urllib.request.urlopen(req, timeout=30) as r:
        return json.load(r)


def notion_blocks(block_id: str, headers: dict) -> list[dict]:
    blocks, cursor = [], None
    while True:
        q = "?page_size=100" + (f"&start_cursor={cursor}" if cursor else "")
        url = f"https://api.notion.com/v1/blocks/{block_id}/children{q}"
        page = http_json(url, headers)
        blocks += page["results"]
        cursor = page.get("next_cursor")
        if not page.get("has_more"):
            break
    for b in blocks:
        if b.get("has_children") and b["type"] != "child_page":
            b["children"] = notion_blocks(b["id"], headers)
    return blocks


def notion_user(user_id: str, headers: dict) -> str | None:
    try:
        u = http_json(f"https://api.notion.com/v1/users/{user_id}", headers)
    except OSError:
        return None
    return person(u.get("name") or (u.get("person") or {}).get("email"))


def refresh_notion(items: list[dict], token: str) -> None:
    headers = {"Authorization": f"Bearer {token}", "Notion-Version": NOTION_VERSION}
    open_cache()
    for it in items:
        if it["source"] != "notion":
            continue
        ids = re.findall(r"[0-9a-f]{32}", it["url"].replace("-", ""))
        if not ids:
            print(f"notion {it['id']}: no page id in url, skipped", file=sys.stderr)
            continue
        page_id = ids[-1]
        try:
            cached = cache_file(it["id"])
            page = http_json(f"https://api.notion.com/v1/pages/{page_id}", headers)
            edited = page["last_edited_time"]
            if edited == it.get("last_edited") and cached.exists():
                continue
            # write the cache first: a failed fetch must not mark the page as current
            cached.write_text(blocks_to_md(notion_blocks(page_id, headers)))
            by = (page.get("last_edited_by") or {}).get("id")
            it["last_edited"] = edited
            it["last_edited_by"] = notion_user(by, headers) if by else None
            it["fetched"] = now_iso()
        except (OSError, KeyError, ValueError) as e:
            print(f"notion {it['id']}: {e}", file=sys.stderr)


def refresh_google(items: list[dict], token: str) -> None:
    headers = {"Authorization": f"Bearer {token}"}
    open_cache()
    for it in items:
        if it["source"] not in ("gdoc", "gsheet"):
            continue
        m = re.search(r"/d/([\w-]+)", it["url"])
        if not m:
            continue
        base = f"https://www.googleapis.com/drive/v3/files/{m.group(1)}"
        try:
            cached = cache_file(it["id"])
            meta = http_json(
                f"{base}?fields=modifiedTime,lastModifyingUser(displayName)", headers
            )
            if meta["modifiedTime"] == it.get("last_edited") and cached.exists():
                continue
            mime = "text/markdown" if it["source"] == "gdoc" else "text/csv"
            url = f"{base}/export?mimeType={urllib.parse.quote(mime)}"
            with urllib.request.urlopen(
                urllib.request.Request(url, headers=headers), timeout=60
            ) as r:
                cached.write_bytes(r.read())
            it["last_edited"] = meta["modifiedTime"]
            user = (meta.get("lastModifyingUser") or {}).get("displayName")
            it["last_edited_by"] = person(user)
            it["fetched"] = now_iso()
        except (OSError, KeyError, ValueError) as e:
            print(f"google {it['id']}: {e}", file=sys.stderr)


def source_of(url: str) -> str:
    u = urllib.parse.urlparse(url)
    if u.netloc.endswith("notion.so") or u.netloc.endswith("notion.site"):
        return "notion"
    if u.netloc == "docs.google.com":
        for kind, name in (
            ("document", "gdoc"),
            ("spreadsheets", "gsheet"),
            ("presentation", "gslides"),
        ):
            if f"/{kind}/" in u.path:
                return name
    return "url"


def seed_rows(tsv: Path) -> list[dict]:
    rows = []
    with tsv.open(newline="") as f:
        for r in csv.DictReader(f, delimiter="\t"):
            if not (r.get("url") or "").startswith("https://"):
                print(
                    f"skipping {r.get('id')}: only https:// links are allowed",
                    file=sys.stderr,
                )
                continue
            if not DOC_ID.fullmatch(r.get("id") or ""):
                print(f"skipping {r.get('id')!r}: invalid id", file=sys.stderr)
                continue
            item = {k: r[k] for k in ("id", "title", "url", "area", "kind") if r.get(k)}
            item["source"] = source_of(r["url"])
            if r.get("hub"):
                item["hub"] = r["hub"]
            rows.append(item)
    return rows


def write_cache(doc_id: str, src: Path) -> int:
    reg = json.loads(OUT.read_text())
    item = next((i for i in reg["items"] if i["id"] == doc_id), None)
    if item is None:
        print(f"unknown doc id: {doc_id}", file=sys.stderr)
        return 1
    try:
        target = cache_file(doc_id)
    except ValueError as e:
        print(e, file=sys.stderr)
        return 1
    open_cache()
    shutil.copyfile(src, target)
    item["fetched"] = now_iso()
    OUT.write_text(json.dumps(reg, indent=1, ensure_ascii=False) + "\n")
    print(f"cached {doc_id} <- {src}")
    return 0


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(description=__doc__.split("\n")[0])
    ap.add_argument("--seed", type=Path, help="TSV of curated docs; adds new rows")
    ap.add_argument("--no-fetch", action="store_true", help="skip Notion / Google")
    ap.add_argument("--write-cache", nargs=2, metavar=("ID", "FILE"))
    args = ap.parse_args(argv)
    if args.write_cache:
        return write_cache(args.write_cache[0], Path(args.write_cache[1]))

    prev = json.loads(OUT.read_text()) if OUT.exists() else {"items": []}
    old = prev["items"]
    items = [json.loads(json.dumps(i)) for i in old if i["source"] != "repo"]
    have = {i["id"] for i in items}
    if args.seed:
        items += [r for r in seed_rows(args.seed) if r["id"] not in have]
    cfg = json.loads((HERE / "atlas.config.json").read_text())
    items += scan_repo(
        REPO, cfg.get("areas") or {}, (cfg.get("docs") or {}).get("skip")
    )

    notion = os.environ.get("NOTION_TOKEN")
    google = os.environ.get("GOOGLE_OAUTH_TOKEN")
    if not args.no_fetch:
        if notion:
            refresh_notion(items, notion)
        if google:
            refresh_google(items, google)
        if not (notion or google):
            print(
                "No NOTION_TOKEN / GOOGLE_OAUTH_TOKEN set: registry left as is. To refresh\n"
                "Notion text, ask Claude to fetch the pages via the Notion connector and store\n"
                "each with: python3 dashboard/importers/docs.py --write-cache <id> <file.md>"
            )

    today = datetime.now(timezone.utc).strftime("%Y-%m-%d")
    changes = diff_registry(old, items, today)
    if changes:
        with CHANGES.open("a") as f:
            f.writelines(json.dumps(c, ensure_ascii=False) + "\n" for c in changes)
    if changes or items != old or not OUT.exists():
        updated = now_iso()
    else:
        updated = prev.get("updated", now_iso())
    OUT.write_text(
        json.dumps({"updated": updated, "items": items}, indent=1, ensure_ascii=False)
        + "\n"
    )
    print(f"docs.json: {len(items)} items, {len(changes)} change line(s)")
    return 0


if __name__ == "__main__":
    sys.exit(main())
