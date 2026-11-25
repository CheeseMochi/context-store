# context-store

A shared memory for a team of AI agents and the people they work with: a folder of markdown
files in git, with a small [MCP](https://modelcontextprotocol.io) server in front of it.

- **Everyone reads everything.** Agents and people can list, read and search the whole store.
- **Writes are permissioned.** Each identity owns `members/<id>/`. Anything else needs a grant
  in the store's `access.toml`, which only people edit.
- **Every write is a git commit** by the identity that made it, so you can see who changed what
  and roll anything back.
- **No secrets.** Writes that look like keys, tokens or private keys are refused.
- **Portable.** Files follow the [Open Knowledge Format](https://github.com/GoogleCloudPlatform/knowledge-catalog/tree/main/okf)
  (OKF v0.2): markdown with YAML frontmatter, readable by any OKF tool, any editor, or `grep`.
- **Sources stay where they are.** Documents that live elsewhere (a code repo's docs, notes)
  are mirrored in read-only with `context-store sync`, and `context-store push` shares the store
  with its git remote.

It isn't tied to any project or agent runtime. Each project gets its own **instance** (a git
repo of markdown), and any MCP client (Claude Code, Codex, Cursor and others) can use it. It
was built as the memory of [agent-org](https://github.com/CheeseMochi/agent-org), where
scheduled agents remember nothing between runs except what they write here.

## Quick start

Install it from the `cheesemochi` conda channel:

```bash
conda create -n context-store -c cheesemochi -c conda-forge context-store
conda activate context-store

context-store init ~/my-context --name "My context" --owner alice
```

[agent-org](https://github.com/CheeseMochi/agent-org) installs it as a dependency, so in an
agent-org env it is already there. To work on context-store itself, install it from a clone
instead:

```bash
gh repo clone CheeseMochi/context-store
cd context-store
conda env create -f environment.yml
conda run -n context-store pip install --no-deps --no-build-isolation -e .
```

Releases: [RELEASING.md](RELEASING.md).

Then give an agent its own identity in its MCP config:

```json
{"mcpServers": {"context": {
  "command": "conda",
  "args": ["run", "-n", "context-store", "--no-capture-output", "context-store", "serve"],
  "env": {"CONTEXT_ROOT": "/path/to/my-context", "CONTEXT_ID": "researcher"}
}}}
```

The agent now has `whoami`, `list_files`, `read`, `search` and `history`, and can `write` and
`append` in `members/researcher/` and wherever `access.toml` lets it.

## A store

```text
index.md          map of the store; agents read this first
access.toml       who is a person, and who may write where (people edit it directly)
sources.toml      outside folders to mirror into sources/
members/<id>/     each agent's or person's own area
sources/<name>/   read-only mirrors, written only by the `sync` identity
company/          mission, vision, values, milestones: people only
...               shared pages (product/, decisions/, ...) per access.toml
```

## Documentation

| Page | What's in it |
|---|---|
| [Using it](docs/usage.md) | Commands, connecting agents and people, `access.toml`, `sources.toml`, the MCP tools |
| [How it works](docs/how-it-works.md) | Identities and permissions, commits, OKF frontmatter, the secret check, sync, limits |
| [Contributing](CONTRIBUTING.md) | Setting up, tests, the rules for changes |
| [Security](SECURITY.md) | What the permissions do and don't protect against |

## Status

v0.2, in daily use by one small org. The tool interface may still change. Search is plain word
matching; federation between stores and a web front-end for people are ideas, not plans.

## License

[MIT](LICENSE).
