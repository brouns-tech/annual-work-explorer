"""Capture Jira and Bitbucket evidence, or reopen a completed capture offline."""
import argparse
import asyncio
from contextlib import closing
from datetime import date, datetime, timezone
import fcntl
import hashlib
import json
import os
from pathlib import Path
import re
import sqlite3
import subprocess
import sys
import tempfile
from urllib.parse import parse_qs, quote, urlsplit
from zoneinfo import ZoneInfo

from git_record import read_commit
from setup_profile import validate

ARTIFACTS = ("jira.sqlite", "bitbucket.json", "profile.json")
JIRA_KEY = re.compile(r"[A-Z][A-Z0-9_]*-\d+")
SLUG = re.compile(r"[\w.-]+", re.ASCII)


def load(path):
    return json.loads(path.read_text(encoding="utf-8"))


def write(path, value):
    with path.open("w", encoding="utf-8") as file:
        json.dump(value, file, ensure_ascii=True, indent=2)
        file.write("\n")
        file.flush()
        os.fsync(file.fileno())


def checksum(path):
    with path.open("rb") as file:
        return hashlib.file_digest(file, "sha256").hexdigest()


def completed(root):
    name = load(root / "current.json")["capture"]
    if not re.fullmatch(r"capture-[a-zA-Z0-9_]+", name):
        raise ValueError("Invalid capture pointer")
    directory = root / name
    manifest = load(directory / "manifest.json")
    if manifest.get("version") != 2 or manifest.get("status") != "complete":
        raise ValueError("This capture predates the JET SQLite-only format or is incomplete. Prepare a new JET export.")
    for artifact in ARTIFACTS:
        if checksum(directory / artifact) != manifest["sha256"][artifact]:
            raise ValueError(f"Snapshot integrity check failed for {artifact}")
    return directory, manifest


def window(spec):
    start, end = [date.fromisoformat(spec[key]) for key in ("start", "end")]
    ZoneInfo(spec["timezone"])
    if end <= start or end > date(start.year + 1, 1, 1):
        raise ValueError("Capture dates must form a half-open interval within one calendar year")
    return {"start": start.isoformat(), "end": end.isoformat(), "timezone": spec["timezone"]}


class SourceUnavailable(Exception):
    pass


class BitbucketBridge:
    def __init__(self, profile):
        self.site = profile["site"]["id"]
        self.workspace = profile["workspace"]["slug"]

    async def call(self, tool, arguments):
        print(json.dumps({"tool": tool, "arguments": arguments}), flush=True)
        reply = sys.stdin.readline()
        if not reply:
            raise ValueError("Source host disconnected during capture")
        value = json.loads(reply)
        if value.get("unavailable") is True:
            raise SourceUnavailable(value.get("reason", "Source capability unavailable"))
        return value

    async def read(self, tool, arguments):
        return data(await self.call(tool, arguments), arguments.get("name", tool))

    async def bb(self, name, repo, *, fields=None, **inputs):
        arguments = dict(name=name, cloudId=self.site,
                         inputs=dict(workspaceId=self.workspace, repoId=repo, **inputs))
        if fields is not None:
            arguments["responseFields"] = fields
        return await self.read("executeRead", arguments)

    async def bb_pages(self, name, repo, **inputs):
        page, items, cursors = 1, [], set()
        while True:
            response = await self.bb(name, repo, page=page, pagelen=20, **inputs)
            batch = from_page(response, "values")
            items.extend(batch)
            page = next_page(response, page, cursors)
            if page is None:
                return items
            if not batch:
                raise ValueError(f"Empty intermediate Bitbucket page for {name}")

    async def bb_rest(self, repo, endpoint):
        path = f"/2.0/repositories/{quote(self.workspace, safe='')}/{quote(repo, safe='')}/{endpoint}"
        query, items, seen = {"pagelen": ["20"]}, [], set()
        while True:
            page = await self.read("bitbucketGet", {"path": path, "query": query})
            batch = from_page(page, "values")
            items.extend(batch)
            if not page.get("next"):
                return items
            url = urlsplit(page["next"])
            if (not batch or url.scheme != "https" or url.netloc != "api.bitbucket.org"
                    or url.path != path or page["next"] in seen):
                raise ValueError("Invalid Bitbucket continuation")
            seen.add(page["next"])
            query = parse_qs(url.query, keep_blank_values=True)


