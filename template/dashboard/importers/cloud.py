#!/usr/bin/env python3
"""Snapshot a cloud account (v1: AWS) for the Atlas Cloud tab, read-only, into <level data dir>/cloud_cache/cloud.json.

    python3 dashboard/importers/cloud.py [--root DIR] [--scope REL] [--no-cost] [--regions r1,r2]

Settings come from the level's merged `cloud` config (atlas.config.json / scope.json, deep-merged like the rest):
profile, regions, group_tags, keep_tags, count_only, max_items_per_type, cost. The snapshot is git-ignored.

Read-only by construction: every AWS call goes through ReadOnlyAWS, which refuses any operation outside ALLOWED
before a client is even created. Nothing that returns secret values, env vars or parameters is on the list.
boto3 is imported in main() only, so the rest of the Atlas stays stdlib.
"""

from __future__ import annotations

import argparse
import json
import os
import re
import subprocess
import sys
import threading
from concurrent.futures import ThreadPoolExecutor
from datetime import date, datetime, timedelta, timezone
from pathlib import Path

HERE = Path(__file__).resolve().parents[1]
REPO = HERE.parent
sys.path.insert(0, str(HERE))
import scopes  # noqa: E402  (levels: discovery + config merge)

# The only (service, operation) pairs this importer may call (boto3 snake_case names). Pairs, not names:
# describe_cluster / list_clusters / get_resources also exist on services that return configs (EMR, ECS, ...).
ALLOWED = frozenset(
    {
        ("resourcegroupstaggingapi", "get_resources"),
        ("ec2", "describe_vpcs"),
        ("eks", "list_clusters"),
        ("eks", "describe_cluster"),
        ("sagemaker", "list_endpoints"),
        ("rds", "describe_db_clusters"),
        ("s3", "list_buckets"),
        ("ce", "get_cost_and_usage"),
        ("sts", "get_caller_identity"),
    }
)
SERVICES = frozenset(svc for svc, _ in ALLOWED)
# op -> (request token, response token) for manual pagination
TOKENS = {
    "get_resources": ("PaginationToken", "PaginationToken"),
    "describe_vpcs": ("NextToken", "NextToken"),
    "list_clusters": ("nextToken", "nextToken"),
    "list_endpoints": ("NextToken", "NextToken"),
    "describe_db_clusters": ("Marker", "Marker"),
    "list_buckets": ("ContinuationToken", "ContinuationToken"),
}
SECRETISH = scopes.SECRET_TAG  # shared with serve.py --check
MAX_TAG_VALUE = 200
UNTAGGED = "(untagged)"
# ARNs whose resource part is a bare name (no "type/" or "type:" prefix)
BARE = {"s3": "bucket", "sns": "topic", "sqs": "queue"}
LOGIN_ERRORS = {
    "SSOTokenLoadError",
    "UnauthorizedSSOTokenError",
    "TokenRetrievalError",
    "NoCredentialsError",
    "SSOError",
    "ProfileNotFound",
}


class NotAllowed(RuntimeError):
    """An AWS operation outside the read-only allowlist was requested."""


def err_text(e: Exception) -> str:
    """An exception as stored in `errors`: assumed-role / user ARNs (session names are often emails) redacted."""
    msg = f"{type(e).__name__}: {e}"
    msg = re.sub(
        r"arn:(aws[\w-]*):sts::\d*:assumed-role/\S+",
        r"arn:\1:sts::...:assumed-role/<redacted>",
        msg,
    )
    msg = re.sub(
        r"arn:(aws[\w-]*):iam::\d*:user/\S+", r"arn:\1:iam::...:user/<redacted>", msg
    )
    msg = re.sub(r"[\w.+-]+@[\w-]+\.[\w.-]+", "<email>", msg)
    return msg[:300]


def now_iso() -> str:
    return datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")


def iso(v) -> str | None:
    if v is None:
        return None
    return v.isoformat() if hasattr(v, "isoformat") else str(v)


