# Annual Work Explorer (AWE)

Your engineering year in Jira and Bitbucket, from time logged to code reviewed.

A personal development yearbook for Jira and Bitbucket. An agent gathers evidence and groups issues into topics. A local Python renderer turns the resulting snapshot into three PNG cards and an auditable JSON ledger.

![Example year card](examples/cards/year.png)

## Try it

With Python 3.11+, Git and Pillow installed, run the fictional example from the repository root.

```sh
python -m pip install 'Pillow>=10.1'
python annual-work-explorer/scripts/report.py examples/sample.json /tmp/annual-work-explorer
```

Open year.png, topics.png and pull-requests.png in the output directory. The accompanying metrics.json contains the monthly rates, file buckets, per-commit and per-worklog attribution, PR ranking, exclusions and coverage notes.

For a real run, install the `annual-work-explorer` directory in your agent's skills directory, connect Atlassian MCP, and make `jira-export-tool`, authorized Bitbucket history and Git objects available. Ask “Use $annual-work-explorer for my 2025 development year in Europe/Amsterdam.” For setup alone, ask “Set up my Annual Work Explorer profile.” The [setup workflow](annual-work-explorer/references/setup.md) saves your selected Jira site, Bitbucket workspace and confirmed Git emails in a private run directory. Give a later session the same directory to reuse those choices. The [skill](annual-work-explorer/SKILL.md) handles collection and topic assignment. The [snapshot contract](annual-work-explorer/references/snapshot.md) also supports offline rendering from an existing export.

## Existing projects

[Apache DevLake](https://devlake.apache.org/docs/Overview/SupportedDataSources/) is the closest data platform. Its Jira and Bitbucket collectors fit teams that already warehouse engineering data. A personal recap would still need worklog attribution, branch qualification, topic assignment and card rendering.

[GitHub Unwrapped](https://github.com/remotion-dev/github-unwrapped) is a visual precedent for a personal annual recap built with Remotion. Its GitHub-based collection would need replacement for this workflow.

Neither project's reviewed documentation describes this complete workflow. Annual Work Explorer keeps the normalized snapshot as the integration boundary so an existing warehouse can supply the same records.
