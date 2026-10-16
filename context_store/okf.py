"""Open Knowledge Format (OKF) conventions for store files.

OKF (https://github.com/GoogleCloudPlatform/knowledge-catalog/tree/main/okf)
is a directory of markdown files with YAML frontmatter. Every ``.md`` file
except the reserved ``index.md`` and ``log.md`` needs a ``type``; the store
adds it, plus ``generated: {by, at}``, on every write so agents don't have to.
"""

from __future__ import annotations

from datetime import datetime, timezone
from pathlib import Path, PurePosixPath

import yaml

OKF_VERSION = "0.2"
RESERVED = {"index.md", "log.md"}
DEFAULT_TYPE = "Note"


class _Loader(yaml.SafeLoader):
    """SafeLoader that keeps timestamps as written, so round-trips don't reformat them."""


_Loader.yaml_implicit_resolvers = {
    ch: [(tag, rx) for tag, rx in rs if tag != "tag:yaml.org,2002:timestamp"]
    for ch, rs in yaml.SafeLoader.yaml_implicit_resolvers.items()
}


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
        yaml.safe_dump({k: v}, sort_keys=False, allow_unicode=True, width=1000,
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


def check(root: Path) -> list[str]:
    """Return OKF conformance problems for every markdown file under ``root``."""
    problems = []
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
            allowed = {"okf_version"} if rel == "index.md" else set()
            if set(meta) - allowed:
                problems.append(f"{rel}: index.md may carry no frontmatter" + (" but okf_version" if allowed else ""))
        elif f.name == "log.md":
            if meta:
                problems.append(f"{rel}: log.md takes no frontmatter")
        elif not str(meta.get("type") or "").strip():
            problems.append(f"{rel}: missing `type` in frontmatter")
    if (root / "INDEX.md").exists():
        problems.append("INDEX.md: OKF reserves lowercase index.md; rename it")
    return problems
