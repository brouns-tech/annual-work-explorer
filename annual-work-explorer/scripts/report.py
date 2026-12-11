"""Build Annual Work Explorer cards and their machine-readable ledger."""
import argparse
from collections import Counter, defaultdict
from datetime import datetime
import json
from pathlib import Path
import re
from statistics import median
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


def detail(s):
    tz = ZoneInfo(s["timezone"])
    def month(timestamp):
        d = datetime.fromisoformat(timestamp.replace("Z", "+00:00"))
        if d.tzinfo is None:
            raise ValueError("Timestamp requires UTC offset")
        d = d.astimezone(tz)
        return d.month - 1 if d.year == s["year"] else None

    ledger, excluded, pull_requests = [], Counter(), []
    duplicate_records, excluded_commits = [], []
    user = s["person"]
    eligible = {}
    authors = {email.casefold() for email in user["emails"]}
    review_kinds = {"review-comment"}
    if s.get("coverage", {}).get("review_basis") != "comments":
        review_kinds.update({"approve", "request-changes"})
    for p in unique(s["prs"], lambda p: (p["repo"], p["id"])):
        repo = s["repos"][p["repo"]]
        reason = None
        if p.get("automation"):
            reason = "automation"
        elif p["source"] in repo["static"]:
            reason = "long-lived source branch"
        elif p["target"] not in repo["development"]:
            reason = "target is outside development branches"
        elif not re.fullmatch(repo["branch_pattern"], p["source"]):
            reason = "source branch does not match the work convention"
        decision = {key: p.get(key) for key in ("repo", "id", "author", "source", "target", "state", "closed", "issue",
                                                "url", "comments", "timing")}
        decision.update(eligible=reason is None, reason=reason, authored_closure=False, review_events=[])
        decision["issue_evidence"] = p.get("issue_evidence")
        decision["closure_source"] = p.get("closure_source")
        pull_requests.append(decision)
        if reason:
            excluded["branch/automation"] += 1
            continue
        key = (p["repo"], p["id"])
        eligible[key] = p
        mine = p["author"] == user["bitbucket"]
        if (mine and p["state"] in {"merged", "declined"} and p["closed"] is not None
                and month(p["closed"]) is not None):
            decision["authored_closure"] = True
        if not mine:
            decision["review_events"] = [r for r in p["reviews"]
                                         if r["actor"] == user["bitbucket"] and month(r["date"]) is not None
                                         and r["kind"] in review_kinds]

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
                excluded_commits.append(dict(repo=repo, pr=pid, sha=c["sha"],
                                             reason="Nonconventional commit subject"))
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
            changes, files = Counter(), []
            for f in c["files"]:
                if f["lines"] is None:
                    excluded["binary file changes"] += 1
                    file_bucket = "binary"
                elif f["lines"] < 0:
                    raise ValueError("Negative churn")
                else:
                    file_bucket = bucket(f["path"], s.get("extensions", {}))
                    changes[file_bucket] += f["lines"]
                files.append(dict(f, bucket=file_bucket))
            ledger.append(dict(repo=repo, pr=pid, sha=c["sha"], issue=issue,
                               issue_evidence=c.get("issue_evidence", p.get("issue_evidence")),
                               month=m+1, buckets=changes, files=files, patch=c.get("patch")))

    logs = []
    for w in unique(s["worklogs"], lambda w: w["id"]):
        m = month(w["started"])
        if w["author"] != user["jira"] or m is None:
            continue
        seconds = w["seconds"]
        if type(seconds) is not int or seconds <= 0:
            raise ValueError("Expected positive worklog seconds")
        pr = tuple(w.get("pr") or ())
        logs.append(dict(id=w["id"], issue=w["issue"], month=m+1, seconds=seconds,
                         started=w["started"],
                         pr=pr if pr in eligible and eligible[pr]["state"] == "merged" else None))

    return dict(year=s["year"], timezone=s["timezone"], person={"display": user["display"]},
                verified_months=s["verified_months"], commits=ledger, worklogs=logs,
                pull_requests=pull_requests, duplicates=duplicate_records, excluded=excluded,
                excluded_commits=excluded_commits,
                notes=s.get("notes", []), demo=s.get("demo", False), coverage=s.get("coverage", {}))


