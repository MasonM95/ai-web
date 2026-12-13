"""
Reddit search and comment tools for MCP (Model Context Protocol).

Reddit now blocks unauthenticated ``.json`` endpoints (HTTP 403) and requires
OAuth for its API. This module uses free, keyless archives instead:

1. **PullPush** - https://api.pullpush.io - submissions and comments, works well,
   but responses can take 10-15 seconds.
2. **Arctic Shift** - https://arctic-shift.photon-reddit.com - archive API, fast
   on post lookups, sometimes busy on comment search.
3. **Reddit JSON** - tried last; usually blocked.

Results are normalised, so every tool returns the same fields whatever the
source. The archives lag behind Reddit itself, sometimes by months, so very
new posts can have no comments yet.
"""

from __future__ import annotations

import os
import re
from datetime import datetime, timezone
from typing import Any, Callable, Dict, List, Optional

os.environ.setdefault("FASTMCP_LOG_LEVEL", "INFO")

from fastmcp import FastMCP

from common.http import clamp, fetch

reddit_mcp = FastMCP(name="RedditScraper")

PULLPUSH = "https://api.pullpush.io/reddit/search"
ARCTIC = "https://arctic-shift.photon-reddit.com/api"


def _iso(timestamp: Any) -> Optional[str]:
    try:
        return datetime.fromtimestamp(float(timestamp), tz=timezone.utc).isoformat()
    except (TypeError, ValueError):
        return None


def _permalink(value: Optional[str], subreddit: Optional[str] = None, post_id: Optional[str] = None) -> str:
    if value and value.startswith("/"):
        return "https://www.reddit.com" + value
    if value and value.startswith("http"):
        return value
    if post_id:
        prefix = f"/r/{subreddit}" if subreddit else ""
        return f"https://www.reddit.com{prefix}/comments/{post_id}"
    return ""


def _post(data: Dict[str, Any]) -> Dict[str, Any]:
    """Normalise a submission from any source."""
    subreddit = data.get("subreddit")
    post_id = data.get("id")
    return {
        "id": post_id,
        "title": data.get("title"),
        "author": data.get("author"),
        "subreddit": subreddit,
        "score": data.get("score"),
        "upvote_ratio": data.get("upvote_ratio"),
        "num_comments": data.get("num_comments"),
        "created_utc": _iso(data.get("created_utc")),
        "url": _permalink(data.get("permalink"), subreddit, post_id),
        "link_url": data.get("url"),
        "is_self": data.get("is_self"),
        "flair": data.get("link_flair_text"),
        "over_18": data.get("over_18"),
        "selftext": (data.get("selftext") or "")[:8000],
    }


def _comment(data: Dict[str, Any]) -> Dict[str, Any]:
    """Normalise a comment from any source."""
    return {
        "id": data.get("id"),
        "author": data.get("author"),
        "body": (data.get("body") or "")[:8000],
        "score": data.get("score"),
        "created_utc": _iso(data.get("created_utc")),
        "parent_id": data.get("parent_id"),
        "link_id": data.get("link_id"),
        "subreddit": data.get("subreddit"),
        "permalink": _permalink(data.get("permalink")),
    }


def _pullpush(kind: str, params: Dict[str, Any]) -> List[Dict[str, Any]]:
    response = fetch(f"{PULLPUSH}/{kind}/", params=params, timeout=60)
    if response.status_code != 200:
        raise RuntimeError(f"PullPush returned HTTP {response.status_code}")
    return response.json().get("data", []) or []


def _arctic(path: str, params: Dict[str, Any]) -> List[Dict[str, Any]]:
    response = fetch(f"{ARCTIC}/{path}", params=params, timeout=60)
    if response.status_code != 200:
        raise RuntimeError(f"Arctic Shift returned HTTP {response.status_code}: {response.text[:120]}")
    payload = response.json()
    return (payload.get("data") if isinstance(payload, dict) else payload) or []


