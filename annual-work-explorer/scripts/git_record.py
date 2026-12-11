"""Read one original Bitbucket PR commit from a local Git object database."""
import argparse
import json
import re
import subprocess


def read_commit(repo, sha):
    if not re.fullmatch(r"[a-fA-F0-9]{40}|[a-fA-F0-9]{64}", sha):
        raise ValueError("Expected a complete Git object ID")

    def git(*args):
        return subprocess.check_output(["git", "-C", repo, *args])

    raw = git("show", "-s", "--format=%H%x00%ae%x00%aI%x00%P%x00%s", sha)
    oid, author, date, parents, subject = raw.decode().rstrip("\n").split("\0")
    record = dict(sha=oid, author=author, date=date, subject=subject,
                  merge=len(parents.split()) > 1, files=[], patch=None)
    if record["merge"]:
        return record
    opts = ["show", "--format=", "--no-ext-diff", "--no-textconv", "--no-color",
            "--no-renames", "--diff-algorithm=myers"]
    patch = git(*opts, "--binary", sha)
    digest = subprocess.run(["git", "patch-id", "--stable"], input=patch,
                            capture_output=True, check=True).stdout.split()
    record["patch"] = digest[0].decode() if digest else None
    # Detect renames for churn even though patch hashing uses a fixed no-renames policy.
    stats = iter(git(*opts, "--find-renames=50%", "--numstat", "-z", sha).split(b"\0"))
    for entry in stats:
        if not entry:
            continue
        adds, deletes, path = entry.split(b"\t", 2)
        if not path:
            next(stats)
            path = next(stats)
        added, removed = (None, None) if adds == b"-" else (int(adds), int(deletes))
        record["files"].append(dict(path=path.decode(errors="surrogateescape"),
                                    added=added, removed=removed,
                                    lines=None if added is None else added + removed))
    return record


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("repo")
    parser.add_argument("sha")
    args = parser.parse_args()
    print(json.dumps(read_commit(args.repo, args.sha)))
