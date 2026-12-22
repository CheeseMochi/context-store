"""Open Knowledge Format (OKF) conventions for store files.

OKF v0.3 (https://github.com/open-knowledge-format/open-knowledge-format/blob/main/SPEC.md)
is a directory of markdown files with YAML frontmatter. A ``.md`` file with a
``type`` is a concept, except the reserved ``index.md`` and ``log.md``; the store
adds ``type``, plus ``generated: {by, at}``, on every write so agents don't have to.
"""

from __future__ import annotations

from datetime import datetime, timezone
from pathlib import Path, PurePosixPath

import yaml

OKF_VERSION = "0.3"
RESERVED = {"index.md", "log.md"}
DEFAULT_TYPE = "Note"


class _Plain(str):
    """An unquoted number, boolean or date, kept as its text."""


class _Loader(yaml.SafeLoader):
    """SafeLoader that doesn't interpret numbers, booleans and dates.

    PyYAML reads YAML 1.1, where ``no`` is false and ``010`` is 8. Keeping the text means a
    rewrite never changes a value the caller didn't touch.
    """


class _Dumper(yaml.SafeDumper):
    """SafeDumper that writes ``_Plain`` back unquoted."""


for _tag in ("bool", "int", "float", "timestamp"):
    _Loader.add_constructor(f"tag:yaml.org,2002:{_tag}", lambda loader, node: _Plain(node.value))
_Dumper.add_representer(
    _Plain, lambda d, v: d.represent_scalar(d.resolve(yaml.ScalarNode, str(v), (True, False)), str(v)))


def split(text: str) -> tuple[dict, str]:
    """Return ``(frontmatter, body)``. Raises ValueError on unparseable YAML."""
    if not text.startswith("---\n"):
        return {}, text
    end = text.find("\n---\n", 3)
    if end == -1:
        if text.rstrip().endswith("\n---"):
            end = len(text.rstrip()) - 4
        else:
            return {}, text
    try:
        meta = yaml.load(text[4:end + 1], Loader=_Loader) or {}
    except yaml.YAMLError as e:
        raise ValueError(str(e).splitlines()[0]) from None
    if not isinstance(meta, dict):
        raise ValueError("frontmatter is not a mapping")
    return meta, text[end + 5:]


def join(meta: dict, body: str) -> str:
    """Render frontmatter and body as one document."""
    if not meta:
        return body
    # Scalars in block style; small mappings and lists inline, like the spec's examples.
    head = "".join(
        yaml.dump({k: v}, Dumper=_Dumper, sort_keys=False, allow_unicode=True, width=1000,
                  default_flow_style=None if isinstance(v, (dict, list)) else False)
        for k, v in meta.items()
    )
    return f"---\n{head}---\n{body}"


def now() -> str:
    return datetime.now(timezone.utc).replace(microsecond=0).isoformat().replace("+00:00", "Z")


def is_concept(rel: str) -> bool:
    """Return whether ``rel`` is an OKF concept document (needs frontmatter)."""
    p = PurePosixPath(rel)
    return p.suffix == ".md" and p.name not in RESERVED


def stamp(content: str, actor: str, previous: str = "", default_type: str = DEFAULT_TYPE, at: str = "") -> str:
    """Give a concept document OKF frontmatter.

    Keys from ``previous`` (the file being replaced) carry over unless
    ``content`` sets them; ``type`` defaults to ``default_type``, and
    ``generated`` always records ``actor`` and ``at`` (default: now).
    """
    try:
        old, _ = split(previous)
    except ValueError:
        old = {}
    meta, body = split(content)
    merged = {**old, **meta}
    merged.setdefault("type", default_type)
    merged["generated"] = {"by": actor, "at": at or now()}
    # Keep type first, as in the spec's examples.
    ordered = {"type": merged.pop("type"), **merged}
    return join(ordered, body)


def human_checks(text: str) -> set[tuple[str, str]]:
    """Return the ``(by, at)`` of each ``verified`` event a person signed; none if unparseable."""
    try:
        events = split(text)[0].get("verified") or []
    except ValueError:
        return set()
    events = events if isinstance(events, list) else [events]  # one event may be a bare mapping
    return {(by, str(e.get("at"))) for e in events
            if isinstance(e, dict) and (by := str(e.get("by")).strip()).startswith("human:")}


def check(root: Path) -> tuple[list[str], list[str]]:
    """Return ``(problems, warnings)`` for the markdown files under ``root``.

    Problems break OKF conformance. Warnings don't: a file without a ``type`` (a README, say)
    may live in a store, but OKF tools skip it.
    """
    problems, warnings = [], []
    for f in sorted(root.rglob("*.md")):
        rel = f.relative_to(root).as_posix()
        if any(part.startswith(".") for part in rel.split("/")):
            continue
        try:
            meta, _ = split(f.read_text(errors="replace"))
        except ValueError as e:
            problems.append(f"{rel}: unparseable frontmatter ({e})")
            continue
        if f.name == "index.md":
            if meta and rel != "index.md":
                problems.append(f"{rel}: only the store's top index.md may carry frontmatter")
        elif f.name == "log.md":
            if meta:
                problems.append(f"{rel}: log.md takes no frontmatter")
        elif not str(meta.get("type") or "").strip():
            warnings.append(f"{rel}: no `type` in frontmatter, so OKF tools skip it")
    if any(f.name == "INDEX.md" for f in root.iterdir()):  # exists() can't tell on a Mac
        problems.append("INDEX.md: OKF reserves lowercase index.md; rename it")
    return problems, warnings
