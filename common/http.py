"""
Shared HTTP helpers for the AI Web Tools Suite.

All helpers are free: no API keys, no paid proxy. Requests go out through
``curl_cffi`` with a Chrome TLS fingerprint when it is installed, because
plain ``requests`` is blocked by several sites (DuckDuckGo, Reddit, eBay).
If ``curl_cffi`` is missing the code falls back to ``requests``.
"""

from __future__ import annotations

import base64
import json as _json
import os
import re
import time
from html import unescape
from typing import Any, Dict, List, Optional, Sequence
from urllib.parse import urljoin, urlparse

import requests

try:  # optional, much better success rate against bot checks
    from curl_cffi import requests as _stealth
except ImportError:  # pragma: no cover - fallback path
    _stealth = None

USER_AGENT = (
    "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 "
    "(KHTML, like Gecko) Chrome/131.0.0.0 Safari/537.36"
)

DEFAULT_HEADERS = {
    "User-Agent": USER_AGENT,
    "Accept": "text/html,application/xhtml+xml,application/xml;q=0.9,*/*;q=0.8",
    "Accept-Language": "en-US,en;q=0.9",
}

STEALTH_AVAILABLE = _stealth is not None


def fetch(
    url: str,
    *,
    params: Optional[Dict[str, Any]] = None,
    data: Optional[Dict[str, Any]] = None,
    json: Optional[Any] = None,
    headers: Optional[Dict[str, str]] = None,
    method: str = "GET",
    timeout: int = 30,
    retries: int = 2,
    impersonate: str = "chrome",
    stealth: bool = True,
):
    """
    GET/POST a URL and return the response object.

    Set ``stealth=False`` to use plain ``requests``; some hosts (the Wayback
    Machine) treat the Chrome fingerprint as bot traffic.

    Returns an object with ``.status_code``, ``.text``, ``.content``,
    ``.headers`` and ``.json()``, so callers do not care which client was used.
    """
    merged = dict(DEFAULT_HEADERS)
    merged.update(headers or {})

    last_error: Optional[Exception] = None
    for attempt in range(retries + 1):
        try:
            if _stealth is not None and stealth:
                return _stealth.request(
                    method,
                    url,
                    params=params,
                    data=data,
                    json=json,
                    headers=merged,
                    timeout=timeout,
                    impersonate=impersonate,
                    allow_redirects=True,
                )
            return requests.request(
                method,
                url,
                params=params,
                data=data,
                json=json,
                headers=merged,
                timeout=timeout,
                allow_redirects=True,
            )
        except Exception as exc:  # noqa: BLE001 - network errors of any client
            last_error = exc
            if attempt < retries:
                time.sleep(1.5 * (attempt + 1))

    raise RuntimeError(f"Request failed for {url}: {last_error}")


def fetch_json(url: str, *, name: str = "Site", **kwargs: Any) -> Any:
    """GET a URL and return its JSON, or raise with a short, clear message."""
    response = fetch(url, **kwargs)
    if response.status_code != 200:
        raise RuntimeError(f"{name} returned HTTP {response.status_code}: {response.text[:200]}")
    try:
        return response.json()
    except ValueError:
        raise RuntimeError(f"{name} did not return JSON: {response.text[:200]}") from None


def clamp(value: Any, low: int, high: int) -> int:
    """Keep a user-supplied number inside a safe range."""
    return max(low, min(int(value), high))


_TAG_RE = re.compile(r"<[^>]+>")
_SCRIPT_RE = re.compile(r"<(script|style)\b.*?</\1>", re.S | re.I)
_SPACE_RE = re.compile(r"[ \t\r\f\v]+")
_BLANK_RE = re.compile(r"\n{3,}")


def strip_tags(html: str, *, keep_newlines: bool = False) -> str:
    """Remove markup and return readable text."""
    if not html:
        return ""
    text = _SCRIPT_RE.sub(" ", html)
    text = re.sub(r"<br\s*/?>", "\n", text, flags=re.I)
    text = re.sub(r"</(p|div|li|h[1-6]|tr)>", "\n", text, flags=re.I)
    text = _SPACE_RE.sub(" ", unescape(_TAG_RE.sub(" ", text)))
    if not keep_newlines:
        return text.strip()
    text = "\n".join(line.strip() for line in text.splitlines())
    return _BLANK_RE.sub("\n\n", text).strip()


def absolutize(base: str, href: str) -> str:
    """Turn a relative link into a full URL."""
    if not href:
        return ""
    if href.startswith("//"):
        return "https:" + href
    return urljoin(base, href)


def json_ld_blocks(html: str) -> List[Any]:
    """Return every parsed ``application/ld+json`` block found in the page."""
    out: List[Any] = []
    for match in re.finditer(
        r'<script[^>]+type=["\']application/ld\+json["\'][^>]*>(.*?)</script>',
        html,
        re.S | re.I,
    ):
        try:
            out.append(_json.loads(match.group(1).strip()))
        except ValueError:
            continue
    return out


