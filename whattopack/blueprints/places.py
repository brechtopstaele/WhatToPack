from __future__ import annotations

from flask import Blueprint, jsonify, request

from ..i18n import current_language
from ..services.places import PlaceSearchError, search_places

bp = Blueprint("places", __name__, url_prefix="/api")


@bp.get("/places")
def places():
    try:
        return jsonify({"places": search_places(request.args.get("q", ""), current_language())})
    except PlaceSearchError:
        return jsonify({"places": [], "error": "unavailable"}), 503
