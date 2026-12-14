"""
Bluesky public tools for MCP (Model Context Protocol).

Free and keyless through the public AppView at api.bsky.app. Only public
data is returned: posts, profiles and counts. Private accounts and
logged-in timelines need a session, so they are out of scope.
"""

from __future__ import annotations

import os
import re
from typing import Any, Dict, List

os.environ.setdefault("FASTMCP_LOG_LEVEL", "INFO")

from fastmcp import FastMCP

from common.http import clamp, fetch_json, page_slice

bsky_mcp = FastMCP(name="BlueskyPublic")

# public.api.bsky.app answers 403 for searchPosts from some networks;
# api.bsky.app serves every public read endpoint without a key.
API = "https://api.bsky.app/xrpc"
SITE = "https://bsky.app"


def _handle(value: str) -> str:
    handle = value.strip().lstrip("@").rstrip("/")
    match = re.search(r"bsky\.app/profile/([^/?#]+)", handle)
    return match.group(1) if match else handle.split("/")[0]


def _url(uri: str, handle: str) -> str:
    return f"{SITE}/profile/{handle}/post/{uri.rsplit('/', 1)[-1]}"


def _post(post: Dict[str, Any]) -> Dict[str, Any]:
    record = post.get("record") or {}
    author = post.get("author") or {}
    embed = post.get("embed") or {}
    images = [img.get("thumb") for img in (embed.get("images") or []) if img.get("thumb")]
    return {
        "url": _url(post.get("uri", ""), author.get("handle", "")),
        "uri": post.get("uri"),
        "author": author.get("handle"),
        "name": author.get("displayName"),
        "text": (record.get("text") or "")[:3000],
        "created": record.get("createdAt") or post.get("indexedAt"),
        "likes": post.get("likeCount"),
        "reposts": post.get("repostCount"),
        "replies": post.get("replyCount"),
        "langs": record.get("langs") or [],
        "images": images,
    }


def _get(method: str, **params: Any) -> Dict[str, Any]:
    return fetch_json(f"{API}/{method}", params=params, name="Bluesky")


@bsky_mcp.tool
def search_posts(
    query: str,
    limit: int = 25,
    sort: str = "latest",
    offset: int = 0,
) -> List[Dict[str, Any]]:
    """
    Search public Bluesky posts.

    Args:
        query: Words to find. Plain text, or a hashtag like "#ai".
        limit: Maximum posts (default 25, max 100).
        sort: "latest" (default) or "top" for the most liked.
        offset: Number of posts to skip, for the next page (default 0).

    Returns:
        List of posts with 'url', 'uri', 'author', 'name', 'text',
        'created', 'likes', 'reposts', 'replies', 'langs' and 'images'.
    """
    query = query.strip()
    if not query:
        raise ValueError("Give words to search for.")
    if sort not in ("latest", "top"):
        raise ValueError("sort must be 'latest' or 'top'.")

    offset = clamp(offset, 0, 100)
    data = _get("app.bsky.feed.searchPosts", q=query, limit=clamp(offset + limit, 1, 100), sort=sort)
    return page_slice([_post(post) for post in data.get("posts", [])], offset, clamp(limit, 1, 100))


@bsky_mcp.tool
def search_people(query: str, limit: int = 10, offset: int = 0) -> List[Dict[str, Any]]:
    """
    Find public Bluesky accounts by name or handle.

    Args:
        query: Words to find ("climate scientist").
        limit: Maximum profiles (default 10, max 25).
        offset: Number of profiles to skip (default 0).

    Returns:
        List of profiles with 'did', 'handle', 'name', 'description' and
        'avatar'. Use ``get_posts`` to read one account's posts.
    """
    query = query.strip()
    if not query:
        raise ValueError("Give words to search for.")

    offset = clamp(offset, 0, 25)
    data = _get("app.bsky.actor.searchActors", q=query, limit=clamp(offset + limit, 1, 25))
    profiles = [
        {
            "did": actor.get("did"),
            "handle": actor.get("handle"),
            "name": actor.get("displayName"),
            "description": (actor.get("description") or "")[:300],
            "avatar": actor.get("avatar"),
        }
        for actor in data.get("actors", [])
    ]
    return page_slice(profiles, offset, clamp(limit, 1, 25))


@bsky_mcp.tool
def get_profile(handle: str) -> Dict[str, Any]:
    """
    Read a public Bluesky profile.

    Args:
        handle: "bsky.app", "@bsky.app" or a full profile URL.

    Returns:
        Dict with 'did', 'handle', 'name', 'description', 'followers',
        'follows', 'posts', 'created', 'avatar' and 'banner'.
    """
    actor = _handle(handle)
    if not actor:
        raise ValueError("Give a Bluesky handle or profile URL.")

    data = _get("app.bsky.actor.getProfile", actor=actor)
    return {
        "did": data.get("did"),
        "handle": data.get("handle"),
        "name": data.get("displayName"),
        "description": (data.get("description") or "")[:2000],
        "followers": data.get("followersCount"),
        "follows": data.get("followsCount"),
        "posts": data.get("postsCount"),
        "created": data.get("createdAt"),
        "avatar": data.get("avatar"),
        "banner": data.get("banner"),
    }


@bsky_mcp.tool
def get_posts(handle: str, limit: int = 20, offset: int = 0) -> List[Dict[str, Any]]:
    """
    List the recent posts of a public Bluesky account.

    Args:
        handle: "bsky.app", "@bsky.app" or a full profile URL.
        limit: Maximum posts (default 20, max 50).
        offset: Number of posts to skip (default 0). Bluesky caps this feed at
                50 posts, so larger offsets return an empty list.

    Returns:
        List of posts in the same shape as ``search_posts``, plus
        'reposted' true when the account shared someone else's post.
    """
    actor = _handle(handle)
    if not actor:
        raise ValueError("Give a Bluesky handle or profile URL.")

    offset = clamp(offset, 0, 50)
    data = _get(
        "app.bsky.feed.getAuthorFeed",
        actor=actor,
        limit=clamp(offset + limit, 1, 50),
        filter="posts_no_replies",
    )
    posts: List[Dict[str, Any]] = []
    for item in data.get("feed", []):
        post = _post(item.get("post") or {})
        post["reposted"] = bool(item.get("reason"))
        posts.append(post)
    return page_slice(posts, offset, clamp(limit, 1, 50))


if __name__ == "__main__":
    bsky_mcp.run()
