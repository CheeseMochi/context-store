"""Tests for the store, sync and MCP interface."""

from __future__ import annotations

import asyncio
import subprocess
from pathlib import Path

import pytest

from context_store.cli import init
from context_store.server import build
from context_store.store import Store, StoreError
from context_store.sync import sync


@pytest.fixture
def root(tmp_path: Path) -> Path:
    r = tmp_path / "store"
    init(r, "Test", "steve")
    (r / "access.toml").write_text(
        '[write]\n"sources/*" = ["sync"]\n"company/*" = ["steve", "curator"]\n"shared/*" = ["*"]\n'
    )
    Store(r, "steve").commit(["access.toml"], "grants")
    return r


def log(root: Path) -> str:
    return subprocess.run(["git", "-C", str(root), "log", "--format=%an|%s"], capture_output=True, text=True).stdout


def test_own_area_write_commits_as_identity(root: Path) -> None:
    Store(root, "report").write("members/report/2026-10-12.md", "# Report\nDAU 40", "daily report")
    assert "report|daily report" in log(root).splitlines()[0]
    assert Store(root, "steve").read("members/report/2026-10-12.md").startswith("# Report")


def test_cannot_write_other_members_area(root: Path) -> None:
    with pytest.raises(StoreError, match="may not write"):
        Store(root, "marketing").write("members/report/x.md", "hijack", "x")


def test_grants_from_access_toml(root: Path) -> None:
    Store(root, "curator").write("company/overview.md", "# Overview", "seed")
    Store(root, "anyone").write("shared/inbox.md", "# Inbox", "note")
    with pytest.raises(StoreError):
        Store(root, "report").write("company/overview.md", "# Mine now", "x")


def test_access_and_sources_config_are_never_writable(root: Path) -> None:
    for path in ("access.toml", "sources.toml"):
        with pytest.raises(StoreError):
            Store(root, "steve").write(path, "x", "x")


def test_path_traversal_and_hidden_paths_rejected(root: Path) -> None:
    s = Store(root, "report")
    for bad in ("../escape.md", "members/report/../../x.md", ".git/config", "members/report/.hidden.md"):
        with pytest.raises(StoreError):
            s.write(bad, "x", "x")
    with pytest.raises(StoreError):
        s.read("../../etc/passwd")


def test_only_text_suffixes_writable(root: Path) -> None:
    with pytest.raises(StoreError):
        Store(root, "report").write("members/report/run.sh", "rm -rf /", "x")


@pytest.mark.parametrize(
    "secret",
    [
        "-----BEGIN PRIVATE KEY-----\nabc",
        "token: ghp_abcdefghijklmnopqrstuvwxyz0123",
        "OPENROUTER=sk-or-v1-abcdefghijklmnopqrstuvwxyz",
        '{"type": "service_account", "private_key": "x"}',
        "api_key = 'abcdefghijklmnopqrstuvwxyz123456'",
    ],
)
def test_secrets_refused(root: Path, secret: str) -> None:
    with pytest.raises(StoreError, match="credential"):
        Store(root, "report").write("members/report/x.md", secret, "x")


def test_plain_prose_about_tokens_allowed(root: Path) -> None:
    Store(root, "report").write("members/report/x.md", "The API token is in 1Password.", "ok")


def test_search_and_list(root: Path) -> None:
    s = Store(root, "report")
    s.write("members/report/a.md", "# Alpha\nDaily active users rose", "a")
    hits = s.search("active USERS")
    assert [(h.path, h.line) for h in hits] == [("members/report/a.md", 2)]
    assert "members/report/a.md — Alpha" in s.list("members/report")
    assert s.search("alpha", "members")[0].line == 0  # path match


def test_append(root: Path) -> None:
    s = Store(root, "report")
    s.append("members/report/log.md", "- one", "x")
    s.append("members/report/log.md", "- two", "x")
    assert s.read("members/report/log.md") == "- one\n- two\n"


def test_identity_validated(root: Path) -> None:
    with pytest.raises(StoreError):
        Store(root, "../steve")


def test_sync_mirrors_and_prunes(root: Path, tmp_path: Path) -> None:
    repo = tmp_path / "repo"
    (repo / "notes").mkdir(parents=True)
    (repo / "README.md").write_text("# Repo")
    (repo / "notes" / "a.md").write_text("# A")
    (repo / "notes" / "leak.md").write_text("key: -----BEGIN PRIVATE KEY-----")
    (repo / "src.swift").write_text("code")
    (root / "sources.toml").write_text(
        f'[[source]]\nname = "repo"\npath = "{repo}"\ninclude = ["README.md", "notes/*.md"]\n'
    )
    r = sync(root)
    assert r.copied == 2 and len(r.skipped) == 1 and "leak" in r.skipped[0]
    assert (root / "sources/repo/notes/a.md").read_text() == "# A"
    assert "sync|sync: mirror sources" in log(root).splitlines()[0]
    (repo / "notes" / "a.md").unlink()
    r = sync(root)
    assert r.removed == 1 and not (root / "sources/repo/notes/a.md").exists()
    assert sync(root).commit == ""  # nothing changed


def test_agents_cannot_write_sources(root: Path) -> None:
    with pytest.raises(StoreError):
        Store(root, "report").write("sources/repo/README.md", "# Edited", "x")


def test_mcp_tools(root: Path) -> None:
    mcp = build(Store(root, "report"))

    async def call(name: str, **args: object) -> str:
        result = await mcp.call_tool(name, args)
        blocks = result[0] if isinstance(result, tuple) else getattr(result, "content", result)
        return "".join(getattr(b, "text", "") for b in blocks)

    async def run() -> None:
        names = {t.name for t in await mcp.list_tools()}
        assert names == {"whoami", "list_files", "read", "search", "history", "write", "append"}
        assert "members/report/*" in await call("whoami")
        assert "saved" in await call("write", path="members/report/n.md", content="# N\nhello", message="m")
        assert "Error" in await call("write", path="company/x.md", content="x", message="m")
        assert "members/report/n.md:2: hello" in await call("search", query="hello")
        assert "report" in await call("history", path="members/report/n.md")

    asyncio.run(run())
