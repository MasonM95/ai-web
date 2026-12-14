"""
Scholarly search tools for MCP (Model Context Protocol).

Three free sources that need no account:

* **OpenAlex** - works, authors and venues. Free metadata, with a small
  keyless daily budget or a free key for 10x that budget.
* **Crossref** - DOI metadata for papers, books and datasets.
* **PubMed** - biomedical papers from the NCBI E-utilities.

A free ``OPENALEX_API_KEY`` is strongly recommended: keyless requests share a
$0.10 daily budget per network, and a key gives $1 per day. A ``mailto``
address puts Crossref in its polite pool. NCBI allows 3 calls a second without
a key and 10 with one. Set these values in ``.env``; all are optional.

Set ``ENABLE_SCHOLAR=false`` to remove this module.
"""

from __future__ import annotations

import os
import re
from typing import Any, Dict, List, Optional
from xml.etree import ElementTree as ET

os.environ.setdefault("FASTMCP_LOG_LEVEL", "INFO")

from fastmcp import FastMCP

from common.http import clamp, fetch, fetch_json

scholar_mcp = FastMCP(name="Scholar")

OPENALEX = "https://api.openalex.org/works"
CROSSREF = "https://api.crossref.org/works"
EUTILS = "https://eutils.ncbi.nlm.nih.gov/entrez/eutils"
PUBMED_URL = "https://pubmed.ncbi.nlm.nih.gov"


def _mailto(name: str) -> str:
    return os.getenv(name, "").strip()


def _authors(names: List[Any], limit: int = 8) -> List[str]:
    clean = [str(name) for name in names if name]
    if len(clean) > limit:
        return clean[:limit] + [f"and {len(clean) - limit} more"]
    return clean


@scholar_mcp.tool
def search_openalex(
    query: str,
    limit: int = 10,
    page: int = 1,
    year_from: Optional[int] = None,
    open_access_only: bool = False,
) -> List[Dict[str, Any]]:
    """
    Search OpenAlex for scholarly works.

    Args:
        query: Words, title, author or topic ("retrieval augmented generation").
        limit: Maximum works (default 10, max 50).
        page: Result page, starting at 1 (default 1). Each page has 'limit' works.
        year_from: Keep works published in or after this year.
        open_access_only: Keep only works with a free full text.

    Returns:
        List of works with 'id', 'title', 'year', 'date', 'doi', 'venue',
        'authors', 'cited_by', 'type', 'open_access' and 'url'.
    """
    query = query.strip()
    if not query:
        raise ValueError("Give words to search for.")

    filters: List[str] = []
    if year_from:
        filters.append(f"from_publication_date:{int(year_from)}-01-01")
    if open_access_only:
        filters.append("is_oa:true")

    params: Dict[str, Any] = {
        "search": query,
        "per-page": clamp(limit, 1, 50),
        "page": clamp(page, 1, 200),
    }
    if filters:
        params["filter"] = ",".join(filters)
    mailto = _mailto("OPENALEX_MAILTO")
    if mailto:
        params["mailto"] = mailto
    api_key = _mailto("OPENALEX_API_KEY")
    if api_key:
        params["api_key"] = api_key

    response = fetch(OPENALEX, params=params, timeout=30)
    if response.status_code == 429:
        raise RuntimeError(
            "OpenAlex free daily budget for this network is used up. Set "
            "OPENALEX_API_KEY (free at openalex.org/settings/api-key) or wait "
            "for midnight UTC."
        )
    if response.status_code != 200:
        raise RuntimeError(f"OpenAlex returned HTTP {response.status_code}: {response.text[:200]}")
    data = response.json()
    works: List[Dict[str, Any]] = []
    for item in data.get("results", []):
        location = item.get("primary_location") or {}
        source = location.get("source") or {}
        oa = item.get("open_access") or {}
        doi = str(item.get("doi") or "").removeprefix("https://doi.org/")
        works.append(
            {
                "id": str(item.get("id") or "").rsplit("/", 1)[-1],
                "title": item.get("display_name") or item.get("title") or "",
                "year": item.get("publication_year"),
                "date": item.get("publication_date"),
                "doi": doi,
                "venue": source.get("display_name") or "",
                "authors": _authors(
                    [(author.get("author") or {}).get("display_name") for author in item.get("authorships", [])]
                ),
                "cited_by": item.get("cited_by_count"),
                "type": item.get("type"),
                "open_access": bool(oa.get("is_oa")),
                "url": location.get("landing_page_url")
                or (f"https://doi.org/{doi}" if doi else item.get("id")),
            }
        )
    return works


