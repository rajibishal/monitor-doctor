# monitor-doctor 🩺

[![CI](https://github.com/rajibishal/monitor-doctor/actions/workflows/ci.yml/badge.svg)](https://github.com/rajibishal/monitor-doctor/actions/workflows/ci.yml) ![Python](https://img.shields.io/badge/python-3.11%2B-blue) ![License: MIT](https://img.shields.io/badge/license-MIT-green)

**Find the Datadog monitors that will fail you before an incident does.**

Teams inherit hundreds of monitors: some notify nobody, some never fire when a database goes silent, some flap on late cloud metrics, some were muted "for a minute" a year ago. `monitor-doctor` scans every monitor, flags these problems, scores your monitoring health and writes corrected JSON you can import.

- **Read-only.** It only makes `GET` requests. It never changes anything in Datadog.
- **Zero dependencies.** Pure Python standard library (Excel output is optional).
- **Free to run.** Reading monitors through the API isn't billed by Datadog.
- **Works offline** on a JSON export, so you can try it without any keys.

![HTML report](docs/report.png)

## Quick start

```bash
git clone https://github.com/rajibishal/monitor-doctor && cd monitor-doctor
python3 -m venv .venv && source .venv/bin/activate
pip install .
monitor-doctor audit --input examples/demo_monitors.json --config examples/monitor-doctor.example.toml
```

```
Scanned 10 monitors: 12 findings (2 high, 6 medium, 4 low). Health score 83/100.

[HIGH  ] MD002 1005 '[prod] payments-api error rate': no @notification handle in message
[HIGH  ] MD004 1003 '[prod] orders-db connection lost': database monitor with notify_no_data off
...
```

### Against your own Datadog account

```bash
export DD_API_KEY=...          # never commit these
export DD_APP_KEY=...          # a read-only scoped key (monitors_read) is enough
export DD_SITE=datadoghq.com   # or datadoghq.eu, us3.datadoghq.com, ap1.datadoghq.com ...

monitor-doctor audit --tags env:prod --format html --out reports/monitor-report.html --fix-dir fixes/
```

## Rules

| Rule | Severity | Auto-fix | What it catches |
|---|---|---|---|
| MD001 | medium | ✅ | Missing required tag keys (e.g. `team`, `env`) |
| MD002 | high | ✅ | No `@notification` handle, so the alert reaches nobody |
| MD003 | low | ✅ | Warning threshold set when your team alerts on critical only |
| MD004 | high | ✅ | Database connectivity check (e.g. `oracle.can_connect`) with `notify_no_data` off, so a dead DB stays silent. Set `no_data_scope = "all"` to check every DB metric monitor. |
| MD005 | medium | ✅ | Cloud metric (AWS/Azure/GCP) without enough evaluation delay, causing false alerts |
| MD006 | medium | | Muted with no end time |
| MD007 | low | | Multi-alert monitor whose message doesn't say *which* host/service |
| MD008 | medium | | Notifies a handle that isn't on your allow-list (wildcards like `*@example.com` work) |
| MD009 | low | | Duplicate monitors with the same query (synthetics are skipped) |

Run `monitor-doctor rules` to list them. Disable any rule in the config.

## Output formats

| `--format` | Use it for |
|---|---|
| `text` (default) | terminal |
| `html` | a shareable report with a health score |
| `json` | scripting, dashboards |
| `csv` / `xlsx` | spreadsheets (`pip install "monitor-doctor[excel]"` for xlsx) |

`--fix-dir DIR` writes one corrected monitor JSON per fixable monitor. Review it, then import it in Datadog (**Monitors → New Monitor → Import from JSON**). Importing creates a new monitor, so delete or mute the old one after checking the new one works.

`--fail-on high` exits with code 1 if any high finding exists, so you can use it in CI.

## Configuration

Settings are read from the first file found:

1. `--config FILE`
2. `$MONITOR_DOCTOR_CONFIG`
3. `./monitor-doctor.local.toml` (git-ignored)
4. `~/.config/monitor-doctor/config.toml`

See [`examples/monitor-doctor.example.toml`](examples/monitor-doctor.example.toml). API keys are **only** read from environment variables; the tool refuses a config file that contains them.

## Keeping private data out of the repo

Your company config, real exports and reports must never be committed. This repo protects against that in three layers:

1. **Config lives outside the repo** in `~/.config/monitor-doctor/`.
2. **`.gitignore`** excludes `*.local.toml`, `.env`, `exports/`, `reports/`, `fixes/`, `*.xlsx` and `monitors*.json`.
3. **`scripts/privacy_check.py`** scans every file git would commit for your private terms (from `~/.config/monitor-doctor/privacy-denylist`), Datadog-key-shaped strings, non-example emails and private IPs. Install it as a pre-commit hook:

```bash
./scripts/install-hooks.sh
```

## Development

```bash
python3 -m venv .venv && source .venv/bin/activate
pip install -e ".[dev,excel]"
pytest
```

## Roadmap

- Rule: alerts on pod/container scope mixed into application monitors
- Rule: monitors with no recent state change in 90 days (possibly broken)
- `diff` command to compare two audit runs
- Terraform output for fixes

## License

MIT
