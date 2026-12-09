#!/usr/bin/env python3
"""Stop private data from reaching GitHub.

Scans every file that git would commit (or every file, outside git) for:
  * words from your private denylist (company names, hostnames, app names)
  * strings that look like Datadog API keys (32 hex) or app keys (40 hex)
  * email addresses that are not on example.com / example.org / example.net
  * private IP addresses (10.x, 172.16-31.x, 192.168.x)

Denylist locations (one term per line, # for comments), all optional:
  $PRIVACY_DENYLIST, ~/.config/monitor-doctor/privacy-denylist, ./.privacy-denylist

Exit code 1 if anything is found. Run it before every push, or install it as
a git pre-commit hook with scripts/install-hooks.sh.
"""

from __future__ import annotations

import os
import re
import subprocess
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
SKIP_DIRS = {".git", ".venv", "venv", "__pycache__", "build", "dist", ".pytest_cache"}
SKIP_FILES = {".privacy-denylist"}
SAFE_EMAIL_DOMAINS = ("example.com", "example.org", "example.net")

PATTERNS = {
    "possible Datadog API key": re.compile(r"(?<![0-9a-fA-F])[0-9a-f]{32}(?![0-9a-fA-F])"),
    "possible Datadog app key": re.compile(r"(?<![0-9a-fA-F])[0-9a-f]{40}(?![0-9a-fA-F])"),
    "email address": re.compile(r"[A-Za-z0-9._%+\-]+@([A-Za-z0-9\-]+(?:\.[A-Za-z0-9\-]+)*\.[A-Za-z]{2,})"),
    "private IP address": re.compile(
        r"\b(?:10\.\d{1,3}|172\.(?:1[6-9]|2\d|3[01])|192\.168)\.\d{1,3}\.\d{1,3}\b"
    ),
}


def denylist_terms() -> list[str]:
    candidates = [
        os.environ.get("PRIVACY_DENYLIST"),
        str(Path.home() / ".config" / "monitor-doctor" / "privacy-denylist"),
        str(ROOT / ".privacy-denylist"),
    ]
    terms: list[str] = []
    for c in candidates:
        if c and Path(c).expanduser().is_file():
            for line in Path(c).expanduser().read_text(encoding="utf-8").splitlines():
                line = line.split("#", 1)[0].strip()
                if line:
                    terms.append(line.lower())
    return sorted(set(terms))


def files_to_scan() -> list[Path]:
    try:
        out = subprocess.run(
            ["git", "ls-files", "--cached", "--others", "--exclude-standard"],
            cwd=ROOT, capture_output=True, text=True, check=True,
        ).stdout
        return [ROOT / p for p in out.splitlines() if p and (ROOT / p).is_file()]
    except (subprocess.CalledProcessError, FileNotFoundError):
        # Not a git repo yet: scan everything that isn't obviously generated.
        files = []
        for path in ROOT.rglob("*"):
            if path.is_file() and not (set(path.relative_to(ROOT).parts) & SKIP_DIRS):
                files.append(path)
        return files


def scan() -> list[str]:
    terms = denylist_terms()
    problems: list[str] = []
    for path in files_to_scan():
        if path.name in SKIP_FILES:
            continue
        rel = path.relative_to(ROOT)
        lowered_name = str(rel).lower()
        for term in terms:
            if term in lowered_name:
                problems.append(f"{rel}: file name contains denylisted term")
        try:
            text = path.read_text(encoding="utf-8")
        except (UnicodeDecodeError, OSError):
            continue
        for lineno, line in enumerate(text.splitlines(), 1):
            low = line.lower()
            for term in terms:
                if term in low:
                    problems.append(f"{rel}:{lineno}: denylisted term")
            for label, pattern in PATTERNS.items():
                for match in pattern.finditer(line):
                    if label == "email address" and match.group(1).lower().endswith(SAFE_EMAIL_DOMAINS):
                        continue
                    problems.append(f"{rel}:{lineno}: {label}")
    return problems


def main() -> int:
    terms = denylist_terms()
    problems = scan()
    if problems:
        print("Privacy check FAILED. Remove these before pushing:")
        for p in problems:
            print("  " + p)
        return 1
    print(f"Privacy check passed ({len(terms)} denylist terms, {len(files_to_scan())} files scanned).")
    return 0


if __name__ == "__main__":
    sys.exit(main())
