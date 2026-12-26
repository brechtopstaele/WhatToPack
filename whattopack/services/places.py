"""Place search through Open-Meteo. No account or token needed."""
from __future__ import annotations

import logging
import os
import re
import time
import unicodedata
from collections import Counter
from typing import Any, Dict, List, Set, Tuple

import requests

log = logging.getLogger(__name__)

SEARCH_URL = os.environ.get("OPEN_METEO_SEARCH_URL", "https://geocoding-api.open-meteo.com/v1/search")
TIMEOUT = 6
MIN_CHARS = 2
MAX_PLACES = 6
SHORTER_COUNT = 20  # a shorter name is less precise: look further for places that fit
CACHE_SECONDS = 24 * 3600
CACHE_SIZE = 500

# "Leuze-en-Hainaut", "Leuze (Henegouwen)" and "Gent, België" are cut before the qualifier.
_QUALIFIER = re.compile(
    r"\s*[,(]|[\s-]+(?:en|sur|sous|lez|lès|les|aan|op|bij|in|am|an|on|upon)(?=[\s-]|$)", re.IGNORECASE,
)
# These say nothing without the word after them: "Saint-Ghislain" is not shortened to "Saint".
_OPENINGS = {
    "saint", "sainte", "sint", "st", "ste", "san", "santa", "sankt", "la", "le", "les", "los", "las", "el",
    "de", "den", "het", "the", "new", "bad", "mont", "ville",
}

# What to add to labels that are the same, until they differ.
_DETAILS = ((), ("admin2",), ("admin4", "admin2"), ("admin4", "admin3", "admin2"))

_cache: Dict[Tuple[str, str, int], Tuple[float, List[Dict[str, Any]]]] = {}


class PlaceSearchError(Exception):
    """The place search could not be reached or refused the request."""


def _label(result: Dict[str, Any], details: Tuple[str, ...]) -> str:
    parts = [result["name"]]
    for key in (*details, "admin1", "country"):
        value = result.get(key)
        if value and value not in parts:
            parts.append(value)
    return ", ".join(parts)


def _to_places(results: List[Dict[str, Any]]) -> List[Dict[str, Any]]:
    labels = [""] * len(results)
    for details in _DETAILS:
        count = Counter(labels)
        labels = [_label(r, details) if count[label] > 1 or not label else label for r, label in zip(results, labels)]
    return [
        {
            "name": result["name"],
            "label": label,
            "lat": result["latitude"],
            "lon": result["longitude"],
            "country": result.get("country_code") or "",
        }
        for result, label in zip(results, labels)
    ]


def _fetch(query: str, language: str, count: int) -> List[Dict[str, Any]]:
    key = (query.casefold(), language, count)
    cached = _cache.get(key)
    if cached and time.monotonic() - cached[0] < CACHE_SECONDS:
        return cached[1]
    try:
        response = requests.get(
            SEARCH_URL,
            params={"name": query, "count": count, "language": language, "format": "json"},
            timeout=TIMEOUT,
        )
        response.raise_for_status()
        results = response.json().get("results") or []
        _to_places(results)  # an incomplete answer is an error too, and is not kept
    except (requests.RequestException, ValueError, KeyError) as exc:
        log.warning("Place search failed: %s", exc)
        raise PlaceSearchError(str(exc)) from exc
    if len(_cache) >= CACHE_SIZE:
        _cache.pop(next(iter(_cache)), None)
    _cache[key] = (time.monotonic(), results)
    return results


def _clean(query: str) -> str:
    return " ".join(query.split())[:140]


def _words(text: str) -> Set[str]:
    plain = "".join(c for c in unicodedata.normalize("NFKD", text.casefold()) if not unicodedata.combining(c))
    return set(re.findall(r"\w+", plain))


def _shorten(query: str) -> str:
    """The name without its qualifier, or "" when there is nothing useful to leave out."""
    qualifier = _QUALIFIER.search(query)
    if qualifier:
        shorter = query[:qualifier.start()]
    else:
        parts = re.split(r"([\s-]+)", query)  # words, with what separates them in between
        end = 1
        while end < len(parts) and parts[end - 1].casefold().rstrip(".") in _OPENINGS:
            end += 2
        shorter = "".join(parts[:end])
    shorter = shorter.strip(" -")
    if len(shorter) < MIN_CHARS or shorter == query or shorter.casefold() in _OPENINGS:
        return ""
    return shorter


def search_places(query: str, language: str) -> List[Dict[str, Any]]:
    """Places with this name, the best one first."""
    query = _clean(query)
    if len(query) < MIN_CHARS:
        return []
    return _to_places(_fetch(query, language, MAX_PLACES))


def suggest_places(query: str, language: str) -> List[Dict[str, Any]]:
    """Places to choose from. An unknown name is tried once more without its qualifier.

    Those are guesses, so only show them to someone: never use the first one unasked.
    """
    places = search_places(query, language)
    query = _clean(query)
    shorter = _shorten(query)
    if places or not shorter:
        return places

    left_out = _words(query) - _words(shorter)

    def misses(result: Dict[str, Any]) -> int:
        known = " ".join(str(result.get(k) or "") for k in ("name", "admin1", "admin2", "admin3", "admin4", "country"))
        return len(left_out - _words(known))

    # The municipality is often known as admin4, such as "Leuze-En-Hainaut". Sorting keeps ties in order.
    return _to_places(sorted(_fetch(shorter, language, SHORTER_COUNT), key=misses)[:MAX_PLACES])