# ------------------------------------------------------------------------------------- AWS wrapper
class ReadOnlyAWS:
    """The single door to AWS: every call is checked against ALLOWED before a client exists."""

    def __init__(self, session):
        self._session = session
        self._clients: dict = {}
        self._lock = threading.Lock()

    def _client(self, service: str, region: str):
        if service not in SERVICES:
            raise NotAllowed(f"{service} is not an allowlisted service")
        key = (service, region)
        with self._lock:  # boto3 sessions are not thread-safe; clients are
            if key not in self._clients:
                self._clients[key] = self._session.client(service, region_name=region)
            return self._clients[key]

    def call(self, service: str, region: str, op: str, **kw) -> dict:
        if (service, op) not in ALLOWED:
            raise NotAllowed(f"{service}.{op} is not on the read-only allowlist")
        return getattr(self._client(service, region), op)(**kw)

    def pages(self, service: str, region: str, op: str, **kw):
        if (service, op) not in ALLOWED:
            raise NotAllowed(f"{service}.{op} is not on the read-only allowlist")
        req, resp = TOKENS[op]
        while True:
            page = self.call(service, region, op, **kw)
            yield page
            tok = page.get(resp)
            if not tok:
                return
            kw = {**kw, req: tok}


# ------------------------------------------------------------------------------------- parsing
def name_of(svc: str, typ: str, rest: str, segs: list[str]) -> str:
    """A readable name from the ARN when there is no Name tag (the last segment, with a few per-type rules)."""
    if svc == "logs" and rest.startswith("log-group:"):
        return re.sub(r":\*$", "", rest[len("log-group:") :]) or rest
    if svc == "ecs" and "/" in rest:
        return rest.split("/", 1)[1]  # task-definition/family:rev, service/cluster/name
    if svc == "elasticloadbalancing" and len(segs) >= 3:
        # loadbalancer|listener|listener-rule/(app|net|gwy)/<lb name>/<ids...>; targetgroup/<name>/<id>
        return segs[2] if segs[1] in ("app", "net", "gwy") else segs[1]
    if svc == "apigateway" and len(segs) >= 4:
        return f"{segs[1]}/{segs[-1]}"  # <api id>/<stage>
    segs = [x for x in segs if x != "*"]
    return segs[-1] if segs else rest


