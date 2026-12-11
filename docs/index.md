# Annual Work Explorer design

Annual Work Explorer (AWE) turns a contributor’s Jira and Bitbucket activity into a report they can audit and rebuild offline. It freezes source evidence first, then derives groupings, topics, metrics, and cards from that evidence.

## Source ownership

| Component | Responsibility |
| --- | --- |
| JET | Owns Jira access, selection, relationship expansion, pagination, and SQLite publication. Exports issue payloads, comments, worklogs, seed and context roles, and coverage metadata. |
| AWE capture | Prepares the JET request from the saved profile and Bitbucket evidence. Collects Bitbucket and Git evidence, validates the completed JET SQLite export, and publishes the local manifest. |
| AWE analysis and rendering | Reads the completed local exports. Saves grouping, issue and Epic summaries, topic assignments, detailed metrics, and the final cards. |

**SQLite is the Jira interface.** All Jira records used by AWE come from JET’s SQLite export. If AWE needs more Jira evidence, extend JET and its SQLite contract. AWE can describe the requested scope, including Jira keys found in Bitbucket PRs and commits. JET decides how to read that scope from Jira. AWE rejects a database that fails integrity checks or belongs to a different site, project, or selection.

## Capture and reuse

A run uses one saved contributor profile, one Jira site and project, one Bitbucket workspace, and a declared repository set and reporting window. The profile keeps Jira and Bitbucket account IDs and confirmed Git emails, including exclusions. The capture manifest records the chosen scope, timestamps, artifact checksums, and coverage gaps.

Preparation and import are distinct steps. JET 0.4.0 or later maintains the additive SQLite database at the capture root. Each completed generation holds its own verified SQLite copy. JET 0.4 publishes a union, so one capture root can add explicit keys or widen context while retaining the same profile and seed filter. An unfinished draft or failed refresh leaves the previous completed generation available. Reopening a completed generation verifies checksums without reading either source. Refresh requires an explicit request. Keep profiles and real source evidence in private storage outside the repository. Use fictional fixtures for repository examples.

For live verification, choose a bounded sample that exercises the decision being tested. An Epic-context check can use one Epic with a child assigned to someone else and a direct issue link. Check that grouping, topic refinement, and rendering work with source access disabled. Benchmark larger selections with reproducible fixtures, and distinguish simulated throughput from measured live timings.

## Evidence and reporting

- **Issue and work attribution.** Preserve stable source IDs, worklog identities, original PR commit IDs, and exclusion reasons. Use the repository’s branch policy to distinguish work PRs from promotions. Count a worklog once and account for duplicate commits and patches. Retain work outside topics in the overall totals.
- **Topics.** Keep grouping and summaries separate from topic assignments. Derive issue topic membership through its Epic, record a rationale, and leave weak matches unassigned. Topic refinement reuses the saved summaries.
- **Reviews.** A published comment on someone else’s eligible PR is sufficient evidence of review participation. Count distinct PRs. Keep approvals and requests for changes as optional evidence. Record whether a commented-on PR later merged, without attributing the merge to the comments.
- **Comment data.** Keep bodies and available source metadata in the private Bitbucket export. Detailed reports carry references, timestamps, thread or inline context, and optional high-level themes. Treat keyword-based themes as approximate.
- **Timing.** Use Bitbucket `created_on` for creation-to-merge elapsed time. It can include draft time. Use a provider terminal event or verified evidence from the provider-identified merge commit for the merge time. Report first-comment intervals separately and show sample sizes. Incomplete evidence stays visible as a coverage gap.
- **Rates.** Calculate churn per logged hour only for verified periods. An explicitly bounded issue or PR sample supports reconciliation and testing while leaving monthly and annual rates unavailable.

## Development

Use the repository’s `awe-development` skill when contributing. Run these commands from the repository root.

Run the unit tests and choose an end-to-end check that crosses the interface you changed. Jira changes should prove that JET writes the required records to SQLite and that AWE imports them offline. Changes to metrics should reconcile totals against the saved evidence, including work outside topics. Changes to capture reuse should prove a failed refresh preserves the previous generation.

```sh
uv sync --locked
uv run --locked python -m unittest discover -s tests -v
uv run --locked --group docs zensical build --strict
```

Preview the documentation with `uv run --locked --group docs zensical serve`. After changing dependencies, run `uv lock` and commit the updated lockfile.
