"""
Tool catalog for MCP (Model Context Protocol).

Two tools that answer "what can this server do?" without a client-side list:

* ``list_tools``  - every mounted tool, its namespace and its description.
* ``server_info`` - version, transport, tool count and enabled namespaces.

The catalog reads the live server, so it also sees tools added by any future
module. It is enabled by default; set ``ENABLE_CATALOG=false`` to remove it.
"""

from __future__ import annotations

import asyncio
import os
import platform
import sys
from importlib import metadata
from typing import Any, Dict, List

os.environ.setdefault("FASTMCP_LOG_LEVEL", "INFO")

from fastmcp import FastMCP

catalog_mcp = FastMCP(name="Catalog")


def _main_module() -> Any:
    """Return the running main_server module, however it was started."""
    for name in ("__main__", "main_server"):
        module = sys.modules.get(name)
        if module is not None and hasattr(module, "suite"):
            return module
    raise RuntimeError("The catalog must run inside main_server.py.")


def _tool_rows() -> List[Dict[str, str]]:
    """Read the mounted tools from the parent server."""
    suite = _main_module().suite
    tools = asyncio.run(suite.list_tools())
    rows: List[Dict[str, str]] = []
    for tool in tools:
        description = (tool.description or "").strip().splitlines()
        rows.append(
            {
                "name": tool.name,
                "namespace": tool.name.split("_", 1)[0],
                "description": (description[0] if description else "")[:200],
            }
        )
    return sorted(rows, key=lambda row: row["name"])


@catalog_mcp.tool
def list_tools(namespace: str = "", search: str = "") -> List[Dict[str, str]]:
    """
    List every tool that this server exposes.

    Args:
        namespace: Keep one namespace only, for example "web" or "research".
                   Empty (default) returns all of them.
        search: Keep tools whose name or description contains these words.

    Returns:
        List of dicts with 'name', 'namespace' and 'description', sorted by
        name. Call a tool by its 'name'; the namespace is only a group label.
    """
    rows = _tool_rows()
    if namespace.strip():
        wanted = namespace.strip().lower()
        rows = [row for row in rows if row["namespace"] == wanted]
    if search.strip():
        words = search.strip().lower().split()
        rows = [
            row
            for row in rows
            if all(word in (row["name"] + " " + row["description"]).lower() for word in words)
        ]
    return rows


@catalog_mcp.tool
def server_info() -> Dict[str, Any]:
    """
    Read the version, transport and size of this server.

    Returns:
        Dict with 'name', 'version', 'protocol', 'host', 'port', 'python',
        'fastmcp', 'tools' (count) and 'namespaces'.
    """
    module = _main_module()
    rows = _tool_rows()
    return {
        "name": "AI Web Tools Suite",
        "version": getattr(module, "VERSION", ""),
        "protocol": os.getenv("MCP_PROTOCOL", "stdio").lower(),
        "host": os.getenv("MCP_HOST", "127.0.0.1"),
        "port": os.getenv("MCP_PORT", "6565"),
        "python": platform.python_version(),
        "fastmcp": metadata.version("fastmcp"),
        "tools": len(rows),
        "namespaces": sorted({row["namespace"] for row in rows}),
    }


if __name__ == "__main__":
    catalog_mcp.run()
