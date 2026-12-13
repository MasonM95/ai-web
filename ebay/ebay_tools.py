"""
eBay search and item tools for MCP (Model Context Protocol).

Two free paths, used in this order:

1. **Official Browse API** - free to use. It needs a free eBay developer
   account: set ``EBAY_CLIENT_ID`` and ``EBAY_CLIENT_SECRET`` in ``.env``.
   The default allowance is 5,000 calls per day and there is no charge.
2. **HTML scrape** - no key at all. eBay blocks many IP ranges and returns
   an "Error Page" with HTTP 403; the tool then reports that clearly and
   suggests path 1.

Set ``EBAY_SITE`` to pick the marketplace (ebay.com, ebay.co.uk, ebay.de,
ebay.ca, ebay.com.au). The default is ebay.com.
"""

from __future__ import annotations

import base64
import os
import re
import time
from typing import Any, Dict, List, Optional

os.environ.setdefault("FASTMCP_LOG_LEVEL", "INFO")

from fastmcp import FastMCP

from common.http import fetch, json_ld_blocks, strip_tags, to_number

ebay_mcp = FastMCP(name="EbayScraper")

SITES = {
    "ebay.com": "EBAY_US",
    "ebay.co.uk": "EBAY_GB",
    "ebay.de": "EBAY_DE",
    "ebay.ca": "EBAY_CA",
    "ebay.com.au": "EBAY_AU",
}

SORTS_HTML = {"relevance": "", "price_asc": "15", "price_desc": "16", "newest": "10", "ending_soon": "1"}
SORTS_API = {"relevance": "", "price_asc": "price", "price_desc": "-price", "newest": "newlyListed", "ending_soon": "endingSoonest"}
CONDITIONS_HTML = {"new": "1000", "used": "3000", "open_box": "1500", "refurbished": "2500"}
CONDITIONS_API = {"new": "NEW", "used": "USED", "open_box": "OPEN_BOX", "refurbished": "REFURBISHED"}

_TOKEN: Dict[str, Any] = {"value": None, "expires_at": 0.0}

BLOCKED_HINT = (
    "eBay blocked this IP with its bot protection (HTTP 403, 'Error Page | eBay'). "
    "No key is needed to fix this in code, but this IP range is blocked. "
    "Use the official free eBay Browse API instead: create an app at "
    "https://developer.ebay.com/ and set EBAY_CLIENT_ID and EBAY_CLIENT_SECRET in .env."
)


def _site() -> str:
    return os.getenv("EBAY_SITE", "ebay.com").strip().lower()


def _api_headers(token: str) -> Dict[str, str]:
    return {
        "Authorization": f"Bearer {token}",
        "X-EBAY-C-MARKETPLACE-ID": SITES.get(_site(), "EBAY_US"),
        "Accept": "application/json",
    }


def _check(response: Any) -> None:
    """Turn a blocked or failed eBay page into a clear error."""
    if response.status_code == 403 or "Error Page | eBay" in response.text[:2000]:
        raise RuntimeError(BLOCKED_HINT)
    if response.status_code != 200:
        raise RuntimeError(f"eBay returned HTTP {response.status_code}")


# --------------------------------------------------------------------------- #
# Official Browse API (free, needs client id + secret)
# --------------------------------------------------------------------------- #

def _access_token() -> Optional[str]:
    client_id = os.getenv("EBAY_CLIENT_ID")
    client_secret = os.getenv("EBAY_CLIENT_SECRET")
    if not client_id or not client_secret:
        return None
    if _TOKEN["value"] and time.time() < _TOKEN["expires_at"] - 60:
        return _TOKEN["value"]

    basic = base64.b64encode(f"{client_id}:{client_secret}".encode()).decode()
    response = fetch(
        "https://api.ebay.com/identity/v1/oauth2/token",
        method="POST",
        data={"grant_type": "client_credentials", "scope": "https://api.ebay.com/oauth/api_scope"},
        headers={"Authorization": f"Basic {basic}", "Content-Type": "application/x-www-form-urlencoded"},
        timeout=25,
    )
    if response.status_code != 200:
        raise RuntimeError(f"eBay token request failed (HTTP {response.status_code}): {response.text[:200]}")
    payload = response.json()
    _TOKEN["value"] = payload.get("access_token")
    _TOKEN["expires_at"] = time.time() + int(payload.get("expires_in", 7200))
    return _TOKEN["value"]