def _reddit_json(path: str, params: Optional[Dict[str, Any]] = None) -> Any:
    response = fetch(f"https://www.reddit.com{path}", params=params or {}, timeout=25)
    if response.status_code != 200 or not response.text.lstrip().startswith(("[", "{")):
        raise RuntimeError(f"Reddit JSON blocked (HTTP {response.status_code})")
    return response.json()


def _attempt(source: Callable[..., List[Dict[str, Any]]], *args: Any) -> List[Dict[str, Any]]:
    """Call an archive. A failure means 'no rows', never an exception."""
    try:
        return source(*args) or []
    except Exception:  # noqa: BLE001 - the caller tries the next archive
        return []


def _first(source: Callable[..., Any], *args: Any) -> Any:
    """Call a lookup source and return its first result, or None."""
    rows = _attempt(source, *args)
    return rows[0] if rows else None


def _post_id(value: str) -> str:
    """Return a bare post id from an id, a ``t3_...`` thing id or a full URL."""
    text = (value or "").strip()
    match = re.search(r"/comments/([A-Za-z0-9]+)", text)
    if match:
        return match.group(1)
    text = re.sub(r"^t[13]_", "", text.split("?")[0].rstrip("/"), flags=re.I)
    return text.rsplit("/", 1)[-1]


@reddit_mcp.tool
def search_posts(
    query: str,
    subreddit: Optional[str] = None,
    limit: int = 25,
    sort: str = "desc",
    after: Optional[str] = None,
    before: Optional[str] = None,
) -> List[Dict[str, Any]]:
    """
    Search Reddit posts by keyword.

    Args:
        query: Words to search for in titles and text.
        subreddit: Limit to one subreddit, for example "python".
        limit: Maximum posts to return (default 25, max 100).
        sort: "desc" (newest first, default) or "asc".
        after: Only posts newer than this UTC date, for example "2025-01-01".
        before: Only posts older than this UTC date.

    Returns:
        List of posts with 'id', 'title', 'author', 'subreddit', 'score',
        'num_comments', 'created_utc', 'url', 'link_url' and 'selftext'.
    """
    limit = clamp(limit, 1, 100)
    params: Dict[str, Any] = {"q": query, "size": limit, "sort": sort, "sort_type": "created_utc"}
    if subreddit:
        params["subreddit"] = subreddit
    if after:
        params["after"] = after
    if before:
        params["before"] = before

    posts = _attempt(_pullpush, "submission", params)
    if not posts:
        if not subreddit:
            raise RuntimeError(
                "PullPush failed and Arctic Shift needs a subreddit for keyword search. Pass subreddit=."
            )
        posts = _arctic("posts/search", {"query": query, "limit": limit, "sort": sort, "subreddit": subreddit})
    return [_post(item) for item in posts][:limit]


@reddit_mcp.tool
def get_subreddit_posts(
    subreddit: str,
    limit: int = 25,
    sort: str = "new",
    after: Optional[str] = None,
) -> List[Dict[str, Any]]:
    """
    List the newest posts of a subreddit.

    Args:
        subreddit: Subreddit name without "r/", for example "python".
        limit: Maximum posts to return (default 25, max 100).
        sort: "new" (default), "top" or "asc".
        after: Only posts newer than this UTC date, for example "2025-01-01".

    Returns:
        List of posts in the same shape as ``search_posts``.
    """
    subreddit = subreddit.replace("r/", "").strip()
    limit = clamp(limit, 1, 100)
    params: Dict[str, Any] = {"subreddit": subreddit, "size": limit, "sort": "desc", "sort_type": "created_utc"}
    if after:
        params["after"] = after

    posts = _attempt(_pullpush, "submission", params) or _arctic(
        "posts/search", {"subreddit": subreddit, "limit": limit, "sort": "desc", **({"after": after} if after else {})}
    )
    normalised = [_post(item) for item in posts]
    if sort == "top":
        normalised.sort(key=lambda post: post.get("score") or 0, reverse=True)
    return normalised[:limit]


