"""Look up cited references in arXiv, Crossref, OpenAlex and Semantic Scholar.

Each service is read over HTTPS without credentials. Set REFS_MAILTO to an
address of your choice to join the polite pools of Crossref and OpenAlex.
All network access goes through the ``get`` argument, so tests replace it.
A found record always carries the database's own title, authors, year and
identifiers; nothing from the citing text is copied into it.
"""

from __future__ import annotations

import json
import os
import re
import urllib.parse
import urllib.request
import xml.etree.ElementTree as ET
from typing import Any, Callable

from refs_match import CONFIRMED, authors_agree, score, status

Getter = Callable[[str], bytes]
Record = dict[str, Any]

_ATOM = {"a": "http://www.w3.org/2005/Atom"}
_IDENTIFIER_LOOKUPS = ("arxiv", "crossref")  # lookups by arXiv ID or DOI, as opposed to title searches
_ARXIV_ID = re.compile(r"^(?:arxiv:)?([a-z.-]*/?\d{4}\.?\d{3,5})(?:v\d+)?$", re.IGNORECASE)


def http_get(url: str) -> bytes:
    """Fetch a URL with a descriptive User-Agent and a 20 second timeout."""
    mailto = os.environ.get("REFS_MAILTO", "")
    agent = "paper-survey-refs/1" + (f" (mailto:{mailto})" if mailto else "")
    request = urllib.request.Request(url, headers={"User-Agent": agent})
    with urllib.request.urlopen(request, timeout=20) as response:
        return response.read()


def normalize_arxiv(value: str) -> str:
    """Return the bare arXiv id without prefix or version, or "" if it is not one."""
    match = _ARXIV_ID.match(value.strip())
    return match.group(1).lower() if match else ""


def normalize_doi(value: str) -> str:
    """Return a lower-case DOI without a resolver prefix."""
    doi = value.strip().lower()
    for prefix in ("https://doi.org/", "http://doi.org/", "doi:"):
        doi = doi[len(prefix) :] if doi.startswith(prefix) else doi
    return doi


def from_arxiv(arxiv_id: str, get: Getter) -> list[Record]:
    """Fetch one arXiv entry by id."""
    url = "https://export.arxiv.org/api/query?" + urllib.parse.urlencode({"id_list": arxiv_id})
    root = ET.fromstring(get(url))
    records = []
    for entry in root.findall("a:entry", _ATOM):
        title = " ".join((entry.findtext("a:title", "", _ATOM)).split())
        if not title or title.lower() == "error":
            continue
        published = entry.findtext("a:published", "", _ATOM)
        records.append(
            {
                "title": title,
                "authors": [a.findtext("a:name", "", _ATOM) for a in entry.findall("a:author", _ATOM)],
                "year": int(published[:4]) if published[:4].isdigit() else None,
                "arxiv_id": arxiv_id,
                "doi": "",
                "venue": "arXiv",
                "url": f"https://arxiv.org/abs/{arxiv_id}",
                "source": "arxiv",
            }
        )
    return records


def _crossref_record(item: dict[str, Any]) -> Record:
    authors = [
        ", ".join(p for p in (a.get("family"), a.get("given")) if p) or a.get("name", "")
        for a in item.get("author", [])
    ]
    parts = (item.get("issued") or {}).get("date-parts") or [[None]]
    doi = normalize_doi(item.get("DOI", ""))
    return {
        "title": " ".join(((item.get("title") or [""])[0]).split()),
        "authors": authors,
        "year": parts[0][0] if parts and parts[0] else None,
        "arxiv_id": "",
        "doi": doi,
        "venue": (item.get("container-title") or [""])[0],
        "url": f"https://doi.org/{doi}" if doi else item.get("URL", ""),
        "source": "crossref",
    }


def from_crossref_doi(doi: str, get: Getter) -> list[Record]:
    """Fetch one Crossref work by DOI."""
    data = json.loads(get("https://api.crossref.org/works/" + urllib.parse.quote(doi)))
    return [_crossref_record(data["message"])]


