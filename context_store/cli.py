"""Command line: ``context-store init|sync|serve``."""

from __future__ import annotations

import argparse
import subprocess
import sys
from datetime import datetime, timezone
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
- Shared pages (for example `company/`, `product/`, `decisions/`): writers are listed in `access.toml`.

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


def upgrade(root: Path, owner: str) -> list[str]:
    """Bring a pre-OKF store in line with OKF; return what changed."""
    import tomllib

    from .sync import _as_reference

    store = Store(root, owner)
    root, done, touched = store.root, [], []
    old_index = root / "INDEX.md"
    if old_index.exists():
        meta, body = okf.split(old_index.read_text())
        old_index.unlink()
        (root / "index.md").write_text(okf.join({"okf_version": okf.OKF_VERSION, **meta}, body))
        touched += ["INDEX.md", "index.md"]
        done.append("renamed INDEX.md to index.md")
    access = (root / ACCESS_FILE).read_text() if (root / ACCESS_FILE).exists() else "[write]\n"
    new_access = access.replace('"INDEX.md"', '"index.md"')
    if "people" not in tomllib.loads(new_access):
        new_access = f'# Identities that are people (recorded as human:<id> in OKF metadata).\npeople = ["{owner}"]\n\n' + new_access
    if new_access != access:
        (root / ACCESS_FILE).write_text(new_access)
        touched.append(ACCESS_FILE)
        done.append(f"updated {ACCESS_FILE}")
    origins = {}
    if (root / SOURCES_FILE).exists():
        for src in tomllib.loads((root / SOURCES_FILE).read_text()).get("source", []):
            origins[src["name"]] = (src.get("url") or src["path"]).rstrip("/")
    people, stamped = tomllib.loads(new_access).get("people", []), 0
    for f in sorted(root.rglob("*.md")):
        rel = f.relative_to(root).as_posix()
        if rel.startswith(".") or not okf.is_concept(rel):
            continue
        text = f.read_text(errors="replace")
        try:
            if okf.split(text)[0].get("type"):
                continue
        except ValueError:
            done.append(f"skipped {rel}: unparseable frontmatter")
            continue
        parts = rel.split("/")
        if parts[0] == "sources" and len(parts) > 2 and parts[1] in origins:
            new = _as_reference(text, "", f"{origins[parts[1]]}/{'/'.join(parts[2:])}", "process:sync")
        else:
            last = store._git(["log", "-1", "--format=%an|%aI", "--", rel])
            author, _, at = last.partition("|") if last else (owner, "", "")
            at = datetime.fromisoformat(at).astimezone(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ") if at else ""
            new = okf.stamp(text, f"human:{author}" if author in people else author, at=at)
        f.write_text(new)
        touched.append(rel)
        stamped += 1
    if stamped:
        done.append(f"added OKF frontmatter to {stamped} files")
    if touched:
        store.commit(sorted(set(touched)), f"Adopt Open Knowledge Format v{okf.OKF_VERSION}")
    return done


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
    pc = sub.add_parser("check", help="report files that don't follow the Open Knowledge Format")
    pc.add_argument("root", type=Path)
    pu = sub.add_parser("upgrade", help="convert a pre-OKF store (rename INDEX.md, add frontmatter) in one commit")
    pu.add_argument("root", type=Path)
    pu.add_argument("--as", dest="owner", required=True, help="your identity, e.g. 'alice'")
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
        elif args.cmd == "check":
            problems = okf.check(args.root.expanduser())
            print("\n".join(problems) or f"conforms to OKF v{okf.OKF_VERSION}")
            if problems:
                raise SystemExit(1)
        elif args.cmd == "upgrade":
            print("\n".join(upgrade(args.root, args.owner)) or "already up to date")
        else:
            from .server import main as serve

            serve()
    except StoreError as e:
        raise SystemExit(f"context-store: {e}")
