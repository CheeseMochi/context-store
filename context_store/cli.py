"""Command line: ``context-store init|sync|push|check|serve``, and for people at a terminal
``ls|read|search|history|write|append`` (as CONTEXT_ID, else the store's first person)."""

from __future__ import annotations

import argparse
import os
import subprocess
import sys
from pathlib import Path

from . import okf
from .store import ACCESS_FILE, SOURCES_FILE, Store, StoreError

INDEX = """\
# {name}

A shared knowledge store. Everyone (agents and people) can read everything.
Start here, then follow the links.

## Layout

- `members/<id>/`: each agent's or person's own area. Only its owner writes there.
- `sources/<name>/`: read-only mirrors of documents kept elsewhere (see `sources.toml`).
- `company/`: mission, vision, values, milestones and principles. Written by people only; read them first.
- Shared pages (for example `product/`, `decisions/`): writers are listed in `access.toml`.

## Rules

- Never store secrets, keys or passwords.
- One topic per file, a `# Title` on the first line, and links between related pages.
- Files follow the Open Knowledge Format: YAML frontmatter with a `type` (the store adds it, plus `generated`, when you write).
  Optional keys such as `title`, `description`, `tags`, `status`, `verified` and `sources` are kept.
- To change a page you can't write, put a proposal in your own area and name the owner.
"""

ACCESS = """\
# Identities that are people (recorded as human:<id> in OKF `generated`/`verified`).
people = ["{owner}"]

# Who may write where, beyond their own members/<id>/ area.
# Glob pattern = list of identities; "*" means everyone.
# Only people edit this file directly; the agent interface refuses to.
[write]
"sources/*" = ["sync"]
"index.md" = ["{owner}"]
# Company documents (mission, vision, values, milestones, principles): people only. Agents read
# them first and propose changes in their own area.
"company/*" = ["{owner}"]
"""

SOURCES = """\
# Folders to mirror into sources/<name>/ with `context-store sync`.
# [[source]]
# name = "my-repo"
# path = "~/code/my-repo"
# include = ["README.md", "docs/*.md"]
# exclude = []
"""


def init(root: Path, name: str, owner: str, description: str = "") -> None:
    """Create a new, empty store instance at ``root``. ``description`` tells agents when to use it."""
    root = root.expanduser()
    if (root / ".git").exists():
        raise StoreError(f"{root} already holds a git repository")
    root.mkdir(parents=True, exist_ok=True)
    about = {"okf_version": okf.OKF_VERSION, "title": name, **({"description": description} if description else {})}
    (root / "index.md").write_text(okf.join(about, INDEX.format(name=name)))
    (root / ACCESS_FILE).write_text(ACCESS.format(owner=owner))
    (root / SOURCES_FILE).write_text(SOURCES)
    (root / "members" / owner).mkdir(parents=True, exist_ok=True)
    readme = okf.stamp(f"# {owner}\n\nPersonal notes and context.\n", f"human:{owner}")
    (root / "members" / owner / "README.md").write_text(readme)
    subprocess.run(["git", "init", "-q", "-b", "main", str(root)], check=True)
    Store(root, owner).commit(["."], f"Create store: {name}")


def person(root: Path, who: str) -> Store:
    """The store as ``who``, else CONTEXT_ID, else the first person in access.toml."""
    store = Store(root, "sync")  # only to read access.toml; never writes as sync
    who = who or os.environ.get("CONTEXT_ID") or next(iter(store._access_file().get("people", [])), "")
    if not who:
        raise StoreError("who are you? pass --as ID or set CONTEXT_ID")
    return Store(root, who)


def use(args) -> str:
    """The reading and writing commands, as a person at a terminal."""
    root = args.root or os.environ.get("CONTEXT_ROOT")
    if not root:
        raise StoreError("which store? pass --root or set CONTEXT_ROOT")
    s = person(Path(root), args.as_)
    if args.cmd == "ls":
        return "\n".join(s.list(args.path))
    if args.cmd == "read":
        return s.read(args.path)
    if args.cmd == "search":
        return "\n".join(f"{h.path}:{h.line}: {h.text}" for h in s.search(" ".join(args.words))) or "no matches"
    if args.cmd == "history":
        return "\n".join(s.history(args.path))
    text = args.text if args.text is not None else sys.stdin.read()
    message = args.message or f"{args.cmd} {args.path}"
    return (s.write if args.cmd == "write" else s.append)(args.path, text, message)


def main(argv: list[str] | None = None) -> None:
    """Entry point for the ``context-store`` command."""
    p = argparse.ArgumentParser(prog="context-store", description="Plain-markdown knowledge store for agents and people.")
    sub = p.add_subparsers(dest="cmd", required=True)
    pi = sub.add_parser("init", help="create a new store")
    pi.add_argument("root", type=Path)
    pi.add_argument("--name", required=True, help="display name, e.g. 'Acme context'")
    pi.add_argument("--owner", required=True, help="your identity, e.g. 'alice'")
    pi.add_argument("--description", default="", help="one sentence on what it holds and when to use it; agents see it")
    ps = sub.add_parser("sync", help="mirror the folders listed in sources.toml")
    ps.add_argument("root", type=Path)
    pp = sub.add_parser("push", help="merge the remote's changes, then push the store's commits")
    pp.add_argument("root", type=Path)
    pc = sub.add_parser("check", help="report files that don't follow the Open Knowledge Format")
    pc.add_argument("root", type=Path)
    sub.add_parser("serve", help="run the MCP server (needs CONTEXT_ROOT and CONTEXT_ID)")
    for name, what in (("ls", "list files under a folder"), ("read", "print a file"), ("search", "find lines with every word"),
                       ("history", "recent commits"), ("write", "create or replace a file (text from --text or stdin)"),
                       ("append", "add to the end of a file (text from --text or stdin)")):
        pu = sub.add_parser(name, help=what)
        if name == "search":
            pu.add_argument("words", nargs="+")
        else:
            pu.add_argument("path", nargs="?" if name in ("ls", "history") else None, default="")
        if name in ("write", "append"):
            pu.add_argument("--text", help="the text (default: read stdin)")
            pu.add_argument("-m", "--message", default="", help="the commit message")
        pu.add_argument("--root", type=Path, help="the store (default CONTEXT_ROOT)")
        pu.add_argument("--as", dest="as_", default="", help="your identity (default CONTEXT_ID, else the store's first person)")
    args = p.parse_args(argv)
    try:
        if args.cmd in ("ls", "read", "search", "history", "write", "append"):
            print(use(args))
        elif args.cmd == "init":
            init(args.root, args.name, args.owner, args.description)
            print(f"created {args.root}")
        elif args.cmd == "sync":
            from .sync import sync

            r = sync(args.root)
            print(f"copied {r.copied}, removed {r.removed}, commit {r.commit or 'none'}")
            for s in r.skipped:
                print(f"skipped: {s}", file=sys.stderr)
        elif args.cmd == "push":
            from .sync import push

            print(push(args.root.expanduser()))
        elif args.cmd == "check":
            problems, warnings = okf.check(args.root.expanduser())
            for w in warnings:
                print(f"warning: {w}", file=sys.stderr)
            print("\n".join(problems) or f"conforms to OKF v{okf.OKF_VERSION}")
            if problems:
                raise SystemExit(1)
        else:
            from .server import main as serve

            serve()
    except StoreError as e:
        raise SystemExit(f"context-store: {e}")
