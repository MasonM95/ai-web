"""
GitHub repository search tools for MCP (Model Context Protocol).

This module provides tools for searching GitHub repositories using an
enhanced fuzzy‑matching algorithm and for analyzing repository contents
(README, structure, file contents). It can work unauthenticated or
authenticated via a personal access token provided either as an argument
or via the GITHUB_TOKEN environment variable.
"""

from __future__ import annotations

import os
import time
import base64
from typing import List, Optional, Dict, Any
from urllib.parse import quote

import requests
from rapidfuzz import fuzz

# Workaround for FastMCP log_level validation issue
os.environ.setdefault('FASTMCP_LOG_LEVEL', 'INFO')

from fastmcp import FastMCP

# Initialize the FastMCP server for GitHub search tools
gh_mcp = FastMCP(name="GitHubSearch")


def _compute_score(query: str, choice: str) -> float:
    """
    Compute a similarity score between query and choice (repository full name).
    Base score: token_set_ratio (good for partial/order independence).
    Bonuses:
        +10 if query appears as a substring in choice (case‑insensitive)
        +5  if every word in query appears in choice (case‑insensitive)
    The final score is capped at 100.
    """
    query_lower = query.lower()
    choice_lower = choice.lower()

    # Base fuzzy score
    base = fuzz.token_set_ratio(query_lower, choice_lower)

    # Substring bonus
    if query_lower in choice_lower:
        base += 10

    # All‑words bonus
    query_words = set(query_lower.split())
    choice_words = set(choice_lower.split())
    if query_words and query_words.issubset(choice_words):
        base += 5

    return min(base, 100.0)


@gh_mcp.tool
def search_repos(
    possible_name: str,
    per_page: int = 10,
    max_retries: int = 3,
    top_n: Optional[int] = None,
    min_confidence: Optional[float] = 50.0,
    tolerance_percent: Optional[float] = None,
    token: Optional[str] = None,
) -> List[Dict[str, Any]]:
    """
    Search GitHub for repositories matching a name (can be misspelled or spaced).
    Uses the enhanced fuzzy‑matching algorithm.

    Args:
        possible_name: The search string (can be misspelled or spaced).
        per_page: Number of raw results to fetch from GitHub API (max 100).
        max_retries: How many times to retry on rate‑limit or network errors.
        top_n: Return at most N highest‑confidence results.
        min_confidence: Only return results with confidence >= this value (0‑100).
        tolerance_percent: Return all results whose confidence is within this percent
                           of the highest confidence score.
        token: Optional GitHub personal access token for authenticated requests
               (higher rate limit). If not provided, the function will look for
               the GITHUB_TOKEN environment variable.

    Returns:
        List of repository match dictionaries, each containing:
            name (str): repository full name (owner/name)
            url (str): HTML URL of the repository
            description (str or None): repository description
            default_branch (str): default branch name
            confidence (float): confidence score (0‑100)
    """
    # Resolve token: argument overrides env var
    if token is None:
        token = os.getenv("GITHUB_TOKEN")

    # Format the query for the GitHub Search API
    query = quote(possible_name)
    url = f"https://api.github.com/search/repositories?q={query}&per_page={per_page}"

    # GitHub requires a User-Agent header for all scripts
    headers = {
        "Accept": "application/vnd.github+json",
        "User-Agent": "Mozilla/5.0 (Windows NT 10.0; Win64; x64) NonoBot/1.0",
    }
    if token:
        headers["Authorization"] = f"token {token}"

    retries = 0
    while retries <= max_retries:
        try:
            response = requests.get(url, headers=headers, timeout=10)
        except requests.RequestException as e:
            # Network error
            retries += 1
            if retries > max_retries:
                return []
            time.sleep(2 ** retries)  # exponential backoff
            continue

        # Handle Rate Limiting (HTTP 403 or 429) safely
        if response.status_code in [403, 429]:
            reset_time = int(response.headers.get("X-RateLimit-Reset", time.time() + 30))
            sleep_duration = max(1, reset_time - int(time.time()))
            time.sleep(sleep_duration)
            retries += 1
            continue  # retry after waiting

        if response.status_code != 200:
            return []

        try:
            data = response.json()
        except ValueError:
            return []

        items = data.get("items", [])
        if not items:
            return []

        # Map full_name -> item dict
        repo_options = {item["full_name"]: item for item in items}

        # Compute custom scores for all repositories
        scored = []
        for full_name, repo in repo_options.items():
            score = _compute_score(possible_name, full_name)
            scored.append((full_name, score, repo))

        # Sort by score descending
        scored.sort(key=lambda x: x[1], reverse=True)

        # Build list of result dicts with confidence
        results = []
        for full_name, score, repo in scored:
            results.append(
                {
                    "name": full_name,
                    "url": repo["html_url"],
                    "description": repo.get("description"),
                    "default_branch": repo["default_branch"],
                    "confidence": round(score, 2),
                }
            )

        # Apply filters in priority order
        if min_confidence is not None:
            results = [r for r in results if r["confidence"] >= min_confidence]
        elif tolerance_percent is not None:
            if results:
                best_score = results[0]["confidence"]
                threshold = best_score - tolerance_percent
                results = [r for r in results if r["confidence"] >= threshold]
        elif top_n is not None:
            results = results[:top_n]
        # else: return all results

        if not results:
            return []

        return results

    return []


