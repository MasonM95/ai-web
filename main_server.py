import os
import sys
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

suite = FastMCP("AI Web Tools Suite")

# Mount one sub-app per site.
# (env flag, module path, sub-app object name, tool namespace)
MODULES = [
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
]


def _enabled(flag: str, default: str = "false") -> bool:
    return os.getenv(flag, default).lower() in ("true", "1", "yes")


for flag, module_path, app_name, namespace in MODULES:
    if not _enabled(flag):
        continue  # this sub-app is disabled
    try:
        module = __import__(module_path, fromlist=[app_name])
    except ImportError as exc:
        print(f"[skip] {namespace}: cannot import {module_path} ({exc})", file=sys.stderr)
        continue
    suite.mount(getattr(module, app_name), namespace=namespace)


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
