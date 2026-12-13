"""
AliExpress search and product tools for MCP (Model Context Protocol).

Free and keyless. The search page ships its results as a JavaScript object
(``window._dida_config_._init_data_``). This module reads that object with
``json5`` and returns clean product data: id, title, price, rating, sales,
image and URL.

AliExpress serves a JavaScript shell for individual item pages in some
regions, so ``get_product`` falls back to a search for the product title.

Set ``ALIEXPRESS_SITE`` to change the storefront (default ``www.aliexpress.us``;
use ``www.aliexpress.com`` for the global site). Heavy use gets blocked, so
keep the volume low.
"""

from __future__ import annotations

import os
import re
from typing import Any, Dict, List, Optional

os.environ.setdefault("FASTMCP_LOG_LEVEL", "INFO")

from fastmcp import FastMCP

from common.http import fetch, strip_tags

ali_mcp = FastMCP(name="AliExpressScraper")


def _site() -> str:
    return os.getenv("ALIEXPRESS_SITE", "www.aliexpress.us").strip().lower() or "www.aliexpress.us"


def _slug(text: str) -> str:
    return re.sub(r"[^a-z0-9]+", "-", text.lower()).strip("-")


def _init_data(html: str) -> Optional[Dict[str, Any]]:
    """Find and parse ``window._dida_config_._init_data_ = {...}`` in the page."""
    import json5

    marker = re.search(r"window\._dida_config_\._init_data_\s*=\s*", html)
    if not marker:
        return None
    start = html.find("{", marker.end())
    if start < 0:
        return None

    depth, in_string, escaped, quote_char = 0, False, False, ""
    for index in range(start, len(html)):
        char = html[index]
        if in_string:
            if escaped:
                escaped = False
            elif char == "\\":
                escaped = True
            elif char == quote_char:
                in_string = False
            continue
        if char in "\"'":
            in_string, quote_char = True, char
        elif char == "{":
            depth += 1
        elif char == "}":
            depth -= 1
            if depth == 0:
                try:
                    return json5.loads(html[start : index + 1])
                except Exception:  # noqa: BLE001 - treat as "no data"
                    return None
    return None


def _fields(data: Optional[Dict[str, Any]]) -> Dict[str, Any]:
    """Walk the nested init-data object down to ``root.fields``."""
    node: Any = data
    for key in ("data", "data", "root", "fields"):
        node = node.get(key) if isinstance(node, dict) else None
    return node if isinstance(node, dict) else {}


def _cards(fields: Dict[str, Any]) -> List[Dict[str, Any]]:
    """Return the product cards of a search page, whatever shape the list has."""
    listing = (fields.get("mods") or {}).get("itemList") or {}
    if isinstance(listing, list):
        listing = listing[0] if listing else {}
    content = listing.get("content") if isinstance(listing, dict) else None
    return [card for card in (content or []) if isinstance(card, dict)]


def _first(value: Any) -> Any:
    if isinstance(value, list):
        return value[0] if value else None
    return value


def _tag_text(point: Dict[str, Any]) -> str:
    """Read the visible text of a selling point."""
    for material in point.get("materials") or []:
        value = material.get("value") if isinstance(material, dict) else None
        cleaned = strip_tags(value) if value else ""
        if cleaned:
            return cleaned[:80]
    return ""


def _map_item(item: Dict[str, Any]) -> Dict[str, Any]:
    title = item.get("title") or {}
    title_text = title if isinstance(title, str) else title.get("displayTitle") or title.get("seoTitle") or ""

    prices = item.get("prices") or {}
    sale = _first(prices.get("salePrice")) or {}
    original = _first(prices.get("originalPrice")) or {}
    evaluation = item.get("evaluation") or {}
    trade = item.get("trade") or {}
    image = item.get("image") or {}
    product_id = str(item.get("productId") or item.get("redirectedId") or "")

    image_url = str(image.get("imgUrl") or "")
    return {
        "id": product_id,
        "title": title_text,
        # A card link is sometimes a bundle promo, so rebuild the plain item URL.
        "url": f"https://www.aliexpress.com/item/{product_id}.html" if product_id else "",
        "price": sale.get("minPrice"),
        "price_text": sale.get("formattedPrice"),
        "currency": sale.get("currencyCode") or prices.get("currencySymbol"),
        "original_price": original.get("minPrice"),
        "discount_percent": sale.get("discount"),
        "rating": evaluation.get("starRating"),
        "reviews": evaluation.get("evalNumber") or evaluation.get("totalValidNum"),
        "sold": trade.get("tradeDesc") or trade.get("realTradeCount"),
        "image": "https:" + image_url if image_url.startswith("//") else image_url,
        "tags": [
            text
            for text in (_tag_text(point) for point in (item.get("sellingPoints") or []) if isinstance(point, dict))
            if text and not text.startswith(("http://", "https://", "//"))
        ][:3],
    }


