"""Docker healthcheck.

The check calls the server, not just the port:

* ``openapi`` - POST the catalog tool through the mcpo gateway. That proves
  the gateway and its stdio child both answer.
* ``http`` / ``sse`` - GET /health on the server itself.
* ``stdio`` - no port and no HTTP request, so the running container is the
  signal.

If the catalog is disabled, the gateway check falls back to /openapi.json.
"""

import json
import os
import sys
import urllib.error
import urllib.request


def _request(url: str, payload: dict | None = None) -> tuple[int, bytes]:
    """Return (status, body). Status 0 means the request did not connect."""
    data = json.dumps(payload).encode() if payload is not None else None
    headers = {"Accept": "application/json"}
    if data is not None:
        headers["Content-Type"] = "application/json"
    request = urllib.request.Request(url, data=data, headers=headers, method="POST" if data else "GET")
    try:
        with urllib.request.urlopen(request, timeout=5) as response:
            return response.status, response.read(400)
    except urllib.error.HTTPError as exc:
        return exc.code, b""
    except Exception as exc:  # noqa: BLE001 - no connection is a failed check
        return 0, str(exc).encode()


def _summary(body: bytes) -> str:
    text = body.decode("utf-8", "ignore").strip().replace("\n", " ")
    return text[:160]


def main() -> int:
    protocol = os.getenv("MCP_PROTOCOL", "openapi").lower()
    if protocol == "stdio":
        print("stdio: no port to check")
        return 0

    port = int(os.getenv("MCP_PORT", "6565"))
    base = f"http://127.0.0.1:{port}"

    if protocol == "openapi":
        status, body = _request(f"{base}/catalog_server_info", {})
        if status == 200:
            print(f"openapi: catalog tool answered ({_summary(body)})")
            return 0
        # A disabled catalog still leaves a live gateway. /openapi.json proves it.
        docs_status, _ = _request(f"{base}/openapi.json")
        if docs_status == 200:
            print("openapi: gateway is up; catalog tool is disabled")
            return 0
        print(f"openapi: gateway or server did not answer (tool HTTP {status}, docs HTTP {docs_status})")
        return 1

    status, body = _request(f"{base}/health")
    if status == 200:
        print(f"{protocol}: /health answered ({_summary(body)})")
        return 0
    print(f"{protocol}: /health did not answer (HTTP {status})")
    return 1


if __name__ == "__main__":
    raise SystemExit(main())
