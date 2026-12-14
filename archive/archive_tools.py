"""
Wayback Machine tools for MCP (Model Context Protocol).

Free and keyless: the Wayback availability API and the CDX index.

* ``get_wayback_snapshot``    - the closest capture with a link you can open.
* ``list_wayback_snapshots`` - the capture history of a URL, newest first.

Use these when a page is gone, changed or blocked. The ``web`` module can also
fall back to the archive by itself; set ``WAYBACK_FALLBACK=false`` to stop it.

Set ``ENABLE_ARCHIVE=false`` to remove this module.
"""

from __future__ import annotations

import os
from typing import Any, Dict, List, Optional

os.environ.setdefault("FASTMCP_LOG_LEVEL", "INFO")

from fastmcp import FastMCP

from common.http import clamp, fetch, page_slice, wayback_lookup

archive_mcp = FastMCP(name="Wayback")

CDX = "https://web.archive.org/cdx/search/cdx"
SNAPSHOT = "https://web.archive.org/web/{timestamp}/{url}"


@archive_mcp.tool
def get_wayback_snapshot(url: str, timestamp: str = "") -> Dict[str, Any]:
    """
    Find the closest Wayback Machine capture of a URL.

    Args:
        url: Full page URL ("https://example.com/article").
        timestamp: Preferred capture time, "YYYYMMDD" or "YYYYMMDDhhmmss".
                   Empty (default) returns the newest capture.

    Returns:
        Dict with 'archived', 'url', 'snapshot_url', 'timestamp' and 'status'.
        'archived' is false when the archive has no copy, and then
        'snapshot_url' is null.
    """
    url = url.strip()
    if not url.lower().startswith(("http://", "https://")):
        raise ValueError("Give a full URL that starts with http:// or https://")

    snapshot = wayback_lookup(url, timestamp.strip())
    if not snapshot:
        return {
            "archived": False,
            "url": url,
            "snapshot_url": None,
            "timestamp": "",
            "status": "",
            "hint": "No capture found. Try list_wayback_snapshots with another year, or save the page at web.archive.org/save.",
        }
    return {
        "archived": True,
        "url": url,
        "snapshot_url": snapshot["url"],
        "timestamp": snapshot["timestamp"],
        "status": snapshot["status"],
    }


@archive_mcp.tool
def list_wayback_snapshots(
    url: str,
    limit: int = 20,
    offset: int = 0,
    from_year: Optional[int] = None,
    to_year: Optional[int] = None,
    status: str = "200",
) -> List[Dict[str, Any]]:
    """
    List the Wayback Machine captures of a URL.

    Args:
        url: Full page URL, or a whole site with a wildcard
             ("example.com/*"). A full URL is the normal case.
        limit: Maximum captures (default 20, max 50).
        offset: Number of captures to skip from the newest (default 0).
        from_year: Keep captures from this year on.
        to_year: Keep captures up to this year.
        status: HTTP status to keep, "200" by default. Empty keeps every status.

    Returns:
        List of captures with 'timestamp', 'date', 'status', 'mimetype',
        'length' and 'snapshot_url', newest first.
    """
    url = url.strip()
    if not url:
        raise ValueError("Give a URL to look up.")

    wanted = clamp(limit, 1, 50)
    skip = clamp(offset, 0, 450)
    # CDX has no offset parameter, so ask for the newest page plus the skip
    # and cut it here. It does support sort=reverse.
    params: Dict[str, Any] = {
        "url": url,
        "output": "json",
        "fl": "timestamp,original,statuscode,mimetype,length",
        "limit": clamp(skip + wanted, 1, 500),
        "collapse": "digest",
        "sort": "reverse",
    }
    if from_year:
        params["from"] = f"{int(from_year)}0101"
    if to_year:
        params["to"] = f"{int(to_year)}1231"
    if status.strip():
        params["filter"] = f"statuscode:{status.strip()}"

    response = fetch(CDX, params=params, timeout=40)
    if response.status_code != 200:
        raise RuntimeError(f"Wayback CDX returned HTTP {response.status_code}: {response.text[:200]}")

    text = (response.text or "").strip()
    if not text:
        return []
    try:
        rows = response.json()
    except ValueError:
        raise RuntimeError(f"Wayback CDX did not return JSON: {text[:200]}") from None
    if rows and rows[0] and rows[0][0] == "timestamp":
        rows = rows[1:]

    captures: List[Dict[str, Any]] = []
    for row in rows:
        if len(row) < 5:
            continue
        stamp, original, code, mime, length = row[:5]
        captures.append(
            {
                "timestamp": stamp,
                "date": f"{stamp[:4]}-{stamp[4:6]}-{stamp[6:8]}",
                "status": code,
                "mimetype": mime,
                "length": length,
                "snapshot_url": SNAPSHOT.format(timestamp=stamp, url=original),
            }
        )

    return page_slice(captures, skip, wanted)


if __name__ == "__main__":
    archive_mcp.run()
