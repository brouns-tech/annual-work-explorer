"""Build and reuse offline grouping, summaries, topics, and report artifacts."""
import argparse
from collections import Counter, defaultdict
from datetime import date
import hashlib
from html.parser import HTMLParser
from itertools import combinations
import json
from pathlib import Path
import re
import sqlite3

from capture import completed, load, write
from normalize import normalize
from report import detail, highlights
from cards import render


class Prose(HTMLParser):
    def __init__(self):
        super().__init__(convert_charrefs=True)
        self.parts = []

    def handle_data(self, data):
        self.parts.append(data)


def excerpt(value, limit=320):
    if isinstance(value, dict):
        if isinstance(value.get("text"), str):
            value = value["text"]
        else:
            value = " ".join(excerpt(part, limit) for part in value.get("content", []))
    parser = Prose()
    parser.feed(str(value))
    text = " ".join(" ".join(parser.parts).split())
    return text if len(text) <= limit else text[:limit - 1].rsplit(" ", 1)[0] + "…"


def identity(value):
    raw = json.dumps(value, sort_keys=True, ensure_ascii=True, separators=(",", ":"))
    return hashlib.sha256(raw.encode()).hexdigest()


def epic_for(key, issues):
    seen = set()
    while key in issues and key not in seen:
        row = issues[key]
        if (row.get("issue_type") or "").casefold() == "epic":
            return key
        seen.add(key)
        key = row.get("parent")
    return None


def group(snapshot, capture_id):
    records = detail(snapshot)
    issues = {}
    for key, row in sorted(snapshot["issues"].items()):
        issues[key] = dict(row, epic=epic_for(key, snapshot["issues"]), commits=[], worklogs=[], pull_requests=[],
                           buckets={}, seconds=0)
    unresolved = []
    for field in ("commits", "worklogs", "pull_requests"):
        for row in records[field]:
            issue = row["issue"]
            reference = (row["id"] if field == "worklogs" else
                         [row["repo"], row["pr"], row["sha"]] if field == "commits" else [row["repo"], row["id"]])
            if issue not in issues:
                unresolved.append(dict(kind=field, source=reference, issue=issue, evidence=row.get("issue_evidence"),
                                       reason="Issue unavailable" if issue else "No unique Jira issue key"))
                continue
            entry = issues[issue]
            entry[field].append(reference)
            if field == "commits":
                entry["buckets"] = dict(Counter(entry["buckets"]) + Counter(row["buckets"]))
            if field == "worklogs":
                entry["seconds"] += row["seconds"]
    return dict(version=2, capture=capture_id, issues=issues, unresolved=unresolved, records=records)


def summarize(grouped, directory):
    issues, epics = {}, {}
    with sqlite3.connect((directory / "jira.sqlite").resolve().as_uri() + "?mode=ro", uri=True) as db:
        comments_by_issue = defaultdict(list)
        for issue_id, comment_id, payload in db.execute(
                "SELECT issue_id, id, payload FROM issue_comments ORDER BY issue_id, position"):
            comments_by_issue[issue_id].append(dict(id=comment_id, excerpt=excerpt(json.loads(payload).get("body") or "")))
        for key, issue_id, payload in db.execute("SELECT key, id, payload FROM issues ORDER BY key"):
            if key not in grouped["issues"]:
                continue
            group_row = grouped["issues"][key]
            fields = json.loads(payload).get("fields", {})
            related = []
            for link in fields.get("issuelinks") or []:
                for direction in ("inwardIssue", "outwardIssue"):
                    if target := (link.get(direction) or {}).get("key"):
                        related.append(dict(issue=target, direction=direction, id=link.get("id"),
                                            relationship=(link.get("type") or {}).get("name")))
            comments = comments_by_issue[issue_id]
            representative = [c for c in comments if c["excerpt"]]
            evidence = dict(issue_id=issue_id, description=excerpt(fields.get("description") or "", 600),
                            comments=comments, related=related, parent=group_row["parent"])
            links = ", ".join(sorted({link["issue"] for link in related}))
            issue_summary = [evidence["description"], *(c["excerpt"] for c in representative[-2:])]
            if group_row["parent"]:
                issue_summary.append(f"Parent: {group_row['parent']}.")
            if links:
                issue_summary.append(f"Related Jira issues: {links}.")
            issues[key] = dict(title=group_row["summary"] or key, type=group_row["issue_type"],
                               epic=group_row["epic"], components=group_row["components"],
                               summary=" ".join(part for part in issue_summary if part),
                               evidence=evidence)
    children = defaultdict(list)
    for key, row in issues.items():
        if row["epic"] and row["epic"] != key:
            children[row["epic"]].append(key)
    for key, row in issues.items():
        if row["epic"] == key:
            child_highlights = [f"{child} {issues[child]['title']}. {excerpt(issues[child]['summary'], 180)}"
                                for child in children[key]]
            summary = "\n".join([row["summary"], *child_highlights[:8]]).strip()
            epics[key] = dict(title=row["title"], summary=summary, components=row["components"],
                              related=sorted({link["issue"] for link in row["evidence"]["related"]}),
                              children=children[key], issue_ref=key)
    return dict(version=1, grouping=identity(grouped), issues=issues, epics=epics)


