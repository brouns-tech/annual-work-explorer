# First-run setup

Use one durable, private run directory per wrap. Keep it outside the skill installation and public repository. Tell the user its path so a new session can reopen it. Reuse an established run directory when given. Otherwise default to `$XDG_STATE_HOME/annual-work-explorer/default` (or `~/.local/state/annual-work-explorer/default` when unset). For separately named profiles, use a sibling directory and report its path. For setup-only requests, finish after saving or loading the profile.

## Resume before discovery

Look for `profile.json` in the run directory. If present, run `python scripts/setup_profile.py show RUN_DIR` from the skill folder. Use the saved scope and identity, including email exclusions. An ordinary resume needs no identity scan, network call or repeated questions. Report a malformed or unsupported profile and offer repair. Only change the profile on an explicit edit. Revalidate choices affected by that edit, particularly account IDs and emails when switching scope or contributor. Use a separate run directory for a different wrap.

## Check access and select a scope

1. Check for the Atlassian MCP tools and call `getAccessibleAtlassianResources`. If the connector is missing, guide the user to connect Atlassian MCP in their client and complete Atlassian sign-in. If authentication expired, reconnect the account. If the site list is empty or access is denied, check the selected account, site grants and organization policy. Identify the failed step and retry that read after correction. [Atlassian connection guidance](https://support.atlassian.com/atlassian-ai-gateway/docs/use-atlassian-mcp-server/)
2. Enumerate Jira sites by name, URL and cloud ID. Discover the connector's Bitbucket workspace-list operation and follow all pages. When unavailable, use an authorized Bitbucket Cloud connection to list accessible workspaces via `GET /2.0/user/workspaces`, following each next link. Capture name, slug and UUID. If Bitbucket is inaccessible, explain which connection or read permission is missing and resume when available. Jira access alone establishes only the Jira half of the scope. [Bitbucket workspace API](https://developer.atlassian.com/cloud/bitbucket/rest/api-group-workspaces/)
3. Use integration or repository link evidence where available to present corresponding site/workspace pairs. A similar name is insufficient evidence of pairing. If the relationship is unknown, show both inventories and let the user identify the pair. If multiple pairs qualify, ask the user to choose one. With a single verified pair, proceed and state the selection. Check Jira read access on the selected site and Bitbucket read access on the selected workspace. Persist exactly one of each.

## Confirm the contributor

Ask for a display name and any optional alternate author spellings. Use only supplied names. Resolve the contributor's Jira account ID within the selected site and Bitbucket UUID within the selected workspace. For a self-report, authenticated account endpoints can supply these if they identify the intended person. For an ambiguous match, show the matching accounts for confirmation.

Scan author records from repositories belonging to the chosen workspace. Check clone origins against that inventory. In a clone with several workspaces' remotes use a dedicated single-workspace clone or scoped API history. With local Git histories, run:

```sh
python scripts/setup_profile.py discover --name 'Avery Chen' --name 'A. Chen' --repo /path/to/selected-repo
```

Repeat --repo for additional repositories. A single --name suffices. For repositories without a clone, page through authorized Bitbucket commit history and apply the same literal, case-insensitive full-name match to the raw Git author name. Collect original author emails, deduplicate case-insensitively and combine results across repositories. Identify inaccessible repositories so the user knows what was searched.

If there are several emails, show all of them and ask which to include or exclude before saving. For a single match, state the email selected. For zero matches, show the names searched and allow the user to correct them, add a spelling or explicitly continue with empty code attribution. Never infer an email from a display name. Preserve explicitly excluded emails through subsequent edits unless the user changes that decision.

## Save the choices

Supply a JSON object in this format on standard input to `python scripts/setup_profile.py save RUN_DIR`. Use `--replace` for an explicitly requested edit. The helper validates the identity, writes atomically with private file permissions and rejects accidental overwrites.

```json
{
  "version": 1,
  "site": {"id": "cloud-id", "name": "Studio", "url": "https://studio.atlassian.net"},
  "workspace": {"id": "{workspace-uuid}", "name": "Studio Engineering", "slug": "studio-eng"},
  "person": {
    "display": "Avery Chen", "aliases": ["A. Chen"],
    "jira": "jira-account-id", "bitbucket": "{user-uuid}",
    "emails": ["avery@example.org"], "excluded_emails": ["avery@old.example.org"]
  }
}
```

For collection, constrain all reads to the selected scope. Copy display, jira, bitbucket and included emails from person into the renderer snapshot. Store credentials in the connection's credential manager.
