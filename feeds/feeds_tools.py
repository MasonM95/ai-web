"""
RSS and Atom feed tools for MCP (Model Context Protocol).

Free and keyless. Any site that publishes RSS or Atom works, so one module
covers blogs, news sites, releases, podcasts and changelogs that have no API.

* ``get_feed``      - read the items of a feed URL.
* ``discover_feeds`` - find the feed links on a normal page.

Common feeds have no login, but some are partial: they may show only the
first paragraph or the newest 20 items. The XML download is capped at 2 MB
to keep one bad feed from using all memory.
"""

from __future__ import annotations

import os
import re
from typing import Any, Dict, List
from urllib.parse import urljoin

os.environ.setdefault("FASTMCP_LOG_LEVEL", "INFO")

from fastmcp import FastMCP
from xml.etree import ElementTree as ET

from common.http import clamp, ensure_allowed, fetch, page_slice, strip_tags

feeds_mcp = FastMCP(name="Feeds")

MAX_BYTES = 2 * 1024 * 1024


def _local(tag: str) -> str:
    """Return the tag name without its XML namespace, in lower case."""
    return tag.rsplit("}", 1)[-1].lower()


def _child_text(node: ET.Element, *names: str) -> str:
    for name in names:
        for child in node:
            if _local(child.tag) == name and (child.text or "").strip():
                return child.text.strip()
    return ""


def _feed(node: ET.Element) -> ET.Element:
    """The channel element of RSS, or the feed element itself."""
    for child in node:
        if _local(child.tag) == "channel":
            return child
    return node


def _link(node: ET.Element) -> str:
    fallback = ""
    for child in node:
        if _local(child.tag) != "link":
            continue
        href = (child.get("href") or "").strip()
        if href:  # Atom
            rel = (child.get("rel") or "alternate").lower()
            if rel == "alternate":
                return href
            fallback = fallback or href
        elif (child.text or "").strip():  # RSS
            return child.text.strip()
    for child in node:
        if _local(child.tag) == "guid" and (child.text or "").startswith("http"):
            return child.text.strip()
    return fallback


def _author(node: ET.Element) -> str:
    for child in node:
        if _local(child.tag) == "author":
            return _child_text(child, "name") or (child.text or "").strip()
    return _child_text(node, "creator")


def _item(node: ET.Element, source: str) -> Dict[str, Any]:
    body = _child_text(node, "description", "summary", "encoded", "content")
    return {
        "title": strip_tags(_child_text(node, "title")),
        "link": _link(node),
        "published": _child_text(node, "pubdate", "published", "updated"),
        "author": _author(node),
        "summary": strip_tags(body)[:1000],
        "source": source,
    }


_LINK_TAG = re.compile(r"<link\b[^>]*>", re.I)
_ATTR = re.compile(r'([\w:-]+)\s*=\s*["\'](.*?)["\']', re.S | re.I)


@feeds_mcp.tool
def get_feed(url: str, limit: int = 15, offset: int = 0) -> List[Dict[str, Any]]:
    """
    Read the newest items of an RSS or Atom feed.

    Args:
        url: Feed URL ("https://news.ycombinator.com/rss"). Use
             ``discover_feeds`` first if you only have the site address.
        limit: Maximum items to return (default 15, max 50). Feeds are
               already in the publisher's order, usually newest first.
        offset: Number of items to skip, for the next page (default 0).

    Returns:
        List of items with 'title', 'link', 'published', 'author', 'summary'
        and 'source' (the feed title). Dates stay in the feed's own format.
    """
    if not url.lower().startswith(("http://", "https://")):
        raise ValueError("Give a full feed URL that starts with http:// or https://")

    ensure_allowed(url)
    response = fetch(url, timeout=30, headers={"Accept": "application/rss+xml,application/atom+xml,application/xml,text/xml,*/*"})
    if response.status_code != 200:
        raise RuntimeError(f"Feed returned HTTP {response.status_code} for {url}")
    raw = response.content or b""
    if len(raw) > MAX_BYTES:
        raise RuntimeError(f"Feed is larger than {MAX_BYTES // 1024} KB, so it was not read.")

    try:
        root = ET.fromstring(raw)
    except ET.ParseError as exc:
        raise RuntimeError(f"Not valid RSS or Atom XML: {exc}") from None

    channel = _feed(root)
    source = strip_tags(_child_text(channel, "title"))
    nodes = [node for node in root.iter() if _local(node.tag) in ("item", "entry")]
    if not nodes and _local(root.tag) in ("item", "entry"):
        nodes = [root]
    if not nodes:
        raise RuntimeError("The XML has no RSS items and no Atom entries. It may be a sitemap.")

    return [_item(node, source) for node in page_slice(nodes, offset, clamp(limit, 1, 50))]


@feeds_mcp.tool
def discover_feeds(url: str) -> List[Dict[str, Any]]:
    """
    Find the RSS and Atom feeds that a web page points to.

    Args:
        url: Any page address ("https://news.ycombinator.com/").

    Returns:
        List of feeds with 'title', 'type' and 'url'. A common fallback is
        ``/feed`` or ``/rss.xml`` when the page has no link tag.
    """
    ensure_allowed(url)
    response = fetch(url, timeout=30)
    if response.status_code != 200:
        raise RuntimeError(f"Page returned HTTP {response.status_code} for {url}")
    html = response.text or ""

    found: List[Dict[str, Any]] = []
    seen = set()
    for tag in _LINK_TAG.findall(html):
        attrs = {key.lower(): value for key, value in _ATTR.findall(tag)}
        rel = (attrs.get("rel") or "").lower()
        kind = (attrs.get("type") or "").lower()
        href = (attrs.get("href") or "").strip()
        if "alternate" not in rel or not href:
            continue
        if not any(word in kind for word in ("rss", "atom", "xml")):
            continue
        feed_url = urljoin(url, href)
        if feed_url in seen:
            continue
        seen.add(feed_url)
        found.append(
            {
                "title": (attrs.get("title") or "").strip() or None,
                "type": kind or "application/xml",
                "url": feed_url,
            }
        )

    if not found:
        raise RuntimeError("No feed links on this page. Try the site's /feed or /rss.xml path.")
    return found


if __name__ == "__main__":
    feeds_mcp.run()
