"""Command-line interface for previewing an ArchiveBox crawl.

Attributes:
    main: Run the command-line interface.
"""

import json
from contextlib import ExitStack

import click

from archivebox_regexverify.browser import Browser, BrowserError, Page, open_browser
from archivebox_regexverify.crawler import Crawler, LoadFailure, Result
from archivebox_regexverify.filters import (
    DEFAULT_DENYLIST,
    InvalidPatternError,
    UrlFilters,
    pattern_warnings,
)
from archivebox_regexverify.urls import iri_to_uri, validate_url


@click.command(context_settings={"help_option_names": ["-h", "--help"]})
@click.argument("url")
@click.option(
    "-d",
    "--depth",
    type=click.IntRange(0, 4),
    default=0,
    show_default=True,
    help="Follow links up to this many hops away.",
)
@click.option(
    "--allow",
    metavar="PATTERN",
    multiple=True,
    help="Only archive URLs matching this pattern (URL_ALLOWLIST). Repeatable.",
)
@click.option(
    "--deny",
    metavar="PATTERN",
    multiple=True,
    help="Never archive URLs matching this pattern (URL_DENYLIST). Repeatable. "
    "Replaces ArchiveBox's default denylist.",
)
@click.option(
    "--no-default-deny",
    is_flag=True,
    help="Do not apply ArchiveBox's default denylist.",
)
@click.option(
    "--max-urls",
    type=click.IntRange(min=0),
    default=0,
    show_default=True,
    help="Stop after this many pages, like CRAWL_MAX_URLS. 0 means no limit.",
)
@click.option(
    "--max-fetches",
    type=click.IntRange(min=0),
    default=100,
    show_default=True,
    help="Load at most this many pages to look for links. 0 means no limit.",
)
@click.option(
    "--delay",
    type=click.FloatRange(min=0),
    default=0.5,
    show_default=True,
    help="Seconds to wait between loading pages.",
)
@click.option(
    "--timeout",
    type=click.FloatRange(min=0, min_open=True),
    default=30.0,
    show_default=True,
    help="Seconds to wait for each page to load.",
)
@click.option(
    "--scroll",
    is_flag=True,
    help="Scroll down each page to load more links, like ArchiveBox. Adds up to "
    "20 seconds per page.",
)
@click.option("--user-agent", help="User agent to send. [default: the browser's own]")
@click.option(
    "--browser-path",
    type=click.Path(exists=True, dir_okay=False),
    help="Chromium or Chrome to use. [default: found on the PATH]",
)
@click.option(
    "--show-excluded", is_flag=True, help="Also list excluded URLs, with the reason."
)
@click.option(
    "--json",
    "as_json",
    is_flag=True,
    help="Print one JSON document with every URL, including excluded ones.",
)
def main(
    url: str,
    depth: int,
    allow: tuple[str, ...],
    deny: tuple[str, ...],
    no_default_deny: bool,
    max_urls: int,
    max_fetches: int,
    delay: float,
    timeout: float,
    scroll: bool,
    user_agent: str | None,
    browser_path: str | None,
    show_excluded: bool,
    as_json: bool,
) -> None:
    """Preview which pages ArchiveBox would archive, starting from URL.

    Pages are loaded in headless Chromium to find their links. Nothing is
    archived. Quote URLs and patterns to protect them from the shell.
    """
    try:
        url = validate_url(url)
        iri_to_uri(url)
    except ValueError as err:
        raise click.BadParameter(str(err), param_hint="URL") from err
    filters = _build_filters(allow, deny, use_default_deny=not no_default_deny)

    results: list[Result] = []
    errors: dict[str, str] = {}
    with ExitStack() as stack:
        browser: Browser | None = None

        def fetch(page_url: str) -> Page:
            # Start the browser only once a page has to be loaded.
            nonlocal browser
            if browser is None:
                browser = stack.enter_context(
                    open_browser(
                        timeout=timeout,
                        path=browser_path,
                        user_agent=user_agent,
                        scroll=scroll,
                    )
                )
            return browser.fetch(page_url)

        crawler = Crawler(
            fetch,
            filters,
            max_depth=depth,
            max_urls=max_urls,
            max_fetches=max_fetches,
            delay=delay,
        )
        try:
            for event in crawler.run(url):
                if isinstance(event, LoadFailure):
                    errors[event.url] = event.error
                    click.echo(f"Could not load {event.url}: {event.error}", err=True)
                    continue
                results.append(event)
                if not as_json:
                    _print_result(event, show_excluded=show_excluded)
        except BrowserError as err:
            raise click.ClickException(str(err)) from err

    if as_json:
        _print_json(results, errors, complete=crawler.complete)
    _print_summary(crawler, max_urls=max_urls, max_fetches=max_fetches)
    if url in errors:
        raise click.exceptions.Exit(1)


def _print_result(result: Result, *, show_excluded: bool) -> None:
    """Print an allowed URL to stdout, or an excluded one to stderr."""
    if result.allowed:
        click.echo(result.url)
    elif show_excluded or result.parent is None:
        click.echo(f"Excluded: {result.url} ({result.reason})", err=True)


def _print_json(
    results: list[Result], errors: dict[str, str], *, complete: bool
) -> None:
    """Print every result as one JSON document."""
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
    document = {"complete": complete, "urls": urls}
    click.echo(json.dumps(document, indent=2, ensure_ascii=False))


def _print_summary(crawler: Crawler, *, max_urls: int, max_fetches: int) -> None:
    """Print the totals, and anything that makes the result incomplete."""
    if not crawler.allowed:
        click.echo(
            "The starting URL is excluded, so ArchiveBox would archive nothing.",
            err=True,
        )
        return
    click.echo(
        f"ArchiveBox would archive {crawler.allowed} page(s). "
        f"{crawler.excluded} excluded.",
        err=True,
    )
    if crawler.reached_max_urls:
        click.echo(
            f"Stopped at --max-urls {max_urls}. ArchiveBox may pick different pages "
            "once it reaches the limit.",
            err=True,
        )
    if crawler.failed:
        click.echo(
            f"Incomplete: {crawler.failed} page(s) could not be loaded.", err=True
        )
    if crawler.unchecked:
        click.echo(
            f"Incomplete: {crawler.unchecked} page(s) were not searched for links "
            f"because of --max-fetches {max_fetches}.",
            err=True,
        )


def _build_filters(
    allow: tuple[str, ...], deny: tuple[str, ...], *, use_default_deny: bool
) -> UrlFilters:
    """Build the crawl filters and print warnings about suspicious patterns."""
    # Like ArchiveBox, an empty denylist value leaves the default in place.
    if use_default_deny and not any(deny):
        deny = (DEFAULT_DENYLIST,)
    try:
        filters = UrlFilters.from_values(allow, deny)
    except InvalidPatternError as err:
        raise click.UsageError(str(err)) from err
    for pattern in dict.fromkeys(filters.allow + filters.deny):
        for warning in pattern_warnings(pattern):
            click.echo(f"Warning: {warning}", err=True)
    return filters
