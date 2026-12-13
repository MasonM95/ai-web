# AI Web Tools Suite

One [FastMCP](https://gofastmcp.com) server with 42 free, keyless tools for web
research. It covers YouTube, GitHub, web search, eBay, AliExpress, Reddit,
Hugging Face, Instagram, Hacker News, Google News, Wikipedia and arXiv.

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
pip install -r requirements.txt
cp .env.example .env
```

Edit `.env` and set the flags. Every site flag is `true` in the example.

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

## Docker

```bash
docker build -t ai-web-tools-suite .
docker run --rm -p 6565:6565 --env-file .env ai-web-tools-suite
```

Or start it with Compose:

```bash
docker compose up -d
```

The container always listens on 6565. `MCP_PORT` in `.env` sets the host port.
Set `MCP_PROTOCOL` to `http`, `sse` or `stdio` to change the transport. The
healthcheck skips the port check for `stdio`.

Prebuilt images go to `ghcr.io/<owner>/<repo>`: `latest` from `main`, a version
from a `v*` tag, and a short commit tag from every push.

## Tools

| Namespace | Source | Tools |
| --- | --- | --- |
| `yt` | YouTube | search, details, transcript, channel |
| `gh` | GitHub | repo search, readme, files |
| `web` | Search engines and pages | search, Markdown, HTML, links |
| `ebay` | eBay | items |
| `ali` | AliExpress | products |
| `reddit` | Reddit archives | posts and comments |
| `hf` | Hugging Face | models, datasets, readme |
| `ig` | Instagram | public profile, posts |
| `research` | Hacker News, Google News, Wikipedia, arXiv | search and read |

Start the server and ask for its tool list to see the exact names.

## Limits

- eBay blocks many IP ranges. For reliable results set `EBAY_CLIENT_ID` and
  `EBAY_CLIENT_SECRET` from developer.ebay.com (free, 5,000 calls per day).
- Instagram shows public preview data only. No bio, followers, stories or
  private data.
- Reddit reads the PullPush and Arctic Shift archives, so the newest posts can
  have no comments yet.
- Google News result links are Google redirects that open the article.
- AliExpress and eBay change their pages often. A site change can break a tool.

## License

MIT. See [LICENSE](LICENSE). The sites the tools read keep their own terms.
