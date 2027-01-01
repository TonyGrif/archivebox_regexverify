"""Command-line interface for previewing an ArchiveBox crawl.

Attributes:
    main: Run the command-line interface.
"""

import logging
import sys
from contextlib import ExitStack

import click
from loguru import logger

from archivebox_regexverify.browser import Browser, BrowserError, Page, open_browser
from archivebox_regexverify.crawler import Crawler, LoadFailure, PageLoaded, Result
from archivebox_regexverify.filters import (
    DEFAULT_DENYLIST,
    InvalidPatternError,
    UrlFilters,
    pattern_warnings,
)
from archivebox_regexverify.log import configure_logging
from archivebox_regexverify.output import format_by_depth, format_json, format_plain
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
    "-v",
    "--verbose",
    is_flag=True,
    help="Log every link, with the reason if it was excluded.",
)
@click.option("-q", "--quiet", is_flag=True, help="Log only warnings and errors.")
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
    verbose: bool,
    quiet: bool,
    as_json: bool,
) -> None:
    """Preview which pages ArchiveBox would archive, starting from URL.

    Pages are loaded in headless Chromium to find their links. Nothing is
    archived. Quote URLs and patterns to protect them from the shell.

    Progress is logged to stderr, and the pages are listed on stdout at the end.
    """
    if verbose and quiet:
        raise click.UsageError("--verbose and --quiet cannot be used together.")
    configure_logging(verbose=verbose, quiet=quiet)
    try:
        url = validate_url(url)
        iri_to_uri(url)
    except ValueError as err:
        raise click.BadParameter(str(err), param_hint="URL") from err
    filters = _build_filters(allow, deny, use_default_deny=not no_default_deny)

    logger.info(
        "Starting at {} (depth {}, {} allow, {} deny)",
        url,
        depth,
        len(filters.allow),
        len(filters.deny),
    )

    interrupted = False
    results: list[Result] = []
    errors: dict[str, str] = {}
    with ExitStack() as stack:
        browser: Browser | None = None

        def fetch(page_url: str) -> Page:
            # Start the browser only once a page has to be loaded.
            nonlocal browser
            if browser is None:
                logger.debug("Starting the browser")
                browser = stack.enter_context(
                    open_browser(
                        timeout=timeout,
                        path=browser_path,
                        user_agent=user_agent,
                        scroll=scroll,
                    )
                )
            logger.debug("Loading {}", page_url)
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
                _log_event(event, crawler)
                if isinstance(event, Result):
                    results.append(event)
                    if event.parent is None and not event.allowed:
                        logger.warning(
                            "The starting URL is excluded, so ArchiveBox would "
                            "archive nothing: {}",
                            event.reason,
                        )
                elif isinstance(event, LoadFailure):
                    errors[event.url] = event.error
        except BrowserError as err:
            logger.error("{}", err)
            raise click.exceptions.Exit(1) from err
        except KeyboardInterrupt:
            interrupted = True
            # Ctrl+C also stops Playwright's driver, which asyncio would report.
            logging.getLogger("asyncio").setLevel(logging.CRITICAL)

    _log_summary(crawler, max_urls, max_fetches, interrupted=interrupted)
    complete = crawler.complete and not interrupted
    if as_json:
        click.echo(format_json(results, errors, complete=complete))
    elif crawler.allowed and sys.stdout.isatty():
        click.echo(f"\n{format_by_depth(results)}")
    elif crawler.allowed:
        click.echo(format_plain(results))

    if interrupted:
        raise click.exceptions.Exit(130)
    if url in errors:
        raise click.exceptions.Exit(1)


def _log_event(event: Result | PageLoaded | LoadFailure, crawler: Crawler) -> None:
    """Log one step of the crawl."""
    if isinstance(event, Result):
        if event.allowed:
            logger.debug("  allowed   {}", event.url)
        else:
            logger.debug("  excluded  {} ({})", event.url, event.reason)
        return
    progress = f"{crawler.loads} loaded, {crawler.waiting} waiting"
    prefix = f"[{progress}] depth {event.depth}"
    if isinstance(event, LoadFailure):
        logger.warning("{}  {}  could not load: {}", prefix, event.url, event.error)
    elif event.is_html:
        logger.info(
            "{}  {}  {}: {} new, {} excluded",
            prefix,
            event.url,
            _count(event.links, "link"),
            event.allowed,
            event.excluded,
        )
    else:
        kind = event.content_type or "unknown type"
        logger.info("{}  {}  not HTML ({}), no links", prefix, event.url, kind)


def _log_summary(
    crawler: Crawler, max_urls: int, max_fetches: int, *, interrupted: bool
) -> None:
    """Log the totals, and anything that makes the result incomplete."""
    if interrupted:
        logger.warning("Incomplete: interrupted before the crawl finished")
    if crawler.failed:
        logger.warning(
            "Incomplete: {} could not be loaded", _count(crawler.failed, "page")
        )
    if crawler.unchecked:
        logger.warning(
            "Incomplete: {} not searched for links because of --max-fetches {}",
            _count(crawler.unchecked, "page"),
            max_fetches,
        )
    if crawler.reached_max_urls:
        logger.warning(
            "Stopped at --max-urls {}. ArchiveBox may pick different pages once it "
            "reaches the limit",
            max_urls,
        )
    if crawler.allowed:
        logger.success(
            "ArchiveBox would archive {} ({} excluded, {} failed)",
            _count(crawler.allowed, "page"),
            crawler.excluded,
            crawler.failed,
        )


def _count(number: int, noun: str) -> str:
    """Format a number with its noun, such as ``1 page`` or ``2 pages``."""
    return f"{number} {noun}" if number == 1 else f"{number} {noun}s"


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
            logger.warning("{}", warning)
    return filters
