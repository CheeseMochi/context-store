"""Command line: ``context-store init|sync|push|check|serve``."""

from __future__ import annotations

import argparse
import subprocess
import sys
from pathlib import Path

from . import okf
from .store import ACCESS_FILE, SOURCES_FILE, Store, StoreError

INDEX = """\
---
okf_version: "{okf_version}"
---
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


def init(root: Path, name: str, owner: str) -> None:
    """Create a new, empty store instance at ``root``."""
    root = root.expanduser()
    if (root / ".git").exists():
        raise StoreError(f"{root} already holds a git repository")
    root.mkdir(parents=True, exist_ok=True)
    (root / "index.md").write_text(INDEX.format(name=name, okf_version=okf.OKF_VERSION))
    (root / ACCESS_FILE).write_text(ACCESS.format(owner=owner))
    (root / SOURCES_FILE).write_text(SOURCES)
    (root / "members" / owner).mkdir(parents=True, exist_ok=True)
    readme = okf.stamp(f"# {owner}\n\nPersonal notes and context.\n", f"human:{owner}")
    (root / "members" / owner / "README.md").write_text(readme)
    subprocess.run(["git", "init", "-q", "-b", "main", str(root)], check=True)
    Store(root, owner).commit(["."], f"Create store: {name}")


def main(argv: list[str] | None = None) -> None:
    """Entry point for the ``context-store`` command."""
    p = argparse.ArgumentParser(prog="context-store", description="Plain-markdown knowledge store for agents and people.")
    sub = p.add_subparsers(dest="cmd", required=True)
    pi = sub.add_parser("init", help="create a new store")
    pi.add_argument("root", type=Path)
    pi.add_argument("--name", required=True, help="display name, e.g. 'Acme context'")
    pi.add_argument("--owner", required=True, help="your identity, e.g. 'alice'")
    ps = sub.add_parser("sync", help="mirror the folders listed in sources.toml")
    ps.add_argument("root", type=Path)
    pp = sub.add_parser("push", help="merge the remote's changes, then push the store's commits")
    pp.add_argument("root", type=Path)
    pc = sub.add_parser("check", help="report files that don't follow the Open Knowledge Format")
    pc.add_argument("root", type=Path)
    sub.add_parser("serve", help="run the MCP server (needs CONTEXT_ROOT and CONTEXT_ID)")
    args = p.parse_args(argv)
    try:
        if args.cmd == "init":
            init(args.root, args.name, args.owner)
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
            problems = okf.check(args.root.expanduser())
            print("\n".join(problems) or f"conforms to OKF v{okf.OKF_VERSION}")
            if problems:
                raise SystemExit(1)
        else:
            from .server import main as serve

            serve()
    except StoreError as e:
        raise SystemExit(f"context-store: {e}")
