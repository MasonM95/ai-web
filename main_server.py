import json
import os
import sys
import time
from collections import deque
from pathlib import Path

try:
    from dotenv import load_dotenv
    load_dotenv()
except ImportError:
    pass  # dotenv optional


# Make the project folder importable, so ``youtube.youtube_tools`` resolves.
current_dir = Path(__file__).parent.absolute()
if str(current_dir) not in sys.path:
    sys.path.insert(0, str(current_dir))

from fastmcp import FastMCP
from fastmcp.exceptions import ToolError
from fastmcp.server.dependencies import get_http_request
from fastmcp.server.middleware import Middleware
from starlette.responses import JSONResponse

VERSION = "1.1.0"

suite = FastMCP("AI Web Tools Suite")

# Mount one sub-app per site.
# (env flag, module path, sub-app object name, tool namespace)
MODULES = [
    ("ENABLE_CATALOG", "catalog.catalog_tools", "catalog_mcp", "catalog"),
    ("ENABLE_YOUTUBE", "youtube.youtube_tools", "yt_mcp", "yt"),
    ("ENABLE_GITHUB_SEARCH", "github_search.github_tools", "gh_mcp", "gh"),
    ("ENABLE_WEB", "web.web_tools", "web_mcp", "web"),
    ("ENABLE_EBAY", "ebay.ebay_tools", "ebay_mcp", "ebay"),
    ("ENABLE_ALIEXPRESS", "aliexpress.aliexpress_tools", "ali_mcp", "ali"),
    ("ENABLE_REDDIT", "reddit.reddit_tools", "reddit_mcp", "reddit"),
    ("ENABLE_HUGGINGFACE", "huggingface.hf_tools", "hf_mcp", "hf"),
    ("ENABLE_INSTAGRAM", "instagram.instagram_tools", "ig_mcp", "ig"),
    ("ENABLE_RESEARCH", "research.research_tools", "research_mcp", "research"),
    ("ENABLE_FEEDS", "feeds.feeds_tools", "feeds_mcp", "feeds"),
    ("ENABLE_BLUESKY", "bluesky.bluesky_tools", "bsky_mcp", "bsky"),
    ("ENABLE_STACKEXCHANGE", "stackexchange.stackexchange_tools", "se_mcp", "se"),
    ("ENABLE_PACKAGES", "packages.packages_tools", "pkg_mcp", "pkg"),
    ("ENABLE_SCHOLAR", "scholar.scholar_tools", "scholar_mcp", "scholar"),
    ("ENABLE_ARCHIVE", "archive.archive_tools", "archive_mcp", "archive"),
]

# The catalog is infrastructure: on unless the user sets it to false.
DEFAULT_ON = {"ENABLE_CATALOG"}


def _enabled(flag: str) -> bool:
    value = os.getenv(flag)
    if value is None:
        return flag in DEFAULT_ON
    return value.strip().lower() in ("true", "1", "yes", "on")


for flag, module_path, app_name, namespace in MODULES:
    if not _enabled(flag):
        continue  # this sub-app is disabled
    try:
        module = __import__(module_path, fromlist=[app_name])
    except ImportError as exc:
        print(f"[skip] {namespace}: cannot import {module_path} ({exc})", file=sys.stderr)
        continue
    suite.mount(getattr(module, app_name), namespace=namespace)


# --------------------------------------------------------------------------- #
# Server health, prompts and resources
# --------------------------------------------------------------------------- #

@suite.custom_route("/health", methods=["GET"])
async def health(_request):
    """Plain HTTP health endpoint for the http and sse transports."""
    tools = await suite.list_tools()
    return JSONResponse({"status": "ok", "name": "AI Web Tools Suite", "version": VERSION, "tools": len(tools)})


