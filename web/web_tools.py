"""
General web access tools for MCP (Model Context Protocol).

Free, keyless internet access:

* ``search_web``    - Bing HTML, DuckDuckGo HTML and the ``ddgs`` package.
* ``fetch_page``    - any public page converted to clean Markdown (Trafilatura).
* ``get_page_html`` - raw HTML when Markdown hides what you need.
* ``extract_links`` - every link on a page.

No API key, no account, no paid proxy. DuckDuckGo and Bing may rate-limit
heavy use; the tools retry and fall back to the next engine.
"""

from __future__ import annotations

import os
import re
from typing import Any, Callable, Dict, List, Optional
from html import unescape
from urllib.parse import parse_qs, unquote, urlparse

os.environ.setdefault("FASTMCP_LOG_LEVEL", "INFO")

from fastmcp import FastMCP

from common.http import absolutize, b64url, clamp, fetch, meta_tags, strip_tags

web_mcp = FastMCP(name="WebAccess")


# --------------------------------------------------------------------------- #
# Search engines
# --------------------------------------------------------------------------- #

def _unwrap_bing(href: str) -> str:
    """Bing wraps result links as /ck/a?...&u=a1<base64 url>. Return the real URL."""
    href = unescape(href)
    base = "https://www.bing.com"
    if "bing.com/ck/a" not in href:
        return absolutize(base, href)
    target = parse_qs(urlparse(href).query).get("u", [""])[0]
    if target.startswith("a1"):
        real = b64url(target[2:])
        if real:
            return real
    return absolutize(base, href)


def _bing_search(query: str, max_results: int) -> List[Dict[str, Any]]:
    """Scrape Bing's HTML result page. Works without a key."""
    response = fetch(
        "https://www.bing.com/search",
        params={"q": query, "count": max(max_results, 10), "setlang": "en"},
        headers={"Accept-Language": "en-US,en;q=0.9"},
    )
    if response.status_code != 200 or "b_algo" not in response.text:
        raise RuntimeError(f"Bing returned HTTP {response.status_code}")

    results: List[Dict[str, Any]] = []
    for chunk in response.text.split('<li class="b_algo"')[1:]:
        block = chunk.split('<li class="b_algo"')[0]
        link = re.search(r'<h2[^>]*>\s*<a[^>]+href="([^"]+)"[^>]*>(.*?)</a>', block, re.S)
        if not link:
            continue
        snippet = re.search(r"<p[^>]*>(.*?)</p>", block, re.S)
        results.append(
            {
                "title": strip_tags(link.group(2)),
                "url": _unwrap_bing(link.group(1)),
                "snippet": strip_tags(snippet.group(1)) if snippet else "",
                "engine": "bing",
            }
        )
        if len(results) >= max_results:
            break
    return results


def _ddg_search(query: str, max_results: int) -> List[Dict[str, Any]]:
    """Scrape the DuckDuckGo HTML endpoint (needs a browser-like TLS fingerprint)."""
    response = fetch("https://html.duckduckgo.com/html/", params={"q": query, "kl": "us-en"})
    if response.status_code != 200 or "result__a" not in response.text:
        raise RuntimeError(f"DuckDuckGo returned HTTP {response.status_code}")

    results: List[Dict[str, Any]] = []
    for chunk in response.text.split('class="result results_links')[1:]:
        block = chunk.split('class="result results_links')[0]
        link = re.search(r'class="result__a"[^>]*href="([^"]+)"[^>]*>(.*?)</a>', block, re.S)
        if not link:
            continue
        url = absolutize("https://duckduckgo.com", link.group(1))
        target = parse_qs(urlparse(url).query).get("uddg")
        if target:
            url = unquote(target[0])
        snippet = re.search(r'class="result__snippet"[^>]*>(.*?)</a>', block, re.S)
        results.append(
            {
                "title": strip_tags(link.group(2)),
                "url": url,
                "snippet": strip_tags(snippet.group(1)) if snippet else "",
                "engine": "duckduckgo",
            }
        )
        if len(results) >= max_results:
            break
    return results


def _ddgs_search(query: str, max_results: int, backend: Optional[str] = None) -> List[Dict[str, Any]]:
    """Use the ``ddgs`` package, which rotates several engines."""
    from ddgs import DDGS

    kwargs: Dict[str, Any] = {"max_results": max_results}
    if backend:
        kwargs["backend"] = backend
    results = [
        {
            "title": item.get("title", ""),
            "url": item.get("href") or item.get("url", ""),
            "snippet": item.get("body", ""),
            "engine": f"ddgs:{backend or 'auto'}",
        }
        for item in DDGS().text(query, **kwargs)
    ]
    if not results:
        raise RuntimeError("ddgs returned no results")
    return results


