"""Docker healthcheck.

The server listens on MCP_PORT for openapi, http and sse. The stdio
transport has no port, so there the running container is the signal.
"""

import os
import socket
import sys


def main() -> int:
    protocol = os.getenv("MCP_PROTOCOL", "openapi").lower()
    if protocol == "stdio":
        print("stdio: no port to check")
        return 0

    port = int(os.getenv("MCP_PORT", "6565"))
    try:
        with socket.create_connection(("127.0.0.1", port), timeout=3):
            pass
    except OSError as exc:
        print(f"{protocol}: port {port} is closed ({exc})")
        return 1
    print(f"{protocol}: port {port} is open")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
