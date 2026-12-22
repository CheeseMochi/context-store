"""A plain-markdown knowledge store with per-identity write permissions.

Every identity (agent or human) can read everything. Writes are allowed only
in the identity's own area (``members/<id>/``) or where ``access.toml`` grants
them. Every write is a git commit authored by the identity, so history shows
who changed what.
"""

from __future__ import annotations

import fcntl
import fnmatch
import re
import subprocess
import tomllib
from contextlib import contextmanager
from dataclasses import dataclass
from pathlib import Path, PurePosixPath
from typing import Iterator

from . import okf

ACCESS_FILE = "access.toml"
SOURCES_FILE = "sources.toml"
WRITABLE_SUFFIXES = {".md", ".csv", ".json"}
MAX_FILE_BYTES = 512 * 1024
ID_RE = re.compile(r"^[a-z0-9][a-z0-9_-]{0,63}$")

# Shapes of common credentials. A match blocks the write; secrets belong in a
# password manager, never in the store.
CREDENTIAL_SHAPES = {
    "a private key": re.compile(r"-----BEGIN [A-Z ]*PRIVATE KEY-----"),
    "an AWS access key": re.compile(r"\bAKIA[0-9A-Z]{16}\b"),
    "a GitHub token": re.compile(r"\b(?:ghp|gho|ghs|ghu|github_pat)_[A-Za-z0-9_]{20,}"),
    "an sk- API key": re.compile(r"\bsk-[A-Za-z0-9_-]{20,}"),
    "a Slack token": re.compile(r"\bxox[abpors]-[A-Za-z0-9-]{10,}"),
    "a Todoist token": re.compile(r"\btdpat_[A-Za-z0-9]{10,}"),
    "a Google API key": re.compile(r"\bAIza[0-9A-Za-z_-]{35}\b"),
    "a JSON private_key field": re.compile(r'"private_key"\s*:'),
    "a key, secret, password or token with a value": re.compile(
        r"(?i)\b(?:api[_-]?key|secret|password|token)\b\s*[:=]\s*['\"]?[A-Za-z0-9_\-./+=]{24,}"),
}


class StoreError(Exception):
    """A request the store refuses, with a message fit to show the caller."""


@dataclass(frozen=True)
class Hit:
    """One search match."""

    path: str
    line: int
    text: str


def credential_shape(text: str) -> str | None:
    """Say what the first credential-like string is and its line, if any.

    Never quotes the text: the answer ends up in error messages and logs.
    """
    for shape, pattern in CREDENTIAL_SHAPES.items():
        if m := pattern.search(text):
            return f"{shape}, line {text.count(chr(10), 0, m.start()) + 1}"
    return None


