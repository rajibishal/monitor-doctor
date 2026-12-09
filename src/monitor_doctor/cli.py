"""Command-line interface."""

from __future__ import annotations

import argparse
import sys
from pathlib import Path

from . import __version__
from .config import load_config
from .fetch import fetch_from_api, load_from_file
from .fixes import write_fixes
from .report import to_csv, to_html, to_json, to_text, to_xlsx
from .rules import RULES, SEVERITY_ORDER, audit

WRITERS = {"text": to_text, "json": to_json, "csv": to_csv, "html": to_html}


def build_parser() -> argparse.ArgumentParser:
    p = argparse.ArgumentParser(
        prog="monitor-doctor",
        description="Audit Datadog monitors for missing tags, silent alerts, no-data gaps and more. Read-only.",
    )
    p.add_argument("--version", action="version", version=f"%(prog)s {__version__}")
    sub = p.add_subparsers(dest="command", required=True)

    a = sub.add_parser("audit", help="audit monitors and write a report")
    a.add_argument("--input", metavar="FILE", help="read monitors from a JSON export instead of the API")
    a.add_argument("--config", metavar="FILE", help="TOML config (default: see README)")
    a.add_argument("--tags", metavar="TAGS", help="only monitors with these tags, e.g. 'env:prod'")
    a.add_argument("--format", choices=[*WRITERS, "xlsx"], default="text")
    a.add_argument("--out", metavar="FILE", help="write the report here (default: stdout; required for xlsx)")
    a.add_argument("--fix-dir", metavar="DIR", help="write corrected monitor JSON files for fixable findings")
    a.add_argument("--fail-on", choices=["high", "medium", "low", "none"], default="none",
                   help="exit 1 if any finding is at or above this severity (for CI)")

    sub.add_parser("rules", help="list the audit rules")
    return p


def main(argv: list[str] | None = None) -> int:
    args = build_parser().parse_args(argv)

    if args.command == "rules":
        for r in RULES.values():
            print(f"{r.id}  {r.severity:6}  {'fixable' if r.fixable else '       '}  {r.name}: {r.description}")
        return 0

    try:
        cfg = load_config(args.config)
        if args.input:
            monitors = load_from_file(args.input)
        else:
            monitors = fetch_from_api(cfg.api_url, args.tags)
    except (OSError, ValueError, RuntimeError) as exc:
        print(f"error: {exc}", file=sys.stderr)
        return 2

    findings = audit(monitors, cfg)

    if args.format == "xlsx":
        if not args.out:
            print("error: --format xlsx needs --out FILE.xlsx", file=sys.stderr)
            return 2
        to_xlsx(monitors, findings, cfg, args.out)
    else:
        output = WRITERS[args.format](monitors, findings, cfg)
        if args.out:
            Path(args.out).parent.mkdir(parents=True, exist_ok=True)
            Path(args.out).write_text(output, encoding="utf-8")
        else:
            sys.stdout.write(output)

    if args.out:
        print(f"Report written to {args.out} ({len(findings)} findings, {len(monitors)} monitors)", file=sys.stderr)

    if args.fix_dir:
        written = write_fixes(monitors, findings, cfg, args.fix_dir)
        print(f"Wrote {len(written)} fixed monitor file(s) to {args.fix_dir}", file=sys.stderr)

    if args.fail_on != "none":
        limit = SEVERITY_ORDER[args.fail_on]
        if any(SEVERITY_ORDER[f.rule.severity] <= limit for f in findings):
            return 1
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
