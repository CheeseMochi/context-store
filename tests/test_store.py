"""Tests for the store, sync and MCP interface."""

from __future__ import annotations

import asyncio
import subprocess
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

import pytest

from context_store import okf
from context_store.cli import init
from context_store.server import build
from context_store.store import Store, StoreError
from context_store.sync import push, sync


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
    assert Store(root, "steve").read("members/report/2026-10-12.md").endswith("---\n# Report\nDAU 40\n")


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


def test_refusal_names_the_shape_but_never_quotes_it(root: Path) -> None:
    with pytest.raises(StoreError) as e:
        Store(root, "report").write("members/report/x.md", "# X\nuse ghp_abcdefghijklmnopqrstuvwxyz0123", "x")
    assert "a GitHub token, line 2" in str(e.value) and "ghp_" not in str(e.value)


def test_secret_in_commit_message_refused(root: Path) -> None:
    with pytest.raises(StoreError, match="credential"):
        Store(root, "report").write("members/report/x.md", "fine", "use ghp_abcdefghijklmnopqrstuvwxyz0123")


def test_plain_prose_about_tokens_allowed(root: Path) -> None:
    Store(root, "report").write("members/report/x.md", "The API token is in 1Password.", "ok")


def test_search_and_list(root: Path) -> None:
    s = Store(root, "report")
    s.write("members/report/a.md", "# Alpha\nDaily active users rose", "a")
    hits = s.search("active USERS")
    assert [(h.path, h.line) for h in hits] == [("members/report/a.md", 6)]  # after frontmatter
    assert "members/report/a.md — Alpha" in s.list("members/report")
    assert s.search("alpha", "members")[0].line == 0  # path match


def test_append(root: Path) -> None:
    s = Store(root, "report")
    s.append("members/report/log.md", "- one", "x")
    s.append("members/report/log.md", "- two", "x")
    assert s.read("members/report/log.md") == "- one\n- two\n"


def test_concurrent_appends_all_land(root: Path) -> None:
    agents = [Store(root, f"agent{i}") for i in range(8)]
    with ThreadPoolExecutor(8) as pool:
        list(pool.map(lambda s: s.append("shared/log.md", f"- {s.identity}", "x"), agents))
    lines = (root / "shared/log.md").read_text().splitlines()
    assert sorted(lines) == [f"- agent{i}" for i in range(8)]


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
    meta, body = okf.split((root / "sources/repo/notes/a.md").read_text())
    assert body == "# A" and meta["type"] == "Reference" and meta["generated"]["by"] == "process:sync"
    assert meta["sources"] == [{"id": "origin", "resource": f"notes/a.md in {repo}"}]
    assert sync(root).commit == ""  # unchanged sources aren't re-stamped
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
        assert "members/report/n.md:6: hello" in await call("search", query="hello")
        assert "report" in await call("history", path="members/report/n.md")

    asyncio.run(run())


def test_instructions_name_the_store(root: Path) -> None:
    assert build(Store(root, "report")).instructions.startswith('This store is "Test". ')
    assert build(Store(root, "report"), "Notes").instructions.startswith('This store is "Notes". ')
    (root / "index.md").unlink()
    assert build(Store(root, "report")).instructions.startswith("A shared knowledge store")


def test_writes_get_okf_frontmatter(root: Path) -> None:
    Store(root, "report", "sonnet").write("members/report/a.md", "# A", "a")
    meta, body = okf.split(Store(root, "report").read("members/report/a.md"))
    assert meta["type"] == "Note" and meta["generated"]["by"] == "report/sonnet" and body == "# A\n"
    # A rewrite keeps the producer's keys and takes new ones from the content.
    Store(root, "report").write("members/report/a.md", "---\nstatus: draft\n---\n# A2", "a")
    Store(root, "report").write("members/report/a.md", "# A3", "a")
    meta, body = okf.split(Store(root, "report").read("members/report/a.md"))
    assert meta["status"] == "draft" and meta["generated"]["by"] == "agent:report" and body == "# A3\n"
    with pytest.raises(StoreError, match="bad frontmatter"):
        Store(root, "report").write("members/report/b.md", "---\n: [\n---\nx", "b")


