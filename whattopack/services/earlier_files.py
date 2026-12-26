"""Rules and the weather setting from before they were kept per household."""
from __future__ import annotations

from pathlib import Path
from typing import Any, Dict


def read_earlier_files(folder: str) -> Dict[str, Any]:
    """Values for the first household's columns. A faulty rules file is ignored when it is used."""
    rules, weather = Path(folder) / "rules.json", Path(folder) / "weather_mode.txt"
    return {
        "rules": rules.read_text(encoding="utf-8", errors="replace") if rules.exists() else None,
        "weather_on": not (weather.exists() and weather.read_text(errors="replace").strip() == "offline"),
    }
