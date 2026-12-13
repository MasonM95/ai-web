"""
Instagram public data tools for MCP (Model Context Protocol).

Free, keyless and login-free. A logged-out visitor sees only Instagram's
preview tags, and that is what these tools read:

* ``og:title``       - "NASA on Instagram: \"caption\"" for a post, or
                       "NASA (@nasa) • Instagram photos and videos" for a profile.
* ``og:description`` - "1M likes, 6,110 comments - nasa on December 7, 2026"
                       for a post, or "104M Followers, 96 Following, 5,049 Posts"
                       for a profile.
* ``og:image``       - the preview picture.

Instagram's old JSON endpoints (``?__a=1``, ``web_profile_info``) now answer
errors or an empty body to a logged-out client, so this module does not use
them.

What is public this way: profile name, follower, following and post counts,
profile picture, and every post's caption, likes, comments and date. Counts
above 10,000 are rounded ("104M"), the way Instagram prints them. Bio text,
follower lists, stories and hashtag feeds need a login, so they are out of
scope.

Instagram rate-limits one IP near 200 requests per hour; keep the volume low.
"""

from __future__ import annotations

import os
import re
from typing import Any, Dict, List, Optional

os.environ.setdefault("FASTMCP_LOG_LEVEL", "INFO")

from fastmcp import FastMCP

from common.http import clamp, fetch, meta_tags

ig_mcp = FastMCP(name="InstagramPublic")

WEB = "https://www.instagram.com"


def _page(url: str) -> str:
    """Fetch a public Instagram page, and say clearly when it is walled."""
    response = fetch(url, timeout=30)
    if response.status_code != 200:
        raise RuntimeError(f"Instagram returned HTTP {response.status_code} for {url}")
    html = response.text or ""
    if "og:description" not in html:
        raise RuntimeError(
            "Instagram returned no preview data. The account may not exist, or Instagram showed its login wall."
        )
    return html


def _to_int(text: str) -> Optional[int]:
    """Turn '1.2M' or '4,967' into a number."""
    match = re.fullmatch(r"([\d.,]+)\s*([KMB]?)", text.strip().upper())
    if not match:
        return None
    number = float(match.group(1).replace(",", ""))
    scale = {"": 1, "K": 1_000, "M": 1_000_000, "B": 1_000_000_000}[match.group(2)]
    return int(number * scale)


def _counts(text: str) -> Dict[str, Optional[int]]:
    """Read '1.2M Followers, 200 Following, 3,000 Posts' or a like line."""
    out: Dict[str, Optional[int]] = {}
    for label, key in (
        ("Followers", "followers"),
        ("Following", "following"),
        ("Posts", "posts"),
        ("likes", "likes"),
        ("comments", "comments"),
    ):
        match = re.search(r"([\d.,]+[KMB]?)\s+" + label, text, re.I)
        if match:
            out[key] = _to_int(match.group(1))
    return out


def _handle(username: str) -> str:
    handle = username.strip().lstrip("@").rstrip("/")
    for prefix in ("https://www.instagram.com/", "https://instagram.com/"):
        handle = handle.replace(prefix, "")
    return handle.split("?")[0].split("/")[0]


def _shortcode(value: str) -> str:
    match = re.search(r"/(?:p|reel|reels|tv)/([A-Za-z0-9_-]+)", value)
    return match.group(1) if match else value.strip().rstrip("/").split("/")[-1].split("?")[0]


@ig_mcp.tool
def get_profile(username: str) -> Dict[str, Any]:
    """
    Read a public Instagram profile.

    Args:
        username: Handle ("nasa") or the full profile URL.

    Returns:
        Dict with 'username', 'name', 'followers', 'following', 'posts',
        'profile_pic', 'url' and 'source'. Counts are rounded the way
        Instagram prints them; a bio needs a login and is not returned.
    """
    handle = _handle(username)
    if not handle:
        raise ValueError("Give an Instagram username or profile URL.")

    url = f"{WEB}/{handle}/"
    meta = meta_tags(_page(url))
    description = meta.get("og:description", "")
    profile: Dict[str, Any] = {
        "username": handle,
        "url": url,
        # "NASA (@nasa) • Instagram photos and videos"
        "name": re.sub(r"\s*\(@[^)]+\).*$", "", meta.get("og:title", "")).strip() or None,
        "profile_pic": meta.get("og:image"),
        "summary": description,
        "source": "preview",
    }
    profile.update(_counts(description))
    return profile


