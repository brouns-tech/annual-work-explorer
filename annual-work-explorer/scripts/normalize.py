"""Build a renderer snapshot from completed local evidence without source access."""
import argparse
from datetime import datetime
import json
from pathlib import Path
import re
import sqlite3
import sys
from zoneinfo import ZoneInfo

from capture import completed, issue_keys, load, write

COMMENT_THEMES = {
    "Correctness and edge cases": r"\b(?:edge cases?|incorrect|correctness|regression|race condition|null|empty input|off.by.one)\b",
    "Tests and validation": r"\b(?:tests?|fixtures?|coverage|validation|verify|assertions?|smoke)\b",
    "Design and maintainability": r"\b(?:refactor|abstraction|maintainab\w*|duplicat\w*|simplif\w*|responsibilit\w*|readab\w*)\b",
    "Performance and reliability": r"\b(?:latency|performance|timeouts?|retry|retries|reliab\w*|memory|throughput)\b",
    "Security and access": r"\b(?:security|permissions?|authenticat\w*|authoriz\w*|credentials?|secrets?)\b",
    "Documentation and naming": r"\b(?:docs?|documentation|readme|docstrings?|naming|rename|wording)\b",
}


def comment_record(comment, pr_url):
    body = (comment.get("content") or {}).get("raw") or ""
    comment_id = comment.get("id")
    url = ((comment.get("links") or {}).get("html") or {}).get("href")
    if not url and pr_url and comment_id is not None:
        url = f"{pr_url}#comment-{comment_id}"
    return dict(id=comment_id, actor=(comment.get("user") or {}).get("uuid"),
                date=comment.get("created_on") or comment.get("date"), updated_at=comment.get("updated_on"),
                url=url, parent_id=(comment.get("parent") or {}).get("id"), inline=comment.get("inline"),
                kind="review-comment", themes=[name for name, pattern in COMMENT_THEMES.items()
                                              if re.search(pattern, body, re.IGNORECASE)] or ["Unclassified"])


def elapsed(start, end):
    if start and end:
        duration = (datetime.fromisoformat(end) - datetime.fromisoformat(start)).total_seconds()
        if duration >= 0:
            return duration
    return None


def in_window(timestamp, window):
    value = datetime.fromisoformat(timestamp)
    if value.tzinfo is None:
        raise ValueError("Source timestamp has no UTC offset")
    day = value.astimezone(ZoneInfo(window["timezone"])).date().isoformat()
    return window["start"] <= day < window["end"]


def normalize_pr(slug, captured, window, project):
    pr = captured["pr"]
    state = pr["state"].lower()
    author = (pr.get("author") or {}).get("uuid")
    terminal_dates = []
    reviews, activity_comments = [], []
    for event in captured["activity"] or []:
        update = event.get("update") or {}
        if state in {"merged", "declined"} and update.get("state", "").lower() == state and update.get("date"):
            terminal_dates.append(update["date"])
        for field, kind in (("approval", "approve"), ("changes_requested", "request-changes"),
                            ("comment", "review-comment")):
            item = event.get(field) or {}
            actor = (item.get("user") or {}).get("uuid")
            timestamp = item.get("date") or item.get("created_on")
            if field == "comment" and item:
                activity_comments.append(item)
            elif actor and actor != author and timestamp and in_window(timestamp, window):
                reviews.append(dict(actor=actor, date=timestamp, kind=kind, id=item.get("id")))
    pr_url = ((pr.get("links") or {}).get("html") or {}).get("href")
    comments = {}
    for comment in [*activity_comments, *captured.get("comments", [])]:
        record = comment_record(comment, pr_url)
        key = record["id"] if record["id"] is not None else (record["actor"], record["date"])
        if record["date"] and not comment.get("deleted") and not comment.get("pending"):
            comments[key] = record
        else:
            comments.pop(key, None)
    reviewer_comments = sorted((row for row in comments.values() if row["actor"] and row["actor"] != author),
                               key=lambda row: datetime.fromisoformat(row["date"]))
    reviews.extend(row for row in reviewer_comments if in_window(row["date"], window))
    # A PR's update time can change long after it closes. Use a provider event or its verified merge object.
    closed = max(terminal_dates, key=datetime.fromisoformat, default=None)
    closure_source = "Bitbucket activity" if closed else None
    if not closed and state in {"merged", "declined"}:
        closed = pr.get("merged_on") if state == "merged" else pr.get("closed_on")
        if closed:
            closure_source = "Bitbucket PR terminal timestamp"
    merge = captured.get("git_merge") or {}
    if not closed and state == "merged" and merge.get("provider_hash"):
        closed = merge["committed"]
        closure_source = f"Git timestamp of the Bitbucket merge commit {merge['sha']}"
    closure_verified = closed is not None or state not in {"merged", "declined"}
    opened = pr.get("created_on")
    merged = closed if state == "merged" else None
    first_comment = next((row for row in reviewer_comments if elapsed(opened, row["date"]) is not None), None)
    pre_merge = [row for row in reviewer_comments if elapsed(opened, row["date"]) is not None
                 and elapsed(row["date"], merged) is not None]
    timing = dict(created_at=opened, created_source="Bitbucket created_on" if opened else None,
                  merged_at=merged, merge_source=closure_source if merged else None,
                  first_reviewer_comment_at=first_comment["date"] if first_comment else None,
                  creation_to_merge_seconds=elapsed(opened, merged),
                  creation_to_first_comment_seconds=elapsed(opened, first_comment["date"]) if first_comment else None,
                  first_pre_merge_comment_at=pre_merge[0]["date"] if pre_merge else None,
                  creation_to_first_pre_merge_comment_seconds=elapsed(opened, pre_merge[0]["date"]) if pre_merge else None,
                  first_comment_to_merge_seconds=elapsed(pre_merge[0]["date"], merged) if pre_merge else None)
    if closed and not in_window(closed, window):
        closed = None
    keys = captured["issue_keys"]
    commits = []
    for record in captured["git_records"]:
        if not in_window(record["date"], window):
            continue
        candidates = sorted(issue_keys(record["subject"], project))
        if candidates:
            record = dict(record, issue=candidates[0] if len(candidates) == 1 else None,
                          issue_evidence={"source": "commit subject", "candidates": candidates})
        commits.append(record)
    return dict(repo=slug, id=pr["id"], author=author, source=pr["source"]["branch"]["name"],
                target=pr["destination"]["branch"]["name"], state=state, closed=closed,
                closure_source=closure_source, closure_verified=closure_verified,
                url=pr_url, comments=list(comments.values()), timing=timing,
                issue=keys[0] if len(keys) == 1 else None, reviews=reviews,
                issue_evidence={"source": "PR title and source branch", "candidates": keys}, commits=commits)


