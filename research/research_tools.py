"""
Wide-research tools for MCP (Model Context Protocol).

Three free sources that need no key and no account, chosen because they answer
large numbers of requests:

* **Hacker News** - the Algolia search API (hn.algolia.com/api). Stories and
  full comment threads, all history.
* **Google News** - the public RSS feeds. Current events, by search or by
  topic, in many languages.
* **Wikipedia** - the MediaWiki API. Search and full article text in any
  language.
* **arXiv** - the public Atom API. Papers, abstracts and authors.

Use these for broad topic research; use the ``web`` module for open web pages.
"""

from __future__ import annotations

import os
import re
from datetime import timezone
from email.utils import parsedate_to_datetime
from html import unescape
from typing import Any, Dict, List, Optional

os.environ.setdefault("FASTMCP_LOG_LEVEL", "INFO")

from fastmcp import FastMCP

from common.http import clamp, fetch, fetch_json, strip_tags

research_mcp = FastMCP(name="Research")

HN = "https://hn.algolia.com/api/v1"
NEWS = "https://news.google.com/rss"
WIKI = "https://{lang}.wikipedia.org/w/api.php"
ARXIV = "https://export.arxiv.org/api/query"

NEWS_TOPICS = (
    "WORLD",
    "NATION",
    "BUSINESS",
    "TECHNOLOGY",
    "ENTERTAINMENT",
    "SPORTS",
    "SCIENCE",
    "HEALTH",
)

# Wikipedia refuses a browser User-Agent string on the API host.
WIKI_HEADERS = {"User-Agent": "AIWebToolsSuite/1.0 (MCP research tool)"}


def _text(value: Optional[str]) -> str:
    """Clean an API string: unescape, drop markup, collapse spaces."""
    return re.sub(r"\s+", " ", strip_tags(unescape(value or ""))).strip()


# --------------------------------------------------------------------------- #
# Hacker News (Algolia)
# --------------------------------------------------------------------------- #

def _hn_hit(hit: Dict[str, Any]) -> Dict[str, Any]:
    item_id = hit.get("objectID") or hit.get("id")
    return {
        "id": item_id,
        "title": hit.get("title") or hit.get("story_title"),
        "url": hit.get("url") or hit.get("story_url") or f"https://news.ycombinator.com/item?id={item_id}",
        "points": hit.get("points"),
        "comments": hit.get("num_comments"),
        "author": hit.get("author"),
        "created_at": hit.get("created_at"),
        "discussion": f"https://news.ycombinator.com/item?id={item_id}",
        "text": _text(hit.get("story_text") or hit.get("comment_text"))[:2000],
    }


@research_mcp.tool
def search_hackernews(
    query: str,
    limit: int = 20,
    sort: str = "relevance",
    stories_only: bool = True,
    after: Optional[str] = None,
) -> List[Dict[str, Any]]:
    """
    Search Hacker News stories and comments.

    Args:
        query: Words to search for.
        limit: Maximum results (default 20, max 100).
        sort: "relevance" (default) or "date" (newest first).
        stories_only: True (default) for stories, False to include comments.
        after: Only results newer than this UTC date, for example "2025-01-01".

    Returns:
        List of hits with 'id', 'title', 'url', 'points', 'comments',
        'author', 'created_at', 'discussion' and 'text'.
    """
    params: Dict[str, Any] = {
        "query": query,
        "hitsPerPage": clamp(limit, 1, 100),
        "tags": "story" if stories_only else "(story,comment)",
    }
    if after:
        params["numericFilters"] = f"created_at_i>{_epoch(after)}"

    endpoint = "search_by_date" if sort == "date" else "search"
    data = fetch_json(f"{HN}/{endpoint}", params=params, name="Hacker News")
    return [_hn_hit(hit) for hit in data.get("hits", [])]


def _epoch(date: Optional[str]) -> int:
    """Turn '2025-01-01' into a Unix timestamp."""
    from datetime import datetime, timezone

    try:
        return int(datetime.strptime(date or "", "%Y-%m-%d").replace(tzinfo=timezone.utc).timestamp())
    except ValueError:
        raise ValueError("Dates must look like 2025-01-01.") from None


@research_mcp.tool
def get_hackernews_post(item_id: str, comment_limit: int = 100) -> Dict[str, Any]:
    """
    Read one Hacker News post with its comment tree.

    Args:
        item_id: Story id ("41234567") or its news.ycombinator.com URL.
        comment_limit: Maximum comments to return (default 100, max 500).

    Returns:
        Dict of the story plus 'comments', a flat list with 'author', 'text',
        'created_at' and 'depth'.
    """
    match = re.search(r"(\d+)", item_id)
    if not match:
        raise ValueError("Give a Hacker News item id or URL.")
    data = fetch_json(f"{HN}/items/{match.group(1)}", name="Hacker News")

    comments: List[Dict[str, Any]] = []

    def walk(nodes: Any, depth: int) -> None:
        for node in nodes or []:
            if not isinstance(node, dict) or len(comments) >= comment_limit:
                continue
            comments.append(
                {
                    "author": node.get("author"),
                    "text": _text(node.get("text"))[:4000],
                    "created_at": node.get("created_at"),
                    "depth": depth,
                }
            )
            walk(node.get("children"), depth + 1)

    walk(data.get("children"), 0)
    story = _hn_hit(data)
    story["comments"] = comments[:comment_limit]
    return story


