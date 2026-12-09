"""Build corrected monitor JSON for fixable findings.

The output is a clean monitor definition you can review and import in the
Datadog UI (Monitors > New Monitor > Import from JSON). Nothing is sent to
Datadog by this tool.
"""

from __future__ import annotations

import copy
import json
import re
from collections import defaultdict
from pathlib import Path

from .config import Config
from .rules import Finding

IMPORT_FIELDS = ("name", "type", "query", "message", "tags", "options", "priority")


def fix_monitor(monitor: dict, rule_ids: set[str], cfg: Config) -> tuple[dict, list[str]]:
    m = copy.deepcopy(monitor)
    opts = m.setdefault("options", {})
    notes: list[str] = []

    if "MD001" in rule_ids:
        tags = list(m.get("tags") or [])
        have = {t.split(":", 1)[0].lower() for t in tags}
        for key in cfg.required_tags:
            if key.lower() not in have:
                value = cfg.fix_tags.get(key, "todo")
                tags.append(f"{key}:{value}")
                notes.append(f"added tag {key}:{value}")
        m["tags"] = tags

    if "MD002" in rule_ids and cfg.fix_notification_handle:
        handle = cfg.fix_notification_handle
        handle = handle if handle.startswith("@") else "@" + handle
        m["message"] = (m.get("message") or "").rstrip() + f"\n\nNotify: {handle}"
        notes.append(f"added notification {handle}")

    if "MD003" in rule_ids:
        thresholds = opts.get("thresholds") or {}
        thresholds.pop("warning", None)
        thresholds.pop("warning_recovery", None)
        opts["thresholds"] = thresholds
        notes.append("removed warning threshold")

    if "MD004" in rule_ids:
        opts["notify_no_data"] = True
        opts.setdefault("no_data_timeframe", 10)
        notes.append("enabled notify_no_data")

    if "MD005" in rule_ids:
        opts["evaluation_delay"] = max(opts.get("evaluation_delay") or 0, cfg.min_evaluation_delay)
        notes.append(f"set evaluation_delay to {opts['evaluation_delay']}s")

    clean = {k: m[k] for k in IMPORT_FIELDS if k in m}
    return clean, notes


def write_fixes(monitors: list[dict], findings: list[Finding], cfg: Config, out_dir: str) -> list[Path]:
    fixable: dict[object, set[str]] = defaultdict(set)
    for f in findings:
        if f.rule.fixable:
            fixable[f.monitor_id].add(f.rule.id)
    out = Path(out_dir)
    out.mkdir(parents=True, exist_ok=True)
    written = []
    for m in monitors:
        ids = fixable.get(m.get("id"))
        if not ids:
            continue
        fixed, notes = fix_monitor(m, ids, cfg)
        if not notes:
            continue
        slug = re.sub(r"[^a-z0-9]+", "-", (m.get("name") or "monitor").lower()).strip("-")[:60]
        path = out / f"{m.get('id')}-{slug}.json"
        path.write_text(json.dumps(fixed, indent=2) + "\n", encoding="utf-8")
        written.append(path)
    return written
