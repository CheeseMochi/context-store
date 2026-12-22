"""MCP interface to a store, acting as one identity.

Configure per agent with environment variables:
``CONTEXT_ROOT`` (the instance folder) and ``CONTEXT_ID`` (who is acting), and
optionally ``CONTEXT_VERSION`` (e.g. the model) for OKF's ``generated.by`` and
``CONTEXT_NAME`` (the store's name; defaults to the title of its index.md).
"""

from __future__ import annotations

import os
from pathlib import Path

from mcp.server.mcpserver import MCPServer
from mcp.types import ToolAnnotations

from . import okf
from .store import Store, StoreError, _title

INSTRUCTIONS = """\
A shared knowledge store of markdown files. Start with index.md, which maps the store.
Everyone can read everything. You can write only your own area (members/<your id>/) and
any areas granted to you; call `whoami` to see which. Each write is a git commit under
your name, so write a clear message. Never store secrets. Files under sources/ are
mirrored copies of documents kept elsewhere: read them, but change the originals.
To change something you can't write, put a proposal in your own area and name the owner.
Files use Open Knowledge Format frontmatter. The store sets `type` (default Note) and
`generated` for you; you may add `title`, `description`, `tags`, `status` (draft, stable,
deprecated) and `sources` in a leading --- block. Existing keys are kept when you rewrite.
To retire or move a page, keep the old file with `status: deprecated` and `superseded_by`
set to the new page's path from the store's root, such as /product/plan.md. When you read a
deprecated page, follow its `superseded_by`. Add a `verified` entry only for a check you made.
"""

READ = ToolAnnotations(readOnlyHint=True, openWorldHint=False)
WRITE = ToolAnnotations(readOnlyHint=False, destructiveHint=False, openWorldHint=False)


def build(store: Store, name: str = "") -> MCPServer:
    """Return an MCP server exposing ``store`` as tools.

    ``name`` (default: the title of the store's index.md) opens the instructions, so an agent
    connected to several stores can tell them apart; the index's ``description`` follows it.
    """
    index = store.root / "index.md"
    name = name or (_title(index) if index.exists() else "")
    intro = f'This store is "{name}". ' if name else ""
    try:
        about = okf.split(index.read_text())[0].get("description") if index.exists() else ""
    except ValueError:
        about = ""
    intro += f"{about}\n" if about else ""
    mcp = MCPServer("context-store", instructions=intro + INSTRUCTIONS)

    def guard(fn):
        try:
            return fn()
        except StoreError as e:
            return f"Error: {e}"

    @mcp.tool(annotations=READ)
    def whoami() -> str:
        """Show your identity and the paths you may write."""
        return f"identity: {store.identity}\nwritable: " + ", ".join(store.writable_patterns())

    @mcp.tool(annotations=READ)
    def list_files(path: str = "") -> str:
        """List files (with titles) under a folder; empty path lists the whole store."""
        return guard(lambda: "\n".join(store.list(path)) or "(empty)")

    @mcp.tool(annotations=READ)
    def read(path: str) -> str:
        """Read one file, e.g. index.md or company/overview.md."""
        return guard(lambda: store.read(path))

    @mcp.tool(annotations=READ)
    def search(query: str, path: str = "", limit: int = 30) -> str:
        """Find lines containing all words of `query` (case-insensitive), optionally under a folder."""
        return guard(lambda: "\n".join(f"{h.path}:{h.line}: {h.text}" for h in store.search(query, path, limit)) or "no matches")

    @mcp.tool(annotations=READ)
    def history(path: str = "", limit: int = 20) -> str:
        """Show recent changes (commit, who, date, message), optionally for one file or folder."""
        return guard(lambda: "\n".join(store.history(path, limit)) or "no history")

    @mcp.tool(annotations=WRITE)
    def write(path: str, content: str, message: str) -> str:
        """Create or replace a file you may write (.md, .csv or .json). `message` explains the change."""
        return guard(lambda: f"saved {path} in commit {store.write(path, content, message)}")

    @mcp.tool(annotations=WRITE)
    def append(path: str, text: str, message: str) -> str:
        """Append text to a file you may write, creating it if needed (good for logs and journals)."""
        return guard(lambda: f"appended to {path} in commit {store.append(path, text, message)}")

    return mcp


def main() -> None:
    """Run the MCP server over stdio."""
    root, identity = os.environ.get("CONTEXT_ROOT"), os.environ.get("CONTEXT_ID")
    if not root or not identity:
        raise SystemExit("set CONTEXT_ROOT (store folder) and CONTEXT_ID (who is acting)")
    store = Store(Path(root), identity, os.environ.get("CONTEXT_VERSION", ""))
    build(store, os.environ.get("CONTEXT_NAME", "")).run("stdio")
