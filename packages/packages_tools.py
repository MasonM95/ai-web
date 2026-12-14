"""
Package registry tools for MCP (Model Context Protocol).

Free and keyless: the PyPI JSON API and the npm registry. Useful to check a
version, a license and the dependencies of a package before a project uses
it. npm search reads the public registry search endpoint.
"""

from __future__ import annotations

import os
from typing import Any, Dict, List
from urllib.parse import quote

os.environ.setdefault("FASTMCP_LOG_LEVEL", "INFO")

from fastmcp import FastMCP

from common.http import clamp, fetch_json

pkg_mcp = FastMCP(name="Packages")

PYPI = "https://pypi.org/pypi/{}/json"
NPM = "https://registry.npmjs.org/{}"
NPM_DOWNLOADS = "https://api.npmjs.org/downloads/point/last-week/{}"
NPM_SEARCH = "https://registry.npmjs.org/-/v1/search"


@pkg_mcp.tool
def get_pypi_package(name: str) -> Dict[str, Any]:
    """
    Read a Python package from PyPI.

    Args:
        name: Package name on PyPI ("fastmcp").

    Returns:
        Dict with 'name', 'version', 'summary', 'requires_python', 'license',
        'home', 'project_urls', 'released' (upload date of the latest file)
        and 'yanked'.
    """
    name = name.strip()
    if not name:
        raise ValueError("Give a PyPI package name.")

    data = fetch_json(PYPI.format(quote(name, safe="")), name="PyPI")
    info = data.get("info") or {}
    version = info.get("version")
    files = (data.get("releases") or {}).get(version) or []
    released = max((item.get("upload_time") or "" for item in files), default="")
    urls = info.get("project_urls") or {}
    return {
        "name": info.get("name") or name,
        "version": version,
        "summary": (info.get("summary") or "")[:1000],
        "requires_python": info.get("requires_python"),
        "license": (info.get("license_expression") or info.get("license") or "")[:300],
        "home": info.get("home_page") or info.get("project_url"),
        "project_urls": dict(list(urls.items())[:8]),
        "released": released,
        "yanked": bool(info.get("yanked")),
    }


def _npm_downloads(name: str) -> Any:
    try:
        data = fetch_json(NPM_DOWNLOADS.format(quote(name, safe="")), name="npm downloads")
        return data.get("downloads")
    except RuntimeError:
        return None


@pkg_mcp.tool
def get_npm_package(name: str) -> Dict[str, Any]:
    """
    Read a JavaScript package from the npm registry.

    Args:
        name: Package name ("express", "@modelcontextprotocol/sdk").

    Returns:
        Dict with 'name', 'version', 'summary', 'license', 'home',
        'repository', 'deprecated', 'dependencies' (names only),
        'downloads_week' and 'released'.
    """
    name = name.strip()
    if not name:
        raise ValueError("Give an npm package name.")

    data = fetch_json(NPM.format(quote(name, safe="")), name="npm")
    latest = (data.get("dist-tags") or {}).get("latest") or ""
    info = (data.get("versions") or {}).get(latest) or {}
    return {
        "name": data.get("name") or name,
        "version": latest,
        "summary": (data.get("description") or info.get("description") or "")[:1000],
        "license": info.get("license"),
        "home": data.get("homepage") or info.get("homepage"),
        "repository": (data.get("repository") or {}).get("url") if isinstance(data.get("repository"), dict) else data.get("repository"),
        "deprecated": info.get("deprecated"),
        "dependencies": list((info.get("dependencies") or {}).keys()),
        "downloads_week": _npm_downloads(data.get("name") or name),
        "released": (data.get("time") or {}).get(latest),
    }


@pkg_mcp.tool
def search_npm(query: str, limit: int = 10, offset: int = 0) -> List[Dict[str, Any]]:
    """
    Search the npm registry.

    Args:
        query: Words to find ("mcp server").
        limit: Maximum packages (default 10, max 25).
        offset: Number of packages to skip, for the next page (default 0).

    Returns:
        List of packages with 'name', 'version', 'summary', 'date' and
        'links'. Use ``get_npm_package`` for the full record.
    """
    query = query.strip()
    if not query:
        raise ValueError("Give words to search for.")

    data = fetch_json(
        NPM_SEARCH,
        params={"text": query, "size": clamp(limit, 1, 25), "from": clamp(offset, 0, 1000)},
        name="npm search",
    )
    results: List[Dict[str, Any]] = []
    for item in data.get("objects", []):
        package = item.get("package") or {}
        results.append(
            {
                "name": package.get("name"),
                "version": package.get("version"),
                "summary": (package.get("description") or "")[:500],
                "date": package.get("date"),
                "links": package.get("links") or {},
            }
        )
    return results


if __name__ == "__main__":
    pkg_mcp.run()
