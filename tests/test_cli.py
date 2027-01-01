import pytest
from click.testing import CliRunner, Result

from archivebox_regexverify import main


def run(*args: str) -> Result:
    return CliRunner().invoke(main, args)


def test_allowed_url_is_printed_to_stdout() -> None:
    result = run("https://example.com/docs/", "--allow", "/docs/")

    assert result.exit_code == 0
    assert result.stdout == "https://example.com/docs/\n"
    assert result.stderr == ""


def test_excluded_url_is_explained_on_stderr() -> None:
    result = run("https://example.com/about", "--allow", "/docs/")

    assert result.exit_code == 0
    assert result.stdout == ""
    assert "matches no allow pattern" in result.stderr
    assert "would archive nothing" in result.stderr


@pytest.mark.parametrize(
    ("options", "allowed"),
    [
        ([], False),
        (["--deny", ""], False),
        (["--deny", "/private/"], True),
        (["--no-default-deny"], True),
    ],
)
def test_default_denylist_can_be_replaced(options: list[str], allowed: bool) -> None:
    result = run("https://example.com/site.css", *options)

    assert bool(result.stdout) is allowed


def test_suspicious_pattern_warns() -> None:
    result = run("https://example.com/blog/", "--allow", "blog")

    assert "Warning: 'blog' is read as a domain" in result.stderr


@pytest.mark.parametrize(
    "args",
    [("example.com",), ("https://example.com/", "--allow", "(unclosed")],
)
def test_bad_input_exits_with_usage_error(args: tuple[str, ...]) -> None:
    assert run(*args).exit_code == 2
