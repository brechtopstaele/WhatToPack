"""Place search through Open-Meteo. No account or token needed."""
from __future__ import annotations

import logging
import os
import time
from typing import Any, Dict, List, Optional, Tuple

import requests

log = logging.getLogger(__name__)

SEARCH_URL = os.environ.get("OPEN_METEO_SEARCH_URL", "https://geocoding-api.open-meteo.com/v1/search")
TIMEOUT = 6
MIN_CHARS = 2
CACHE_SECONDS = 24 * 3600
CACHE_SIZE = 500

_cache: Dict[Tuple[str, str], Tuple[float, List[Dict[str, Any]]]] = {}


class PlaceSearchError(Exception):
    """The place search could not be reached or refused the request."""


def _to_place(result: Dict[str, Any]) -> Dict[str, Any]:
    parts = [result["name"]]
    for key in ("admin1", "country"):
        value = result.get(key)
        if value and value not in parts:
            parts.append(value)
    return {
        "name": result["name"],
        "label": ", ".join(parts),
        "lat": result["latitude"],
        "lon": result["longitude"],
        "country": result.get("country_code") or "",
    }


def search_places(query: str, language: str) -> List[Dict[str, Any]]:
    query = " ".join(query.split())[:140]
    if len(query) < MIN_CHARS:
        return []
    key = (query.casefold(), language)
    cached = _cache.get(key)
    if cached and time.monotonic() - cached[0] < CACHE_SECONDS:
        return cached[1]
    try:
        response = requests.get(
            SEARCH_URL,
            params={"name": query, "count": 6, "language": language, "format": "json"},
            timeout=TIMEOUT,
        )
        response.raise_for_status()
        places = [_to_place(r) for r in response.json().get("results") or []]
    except (requests.RequestException, ValueError, KeyError) as exc:
        log.warning("Place search failed: %s", exc)
        raise PlaceSearchError(str(exc)) from exc
    if len(_cache) >= CACHE_SIZE:
        _cache.pop(next(iter(_cache)), None)
    _cache[key] = (time.monotonic(), places)
    return places


def find_place(query: str, language: str) -> Optional[Dict[str, Any]]:
    """The best match for a typed place name, or None."""
    try:
        places = search_places(query, language)
    except PlaceSearchError:
        return None
    return places[0] if places else None
