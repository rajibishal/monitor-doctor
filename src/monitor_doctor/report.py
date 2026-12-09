"""Report writers: text (terminal), JSON, CSV, HTML and optional Excel."""

from __future__ import annotations

import csv
import html
import io
import json
from collections import Counter
from datetime import datetime, timezone

from . import __version__
from .config import Config
from .rules import HIGH, LOW, MEDIUM, RULES, Finding, health_score

COLUMNS = ["severity", "rule", "rule_name", "monitor_id", "monitor_name", "detail", "fixable", "link"]


def rows(findings: list[Finding], cfg: Config) -> list[dict]:
    return [
        {
            "severity": f.rule.severity,
            "rule": f.rule.id,
            "rule_name": f.rule.name,
            "monitor_id": f.monitor_id,
            "monitor_name": f.monitor_name,
            "detail": f.detail,
            "fixable": "yes" if f.rule.fixable else "no",
            "link": f"{cfg.app_url}/monitors/{f.monitor_id}",
        }
        for f in findings
    ]


def summary(monitors: list[dict], findings: list[Finding]) -> dict:
    sev = Counter(f.rule.severity for f in findings)
    affected = {f.monitor_id for f in findings}
    return {
        "monitors_scanned": len(monitors),
        "monitors_with_findings": len(affected),
        "clean_monitors": len(monitors) - len(affected),
        "findings": len(findings),
        "high": sev[HIGH],
        "medium": sev[MEDIUM],
        "low": sev[LOW],
        "health_score": health_score(monitors, findings),
        "by_rule": dict(sorted(Counter(f.rule.id for f in findings).items())),
    }


def to_text(monitors, findings, cfg) -> str:
    s = summary(monitors, findings)
    lines = [
        f"monitor-doctor {__version__}  |  config: {cfg.source}",
        f"Scanned {s['monitors_scanned']} monitors: {s['findings']} findings "
        f"({s['high']} high, {s['medium']} medium, {s['low']} low). "
        f"Health score {s['health_score']}/100.",
        "",
    ]
    for f in findings:
        lines.append(f"[{f.rule.severity.upper():6}] {f.rule.id} {f.monitor_id} {f.monitor_name!r}: {f.detail}")
    return "\n".join(lines) + "\n"


def to_json(monitors, findings, cfg) -> str:
    return json.dumps({"summary": summary(monitors, findings), "findings": rows(findings, cfg)}, indent=2, default=str) + "\n"


def to_csv(monitors, findings, cfg) -> str:
    buf = io.StringIO()
    writer = csv.DictWriter(buf, fieldnames=COLUMNS)
    writer.writeheader()
    writer.writerows(rows(findings, cfg))
    return buf.getvalue()


def to_xlsx(monitors, findings, cfg, path: str) -> None:
    try:
        from openpyxl import Workbook
        from openpyxl.styles import Font, PatternFill
    except ImportError:
        raise SystemExit("Excel output needs openpyxl:  pip install 'monitor-doctor[excel]'") from None
    wb = Workbook()
    ws = wb.active
    ws.title = "Summary"
    for key, value in summary(monitors, findings).items():
        ws.append([key.replace("_", " ").title(), json.dumps(value) if isinstance(value, dict) else value])
    ws.column_dimensions["A"].width = 26
    ws2 = wb.create_sheet("Findings")
    ws2.append(COLUMNS)
    for cell in ws2[1]:
        cell.font = Font(bold=True, color="FFFFFF")
        cell.fill = PatternFill("solid", fgColor="1F2937")
    for r in rows(findings, cfg):
        ws2.append([str(r[c]) for c in COLUMNS])
    for col, width in zip("ABCDEFGH", (9, 7, 26, 12, 40, 50, 8, 45)):
        ws2.column_dimensions[col].width = width
    ws2.freeze_panes = "A2"
    ws3 = wb.create_sheet("Rules")
    ws3.append(["rule", "name", "severity", "fixable", "description"])
    for r in RULES.values():
        ws3.append([r.id, r.name, r.severity, "yes" if r.fixable else "no", r.description])
    wb.save(path)


