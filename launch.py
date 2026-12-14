"""Start the AI Web Tools Suite.

Set MCP_PROTOCOL to choose how clients connect:

* ``openapi`` (default) - mcpo gateway: REST endpoints and docs at ``/docs``.
* ``http`` - streamable HTTP at ``MCP_PATH``.
* ``sse`` - server-sent events at ``MCP_PATH``.
* ``stdio`` - stdio, for a client that starts the server itself.

MCP_HOST and MCP_PORT set the address. MCP_PYTHON picks the interpreter.
"""

import os
import shutil
import subprocess
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent

try:
    from dotenv import load_dotenv

    load_dotenv(ROOT / ".env")
except ImportError:
    pass  # dotenv optional

SERVER = ROOT / "main_server.py"
PROTOCOLS = ("openapi", "http", "sse", "stdio")


def project_python() -> str:
    """Return the interpreter that runs the server: env override, then .venv."""
    if os.getenv("MCP_PYTHON"):
        return os.environ["MCP_PYTHON"]
    for candidate in (".venv/Scripts/python.exe", ".venv/bin/python"):
        path = ROOT / candidate
        if path.exists():
            return str(path)
    return sys.executable


def bind_host() -> str:
    """Return MCP_HOST, but not loopback inside a container.

    A container that binds 127.0.0.1 cannot be reached through its
    published port, so Docker runs use 0.0.0.0 instead.
    """
    host = os.getenv("MCP_HOST", "127.0.0.1")
    if host.lower() in ("127.0.0.1", "localhost", "::1") and Path("/.dockerenv").exists():
        print(f"MCP_HOST={host} in a container is not reachable from outside. Using 0.0.0.0.", flush=True)
        return "0.0.0.0"
    return host


def main() -> int:
    protocol = os.getenv("MCP_PROTOCOL", "openapi").lower()
    if protocol not in PROTOCOLS:
        print(f"MCP_PROTOCOL must be one of: {', '.join(PROTOCOLS)}", file=sys.stderr)
        return 2

    server = [project_python(), "-u", str(SERVER)]

    if protocol != "openapi":  # http, sse and stdio: run the server directly
        env = {**os.environ, "MCP_PROTOCOL": protocol}
        if protocol in ("http", "sse"):
            env["MCP_HOST"] = bind_host()
        print(f"Launching {protocol} transport for {SERVER.name}", flush=True)
        return subprocess.call(server, env=env, cwd=ROOT)

    port = os.getenv("MCP_PORT", "6565")
    host = bind_host()
    # mcpo needs its own environment: its FastAPI and MCP pins differ from ours.
    # Keep these versions the same as the Dockerfile. mcp 1.30 closes the stdio
    # child at once on Windows, so 1.26 stays.
    # MCP_MCPO points at an isolated install; otherwise uvx makes one per run.
    mcpo = [os.environ["MCP_MCPO"]] if os.getenv("MCP_MCPO") else [
        shutil.which("uvx") or "uvx",
        "--with", "mcp==1.26.0",
        "--with", "fastapi<0.145",
        "mcpo==0.0.22",
    ]
    command = mcpo + ["--host", host, "--port", port, "--", *server]
    print(f"Launching mcpo on http://{host}:{port}/docs\nCommand: {' '.join(command)}\n", flush=True)

    try:
        return subprocess.call(command, cwd=ROOT)
    except KeyboardInterrupt:
        print("\nStopping MCP server launcher...")
        return 0


if __name__ == "__main__":
    raise SystemExit(main())
