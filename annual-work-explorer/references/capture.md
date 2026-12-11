# Raw evidence capture

Use a private run directory outside source control. The capture uses an existing contributor profile with a Jira project, a Bitbucket workspace and confirmed accounts. The raw capture is separate from the [renderer snapshot](snapshot.md).

Save a capture specification with a half-open date interval in one calendar year and an IANA timezone. Each repository needs a branch policy and evidence for the policy. Provide an authorized local clone when commit objects are available.

```json
{
  "start": "2026-01-01",
  "end": "2027-01-01",
  "timezone": "Europe/Amsterdam",
  "repositories": {
    "example": {
      "clone": "/path/to/example",
      "policy": {
        "static": ["main", "dev", "staging"],
        "development": ["dev"],
        "branch_pattern": "(?:fix|feat)/EXAMPLE-[0-9]+(?:-.+)?",
        "evidence": "Development PRs target dev. The release workflow promotes dev through staging to main."
      }
    }
  }
}
```

Without explicit selectors, capture Jira worklog matches for the saved contributor and all open, merged and declined PRs in the selected repos. This includes PRs created outside the reporting dates because their review or closure events may be in the window. Related PR issue keys within the saved project are included even when assigned to someone else. The capture follows parent, parent-to-child and direct issue links from seed issues. Full Jira fields preserve relationship and description evidence, and issue comments are fetched separately through the final page. The raw SQLite keeps the individual visible worklogs returned by JET, including worklogs outside the window. Offline normalization selects the saved contributor’s in-window worklogs from seed issues. For a bounded capture, set top-level `jira_issues` to an array of issue keys, `jira_context` to `parents`, and `pull_requests` under each repository to an array of PR numbers. This retains links but fetches only the seed issues and any in-project parents. The manifest records these restrictions.

If Bitbucket original PR commits are unavailable, `git_merges` under a repository can map individual PR numbers to full Git merge SHAs. The helper accepts these as original-commit evidence only when the two-parent merge identifies the specific Bitbucket PR and source branch and is reachable from its documented destination in the verified clone. The Git merge timestamp remains separate from the Bitbucket closure event. Git commit records retain both per-file line counts and stable patch IDs.

## Prepare Bitbucket evidence and import JET SQLite

Run these commands from the skill directory. Keep both the capture and JET output in private directories outside source control.

```sh
python scripts/capture.py CAPTURE_ROOT --profile PROFILE_JSON --spec SPEC_JSON --prepare
jet snapshot --request JET_REQUEST_JSON --db JET_SQLITE --additive
python scripts/capture.py CAPTURE_ROOT --profile PROFILE_JSON --spec SPEC_JSON --import-jet
```

Preparation collects Bitbucket evidence and prints the JET command, request path, and stable `JET_SQLITE` path at `CAPTURE_ROOT/jet.sqlite`. Use JET 0.4.0 or later. To use the authenticated MCP host, add `--transport mcp` to the printed command or run `python -m jira_export_tool.snapshot --request JET_REQUEST_JSON --db JET_SQLITE --additive` with the published Python package. JET owns Jira selection, pagination, scope expansion, and SQLite writes. A concurrent host can dispatch JET’s ordered `jiraBatch` requests with `--workers 8`.

Keep the same JET path for each refresh and preserve its checkpoint after an interrupted export. JET uses the saved issue payloads, comments and worklogs, and may query Jira for matching IDs or Epic children when it needs to discover membership. The index accumulates the requested issues. Use one profile and one seed filter per capture root. You can add explicit keys or expand Jira context in that root. Use a separate capture root for a narrower or unrelated Jira selection. JET 0.4 exposes accumulated issue roles and cannot export a precise scoped view from a project-wide index. If you already have an independently scoped standard JET export, `--jira-db FILE` imports it directly.

The default uv environment includes JET on Linux x86-64 with glibc. Run the Python MCP bridge from the repository root.

```sh
uv run --locked python -m jira_export_tool.snapshot --request JET_REQUEST_JSON --db JET_SQLITE --additive
```

On other platforms, run JET on a supported host and import the finished SQLite export. If the wheel is incompatible with your Linux x86-64 environment, such as Alpine Linux, use `uv sync --locked --no-install-package jira-export-tool` to set up offline analysis and rendering, then pass `--no-sync` to `uv run`.

The Bitbucket host protocol is unchanged. Dispatch its `executeRead` requests on the saved workspace. `bitbucketGet` is a host operation for GET requests to the fixed `https://api.bitbucket.org` origin. Allow the scoped branch collection and selected PR activity and commits routes. Send `{"data": API_RESPONSE}`. Return `{"unavailable": true, "reason": "..."}` when an optional capability is absent so the capture can record the gap. Keep credentials with their hosts.

The import checks the JET database identity, integrity, prepared scope and issue selection roles. The capture contains `jira.sqlite`, `bitbucket.json`, a copy of the profile, and `manifest.json`. Jira issue payloads, comments, worklogs and context roles all come from SQLite. The manifest records the reporting window, timestamps, stable source IDs, selection, coverage gaps and artifact checksums. Capture dates bound a collection run across distinct services. A scope can finish with recorded source gaps. A preparation or failed import leaves the existing completed generation available.

## Reuse and render locally

Run `capture.py CAPTURE_ROOT --profile PROFILE_JSON --spec SPEC_JSON` to reopen the current generation. It verifies checksums and issues zero source requests. For an explicit refresh, pass `--refresh` to both AWE commands in the sequence above. JET reuses the saved point-in-time records even during a refresh. The completed AWE generations keep their own SQLite copies. Captures written before the SQLite-only interface need a fresh JET export before rebuilding the analysis. Existing rendered results remain available.

```sh
python scripts/stages.py analyze CAPTURE_ROOT ANALYSIS_DIR
python scripts/stages.py topics ANALYSIS_DIR/summaries.json topics.json
python scripts/stages.py metrics ANALYSIS_DIR topics.json detailed.json
python scripts/stages.py render detailed.json OUTPUT
```

All four commands read local files. `analyze` reuses grouping and summaries while their input fingerprints match. The topic step proposes groups using Epic titles, components, child titles, description terms and saved relationships. Review the proposals and pass `--plan plan.json` to replace them with a list of objects containing `name`, `epics` and `rationale`. You can save a second plan from the same summaries without running `analyze` again. See the [reporting layer contract](snapshot.md#offline-reporting-layers) for roles and keys.

Optional `--verified-months FILE` on the metrics step accepts records such as `{"month": 11, "jira": "coverage evidence", "git": "coverage evidence"}`. Supply it only when each entire month was captured and the noted evidence establishes complete Jira logging and Git churn coverage. Rates stay unavailable for a bounded issue or PR sample.

Normalization uses a Bitbucket terminal event when available. It can also use the committer timestamp of a two-parent merge when Bitbucket identifies that exact merge object and the local Git evidence validates the PR and destination. The PR card counts distinct eligible PRs where the contributor left a published comment on someone else’s work. Approval and change-request events are optional raw evidence. The report lists which commented-on PRs later merged without assigning causality to the comments.

The private raw snapshot stores comment bodies and available metadata, including author, timestamp, thread and inline location. The detailed output keeps comment references, times and keyword-based themes. It does not duplicate bodies. Timing uses Bitbucket `created_on` as PR creation, including any time spent in draft. It records creation-to-merge and first reviewer-comment intervals with the source of each timestamp and a sample size for each median. To render a compatible snapshot directly, use `scripts/normalize.py` followed by `scripts/report.py`.
