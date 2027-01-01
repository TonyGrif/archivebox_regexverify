"""Command-line interface for previewing an ArchiveBox crawl.

Attributes:
    main: Run the command-line interface.
"""

import click

from archivebox_regexverify.filters import (
    DEFAULT_DENYLIST,
    InvalidPatternError,
    UrlFilters,
    pattern_warnings,
)
from archivebox_regexverify.urls import validate_url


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
def main(
    url: str, allow: tuple[str, ...], deny: tuple[str, ...], no_default_deny: bool
) -> None:
    """Preview which pages ArchiveBox would archive, starting from URL.

    Only the starting URL is checked so far; links are not followed yet.
    """
    try:
        url = validate_url(url)
    except ValueError as err:
        raise click.BadParameter(str(err), param_hint="URL") from err
    filters = _build_filters(allow, deny, use_default_deny=not no_default_deny)

    decision = filters.check(url)
    if decision.allowed:
        click.echo(url)
    else:
        click.echo(f"Excluded: {url} ({decision.reason})", err=True)
        click.echo(
            "The starting URL is excluded, so ArchiveBox would archive nothing.",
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