@reddit_mcp.tool
def get_post(post_id_or_url: str, include_comments: bool = False, comment_limit: int = 50) -> Dict[str, Any]:
    """
    Get one Reddit post, optionally with its comments.

    Args:
        post_id_or_url: Post id ("1abc23") or the full reddit.com URL.
        include_comments: Add the comment thread to the result.
        comment_limit: Maximum comments when include_comments is true.

    Returns:
        Post dict, plus 'comments' when asked for.
    """
    post_id = _post_id(post_id_or_url)

    row = (
        _first(_pullpush, "submission", {"ids": post_id, "size": 1})
        or _first(_arctic, "posts/ids", {"ids": post_id})
        or _first(lambda path, params: [_reddit_json(path, params)[0]["data"]["children"][0]["data"]], f"/comments/{post_id}.json", {"limit": 1})
    )
    if not row:
        raise RuntimeError(f"Post {post_id} was not found in PullPush, Arctic Shift or Reddit.")

    post = _post(row)
    if include_comments:
        try:
            post["comments"] = get_comments(post_id, limit=comment_limit)
        except Exception as exc:  # noqa: BLE001 - the post alone is still useful
            post["comments_error"] = str(exc)
    return post


@reddit_mcp.tool
def get_comments(post_id_or_url: str, limit: int = 100, sort: str = "asc") -> List[Dict[str, Any]]:
    """
    Get the comments of a Reddit post.

    Args:
        post_id_or_url: Post id ("1abc23") or the full reddit.com URL.
        limit: Maximum comments to return (default 100, max 500).
        sort: "asc" (oldest first, default) or "desc".

    Returns:
        List of comments with 'id', 'author', 'body', 'score', 'created_utc',
        'parent_id', 'link_id', 'subreddit' and 'permalink'.
    """
    post_id = _post_id(post_id_or_url)
    limit = clamp(limit, 1, 500)
    link_id = f"t3_{post_id}"

    comments = (
        _attempt(_pullpush, "comment", {"link_id": link_id, "size": min(limit, 100), "sort": sort})
        or _attempt(_arctic, "comments/search", {"link_id": link_id, "limit": limit, "sort": sort})
        or _attempt(_reddit_comments, post_id, limit)
    )
    if not comments:
        raise RuntimeError(
            f"No comments found for post {post_id}. The post may have no comments, or it is newer "
            "than the PullPush and Arctic Shift archives."
        )
    return [_comment(item) for item in comments][:limit]


def _reddit_comments(post_id: str, limit: int) -> List[Dict[str, Any]]:
    """Read the public comment tree from reddit.com (often blocked)."""
    data = _reddit_json(f"/comments/{post_id}.json", {"limit": limit})
    flat: List[Dict[str, Any]] = []

    def walk(node: Any) -> None:
        if not isinstance(node, dict):
            return
        if node.get("kind") == "t1":
            flat.append(node["data"])
        for child in ((node.get("data") or {}).get("replies") or {}).get("data", {}).get("children", []):
            walk(child)

    for child in data[1]["data"]["children"]:
        walk(child)
    return flat


@reddit_mcp.tool
def search_comments(
    query: str,
    subreddit: Optional[str] = None,
    link_id: Optional[str] = None,
    limit: int = 25,
    sort: str = "desc",
) -> List[Dict[str, Any]]:
    """
    Search Reddit comments by keyword.

    Args:
        query: Words to search for inside comment bodies.
        subreddit: Limit to one subreddit.
        link_id: Limit to one post (post id or URL).
        limit: Maximum comments to return (default 25, max 100).
        sort: "desc" (newest first, default) or "asc".

    Returns:
        List of comments in the same shape as ``get_comments``.
    """
    limit = clamp(limit, 1, 100)
    params: Dict[str, Any] = {"q": query, "size": limit, "sort": sort}
    if subreddit:
        params["subreddit"] = subreddit.replace("r/", "").strip()
    if link_id:
        params["link_id"] = f"t3_{_post_id(link_id)}"

    comments = _attempt(_pullpush, "comment", params)
    if not comments:
        raise RuntimeError("No comments matched. PullPush needs a subreddit or a link_id for body search.")
    return [_comment(item) for item in comments][:limit]


if __name__ == "__main__":
    reddit_mcp.run()