@gh_mcp.tool
def search_github(
    query: str,
    search_type: str = "repositories",
    per_page: int = 10,
    max_retries: int = 3,
    token: Optional[str] = None,
) -> List[Dict[str, Any]]:
    """
    General GitHub search across repositories, code, issues, users, etc.

    Args:
        query: Search string.
        search_type: One of "repositories", "code", "issues", "users".
                     Defaults to "repositories".
        per_page: Number of results to return (max 100).
        max_retries: How many times to retry on rate‑limit or network errors.
        token: Optional GitHub personal access token for authenticated requests
               (higher rate limit). If not provided, the function will look for
               the GITHUB_TOKEN environment variable.

    Returns:
        List of result dictionaries. Each dict contains the raw item fields
        returned by the GitHub Search API for the given search_type, plus a
        "search_type" field indicating the type of result.
    """
    # Resolve token: argument overrides env var
    if token is None:
        token = os.getenv("GITHUB_TOKEN")

    # Validate search_type
    allowed = {"repositories", "code", "issues", "users"}
    if search_type not in allowed:
        # Default to repositories if invalid
        search_type = "repositories"

    # Format the query for the GitHub Search API
    q = quote(query)
    url = f"https://api.github.com/search/{search_type}?q={q}&per_page={per_page}"

    # GitHub requires a User-Agent header for all scripts
    headers = {
        "Accept": "application/vnd.github+json",
        "User-Agent": "Mozilla/5.0 (Windows NT 10.0; Win64; x64) NonoBot/1.0",
    }
    if token:
        headers["Authorization"] = f"token {token}"

    retries = 0
    while retries <= max_retries:
        try:
            response = requests.get(url, headers=headers, timeout=10)
        except requests.RequestException as e:
            # Network error
            retries += 1
            if retries > max_retries:
                return []
            time.sleep(2 ** retries)  # exponential backoff
            continue

        # Handle Rate Limiting (HTTP 403 or 429) safely
        if response.status_code in [403, 429]:
            reset_time = int(response.headers.get("X-RateLimit-Reset", time.time() + 30))
            sleep_duration = max(1, reset_time - int(time.time()))
            time.sleep(sleep_duration)
            retries += 1
            continue  # retry after waiting

        if response.status_code != 200:
            return []

        try:
            data = response.json()
        except ValueError:
            return []

        items = data.get("items", [])
        if not items:
            return []

        # Annotate each item with the search_type for clarity
        results = []
        for item in items:
            item_copy = item.copy()
            item_copy["search_type"] = search_type
            results.append(item_copy)

        return results

    return []


# ----------------------- Repository Analyzer Tools -----------------------

def _github_api_url(owner: str, repo: str, path: str = "") -> str:
    """Construct the GitHub API URL for repository contents."""
    encoded_owner = quote(owner)
    encoded_repo = quote(repo)
    encoded_path = quote(path) if path else ""
    if encoded_path:
        return f"https://api.github.com/repos/{encoded_owner}/{encoded_repo}/contents/{encoded_path}"
    else:
        return f"https://api.github.com/repos/{encoded_owner}/{encoded_repo}/contents"


def _get_github_json(url: str, token: Optional[str], max_retries: int = 3) -> Any:
    """Fetch JSON from a GitHub API URL with rate‑limit handling."""
    headers = {
        "Accept": "application/vnd.github+json",
        "User-Agent": "Mozilla/5.0 (Windows NT 10.0; Win64; x64) NonoBot/1.0",
    }
    if token:
        headers["Authorization"] = f"token {token}"

    retries = 0
    while retries <= max_retries:
        try:
            resp = requests.get(url, headers=headers, timeout=10)
        except requests.RequestException:
            retries += 1
            if retries > max_retries:
                return None
            time.sleep(2 ** retries)
            continue

        if resp.status_code in [403, 429]:
            reset = int(resp.headers.get("X-RateLimit-Reset", time.time() + 30))
            sleep_for = max(1, reset - int(time.time()))
            time.sleep(sleep_for)
            retries += 1
            continue

        if resp.status_code != 200:
            return None

        try:
            return resp.json()
        except ValueError:
            return None

    return None


def _is_binary(content_bytes: bytes) -> bool:
    """Heuristic to detect binary content: check for null byte or high proportion of non‑ASCII."""
    if b"\x00" in content_bytes:
        return True
    # If more than 30% of bytes are outside ASCII range, treat as binary
    non_ascii = sum(1 for b in content_bytes if b >= 128)
    return non_ascii > len(content_bytes) * 0.3


