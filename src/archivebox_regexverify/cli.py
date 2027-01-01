"""Command-line interface for previewing an ArchiveBox crawl.

Attributes:
    main: Run the command-line interface.
"""

import click

from archivebox_regexverify.fetch import (
    DEFAULT_USER_AGENT,
    FetchError,
    create_client,
    fetch_page,
)
from archivebox_regexverify.filters import (
    DEFAULT_DENYLIST,
    InvalidPatternError,
    UrlFilters,
    pattern_warnings,
)
from archivebox_regexverify.links import extract_links
from archivebox_regexverify.urls import iri_to_uri, validate_url


@click.command(context_settings={"help_option_names": ["-h", "--help"]})
@click.argument("url")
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
    "--timeout",
    type=click.FloatRange(min=0, min_open=True),
    default=30.0,
    show_default=True,
    help="Seconds to wait for the server.",
)
@click.option(
    "--user-agent",
    default=DEFAULT_USER_AGENT,
    show_default=True,
    help="User agent to send when fetching pages.",
)
def main(
    url: str,
    allow: tuple[str, ...],
    deny: tuple[str, ...],
    no_default_deny: bool,
    timeout: float,
    user_agent: str,
) -> None:
    """Preview which pages ArchiveBox would archive, starting from URL.

    Fetches the starting page and checks the links on it, like a crawl with
    depth 1. Deeper links are not followed yet.
    """
    try:
        url = validate_url(url)
    except ValueError as err:
        raise click.BadParameter(str(err), param_hint="URL") from err
    filters = _build_filters(allow, deny, use_default_deny=not no_default_deny)

    if not _report(url, filters):
        click.echo(
            "The starting URL is excluded, so ArchiveBox would archive nothing.",
            err=True,
        )
        return

    try:
        with create_client(timeout=timeout, user_agent=user_agent) as client:
            page = fetch_page(client, url)
    except FetchError as err:
        raise click.ClickException(f"Could not fetch {url}: {err}") from err
    if page.html is None:
        kind = page.content_type or "unknown type"
        click.echo(f"The page is not HTML ({kind}), so it has no links.", err=True)
        return

    start = iri_to_uri(url)
    links = [x for x in extract_links(page.html, page.url) if iri_to_uri(x) != start]
    allowed = sum([_report(link, filters) for link in links])
    click.echo(
        f"Found {len(links)} links: {allowed} allowed, {len(links) - allowed} excluded.",
        err=True,
    )


def _report(url: str, filters: UrlFilters) -> bool:
    """Print whether a URL passes the filters, and return the outcome."""
    decision = filters.check(url)
    if decision.allowed:
        click.echo(url)
    else:
        click.echo(f"Excluded: {url} ({decision.reason})", err=True)
    return decision.allowed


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
