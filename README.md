# Annual Work Explorer

*Your development year in review.*

Annual Work Explorer turns Jira worklogs and Bitbucket pull requests into a personal report on logged time, code changes, and reviews. It produces three shareable cards and a JSON file that traces the numbers to their source records.

## Setup

Install Python 3.11 or later, Git, and uv. From the repository root, run:

```sh
uv sync --locked
```

## Quick start

In an agent chat with this repository open, use these prompts:

1. “Set up Annual Work Explorer for me.”
2. “Build my Annual Work Explorer report for YEAR in TIMEZONE.”

## Documentation

- [Contributor setup](annual-work-explorer/references/setup.md)
- [Capture and offline reporting](annual-work-explorer/references/capture.md)
- [Design and development](docs/index.md)