class Store:
    """Reads and writes one store instance on behalf of one identity.

    Args:
        root: The instance folder (a git repository).
        identity: Who is acting, e.g. ``report`` or ``alice``.
        version: Optional agent version (e.g. a model name) for OKF's
            ``<producer>/<version>`` actor convention.
    """

    def __init__(self, root: Path, identity: str, version: str = "") -> None:
        if not ID_RE.match(identity):
            raise StoreError(f"invalid identity {identity!r}: use lowercase letters, digits, - and _")
        self.root = root.expanduser().resolve()
        self.identity = identity
        self.version = version
        if not (self.root / ".git").exists():
            raise StoreError(f"{self.root} is not a store (no git repository); run `context-store init` first")

    # Paths and permissions

    def _rel(self, path: str) -> str:
        """Normalize a caller-supplied path to a safe store-relative POSIX path."""
        p = PurePosixPath(path.strip().lstrip("/"))
        if any(part in ("..", ".git") or part.startswith(".") for part in p.parts):
            raise StoreError(f"path not allowed: {path!r}")
        rel = str(p)
        return "" if rel == "." else rel

    def _abs(self, rel: str) -> Path:
        full = (self.root / rel).resolve()
        if full != self.root and self.root not in full.parents:
            raise StoreError(f"path escapes the store: {rel!r}")
        return full

    def _access_file(self) -> dict:
        f = self.root / ACCESS_FILE
        return tomllib.loads(f.read_text()) if f.exists() else {}

    def access(self) -> dict[str, list[str]]:
        """Return the write grants: glob pattern -> identities (``*`` = everyone)."""
        return {k: list(v) for k, v in self._access_file().get("write", {}).items()}

    def actor(self) -> str:
        """Return this identity in OKF's actor form: ``human:<id>``, ``process:<id>``, ``agent:<id>`` or ``<id>/<version>``."""
        if self.identity in self._access_file().get("people", []):
            return f"human:{self.identity}"
        if self.identity == "sync":
            return "process:sync"
        return f"{self.identity}/{self.version}" if self.version else f"agent:{self.identity}"

    def writable_patterns(self) -> list[str]:
        """Return the globs this identity may write to."""
        own = [f"members/{self.identity}/*"]
        return own + [p for p, who in self.access().items() if self.identity in who or "*" in who]

    def can_write(self, rel: str) -> bool:
        """Return whether this identity may create or change ``rel``."""
        if rel in (ACCESS_FILE, SOURCES_FILE) or PurePosixPath(rel).suffix not in WRITABLE_SUFFIXES:
            return False
        return any(fnmatch.fnmatchcase(rel, p) for p in self.writable_patterns())

    # Reading

    def list(self, path: str = "") -> list[str]:
        """Return file paths under ``path``, each with its title when it has one."""
        base = self._abs(self._rel(path))
        if not base.exists():
            raise StoreError(f"no such folder: {path!r}")
        out = []
        for f in sorted(base.rglob("*") if base.is_dir() else [base]):
            rel = f.relative_to(self.root).as_posix()
            if f.is_file() and not any(part.startswith(".") for part in PurePosixPath(rel).parts):
                title = _title(f)
                out.append(f"{rel} — {title}" if title else rel)
        return out

    def read(self, path: str) -> str:
        """Return a file's text."""
        f = self._abs(self._rel(path))
        if not f.is_file() and f.name == "INDEX.md":
            f = f.with_name("index.md")  # pre-OKF name; prompts may still use it
        if not f.is_file():
            raise StoreError(f"no such file: {path!r}")
        return f.read_text(errors="replace")

    def search(self, query: str, path: str = "", limit: int = 30) -> list[Hit]:
        """Find lines containing every word of ``query`` (case-insensitive).

        A file whose path or title matches all the words also counts, as line 0.
        """
        words = [w.lower() for w in query.split() if w]
        if not words:
            raise StoreError("empty query")
        hits: list[Hit] = []
        for entry in self.list(path):
            rel = entry.split(" — ", 1)[0]
            if all(w in entry.lower() for w in words):
                hits.append(Hit(rel, 0, entry))
            for n, line in enumerate(self._abs(rel).read_text(errors="replace").splitlines(), 1):
                low = line.lower()
                if all(w in low for w in words):
                    hits.append(Hit(rel, n, line.strip()[:300]))
                    if len(hits) >= limit:
                        return hits
        return hits

    # Writing

    def write(self, path: str, content: str, message: str) -> str:
        """Create or replace a file and commit it. Returns the commit id.

        Markdown concepts get OKF frontmatter: ``type`` (default ``Note``) and
        ``generated``; other frontmatter in ``content`` or the old file is kept.
        """
        rel = self._rel(path)
        with self._lock():
            return self._write(rel, content, message)

    def append(self, path: str, text: str, message: str) -> str:
        """Append text to a file (creating it if needed) and commit it."""
        rel = self._rel(path)
        with self._lock():  # held from the read on, so two agents appending at once both land
            f = self._abs(rel)
            existing = f.read_text() if f.is_file() else ""
            sep = "" if not existing or existing.endswith("\n") else "\n"
            return self._write(rel, existing + sep + text, message)

    def _write(self, rel: str, content: str, message: str) -> str:
        """Check, stamp, save and commit one file. The caller holds the lock."""
        self._check_write(rel, content, message)
        f = self._abs(rel)
        previous = f.read_text() if f.is_file() else ""
        try:
            if okf.is_concept(rel):
                content = okf.stamp(content, self.actor(), previous)
            elif rel == "index.md":  # it describes the store: a rewrite keeps what it doesn't set
                meta, body = okf.split(content)
                content = okf.join({**okf.split(previous)[0], **meta}, body)
        except ValueError as e:
            raise StoreError(f"bad frontmatter in {rel}: {e}")
        for by, _ in okf.human_checks(content) - okf.human_checks(previous):
            if by != self.actor():
                raise StoreError(f"refused: only {by} can add a `verified` entry by {by}. Leave it out, "
                                 "or ask them to check the page.")
        f.parent.mkdir(parents=True, exist_ok=True)
        f.write_text(content if content.endswith("\n") else content + "\n")
        return self.commit([rel], message)

    def _check_write(self, rel: str, content: str, message: str) -> None:
        if not rel or not self.can_write(rel):
            raise StoreError(
                f"{self.identity!r} may not write {rel!r}. Writable: {', '.join(self.writable_patterns())}. "
                f"To change another area, write a proposal under members/{self.identity}/ and name its owner."
            )
        if len(content.encode()) > MAX_FILE_BYTES:
            raise StoreError(f"file too large (limit {MAX_FILE_BYTES // 1024} KB)")
        if found := credential_shape(content) or credential_shape(message):
            raise StoreError(f"refused: content looks like it holds a credential ({found}). Never store secrets here.")

    @contextmanager
    def _lock(self) -> Iterator[None]:
        with open(self.root / ".git" / "context-store.lock", "w") as fh:
            fcntl.flock(fh, fcntl.LOCK_EX)
            yield

    def commit(self, paths: list[str], message: str) -> str:
        """Stage ``paths`` (additions, changes or deletions) and commit as this identity."""
        who = ["-c", f"user.name={self.identity}", "-c", f"user.email={self.identity}@context-store.local"]
        self._git(["add", "-A", "--", *paths])
        if not self._git(["status", "--porcelain", "--", *paths]):
            return self._git(["rev-parse", "--short", "HEAD"])
        self._git([*who, "commit", "-q", "-m", message.strip() or "update", "--", *paths])
        return self._git(["rev-parse", "--short", "HEAD"])

    def history(self, path: str = "", limit: int = 20) -> list[str]:
        """Return recent commits (who, when, what), optionally for one path."""
        args = ["log", f"-{limit}", "--format=%h %an %ad %s", "--date=short"]
        return self._git(args + (["--", self._rel(path)] if path else [])).splitlines()

    def _git(self, args: list[str]) -> str:
        r = subprocess.run(["git", "-C", str(self.root), *args], capture_output=True, text=True)
        if r.returncode:
            raise StoreError(f"git {args[0] if args[0] != '-c' else 'commit'} failed: {r.stderr.strip()[:300]}")
        return r.stdout.strip()


def _title(f: Path) -> str:
    """Return a markdown file's ``title:`` frontmatter or first heading."""
    if f.suffix != ".md":
        return ""
    with f.open(errors="replace") as fh:
        for i, line in enumerate(fh):
            if i > 30:
                break
            if line.startswith("title:"):
                return line[6:].strip().strip("'\"")
            if line.startswith("# "):
                return line[2:].strip()
    return ""
