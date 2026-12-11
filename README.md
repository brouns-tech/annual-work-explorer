# Annual Work Explorer

Annual Work Explorer (AWE) turns your Jira worklogs and Bitbucket pull requests into a development year in review. It reports logged time, code churn, topics, and review activity as three PNG cards and an auditable `metrics.json`.

![Fictional example of the year-in-review card](examples/cards/year.png)

## Quick start

From the repository root, use Python 3.11 or later and uv to render a fictional report. The example runs without Atlassian credentials or JET.

```sh
uv sync --locked
uv run --locked python annual-work-explorer/scripts/report.py examples/sample.json /tmp/annual-work-explorer
```

Open `year.png`, `topics.png`, and `pull-requests.png` in the output directory. The JSON file records the evidence and coverage behind the figures.

## Build your own report

1. **Set up a profile.** Ask your agent to “Set up Annual Work Explorer.” The setup saves your Jira project, Bitbucket workspace, and verified Git identities for future runs. [Setup guide](annual-work-explorer/references/setup.md)
2. **Capture evidence.** Choose a reporting window and repositories. AWE saves Bitbucket and Git evidence alongside the Jira SQLite export from JET 0.4.0 or later. [Capture guide](annual-work-explorer/references/capture.md)
3. **Analyze and render offline.** Reuse the saved capture to group work by issue and Epic, refine topics, and rebuild the metrics and cards. [AWE skill](annual-work-explorer/SKILL.md) · [Snapshot contract](annual-work-explorer/references/snapshot.md)

On Linux x86-64 with glibc, use `uv sync --locked --extra jet` to install JET’s optional Python MCP bridge. Use `--extra jet` when invoking that bridge with `uv run`. The [capture guide](annual-work-explorer/references/capture.md) also covers the standalone `jet snapshot` CLI.

## Development

Use Git for repository evidence and development. Run the tests and strict docs build from the repository root.

```sh
uv run --locked python -m unittest discover -s tests -v
uv run --locked --group docs zensical build --strict
```

Preview the docs with `uv run --locked --group docs zensical serve`. After changing dependencies, run `uv lock` and commit the updated lockfile. [Design doc](docs/index.md) · [Development skill](.agents/skills/awe-development/SKILL.md)
