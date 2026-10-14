# context-store

A plain-markdown knowledge store that agents and people share. It isn't tied to one project: each project gets its own **instance**, a git repository of markdown files, and agents reach it through a small MCP server.

- **Everyone reads everything.** Agents and people can list, read and search the whole store.
- **Writes are permissioned.** Each identity owns `members/<id>/`. Anything else needs a grant in the instance's `access.toml`. The interface refuses to edit `access.toml` itself; only people change grants.
- **Every write is a git commit** authored by the identity that made it, so `history` shows who changed what, and anything can be rolled back.
- **No secrets.** Writes that look like keys, tokens or private keys are refused.
- **Sources stay where they are.** `sources.toml` lists outside folders (for example a code repo's docs). `context-store sync` mirrors them read-only into `sources/<name>/`.

## Instance layout

```
INDEX.md          map of the store; agents read this first
access.toml       write grants (glob = [identities]); people edit it directly
sources.toml      folders to mirror into sources/
members/<id>/     each agent's or person's own area
sources/<name>/   read-only mirrors, written only by the `sync` identity
...               shared pages (company/, decisions/, ...) per access.toml
```

`access.toml` example:

```toml
[write]
"sources/*" = ["sync"]
"company/*" = ["alice"]
"decisions/*" = ["alice", "architect"]
"shared/*" = ["*"]
```

## Use

Everything runs in a conda env (conda-forge), defined in `environment.yml`:

```bash
conda env create -f environment.yml
conda run -n context-store pip install --no-deps --no-build-isolation -e .
conda activate context-store
context-store init ~/my-context --name "My context" --owner alice
context-store sync ~/my-context            # after filling sources.toml
```

MCP server config, one per agent, with the agent's own identity:

```json
{"mcpServers": {"context": {
  "command": "conda", "args": ["run", "-n", "context-store", "--no-capture-output", "context-store", "serve"],
  "env": {"CONTEXT_ROOT": "/path/to/my-context", "CONTEXT_ID": "report"}
}}}
```

Tools: `whoami`, `list_files`, `read`, `search`, `history` (read-only) and `write`, `append`.

People can edit the files directly in any editor, or open Claude Code (or another harness) with the MCP configured as themselves (`CONTEXT_ID=alice`) and ask questions.

## Limits of v0.1

- The identity comes from the MCP server's environment, which the harness sets. It stops agents from overwriting each other by mistake or through a bad prompt. It doesn't stop someone with shell access to the store folder from editing files; git history still shows the change.
- Search is plain word matching. Add an index (for example qmd) once the store is big enough that agents miss things.
- Later, maybe: federation (instances searching each other) and a web front-end for people.

## Develop

```bash
conda run -n context-store pytest
```