def normalize(root):
    directory, manifest = completed(root)
    window = manifest["window"]
    profile = load(directory / "profile.json")
    person = profile["person"]
    bitbucket = load(directory / "bitbucket.json")
    issues, worklogs = {}, []
    with sqlite3.connect((directory / "jira.sqlite").resolve().as_uri() + "?mode=ro", uri=True) as db:
        for key, payload in db.execute("SELECT key, payload FROM issues ORDER BY key"):
            fields = json.loads(payload).get("fields", {})
            parent = (fields.get("parent") or {}).get("key")
            issues[key] = dict(summary=fields.get("summary"), parent=parent,
                               issue_type=(fields.get("issuetype") or {}).get("name"),
                               components=[component["name"] for component in fields.get("components") or []],
                               topic=None, rationale="Topic assignment has not been applied")
        pr_link = re.compile(r"https://bitbucket\.org/" + re.escape(profile["workspace"]["slug"])
                             + r"/([\w.-]+)/pull-requests/(\d+)(?![\w/])")
        for log_id, key, author, started, duration, payload in db.execute("""
                SELECT worklogs.id, issues.key, author_account_id, started_at, duration_seconds, worklogs.payload
                FROM worklogs JOIN issues ON issues.id = worklogs.issue_id
                JOIN issue_selection ON issue_selection.issue_id = issues.id
                WHERE author_account_id = ? AND issue_selection.role = 'seed' ORDER BY started_at, worklogs.id
        """, (person["jira"],)):
            if in_window(started, window):
                record = dict(id=log_id, issue=key, author=author, started=started, seconds=duration)
                links = {(slug, int(number)) for slug, number in pr_link.findall(json.dumps(json.loads(payload).get("comment")))
                         if slug in bitbucket and number in bitbucket[slug]["pull_requests"]}
                if len(links) == 1:
                    record["pr"] = list(links.pop())
                worklogs.append(record)
    notes = [f"Capture window {window['start']} through {window['end']} (end exclusive)", *manifest["gaps"]]
    if (manifest["selection"]["jira_issues"] is not None
            or any(repo["selected_pull_requests"] is not None for repo in bitbucket.values())):
        notes.append("Selected issues or pull requests only. Totals cover the selected evidence.")
    prs = [normalize_pr(slug, captured, window, manifest["project"]) for slug, repo in bitbucket.items()
           for captured in repo["pull_requests"].values()]
    return dict(year=int(window["start"][:4]), timezone=window["timezone"],
                person={key: person[key] for key in ("display", "jira", "bitbucket", "emails")},
                repos={slug: repo["policy"] for slug, repo in bitbucket.items()}, issues=issues,
                prs=prs,
                worklogs=worklogs, verified_months=[], notes=notes,
                coverage={"partial": bool(notes[1:]), "gaps": manifest["gaps"],
                          "pr_closures_known": all(row["closure_verified"] for row in prs),
                          "review_basis": "comments",
                          "pr_reviews_known": all("comments" in pr and all(
                              (c.get("user") or {}).get("uuid") or c.get("deleted") or c.get("pending")
                              for c in pr["comments"]) for repo in bitbucket.values()
                              for pr in repo["pull_requests"].values())})


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("root", type=Path)
    parser.add_argument("output", type=Path)
    args = parser.parse_args()
    try:
        write(args.output, normalize(args.root))
    except (ValueError, KeyError, OSError, sqlite3.Error) as error:
        sys.exit(f"Could not normalize capture: {error}")