def test_people_are_human_actors(root: Path) -> None:
    (root / "access.toml").write_text('people = ["steve"]\n[write]\n"company/*" = ["steve"]\n')
    Store(root, "steve").write("company/x.md", "---\ntype: Playbook\n---\n# X", "x")
    meta, _ = okf.split((root / "company/x.md").read_text())
    assert meta["type"] == "Playbook" and meta["generated"]["by"] == "human:steve"


def test_new_store_conforms(root: Path) -> None:
    assert okf.check(root) == ([], [])
    assert Store(root, "report").read("INDEX.md").startswith("---\nokf_version")  # old name still reads
    (root / "notes.md").write_text("# no frontmatter")
    problems, warnings = okf.check(root)
    assert problems == [] and warnings == ["notes.md: no `type` in frontmatter, so OKF tools skip it"]
    (root / "shared").mkdir()
    (root / "shared/index.md").write_text("---\ntitle: x\n---\n# x")
    assert len(okf.check(root)[0]) == 1


def test_rewrites_keep_values_as_written(root: Path) -> None:
    head = 'country: no\ncode: 010\nat: 12:30:00\nday: 2026-06-30\nn: 5\nq: "no"\nin: {on: yes, f: 1.50}\n'
    s = Store(root, "report")
    s.write("members/report/a.md", f"---\n{head}---\n# A", "a")
    for _ in range(2):
        text = s.read("members/report/a.md")
        assert head.replace('"no"', "'no'") in text
        s.write("members/report/a.md", text, "again")


def test_only_the_person_can_sign_a_page(root: Path) -> None:
    (root / "access.toml").write_text('people = ["steve", "ann"]\n[write]\n"shared/*" = ["*"]\n')
    signed = '---\nverified: {by: "human:steve", at: "2026-01-01T00:00:00Z"}\n---\n# P'
    listed = '---\nverified:\n- {by: "human:steve", at: "2026-01-01T00:00:00Z"}\n---\n# P'
    for who in ("report", "ann"):
        for text in (signed, listed):
            with pytest.raises(StoreError, match="only human:steve"):
                Store(root, who).write("shared/p.md", text, "x")
    Store(root, "steve").write("shared/p.md", signed, "x")
    Store(root, "report").write("shared/p.md", "# P2", "x")  # his earlier signature stays, as history
    assert "human:steve" in (root / "shared/p.md").read_text()
    with pytest.raises(StoreError, match="only human:steve"):  # but can't be renewed
        Store(root, "report").write("shared/p.md", signed.replace("2026-01", "2026-02"), "x")
    Store(root, "report").write("shared/q.md", signed.replace("human:steve", "agent:report"), "x")


def test_index_describes_the_store(tmp_path: Path) -> None:
    r = tmp_path / "s"
    init(r, "Acme: all", "alice", "Use it for sales.")
    assert okf.check(r) == ([], [])
    assert build(Store(r, "bob")).instructions.startswith('This store is "Acme: all". Use it for sales.\n')
    (r / "access.toml").write_text('[write]\n"index.md" = ["*"]\n')
    Store(r, "bob").write("index.md", "# New map", "x")
    assert okf.split((r / "index.md").read_text()) == (
        {"okf_version": "0.3", "title": "Acme: all", "description": "Use it for sales."}, "# New map\n")


def test_sync_keeps_an_originals_own_generated(root: Path, tmp_path: Path) -> None:
    (tmp_path / "repo").mkdir()
    by = "generated: {by: 'human:bob', at: '2026-01-01T00:00:00Z'}"
    (tmp_path / "repo/a.md").write_text(f"---\ntype: Plan\n{by}\n---\n# A")
    (root / "sources.toml").write_text(f'[[source]]\nname = "r"\npath = "{tmp_path}/repo"\ninclude = ["*.md"]\n')
    assert sync(root).copied == 1
    assert by in (root / "sources/r/a.md").read_text()
    assert sync(root).commit == ""