def _crossref_authors(item: Dict[str, Any]) -> List[str]:
    names = []
    for author in item.get("author") or []:
        name = " ".join(part for part in (author.get("given"), author.get("family")) if part)
        if not name and author.get("name"):
            name = author["name"]
        names.append(name)
    return _authors(names)


@scholar_mcp.tool
def search_crossref(query: str, limit: int = 10, offset: int = 0) -> List[Dict[str, Any]]:
    """
    Search Crossref for DOI records of papers, books and datasets.

    Args:
        query: Bibliographic words ("attention is all you need").
        limit: Maximum records (default 10, max 50).
        offset: Number of records to skip, for the next page (default 0).

    Returns:
        List of records with 'doi', 'title', 'authors', 'year', 'container',
        'type', 'citations' and 'url'.
    """
    query = query.strip()
    if not query:
        raise ValueError("Give words to search for.")

    params: Dict[str, Any] = {
        "query.bibliographic": query,
        "rows": clamp(limit, 1, 50),
        "offset": clamp(offset, 0, 10000),
        "select": "DOI,title,author,issued,container-title,URL,is-referenced-by-count,type",
    }
    mailto = _mailto("CROSSREF_MAILTO")
    if mailto:
        params["mailto"] = mailto

    data = fetch_json(CROSSREF, params=params, name="Crossref")
    records: List[Dict[str, Any]] = []
    for item in (data.get("message") or {}).get("items", []):
        issued = ((item.get("issued") or {}).get("date-parts") or [[None]])[0]
        year = issued[0] if issued else None
        records.append(
            {
                "doi": item.get("DOI"),
                "title": " ".join(item.get("title") or [])[:500],
                "authors": _crossref_authors(item),
                "year": year,
                "container": " ".join(item.get("container-title") or [])[:300],
                "type": item.get("type"),
                "citations": item.get("is-referenced-by-count"),
                "url": item.get("URL") or (f"https://doi.org/{item.get('DOI')}" if item.get("DOI") else ""),
            }
        )
    return records


def _ncbi_params(**params: Any) -> Dict[str, Any]:
    merged: Dict[str, Any] = {"tool": "ai-web-tools-suite", **params}
    email = _mailto("NCBI_EMAIL")
    key = _mailto("NCBI_API_KEY")
    if email:
        merged["email"] = email
    if key:
        merged["api_key"] = key
    return merged


def _doi_from_summary(item: Dict[str, Any]) -> str:
    for article_id in item.get("articleids") or []:
        if article_id.get("idtype") == "doi":
            return str(article_id.get("value") or "")
    ids = str(item.get("elocationid") or "")
    return ids[4:].strip() if ids.lower().startswith("doi:") else ""