def _api_search(
    query: str,
    max_results: int,
    min_price: Optional[float],
    max_price: Optional[float],
    condition: Optional[str],
    sort: str,
    category_id: Optional[str],
) -> List[Dict[str, Any]]:
    """Search through the Browse API. Returns [] when no credentials are set."""
    token = _access_token()
    if not token:
        return []

    filters: List[str] = []
    if min_price is not None or max_price is not None:
        low = f"{min_price:.2f}" if min_price is not None else ""
        high = f"{max_price:.2f}" if max_price is not None else ""
        filters += [f"price:[{low}..{high}]", "priceCurrency:USD"]
    if condition and condition.lower() in CONDITIONS_API:
        filters.append(f"conditions:{{{CONDITIONS_API[condition.lower()]}}}")

    params: Dict[str, Any] = {
        "q": query,
        "limit": max(1, min(int(max_results), 200)),
        "filter": ",".join(filters),
    }
    if SORTS_API.get(sort):
        params["sort"] = SORTS_API[sort]
    if category_id:
        params["category_ids"] = category_id

    response = fetch(
        "https://api.ebay.com/buy/browse/v1/item_summary/search",
        params=params,
        headers=_api_headers(token),
    )
    if response.status_code != 200:
        raise RuntimeError(f"eBay Browse API failed (HTTP {response.status_code}): {response.text[:200]}")

    items = []
    for item in response.json().get("itemSummaries", []) or []:
        price = item.get("price") or {}
        shipping = (item.get("shippingOptions") or [{}])[0].get("shippingCost") or {}
        items.append(
            {
                "id": item.get("itemId"),
                "title": item.get("title"),
                "url": item.get("itemWebUrl"),
                "price": to_number(price.get("value")),
                "currency": price.get("currency"),
                "condition": item.get("condition"),
                "image": (item.get("image") or {}).get("imageUrl"),
                "seller": (item.get("seller") or {}).get("username"),
                "shipping": to_number(shipping.get("value")),
                "location": (item.get("itemLocation") or {}).get("country"),
                "source": "browse_api",
            }
        )
    return items


# --------------------------------------------------------------------------- #
# HTML scrape (no key, but eBay blocks many IPs)
# --------------------------------------------------------------------------- #

def _parse_html_items(html: str, max_results: int) -> List[Dict[str, Any]]:
    results: List[Dict[str, Any]] = []
    for chunk in html.split('<li class="s-item')[1:]:
        block = chunk.split('<li class="s-item')[0]

        heading = re.search(r'class="s-item__title[^"]*"[^>]*>(.*?)</(?:span|div|h3)>', block, re.S)
        title = strip_tags(heading.group(1)) if heading else ""
        link = re.search(r'href="(https://www\.ebay\.[a-z.]+/itm/[^"]+)"', block)
        if not title or title.lower() == "shop on ebay" or not link:
            continue

        def field(pattern: str) -> str:
            match = re.search(pattern, block, re.S)
            return strip_tags(match.group(1)) if match else ""

        price_text = field(r'class="s-item__price"[^>]*>(.*?)</span>')
        image = re.search(r'class="s-item__image-img"[^>]*?(?:src|data-src)="([^"]+)"', block)
        results.append(
            {
                "id": re.sub(r"\D", "", link.group(1).split("/itm/")[-1].split("?")[0]),
                "title": title,
                "url": link.group(1).split("?")[0],
                "price": to_number(price_text),
                "price_text": price_text,
                "currency": "USD" if "$" in price_text else None,
                "condition": field(r'class="SECONDARY_INFO"[^>]*>(.*?)</span>') or None,
                "shipping": field(r'class="s-item__shipping[^"]*"[^>]*>(.*?)</span>') or None,
                "image": image.group(1) if image else None,
                "location": field(r'class="s-item__location[^"]*"[^>]*>(.*?)</span>') or None,
                "source": "html",
            }
        )
        if len(results) >= max_results:
            break
    return results


def _html_search_url() -> str:
    return f"https://www.{_site()}/sch/i.html"