def test_package_stays_within_its_line_budget() -> None:
    lines = sum(len(f.read_text().splitlines()) for f in Path(okf.__file__).parent.glob("*.py"))
    assert lines <= 1000, f"{lines} lines; the budget is 1,000 (CONTRIBUTING.md, What fits)"


def test_new_store_keeps_company_docs_for_people(tmp_path: Path) -> None:
    store = tmp_path / "fresh"
    init(store, "Fresh", "alice")
    Store(store, "alice").write("company/mission.md", "# Mission", "seed")
    with pytest.raises(StoreError):
        Store(store, "pm").write("company/mission.md", "# Mine now", "x")


def git(cwd: Path, *args: str) -> str:
    return subprocess.run(["git", "-C", str(cwd), *args], capture_output=True, text=True, check=True).stdout


@pytest.fixture
def remote(root: Path, tmp_path: Path) -> Path:
    bare = tmp_path / "remote.git"
    subprocess.run(["git", "init", "-q", "--bare", "-b", "main", str(bare)], check=True)
    git(root, "remote", "add", "origin", str(bare))
    git(root, "push", "-q", "-u", "origin", "main")
    return bare


def other_clone(remote: Path, tmp_path: Path, path: str, text: str) -> None:
    c = tmp_path / "laptop"
    subprocess.run(["git", "clone", "-q", str(remote), str(c)], check=True)
    (c / path).parent.mkdir(parents=True, exist_ok=True)
    (c / path).write_text(text)
    git(c, "add", "-A")
    git(c, "-c", "user.name=steve", "-c", "user.email=s@x", "commit", "-qm", "from laptop")
    git(c, "push", "-q")


def test_push_merges_remote_changes_and_pushes_agent_commits(root: Path, remote: Path, tmp_path: Path) -> None:
    other_clone(remote, tmp_path, "company/goals.md", "# Goals\n")
    Store(root, "report").write("members/report/today.md", "# Today\n", "daily report")
    assert push(root) == "pushed 2 commit(s)"  # the agent's and the merge
    assert (root / "company/goals.md").is_file()
    assert "daily report" in git(remote, "log", "--format=%s", "main")
    assert push(root) == "up to date"


def test_push_conflict_leaves_store_alone(root: Path, remote: Path, tmp_path: Path) -> None:
    other_clone(remote, tmp_path, "index.md", "# laptop\n")
    (root / "index.md").write_text("# agent\n")
    Store(root, "steve").commit(["index.md"], "agent edit")
    head = git(root, "rev-parse", "HEAD")
    with pytest.raises(StoreError, match="index.md.*nothing pushed"):
        push(root)
    assert git(root, "rev-parse", "HEAD") == head
    assert not (root / ".git" / "MERGE_HEAD").exists()
    assert "agent edit" not in git(remote, "log", "--format=%s", "main")


def test_push_never_waits_for_a_login(root: Path, tmp_path: Path) -> None:
    git(root, "remote", "add", "origin", "https://127.0.0.1:9/none.git")
    git(root, "config", "branch.main.remote", "origin")
    git(root, "config", "branch.main.merge", "refs/heads/main")
    with pytest.raises(StoreError, match="git fetch failed"):
        push(root)


def test_a_person_reads_searches_and_writes_from_the_terminal(tmp_path, monkeypatch, capsys):
    from context_store.cli import main

    r = tmp_path / "s"
    init(r, "Test", "alice")
    monkeypatch.delenv("CONTEXT_ID", raising=False)
    monkeypatch.setenv("CONTEXT_ROOT", str(r))
    main(["write", "members/alice/plan.md", "--text", "# Plan\n\nDark mode ships Friday"])
    main(["search", "dark", "mode"])
    assert "members/alice/plan.md:7: Dark mode ships Friday" in capsys.readouterr().out
    assert log(r).splitlines()[0] == "alice|write members/alice/plan.md"  # the store's first person
    assert "by: 'human:alice'" in (r / "members/alice/plan.md").read_text()
    with pytest.raises(SystemExit, match="may not write"):
        main(["write", "company/goals.md", "--as", "bob", "--text", "x"])
    monkeypatch.delenv("CONTEXT_ROOT")
    with pytest.raises(SystemExit, match="which store"):
        main(["ls"])