def _search(query: str, page: int = 1) -> Dict[str, Any]:
    """Fetch one search page and return its parsed fields."""
    slug = _slug(query) or "products"
    response = fetch(
        f"https://{_site()}/w/wholesale-{slug}.html",
        params={"SearchText": query, "page": max(1, int(page))},
        timeout=40,
    )
    if response.status_code != 200:
        raise RuntimeError(f"AliExpress returned HTTP {response.status_code}")
    return _fields(_init_data(response.text))


@ali_mcp.tool
def search_products(
    query: str,
    page: int = 1,
    max_results: int = 20,
    max_price: Optional[float] = None,
    min_rating: Optional[float] = None,
) -> List[Dict[str, Any]]:
    """
    Search AliExpress products.

    Args:
        query: Search text, for example "usb c cable".
        page: Results page, starting at 1.
        max_results: Maximum number of products to return (default 20).
        max_price: Drop products above this price.
        min_rating: Drop products rated below this value (0-5).

    Returns:
        List of products with 'id', 'title', 'url', 'price', 'currency',
        'rating', 'reviews', 'sold', 'image' and 'tags'.
    """
    query = (query or "").strip()
    if not query:
        raise ValueError("query must not be empty")

    products = [_map_item(card) for card in _cards(_search(query, page))]
    if max_price is not None:
        products = [p for p in products if p.get("price") is None or p["price"] <= float(max_price)]
    if min_rating is not None:
        products = [p for p in products if p.get("rating") is None or float(p["rating"]) >= float(min_rating)]

    if not products:
        raise RuntimeError(
            "AliExpress returned no products. The page layout may have changed, or the request was challenged."
        )
    return products[: max(1, int(max_results))]


@ali_mcp.tool
def get_product(product_id_or_url: str, title_hint: Optional[str] = None) -> Dict[str, Any]:
    """
    Get one AliExpress product.

    Tries the item page first, then a search for the id or the title.
    The item page is client-rendered in some regions, so pass ``title_hint``
    (the title from search_products) when you only have an id.

    Args:
        product_id_or_url: Product id ("1005005736539959") or the full item URL.
        title_hint: Optional product title, used to find the item in search.

    Returns:
        Product dict with 'id', 'title', 'url', 'price', 'price_text',
        'currency', 'rating', 'reviews', 'sold', 'image' and 'source'.
    """
    match = re.search(r"(\d{8,20})", product_id_or_url)
    if not match:
        raise ValueError("Give a product id or a full AliExpress item URL.")
    product_id = match.group(1)

    page_url = f"https://{_site()}/item/{product_id}.html"
    try:
        response = fetch(page_url, timeout=40)
        if response.status_code == 200:
            seo = _fields(_init_data(response.text)).get("seoMeta") or {}
            title = seo.get("title") if isinstance(seo, dict) else None
            if title and product_id[:6] in title:
                return {
                    "id": product_id,
                    "title": strip_tags(title),
                    "url": page_url,
                    "image": seo.get("ogImage") or seo.get("image") or "",
                    "source": "item_page",
                }
    except Exception:  # noqa: BLE001 - fall through to the search lookup
        pass

    # Fallback: the item page is a JavaScript shell, so read a search card.
    for card in _cards(_search(title_hint or product_id)):
        if str(card.get("productId")) == product_id:
            product = _map_item(card)
            product["source"] = "search_card"
            return product

    raise RuntimeError(
        f"Could not read product {product_id}. AliExpress renders item pages in the browser here "
        "and the id did not appear in search. Call search_products with the product title and use "
        "the returned card, or pass title_hint to this tool."
    )


if __name__ == "__main__":
    ali_mcp.run()
