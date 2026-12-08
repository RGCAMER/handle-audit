"""Command line entry point for handle-audit."""

from __future__ import annotations

import argparse
import csv
import io
import json
import re
import sys
import time
from typing import Any, Dict, List, Optional, Sequence

from . import __version__
from .audit import DEFAULT_DELAY, DEFAULT_WORKERS, audit, summarize
from .config import ConfigError, load_platforms
from .http import DEFAULT_USER_AGENT, Fetcher

#: Handles across the supported platforms: letters, digits, dot, dash, underscore.
HANDLE_RE = re.compile(r"^[A-Za-z0-9](?:[A-Za-z0-9._-]{0,38}[A-Za-z0-9])?$")

EXIT_OK = 0
EXIT_ERROR = 2
EXIT_TAKEN = 3


def build_parser():
    # type: () -> argparse.ArgumentParser
    parser = argparse.ArgumentParser(
        prog="handle-audit",
        description="Check one username across 20 platforms: taken, free, or unknown.",
        epilog="Exit codes: 0 = finished, 2 = bad input or config, 3 = --strict and a name is taken.",
    )
    parser.add_argument("handle", nargs="?", help="the username to check, for example 'teamtox'")
    parser.add_argument("--only", metavar="LIST", help="comma-separated platforms to check")
    parser.add_argument("--skip", metavar="LIST", help="comma-separated platforms to leave out")
    parser.add_argument("--json", action="store_true", help="print JSON")
    parser.add_argument("--csv", action="store_true", help="print CSV")
    parser.add_argument("--config", metavar="PATH", help="JSON file with extra or overriding platforms")
    parser.add_argument("--workers", type=int, default=DEFAULT_WORKERS, help="parallel requests (default %(default)s)")
    parser.add_argument("--timeout", type=float, default=10.0, help="seconds per request (default %(default)s)")
    parser.add_argument("--retries", type=int, default=2, help="retries per request (default %(default)s)")
    parser.add_argument("--delay", type=float, default=DEFAULT_DELAY, help="seconds between requests (default %(default)s)")
    parser.add_argument("--user-agent", default=DEFAULT_USER_AGENT, help="User-Agent header to send")
    parser.add_argument("--strict", action="store_true", help="exit 3 when any platform reports taken")
    parser.add_argument("--quiet", "-q", action="store_true", help="print the summary line only")
    parser.add_argument("--list-platforms", action="store_true", help="print the platforms and exit")
    parser.add_argument("--version", action="version", version="handle-audit " + __version__)
    return parser


def _split_names(value):
    # type: (Optional[str]) -> Optional[List[str]]
    if not value:
        return None
    names = [part.strip().lower() for part in value.split(",") if part.strip()]
    return names or None


def select_platforms(platforms, only=None, skip=None):
    # type: (List[Dict[str, Any]], Optional[List[str]], Optional[List[str]]) -> List[Dict[str, Any]]
    """Apply --only and --skip, and reject names that do not exist."""
    known = [platform["name"] for platform in platforms]
    for wanted in (only or []) + (skip or []):
        if wanted not in known:
            raise ValueError("unknown platform %r (see --list-platforms)" % (wanted,))
    selected = platforms
    if only:
        wanted_set = set(only)
        selected = [platform for platform in selected if platform["name"] in wanted_set]
    if skip:
        skipped = set(skip)
        selected = [platform for platform in selected if platform["name"] not in skipped]
    if not selected:
        raise ValueError("no platforms left to check")
    return selected


def render_table(handle, results, summary):
    # type: (str, List[Dict[str, Any]], Dict[str, int]) -> str
    """A fixed-width table: platform, verdict, status, url, reason."""
    rows = [["PLATFORM", "VERDICT", "STATUS", "URL", "REASON"]]
    for result in results:
        rows.append(
            [
                result["platform"],
                result["verdict"],
                "-" if result["status"] is None else str(result["status"]),
                result["url"],
                result["reason"],
            ]
        )
    widths = [max(len(row[column]) for row in rows) for column in range(4)]
    lines = ["handle: %s" % (handle,), ""]
    for row in rows:
        cells = [row[column].ljust(widths[column]) for column in range(4)]
        lines.append("  ".join(cells + [row[4]]).rstrip())
    lines.append("")
    lines.append(summary_line(summary))
    return "\n".join(lines)


def summary_line(summary):
    # type: (Dict[str, int]) -> str
    return "summary: %d taken, %d free, %d unknown (%d platforms)" % (
        summary["taken"],
        summary["free"],
        summary["unknown"],
        summary["total"],
    )


def render_json(handle, results, summary):
    # type: (str, List[Dict[str, Any]], Dict[str, int]) -> str
    payload = {
        "handle": handle,
        "generated_at": time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime()),
        "summary": summary,
        "results": results,
    }
    return json.dumps(payload, indent=2, ensure_ascii=False)


CSV_COLUMNS = ("platform", "verdict", "status", "url", "reason", "elapsed_ms", "checked_url")


def render_csv(results):
    # type: (List[Dict[str, Any]]) -> str
    buffer = io.StringIO()
    writer = csv.DictWriter(buffer, fieldnames=CSV_COLUMNS, extrasaction="ignore", lineterminator="\n")
    writer.writeheader()
    for result in results:
        row = dict(result)
        if row.get("status") is None:
            row["status"] = ""
        writer.writerow(row)
    return buffer.getvalue().rstrip("\n")


def render_platforms(platforms):
    # type: (List[Dict[str, Any]]) -> str
    lines = []
    for platform in platforms:
        lines.append("%-12s %s" % (platform["name"], platform["url"]))
    return "\n".join(lines)


def main(argv=None):
    # type: (Optional[Sequence[str]]) -> int
    parser = build_parser()
    args = parser.parse_args(argv)

    try:
        platforms = load_platforms(extra_path=args.config)
    except ConfigError as exc:
        print("handle-audit: %s" % (exc,), file=sys.stderr)
        return EXIT_ERROR

    if args.list_platforms:
        print(render_platforms(platforms))
        return EXIT_OK

    if not args.handle:
        parser.print_usage(sys.stderr)
        print("handle-audit: give a username to check", file=sys.stderr)
        return EXIT_ERROR

    handle = args.handle.strip()
    if handle.startswith("@"):
        handle = handle[1:]
    if not HANDLE_RE.match(handle):
        print(
            "handle-audit: %r is not a valid username (letters, digits, dot, dash, underscore; 2-40 characters)"
            % (args.handle,),
            file=sys.stderr,
        )
        return EXIT_ERROR

    try:
        selected = select_platforms(platforms, _split_names(args.only), _split_names(args.skip))
    except ValueError as exc:
        print("handle-audit: %s" % (exc,), file=sys.stderr)
        return EXIT_ERROR

    if args.workers < 1:
        print("handle-audit: --workers must be at least 1", file=sys.stderr)
        return EXIT_ERROR
    if args.timeout <= 0:
        print("handle-audit: --timeout must be greater than 0", file=sys.stderr)
        return EXIT_ERROR

    fetcher = Fetcher(timeout=args.timeout, retries=args.retries, user_agent=args.user_agent)
    results = audit(handle, selected, fetcher=fetcher, workers=args.workers, delay=args.delay)
    summary = summarize(results)

    if args.json:
        print(render_json(handle, results, summary))
    elif args.csv:
        print(render_csv(results))
    elif args.quiet:
        print(summary_line(summary))
    else:
        print(render_table(handle, results, summary))

    if args.strict and summary["taken"]:
        return EXIT_TAKEN
    return EXIT_OK


if __name__ == "__main__":  # pragma: no cover
    sys.exit(main())
