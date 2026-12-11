---
name: awe-development
description: Design, implement, or review changes to Annual Work Explorer. Use for contributor setup, Jira and Bitbucket evidence, SQLite capture and reuse, attribution, topics, metrics, and cards. For running a contributor report, use the Annual Work Explorer skill.
---

# AWE development

Read the [design doc](../../../docs/index.md) for the architecture and reporting rules. Use the existing [capture workflow](../../../annual-work-explorer/references/capture.md) and [snapshot contract](../../../annual-work-explorer/references/snapshot.md) when touching those interfaces.

- Keep Jira access, selection, context expansion, and pagination in JET. AWE may prepare a JET request, then import and read the finished SQLite export. If Jira evidence is missing, change JET and its SQLite contract. Describe the minimum compatible JET version and verify it before claiming the AWE path is ready.
- Keep capture and analysis separate. Publish a generation after validating its inputs. Keep the prior complete generation available on failure. Reuse local artifacts without Atlassian reads, and refresh only on explicit request. Preserve source IDs, selection roles, and coverage gaps.
- A published comment on someone else’s eligible PR is enough for review participation. Count distinct PRs. Record a later merge as a separate outcome. Use Bitbucket creation and verified merge timestamps for elapsed time, and retain the evidence for first-comment intervals. Keep original comment bodies in the private source export.
- Keep deterministic grouping and deduplication separate from summaries and topic decisions. Apply topic changes to the saved grouping and summaries. Reconcile report totals to source evidence and keep unassigned work in the overall totals.
- Use fictional fixtures in the repository. For live checks, keep the scope bounded to the issue being tested and store source artifacts privately. Run the relevant tests and verify the actual boundary changed, such as a JET SQLite export imported offline or a failed refresh preserving the previous generation. Report simulated and live timings separately.
