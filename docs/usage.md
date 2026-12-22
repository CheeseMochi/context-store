# Using context-store

- [Install](#install)
- [Create a store](#create-a-store)
- [Connect an agent](#connect-an-agent)
- [Connect a person](#connect-a-person)
- [Several stores at once](#several-stores-at-once)
- [Grant writes: access.toml](#grant-writes-accesstoml)
- [Mirror outside documents: sources.toml](#mirror-outside-documents-sourcestoml)
- [The MCP tools](#the-mcp-tools)
- [Writing good pages](#writing-good-pages)
- [Commands](#commands)

## Install

context-store runs on macOS and Linux (it uses POSIX file locks). Install it from the
`cheesemochi` conda channel, which brings Python, git and the libraries it needs:

```bash
conda create -n context-store -c cheesemochi -c conda-forge context-store
```

Upgrade with `conda update -n context-store -c cheesemochi -c conda-forge context-store`. To
work on the code, install from a clone instead ([Contributing](../CONTRIBUTING.md)).

## Create a store

```bash
conda activate context-store
context-store init ~/my-context --name "Acme context" --owner alice \
  --description "What Acme is, sells and has decided. Use it for product and company questions."
```

This creates the folder as a git repo with a starting `index.md`, `access.toml` (with `alice`
as the one person, owning `index.md` and `company/`), an empty `sources.toml`, and
`members/alice/`, all in one commit by `alice`.

If you want a backup or a second machine, add a private git remote (`git push -u origin main`
once), then run `context-store push` on a schedule to merge what's there and push new commits.

Next, write what every agent should read first:

- **`index.md`:** a map of the store. Agents are told to start here.
- **`company/`:** mission, vision, values, this quarter's milestones, principles. Only people
  write here, so agents can trust it.

## Connect an agent

Each agent runs its own copy of the MCP server, with its own identity:

```json
{"mcpServers": {"context": {
  "command": "conda",
  "args": ["run", "-n", "context-store", "--no-capture-output", "context-store", "serve"],
  "env": {"CONTEXT_ROOT": "/path/to/my-context", "CONTEXT_ID": "researcher",
          "CONTEXT_VERSION": "sonnet"}
}}}
```

| Variable | Required | What it is |
|---|---|---|
| `CONTEXT_ROOT` | Yes | The store's folder. |
| `CONTEXT_ID` | Yes | Who is acting: lowercase letters, digits, `-` and `_`, up to 64 characters. |
| `CONTEXT_VERSION` | No | A version (for example the model), recorded in OKF metadata as `<id>/<version>`. Without it, an agent is recorded as `agent:<id>`. |
| `CONTEXT_NAME` | No | The store's name, which opens the server's instructions. Defaults to the title of the store's `index.md`. |

The server's instructions tell the agent how the store works. In your agent's own instructions,
say what to read first and what to write where: "Read `members/researcher/findings.md` before
you search; append one dated line per new finding."

With agent-org, name the server `context` in the
agent's `mcp.json` and allow `mcp__context` in its `settings.json`.

## Connect a person

People can work with the store three ways:

- **Edit the files directly** in any editor, and commit with git. Add the frontmatter yourself
  (`type: Note` is enough), or run `context-store check` to find what's missing.
- **Through an agent**, as themselves: open Claude Code (or another client) with the MCP server
  configured with `CONTEXT_ID=alice`, and ask questions or have it write in `members/alice/`.
- **From a terminal**: `context-store search`, `read`, `write` and `append` act as the first
  person in `access.toml` (or `--as`), with the same checks agents get (see [Commands](#commands)).
- **Read it on your git host.** It's markdown.

List people in `access.toml` (`people = [...]`) so their writes are recorded as `human:<id>`.

## Several stores at once

One install serves any number of stores. Give each store its own MCP server entry, with its own
name and `CONTEXT_ROOT`; clients prefix tools with the entry's name, so nothing collides. With
Claude Code:

```bash
claude mcp add --scope user --env CONTEXT_ROOT=$HOME/context/notes --env CONTEXT_ID=alice \
  notes-context -- conda run -n context-store --no-capture-output context-store serve
```

Each server opens its instructions with the store's name (the `index.md` title, or
`CONTEXT_NAME`) and the `description` in the frontmatter of `index.md`, so an agent with several
stores knows which one it is in and what it is for. Stores share
nothing: each has its own git repo, permissions and write lock. To keep one store out of
unrelated work, register it only where it's needed (in Claude Code, `--scope local` from that
project's folder).

## Grant writes: access.toml

Everyone can read everything, and each identity can write its own `members/<id>/`. Everything
else is granted here:

```toml
people = ["alice", "bob"]

[write]
"sources/*" = ["sync"]
"index.md" = ["alice"]
"company/*" = ["alice", "bob"]
"decisions/*" = ["alice", "architect"]
"shared/*" = ["*"]
```

- Keys are glob patterns matched against the whole path (`*` matches across folders, so
  `"company/*"` covers `company/q4/goals.md`). Values are identities; `"*"` is everyone.
- `access.toml` and `sources.toml` can't be written through the MCP server by anyone. Only
  people change grants, by editing the file.
- Grant `company/*` to people only. Agents that want a company page changed write a proposal in
  their own area and name the owner.
- Only `.md`, `.csv` and `.json` files are writable, up to 512 KB each.

## Mirror outside documents: sources.toml

Documents that already have a home (a code repo's README and notes, a design folder) stay
there. `sources.toml` lists them, and `context-store sync` copies them into `sources/<name>/`:

```toml
[[source]]
name = "app-repo"
path = "~/code/app"
include = ["README.md", "notes/*.md", "docs/*.md"]
exclude = ["notes/figures/*"]
url = "https://github.com/me/app/blob/main"   # optional: links each mirror to its original
```

```bash
context-store sync ~/my-context
```

- Only `.md` and `.txt` files are mirrored; hidden folders are skipped. Patterns are matched
  against the path inside the source, and `*` crosses folders (`docs/*.md` takes every
  markdown file under `docs/`). Without `include`, the default `**/*.md` takes markdown files
  in subfolders only; name top-level files explicitly.
- Files removed from the source, or no longer matched, are removed from the mirror.
- One sync is one commit, by the `sync` identity, which needs `"sources/*" = ["sync"]` in
  `access.toml` (`init` adds it).
- Each mirrored markdown file gets OKF frontmatter: `type: Reference` (unless the original sets
  its own `type`), a `sources` entry pointing at the original, by `url` when given, and
  `generated` (unless the original sets its own).
- A file that looks like it holds a credential is skipped and reported.
- Run sync on a schedule (cron, launchd, a Dagu DAG) to keep mirrors fresh. Change the
  originals, never the mirrors.

## The MCP tools

| Tool | Arguments | What it does |
|---|---|---|
| `whoami` | | Your identity and the patterns you may write. |
| `list_files` | `path` (folder, default the whole store) | Files under a folder, each with its title. |
| `read` | `path` | One file's text. `INDEX.md` falls back to `index.md`. |
| `search` | `query`, `path`, `limit` (30) | Lines containing every word of the query, case-insensitive; a file whose path or title matches counts as line 0. |
| `history` | `path`, `limit` (20) | Recent commits: id, who, date, message. |
| `write` | `path`, `content`, `message` | Create or replace a file you may write, as one commit. |
| `append` | `path`, `text`, `message` | Add to the end of a file (creating it), as one commit. Good for logs and journals. |

Refusals come back as an `Error: ...` message that says why, and for a permission problem,
which paths the caller may write.

## Writing good pages

What makes a store useful to agents is mostly how it is written:

- **One topic per file**, with a `# Title` on the first line and links to related pages.
- **Document each thing in one place** and link to it everywhere else.
- **Logs over rewrites** for things that accumulate (findings, decisions, lessons): `append` a
  dated line, so history reads in order and nothing is lost.
- **Hub pages that link.** `index.md` and `company/` should summarize and point to where the
  detail lives, often a mirror under `sources/`.
- **Frontmatter** is optional beyond what the store adds. Useful keys: `title`, `description`,
  `tags`, `status` (`draft`, `stable`, `deprecated`), `superseded_by`, `stale_after`, `sources`.
- **Retire, don't delete.** Keep the old page with `status: deprecated` and `superseded_by: /new/page.md`,
  so links to it still lead somewhere.
- **`verified` is a signature.** `verified: {by: "human:alice", at: "2026-06-25T09:00:00Z"}` says Alice
  checked the page, and only Alice can add it. It counts until the page next changes.

## Commands

| Command | What it does |
|---|---|
| `context-store init ROOT --name NAME --owner ID [--description TEXT]` | Create a new store. Fails if `ROOT` is already a git repo. |
| `context-store sync ROOT` | Mirror the sources in `sources.toml`; prints what was copied, removed and skipped. |
| `context-store push ROOT` | Merge the remote's new commits, then push the store's own. On a conflict it changes nothing and names the files. |
| `context-store check ROOT` | List files that don't follow OKF (unparseable frontmatter, frontmatter on `log.md` or a subfolder's `index.md`, an `INDEX.md`); exits 1 if any. Files without a `type` are only a warning. |
| `context-store serve` | Run the MCP server over stdio; needs `CONTEXT_ROOT` and `CONTEXT_ID`. |
| `context-store ls [PATH]` | List files (with titles) under a folder. |
| `context-store read PATH` | Print a file. |
| `context-store search WORDS...` | Lines holding every word, as `path:line: text`. |
| `context-store history [PATH]` | Recent commits: who, when, what. |
| `context-store write PATH [--text T] [-m MSG]` | Create or replace a file (text from stdin without `--text`), with the same permission and secret checks as agents. |
| `context-store append PATH [--text T] [-m MSG]` | Add to the end of a file. |

The last six act on `--root` (default `CONTEXT_ROOT`) as `--as` (default `CONTEXT_ID`, else the
first person in `access.toml`), so a person can use the store from a terminal.