def data(value, operation):
    if not value.get("isError"):
        if isinstance(value.get("data"), (dict, list)):
            return value["data"]
        for item in value.get("content", []):
            if item.get("type") == "text":
                body = json.loads(item["text"])
                if isinstance(body.get("data"), (dict, list)):
                    return body["data"]
    raise ValueError(f"Missing source data for {operation}")


def from_page(page, field):
    rows = page.get(field)
    if not isinstance(rows, list):
        raise ValueError(f"Source page has no {field} list")
    return rows


def next_page(response, page, seen):
    cursor = response.get("next")
    if not cursor:
        return None
    if cursor in seen:
        raise ValueError("Repeated Bitbucket pagination cursor")
    seen.add(cursor)
    token = parse_qs(urlsplit(cursor).query).get("page", [str(page + 1)])[0]
    if int(token) != page + 1:
        raise ValueError("Invalid Bitbucket page sequence")
    return page + 1


def git(repo, *args):
    return subprocess.check_output(["git", "-C", repo, *args], text=True).strip()


def verify_clone(path, workspace, slug):
    # Match the configured origin before importing objects or refs from disk.
    origin = git(path, "config", "--get", "remote.origin.url").removesuffix(".git")
    location = re.escape(f"{workspace}/{slug}")
    if not re.fullmatch(rf"(?:(?:https://|ssh://(?:git@)?)(?:ssh\.)?bitbucket\.org/|"
                        rf"git@(?:(?:ssh\.)?bitbucket\.org|bitbucket-bmg|bitbucket-{re.escape(workspace)}):){location}", origin):
        raise ValueError(f"Clone origin does not match Bitbucket repository {slug}")


def merge_evidence(clone, pr, sha):
    if not re.fullmatch(r"[0-9a-f]{40}|[0-9a-f]{64}", sha):
        raise ValueError("Expected the full Git merge object ID")
    row = git(clone, "show", "-s", "--format=%H%x00%P%x00%cI%x00%s", sha)
    commit, parents, date, subject = row.split("\0")
    parents = parents.split()
    branch = pr["source"]["branch"]["name"]
    if (commit != sha or len(parents) != 2 or pr["state"] != "MERGED"
            or subject != f"Merged in {branch} (pull request #{pr['id']})"):
        raise ValueError(f"Git object does not identify a two-parent merge of PR {pr['id']}")
    refs = git(clone, "branch", "-r", "--contains", sha).splitlines()
    target = pr["destination"]["branch"]["name"]
    if f"origin/{target}" not in {ref.strip() for ref in refs}:
        raise ValueError(f"Git merge for PR {pr['id']} is not reachable from origin/{target}")
    original = git(clone, "rev-list", "--reverse", f"{parents[0]}..{parents[1]}").splitlines()
    provider_hash = (pr.get("merge_commit") or {}).get("hash")
    if provider_hash and not sha.startswith(provider_hash):
        raise ValueError(f"Git merge for PR {pr['id']} differs from the Bitbucket merge commit")
    return dict(sha=sha, parents=parents, committed=date, subject=subject, original=original,
                provider_hash=provider_hash, source="two-parent Git merge on the recorded destination branch")


def issue_keys(text, project):
    return {key for key in JIRA_KEY.findall(text or "") if key.startswith(f"{project}-")}


async def optional(awaitable, gaps, name):
    try:
        return await awaitable
    except SourceUnavailable as exc:
        gaps.append(f"{name}: {exc}")
        return None


