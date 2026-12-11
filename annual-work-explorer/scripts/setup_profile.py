"""Discover Git email aliases and manage one private contributor profile per run directory."""
import argparse
import json
import os
from pathlib import Path
import subprocess
import sys
import tempfile


def discover(repositories, names):
    wanted = {name.strip().casefold() for name in names}
    matches = set()
    for repo in repositories:
        # Lowercase format placeholders retain original names/emails even with a mailmap.
        rows = subprocess.check_output(
            ["git", "-C", repo, "log", "--all", "--format=%an%x00%ae", "--no-show-signature"]
        )
        for row in rows.splitlines():
            author, email = row.decode("utf-8", errors="replace").split("\0", 1)
            if author.strip().casefold() in wanted and email.strip():
                matches.add(email.strip().casefold())
    return sorted(matches)


def validate(profile):
    if not isinstance(profile, dict) or profile.get("version") != 1:
        raise ValueError("Expected contributor profile version 1")
    for section, fields in {
        "site": ("id", "name", "url"), "workspace": ("id", "name", "slug"),
        "person": ("display", "jira", "bitbucket"),
    }.items():
        value = profile.get(section)
        if not isinstance(value, dict) or any(
            not isinstance(value.get(key), str) or not value[key].strip() for key in fields
        ):
            raise ValueError(f"{section} requires nonempty strings for {', '.join(fields)}")
    person = profile["person"]
    for field in ("aliases", "emails", "excluded_emails"):
        values = person.get(field)
        if not isinstance(values, list) or any(not isinstance(v, str) or not v.strip() for v in values):
            raise ValueError(f"person.{field} must be a list of nonempty strings")
    included = {v.strip().casefold() for v in person["emails"]}
    if included.intersection(v.strip().casefold() for v in person["excluded_emails"]):
        raise ValueError("Email decisions overlap")
    return profile


def save(path, profile, replace):
    validate(profile)
    path.parent.mkdir(parents=True, exist_ok=True, mode=0o700)
    with tempfile.NamedTemporaryFile(mode="w", encoding="utf-8", dir=path.parent, delete=False) as f:
        temp = Path(f.name)
        try:
            json.dump(profile, f, ensure_ascii=False, indent=2)
            f.write("\n")
            f.flush()
            os.fsync(f.fileno())
            if replace:
                os.replace(temp, path)
            else:
                os.link(temp, path)
        finally:
            temp.unlink(missing_ok=True)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    cmd = parser.add_subparsers(dest="command", required=True)
    scan = cmd.add_parser("discover")
    scan.add_argument("--name", action="append", required=True)
    scan.add_argument("--repo", type=Path, action="append", required=True)
    for action in ("show", "save"):
        sub = cmd.add_parser(action)
        sub.add_argument("directory", type=Path)
        if action == "save":
            sub.add_argument("--replace", action="store_true", help="Apply an explicit profile edit")
    args = parser.parse_args()
    if args.command == "discover":
        print(json.dumps(discover(args.repo, args.name)))
        return
    path = args.directory / "profile.json"
    if args.command == "save":
        save(path, json.load(sys.stdin), args.replace)
    else:
        print(json.dumps(validate(json.loads(path.read_text(encoding="utf-8"))), indent=2))


if __name__ == "__main__":
    try:
        main()
    except (ValueError, OSError, subprocess.CalledProcessError) as error:
        sys.exit(str(error))
