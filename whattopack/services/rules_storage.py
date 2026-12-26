"""The default rules shipped with the app, and the user's own file that overrides them."""
from __future__ import annotations

import json
import logging
from functools import lru_cache
from pathlib import Path
from typing import Any, Dict, Optional

from flask import current_app

from ..domain.validation import RulesError, validate_rules

log = logging.getLogger(__name__)

DEFAULT_RULES_PATH = Path(__file__).resolve().parent.parent / "data" / "default_rules.json"


def _rules_path() -> Path:
    return Path(current_app.instance_path) / "rules.json"


@lru_cache(maxsize=1)
def default_rules() -> Dict[str, Any]:
    return json.loads(DEFAULT_RULES_PATH.read_text(encoding="utf-8"))


def _own_rules() -> Optional[Dict[str, Any]]:
    path = _rules_path()
    if not path.exists():
        return None
    try:
        data = json.loads(path.read_text(encoding="utf-8"))
        validate_rules(data)
    except (RulesError, ValueError, RecursionError) as exc:
        # Includes the empty file that earlier versions created by themselves.
        log.warning("Ignoring %s: %s", path, exc)
        return None
    return data


def has_own_rules() -> bool:
    return _own_rules() is not None


def load_rules() -> Dict[str, Any]:
    return _own_rules() or default_rules()


def save_rules(data: Dict[str, Any]) -> None:
    """Check and store the user's own rules. Raises RulesError and keeps the old file if faulty."""
    validate_rules(data)
    path = _rules_path()
    temporary = path.with_suffix(".tmp")
    temporary.write_text(json.dumps(data, indent=2, ensure_ascii=False), encoding="utf-8")
    temporary.replace(path)


def reset_rules() -> None:
    _rules_path().unlink(missing_ok=True)


def item_names() -> Dict[str, Any]:
    """Rule key -> name, for showing stored items in the reader's language."""
    names: Dict[str, Any] = {}
    for rules in (default_rules(), load_rules()):
        names.update({r["key"]: r["name"] for r in rules["items"] if r.get("key")})
    return names


def category_names() -> Dict[str, Any]:
    return {**default_rules()["categories"], **load_rules().get("categories", {})}