async def capture_bitbucket(bridge, repos, project, gaps):
    result = {}
    for slug, spec in sorted(repos.items()):
        if not SLUG.fullmatch(slug) or slug in {".", ".."}:
            raise ValueError("Invalid Bitbucket repository slug")
        repo = await bridge.bb("getBitbucketRepository", slug)
        if repo["full_name"] != f"{bridge.workspace}/{slug}" or not repo.get("uuid"):
            raise ValueError(f"Bitbucket repository identity did not match {slug}")
        clone = spec.get("clone")
        if clone:
            verify_clone(clone, bridge.workspace, slug)
        policy = spec["policy"]
        re.compile(policy["branch_pattern"])
        names = set(policy["static"]) | set(policy["development"]) | {repo["mainbranch"]["name"]}
        branches = await optional(bridge.bb_rest(slug, "refs/branches"), gaps, f"{slug} full branch inventory")
        if branches is None:
            branches = [await bridge.bb("getBitbucketRepoBranch", slug, branchName=name) for name in sorted(names)]
        ids = spec.get("pull_requests")
        if ids is None:
            listed = []
            for state in ("OPEN", "MERGED", "DECLINED"):
                listed.extend(await bridge.bb_pages("listBitbucketRepoPullRequests", slug, state=state))
            ids = [row["id"] for row in listed]
        if any(type(number) is not int or number < 1 for number in ids):
            raise ValueError(f"Invalid pull request number in {slug}")
        captured = {}
        for number in sorted(set(ids)):
            pr = await bridge.bb("getBitbucketRepoPullRequest", slug, prId=number, fields=[
                "id", "title", "state", "author", "source", "destination", "created_on", "updated_on",
                "links", "summary", "description", "merge_commit", "closed_on", "merged_on"])
            if pr.get("id") != number:
                raise ValueError(f"Unexpected pull request returned for {slug}#{number}")
            label = f"{slug}#{number}"
            activity = await optional(bridge.bb_rest(slug, f"pullrequests/{number}/activity"), gaps, f"{label} activity")
            comments = await bridge.bb_pages("listBitbucketRepoPullRequestComments", slug, prId=number,
                fields=["values.id", "values.user.uuid", "values.user.account_id", "values.created_on",
                        "values.updated_on", "values.deleted", "values.pending", "values.content",
                        "values.inline", "values.parent", "values.links", "next", "size"])
            commits = await optional(bridge.bb_rest(slug, f"pullrequests/{number}/commits"), gaps, f"{label} Bitbucket commit list")
            merge = None
            sha = spec.get("git_merges", {}).get(str(number))
            if sha:
                if not clone:
                    raise ValueError("Git merge evidence requires the repository clone")
                merge = merge_evidence(clone, pr, sha)
            elif clone and pr["state"] == "MERGED":
                short = (pr.get("merge_commit") or {}).get("hash") or ""
                if re.fullmatch(r"[0-9a-f]{12,64}", short):
                    try:
                        resolved = git(clone, "rev-parse", "--verify", f"{short}^{{commit}}")
                        merge = merge_evidence(clone, pr, resolved)
                    except (ValueError, subprocess.CalledProcessError):
                        gaps.append(f"{label} provider merge lacks matching two-parent Git evidence")
            originals = [row["hash"] for row in commits] if commits is not None else (merge or {}).get("original", [])
            records = []
            for original in dict.fromkeys(originals):
                try:
                    if not clone:
                        raise ValueError("repository clone unavailable")
                    records.append(read_commit(clone, original))
                except (ValueError, subprocess.CalledProcessError) as exc:
                    gaps.append(f"{label} commit {original} has no local patch evidence ({type(exc).__name__})")
            if commits is None and not merge:
                gaps.append(f"{label} original commit coverage is unknown")
            keys = sorted(issue_keys(" ".join([pr.get("title", ""), pr["source"]["branch"]["name"]]), project))
            captured[str(number)] = dict(pr=pr, issue_keys=keys, activity=activity, comments=comments,
                                         commits=commits, git_merge=merge, git_records=records)
        result[slug] = dict(repository=repo, branches=branches, policy=policy, pull_requests=captured,
                            selected_pull_requests=spec.get("pull_requests"))
    return result


def jet_request(profile, spec, period, bitbucket):
    project = profile["site"]["project"]["key"]
    explicit = spec.get("jira_issues")
    keys = set(explicit or [])
    for repo in bitbucket.values():
        for pr in repo["pull_requests"].values():
            keys.update(pr["issue_keys"])
            for commit in pr["git_records"]:
                keys.update(issue_keys(commit["subject"], project))
    if any(not JIRA_KEY.fullmatch(key) or not key.startswith(f"{project}-") for key in keys):
        raise ValueError("Requested Jira issue is outside the saved project")
    seed_filter = None
    if explicit is None:
        author = json.dumps(profile["person"]["jira"])
        seed_filter = (f"worklogAuthor = {author} AND worklogDate >= '{period['start']}' "
                       f"AND worklogDate < '{period['end']}'")
    return dict(site_id=profile["site"]["id"], project=project, issue_keys=sorted(keys),
                seed_jql=seed_filter, context=spec.get("jira_context", "related"))


