"""Configuration loading.

Settings come from three layers, later ones winning:

1. Built-in defaults (generic, safe to publish).
2. A TOML config file. Looked up in this order:
   --config PATH, $MONITOR_DOCTOR_CONFIG, ./monitor-doctor.local.toml,
   ~/.config/monitor-doctor/config.toml
3. Environment variables for secrets (DD_API_KEY, DD_APP_KEY, DD_SITE).

Company-specific settings belong in the TOML file, which is kept out of git.
API keys are never read from the TOML file.
"""

from __future__ import annotations

import os
import tomllib
from dataclasses import dataclass, field
from pathlib import Path

LOCAL_CONFIG_NAMES = ("monitor-doctor.local.toml",)
USER_CONFIG = Path.home() / ".config" / "monitor-doctor" / "config.toml"


@dataclass
class Config:
    site: str = "datadoghq.com"
    # MD001: tag keys every monitor must carry, e.g. ["team", "env"].
    required_tags: list[str] = field(default_factory=lambda: ["team", "env"])
    # MD003: flag warning thresholds when the team alerts on critical only.
    critical_only: bool = True
    # MD004: metric prefixes for databases that must alert when data stops.
    no_data_metric_prefixes: list[str] = field(
        default_factory=lambda: [
            "oracle.", "mysql.", "postgresql.", "postgres.", "sqlserver.", "mongodb.",
            "redis.", "aws.rds.",
        ]
    )
    # MD004 scope: "connectivity" = only database service checks such as
    # oracle.can_connect (one no-data alert per database); "all" = every
    # monitor on a database metric.
    no_data_scope: str = "connectivity"
    # MD005: metric prefixes that arrive late and need an evaluation delay.
    low_frequency_prefixes: list[str] = field(
        default_factory=lambda: ["aws.", "azure.", "gcp."]
    )
    min_evaluation_delay: int = 300
    # MD008: if set, only these notification handles are allowed.
    # Wildcards work, e.g. "*@example.com" or "slack-*".
    allowed_handles: list[str] = field(default_factory=list)
    # Rule ids to skip, e.g. ["MD009"].
    disabled_rules: list[str] = field(default_factory=list)
    # Used by --fix: tags to add (key:value) and the default handle.
    fix_tags: dict[str, str] = field(default_factory=dict)
    fix_notification_handle: str = ""
    source: str = "built-in defaults"

    @property
    def app_url(self) -> str:
        return f"https://app.{self.site}"

    @property
    def api_url(self) -> str:
        return f"https://api.{self.site}"


def find_config_file(explicit: str | None = None) -> Path | None:
    if explicit:
        path = Path(explicit).expanduser()
        if not path.is_file():
            raise FileNotFoundError(f"Config file not found: {path}")
        return path
    env = os.environ.get("MONITOR_DOCTOR_CONFIG")
    if env:
        path = Path(env).expanduser()
        if not path.is_file():
            raise FileNotFoundError(f"MONITOR_DOCTOR_CONFIG points to a missing file: {path}")
        return path
    for name in LOCAL_CONFIG_NAMES:
        path = Path.cwd() / name
        if path.is_file():
            return path
    if USER_CONFIG.is_file():
        return USER_CONFIG
    return None


def load_config(explicit: str | None = None) -> Config:
    cfg = Config()
    path = find_config_file(explicit)
    if path:
        with path.open("rb") as fh:
            data = tomllib.load(fh)
        _apply(cfg, data)
        cfg.source = str(path)
    if os.environ.get("DD_SITE"):
        cfg.site = os.environ["DD_SITE"]
    return cfg


def _has_secret_key(data: object) -> bool:
    if isinstance(data, dict):
        for key, value in data.items():
            if str(key).lower().replace("-", "_") in {"api_key", "app_key", "application_key"}:
                return True
            if _has_secret_key(value):
                return True
    return False


def _apply(cfg: Config, data: dict) -> None:
    if _has_secret_key(data):
        raise ValueError(
            "Do not put API or app keys in the config file. "
            "Use the DD_API_KEY and DD_APP_KEY environment variables."
        )
    datadog = data.get("datadog", {})
    rules = data.get("rules", {})
    fix = data.get("fix", {})
    if "site" in datadog:
        cfg.site = str(datadog["site"])
    simple = {
        "required_tags": list,
        "critical_only": bool,
        "no_data_metric_prefixes": list,
        "low_frequency_prefixes": list,
        "min_evaluation_delay": int,
        "no_data_scope": str,
        "allowed_handles": list,
        "disabled_rules": list,
    }
    for key, kind in simple.items():
        if key in rules:
            setattr(cfg, key, kind(rules[key]))
    if "tags" in fix:
        cfg.fix_tags = {str(k): str(v) for k, v in fix["tags"].items()}
    if "notification_handle" in fix:
        cfg.fix_notification_handle = str(fix["notification_handle"])
