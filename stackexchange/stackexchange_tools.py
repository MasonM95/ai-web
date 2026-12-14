"""
Stack Exchange tools for MCP (Model Context Protocol).

Free and keyless through the Stack Exchange API 2.3. Without a key the same
IP gets 300 calls per day, which is enough for research but not for heavy
use. Answers arrive as HTML and are converted to plain text here.

The 'site' argument is the API site name, not the domain: "stackoverflow",
"superuser", "serverfault", "askubuntu", "math" and so on.
"""

from __future__ import annotations

import os
from datetime import datetime, timezone
from typing import Any, Dict, List

os.environ.setdefault("FASTMCP_LOG_LEVEL", "INFO")

from fastmcp import FastMCP

from common.http import clamp, fetch_json, page_slice, strip_tags

se_mcp = FastMCP(name="StackExchange")

API = "https://api.stackexchange.com/2.3"


def _site(value: str) -> str:
    return (value or "stackoverflow").strip().lower()


def _date(epoch: Any) -> str:
    try:
        return datetime.fromtimestamp(int(epoch), tz=timezone.utc).isoformat()
    except (TypeError, ValueError, OSError):
        return ""


def _get(path: str, name: str, **params: Any) -> Dict[str, Any]:
    data = fetch_json(f"{API}/{path}", params=params, name=name)
    if data.get("error_message"):
        raise RuntimeError(f"Stack Exchange error: {data['error_message']}")
    return data


def _question(item: Dict[str, Any], body: bool = False) -> Dict[str, Any]:
    out: Dict[str, Any] = {
        "id": item.get("question_id"),
        "title": item.get("title"),
        "link": item.get("link"),
        "score": item.get("score"),
        "answers": item.get("answer_count"),
        "answered": bool(item.get("is_answered")),
        "views": item.get("view_count"),
        "created": _date(item.get("creation_date")),
        "tags": item.get("tags") or [],
        "author": (item.get("owner") or {}).get("display_name"),
    }
    if body:
        out["body"] = strip_tags(item.get("body") or "", keep_newlines=True)[:4000]
    return out


@se_mcp.tool
def search_questions(
    query: str,
    site: str = "stackoverflow",
    limit: int = 10,
    offset: int = 0,
) -> List[Dict[str, Any]]:
    """
    Search questions on a Stack Exchange site.

    Args:
        query: Words to find ("python asyncio timeout").
        site: API site name (default "stackoverflow").
        limit: Maximum questions (default 10, max 30).
        offset: Number of questions to skip, for the next page (default 0).

    Returns:
        List of questions with 'id', 'title', 'link', 'score', 'answers',
        'answered', 'views', 'created', 'tags' and 'author'. Call
        ``get_question`` with an 'id' to read the body and the answers.
    """
    query = query.strip()
    if not query:
        raise ValueError("Give words to search for.")

    offset = clamp(offset, 0, 70)
    data = _get(
        "search/advanced",
        "Stack Exchange search",
        order="desc",
        sort="relevance",
        q=query,
        site=_site(site),
        pagesize=clamp(offset + limit, 1, 100),
    )
    return page_slice([_question(item) for item in data.get("items", [])], offset, clamp(limit, 1, 30))


@se_mcp.tool
def get_question(question_id: int, site: str = "stackoverflow", answers: int = 3) -> Dict[str, Any]:
    """
    Read one question with its top answers.

    Args:
        question_id: Numeric id from ``search_questions``.
        site: API site name (default "stackoverflow").
        answers: Number of answers to include, by votes (default 3, max 10).

    Returns:
        Dict with the question fields plus 'body' and an 'answers' list of
        'score', 'accepted', 'author', 'created' and 'body'.
    """
    data = _get(
        f"questions/{int(question_id)}",
        "Stack Exchange question",
        site=_site(site),
        filter="withbody",
    )
    items = data.get("items", [])
    if not items:
        raise RuntimeError(f"No question {question_id} on {_site(site)}.")
    question = _question(items[0], body=True)

    data = _get(
        f"questions/{int(question_id)}/answers",
        "Stack Exchange answers",
        site=_site(site),
        sort="votes",
        order="desc",
        pagesize=clamp(answers, 1, 10),
        filter="withbody",
    )
    question["answers"] = [
        {
            "score": item.get("score"),
            "accepted": bool(item.get("is_accepted")),
            "author": (item.get("owner") or {}).get("display_name"),
            "created": _date(item.get("creation_date")),
            "body": strip_tags(item.get("body") or "", keep_newlines=True)[:4000],
        }
        for item in data.get("items", [])
    ]
    return question


if __name__ == "__main__":
    se_mcp.run()
