from __future__ import annotations

from pathlib import Path

from flask import current_app


def _mode_path() -> Path:
    return Path(current_app.instance_path) / "weather_mode.txt"


def get_weather_mode() -> str:
    """'online' (the default) or 'offline'."""
    path = _mode_path()
    if path.exists() and path.read_text(encoding="utf-8").strip() == "offline":
        return "offline"
    return "online"


def set_weather_mode(mode: str) -> None:
    _mode_path().write_text(mode, encoding="utf-8")
