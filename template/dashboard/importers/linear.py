#!/usr/bin/env python3
"""Snapshot Linear tickets into dashboard/data/linear.json (stdlib only).

Reads the API key from the LINEAR_API_KEY environment variable (a personal key from Linear > Settings > API; never
commit it). Which tickets: the teams in atlas.config.json `linear.teams`, updated in the last `linear.days` days (default
60) plus everything started or unstarted at any age. No descriptions or comments are copied.

    LINEAR_API_KEY=... python3 dashboard/importers/linear.py

A Claude session can write the same file through the Linear connector instead (same format, `"source": "linear-mcp"`):
see SCHEMA.md "linear.json".
"""

from __future__ import annotations

import json
import os
import sys
import urllib.request
from datetime import date, timedelta
from pathlib import Path

HERE = Path(__file__).resolve().parents[1]
CONFIG = json.loads((HERE / "atlas.config.json").read_text())
OUT = HERE / "data" / "linear.json"
API = "https://api.linear.app/graphql"
QUERY = """query($after: String, $filter: IssueFilter) {
  issues(first: 100, after: $after, filter: $filter) {
    pageInfo { hasNextPage endCursor }
    nodes { identifier title url priority createdAt updatedAt startedAt completedAt branchName
            state { name type } assignee { name displayName } project { name } labels { nodes { name } }
            cycle { number } parent { identifier } }
  }
}"""


def person(u):
    """Display name, never an email address (Linear puts the email in `name` for users without one)."""
    if not u:
        return None
    name = u.get("name") or u.get("displayName") or ""
    if "@" in name:
        name = u.get("displayName") or name.split("@")[0]
    return (
        name.split("@")[0].replace(".", " ").title()
        if "@" in name or name.islower()
        else name
    )


def call(key: str, variables: dict) -> dict:
    req = urllib.request.Request(
        API,
        data=json.dumps({"query": QUERY, "variables": variables}).encode(),
        headers={"Content-Type": "application/json", "Authorization": key},
    )
    with urllib.request.urlopen(req, timeout=60) as r:
        body = json.loads(r.read())
    if body.get("errors"):
        raise RuntimeError(body["errors"])
    return body["data"]["issues"]


def day(ts: str | None) -> str | None:
    return ts[:10] if ts else None


def main() -> int:
    key = os.environ.get("LINEAR_API_KEY")
    if not key:
        print(
            "set LINEAR_API_KEY (Linear > Settings > API > personal key); it is read from the environment only"
        )
        return 1
    cfg = CONFIG.get("linear") or {}
    teams = cfg.get("teams") or []
    since = (date.today() - timedelta(days=int(cfg.get("days", 60)))).isoformat()
    flt: dict = {
        "or": [
            {"updatedAt": {"gt": since}},
            {"state": {"type": {"in": ["started", "unstarted"]}}},
        ]
    }
    if teams:
        flt["team"] = {"key": {"in": teams}}
    items, after = [], None
    while True:
        page = call(key, {"after": after, "filter": flt})
        for n in page["nodes"]:
            items.append(
                {
                    "id": n["identifier"],
                    "title": n["title"],
                    "state": n["state"]["name"],
                    "state_type": n["state"]["type"],
                    "assignee": person(n.get("assignee")),
                    "project": (n.get("project") or {}).get("name"),
                    "priority": n.get("priority") or 0,
                    "labels": [
                        x["name"] for x in (n.get("labels") or {}).get("nodes", [])
                    ],
                    "created": day(n["createdAt"]),
                    "updated": day(n["updatedAt"]),
                    "started": day(n.get("startedAt")),
                    "completed": day(n.get("completedAt")),
                    "cycle": (n.get("cycle") or {}).get("number"),
                    "parent": (n.get("parent") or {}).get("identifier"),
                    "branch": n.get("branchName"),
                    "url": n["url"],
                }
            )
        if not page["pageInfo"]["hasNextPage"]:
            break
        after = page["pageInfo"]["endCursor"]
    items.sort(key=lambda i: i["updated"] or "", reverse=True)
    OUT.write_text(
        json.dumps(
            {
                "updated": date.today().isoformat(),
                "source": "linear-api",
                "workspace": cfg.get("workspace"),
                "teams": teams,
                "items": items,
            },
            indent=1,
            ensure_ascii=False,
        )
        + "\n"
    )
    print(f"{len(items)} tickets -> {OUT.relative_to(HERE.parent)}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