def meta_tags(html: str) -> Dict[str, str]:
    """Collect ``<meta property/content>`` pairs into a dict."""
    out: Dict[str, str] = {}
    for match in re.finditer(r"<meta\s+([^>]+?)/?>", html, re.I):
        attrs = dict(
            (k.lower(), unescape(v))
            for k, v in re.findall(r'([\w:-]+)\s*=\s*["\'](.*?)["\']', match.group(1), re.S)
        )
        key = attrs.get("property") or attrs.get("name")
        content = attrs.get("content")
        if key and content and key not in out:
            out[key] = content
    return out


def to_number(text: Optional[str]) -> Optional[float]:
    """Parse ``'US $1,299.00'`` into ``1299.0``."""
    if not text:
        return None
    cleaned = re.sub(r"[^0-9.]", "", str(text).replace(",", ""))
    try:
        return float(cleaned)
    except ValueError:
        return None


def b64url(text: str) -> str:
    """Decode Bing's unpadded URL-safe base64 payload."""
    payload = text + "=" * (-len(text) % 4)
    try:
        return base64.urlsafe_b64decode(payload).decode("utf-8", "ignore")
    except (ValueError, UnicodeDecodeError):
        return ""


# --------------------------------------------------------------------------- #
# Pagination, robots.txt and the Wayback Machine
# --------------------------------------------------------------------------- #

def env_flag(name: str, default: bool = False) -> bool:
    """Read a true/false setting from the environment."""
    value = os.getenv(name)
    if value is None:
        return default
    return value.strip().lower() in ("1", "true", "yes", "on")


def page_slice(items: Sequence[Any], offset: int = 0, limit: Optional[int] = None) -> List[Any]:
    """Return one page of a list, for the ``offset`` argument of a tool."""
    start = max(0, int(offset))
    end = None if limit is None else start + max(0, int(limit))
    return list(items)[start:end]


_ROBOTS_CACHE: Dict[str, tuple[float, Optional[str]]] = {}
_ROBOTS_TTL = 3600


def _robots_text(origin: str) -> Optional[str]:
    """Download robots.txt for one origin, with a one hour cache."""
    cached = _ROBOTS_CACHE.get(origin)
    now = time.time()
    if cached and now - cached[0] < _ROBOTS_TTL:
        return cached[1]

    text: Optional[str] = None
    try:
        response = fetch(origin + "/robots.txt", timeout=5, retries=0)
        if response.status_code == 200:
            text = response.text
    except RuntimeError:  # a missing robots.txt means no rules
        text = None

    _ROBOTS_CACHE[origin] = (now, text)
    return text


def robots_allowed(url: str) -> bool:
    """True when robots.txt permits this URL, or when the check is disabled.

    Set ``RESPECT_ROBOTS=true`` in the environment to turn the check on.
    Longest matching Allow/Disallow rule wins; a failed download fails open.
    """
    if not env_flag("RESPECT_ROBOTS", False):
        return True

    parsed = urlparse(url)
    if parsed.scheme not in ("http", "https") or parsed.path == "/robots.txt":
        return True

    text = _robots_text(f"{parsed.scheme}://{parsed.netloc}")
    if not text:
        return True

    rules: List[tuple[str, bool]] = []
    applies = False
    for raw in text.splitlines():
        line = raw.split("#", 1)[0].strip()
        if not line or ":" not in line:
            continue
        key, value = (part.strip() for part in line.split(":", 1))
        key = key.lower()
        if key == "user-agent":
            agent = value.lower()
            applies = agent == "*" or "aiwebtools" in agent
        elif key in ("allow", "disallow") and applies and value:
            rules.append((value, key == "allow"))

    path = parsed.path or "/"
    best_length = -1
    allowed = True
    for prefix, allow in rules:
        if path.startswith(prefix) and len(prefix) >= best_length:
            best_length = len(prefix)
            allowed = allow
    return allowed


def ensure_allowed(url: str) -> None:
    """Raise a clear error when robots.txt blocks a page."""
    if not robots_allowed(url):
        raise RuntimeError(f"robots.txt does not allow reading {url}. Set RESPECT_ROBOTS=false to ignore it.")


WAYBACK_API = "https://archive.org/wayback/available"


def wayback_lookup(url: str, timestamp: str = "") -> Optional[Dict[str, str]]:
    """Find the closest Wayback Machine snapshot, or None."""
    params: Dict[str, Any] = {"url": url}
    if timestamp:
        params["timestamp"] = str(timestamp)
    try:
        data = fetch_json(WAYBACK_API, params=params, name="Wayback Machine", timeout=20)
    except RuntimeError:
        return None

    closest = ((data or {}).get("archived_snapshots") or {}).get("closest") or {}
    if not closest.get("available"):
        return None

    snapshot_url = str(closest.get("url") or "")
    if snapshot_url.startswith("http://web.archive.org"):
        snapshot_url = "https://" + snapshot_url.split("://", 1)[1]
    return {
        "url": snapshot_url,
        "raw_url": re.sub(r"/web/(\d+)/", r"/web/\1id_/", snapshot_url),
        "timestamp": str(closest.get("timestamp") or ""),
        "status": str(closest.get("status") or ""),
    }
