"""Mirror documents from outside folders (e.g. a code repo) into ``sources/``.

``sources.toml`` in the store lists each source::

    [[source]]
    name = "my-repo"
    path = "~/code/my-repo"
    include = ["README.md", "notes/*.md"]
    exclude = ["notes/figures/*"]
    url = "https://github.com/me/my-repo/blob/main"   # optional, for OKF `sources`

Mirrored files are read-only copies: agents read them, and only the ``sync``
identity writes ``sources/`` (grant it in ``access.toml``). Edit the original
instead. Each mirrored markdown file gets OKF frontmatter (``type: Reference``
a ``sources`` entry naming the original, and ``generated``) unless the original sets its own.
"""

from __future__ import annotations

import fnmatch
import os
import subprocess
import sys
import tomllib
import urllib.parse
from dataclasses import dataclass, field
from pathlib import Path

from . import okf
from .store import SOURCES_FILE, Store, StoreError, credential_shape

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
            if found := credential_shape(text):
                result.skipped.append(f"{name}/{rel}: looks like it holds a credential ({found})")
                continue
            keep.add(dest)
            target = store.root / dest
            old = target.read_text(errors="replace") if target.is_file() else ""
            if okf.is_concept(dest):
                # Without a url, words and not a path: OKF would look for a path inside the store.
                origin = (f"{src['url'].rstrip('/')}/{urllib.parse.quote(rel)}" if src.get("url")
                          else f"{rel} in {src['path'].rstrip('/')}")
                text = _as_reference(text, old, origin, store.actor())
            if not target.is_file() or old != text:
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


def _as_reference(text: str, old: str, origin: str, actor: str) -> str:
    """Return ``text`` with OKF frontmatter, reusing ``old`` unchanged when only ``generated`` would differ."""
    try:
        meta, body = okf.split(text)
    except ValueError:
        meta, body = {}, text
    meta = {"type": meta.pop("type", "Reference"), **meta}
    meta.setdefault("sources", [{"id": "origin", "resource": origin}])
    if meta.get("generated"):  # the original says who wrote it, and when
        return okf.join(meta, body)
    meta.pop("generated", None)
    try:
        old_meta, old_body = okf.split(old)
        old_meta.pop("generated", None)
        if old_meta == meta and old_body == body:
            return old
    except ValueError:
        pass
    return okf.join({**meta, "generated": {"by": actor, "at": okf.now()}}, body)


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


def _remote(store: Store, args: list[str], timeout: int = 120) -> None:
    """Run a git command that talks to the remote, saying so first, and never wait for a login.

    Scheduled runs have no one to type a password: git must fail at once, not hang.
    """
    print(f"context-store: git {args[0]} ...", file=sys.stderr, flush=True)
    env = {**os.environ, "GIT_TERMINAL_PROMPT": "0", "GCM_INTERACTIVE": "never"}
    try:
        r = subprocess.run(["git", "-C", str(store.root), *args], capture_output=True, text=True,
                           env=env, timeout=timeout)
    except subprocess.TimeoutExpired:
        raise StoreError(f"git {args[0]} gave no answer in {timeout}s; is it waiting for a login "
                         "(a keychain prompt, a credential helper)?") from None
    if r.returncode:
        raise StoreError(f"git {args[0]} failed: {r.stderr.strip()[:300]}")


def push(root: Path) -> str:
    """Merge the remote's new commits into the store, then push the store's own.

    A merge (never a rebase) keeps every agent commit as written. If the merge would
    conflict, it is undone and nothing is pushed, so the store stays as it was.
    """
    store = Store(root, SYNC_IDENTITY)
    who = ["-c", f"user.name={SYNC_IDENTITY}", "-c", f"user.email={SYNC_IDENTITY}@context-store.local"]
    with store._lock():
        _remote(store, ["fetch", "-q"])
        print("context-store: merging the remote's changes", file=sys.stderr, flush=True)
        try:
            store._git([*who, "merge", "-q", "--no-edit", "@{upstream}"])
        except StoreError as e:
            clash = store._git(["diff", "--name-only", "--diff-filter=U"]).split()
            if clash or (store.root / ".git" / "MERGE_HEAD").exists():
                store._git(["merge", "--abort"])
            what = ", ".join(clash) if clash else str(e)
            raise StoreError(f"could not merge the remote's changes ({what}); nothing pushed") from None
        ahead = store._git(["rev-list", "--count", "@{upstream}..HEAD"])
        if ahead != "0":
            _remote(store, ["push", "-q"])
        return f"pushed {ahead} commit(s)" if ahead != "0" else "up to date"
