import os
import sys
from pathlib import Path

try:
    from dotenv import load_dotenv
    load_dotenv()
except ImportError:
    pass  # dotenv optional


# 2. Fix the Windows folder path tracking manually
current_dir = Path(__file__).parent.absolute()
if str(current_dir) not in sys.path:
    sys.path.insert(0, str(current_dir))

from fastmcp import FastMCP

# 3. Initialize your master server context
suite = FastMCP("AI Web Tools Suite")

# 4. Conditionally mount YouTube sub-app
enable_youtube = os.getenv("ENABLE_YOUTUBE", "false").lower() in ("true", "1", "yes")
if enable_youtube:
    from youtube.youtube_tools import yt_mcp
    suite.mount(yt_mcp, namespace="yt")
else:
    # YouTube MCP disabled
    pass

# 5. Conditionally mount GitHub Search sub-app
enable_github = os.getenv("ENABLE_GITHUB_SEARCH", "false").lower() in ("true", "1", "yes")
if enable_github:
    from github_search.github_tools import gh_mcp
    suite.mount(gh_mcp, namespace="gh")
else:
    # GitHub Search MCP disabled
    pass

if __name__ == "__main__":
    suite.run()