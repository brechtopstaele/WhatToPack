"""The default rules shipped with the app, and a household's own rules that replace them."""
from __future__ import annotations

import hashlib
import json
import logging
from functools import lru_cache
from pathlib import Path
from typing import Any, Dict, Optional

from flask import g

from ..domain.engine import MADE_UP_KEY
from ..domain.validation import RulesError, validate_rules
from ..extensions import db

log = logging.getLogger(__name__)

DEFAULT_RULES_PATH = Path(__file__).resolve().parent.parent / "data" / "default_rules.json"


@lru_cache(maxsize=1)
def default_rules() -> Dict[str, Any]:
    return json.loads(DEFAULT_RULES_PATH.read_text(encoding="utf-8"))


def _own_rules() -> Optional[Dict[str, Any]]:
    """The rules of the household that is signed in, read once per request."""
    if "own_rules" not in g:
        g.own_rules = _parse(g.user.household.rules)
    return g.own_rules


def _parse(text: Optional[str]) -> Optional[Dict[str, Any]]:
    if not text:
        return None
    try:
        data = json.loads(text)
        validate_rules(data)
        _add_keys(data)
    except (RulesError, ValueError, RecursionError) as exc:
        # Includes the empty file that earlier versions created by themselves.
        log.warning("Ignoring the rules of household %s: %s", g.user.household_id, exc)
        return None
    return data


def _add_keys(data: Dict[str, Any]) -> None:
    """Give rules without a key one that stays the same, so items and preferences can refer to it."""
    used = {rule["key"] for rule in data["items"] if rule.get("key")}
    for rule in data["items"]:
        if not rule.get("key"):
            text = json.dumps([rule["name"], rule["category"], rule.get("conditions")], sort_keys=True)
            key = base = MADE_UP_KEY + hashlib.sha256(text.encode()).hexdigest()[:12]
            number = 2
            while key in used:
                key, number = f"{base}-{number}", number + 1
            rule["key"] = key
            used.add(key)


def _store(text: Optional[str]) -> None:
    g.user.household.rules = text
    g.pop("own_rules", None)
    db.session.commit()


def has_own_rules() -> bool:
    return _own_rules() is not None


def load_rules() -> Dict[str, Any]:
    return _own_rules() or default_rules()


def save_rules(data: Dict[str, Any]) -> None:
    """Check and store the household's own rules. Raises RulesError and keeps the old ones if faulty."""
    validate_rules(data)
    _add_keys(data)
    _store(json.dumps(data, ensure_ascii=False))


def reset_rules() -> None:
    _store(None)


def item_names() -> Dict[str, Any]:
    """Rule key -> name, for showing stored items in the reader's language."""
    names: Dict[str, Any] = {}
    for rules in (default_rules(), load_rules()):
        names.update({r["key"]: r["name"] for r in rules["items"] if r.get("key")})
    return names


def category_names() -> Dict[str, Any]:
    """Category -> name, including categories that own rules use without naming them."""
    names = {**default_rules()["categories"], **load_rules().get("categories", {})}
    for rule in load_rules()["items"]:
        names.setdefault(rule["category"], rule["category"])
    return names