@gh_mcp.tool
def get_readme(
    owner: str,
    repo: str,
    token: Optional[str] = None,
) -> Optional[Dict[str, Any]]:
    """
    Fetch the README.md file of a repository.

    Args:
        owner: Repository owner (user or organization).
        repo: Repository name.
        token: Optional GitHub personal access token; if not given,
               reads from GITHUB_TOKEN environment variable.

    Returns:
        A dict with keys: 'name', 'path', 'sha', 'size', 'url', 'html_url',
        'git_url', 'download_url', 'type', 'content' (decoded string),
        'encoding', or None if not found / on error.
    """
    if token is None:
        token = os.getenv("GITHUB_TOKEN")

    url = _github_api_url(owner, repo, "README.md")
    data = _get_github_json(url, token)
    if not data or isinstance(data, list):
        # Sometimes README may be named with different case; try common alternatives
        for alt in ["readme.md", "Readme.md", "README.MD", "README"]:
            data = _get_github_json(_github_api_url(owner, repo, alt), token)
            if data and not isinstance(data, list):
                break
        else:
            return None

    # GitHub returns content base64‑encoded
    if data.get("encoding") == "base64" and "content" in data:
        try:
            raw = base64.b64decode(data["content"])
            # Try to decode as UTF‑8; if fails, we still keep raw bytes?
            data["content"] = raw.decode("utf-8")
        except Exception:
            # If decoding fails, keep as base64 string? We'll return None for safety.
            return None
    return data


@gh_mcp.tool
def get_repo_structure(
    owner: str,
    repo: str,
    token: Optional[str] = None,
) -> List[Dict[str, Any]]:
    """
    Retrieve the full repository structure (recursive) as a flat list.

    Args:
        owner: Repository owner.
        repo: Repository name.
        token: Optional GitHub personal access token; if not given,
               reads from GITHUB_TOKEN environment variable.

    Returns:
        List of dicts, each representing a file or directory with keys:
        'name', 'path', 'sha', 'size', 'url', 'html_url', 'git_url',
        'download_url', 'type'. Returns empty list on error.
    """
    if token is None:
        token = os.getenv("GITHUB_TOKEN")

    structure: List[Dict[str, Any]] = []
    # Stack of paths to process; start with root
    stack: List[str] = [""]

    while stack:
        path = stack.pop()
        url = _github_api_url(owner, repo, path)
        data = _get_github_json(url, token)
        if not data:
            continue
        # If the path is a file, data is a dict; if a directory, data is a list
        if isinstance(data, dict):
            structure.append(data)
        elif isinstance(data, list):
            for item in data:
                structure.append(item)
                if item.get("type") == "dir":
                    stack.append(item["path"])
        else:
            # Unexpected format
            continue

    return structure


@gh_mcp.tool
def get_file_content(
    owner: str,
    repo: str,
    path: str,
    token: Optional[str] = None,
) -> Optional[str]:
    """
    Fetch the content of a single file in the repository.

    Args:
        owner: Repository owner.
        repo: Repository name.
        path: Path to the file inside the repository.
        token: Optional GitHub personal access token; if not given,
               reads from GITHUB_TOKEN environment variable.

    Returns:
        The file content as a UTF‑8 string if the file is text and
        successfully decoded; None if the file is binary, not found,
        or on error.
    """
    if token is None:
        token = os.getenv("GITHUB_TOKEN")

    url = _github_api_url(owner, repo, path)
    data = _get_github_json(url, token)
    if not data or isinstance(data, list):
        return None

    if data.get("encoding") == "base64" and "content" in data:
        try:
            raw = base64.b64decode(data["content"])
            # Try to decode as UTF‑8; if fails, treat as binary
            return raw.decode("utf-8")
        except Exception:
            return None
    return None


@gh_mcp.tool
def get_all_text_contents(
    owner: str,
    repo: str,
    token: Optional[str] = None,
) -> Dict[str, str]:
    """
    Retrieve the contents of all non‑binary files in the repository.

    Args:
        owner: Repository owner.
        repo: Repository name.
        token: Optional GitHub personal access token; if not given,
               reads from GITHUB_TOKEN environment variable.

    Returns:
        A dictionary mapping file paths to their UTF‑8 string contents.
        Binary files are skipped. Returns empty dict on error or if no
        text files found.
    """
    if token is None:
        token = os.getenv("GITHUB_TOKEN")

    result: Dict[str, str] = {}
    stack: List[str] = [""]

    while stack:
        path = stack.pop()
        url = _github_api_url(owner, repo, path)
        data = _get_github_json(url, token)
        if not data:
            continue
        if isinstance(data, dict):
            # Single file
            if data.get("type") == "file":
                content_str = get_file_content(owner, repo, data["path"], token)
                if content_str is not None:
                    result[data["path"]] = content_str
        elif isinstance(data, list):
            for item in data:
                if item.get("type") == "dir":
                    stack.append(item["path"])
                elif item.get("type") == "file":
                    content_str = get_file_content(owner, repo, item["path"], token)
                    if content_str is not None:
                        result[item["path"]] = content_str
        # else ignore unexpected format

    return result


if __name__ == "__main__":
    # This allows running the module directly for testing
    gh_mcp.run()