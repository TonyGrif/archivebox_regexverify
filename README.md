# ArchiveBox Regex Verify

Preview which pages [ArchiveBox](https://github.com/ArchiveBox/ArchiveBox) would
archive from a starting URL, a depth, and your URL filters, without archiving
anything.

The filter rules follow ArchiveBox **v0.9.77**. Older versions, such as v0.7,
may match URLs differently.

## Requirements

- [uv](https://docs.astral.sh/uv/)
- Chromium or Google Chrome, on your `PATH` or given with `--browser-path`

## Usage

`abrv` is short for `archivebox-regexverify`.

```shell
# Every page within one link of the start
uv run abrv 'https://example.com/' --depth 1

# Only the docs, two links deep, logging why each link was excluded
uv run abrv 'https://example.com/docs/' -d 2 --allow '^https://example\.com/docs/' -v

# Save the list of pages to a file
uv run abrv 'https://example.com/' -d 1 > pages.txt
```

Always quote URLs and patterns!

Progress is logged to standard error while the crawl runs, and the pages that would be
archived are listed on standard output at the end. They are grouped by depth in a terminal,
and one per line when piped. Ctrl+C stops the crawl and lists what was found so far.

Run `uv run abrv --help` for all options. The main ones:

| Option | Meaning |
|---|---|
| `-d`, `--depth` | Links to follow, 0 to 4. The default, 0, checks only the starting URL |
| `--allow`, `--deny` | Filter patterns. Repeat them to add more |
| `--no-default-deny` | Don't apply ArchiveBox's default deny list |
| `--max-urls` | Stop after this many pages, like `CRAWL_MAX_URLS` |
| `--max-fetches` | Load at most this many pages (default 100) |
| `--scroll` | Scroll each page to load more links. Adds up to 20 seconds per page |
| `-v`, `--verbose` | Log every link, with the reason if it was excluded |
| `-q`, `--quiet` | Log only warnings and errors |
| `--json` | Print one JSON document, including excluded URLs |

The exit code is 0 on success, 1 if the starting page or the browser could not
be loaded, 2 for invalid input, and 130 if interrupted. The log says so if the
result is incomplete.

## How ArchiveBox Matches URLs

- **Regexes are case-sensitive and match anywhere in the URL.** Use `^` and `$` to
  anchor them, and `(?i)` to ignore case.
- **Simple patterns are domains, not regexes.** This applies to any pattern made
  only of letters, digits and `_ . * : -`.
  - `example.com` matches that domain and its subdomains.
  - `*.example.com` matches only the subdomains.
  - `blog` does not match `/blog/`. Use `(blog)` or `/blog/`.
  - `.*` matches nothing.
- **Commas don't separate patterns.** ArchiveBox's `--help` says they do, but it
  only splits on newlines. Here, repeat the option instead.
- **Deny wins over allow.**
- **Setting a denylist replaces the default**, which covers CSS, fonts and some
  Hacker News links.
- **Filters apply to the starting URL too.** If it is excluded, nothing is
  archived.
- **Excluded pages are never visited**, so pages linked only from them are not
  found.
- **Invalid regexes are silently ignored** by ArchiveBox. `abrv` reports an error.

Some results look odd but follow ArchiveBox's code:

- `/docs/` and `/docs` can both appear, because two link finders treat trailing
  slashes differently.
- Script and image URLs can appear as pages, because any absolute URL in the HTML
  counts as a link.
- `/page` and `/page#section` are separate pages.

## Limitations

- **Sites that block automated browsers** often can't be previewed. `abrv` sends a
  random browser user agent on each run, but does nothing else to avoid blocks, and
  challenges such as Cloudflare's usually still stop it. ArchiveBox sends its own
  Chrome's user agent and hides one other sign of automation, so it may be blocked
  on different sites.
- **Results can vary between runs**, because some sites send different pages, and so
  different links, to different browsers.
- **Scrolling is off by default**, and `abrv` never clicks "load more" buttons.
  ArchiveBox does both. It also scrolls less on some social media feeds and
  articles than `--scroll` does.
- ArchiveBox's ad blocker, popup closer, cookies and logins are not reproduced.
- Feeds, JSON, plain text and Office documents are not searched for links.
- Pages already in your collection (`ONLY_NEW`) and your ArchiveBox server's own
  URLs are not excluded.
- Some unusual Unicode hostnames, such as `☃.net`, are rejected.
- The rules come from reading ArchiveBox's source and may change in later
  versions.

## Development

```shell
uv run ruff check .
uv run ruff format --check .
uv run ty check
uv run pytest --cov
```

Tests that need Chromium are skipped if it isn't installed.

## Credits

The filter rules and link discovery are adapted from ArchiveBox and
[abx-plugins](https://github.com/ArchiveBox/abx-plugins) by Nick Sweeting, under
the MIT License. See [THIRD_PARTY_LICENSES](THIRD_PARTY_LICENSES).

## License

MIT. See [LICENSE](LICENSE).

## AI Disclosure

Most of this project's code, tests, and documentation were written with
[Claude Code](https://claude.com/claude-code), using Opus 5.6, under
the direction of the project's author.
