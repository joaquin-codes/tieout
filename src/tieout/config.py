"""Settings from the environment and an optional .env file (keys never leave your machine)."""

from __future__ import annotations

import os
from pathlib import Path


def _parse_env(text: str) -> dict[str, str]:
    out: dict[str, str] = {}
    for line in text.splitlines():
        line = line.strip().lstrip("\ufeff")
        if not line or line.startswith("#") or "=" not in line:
            continue
        key, value = line.split("=", 1)
        value = value.strip().strip('"').strip("'")
        if value:
            out[key.strip()] = value
    return out


def find_env_file(explicit: str | None = None) -> Path | None:
    candidates = [explicit, os.environ.get("TIEOUT_ENV"), ".env", "../.env"]
    for c in candidates:
        if c and Path(c).is_file():
            return Path(c).resolve()
    return None


def load_env(explicit: str | None = None) -> tuple[dict[str, str], Path | None]:
    """Environment variables win; the .env file fills in whatever is missing."""
    path = find_env_file(explicit)
    values = _parse_env(path.read_text(encoding="utf-8")) if path else {}
    merged = {**values, **{k: v for k, v in os.environ.items() if v}}
    return merged, path


def mask(secret: str | None) -> str:
    if not secret:
        return "missing"
    return f"{secret[:4]}...{secret[-4:]}" if len(secret) > 12 else "set"
