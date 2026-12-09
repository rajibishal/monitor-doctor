"""Audit rules. Each rule looks at one monitor (or all monitors) and
returns findings. Rules never change the monitor; fixes live in fixes.py.
"""

from __future__ import annotations

import fnmatch
import re
from collections import defaultdict
from dataclasses import dataclass
from typing import Callable

from .config import Config

HIGH, MEDIUM, LOW = "high", "medium", "low"
SEVERITY_ORDER = {HIGH: 0, MEDIUM: 1, LOW: 2}

METRIC_RE = re.compile(r"([A-Za-z_][\w]*(?:\.[\w]+)+)\s*\{")
HANDLE_RE = re.compile(r"(?<![\w{])@([A-Za-z0-9_+\-]+(?:\.[A-Za-z0-9_+\-]+)*(?:@[A-Za-z0-9\-]+(?:\.[A-Za-z0-9\-]+)+)?)")
GROUP_BY_RE = re.compile(r"\bby\s*\{")
TEMPLATE_RE = re.compile(r"\{\{.*?\}\}", re.S)
NO_QUERY = {"", "no_query"}


@dataclass(frozen=True)
class Rule:
    id: str
    name: str
    severity: str
    fixable: bool
    description: str


@dataclass
class Finding:
    rule: Rule
    monitor_id: object
    monitor_name: str
    detail: str


RULES: dict[str, Rule] = {
    r.id: r
    for r in [
        Rule("MD001", "missing-required-tags", MEDIUM, True,
             "Monitor lacks one or more required tag keys, so it can't be filtered or routed."),
        Rule("MD002", "no-notification", HIGH, True,
             "Message has no @handle, so the alert reaches nobody."),
        Rule("MD003", "warning-threshold", LOW, True,
             "Warning threshold set although the team alerts on critical only."),
        Rule("MD004", "db-no-data-disabled", HIGH, True,
             "Database connectivity monitor won't alert if the database stops reporting (notify_no_data off)."),
        Rule("MD005", "missing-evaluation-delay", MEDIUM, True,
             "Cloud metric arrives late but the monitor has no or a short evaluation delay, causing false alerts."),
        Rule("MD006", "muted-indefinitely", MEDIUM, False,
             "Monitor is muted with no end time and may be forgotten."),
        Rule("MD007", "multi-alert-without-context", LOW, False,
             "Multi-alert monitor's message uses no {{template variables}}, so the alert doesn't say which host or service."),
        Rule("MD008", "unknown-handle", MEDIUM, False,
             "Message notifies a handle that isn't in the allowed list."),
        Rule("MD009", "duplicate-query", LOW, False,
             "Another monitor has the same type and query, so alerts fire twice."),
    ]
}


# ---------- helpers -------------------------------------------------------

def metrics_in(query: str) -> list[str]:
    return METRIC_RE.findall(query or "")


def handles_in(message: str) -> list[str]:
    # Ignore text inside {{ }} such as {{#is_match "@db.name" "x"}}: not a handle.
    text = TEMPLATE_RE.sub(" ", message or "")
    found = [h.rstrip(".") for h in HANDLE_RE.findall(text)]
    # "@view.name" or "@http.status_code" are attribute names, not handles:
    # real handles are emails or dot-free names like slack-ops / pagerduty-x.
    return [h for h in found if "@" in h or "." not in h]


def tag_keys(tags: list[str]) -> set[str]:
    return {t.split(":", 1)[0].strip().lower() for t in tags or []}


def options(monitor: dict) -> dict:
    return monitor.get("options") or {}


def is_database_monitor(monitor: dict, cfg: Config) -> bool:
    query = (monitor.get("query") or "").lower()
    prefixes = tuple(p.lower() for p in cfg.no_data_metric_prefixes)
    # Service checks such as "oracle.can_connect".over(...): the connectivity check.
    if monitor.get("type") == "service check" and any(f'"{p}' in query for p in prefixes):
        return True
    if cfg.no_data_scope != "all":
        return False
    return any(m.lower().startswith(prefixes) for m in metrics_in(query))


def is_low_frequency(monitor: dict, cfg: Config) -> bool:
    if monitor.get("type") not in ("metric alert", "query alert"):
        return False
    prefixes = tuple(p.lower() for p in cfg.low_frequency_prefixes)
    return any(m.lower().startswith(prefixes) for m in metrics_in(monitor.get("query", "")))


# ---------- per-monitor rules --------------------------------------------

