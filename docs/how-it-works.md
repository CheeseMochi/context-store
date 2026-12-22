# How it works

context-store is about 800 lines of Python in five modules (budget: 1,000, checked by the tests):

| Module | Job |
|---|---|
| `store.py` | Reads and writes one store as one identity: paths, permissions, the secret check, git commits, search, history. |
| `okf.py` | Open Knowledge Format frontmatter: parsing, stamping on write, `check`. |
| `sync.py` | Mirrors outside folders into `sources/`, and `push` shares the store with its remote. |
| `server.py` | The MCP server: seven tools over a `Store`. |
| `cli.py` | `init`, `sync`, `push`, `check`, `serve`. |

## Identities

Every request acts as one identity, from the MCP server's `CONTEXT_ID`. The store doesn't
authenticate it: whoever starts the server chooses it. In practice the harness that runs an
agent sets it, so each agent always writes as itself. Identities are lowercase names
(`[a-z0-9][a-z0-9_-]{0,63}`).

In OKF metadata an identity is recorded as an actor:

- `human:<id>` for identities listed in `access.toml`'s `people`;
- `process:sync` for the `sync` identity;
- `agent:<id>`, or `<id>/<CONTEXT_VERSION>` when that is set, for everyone else (agents).

## Permissions

Reading is open: any identity can list, read, search and see the history of any file except
hidden ones (`.git` and other dot-paths are never reachable).

Writing is checked on every call. An identity may write a path when all of these hold:

1. the path is inside the store (no `..`, no hidden parts, no escaping through symlinks);
2. it isn't `access.toml` or `sources.toml`, which no identity can write through the store;
3. it ends in `.md`, `.csv` or `.json`, and the content is at most 512 KB;
4. it matches `members/<identity>/*`, or a pattern `access.toml` grants to the identity or to
   `"*"` (patterns use shell-style globs over the whole path, and `*` crosses folders);
5. the content doesn't look like a credential (below).

A refusal says which paths the identity may write and suggests writing a proposal in its own
area instead. That's the intended way for an agent to ask for a change to a page it doesn't
own: write the proposal, name the owner, and let a person decide.

## Commits

Every write and append is one git commit, made with the identity as author
(`<id> <<id>@context-store.local>`) and the caller's message. A file lock in `.git/` keeps two
agents writing at once from interleaving. Writes stay on this machine until you run
[`push`](#push).

So `history` (or `git log`) shows who changed what, when and why, and any change can be
reverted with git. People editing files directly commit as themselves.

## Open Knowledge Format

A store is an [OKF v0.3](https://github.com/open-knowledge-format/open-knowledge-format/blob/main/SPEC.md)
bundle: every page (a markdown file other than `index.md` and `log.md`) starts with a YAML
frontmatter block that has a `type`. Agents don't need to know this. On every write of a
markdown file the store:

- keeps the frontmatter the caller wrote, and any keys of the file being replaced that the new
  content doesn't set, with numbers, booleans and dates exactly as written;
- sets `type` to `Note` if nothing set it;
- sets `generated: {by: <actor>, at: <UTC time>}`;
- puts `type` first, as the spec's examples do;
- refuses a new `verified` entry by a person (`human:<id>`) unless that person is writing.

The root `index.md` describes the store (`okf_version`, `title`, `description`, `license`), and a
rewrite keeps those keys; other `index.md` and `log.md` files carry no frontmatter.
`context-store check` reports anything that doesn't conform, and warns about files without a
`type`, which OKF tools skip. `verified` entries older than `generated.at` no longer count, so a
rewrite puts a page back to unverified. And `read` of `INDEX.md`
falls back to `index.md` for prompts written before the store adopted OKF.

## The secret check

Writes, their commit messages and mirrored files are scanned for the shapes of common credentials: private key
blocks, AWS access keys, GitHub, OpenAI-style, Slack, Todoist and Google API tokens, a JSON
`private_key` field, and `api_key`/`secret`/`password`/`token` followed by a long value. A
match refuses the write. Prose about tokens is fine; only things shaped like one are refused.
It's a seatbelt against an agent pasting what it shouldn't, not a guarantee.

## Search

`search` walks every file under the given folder and returns the lines that contain all the
query's words, case-insensitive, plus files whose path or title matches. It's deliberately
simple: no index to build or go stale. When a store grows big enough that agents miss things,
an index (for example [qmd](https://github.com/tobi/qmd)) is the next step.

## Sync

`sync` reads `sources.toml` and, for each source, copies the matching files into
`sources/<name>/` as the `sync` identity, removing mirrors whose originals are gone, all in one
commit. Mirrored markdown gets `type: Reference` and a `sources` entry pointing at the original
(its `url` when the source gives one). An original that has its own `generated` keeps it. A file that only differs in its `generated` time isn't
rewritten, so a sync with no real change makes no commit.

## Push

Writes only commit locally. `push` shares them: it fetches the store's upstream, merges it
(never rebases, so every agent commit stays as written), and pushes. Run it on a schedule so
people's edits made elsewhere (e.g. on GitHub) come in and the agents' go out. If the merge
would conflict, or local uncommitted edits are in the way, it is undone, nothing is pushed,
and the command fails naming the files; resolve them by hand in the store's folder once.
Credentials are git's own (a credential helper, or a token in the remote URL).

## Limits

- **The identity is trusted.** It stops agents from overwriting each other by mistake or
  through a bad prompt. It doesn't stop anyone with shell access to the folder from editing
  files, though git history still shows the change.
- **One machine at a time.** The lock is local. Two machines writing the same store would need
  git merges.
- **Plain search.** Word matching, no ranking.
- **Ideas for later:** federation (stores searching each other) and a web front-end where people
  add and query context.
