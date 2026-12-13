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
import re
from html import unescape
from typing import Any, Dict, List, Optional
from urllib.parse import urljoin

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
):
    """
    GET/POST a URL and return the response object.

    Returns an object with ``.status_code``, ``.text``, ``.content``,
    ``.headers`` and ``.json()``, so callers do not care which client was used.
    """
    merged = dict(DEFAULT_HEADERS)
    merged.update(headers or {})

    last_error: Optional[Exception] = None
    for attempt in range(retries + 1):
        try:
            if _stealth is not None:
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
                import time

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
