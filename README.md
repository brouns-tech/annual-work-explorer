# Annual Work Explorer (AWE)

Your engineering year in Jira and Bitbucket, from time logged to code reviewed.

A personal development yearbook for Jira and Bitbucket. An agent gathers evidence and groups issues into topics. A local Python renderer turns the resulting snapshot into three PNG cards and an auditable JSON ledger.

![Example year card](examples/cards/year.png)

## Try it

With Python 3.11 or later, Git, and uv, run the fictional example from the repository root.

```sh
uv sync --locked
uv run --locked python annual-work-explorer/scripts/report.py examples/sample.json /tmp/annual-work-explorer
```

Open year.png, topics.png and pull-requests.png in the output directory. The accompanying metrics.json contains the monthly rates, file buckets, per-commit and per-worklog attribution, PR ranking, exclusions and coverage notes.

In a checkout, ask “Set up Annual Work Explorer for me.” The agent should follow the [setup workflow](annual-work-explorer/references/setup.md) in this chat. It checks access, discovers Jira sites, Bitbucket workspaces and Git author emails, asks about ambiguous choices, and saves your profile. The same prompt reuses the saved profile on a later run. You can also install the `annual-work-explorer` directory in your agent’s skills directory.

When you want the report, ask “Use $annual-work-explorer for my 2025 development year in Europe/Amsterdam.” The [skill](annual-work-explorer/SKILL.md) uses JET’s SQLite snapshot interface (`jira-export-tool` 0.4.0 or later) for Jira issues, worklogs and comments. AWE reads Jira evidence from the finished SQLite export and uses JET’s additive mode to reuse saved issues on refresh. The [snapshot contract](annual-work-explorer/references/snapshot.md) supports offline rendering from an existing export.

The [capture workflow](annual-work-explorer/references/capture.md) saves Jira and Bitbucket evidence with a checksummed manifest. Later sessions can reuse it, refine topics from saved Epic summaries, and regenerate the metrics and cards offline.

## Development

Use the [AWE development skill](.agents/skills/awe-development/SKILL.md) when changing the project. The [design doc](docs/index.md) explains the source boundaries, saved artifacts, and reporting rules.

Run the tests and build the documentation from the repository root.

```sh
uv run --locked python -m unittest discover -s tests -v
uv run --locked --group docs zensical build --strict
```

Preview the documentation with `uv run --locked --group docs zensical serve`. Use `uv lock` after changing dependencies and commit the updated lockfile.

The default environment can analyze and render saved captures. On Linux x86-64 with glibc, use `uv sync --locked --extra jet` to install the optional JET wheel for Jira capture through an authenticated MCP host. Include `--extra jet` when running the JET Python module through uv. The standalone `jet snapshot` CLI is installed separately. See the [capture workflow](annual-work-explorer/references/capture.md) for both entry points.

## Existing projects

[Apache DevLake](https://devlake.apache.org/docs/Overview/SupportedDataSources/) is the closest data platform. Its Jira and Bitbucket collectors fit teams that already warehouse engineering data. A personal recap would still need worklog attribution, branch qualification, topic assignment and card rendering.

[GitHub Unwrapped](https://github.com/remotion-dev/github-unwrapped) is a visual precedent for a personal annual recap built with Remotion. Its GitHub-based collection would need replacement for this workflow.

Neither project's reviewed documentation describes this complete workflow. Annual Work Explorer keeps the normalized snapshot as the integration boundary so an existing warehouse can supply the same records.