def to_html(monitors, findings, cfg) -> str:
    s = summary(monitors, findings)
    esc = html.escape
    generated = datetime.now(timezone.utc).strftime("%Y-%m-%d %H:%M UTC")
    rule_rows = "".join(
        f"<tr><td>{r.id}</td><td>{esc(r.name)}</td><td><span class='sev {r.severity}'>{r.severity}</span></td>"
        f"<td class='num'>{s['by_rule'].get(r.id, 0)}</td><td>{esc(r.description)}</td></tr>"
        for r in RULES.values()
    )
    finding_rows = "".join(
        f"<tr><td><span class='sev {r['severity']}'>{r['severity']}</span></td><td>{r['rule']}</td>"
        f"<td><a href='{esc(r['link'])}'>{esc(str(r['monitor_id']))}</a></td><td>{esc(r['monitor_name'])}</td>"
        f"<td>{esc(r['detail'])}</td><td>{r['fixable']}</td></tr>"
        for r in rows(findings, cfg)
    ) or "<tr><td colspan='6'>No findings. Every monitor passed.</td></tr>"
    score = s["health_score"]
    score_class = "good" if score >= 80 else "ok" if score >= 50 else "bad"
    return f"""<!DOCTYPE html>
<html lang="en"><head><meta charset="utf-8"><title>monitor-doctor report</title>
<meta name="viewport" content="width=device-width, initial-scale=1">
<style>
:root {{ --fg:#111827; --muted:#6b7280; --line:#e5e7eb; --bg:#f9fafb; --card:#fff;
  --high:#b91c1c; --medium:#b45309; --low:#1d4ed8; --good:#047857; }}
* {{ box-sizing:border-box; }}
body {{ margin:0; font:14px/1.5 -apple-system,BlinkMacSystemFont,"Segoe UI",Roboto,sans-serif; color:var(--fg); background:var(--bg); }}
main {{ max-width:1200px; margin:0 auto; padding:32px 24px; }}
h1 {{ font-size:22px; margin:0 0 4px; }} h2 {{ font-size:16px; margin:32px 0 12px; }}
.meta {{ color:var(--muted); margin-bottom:24px; }}
.cards {{ display:grid; grid-template-columns:repeat(auto-fit,minmax(150px,1fr)); gap:12px; }}
.card {{ background:var(--card); border:1px solid var(--line); border-radius:10px; padding:16px; }}
.card .v {{ font-size:28px; font-weight:600; }} .card .k {{ color:var(--muted); font-size:12px; text-transform:uppercase; letter-spacing:.04em; }}
.good {{ color:var(--good); }} .ok {{ color:var(--medium); }} .bad {{ color:var(--high); }}
table {{ width:100%; border-collapse:collapse; background:var(--card); border:1px solid var(--line); border-radius:10px; overflow:hidden; }}
th, td {{ text-align:left; padding:8px 12px; border-bottom:1px solid var(--line); vertical-align:top; }}
th {{ background:#f3f4f6; font-size:12px; text-transform:uppercase; letter-spacing:.04em; color:var(--muted); }}
td.num {{ text-align:right; font-variant-numeric:tabular-nums; }}
.sev {{ display:inline-block; padding:1px 8px; border-radius:999px; font-size:12px; font-weight:600; color:#fff; }}
.sev.high {{ background:var(--high); }} .sev.medium {{ background:var(--medium); }} .sev.low {{ background:var(--low); }}
a {{ color:var(--low); }}
footer {{ color:var(--muted); margin-top:32px; font-size:12px; }}
</style></head><body><main>
<h1>Datadog monitor health report</h1>
<div class="meta">Generated {generated} by monitor-doctor {__version__}</div>
<div class="cards">
  <div class="card"><div class="k">Health score</div><div class="v {score_class}">{score}/100</div></div>
  <div class="card"><div class="k">Monitors scanned</div><div class="v">{s['monitors_scanned']}</div></div>
  <div class="card"><div class="k">Clean monitors</div><div class="v good">{s['clean_monitors']}</div></div>
  <div class="card"><div class="k">High</div><div class="v bad">{s['high']}</div></div>
  <div class="card"><div class="k">Medium</div><div class="v ok">{s['medium']}</div></div>
  <div class="card"><div class="k">Low</div><div class="v">{s['low']}</div></div>
</div>
<h2>Findings by rule</h2>
<table><thead><tr><th>Rule</th><th>Name</th><th>Severity</th><th>Count</th><th>Why it matters</th></tr></thead>
<tbody>{rule_rows}</tbody></table>
<h2>All findings</h2>
<table><thead><tr><th>Severity</th><th>Rule</th><th>Monitor</th><th>Name</th><th>Detail</th><th>Auto-fix</th></tr></thead>
<tbody>{finding_rows}</tbody></table>
<footer>Health score = average per monitor of 100 minus 30 per high, 15 per medium and 5 per low finding.</footer>
</main></body></html>
"""