@scholar_mcp.tool
def search_pubmed(query: str, limit: int = 10, offset: int = 0) -> List[Dict[str, Any]]:
    """
    Search PubMed for biomedical papers.

    Args:
        query: PubMed words or fields ("GLP-1 obesity 2025", "au:Smith J").
        limit: Maximum papers (default 10, max 50).
        offset: Number of papers to skip (default 0).

    Returns:
        List of papers with 'pmid', 'title', 'journal', 'published',
        'authors', 'doi' and 'url'.
    """
    query = query.strip()
    if not query:
        raise ValueError("Give words to search for.")

    search = fetch_json(
        f"{EUTILS}/esearch.fcgi",
        params=_ncbi_params(
            db="pubmed",
            term=query,
            retmax=clamp(limit, 1, 50),
            retstart=clamp(offset, 0, 10000),
            retmode="json",
            sort="relevance",
        ),
        name="PubMed search",
    )
    ids = (search.get("esearchresult") or {}).get("idlist") or []
    if not ids:
        return []

    summary = fetch_json(
        f"{EUTILS}/esummary.fcgi",
        params=_ncbi_params(db="pubmed", id=",".join(ids), retmode="json"),
        name="PubMed summary",
    )
    result = summary.get("result") or {}
    papers: List[Dict[str, Any]] = []
    for pmid in result.get("uids") or ids:
        item = result.get(pmid) or {}
        if not item:
            continue
        papers.append(
            {
                "pmid": str(pmid),
                "title": re.sub(r"<[^>]+>", "", item.get("title") or ""),
                "journal": item.get("fulljournalname") or item.get("source") or "",
                "published": item.get("pubdate") or "",
                "authors": _authors([author.get("name") for author in item.get("authors") or []]),
                "doi": _doi_from_summary(item),
                "url": f"{PUBMED_URL}/{pmid}/",
            }
        )
    return papers


def _xml_text(node: Optional[ET.Element]) -> str:
    return " ".join("".join(node.itertext()).split()) if node is not None else ""


@scholar_mcp.tool
def get_pubmed_article(pmid: str) -> Dict[str, Any]:
    """
    Read one PubMed paper, including its abstract.

    Args:
        pmid: PubMed id ("39000000") or a pubmed.ncbi.nlm.nih.gov URL.

    Returns:
        Dict with 'pmid', 'title', 'abstract', 'authors', 'journal', 'year',
        'doi' and 'url'.
    """
    match = re.search(r"(\d{5,9})", pmid)
    if not match:
        raise ValueError("Give a PubMed id or a PubMed URL.")
    number = match.group(1)

    response = fetch(
        f"{EUTILS}/efetch.fcgi",
        params=_ncbi_params(db="pubmed", id=number, retmode="xml"),
        timeout=30,
    )
    if response.status_code != 200:
        raise RuntimeError(f"PubMed returned HTTP {response.status_code}")

    try:
        root = ET.fromstring(response.content)
    except ET.ParseError:
        raise RuntimeError("PubMed returned XML that could not be read.") from None

    article = root.find(".//MedlineCitation/Article")
    if article is None:
        raise RuntimeError(f"PubMed has no paper {number}.")

    abstract_parts = []
    for node in article.findall(".//Abstract/AbstractText"):
        text = _xml_text(node)
        if text:
            label = node.get("Label")
            abstract_parts.append(f"{label}: {text}" if label else text)

    authors = []
    for author in article.findall(".//AuthorList/Author"):
        last, first = _xml_text(author.find("LastName")), _xml_text(author.find("ForeName"))
        name = " ".join(part for part in (first, last) if part) or _xml_text(author.find("CollectiveName"))
        if name:
            authors.append(name)

    doi = ""
    for node in article.findall("ELocationID"):
        if (node.get("EIdType") or "").lower() == "doi":
            doi = _xml_text(node)
            break
    if not doi:
        for node in root.findall(".//ArticleIdList/ArticleId"):
            if (node.get("IdType") or "").lower() == "doi":
                doi = _xml_text(node)
                break

    year = _xml_text(article.find(".//JournalIssue/PubDate/Year")) or _xml_text(
        article.find(".//JournalIssue/PubDate/MedlineDate")
    )
    return {
        "pmid": number,
        "title": _xml_text(article.find("ArticleTitle")),
        "abstract": " ".join(abstract_parts)[:10000],
        "authors": _authors(authors),
        "journal": _xml_text(article.find(".//Journal/Title")),
        "year": year,
        "doi": doi,
        "url": f"{PUBMED_URL}/{number}/",
    }


if __name__ == "__main__":
    scholar_mcp.run()