def _html_params(
    query: str,
    page: int,
    min_price: Optional[float],
    max_price: Optional[float],
    condition: Optional[str],
    sort: str,
) -> Dict[str, Any]:
    params: Dict[str, Any] = {"_nkw": query, "_ipg": "240", "_pgn": max(1, int(page))}
    if min_price is not None:
        params["_udlo"] = min_price
    if max_price is not None:
        params["_udhi"] = max_price
    if condition and condition.lower() in CONDITIONS_HTML:
        params["LH_ItemCondition"] = CONDITIONS_HTML[condition.lower()]
    if SORTS_HTML.get(sort):
        params["_sop"] = SORTS_HTML[sort]
    return params


@ebay_mcp.tool
def search_items(
    query: str,
    max_results: int = 30,
    page: int = 1,
    min_price: Optional[float] = None,
    max_price: Optional[float] = None,
    condition: Optional[str] = None,
    sort: str = "relevance",
) -> List[Dict[str, Any]]:
    """
    Search eBay listings.

    Args:
        query: What to search for, for example "rtx 3060".
        max_results: Maximum number of listings to return (default 30).
        page: Results page, starting at 1.
        min_price: Lowest price in USD.
        max_price: Highest price in USD.
        condition: "new", "used", "open_box" or "refurbished".
        sort: "relevance", "price_asc", "price_desc", "newest" or "ending_soon".

    Returns:
        List of listings with 'id', 'title', 'url', 'price', 'condition',
        'shipping', 'image' and 'source'.
    """
    max_results = max(1, min(int(max_results), 200))

    try:
        api_items = _api_search(query, max_results, min_price, max_price, condition, sort, None)
        if api_items:
            return api_items
    except RuntimeError:
        pass  # token or API problem: try the HTML path

    response = fetch(
        _html_search_url(),
        params=_html_params(query, page, min_price, max_price, condition, sort),
    )
    _check(response)

    items = _parse_html_items(response.text, max_results)
    if not items:
        raise RuntimeError(
            "eBay returned a page with no listings. The markup may have changed, or the IP is challenged."
        )
    return items


@ebay_mcp.tool
def get_item(item_id_or_url: str) -> Dict[str, Any]:
    """
    Get one eBay listing.

    Args:
        item_id_or_url: Listing number ("285583378127") or the full item URL.

    Returns:
        Dict with 'id', 'title', 'url', 'price', 'currency', 'condition',
        'shipping', 'image', 'description', 'seller' and 'source'.
    """
    match = re.search(r"(\d{9,15})", item_id_or_url)
    item_id = match.group(1) if match else item_id_or_url.strip()

    token = _access_token()
    if token:
        response = fetch(f"https://api.ebay.com/buy/browse/v1/item/{item_id}", headers=_api_headers(token))
        if response.status_code == 200:
            data = response.json()
            price = data.get("price") or {}
            return {
                "id": data.get("itemId", item_id),
                "title": data.get("title"),
                "url": data.get("itemWebUrl"),
                "price": to_number(price.get("value")),
                "currency": price.get("currency"),
                "condition": data.get("condition"),
                "image": (data.get("image") or {}).get("imageUrl"),
                "description": data.get("description"),
                "seller": (data.get("seller") or {}).get("username"),
                "source": "browse_api",
            }

    url = f"https://www.{_site()}/itm/{item_id}"
    response = fetch(url)
    _check(response)

    data: Dict[str, Any] = {"id": item_id, "url": url, "source": "html"}
    for block in json_ld_blocks(response.text):
        for entry in block if isinstance(block, list) else [block]:
            if not isinstance(entry, dict) or entry.get("@type") != "Product":
                continue
            offers = entry.get("offers") or {}
            if isinstance(offers, list):
                offers = offers[0] if offers else {}
            data.update(
                {
                    "title": entry.get("name"),
                    "description": strip_tags(entry.get("description") or ""),
                    "image": entry.get("image"),
                    "price": to_number(str(offers.get("price", ""))),
                    "currency": offers.get("priceCurrency"),
                    "condition": offers.get("itemCondition"),
                }
            )

    html = response.text
    if not data.get("title"):
        heading = re.search(r'class="x-item-title__mainTitle"[^>]*>(.*?)</h[12]>', html, re.S)
        data["title"] = strip_tags(heading.group(1)) if heading else ""
    if data.get("price") is None:
        price = re.search(r'class="x-price-primary"[^>]*>(.*?)</div>', html, re.S)
        data["price"] = to_number(strip_tags(price.group(1))) if price else None

    if not data.get("title"):
        raise RuntimeError("Could not read the listing. eBay may have changed its markup.")
    return data


if __name__ == "__main__":
    ebay_mcp.run()