@suite.prompt
async def research_brief(topic: str, depth: str = "quick") -> str:
    """Plan a source-backed research brief with this server's tools."""
    depth = depth.strip().lower()
    if depth not in ("quick", "deep"):
        depth = "quick"

    mounted = {tool.name for tool in await suite.list_tools()}
    plan = (
        [
            ("web_search_web", "search the web"),
            ("research_search_news", "search current news"),
            ("web_fetch_page", "read the top pages and cite their URLs"),
        ]
        if depth == "quick"
        else [
            ("research_search_news", "search current news"),
            ("scholar_search_openalex", "find papers with scholar_search_openalex and scholar_search_pubmed"),
            ("gh_search_repos", "find technical projects"),
            ("web_fetch_page", "read the strongest pages"),
            ("archive_get_wayback_snapshot", "check older or dead links in the Wayback Machine"),
        ]
    )
    steps = [text for name, text in plan if name in mounted]
    sources = f"Plan: {', then '.join(steps)}." if steps else "Use the mounted tools."
    return (
        f"Write a {depth} research brief about: {topic}\n\n"
        f"{sources}\n\n"
        "Use at least three independent sources. Say clearly when a fact is "
        "uncertain or a source is missing. End with a short source list."
    )


@suite.resource("info://server")
async def server_resource() -> str:
    """Description of this server: version, transport and mounted tools."""
    tools = await suite.list_tools()
    namespaces = sorted({tool.name.split("_", 1)[0] for tool in tools})
    return json.dumps(
        {
            "name": "AI Web Tools Suite",
            "version": VERSION,
            "protocol": os.getenv("MCP_PROTOCOL", "stdio").lower(),
            "tools": len(tools),
            "namespaces": namespaces,
            "catalog_tool": "catalog_list_tools",
        },
        indent=2,
    )


# --------------------------------------------------------------------------- #
# Optional rate limit
# --------------------------------------------------------------------------- #

class _RateLimitMiddleware(Middleware):
    """Limit tool calls per client. RATE_LIMIT_PER_MINUTE=0 turns it off."""

    def __init__(self, per_minute: int) -> None:
        self.per_minute = per_minute
        self.calls: dict[str, deque[float]] = {}

    @staticmethod
    def _client() -> str:
        try:
            request = get_http_request()
        except Exception:  # noqa: BLE001 - stdio and gateway have no HTTP request
            return "stdio"
        if _enabled("TRUST_PROXY"):
            forwarded = request.headers.get("x-forwarded-for", "")
            client = forwarded.split(",")[0].strip() if forwarded else ""
            if client:
                return client
        return request.client.host if request.client else "http"

    async def on_call_tool(self, context, call_next):
        key = self._client()
        now = time.monotonic()
        if len(self.calls) > 512:  # drop idle clients so the map stays bounded
            self.calls = {
                client: bucket
                for client, bucket in self.calls.items()
                if bucket and now - bucket[-1] < 60
            }
        bucket = self.calls.setdefault(key, deque())
        while bucket and now - bucket[0] >= 60:
            bucket.popleft()
        if len(bucket) >= self.per_minute:
            wait = max(1, int(60 - (now - bucket[0])) + 1)
            unit = "call" if self.per_minute == 1 else "calls"
            raise ToolError(
                f"Rate limit reached: {self.per_minute} tool {unit} per minute. Try again in {wait}s."
            )
        bucket.append(now)
        return await call_next(context)


try:
    _rate_limit = int(os.getenv("RATE_LIMIT_PER_MINUTE", "0") or "0")
except ValueError:
    _rate_limit = 0
if _rate_limit > 0:
    suite.add_middleware(_RateLimitMiddleware(_rate_limit))


if __name__ == "__main__":
    # MCP_PROTOCOL picks the transport: stdio (default), http or sse.
    # "openapi" means mcpo serves this server and talks to it over stdio.
    protocol = os.getenv("MCP_PROTOCOL", "stdio").lower()
    if protocol == "openapi":
        protocol = "stdio"

    options = {}
    if protocol != "stdio":
        options = {
            "host": os.getenv("MCP_HOST", "127.0.0.1"),
            "port": int(os.getenv("MCP_PORT", "6565")),
        }
        if os.getenv("MCP_PATH"):
            options["path"] = os.environ["MCP_PATH"]

    # No banner: on Windows a banner in the child's stream breaks mcpo stdio.
    suite.run(transport=protocol, show_banner=False, **options)
