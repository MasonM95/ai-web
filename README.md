# AI Web Tools Suite

One [FastMCP](https://gofastmcp.com) server with 61 free, keyless tools for web
research. It covers YouTube, GitHub, web search, eBay, AliExpress, Reddit,
Hugging Face, Instagram, Hacker News, Google News, Wikipedia, arXiv, RSS and
Atom feeds, Bluesky, Stack Exchange, PyPI and npm, OpenAlex, Crossref, PubMed
and the Wayback Machine.

Each source is a small module with its own tool namespace. `main_server.py`
mounts the modules you enable in `.env`.

## Requirements

- Python 3.12
- [uv](https://docs.astral.sh/uv/), because `launch.py` runs the OpenAPI
  gateway with `uvx`
- Docker, if you prefer the image

## Setup

```bash
python -m venv .venv
source .venv/bin/activate          # Windows: .venv/Scripts/activate
pip install -r requirements.lock
cp .env.example .env
```

Edit `.env` and set the flags. Every site flag is `true` in the example.

`requirements.txt` lists the direct dependencies. `requirements.lock` holds the
exact tested versions, and the image installs from it. After you change the
list, refresh the lock:

```bash
uv pip compile --universal requirements.txt -o requirements.lock
```

A monthly workflow does the same and commits the result. The image installs
from the lock, so a broken lock fails the build.

## Run

```bash
python launch.py
```

`MCP_PROTOCOL` selects the transport:

| Value | Transport | Address |
| --- | --- | --- |
| `openapi` (default) | mcpo REST gateway and OpenAPI docs | `http://127.0.0.1:6565/docs` |
| `http` | Streamable HTTP | `http://127.0.0.1:6565/mcp` |
| `sse` | Server-sent events | `http://127.0.0.1:6565/sse` |
| `stdio` | stdin/stdout for a client that starts the server | none |

Also in `.env`: `MCP_HOST`, `MCP_PORT`, `MCP_PATH` (endpoint for http and sse),
`MCP_PYTHON` (interpreter) and `MCP_MCPO` (isolated mcpo).

The server also publishes a catalog. `catalog_list_tools` lists every mounted
tool, `catalog_server_info` gives the version and size, and the MCP prompts and
resources include `research_brief` and `info://server`.

## Docker

```bash
docker build -t ai-web-tools-suite .
docker run --rm -p 6565:6565 --env-file .env ai-web-tools-suite
```

Or start it with Compose:

```bash
docker compose up -d
```

The image installs from `requirements.lock`, so it matches the tested versions.
The container always listens on 6565 on all interfaces; a loopback `MCP_HOST`
in `.env` is changed to `0.0.0.0` inside Docker. `MCP_PORT` in `.env` sets the
host port.
Set `MCP_PROTOCOL` to `http`, `sse` or `stdio` to change the transport. The
healthcheck calls the catalog tool through the gateway, or `/health` for http
and sse, so a closed port alone is not enough to pass. `stdio` has no port and
skips the check.

Prebuilt images go to `ghcr.io/<owner>/<repo>`: `latest` from `main`, a version
from a `v*` tag, and a short commit tag from every push.

## Tools

| Namespace | Source | Tools |
| --- | --- | --- |
| `catalog` | This server | list tools, server info |
| `yt` | YouTube | search, details, transcript, channel |
| `gh` | GitHub | repo search, readme, files |
| `web` | Search engines and pages | search, Markdown, HTML, links |
| `ebay` | eBay | items |
| `ali` | AliExpress | products |
| `reddit` | Reddit archives | posts and comments |
| `hf` | Hugging Face | models, datasets, readme |
| `ig` | Instagram | public profile, posts |
| `research` | Hacker News, Google News, Wikipedia, arXiv | search and read |
| `feeds` | Any RSS or Atom feed | read a feed, find a feed on a page |
| `bsky` | Bluesky | posts, people, profile, author posts |
| `se` | Stack Exchange | questions and answers |
| `pkg` | PyPI and npm | package details, npm search |
| `scholar` | OpenAlex, Crossref, PubMed | papers and citations |
| `archive` | Wayback Machine | closest capture, capture history |

Start the server and call `catalog_list_tools` for the exact names. Most list
tools take `limit` (some use `max_results`) and many take `offset` for the next
page. The web, research, feed, Bluesky, Stack Exchange, npm, scholar and archive
results use it.

## Pagination and politeness

- `offset` returns the next page of a list. `limit` / `max_results` sets the
  page size. Where a source has no paging, the tool asks for the first page
  plus the offset and returns only your page.
- The Wayback capture list is newest first, and its `offset` pages back in
  time.
- `RESPECT_ROBOTS=true` reads `robots.txt` before a page or feed download and
  refuses a blocked path with a clear error. The check is off by default.
- `RATE_LIMIT_PER_MINUTE=20` limits tool calls per client per minute; `0` is
  off. `TRUST_PROXY=true` takes the client address from `X-Forwarded-For`, for
  use behind a reverse proxy. The gateway talks to the server over stdio, so in
  `openapi` mode the limit applies to the whole container.
- `WAYBACK_FALLBACK=true` (default) opens the newest archive copy when a page
  returns an error. `web_fetch_page` then sets `archived`, `archive_url` and
  `original_status`. The `archive` tools do an archive lookup directly.

## Limits

- eBay blocks many IP ranges. For reliable results set `EBAY_CLIENT_ID` and
  `EBAY_CLIENT_SECRET` from developer.ebay.com (free, 5,000 calls per day).
- Instagram shows public preview data only. No bio, followers, stories or
  private data.
- Reddit reads the PullPush and Arctic Shift archives, so the newest posts can
  have no comments yet.
- Google News result links are Google redirects that open the article.
- AliExpress and eBay change their pages often. A site change can break a tool.
- PubMed allows about 3 calls a second without a key. Set `NCBI_API_KEY` for 10
  calls a second.
- OpenAlex allows about $0.10 of keyless use per day per network. A free key
  (`OPENALEX_API_KEY`, from openalex.org/settings/api-key) gives $1 per day.
  Crossref answers faster when `CROSSREF_MAILTO` holds a contact address.
- The Wayback Machine limits anonymous use. A large capture history can be
  slow.

## License

MIT. See [LICENSE](LICENSE). The sites the tools read keep their own terms.
