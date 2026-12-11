# Snapshot contract

Use UTF-8 JSON, integer PR numbers and timezone-aware ISO timestamps. All identifiers must be stable across pages. Keep the snapshot with the report to preserve provenance. This is the normalized agent-to-renderer contract, independent of the exporter's schema.

## Offline reporting layers

The [capture workflow](capture.md) writes source artifacts keyed by stable Jira issue and worklog IDs, Bitbucket repository UUIDs and PR numbers, and Git object IDs. Subsequent outputs include fingerprints of their saved inputs.

| File | Contents and keys |
|---|---|
| `grouping.json` | Resolved issue and Epic membership, PR eligibility, deduplication decisions, unresolved links, file buckets and worklog attribution. Issue records are keyed by Jira key, commit records by repository, PR number and SHA, and worklogs by worklog ID. |
| `summaries.json` | One summary per issue and Epic. Issue records link to descriptions and comment IDs. Epic records reference their own issue summary and child keys. The agent can refine the saved summaries using those references. |
| `topics.json` | Up to ten named topics, Epic membership and rationale, unassigned Epics, and topic assignment by issue key. A topic rerun consumes the same summaries. |
| `detailed.json` | Eligible and excluded PR decisions, observed closure and review evidence, retained commit and worklog records, file buckets, assignments and coverage. Non-Epic and unassigned work remains present. |
| `metrics.json` and cards | Monthly and annual figures, peak verified months, ranked topics, distinct reviewed PRs and direct PR effort. Totals and rankings derive from the detailed records and carry forward coverage limitations. |

| Field | Contents |
|---|---|
| year, timezone | Calendar year as an integer and IANA zone name |
| person | display, jira (account ID), bitbucket (UUID), emails (verified Git aliases) |
| repos | Map repository slug to static (all long-lived branches), development (accepted integration targets), branch_pattern (full-match regex) and evidence (branch discovery rationale) |
| issues | Map Jira key to topic and rationale. Include summary or epic when evidence is needed. A missing key falls into Unassigned. |
| prs | repo, id, author (Bitbucket ID), source, target, state (merged/declined/open), closed (terminal event timestamp or null), issue (primary key or null), reviews, commits. Set automation to true for CI promotions. |
| reviews | For each PR, actor, date, kind. Supported signals are approve, request-changes and review-comment. Normalize only human review actions. |
| commits | Original PR commit records from git_record.py, optionally enriched with issue. An explicit null issue marks an unresolved link. When normalizing Bitbucket diffs directly use the same fields, null patch when unavailable, and null lines for binary files. |
| worklogs | id, issue, author (Jira ID), started, seconds, optional pr as [repo, number]. Only attach a PR when the worklog references it or equivalent evidence establishes that this particular entry was spent on it. A shared issue alone is insufficient. |
| verified_months | Month numbers with verified logging and complete churn coverage. An inactive month can be verified. Missing verification suppresses the month's rate and full-year average. |
| extensions, notes, demo | Optional lowercase suffix overrides (without leading dot) to code, prose, data/config, other or a custom bucket. notes is a list of coverage and classification decisions. demo labels fictional cards. |

## Counting policy

Commit author date sets the month of work represented in merged PRs as of export. Personal Jira seconds use worklog start date. Each source uses its own event date in the reporting timezone, including review actions on PRs still open. Closures count the contributor's authored PRs by terminal outcome. Reviews count distinct eligible PRs authored by others.

Compute churn as additions plus deletions. Classify by destination filename on rename, skip binary line counts, and inspect unusual extensions, vendored code and generated sources before interpreting totals. Use file path evidence to flag generated-code inflation in the notes. Hours include all personal in-scope logs, including design and reviews. Annual rate divides total code churn by total logged hours. Months with zero hours have undefined rates. Show all tied peak months. Directly attributable hours provide a lower bound for PR effort; the report ranks eligible merged PRs with explicit PR-specific logs.

## Duplicate evidence

The renderer checks exact SHA within repository, then stable patch IDs within repository and primary issue (or PR if unlinked). This second check catches clean rebases and many cherry-picks while preserving unrelated identical edits. A cross-ticket cherry-pick with a different SHA may survive. Stable patch IDs ignore whitespace, so a legitimate reapplication can also collapse. Use PR ancestry and the raw snapshot to examine ambiguous matches. Conflict-edited rebases and many-to-one squashes can change the patch. Prefer a single original PR history for squashes. Compare patch series with Git range-diff for ambiguous histories and record any manual exclusions. [Git patch-id](https://git-scm.com/docs/git-patch-id)
