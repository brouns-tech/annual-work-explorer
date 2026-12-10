"""Build Annual Work Explorer cards and their machine-readable ledger."""
import argparse
from collections import Counter, defaultdict
from datetime import datetime
import json
from pathlib import Path
import re
from zoneinfo import ZoneInfo

from cards import render

CODE = set("py js jsx ts tsx vue svelte java kt kts scala c h cc cpp hpp cs fs go rs rb php swift m mm dart r sql sh bash zsh ps1 css scss sass less html clj ex exs erl hs lua pl tf proto asm sol groovy ipynb".split())
DOCS = set("md markdown rst txt adoc tex".split())
DATA = set("json jsonl csv tsv toml yaml yml xml ini cfg conf properties lock".split())
CONVENTION = r"[a-z]+(?:\([^)]+\))?!?: .+"


def bucket(path, overrides):
    p = Path(path.lower())
    ext = p.suffix.lstrip(".")
    if ext in overrides:
        return overrides[ext]
    if ext in CODE or p.name in {"dockerfile", "makefile"}:
        return "code"
    if ext in DOCS:
        return "prose"
    return "data/config" if ext in DATA else "other"


def unique(rows, key):
    found = {}
    for row in rows:
        ident = key(row)
        if ident in found and found[ident] != row:
            raise ValueError(f"Conflicting snapshots for {ident}")
        found[ident] = row
    return found.values()


def report(s):
    tz = ZoneInfo(s["timezone"])
    def month(timestamp):
        d = datetime.fromisoformat(timestamp.replace("Z", "+00:00"))
        if d.tzinfo is None:
            raise ValueError("Timestamp requires UTC offset")
        d = d.astimezone(tz)
        return d.month - 1 if d.year == s["year"] else None

    months = [dict(lines=0, seconds=0) for _ in range(12)]
    topics = defaultdict(lambda: dict(lines=0, seconds=0))
    ledger, excluded, closed, reviewed = [], Counter(), Counter(), []
    duplicate_records = []
    buckets, effort = Counter(), Counter()
    user = s["person"]
    eligible = {}
    authors = {email.casefold() for email in user["emails"]}
    for p in unique(s["prs"], lambda p: (p["repo"], p["id"])):
        repo = s["repos"][p["repo"]]
        if (p["source"] in repo["static"] or p["target"] not in repo["development"]
                or not re.fullmatch(repo["branch_pattern"], p["source"]) or p.get("automation")):
            excluded["branch/automation"] += 1
            continue
        key = (p["repo"], p["id"])
        eligible[key] = p
        mine = p["author"] == user["bitbucket"]
        if mine and p["state"] in {"merged", "declined"} and month(p["closed"]) is not None:
            closed[p["state"]] += 1
        if not mine and any(r["actor"] == user["bitbucket"] and month(r["date"]) is not None
                            and r["kind"] in {"approve", "request-changes", "review-comment"}
                            for r in p["reviews"]):
            reviewed.append(key)

    def topic(issue):
        return s["issues"].get(issue, {}).get("topic") or "Unassigned"

    seen_sha, seen_patch = {}, {}
    for (repo, pid), p in sorted(eligible.items()):
        if p["state"] != "merged":
            continue
        for c in p["commits"]:
            m = month(c["date"])
            if m is None or c["author"].casefold() not in authors or c.get("merge"):
                continue
            if not re.fullmatch(CONVENTION, c["subject"]):
                excluded["nonconventional commit"] += 1
                continue
            issue = c.get("issue", p.get("issue"))
            patch = (repo, issue or ("PR", pid), c.get("patch"))
            sha = (repo, c["sha"])
            previous = seen_sha.get(sha)
            reason = "sha"
            if previous is None and c.get("patch"):
                previous = seen_patch.get(patch)
                reason = "patch"
            if previous is not None:
                seen_sha[sha] = previous
                duplicate_records.append(dict(repo=repo, pr=pid, sha=c["sha"],
                                              matched=previous, reason=reason))
                excluded["duplicate commit"] += 1
                continue
            kept = dict(pr=pid, sha=c["sha"])
            seen_sha[sha] = kept
            if c.get("patch"):
                seen_patch[patch] = kept
            changes = Counter()
            for f in c["files"]:
                if f["lines"] is None:
                    excluded["binary file changes"] += 1
                elif f["lines"] < 0:
                    raise ValueError("Negative churn")
                else:
                    changes[bucket(f["path"], s.get("extensions", {}))] += f["lines"]
            buckets.update(changes)
            t = topic(issue)
            topics[t]["lines"] += changes["code"]
            months[m]["lines"] += changes["code"]
            ledger.append(dict(repo=repo, pr=pid, sha=c["sha"], issue=issue, topic=t,
                               month=m+1, buckets=changes))

    logs = []
    for w in unique(s["worklogs"], lambda w: w["id"]):
        m = month(w["started"])
        if w["author"] != user["jira"] or m is None:
            continue
        seconds = w["seconds"]
        if type(seconds) is not int or seconds <= 0:
            raise ValueError("Expected positive worklog seconds")
        t = topic(w["issue"])
        topics[t]["seconds"] += seconds
        months[m]["seconds"] += seconds
        pr = tuple(w.get("pr") or ())
        if pr in eligible and eligible[pr]["state"] == "merged":
            effort[pr] += seconds
        logs.append(dict(id=w["id"], issue=w["issue"], topic=t, month=m+1, seconds=seconds,
                         pr=pr if pr in effort else None))

    for i, row in enumerate(months, 1):
        row["rate"] = (row["lines"] * 3600 / row["seconds"]
                       if row["seconds"] and i in s["verified_months"] else None)
    seconds = sum(m["seconds"] for m in months)
    rates = [m["rate"] for m in months if m["rate"] is not None]
    annual = (buckets["code"] * 3600 / seconds
              if seconds and set(s["verified_months"]) == set(range(1, 13)) else None)
    return dict(year=s["year"], months=months, topics=dict(topics), buckets=buckets,
                seconds=seconds, annual_rate=annual, closed=closed, reviewed=reviewed,
                peak_months=[i for i,m in enumerate(months,1) if rates and m["rate"] == max(rates)],
                pr_effort=[dict(repo=k[0], pr=k[1], seconds=v) for k,v in effort.most_common()],
                commits=ledger, worklogs=logs, duplicates=duplicate_records, excluded=excluded, notes=s.get("notes", []))


if __name__ == "__main__":
    cli = argparse.ArgumentParser(description=__doc__)
    cli.add_argument("snapshot", type=Path)
    cli.add_argument("output", type=Path)
    args = cli.parse_args()
    snapshot = json.loads(args.snapshot.read_text())
    result = report(snapshot)
    args.output.mkdir(parents=True, exist_ok=True)
    render(result, snapshot, args.output)
    (args.output / "metrics.json").write_text(json.dumps(result, indent=2) + "\n")
