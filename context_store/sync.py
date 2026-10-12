"""Mirror documents from outside folders (e.g. a code repo) into ``sources/``.

``sources.toml`` in the store lists each source::

    [[source]]
    name = "piqt-repo"
    path = "~/Developer/piqt"
    include = ["README.md", "notes/*.md"]
    exclude = ["notes/figures/*"]

Mirrored files are read-only copies: agents read them, and only the ``sync``
identity writes ``sources/`` (grant it in ``access.toml``). Edit the original
instead.
"""

from __future__ import annotations

import fnmatch
import tomllib
from dataclasses import dataclass, field
from pathlib import Path

from .store import SOURCES_FILE, Store, StoreError, find_secret

SYNC_IDENTITY = "sync"


@dataclass
class SyncResult:
    """What one sync run changed."""

    commit: str = ""
    copied: int = 0
    removed: int = 0
    skipped: list[str] = field(default_factory=list)


def sync(root: Path) -> SyncResult:
    """Mirror every source in ``sources.toml`` into ``sources/<name>/`` as one commit."""
    store = Store(root, SYNC_IDENTITY)
    config = store.root / SOURCES_FILE
    if not config.exists():
        raise StoreError(f"no {SOURCES_FILE} in {store.root}")
    result, touched = SyncResult(), []
    for src in tomllib.loads(config.read_text()).get("source", []):
        name, base = src["name"], Path(src["path"]).expanduser()
        if not base.is_dir():
            result.skipped.append(f"{name}: folder not found ({base})")
            continue
        wanted = _matching(base, src.get("include", ["**/*.md"]), src.get("exclude", []))
        dest_root = f"sources/{name}"
        keep = set()
        for rel in wanted:
            dest = f"{dest_root}/{rel}"
            text = (base / rel).read_text(errors="replace")
            if not store.can_write(dest):
                raise StoreError(f"`sync` may not write {dest}; grant it \"sources/*\" in access.toml")
            if found := find_secret(text):
                result.skipped.append(f"{name}/{rel}: looks like it holds a credential ({found})")
                continue
            keep.add(dest)
            target = store.root / dest
            if not target.is_file() or target.read_text(errors="replace") != text:
                target.parent.mkdir(parents=True, exist_ok=True)
                target.write_text(text)
                result.copied += 1
                touched.append(dest)
        mirrored = store.root / dest_root
        for old in mirrored.rglob("*") if mirrored.exists() else []:
            rel = old.relative_to(store.root).as_posix()
            if old.is_file() and rel not in keep:
                old.unlink()
                result.removed += 1
                touched.append(rel)
    if touched:
        result.commit = store.commit(sorted(set(touched)), "sync: mirror sources")
    return result


def _matching(base: Path, include: list[str], exclude: list[str]) -> list[str]:
    """Return markdown/text files under ``base`` matching include but not exclude globs."""
    out = []
    for f in base.rglob("*"):
        rel = f.relative_to(base).as_posix()
        if not f.is_file() or any(p.startswith(".") for p in rel.split("/")):
            continue
        if f.suffix not in {".md", ".txt"}:
            continue
        if any(fnmatch.fnmatchcase(rel, g) for g in include) and not any(fnmatch.fnmatchcase(rel, g) for g in exclude):
            out.append(rel)
    return sorted(out)
