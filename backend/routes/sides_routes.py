"""Sides HTTP routes. Logic in services/sides_service.py.
Gated like call sheets: production-role authz resolved through the shooting day."""
import logging

from flask import Blueprint, request, jsonify, Response

from middleware.auth import require_auth, get_user_id
from middleware.production_authz import require_production_role, from_shooting_day_id
from services import sides_service as svc

logger = logging.getLogger(__name__)

sides_bp = Blueprint("sides", __name__)

_ERROR_STATUS = {
    "not_found": 404,
    "forbidden": 403,
    "source_missing": 409,
    "nothing_changed": 409,
    "no_pages": 422,
    "storage_error": 502,
}


def _error_response(e):
    return jsonify({"error": e.message, "reason": e.code}), _ERROR_STATUS.get(e.code, 500)


def _internal_error(what):
    logger.exception("sides: unexpected error during %s", what)
    return jsonify({"error": "Something went wrong. Please try again.",
                    "reason": "internal_error"}), 500


def _safe_filename(name):
    """Strip characters that would break out of the quoted Content-Disposition value."""
    return "".join(c for c in str(name) if c not in '"\\\r\n' and ord(c) >= 32)


@sides_bp.route("/api/shooting-days/<day_id>/sides/status", methods=["GET"])
@require_auth
@require_production_role(min_role="viewer", resolver=from_shooting_day_id)
def get_day_sides_status(day_id):
    try:
        svc.require_script_access(day_id, get_user_id())
        return jsonify({"status": svc.get_status(day_id)})
    except svc.SidesError as e:
        return _error_response(e)
    except Exception:
        return _internal_error("status")


@sides_bp.route("/api/productions/<production_id>/sides-status", methods=["GET"])
@require_auth
@require_production_role(min_role="viewer")
def get_production_sides_status(production_id):
    try:
        return jsonify({"statuses": svc.get_production_statuses(production_id, get_user_id())})
    except svc.SidesError as e:
        return _error_response(e)
    except Exception:
        return _internal_error("production status")


@sides_bp.route("/api/shooting-days/<day_id>/sides/pdf", methods=["GET"])
@require_auth
@require_production_role(capability="can_edit_call_sheets", resolver=from_shooting_day_id)
def download_sides_pdf(day_id):
    changed_only = request.args.get("changed_only", "").strip().lower() in ("true", "1")
    try:
        svc.require_script_access(day_id, get_user_id())
        result = svc.generate(day_id, get_user_id(), changed_only=changed_only)
    except svc.SidesError as e:
        return _error_response(e)
    except Exception:
        return _internal_error("generate")
    return Response(result["pdf"], mimetype="application/pdf", headers={
        "Content-Disposition": f'attachment; filename="{_safe_filename(result["filename"])}"',
        "X-Sides-Unpaged": ",".join(str(s) for s in result["unpaged_scenes"]),
        "X-Sides-Dropped": ",".join(str(p) for p in result["dropped_pages"]),
    })