def review_highlights(pull_requests):
    themes, cohort = Counter(), []
    loops, comments = [], 0
    for row in pull_requests:
        if not row["eligible"]:
            continue
        timing = row.get("timing") or {}
        if row["state"] == "merged" and row.get("closed") and timing.get("creation_to_merge_seconds") is not None:
            cohort.append(timing)
        review_comments = [event for event in row["review_events"] if event["kind"] == "review-comment"]
        comments += len(review_comments)
        for event in review_comments:
            themes.update(event.get("themes", ["Unclassified"]))
        if row["state"] == "merged" and row.get("closed") and any(
                datetime.fromisoformat(event["date"]) <= datetime.fromisoformat(row["closed"])
                for event in review_comments):
            loops.append(dict(repo=row["repo"], pr=row["id"]))
    timings = {}
    for label, key in (("creation_to_merge", "creation_to_merge_seconds"),
                       ("commented_pr_creation_to_merge", "creation_to_merge_seconds"),
                       ("creation_to_first_reviewer_comment", "creation_to_first_pre_merge_comment_seconds"),
                       ("first_reviewer_comment_to_merge", "first_comment_to_merge_seconds")):
        values = [row[key] for row in cohort if row.get(key) is not None
                  and (label != "commented_pr_creation_to_merge" or row.get("first_pre_merge_comment_at"))]
        timings[label] = dict(sample_size=len(values), median_seconds=median(values) if values else None)
    return dict(contributor_comments=comments, comment_themes=dict(themes),
                commented_then_merged=loops, timings=timings)


def highlights(records, assignments):
    months = [dict(lines=0, seconds=0) for _ in range(12)]
    topics = defaultdict(lambda: dict(lines=0, seconds=0))
    buckets, effort, closed = Counter(), Counter(), Counter()
    commits, logs, reviewed = [], [], []
    for row in records["commits"]:
        topic = assignments.get(row["issue"]) or "Unassigned"
        lines = row["buckets"].get("code", 0)
        buckets.update(row["buckets"])
        topics[topic]["lines"] += lines
        months[row["month"] - 1]["lines"] += lines
        commits.append(dict(row, topic=topic))
    for row in records["worklogs"]:
        topic = assignments.get(row["issue"]) or "Unassigned"
        topics[topic]["seconds"] += row["seconds"]
        months[row["month"] - 1]["seconds"] += row["seconds"]
        if row["pr"]:
            effort[tuple(row["pr"])] += row["seconds"]
        logs.append(dict(row, topic=topic))
    for row in records["pull_requests"]:
        if row["authored_closure"]:
            closed[row["state"]] += 1
        if row["review_events"]:
            reviewed.append((row["repo"], row["id"]))

    for i, row in enumerate(months, 1):
        row["rate"] = (row["lines"] * 3600 / row["seconds"]
                       if row["seconds"] and i in records["verified_months"] else None)
    seconds = sum(m["seconds"] for m in months)
    rates = [m["rate"] for m in months if m["rate"] is not None]
    annual = (buckets["code"] * 3600 / seconds
              if seconds and set(records["verified_months"]) == set(range(1, 13)) else None)
    ranked = lambda metric: sorted((name for name in topics if name != "Unassigned" and topics[name][metric]),
                                   key=lambda name: (-topics[name][metric], name))
    return dict(year=records["year"], months=months, topics=dict(topics), buckets=buckets,
                seconds=seconds, annual_rate=annual, closed=closed, reviewed=reviewed,
                peak_months=[i for i,m in enumerate(months,1) if rates and m["rate"] == max(rates)],
                pr_effort=[dict(repo=k[0], pr=k[1], seconds=v) for k,v in effort.most_common()],
                leading_topics=dict(hours=ranked("seconds"), churn=ranked("lines")),
                commits=commits, worklogs=logs, duplicates=records["duplicates"], excluded=records["excluded"],
                excluded_commits=records.get("excluded_commits", []),
                notes=records["notes"], coverage=records["coverage"],
                review=review_highlights(records["pull_requests"]),
                topic_coverage=dict(seconds=seconds-topics.get("Unassigned", {}).get("seconds", 0),
                                    code_lines=buckets["code"]-topics.get("Unassigned", {}).get("lines", 0)))


def report(s):
    return highlights(detail(s), {key: issue.get("topic") for key, issue in s["issues"].items()})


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