def search_crossref(title: str, get: Getter) -> list[Record]:
    """Search Crossref by bibliographic title."""
    query = urllib.parse.urlencode({"query.bibliographic": title, "rows": 5})
    data = json.loads(get("https://api.crossref.org/works?" + query))
    return [_crossref_record(item) for item in data["message"].get("items", [])]


def search_openalex(title: str, get: Getter) -> list[Record]:
    """Search OpenAlex works by title."""
    data = json.loads(get("https://api.openalex.org/works?" + urllib.parse.urlencode({"search": title, "per-page": 5})))
    records = []
    for work in data.get("results", []):
        doi = normalize_doi(work.get("doi") or "")
        source = ((work.get("primary_location") or {}).get("source") or {}).get("display_name", "")
        records.append(
            {
                "title": work.get("display_name") or "",
                "authors": [(a.get("author") or {}).get("display_name", "") for a in work.get("authorships", [])],
                "year": work.get("publication_year"),
                "arxiv_id": "",
                "doi": doi,
                "venue": source or "",
                "url": f"https://doi.org/{doi}" if doi else work.get("id", ""),
                "source": "openalex",
            }
        )
    return records


def search_semantic_scholar(title: str, get: Getter) -> list[Record]:
    """Search Semantic Scholar papers by title."""
    fields = "title,authors,year,externalIds,url,venue"
    query = urllib.parse.urlencode({"query": title, "limit": 5, "fields": fields})
    data = json.loads(get("https://api.semanticscholar.org/graph/v1/paper/search?" + query))
    records = []
    for paper in data.get("data", []):
        ids = paper.get("externalIds") or {}
        records.append(
            {
                "title": paper.get("title") or "",
                "authors": [a.get("name", "") for a in paper.get("authors", [])],
                "year": paper.get("year"),
                "arxiv_id": normalize_arxiv(ids.get("ArXiv", "")),
                "doi": normalize_doi(ids.get("DOI", "")),
                "venue": paper.get("venue") or "",
                "url": paper.get("url") or "",
                "source": "semantic_scholar",
            }
        )
    return records


def _text(value: Any) -> str:
    """Scout output is untrusted: anything that is not a string counts as missing."""
    return value if isinstance(value, str) else ""


def resolve(ref: dict[str, Any], get: Getter = http_get) -> dict[str, Any]:
    """Find the best-matching record for one cited reference.

    Identifier lookups run first; title searches follow until a record scores
    as confirmed. Network or format errors are recorded, not raised.
    """
    arxiv_id = normalize_arxiv(_text(ref.get("arxiv_id")))
    doi = normalize_doi(_text(ref.get("doi")))
    title = _text(ref.get("title"))
    lookups: list[tuple[str, Callable[[], list[Record]]]] = []
    if arxiv_id:
        lookups.append(("arxiv", lambda: from_arxiv(arxiv_id, get)))
    if doi:
        lookups.append(("crossref", lambda: from_crossref_doi(doi, get)))
    if title:
        lookups += [
            ("crossref search", lambda: search_crossref(title, get)),
            ("openalex search", lambda: search_openalex(title, get)),
            ("semantic scholar search", lambda: search_semantic_scholar(title, get)),
        ]

    best: Record | None = None
    best_score, by_identifier, errors = -1, False, []
    for name, lookup in lookups:
        if best and _status(ref, best, best_score, by_identifier) == "confirmed":
            break
        if best_score >= CONFIRMED and not ref.get("authors"):
            break  # no later title search could corroborate it; one that names other authors keeps looking
        try:
            found = lookup()
        except Exception as exc:  # one failing service must not stop the others
            errors.append(f"{name}: {type(exc).__name__}: {exc}")
            continue
        for record in found:
            value = score(ref, record)
            if value > best_score:
                best, best_score, by_identifier = record, value, name in _IDENTIFIER_LOOKUPS

    value = max(best_score, 0)
    return {
        "cited": ref,
        "found": best,
        "score": value,
        "status": _status(ref, best, value, by_identifier) if best else "not_found",
        "errors": errors,
    }


def _status(ref: dict[str, Any], best: Record, value: int, by_identifier: bool) -> str:
    return status(value, by_identifier or authors_agree(ref, best))