# --------------------------------------------------------------------------- #
# Google News (RSS)
# --------------------------------------------------------------------------- #

def _rss_field(block: str, tag: str) -> str:
    """Read one RSS tag as clean text."""
    match = re.search(rf"<{tag}[^>]*>(.*?)</{tag}>", block, re.S)
    return _text(match.group(1)) if match else ""


def _rss_date(text: str) -> str:
    """Turn an RFC 822 RSS date into '2026-12-08T12:00:01Z'."""
    try:
        moment = parsedate_to_datetime(text)
    except (TypeError, ValueError):
        return text
    return moment.astimezone(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")


def _news_item(block: str) -> Dict[str, Any]:
    source = _rss_field(block, "source")
    title = _rss_field(block, "title")
    if source and title.endswith(f" - {source}"):  # Google adds " - Source"
        title = title[: -len(source) - 3]
    site = re.search(r'<source url="([^"]+)"', block)
    return {
        "title": title,
        "source": source,
        "publisher_site": site.group(1) if site else "",
        "published": _rss_date(_rss_field(block, "pubDate")),
        "link": _rss_field(block, "link"),
    }


def _news(path: str, query: Optional[str], limit: int, lang: str, country: str) -> List[Dict[str, Any]]:
    """Read one Google News feed and return its items."""
    lang, country = lang.lower(), country.upper()
    params: Dict[str, Any] = {
        "hl": f"{lang}-{country}",
        "gl": country,
        "ceid": f"{country}:{lang}",
    }
    if query:
        params["q"] = query
    response = fetch(
        f"{NEWS}{path}",
        params=params,
        headers={"Accept": "application/rss+xml, application/xml;q=0.9, */*;q=0.8"},
        timeout=30,
    )
    if response.status_code != 200:
        raise RuntimeError(f"Google News returned HTTP {response.status_code}: {response.text[:200]}")
    blocks = re.findall(r"<item>(.*?)</item>", response.text, re.S)
    return [_news_item(block) for block in blocks[: clamp(limit, 1, 100)]]


@research_mcp.tool
def search_news(
    query: str,
    limit: int = 20,
    when: Optional[str] = None,
    lang: str = "en",
    country: str = "US",
) -> List[Dict[str, Any]]:
    """
    Search current news with Google News, newest first.

    Args:
        query: Words to search for. Quotes, "site:bbc.com" and "intitle:" work.
        limit: Maximum articles (default 20, max 100).
        when: Keep recent articles only: "1h", "1d" or "7d". None for all.
        lang: Language code, for example "en", "de", "fr".
        country: Country code for the edition, for example "US", "GB", "DE".

    Returns:
        List of articles with 'title', 'source', 'publisher_site', 'published'
        (UTC time) and 'link'. The link is a Google News redirect that opens
        the article; the publisher name is in 'source'.
    """
    text = query.strip()
    if when:
        text = f"{text} when:{when.strip()}"
    return _news("/search", text, limit, lang, country)


@research_mcp.tool
def get_news_topic(topic: str = "WORLD", limit: int = 20, lang: str = "en", country: str = "US") -> List[Dict[str, Any]]:
    """
    Read the top news for one topic.

    Args:
        topic: WORLD, NATION, BUSINESS, TECHNOLOGY, ENTERTAINMENT, SPORTS,
            SCIENCE or HEALTH (default WORLD).
        limit: Maximum articles (default 20, max 100).
        lang: Language code, for example "en", "de", "fr".
        country: Country code for the edition, for example "US", "GB", "DE".

    Returns:
        List of articles with 'title', 'source', 'publisher_site', 'published'
        and 'link', the same shape as search_news.
    """
    name = topic.strip().upper()
    if name not in NEWS_TOPICS:
        raise ValueError(f"Unknown topic '{topic}'. Use one of: {', '.join(NEWS_TOPICS)}.")
    return _news(f"/headlines/section/topic/{name}", None, limit, lang, country)


# --------------------------------------------------------------------------- #
# Wikipedia
# --------------------------------------------------------------------------- #

@research_mcp.tool
def search_wikipedia(query: str, limit: int = 10, lang: str = "en") -> List[Dict[str, Any]]:
    """
    Search Wikipedia articles.

    Args:
        query: Words to search for.
        limit: Maximum articles (default 10, max 50).
        lang: Language code, for example "en", "de", "fr".

    Returns:
        List of articles with 'title', 'snippet', 'words' and 'url'.
    """
    data = fetch_json(
        WIKI.format(lang=lang),
        params={
            "action": "query",
            "list": "search",
            "srsearch": query,
            "srlimit": clamp(limit, 1, 50),
            "format": "json",
        },
        headers=WIKI_HEADERS,
        name="Wikipedia",
    )
    return [
        {
            "title": hit.get("title"),
            "snippet": _text(hit.get("snippet")),
            "words": hit.get("wordcount"),
            "url": f"https://{lang}.wikipedia.org/wiki/{str(hit.get('title', '')).replace(' ', '_')}",
        }
        for hit in data.get("query", {}).get("search", [])
    ]


@research_mcp.tool
def get_wikipedia_page(title: str, lang: str = "en", max_chars: int = 20000) -> Dict[str, Any]:
    """
    Read one Wikipedia article as plain text.

    Args:
        title: Article title ("Python (programming language)").
        lang: Language code, for example "en".
        max_chars: Cut the text at this length (default 20000).

    Returns:
        Dict with 'title', 'summary', 'text', 'url' and 'truncated'.
    """
    data = fetch_json(
        WIKI.format(lang=lang),
        params={
            "action": "query",
            "prop": "extracts",
            "explaintext": "1",
            "redirects": "1",
            "titles": title,
            "format": "json",
        },
        headers=WIKI_HEADERS,
        name="Wikipedia",
    )
    pages = (data.get("query", {}) or {}).get("pages", {}) or {}
    page = next(iter(pages.values()), {})
    text = page.get("extract") or ""
    if not text:
        raise RuntimeError(f'Wikipedia has no article called "{title}". Check the title with search_wikipedia.')

    limit = max(500, int(max_chars))
    return {
        "title": page.get("title", title),
        "summary": text.split("\n")[0][:1000],
        "text": text[:limit],
        "url": f"https://{lang}.wikipedia.org/wiki/{str(page.get('title', title)).replace(' ', '_')}",
        "truncated": len(text) > limit,
    }


# --------------------------------------------------------------------------- #
# arXiv
# --------------------------------------------------------------------------- #

def _entry(block: str) -> Dict[str, Any]:
    def tag(name: str) -> str:
        match = re.search(rf"<{name}[^>]*>(.*?)</{name}>", block, re.S)
        return _text(match.group(1)) if match else ""

    link = re.search(r'<id>(.*?)</id>', block, re.S)
    abs_url = link.group(1).strip() if link else ""
    paper_id = re.sub(r"v\d+$", "", abs_url.rsplit("/", 1)[-1])
    return {
        "id": paper_id,
        "title": tag("title"),
        "abstract": tag("summary"),
        "authors": [_text(name) for name in re.findall(r"<name>(.*?)</name>", block, re.S)],
        "published": tag("published")[:10],
        "updated": tag("updated")[:10],
        "categories": re.findall(r'<category[^>]*term="([^"]+)"', block),
        "url": abs_url,
        "pdf": f"https://arxiv.org/pdf/{paper_id}" if paper_id else "",
    }


def _arxiv(params: Dict[str, Any]) -> List[Dict[str, Any]]:
    response = fetch(ARXIV, params=params, timeout=40)
    if response.status_code != 200:
        raise RuntimeError(f"arXiv returned HTTP {response.status_code}: {response.text[:200]}")
    return [_entry(block) for block in re.findall(r"<entry>(.*?)</entry>", response.text, re.S)]


@research_mcp.tool
def search_arxiv(query: str, limit: int = 20, sort: str = "relevance") -> List[Dict[str, Any]]:
    """
    Search arXiv papers.

    Args:
        query: Words, or a field query like 'au:LeCun' or 'ti:transformer'.
        limit: Maximum papers (default 20, max 100).
        sort: "relevance" (default) or "date" (newest first).

    Returns:
        List of papers with 'id', 'title', 'abstract', 'authors', 'published',
        'categories', 'url' and 'pdf'.
    """
    order = "submittedDate" if sort == "date" else "relevance"
    return _arxiv(
        {
            "search_query": f"all:{query}" if ":" not in query else query,
            "start": 0,
            "max_results": clamp(limit, 1, 100),
            "sortBy": order,
            "sortOrder": "descending",
        }
    )


@research_mcp.tool
def get_arxiv_paper(paper_id: str) -> Dict[str, Any]:
    """
    Read one arXiv paper's metadata and abstract.

    Args:
        paper_id: arXiv id ("2401.12345") or the abs/pdf URL.

    Returns:
        Dict with 'id', 'title', 'abstract', 'authors', 'published',
        'updated', 'categories', 'url' and 'pdf'.
    """
    match = re.search(r"(\d{4}\.\d{4,5}|\w+/\d{7})", paper_id)
    if not match:
        raise ValueError("Give an arXiv id like 2401.12345 or the paper URL.")
    papers = _arxiv({"id_list": match.group(1), "max_results": 1})
    if not papers:
        raise RuntimeError(f"arXiv has no paper {match.group(1)}.")
    return papers[0]


if __name__ == "__main__":
    research_mcp.run()