STOP = set("about added across after also and are before change changes current during feature fix for from have into issue jira more only other over related should some support than that their them there these they this through under update use using when which will with work would".split())


def terms(text):
    return {word for word in re.findall(r"[a-z][a-z0-9]{2,}", text.casefold()) if word not in STOP}


def propose(summaries, affinity):
    epics, issues = summaries["epics"], summaries["issues"]
    weighted = {}
    for key, row in epics.items():
        core = terms(" ".join([row["title"], *row["components"]]))
        child_terms = {term for child in row["children"] for term in terms(issues[child]["title"])}
        weighted[key] = {term: 3 if term in core else 2 for term in core | child_terms}
    common = Counter(term for values in weighted.values() for term in values)
    edges = {}
    for left, right in combinations(sorted(epics), 2):
        a, b = weighted[left], weighted[right]
        shared = sorted(term for term in a.keys() & b.keys() if common[term] <= max(2, len(epics) // 2))
        strength = sum(min(a[term], b[term]) for term in shared) / max(1, min(sum(a.values()), sum(b.values())))
        related = right in epics[left]["related"] or left in epics[right]["related"]
        descriptions = terms(epics[left]["summary"]) & terms(epics[right]["summary"])
        confirmed = set(shared) & descriptions
        if (len(shared) >= 2 and strength >= affinity and (confirmed or len(shared) >= 3)
                or related and any(a[t] == b[t] == 3 for t in shared)):
            edges[left, right] = dict(terms=shared, direct_link=related, strength=round(strength, 4))
    clusters = {key: {key} for key in epics}
    ownership = {key: key for key in epics}
    # Complete-link merging avoids drifting across loosely related chains.
    for left, right in sorted(edges, key=lambda pair: (-edges[pair]["strength"], pair)):
        a, b = ownership[left], ownership[right]
        if a == b or any(tuple(sorted((x, y))) not in edges for x in clusters[a] for y in clusters[b]):
            continue
        merged = clusters.pop(b)
        clusters[a].update(merged)
        ownership.update((key, a) for key in merged)
    ranked = sorted((sorted(c) for c in clusters.values() if len(c) > 1), key=lambda c: (-len(c), c))
    groups = []
    for members in ranked[:10]:
        evidence = [dict(epics=list(pair), **edges[pair]) for pair in combinations(members, 2)]
        terms_ranked = Counter(term for edge in evidence for term in edge["terms"]).most_common(3)
        label = " / ".join(term for term, _ in terms_ranked).title()
        groups.append(dict(name=label, epics=members, rationale="Shared Epic terminology and saved relationships",
                           evidence=evidence))
    # Names are display labels; use a stable Epic title as a disambiguator if needed.
    labels = Counter(row["name"] for row in groups)
    for item in groups:
        if labels[item["name"]] > 1:
            item["name"] += f" ({item['epics'][0]})"
    return groups


def topic_plan(summaries, groups):
    if len(groups) > 10:
        raise ValueError("A topic plan may contain at most ten topics")
    names, members, rationales = set(), {}, {}
    for row in groups:
        if not row["name"].strip() or row["name"] == "Unassigned" or row["name"] in names or not row["rationale"].strip():
            raise ValueError("Topics require distinct names and an evidence rationale")
        if not row["epics"]:
            raise ValueError("A topic must contain an Epic")
        names.add(row["name"])
        for key in row["epics"]:
            if key not in summaries["epics"] or key in members:
                raise ValueError(f"Unknown or multiply assigned Epic: {key}")
            members[key] = row["name"]
            rationales[key] = row.get("epic_rationales", {}).get(key) or row["rationale"]
    issue_rationale = {}
    for key, row in summaries["issues"].items():
        epic = row["epic"]
        if epic in members:
            explanation = f"Through {epic}. {rationales[epic]}"
        elif epic:
            explanation = f"Epic {epic} has no assigned topic."
        else:
            explanation = "No verified Epic membership in the saved capture."
        issue_rationale[key] = explanation
    return dict(version=1, summaries=identity(summaries), topics=groups, epic_topics=members,
                unassigned_epics=sorted(set(summaries["epics"]) - members.keys()),
                issue_topics={key: members.get(row["epic"]) for key, row in summaries["issues"].items()},
                issue_rationale=issue_rationale)


def analyze(root, output):
    directory, manifest = completed(root)
    output.mkdir(mode=0o700, parents=True, exist_ok=True)
    capture_id = identity(manifest)
    grouping_path, summaries_path = [output / file for file in ("grouping.json", "summaries.json")]
    grouped = load(grouping_path) if grouping_path.exists() else None
    if grouped is None or grouped.get("version") != 2 or grouped.get("capture") != capture_id:
        grouped = group(normalize(root), capture_id)
        grouped["window"] = manifest["window"]
        grouped["selection"] = manifest["selection"]
        write(grouping_path, grouped)
    summaries = load(summaries_path) if summaries_path.exists() else None
    if summaries is None or summaries.get("grouping") != identity(grouped):
        summaries = summarize(grouped, directory)
        write(summaries_path, summaries)


def metrics(grouped, plan, verified_months=None):
    assignments = plan["issue_topics"]
    records = dict(grouped["records"], grouping=identity(grouped), topics=identity(plan),
                   issue_topics=assignments, issue_rationale=plan["issue_rationale"])
    if "window" in grouped:
        records["coverage"] = dict(records["coverage"], window=grouped["window"])
    for key in ("commits", "worklogs", "pull_requests"):
        records[key] = [dict(row, topic=assignments.get(row["issue"])) for row in records[key]]
    if verified_months is not None:
        selected = grouped["selection"]
        if selected["jira_issues"] is not None or any(repo.get("pull_requests") is not None
                                                       for repo in selected["repositories"].values()):
            raise ValueError("An explicitly selected issue or PR sample cannot verify a month's rate")
        window = grouped["window"]
        months = set()
        for evidence in verified_months:
            month = evidence["month"]
            if type(month) is not int or month not in range(1, 13) or month in months:
                raise ValueError("Verified months must be unique integers from 1 through 12")
            start = date(records["year"], month, 1).isoformat()
            end = date(records["year"] + (month == 12), month % 12 + 1, 1).isoformat()
            if start < window["start"] or end > window["end"]:
                raise ValueError("A verified month must be fully inside the captured reporting window")
            if not (evidence["jira"].strip() and evidence["git"].strip()):
                raise ValueError("Verified months require Jira and Git coverage evidence")
            months.add(month)
        records.update(verified_months=sorted(months), verified_month_evidence=verified_months)
    return records


def main():
    cli = argparse.ArgumentParser(description=__doc__)
    sub = cli.add_subparsers(dest="command", required=True)
    step = sub.add_parser("analyze")
    step.add_argument("root", type=Path)
    step.add_argument("output", type=Path)
    step = sub.add_parser("topics")
    step.add_argument("summaries", type=Path)
    step.add_argument("output", type=Path)
    step.add_argument("--affinity", type=float, default=0.16)
    step.add_argument("--plan", type=Path)
    step = sub.add_parser("metrics")
    step.add_argument("analysis", type=Path)
    step.add_argument("topics", type=Path)
    step.add_argument("output", type=Path)
    step.add_argument("--verified-months", type=Path)
    step = sub.add_parser("render")
    step.add_argument("metrics", type=Path)
    step.add_argument("output", type=Path)
    args = cli.parse_args()
    if args.command == "analyze":
        analyze(args.root, args.output)
    elif args.command == "topics":
        summaries = load(args.summaries)
        if not 0 <= args.affinity <= 1:
            cli.error("Topic affinity must be between zero and one")
        groups = load(args.plan) if args.plan else propose(summaries, args.affinity)
        write(args.output, topic_plan(summaries, groups))
    elif args.command == "metrics":
        grouped, summaries, plan = (load(args.analysis / "grouping.json"),
                                    load(args.analysis / "summaries.json"), load(args.topics))
        if summaries["grouping"] != identity(grouped) or plan["summaries"] != identity(summaries):
            cli.error("Topic plan, summaries and grouping must share a capture")
        write(args.output, metrics(grouped, plan, load(args.verified_months) if args.verified_months else None))
    else:
        records = load(args.metrics)
        result = highlights(records, records["issue_topics"])
        args.output.mkdir(mode=0o700, parents=True, exist_ok=True)
        render(result, records, args.output)
        write(args.output / "metrics.json", result)


if __name__ == "__main__":
    main()