def parse_arn(arn: str) -> tuple[str, str, str, str]:
    """ARN -> (service, type, arn region, name). s3 -> bucket; apigateway -> the deepest collection (stage, ...)."""
    parts = arn.split(":", 5)
    svc = parts[2] if len(parts) > 2 else ""
    region = parts[3] if len(parts) > 3 else ""
    rest = parts[5] if len(parts) > 5 else ""
    segs = [s for s in re.split(r"[/:]", rest) if s]
    if (
        svc == "apigateway"
    ):  # /restapis/<id>/stages/<name>: collections sit at even positions
        col = segs[((len(segs) - 1) // 2) * 2] if segs else ""
        typ = (col[:-1] if col.endswith("s") else col) or "restapi"
    elif svc in BARE and not re.search(r"[/:]", rest):
        typ = BARE[svc]
    elif not re.search(r"[/:]", rest):
        typ = svc  # a bare name of a service with one kind of resource
    else:
        typ = re.split(r"[/:]", rest)[0] or svc
    return svc, typ or svc, region, name_of(svc, typ, rest, segs)


def is_count_only(svc: str, typ: str, patterns) -> bool:
    return f"{svc}:{typ}" in patterns or f"{svc}:*" in patterns


def clean_tags(tags: dict) -> dict:
    """Drop secret-like keys and long values, whatever the config says."""
    return {
        str(k): str(v)
        for k, v in (tags or {}).items()
        if not SECRETISH.search(str(k)) and len(str(v)) <= MAX_TAG_VALUE
    }


def group_values(tags: dict, group_tags: list[dict]) -> dict:
    """{group id: value of the first key present (non-empty), else "(untagged)"}. `tags` must be clean."""
    out = {}
    for g in group_tags:
        out[g["id"]] = next(
            (tags[k] for k in g.get("keys") or [] if tags.get(k)), UNTAGGED
        )
    return out


def kept_tags(tags: dict, keep: set) -> dict:
    return {k: v for k, v in tags.items() if k in keep}


def tag_list(lst) -> dict:
    return {t.get("Key"): t.get("Value", "") for t in lst or [] if t.get("Key")}


# ------------------------------------------------------------------------------------- collection
def _rec(store: dict, arn: str, region: str, tags: dict | None = None, extra=None):
    r = store.setdefault(arn, {"arn": arn, "region": region, "tags": {}, "extra": {}})
    r["tags"].update(tags or {})
    r["extra"].update({k: v for k, v in (extra or {}).items() if v is not None})
    return r


def collect_region(
    aws: ReadOnlyAWS, region: str, account: str, partition: str = "aws"
) -> dict:
    """One region: tagged resources plus structure calls. A failing call is an error; the region carries on."""
    res: dict = {}
    vpcs: list = []
    clusters: list = []
    errors: list = []

    def guard(call_name, fn):
        try:
            fn()
        except NotAllowed:
            raise
        except Exception as e:  # recorded, the snapshot continues
            errors.append(
                {
                    "region": region,
                    "call": call_name,
                    "error": err_text(e),
                }
            )

    def tagged():
        for page in aws.pages(
            "resourcegroupstaggingapi", region, "get_resources", ResourcesPerPage=100
        ):
            for m in page.get("ResourceTagMappingList") or []:
                arn = m.get("ResourceARN")
                if arn:
                    _rec(res, arn, region, tag_list(m.get("Tags")))

    def vpc():
        for page in aws.pages("ec2", region, "describe_vpcs"):
            for v in page.get("Vpcs") or []:
                tags = tag_list(v.get("Tags"))
                owner = v.get("OwnerId") or account
                arn = f"arn:{partition}:ec2:{region}:{owner}:vpc/{v['VpcId']}"
                extra = {
                    "cidr": v.get("CidrBlock"),
                    "is_default": bool(v.get("IsDefault")),
                    "state": v.get("State"),
                }
                _rec(res, arn, region, tags, extra)
                vpcs.append(
                    {
                        "id": v["VpcId"],
                        "arn": arn,
                        "region": region,
                        "name": clean_tags(tags).get("Name"),
                        **extra,
                    }
                )

    def eks():
        names = []
        for page in aws.pages("eks", region, "list_clusters"):
            names += page.get("clusters") or []
        for n in names:
            c = aws.call("eks", region, "describe_cluster", name=n).get("cluster") or {}
            arn = c.get("arn") or f"arn:{partition}:eks:{region}:{account}:cluster/{n}"
            extra = {
                "version": c.get("version"),
                "status": c.get("status"),
                "vpc": (c.get("resourcesVpcConfig") or {}).get("vpcId"),
                "created": iso(c.get("createdAt")),
            }
            _rec(res, arn, region, c.get("tags") or {}, extra)
            clusters.append({"name": n, "arn": arn, "region": region, **extra})

    def endpoints():
        for page in aws.pages("sagemaker", region, "list_endpoints", MaxResults=100):
            for e in page.get("Endpoints") or []:
                _rec(
                    res,
                    e["EndpointArn"],
                    region,
                    None,
                    {
                        "status": e.get("EndpointStatus"),
                        "created": iso(e.get("CreationTime")),
                        "modified": iso(e.get("LastModifiedTime")),
                    },
                )

    def rds():
        for page in aws.pages("rds", region, "describe_db_clusters"):
            for c in page.get("DBClusters") or []:
                _rec(
                    res,
                    c["DBClusterArn"],
                    region,
                    tag_list(c.get("TagList")),
                    {
                        "engine": c.get("Engine"),
                        "engine_version": c.get("EngineVersion"),
                        "status": c.get("Status"),
                        "created": iso(c.get("ClusterCreateTime")),
                    },
                )

    for name, fn in (
        ("get_resources", tagged),
        ("describe_vpcs", vpc),
        ("eks", eks),
        ("list_endpoints", endpoints),
        ("describe_db_clusters", rds),
    ):
        guard(name, fn)
    return {"resources": res, "vpcs": vpcs, "clusters": clusters, "errors": errors}


def collect_buckets(aws: ReadOnlyAWS) -> tuple[list, list]:
    out, errors = [], []
    try:
        for page in aws.pages("s3", "us-east-1", "list_buckets", MaxBuckets=1000):
            for b in page.get("Buckets") or []:
                out.append(
                    {
                        "name": b["Name"],
                        "created": iso(b.get("CreationDate")),
                        "region": b.get("BucketRegion"),
                    }
                )
    except NotAllowed:
        raise
    except Exception as e:
        errors.append(
            {
                "region": "global",
                "call": "list_buckets",
                "error": err_text(e),
            }
        )
    return out, errors


# ------------------------------------------------------------------------------------- cost
def _amount(m: dict) -> float:
    return float(((m or {}).get("UnblendedCost") or {}).get("Amount") or 0)


def _months(resp: dict, prefix: str = "") -> dict:
    """{YYYY-MM: {group: amount}} from a grouped MONTHLY response; tag keys lose their "key$" prefix."""
    out: dict = {}
    for r in resp.get("ResultsByTime") or []:
        month = r["TimePeriod"]["Start"][:7]
        bucket = out.setdefault(month, {})
        for g in r.get("Groups") or []:
            k = g["Keys"][0]
            if prefix and k.startswith(prefix):
                k = k[len(prefix) :]
            k = k or UNTAGGED
            bucket[k] = round(bucket.get(k, 0) + _amount(g.get("Metrics")), 2)
    return out


def collect_cost(
    aws: ReadOnlyAWS, cost_cfg: dict, today: date
) -> tuple[dict | None, list]:
    """Four Cost Explorer calls ($0.01 each): monthly by service, by region, by tag, and the daily total."""
    errors: list = []
    n = min(36, max(1, int(cost_cfg.get("months") or 6)))  # CE keeps at most ~38 months
    y, m = today.year, today.month - n
    while m <= 0:
        y, m = y - 1, m + 12
    start, end = date(y, m, 1).isoformat(), today.isoformat()
    if start >= end:
        return None, errors
    base = {
        "TimePeriod": {"Start": start, "End": end},
        "Granularity": "MONTHLY",
        "Metrics": ["UnblendedCost"],
    }
    notes = []

    def ce(name, **kw):
        try:
            r = aws.call("ce", "us-east-1", "get_cost_and_usage", **kw)
            if r.get("NextPageToken"):
                notes.append(
                    f"{name}: more groups than one page; only the first page kept"
                )
            return r
        except NotAllowed:
            raise
        except Exception as e:
            errors.append(
                {
                    "region": "global",
                    "call": f"get_cost_and_usage:{name}",
                    "error": err_text(e),
                }
            )
            return None

    svc = ce("service", **base, GroupBy=[{"Type": "DIMENSION", "Key": "SERVICE"}])
    if svc is None:
        return None, errors
    reg = ce("region", **base, GroupBy=[{"Type": "DIMENSION", "Key": "REGION"}])
    tag = cost_cfg.get("group_tag")
    by_tag = None
    if tag and SECRETISH.search(tag):
        notes.append(f"cost.group_tag {tag!r} looks secret-like; cost by tag skipped")
        tag = None
    if tag:
        r = ce("tag", **base, GroupBy=[{"Type": "TAG", "Key": tag}])
        by_tag = _months(r, tag + "$") if r else None
        if r is None:
            notes.append(f"cost by tag {tag!r} failed (see errors)")
        if by_tag is not None and all(set(v) <= {UNTAGGED} for v in by_tag.values()):
            by_tag = None
            notes.append(f"tag {tag!r} not activated as a cost allocation tag")
    d0 = (today - timedelta(days=30)).isoformat()
    daily = ce(
        "daily",
        TimePeriod={"Start": d0, "End": end},
        Granularity="DAILY",
        Metrics=["UnblendedCost"],
    )
    by_svc, by_reg = _months(svc), _months(reg) if reg else {}
    months = []
    for r in svc.get("ResultsByTime") or []:
        mo = r["TimePeriod"]["Start"][:7]
        s = by_svc.get(mo, {})
        months.append(
            {
                "month": mo,
                "partial": mo == today.isoformat()[:7],
                "total": round(sum(s.values()), 2),
                "by_service": dict(sorted(s.items(), key=lambda kv: -kv[1])),
                "by_region": dict(
                    sorted(by_reg.get(mo, {}).items(), key=lambda kv: -kv[1])
                ),
                "by_group": (
                    None
                    if by_tag is None
                    else dict(sorted(by_tag.get(mo, {}).items(), key=lambda kv: -kv[1]))
                ),
            }
        )
    days = [
        {"date": r["TimePeriod"]["Start"], "total": round(_amount(r.get("Total")), 2)}
        for r in (daily or {}).get("ResultsByTime") or []
    ]
    return {
        "currency": "USD",
        "group_tag": tag,
        "months": months,
        "daily": days,
        "note": "; ".join(notes) or None,
    }, errors


# ------------------------------------------------------------------------------------- assembly
def cap_fairly(lst: list[dict], cap: int) -> tuple[list[dict], dict]:
    """At most `cap` items, shared across regions (water-filling: a small region keeps all of its items, the rest split
    evenly), so no region disappears. Returns (kept, {region: dropped})."""
    per: dict = {}
    for x in sorted(lst, key=lambda x: (x["name"], x["arn"])):
        per.setdefault(x["region"], []).append(x)
    n = {r: 0 for r in per}
    left = min(cap, len(lst))
    while left:
        for r in sorted(per):
            if left and n[r] < len(per[r]):
                n[r] += 1
                left -= 1
    kept = [x for r in sorted(per) for x in per[r][: n[r]]]
    return kept, {r: len(per[r]) - n[r] for r in sorted(per) if len(per[r]) > n[r]}


def build(
    cfg: dict, collected: list[dict], buckets: list[dict], partition: str = "aws"
) -> dict:
    """Pure: raw records -> counts (every resource), capped items (itemized types), vpcs, clusters, capped."""
    group_tags = [g for g in cfg.get("group_tags") or [] if g.get("id")]
    count_only = set(cfg.get("count_only") or [])
    keep = set(cfg.get("keep_tags") or []) | {
        k for g in group_tags for k in g.get("keys") or []
    }
    cap = max(1, int(cfg.get("max_items_per_type") or 5000))
    res: dict = {}
    vpcs, clusters, errors = [], [], []
    for c in collected:  # regions in config order; union by ARN
        for arn, r in c["resources"].items():
            _rec(res, arn, r["region"], r["tags"], r["extra"])
        vpcs += c["vpcs"]
        clusters += c["clusters"]
        errors += c["errors"]
    for b in buckets:
        arn = f"arn:{partition}:s3:::{b['name']}"
        rec = _rec(
            res, arn, b.get("region") or "global", None, {"created": b.get("created")}
        )
        if b.get("region"):
            rec["region"] = b["region"]
    counts: dict = {}
    by_type: dict = {}
    for arn, r in res.items():
        svc, typ, arn_region, last = parse_arn(arn)
        region = arn_region or (r["region"] if svc == "s3" else "global")
        tags = clean_tags(r["tags"])
        g = group_values(tags, group_tags)
        key = (region, svc, typ, tuple(g[x["id"]] for x in group_tags))
        counts[key] = counts.get(key, 0) + 1
        if is_count_only(svc, typ, count_only):
            continue
        by_type.setdefault(f"{svc}:{typ}", []).append(
            {
                "arn": arn,
                "name": tags.get("Name") or last,
                "service": svc,
                "type": typ,
                "region": region,
                "g": g,
                "tags": kept_tags(tags, keep),
                "extra": r["extra"],
            }
        )
    items, capped, capped_by_region = [], {}, {}
    for t in sorted(by_type):
        lst = by_type[t]
        if len(lst) > cap:
            lst, dropped = cap_fairly(lst, cap)
            capped[t] = sum(dropped.values())
            capped_by_region[t] = dropped
        items += sorted(lst, key=lambda x: (x["region"], x["name"], x["arn"]))
    return {
        "group_tags": [
            {"id": g["id"], "label": g.get("label") or g["id"]} for g in group_tags
        ],
        "counts": [
            {
                "region": k[0],
                "service": k[1],
                "type": k[2],
                "g": dict(zip([x["id"] for x in group_tags], k[3])),
                "n": n,
            }
            for k, n in sorted(counts.items())
        ],
        "items": items,
        "vpcs": vpcs,
        "clusters": clusters,
        "capped": capped,
        "capped_by_region": capped_by_region,
        "errors": errors,
    }


def snapshot(
    session,
    cfg: dict,
    regions: list[str],
    with_cost: bool = True,
    today: date | None = None,
) -> dict:
    """Collect everything (one thread per region) and assemble the cloud.json object."""
    aws = ReadOnlyAWS(session)
    # login problems surface here, before the threads
    ident = aws.call("sts", "us-east-1", "get_caller_identity")
    account = str(ident.get("Account") or "")
    arn_parts = str(ident.get("Arn") or "").split(":")
    partition = arn_parts[1] if len(arn_parts) > 1 and arn_parts[1] else "aws"
    with ThreadPoolExecutor(max_workers=max(1, len(regions))) as pool:
        futs = [
            pool.submit(collect_region, aws, r, account, partition) for r in regions
        ]
        collected = []
        for r, f in zip(regions, futs):
            try:
                collected.append(f.result())
            except NotAllowed:
                raise
            except Exception as e:  # pragma: no cover (collect_region guards its calls)
                collected.append(
                    {
                        "resources": {},
                        "vpcs": [],
                        "clusters": [],
                        "errors": [
                            {"region": r, "call": "region", "error": str(e)[:300]}
                        ],
                    }
                )
    buckets, b_err = collect_buckets(aws)
    out = build(cfg, collected, buckets, partition)
    out["errors"] += b_err
    cost = None
    if with_cost:
        cost, c_err = collect_cost(aws, cfg.get("cost") or {}, today or date.today())
        out["errors"] += c_err
    return {
        "version": 1,
        "generated": now_iso(),
        "provider": cfg.get("provider") or "aws",
        "label": cfg.get("label") or "",
        "account": account,
        "regions": list(regions),
        "count_only": sorted(cfg.get("count_only") or []),
        **{
            k: out[k]
            for k in (
                "group_tags",
                "counts",
                "items",
                "vpcs",
                "clusters",
                "capped",
                "capped_by_region",
            )
        },
        "cost": cost,
        "errors": out["errors"],
    }


def write_atomic(path: Path, obj: dict) -> int:
    path.parent.mkdir(parents=True, exist_ok=True)
    body = json.dumps(obj, ensure_ascii=False, separators=(",", ":")) + "\n"
    tmp = path.with_name(path.name + f".tmp{os.getpid()}")
    tmp.write_text(body)
    os.replace(tmp, path)
    return len(body.encode())


def summary_lines(snap: dict) -> list[str]:
    lines = []
    extra = sorted(
        {c["region"] for c in snap["counts"]} - set(snap["regions"]) - {"global"}
    )
    for r in snap["regions"] + extra + ["global"]:
        n = sum(c["n"] for c in snap["counts"] if c["region"] == r)
        types = len(
            {(c["service"], c["type"]) for c in snap["counts"] if c["region"] == r}
        )
        vp = sum(1 for v in snap["vpcs"] if v["region"] == r)
        cl = sum(1 for c in snap["clusters"] if c["region"] == r)
        er = sum(1 for e in snap["errors"] if e["region"] == r)
        if r == "global" and not n and not er:
            continue
        lines.append(
            f"{r}: {n:,} resources, {types} types, {vp} vpcs, {cl} clusters, {er} errors"
        )
    return lines


def git_ignored(path: Path) -> bool | None:
    """Whether git ignores `path`; None when it is not inside a git work tree (nothing could commit it)."""
    d = path.parent
    while not d.exists():
        d = d.parent
    inside = subprocess.run(
        ["git", "-C", str(d), "rev-parse", "--is-inside-work-tree"],
        capture_output=True,
        text=True,
    )
    if inside.returncode != 0 or inside.stdout.strip() != "true":
        return None
    r = subprocess.run(
        ["git", "-C", str(d), "check-ignore", "-q", "--no-index", str(path)],
        capture_output=True,
    )
    return r.returncode == 0


def level_dir(root: Path, sid: str) -> tuple[dict, Path]:
    """The merged `cloud` config and data dir of one atlas level (same discovery as serve.py)."""
    found = scopes.discover(root)
    if sid not in found:
        raise SystemExit(f"unknown scope {sid!r} under {root} (serve.py --list-scopes)")
    sc = found[sid]
    if sc.data_dir is None:
        raise SystemExit(f"level {sid or '(root)'} has no data dir")
    return scopes.effective_config(found, sid).get("cloud") or {}, sc.data_dir


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(description=__doc__.split("\n")[0])
    ap.add_argument(
        "--root", default=str(REPO), help="find atlas levels under this folder"
    )
    ap.add_argument(
        "--scope", default="", help="level id (path under --root, '' = root)"
    )
    ap.add_argument(
        "--no-cost",
        action="store_true",
        help="skip Cost Explorer (4 calls, about $0.04)",
    )
    ap.add_argument("--regions", help="comma-separated; overrides cloud.regions")
    ap.add_argument(
        "--force",
        action="store_true",
        help="write the snapshot even if get_resources failed in every region",
    )
    a = ap.parse_args(argv)
    cfg, data_dir = level_dir(Path(a.root).expanduser().resolve(), a.scope)
    out = data_dir / "cloud_cache" / "cloud.json"
    if (
        git_ignored(out) is False
    ):  # the snapshot is account inventory + cost: never let it be committed
        print(
            f"refusing to write {out}: git does not ignore it. Add `.atlas/data/cloud_cache/` (or "
            "`data/cloud_cache/`) to the .gitignore of that folder, after any `!.atlas/**` rule, then rerun.",
            file=sys.stderr,
        )
        return 1
    if not cfg:
        print(
            "no `cloud` config at this level: add one to atlas.config.json (SCHEMA.md, cloud)",
            file=sys.stderr,
        )
        return 1
    if (cfg.get("provider") or "aws") != "aws":
        print(
            f"provider {cfg.get('provider')!r} is not supported (v1: aws)",
            file=sys.stderr,
        )
        return 1
    regions = [r.strip() for r in (a.regions or "").split(",") if r.strip()] or list(
        cfg.get("regions") or []
    )
    if not regions:
        print("cloud.regions is empty", file=sys.stderr)
        return 1
    try:
        import boto3
    except ImportError:
        print(
            "boto3 is required for the cloud importer: python3 -m pip install boto3",
            file=sys.stderr,
        )
        return 1
    profile = cfg.get("profile") or None
    try:
        session = boto3.Session(profile_name=profile)
        snap = snapshot(session, cfg, regions, with_cost=not a.no_cost)
    except Exception as e:
        if (
            type(e).__name__ in LOGIN_ERRORS
            or "sso" in str(e).lower()
            or "expired" in str(e).lower()
        ):
            print(
                f"AWS login needed ({type(e).__name__}). Run: aws sso login --profile {profile or 'default'}",
                file=sys.stderr,
            )
            return 2
        raise
    failed = {e["region"] for e in snap["errors"] if e["call"] == "get_resources"}
    if set(regions) <= failed and not a.force:
        print(
            f"get_resources failed in every region ({len(regions)}): kept the previous snapshot. "
            "See the errors below; rerun with --force to write anyway.",
            file=sys.stderr,
        )
        for e in snap["errors"]:
            print(f"  {e['region']} {e['call']}: {e['error']}", file=sys.stderr)
        return 1
    size = write_atomic(out, snap)
    for line in summary_lines(snap):
        print(line)
    cost = snap.get("cost")
    print(
        f"cloud.json: {sum(c['n'] for c in snap['counts']):,} resources, {len(snap['items']):,} itemized, "
        f"{len(snap['errors'])} errors, cost {'on' if cost else 'off'}, {size / 1e6:.1f} MB -> {out}"
    )
    return 0


if __name__ == "__main__":
    sys.exit(main())
