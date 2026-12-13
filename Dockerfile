# AI Web Tools Suite in one image.
# Clients connect with MCP_PROTOCOL: openapi (default), http, sse or stdio.
#   docker build -t ai-web-tools-suite .
#   docker run --rm -p 6565:6565 --env-file .env ai-web-tools-suite
FROM python:3.12-slim

COPY --from=ghcr.io/astral-sh/uv:latest /uv /uvx /bin/

ENV PYTHONUNBUFFERED=1 \
    PIP_NO_CACHE_DIR=1 \
    PATH="/root/.local/bin:$PATH" \
    MCP_PROTOCOL=openapi \
    MCP_HOST=0.0.0.0 \
    MCP_PORT=6565 \
    MCP_MCPO=/root/.local/bin/mcpo

WORKDIR /app

COPY requirements.txt .
RUN pip install -r requirements.txt

# mcpo needs its own environment: its FastAPI and MCP pins differ from ours.
# mcp 1.30 closes the stdio child at once on Windows; 1.26 works.
RUN uv tool install mcpo --with 'mcp==1.26.0' --with 'fastapi<0.145'

COPY . .

EXPOSE 6565
HEALTHCHECK --interval=30s --timeout=5s --start-period=20s --retries=3 \
    CMD python -c "import os, socket; socket.create_connection(('127.0.0.1', int(os.getenv('MCP_PORT', '6565'))), 3)"

CMD ["python", "launch.py"]