@ig_mcp.tool
def get_profile_posts(username: str, limit: int = 12, with_details: bool = False) -> List[Dict[str, Any]]:
    """
    List the recent posts of a public Instagram profile.

    Args:
        username: Handle ("nasa") or the full profile URL.
        limit: Maximum posts to return (default 12, max 12).
        with_details: Open each post too, for caption, likes and comments.
                      This costs one extra request per post.

    Returns:
        List of posts with 'shortcode' and 'url', plus 'caption', 'likes',
        'comments' and 'image' when with_details is true.
    """
    handle = _handle(username)
    if not handle:
        raise ValueError("Give an Instagram username or profile URL.")

    html = _page(f"{WEB}/{handle}/")
    shortcodes: List[str] = []
    for code in re.findall(r"/(?:p|reel)/([A-Za-z0-9_-]{6,})/", html):
        if code not in shortcodes:
            shortcodes.append(code)
    if not shortcodes:
        raise RuntimeError(f"No post links on the profile page of @{handle}. The account may be private.")

    posts: List[Dict[str, Any]] = []
    for code in shortcodes[: clamp(limit, 1, 12)]:
        post: Dict[str, Any] = {"shortcode": code, "url": f"{WEB}/p/{code}/", "author": handle}
        if with_details:
            try:
                post.update({k: v for k, v in get_post(code).items() if k not in ("shortcode", "url", "source")})
            except Exception as exc:  # noqa: BLE001 - the link alone is still useful
                post["error"] = str(exc)
        posts.append(post)
    return posts


@ig_mcp.tool
def get_post(post_url_or_shortcode: str) -> Dict[str, Any]:
    """
    Read one public Instagram post or reel.

    Args:
        post_url_or_shortcode: Post URL ("https://www.instagram.com/p/ABC123/")
            or just the shortcode ("ABC123").

    Returns:
        Dict with 'shortcode', 'url', 'author', 'caption', 'likes',
        'comments', 'date', 'image', 'video', 'is_video' and 'source'.
    """
    shortcode = _shortcode(post_url_or_shortcode)
    if not shortcode:
        raise ValueError("Give an Instagram post URL or shortcode.")

    url = f"{WEB}/p/{shortcode}/"
    meta = meta_tags(_page(url))
    description = meta.get("og:description", "")
    title = meta.get("og:title", "")

    # '1,234 likes, 56 comments - nasa on March 3, 2026: "text"'
    author = re.search(r"-\s*([\w.]+)\s+on\s", description)
    date = re.search(r"\bon\s+([A-Z][a-z]+ \d{1,2}, \d{4})", description)
    caption = re.sub(r'^.*?:\s*"', "", description, count=1).rstrip('"').strip()
    if caption == description:
        caption = re.sub(r'^.*?:\s*"', "", title, count=1).rstrip('"').strip()

    post: Dict[str, Any] = {
        "shortcode": shortcode,
        "url": url,
        "author": author.group(1) if author else None,
        "caption": caption[:8000],
        "date": date.group(1) if date else None,
        "image": meta.get("og:image"),
        "video": meta.get("og:video"),
        "is_video": bool(meta.get("og:video")),
        "source": "preview",
    }
    post.update(_counts(description))
    if not post["caption"] and not post["image"]:
        raise RuntimeError(f"Instagram returned no data for {shortcode}. The post may be gone or private.")
    return post


if __name__ == "__main__":
    ig_mcp.run()
