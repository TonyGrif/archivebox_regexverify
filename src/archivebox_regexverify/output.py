"""Formatting the final results of a crawl.

Attributes:
    format_plain: List the allowed URLs, one per line.
    format_by_depth: List the allowed URLs under a heading for each depth.
    format_json: Describe every URL in one JSON document.
"""

import json
from collections.abc import Iterable, Mapping
from itertools import groupby

from archivebox_regexverify.crawler import Result


def format_plain(results: Iterable[Result]) -> str:
    """List the allowed URLs, one per line.

    Args:
        results: The results of the crawl.

    Returns:
        The URLs in the order they were discovered.
    """
    return "\n".join(result.url for result in results if result.allowed)


def format_by_depth(results: Iterable[Result]) -> str:
    """List the allowed URLs under a heading for each depth.

    Args:
        results: The results of the crawl, in order of depth.

    Returns:
        The grouped URLs, for reading in a terminal.
    """
    allowed = (result for result in results if result.allowed)
    sections = []
    for depth, group in groupby(allowed, key=lambda result: result.depth):
        urls = [f"  {result.url}" for result in group]
        sections.append("\n".join([f"Depth {depth} ({len(urls)})", *urls]))
    return "\n\n".join(sections)


def format_json(
    results: Iterable[Result], errors: Mapping[str, str], *, complete: bool
) -> str:
    """Describe every URL, including excluded ones, in one JSON document.

    Args:
        results: The results of the crawl.
        errors: Why pages could not be loaded, by URL.
        complete: Whether every page that should be searched for links was.

    Returns:
        The indented JSON document.
    """
    urls = [
        {
            "url": result.url,
            "depth": result.depth,
            "parent": result.parent,
            "status": "allowed" if result.allowed else "excluded",
            "reason": result.reason or None,
            "error": errors.get(result.url),
        }
        for result in results
    ]
    return json.dumps(
        {"complete": complete, "urls": urls}, indent=2, ensure_ascii=False
    )