def check_index_scope(path, request):
    """JET 0.4 exports the union, so one index may only widen its selection."""
    if not path.exists():
        return
    with closing(sqlite3.connect(path.resolve().as_uri() + "?mode=ro", uri=True)) as db:
        # A first publication can leave an empty destination on interruption.
        if not db.execute("SELECT 1 FROM sqlite_schema LIMIT 1").fetchone():
            return
        site, = db.execute("SELECT site_id FROM export_metadata").fetchone()
        payload, = db.execute("SELECT payload FROM snapshot_metadata").fetchone()
    previous = json.loads(payload)
    contexts = {"none": 0, "parents": 1, "related": 2}
    if (site != request["site_id"] or previous["project"] != request["project"]
            or previous["seed_filter"] != request["seed_jql"]
            or not set(previous["requested_keys"]).issubset(request["issue_keys"])
            or contexts[previous["context"]] > contexts[request["context"]]):
        raise ValueError("The JET index already contains a different Jira scope. Use a separate capture root.")


def import_jet(source, target, request, *, additive=False):
    if not source.is_file():
        raise ValueError("JET SQLite export does not exist")
    try:
        with closing(sqlite3.connect(source.resolve().as_uri() + "?mode=ro", uri=True)) as export, \
             closing(sqlite3.connect(target)) as db:
            export.backup(db)
            if db.execute("PRAGMA application_id").fetchone() != (0x4A455431,) or db.execute(
                    "PRAGMA user_version").fetchone() != (2,):
                raise ValueError("Expected a JET v2 SQLite snapshot")
            if db.execute("PRAGMA quick_check").fetchall() != [("ok",)] or db.execute("PRAGMA foreign_key_check").fetchone():
                raise ValueError("JET SQLite export failed integrity verification")
            site, = db.execute("SELECT site_id FROM export_metadata").fetchone()
            row = db.execute("SELECT payload FROM snapshot_metadata").fetchone()
            if not row:
                raise ValueError("JET export has no snapshot metadata. Use the JET snapshot interface.")
            metadata = json.loads(row[0])
            if additive and metadata.get("additive") is not True:
                raise ValueError("Expected an additive JET snapshot. Run JET 0.4.0 or later with --additive.")
            if not additive and metadata.get("additive") is True:
                raise ValueError("An external additive JET index may include unrelated issues. Use the prepared JET path.")
            if (site != request["site_id"] or metadata["project"] != request["project"]
                    or metadata["requested_keys"] != request["issue_keys"]
                    or metadata["seed_filter"] != request["seed_jql"] or metadata["context"] != request["context"]):
                raise ValueError("JET SQLite export does not match the prepared Jira scope")
            counts = {name: db.execute(f"SELECT COUNT(*) FROM {table}").fetchone()[0]
                      for name, table in (("issues", "issues"), ("worklogs", "worklogs"), ("comments", "issue_comments"))}
            roles = db.execute("SELECT count(*) FROM issue_selection").fetchone()[0]
            if roles != counts["issues"]:
                raise ValueError("JET SQLite export is missing issue selection roles")
    except sqlite3.Error as error:
        raise ValueError(f"Invalid JET SQLite export: {error}") from error
    return counts, metadata["gaps"]


def draft_directory(root, pointer):
    name = load(pointer)["capture"]
    if not re.fullmatch(r"capture-[a-zA-Z0-9_]+", name):
        raise ValueError("Invalid draft pointer")
    return root / name


