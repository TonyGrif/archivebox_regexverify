import json

from archivebox_regexverify.crawler import Result
from archivebox_regexverify.output import format_by_depth, format_json, format_plain

ROOT = "https://example.com/"
RESULTS = [
    Result(ROOT, 0, None, True),
    Result(f"{ROOT}a", 1, ROOT, True),
    Result(f"{ROOT}x", 1, ROOT, False, "matches no allow pattern"),
    Result(f"{ROOT}ü", 1, ROOT, True),
]


def test_plain_lists_allowed_urls() -> None:
    assert format_plain(RESULTS) == f"{ROOT}\n{ROOT}a\n{ROOT}ü"


def test_by_depth_groups_allowed_urls() -> None:
    assert format_by_depth(RESULTS) == (
        f"Depth 0 (1)\n  {ROOT}\n\nDepth 1 (2)\n  {ROOT}a\n  {ROOT}ü"
    )


def test_json_includes_excluded_urls_and_errors() -> None:
    text = format_json(RESULTS, {f"{ROOT}a": "HTTP 404"}, complete=False)

    document = json.loads(text)
    assert document["complete"] is False
    assert [entry["status"] for entry in document["urls"]] == [
        "allowed",
        "allowed",
        "excluded",
        "allowed",
    ]
    assert document["urls"][1]["error"] == "HTTP 404"
    assert document["urls"][2]["reason"] == "matches no allow pattern"
    assert f"{ROOT}ü" in text