@web_mcp.tool
def search_web(query: str, max_results: int = 10, engine: str = "auto") -> List[Dict[str, Any]]:
    """
    Search the web without an API key.

    Args:
        query: What to search for.
        max_results: How many results to return (default 10).
        engine: "auto" (default), "bing", "duckduckgo" or "ddgs".
                "auto" tries Bing, then DuckDuckGo, then ddgs.

    Returns:
        List of dicts with 'title', 'url', 'snippet' and 'engine'.
    """
    max_results = clamp(max_results, 1, 50)
    engine = (engine or "auto").lower()

    direct: Dict[str, Callable[[], List[Dict[str, Any]]]] = {
        "bing": lambda: _bing_search(query, max_results),
        "duckduckgo": lambda: _ddg_search(query, max_results),
        "ddg": lambda: _ddg_search(query, max_results),
        "ddgs": lambda: _ddgs_search(query, max_results),
    }
    if engine in direct:
        return direct[engine]()

    attempts: List[Callable[[], List[Dict[str, Any]]]] = [
        lambda: _bing_search(query, max_results),
        lambda: _ddg_search(query, max_results),
        lambda: _ddgs_search(query, max_results, backend="bing"),
        lambda: _ddgs_search(query, max_results),
    ]
    errors: List[str] = []
    for attempt in attempts:
        try:
            results = attempt()
            if results:
                return results
        except Exception as exc:  # noqa: BLE001 - try the next engine
            errors.append(str(exc))
    raise RuntimeError("All search engines failed: " + " | ".join(errors))


# --------------------------------------------------------------------------- #
# Page fetching
# --------------------------------------------------------------------------- #

def _page_title(html: str, meta: Dict[str, str]) -> str:
    for key in ("og:title", "twitter:title", "title"):
        if meta.get(key):
            return meta[key]
    match = re.search(r"<title[^>]*>(.*?)</title>", html, re.S | re.I)
    return strip_tags(match.group(1)) if match else ""


def _to_markdown(html: str, include_links: bool) -> str:
    """Extract the main content as Markdown. Trafilatura is optional."""
    try:
        from trafilatura import extract

        markdown = extract(
            html,
            output_format="markdown",
            with_metadata=False,
            include_links=include_links,
            include_formatting=False,
            favor_precision=True,
        )
        if markdown and markdown.strip():
            return markdown.strip()
    except Exception:  # noqa: BLE001 - fall back to plain text
        pass
    return strip_tags(html, keep_newlines=True)


def _cut(text: str, max_chars: int) -> tuple[str, bool]:
    """Return the text cut to size, and whether anything was dropped."""
    limit = max(500, int(max_chars))
    return text[:limit], len(text) > limit


@web_mcp.tool
def fetch_page(url: str, max_chars: int = 20000, include_links: bool = False) -> Dict[str, Any]:
    """
    Download a public web page and return its main content as Markdown.

    Args:
        url: Full URL to open.
        max_chars: Cut the Markdown at this length (default 20000).
        include_links: Keep inline links in the Markdown.

    Returns:
        Dict with 'url', 'status', 'title', 'description', 'site_name',
        'markdown', 'length' and 'truncated'.
    """
    response = fetch(url)
    html = response.text or ""
    meta = meta_tags(html)
    markdown = _to_markdown(html, include_links)
    body, truncated = _cut(markdown, max_chars)
    return {
        "url": str(response.url),
        "status": response.status_code,
        "title": _page_title(html, meta),
        "description": meta.get("og:description") or meta.get("description", ""),
        "site_name": meta.get("og:site_name", ""),
        "markdown": body,
        "length": len(markdown),
        "truncated": truncated,
    }


@web_mcp.tool
def get_page_html(url: str, max_chars: int = 20000) -> Dict[str, Any]:
    """
    Return the raw HTML of a page, for when Markdown loses important detail.

    Args:
        url: Full URL to open.
        max_chars: Cut the HTML at this length (default 20000).

    Returns:
        Dict with 'url', 'status', 'content_type', 'html' and 'truncated'.
    """
    response = fetch(url)
    text = response.text or ""
    body, truncated = _cut(text, max_chars)
    return {
        "url": str(response.url),
        "status": response.status_code,
        "content_type": response.headers.get("content-type", ""),
        "html": body,
        "truncated": truncated,
    }


@web_mcp.tool
def extract_links(url: str, max_links: int = 100, same_domain_only: bool = False) -> List[Dict[str, str]]:
    """
    List the links on a page.

    Args:
        url: Full URL to open.
        max_links: Stop after this many links (default 100).
        same_domain_only: Keep only links that stay on the same site.

    Returns:
        List of dicts with 'text' and 'url'.
    """
    response = fetch(url)
    html = response.text or ""
    base = str(response.url)
    host = urlparse(base).netloc
    seen: set[str] = set()
    links: List[Dict[str, str]] = []
    for match in re.finditer(r'<a\b[^>]*href=["\']([^"\']+)["\'][^>]*>(.*?)</a>', html, re.S | re.I):
        target = absolutize(base, match.group(1).strip())
        if not target.startswith(("http://", "https://")):
            continue
        if same_domain_only and urlparse(target).netloc != host:
            continue
        if target in seen:
            continue
        seen.add(target)
        links.append({"url": target, "text": strip_tags(match.group(2))})
        if len(links) >= max_links:
            break
    return links


if __name__ == "__main__":
    web_mcp.run()
