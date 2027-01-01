"""Log output for the command line.

Attributes:
    configure_logging: Send log messages to stderr in a compact format.
"""

import sys

from loguru import logger

_FORMAT = (
    "<dim>{time:HH:mm:ss}</dim> | <level>{level: <7}</level> | <level>{message}</level>"
)


def configure_logging(*, verbose: bool = False, quiet: bool = False) -> None:
    """Send log messages to stderr in a compact format.

    Stdout is left for the results, so that they can be piped. Messages are
    coloured only if stderr is a terminal.

    Args:
        verbose: Whether to include debug messages.
        quiet: Whether to show only warnings and errors.
    """
    level = "DEBUG" if verbose else "WARNING" if quiet else "INFO"
    logger.remove()
    logger.add(sys.stderr, level=level, format=_FORMAT, diagnose=False)