def capture(root, profile, spec, refresh, *, prepare=False, jira_db=None, import_index=False):
    period = window(spec)
    project = profile["site"]["project"]["key"]
    if not re.fullmatch(r"[A-Z][A-Z0-9_]*", project) or not SLUG.fullmatch(profile["workspace"]["slug"]):
        raise ValueError("Invalid project key or workspace slug in the saved profile")
    pointer = root / "current.json"
    if not refresh and pointer.exists():
        return reuse(root, profile, spec, period)
    index = root / "jet.sqlite"
    if import_index:
        jira_db = index
    if not prepare and jira_db is None:
        raise ValueError("Prepare a capture, run the JET command, then use --import-jet")
    root.mkdir(mode=0o700, parents=True, exist_ok=True)
    with (root / ".capture.lock").open("a") as lock:
        fcntl.flock(lock, fcntl.LOCK_EX)
        if not refresh and pointer.exists():
            return reuse(root, profile, spec, period)
        draft = root / ".draft.json"
        if prepare and not draft.exists():
            if pointer.exists() and load(completed(root)[0] / "profile.json") != profile:
                raise ValueError("The capture root belongs to another profile. Use a separate capture root.")
            directory = Path(tempfile.mkdtemp(prefix="capture-", dir=root))
            state = dict(window=period, selection=selection(spec), started_at=datetime.now(timezone.utc).isoformat(), gaps=[])
            bitbucket = asyncio.run(capture_bitbucket(BitbucketBridge(profile), spec["repositories"], project, state["gaps"]))
            write(directory / "bitbucket.json", bitbucket)
            write(directory / "profile.json", profile)
            request = jet_request(profile, spec, period, bitbucket)
            check_index_scope(index, request)
            write(directory / "jet-request.json", request)
            write(directory / "draft.json", state)
            pending = root / ".draft.pending"
            write(pending, {"capture": directory.name})
            pending.replace(draft)
        elif not draft.exists():
            raise ValueError("Prepare a capture before importing a JET SQLite export")
        directory = draft_directory(root, draft)
        state = load(directory / "draft.json")
        if (state["window"] != period or state["selection"] != selection(spec)
                or load(directory / "profile.json") != profile):
            raise ValueError("Prepared capture uses a different profile or scope. Choose another capture directory.")
        request_path = directory / "jet-request.json"
        if prepare:
            return dict(reused=False, status="awaiting-jet", directory=str(directory), jet_request=str(request_path),
                        jet_db=str(index), jet_command=["jet", "snapshot", "--request", str(request_path),
                                                       "--db", str(index), "--additive"])
        candidate = directory / "jira.pending.sqlite"
        published = directory / "jira.sqlite"
        if jira_db.resolve() in {candidate.resolve(), published.resolve()}:
            raise ValueError("Write the JET export outside the AWE capture generation before importing it")
        try:
            coverage, jira_gaps = import_jet(jira_db, candidate, load(request_path), additive=jira_db.resolve() == index.resolve())
            candidate.replace(published)
        finally:
            candidate.unlink(missing_ok=True)
        bitbucket = load(directory / "bitbucket.json")
        coverage.update(repositories=len(bitbucket), pull_requests=sum(len(repo["pull_requests"]) for repo in bitbucket.values()))
        gaps = [*state["gaps"], *jira_gaps]
        manifest = dict(version=2, status="complete", started_at=state["started_at"], captured_at=datetime.now(timezone.utc).isoformat(),
                        window=period, selection=selection(spec), site_id=profile["site"]["id"], project=project,
                        workspace_id=profile["workspace"]["id"],
                        repository_ids={slug: data["repository"]["uuid"] for slug, data in bitbucket.items()},
                        coverage=coverage, gaps=gaps,
                        sha256={artifact: checksum(directory / artifact) for artifact in ARTIFACTS})
        write(directory / "manifest.json", manifest)
        pending = root / ".current.pending"
        write(pending, {"capture": directory.name})
        pending.replace(pointer)
        draft.unlink()
        return dict(reused=False, directory=str(directory), coverage=coverage, gaps=gaps)


def reuse(root, profile, spec, period):
    directory, manifest = completed(root)
    if (manifest["window"] != period or manifest["selection"] != selection(spec)
            or load(directory / "profile.json") != profile):
        raise ValueError("Saved capture uses a different profile or scope. Choose another directory or explicitly refresh.")
    return dict(reused=True, directory=str(directory), coverage=manifest["coverage"])


def selection(spec):
    return {"jira_issues": spec.get("jira_issues"), "jira_context": spec.get("jira_context", "related"), "repositories": {
        slug: {key: repo[key] for key in ("pull_requests", "policy", "git_merges") if key in repo}
        for slug, repo in spec["repositories"].items()}}


def main():
    os.umask(0o077)
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("root", type=Path)
    parser.add_argument("--profile", type=Path, required=True)
    parser.add_argument("--spec", type=Path, required=True)
    parser.add_argument("--refresh", action="store_true")
    mode = parser.add_mutually_exclusive_group()
    mode.add_argument("--prepare", action="store_true")
    mode.add_argument("--import-jet", action="store_true", help="import the additive JET snapshot from the capture root")
    mode.add_argument("--jira-db", type=Path, help="import an external scoped JET snapshot")
    args = parser.parse_args()
    print(json.dumps(capture(args.root, validate(load(args.profile)), load(args.spec), args.refresh,
                             prepare=args.prepare, jira_db=args.jira_db, import_index=args.import_jet)))


if __name__ == "__main__":
    try:
        main()
    except (ValueError, OSError, KeyError, sqlite3.Error, SourceUnavailable, subprocess.CalledProcessError) as error:
        sys.exit(f"Capture failed: {error}")
