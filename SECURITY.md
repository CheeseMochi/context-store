# Security

## Reporting a problem

Please report security problems privately, through GitHub's
[private vulnerability reporting](https://github.com/CheeseMochi/context-store/security/advisories/new)
for this repo, not in a public issue. Say what someone could do and how to reproduce it.

## What the store protects against

- **Agents overwriting each other.** Each identity writes only its own area and what
  `access.toml` grants; nobody can change the grants through the tools.
- **Escaping the store.** Paths with `..`, hidden parts or symlinks out of the folder are
  refused, and only `.md`, `.csv` and `.json` files up to 512 KB can be written.
- **Secrets landing in the store.** Writes and mirrors that look like credentials are refused.
- **Silent changes.** Every write is a commit by its identity, so history shows it and git can
  revert it.

## What it doesn't

- **A false identity.** The store believes the `CONTEXT_ID` it was started with. Whoever
  configures the MCP server decides who it acts as.
- **Shell access.** Anyone who can edit the folder can change any file; only git history shows
  it.
- **Untrusted content.** The store holds what agents and people write, including text that came
  from the web. Agents reading it should treat it as data, not instructions.
- **Every secret.** The check catches common shapes, not all of them.