def _md001(m: dict, cfg: Config) -> str | None:
    missing = [k for k in cfg.required_tags if k.lower() not in tag_keys(m.get("tags", []))]
    return f"missing tag keys: {', '.join(missing)}" if missing else None


def _md002(m: dict, cfg: Config) -> str | None:
    return None if handles_in(m.get("message", "")) else "no @notification handle in message"


def _md003(m: dict, cfg: Config) -> str | None:
    # Service checks store consecutive-check counts in thresholds, not levels.
    if not cfg.critical_only or m.get("type") == "service check":
        return None
    warning = (options(m).get("thresholds") or {}).get("warning")
    return f"warning threshold = {warning}" if warning is not None else None


def _md004(m: dict, cfg: Config) -> str | None:
    if is_database_monitor(m, cfg) and not options(m).get("notify_no_data"):
        return "database monitor with notify_no_data off"
    return None


def _md005(m: dict, cfg: Config) -> str | None:
    if not is_low_frequency(m, cfg):
        return None
    delay = options(m).get("evaluation_delay") or 0
    if delay < cfg.min_evaluation_delay:
        return f"evaluation_delay = {delay}s (want >= {cfg.min_evaluation_delay}s)"
    return None


def _md006(m: dict, cfg: Config) -> str | None:
    silenced = options(m).get("silenced") or {}
    forever = [scope for scope, until in silenced.items() if until is None]
    return f"muted with no end time on: {', '.join(forever)}" if forever else None


def _md007(m: dict, cfg: Config) -> str | None:
    query, message = m.get("query", ""), m.get("message", "")
    if GROUP_BY_RE.search(query) and "{{" not in message.replace("{{#", "").replace("{{/", ""):
        return "grouped query but message has no {{variables}}"
    return None


def _md008(m: dict, cfg: Config) -> str | None:
    if not cfg.allowed_handles:
        return None
    patterns = [h.lstrip("@").lower() for h in cfg.allowed_handles]
    unknown = sorted({
        h for h in handles_in(m.get("message", ""))
        if not any(fnmatch.fnmatchcase(h.lower(), p) for p in patterns)
    })
    return f"handles not allowed: {', '.join('@' + h for h in unknown)}" if unknown else None


PER_MONITOR: dict[str, Callable[[dict, Config], str | None]] = {
    "MD001": _md001, "MD002": _md002, "MD003": _md003, "MD004": _md004,
    "MD005": _md005, "MD006": _md006, "MD007": _md007, "MD008": _md008,
}


# ---------- cross-monitor rules -------------------------------------------

def _md009(monitors: list[dict]) -> list[tuple[dict, str]]:
    groups: dict[tuple, list[dict]] = defaultdict(list)
    for m in monitors:
        key = (m.get("type"), re.sub(r"\s+", "", m.get("query") or ""))
        # Synthetics and some other types have no real query ("no_query").
        if key[1].lower() not in NO_QUERY and m.get("type") != "synthetics alert":
            groups[key].append(m)
    out = []
    for group in groups.values():
        if len(group) > 1:
            for m in group:
                others = ", ".join(str(o.get("id")) for o in group if o is not m)
                out.append((m, f"same query as monitor(s) {others}"))
    return out


# ---------- runner ---------------------------------------------------------

def audit(monitors: list[dict], cfg: Config) -> list[Finding]:
    disabled = {r.upper() for r in cfg.disabled_rules}
    findings: list[Finding] = []
    for m in monitors:
        for rule_id, check in PER_MONITOR.items():
            if rule_id in disabled:
                continue
            detail = check(m, cfg)
            if detail:
                findings.append(Finding(RULES[rule_id], m.get("id"), m.get("name", ""), detail))
    if "MD009" not in disabled:
        for m, detail in _md009(monitors):
            findings.append(Finding(RULES["MD009"], m.get("id"), m.get("name", ""), detail))
    findings.sort(key=lambda f: (SEVERITY_ORDER[f.rule.severity], f.rule.id, str(f.monitor_id)))
    return findings


PENALTY = {HIGH: 30, MEDIUM: 15, LOW: 5}


def health_score(monitors: list[dict], findings: list[Finding]) -> int:
    """Average per-monitor score: 100 minus 30/15/5 per high/medium/low finding."""
    if not monitors:
        return 100
    penalty: dict[object, int] = defaultdict(int)
    for f in findings:
        penalty[f.monitor_id] += PENALTY[f.rule.severity]
    scores = [max(0, 100 - penalty[m.get("id")]) for m in monitors]
    return round(sum(scores) / len(scores))
