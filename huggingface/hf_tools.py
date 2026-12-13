"""
Hugging Face metadata tools for MCP (Model Context Protocol).

Uses the public Hub API, which is free and needs no token for public
repositories:

    https://huggingface.co/api/models
    https://huggingface.co/api/datasets

Anonymous traffic is limited to 500 requests per 5 minutes per IP.
Set ``HF_TOKEN`` only for gated or private repositories.
"""

from __future__ import annotations

import os
from typing import Any, Dict, List, Optional

os.environ.setdefault("FASTMCP_LOG_LEVEL", "INFO")

from fastmcp import FastMCP

from common.http import clamp, fetch

hf_mcp = FastMCP(name="HuggingFaceHub")

API = "https://huggingface.co/api"
WEB = "https://huggingface.co"


def _headers() -> Dict[str, str]:
    token = os.getenv("HF_TOKEN") or os.getenv("HUGGINGFACE_TOKEN")
    return {"Authorization": f"Bearer {token}"} if token else {}


def _get(path: str, params: Optional[Dict[str, Any]] = None) -> Any:
    response = fetch(f"{API}{path}", params=params or {}, headers=_headers(), timeout=25)
    if response.status_code in (401, 403):
        raise RuntimeError(
            f"Hugging Face returned HTTP {response.status_code}. "
            "This repository needs a token: set HF_TOKEN."
        )
    if response.status_code == 429:
        raise RuntimeError("Hugging Face rate limit reached (500 requests / 5 min per IP). Wait, then retry.")
    if response.status_code != 200:
        raise RuntimeError(f"Hugging Face returned HTTP {response.status_code}: {response.text[:200]}")
    return response.json()


def _brief(item: Dict[str, Any], prefix: str = "") -> Dict[str, Any]:
    """Shape a model or dataset result the same way."""
    repo_id = item.get("id") or item.get("modelId")
    return {
        "id": repo_id,
        "author": item.get("author"),
        "downloads": item.get("downloads"),
        "likes": item.get("likes"),
        "tags": item.get("tags", []),
        "last_modified": item.get("lastModified"),
        "gated": item.get("gated", False),
        "url": f"{WEB}/{prefix}{repo_id}",
    }


def _cut(text: str, max_chars: int) -> tuple[str, bool]:
    limit = max(500, int(max_chars))
    return text[:limit], len(text) > limit


@hf_mcp.tool
def search_models(
    query: str = "",
    limit: int = 20,
    task: Optional[str] = None,
    author: Optional[str] = None,
    sort: str = "downloads",
) -> List[Dict[str, Any]]:
    """
    Search public Hugging Face models.

    Args:
        query: Free-text search, for example "llama" or "whisper".
        limit: Number of models to return (default 20, max 100).
        task: Filter by pipeline tag, for example "text-generation".
        author: Filter by author or organisation.
        sort: "downloads" (default), "likes", "lastModified" or "createdAt".

    Returns:
        List of model summaries, each with 'pipeline_tag' and 'private'.
    """
    params: Dict[str, Any] = {"limit": clamp(limit, 1, 100), "sort": sort, "direction": "-1", "full": "false"}
    if query:
        params["search"] = query
    if task:
        params["filter"] = task
    if author:
        params["author"] = author

    models = []
    for item in _get("/models", params):
        brief = _brief(item)
        brief["pipeline_tag"] = item.get("pipeline_tag")
        brief["private"] = item.get("private", False)
        models.append(brief)
    return models


@hf_mcp.tool
def get_model(model_id: str, include_siblings: bool = False) -> Dict[str, Any]:
    """
    Get one model's full metadata.

    Args:
        model_id: Repository id, for example "meta-llama/Llama-3.1-8B".
        include_siblings: Keep the file list (can be long).

    Returns:
        Model metadata from the Hub, plus a 'url' and 'readme_url'.
    """
    data = _get(f"/models/{model_id}")
    if not include_siblings:
        data.pop("siblings", None)
    data["url"] = f"{WEB}/{model_id}"
    data["readme_url"] = f"{WEB}/{model_id}/raw/main/README.md"
    return data


@hf_mcp.tool
def search_datasets(query: str = "", limit: int = 20, author: Optional[str] = None) -> List[Dict[str, Any]]:
    """
    Search public Hugging Face datasets.

    Args:
        query: Free-text search, for example "squad".
        limit: Number of datasets to return (default 20, max 100).
        author: Filter by author or organisation.

    Returns:
        List of dataset summaries with 'id', 'downloads', 'likes' and 'url'.
    """
    params: Dict[str, Any] = {"limit": clamp(limit, 1, 100), "sort": "downloads", "direction": "-1"}
    if query:
        params["search"] = query
    if author:
        params["author"] = author
    return [_brief(item, "datasets/") for item in _get("/datasets", params)]


@hf_mcp.tool
def get_dataset(dataset_id: str) -> Dict[str, Any]:
    """
    Get one dataset's full metadata.

    Args:
        dataset_id: Dataset id, for example "squad" or "openai/gsm8k".

    Returns:
        Dataset metadata from the Hub, plus 'url' and 'readme_url'.
    """
    data = _get(f"/datasets/{dataset_id}")
    data.pop("siblings", None)
    data["url"] = f"{WEB}/datasets/{dataset_id}"
    data["readme_url"] = f"{WEB}/datasets/{dataset_id}/raw/main/README.md"
    return data


@hf_mcp.tool
def get_readme(repo_id: str, repo_type: str = "model", max_chars: int = 20000) -> Dict[str, Any]:
    """
    Read a model or dataset card (README.md).

    Args:
        repo_id: Repository id, for example "meta-llama/Llama-3.1-8B".
        repo_type: "model" (default) or "dataset".
        max_chars: Cut the text at this length (default 20000).

    Returns:
        Dict with 'repo_id', 'url', 'markdown', 'length' and 'truncated'.
    """
    folder = "datasets/" if repo_type.lower().startswith("data") else ""
    url = f"{WEB}/{folder}{repo_id}/raw/main/README.md"
    response = fetch(url, headers=_headers(), timeout=25)
    if response.status_code != 200:
        raise RuntimeError(f"README not found (HTTP {response.status_code}) at {url}")
    text = response.text or ""
    body, truncated = _cut(text, max_chars)
    return {
        "repo_id": repo_id,
        "url": f"{WEB}/{folder}{repo_id}",
        "markdown": body,
        "length": len(text),
        "truncated": truncated,
    }


if __name__ == "__main__":
    hf_mcp.run()
