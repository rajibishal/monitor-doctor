"""Read monitors from a JSON file or from the Datadog API (read-only).

Only GET requests are made. Nothing is ever written back to Datadog.
Uses the standard library only, so there is nothing extra to install.
"""

from __future__ import annotations

import json
import os
import urllib.error
import urllib.parse
import urllib.request
from pathlib import Path

PAGE_SIZE = 1000


def load_from_file(path: str) -> list[dict]:
    data = json.loads(Path(path).read_text(encoding="utf-8"))
    if isinstance(data, dict):
        # Accept {"monitors": [...]} or a single monitor object.
        data = data.get("monitors", [data])
    if not isinstance(data, list):
        raise ValueError(f"{path}: expected a list of monitors")
    return data


def fetch_from_api(api_url: str, tag_filter: str | None = None, timeout: int = 30) -> list[dict]:
    api_key = os.environ.get("DD_API_KEY")
    app_key = os.environ.get("DD_APP_KEY")
    if not api_key or not app_key:
        raise RuntimeError(
            "Set DD_API_KEY and DD_APP_KEY environment variables "
            "(a read-only scoped app key is enough), or use --input FILE."
        )
    headers = {
        "DD-API-KEY": api_key,
        "DD-APPLICATION-KEY": app_key,
        "Accept": "application/json",
        "User-Agent": "monitor-doctor",
    }
    monitors: list[dict] = []
    page = 0
    while True:
        params = {"page": page, "page_size": PAGE_SIZE}
        if tag_filter:
            params["monitor_tags"] = tag_filter
        url = f"{api_url}/api/v1/monitor?{urllib.parse.urlencode(params)}"
        req = urllib.request.Request(url, headers=headers, method="GET")
        try:
            with urllib.request.urlopen(req, timeout=timeout) as resp:
                batch = json.loads(resp.read().decode("utf-8"))
        except urllib.error.HTTPError as exc:
            hint = {
                403: "check the keys and that the app key has monitors_read scope",
                404: "check the Datadog site (DD_SITE / [datadog] site)",
            }.get(exc.code, "")
            raise RuntimeError(f"Datadog API returned HTTP {exc.code}. {hint}".strip()) from None
        monitors.extend(batch)
        if len(batch) < PAGE_SIZE:
            return monitors
        page += 1
