"""Route tests for sides_bp -- authz matrix, error mapping, PDF headers.

Reuses the production-authz mock from test_call_sheet_routes; sides_service
itself is stubbed (it has its own tests)."""
import os
import sys
import pytest

sys.path.insert(0, os.path.join(os.path.dirname(__file__), ".."))

import middleware.production_authz as pa
import services.sides_service as sides_svc
from middleware.auth import DEV_USER_ID
from tests.test_call_sheet_routes import MockSupabase, _store, _member_store

SECRET_TRACE = "boom-internal-detail"


def _client():
    from flask import Flask
    from routes.sides_routes import sides_bp
    app = Flask(__name__)
    app.config["TESTING"] = True
    app.register_blueprint(sides_bp)
    return app.test_client()


def _patch(monkeypatch, store):
    monkeypatch.setattr("middleware.auth.DEV_MODE", True)
    monkeypatch.setattr(pa, "get_supabase_admin", lambda: MockSupabase(store))
    monkeypatch.setattr(pa, "get_user_id", lambda: DEV_USER_ID)
    # Default: the user can open the day's script; individual tests override.
    monkeypatch.setattr(sides_svc, "get_script_role", lambda *a, **k: "viewer")
    monkeypatch.setattr(sides_svc, "get_supabase_admin", lambda: MockSupabase(store))


def _result(**over):
    r = {"pdf": b"%PDF-1.4 fake", "filename": "Farm Feature - Day 1 sides.pdf",
         "unpaged_scenes": ["3", "4"], "dropped_pages": []}
    r.update(over)
    return r


def test_status_ok_for_viewer(monkeypatch):
    _patch(monkeypatch, _member_store("viewer"))
    monkeypatch.setattr(sides_svc, "get_status", lambda day_id: {"state": "none", "day": day_id})
    resp = _client().get("/api/shooting-days/d1/sides/status")
    assert resp.status_code == 200
    assert resp.get_json() == {"status": {"state": "none", "day": "d1"}}


def test_status_unknown_day_is_404(monkeypatch):
    _patch(monkeypatch, _store())
    assert _client().get("/api/shooting-days/nope/sides/status").status_code == 404


def test_status_service_not_found_is_404(monkeypatch):
    _patch(monkeypatch, _store())

    def raise_nf(day_id):
        raise sides_svc.SidesError("not_found", "Shooting day not found")
    monkeypatch.setattr(sides_svc, "get_status", raise_nf)
    resp = _client().get("/api/shooting-days/d1/sides/status")
    assert resp.status_code == 404
    assert resp.get_json() == {"error": "Shooting day not found", "reason": "not_found"}


def test_production_statuses_ok_for_viewer(monkeypatch):
    _patch(monkeypatch, _member_store("viewer"))
    seen = {}

    def fake(production_id, user_id):
        seen["args"] = (production_id, user_id)
        return {"d1": {"state": "none"}}
    monkeypatch.setattr(sides_svc, "get_production_statuses", fake)
    resp = _client().get("/api/productions/p1/sides-status")
    assert resp.status_code == 200
    assert resp.get_json() == {"statuses": {"d1": {"state": "none"}}}
    assert seen["args"] == ("p1", DEV_USER_ID)


def test_production_statuses_non_member_is_403(monkeypatch):
    _patch(monkeypatch, _store(productions=[{"id": "p1", "owner_id": "other", "title": "T"}]))
    assert _client().get("/api/productions/p1/sides-status").status_code == 403


def test_pdf_forbidden_without_capability(monkeypatch):
    _patch(monkeypatch, _member_store("viewer"))
    monkeypatch.setattr(sides_svc, "generate", lambda *a, **k: pytest.fail("must not run"))
    assert _client().get("/api/shooting-days/d1/sides/pdf").status_code == 403


def test_pdf_unknown_day_is_404(monkeypatch):
    _patch(monkeypatch, _store())
    assert _client().get("/api/shooting-days/nope/sides/pdf").status_code == 404


def test_pdf_ok_headers_and_body(monkeypatch):
    _patch(monkeypatch, _member_store("coordinator", can_edit_call_sheets=True))
    calls = []

    def fake(day_id, user_id, changed_only=False):
        calls.append((day_id, user_id, changed_only))
        return _result(dropped_pages=["12", "13"])
    monkeypatch.setattr(sides_svc, "generate", fake)
    resp = _client().get("/api/shooting-days/d1/sides/pdf")
    assert resp.status_code == 200
    assert resp.mimetype == "application/pdf"
    assert resp.data.startswith(b"%PDF")
    assert resp.headers["Content-Disposition"] == \
        'attachment; filename="Farm Feature - Day 1 sides.pdf"'
    assert resp.headers["X-Sides-Unpaged"] == "3,4"
    assert resp.headers["X-Sides-Dropped"] == "12,13"
    assert calls == [("d1", DEV_USER_ID, False)]


def test_pdf_empty_lists_give_empty_headers(monkeypatch):
    _patch(monkeypatch, _member_store("admin", can_edit_call_sheets=True))
    monkeypatch.setattr(sides_svc, "generate", lambda *a, **k: _result(unpaged_scenes=[]))
    resp = _client().get("/api/shooting-days/d1/sides/pdf")
    assert resp.headers["X-Sides-Unpaged"] == ""
    assert resp.headers["X-Sides-Dropped"] == ""


def test_pdf_filename_is_sanitized(monkeypatch):
    _patch(monkeypatch, _member_store("admin", can_edit_call_sheets=True))
    monkeypatch.setattr(sides_svc, "generate",
                        lambda *a, **k: _result(filename='A "B"\r\nX-Evil: 1.pdf'))
    resp = _client().get("/api/shooting-days/d1/sides/pdf")
    assert resp.status_code == 200
    assert "X-Evil" not in resp.headers
    disposition = resp.headers["Content-Disposition"]
    assert disposition.count('"') == 2
    assert "\n" not in disposition and "\r" not in disposition


@pytest.mark.parametrize("value,expected", [
    ("true", True), ("TRUE", True), ("1", True),
    ("false", False), ("0", False), ("yes", False), ("", False),
])
def test_changed_only_parsing(monkeypatch, value, expected):
    _patch(monkeypatch, _member_store("admin", can_edit_call_sheets=True))
    seen = {}

    def fake(day_id, user_id, changed_only=False):
        seen["v"] = changed_only
        return _result()
    monkeypatch.setattr(sides_svc, "generate", fake)
    _client().get(f"/api/shooting-days/d1/sides/pdf?changed_only={value}")
    assert seen["v"] is expected


@pytest.mark.parametrize("code,status", [
    ("not_found", 404), ("source_missing", 409), ("nothing_changed", 409),
    ("no_pages", 422), ("storage_error", 502),
])
def test_sides_error_mapping(monkeypatch, code, status):
    _patch(monkeypatch, _member_store("admin", can_edit_call_sheets=True))

    def raise_it(*a, **k):
        raise sides_svc.SidesError(code, f"msg {code}")
    monkeypatch.setattr(sides_svc, "generate", raise_it)
    resp = _client().get("/api/shooting-days/d1/sides/pdf")
    assert resp.status_code == status
    assert resp.get_json() == {"error": f"msg {code}", "reason": code}


def test_unexpected_exception_is_clean_500(monkeypatch, caplog):
    _patch(monkeypatch, _member_store("admin", can_edit_call_sheets=True))

    def raise_it(*a, **k):
        raise RuntimeError(SECRET_TRACE)
    monkeypatch.setattr(sides_svc, "generate", raise_it)
    with caplog.at_level("ERROR"):
        resp = _client().get("/api/shooting-days/d1/sides/pdf")
    assert resp.status_code == 500
    body = resp.get_data(as_text=True)
    assert SECRET_TRACE not in body and "Traceback" not in body
    assert resp.get_json()["reason"] == "internal_error"
    assert SECRET_TRACE in caplog.text


def test_unexpected_exception_on_status_is_clean_500(monkeypatch):
    _patch(monkeypatch, _member_store("viewer"))

    def raise_it(*a, **k):
        raise RuntimeError(SECRET_TRACE)
    monkeypatch.setattr(sides_svc, "get_status", raise_it)
    resp = _client().get("/api/shooting-days/d1/sides/status")
    assert resp.status_code == 500
    assert SECRET_TRACE not in resp.get_data(as_text=True)


def _no_script_role(monkeypatch):
    monkeypatch.setattr(sides_svc, "get_script_role", lambda *a, **k: None)


def test_pdf_forbidden_without_script_access(monkeypatch):
    _patch(monkeypatch, _member_store("coordinator", can_edit_call_sheets=True))
    _no_script_role(monkeypatch)
    monkeypatch.setattr(sides_svc, "generate", lambda *a, **k: pytest.fail("must not run"))
    resp = _client().get("/api/shooting-days/d1/sides/pdf")
    assert resp.status_code == 403
    assert resp.get_json() == {"error": "You do not have access to this script.",
                               "reason": "forbidden"}


def test_status_forbidden_without_script_access(monkeypatch):
    _patch(monkeypatch, _member_store("viewer"))
    _no_script_role(monkeypatch)
    monkeypatch.setattr(sides_svc, "get_status", lambda *a, **k: pytest.fail("must not run"))
    resp = _client().get("/api/shooting-days/d1/sides/status")
    assert resp.status_code == 403
    assert resp.get_json()["reason"] == "forbidden"


def test_unknown_day_still_404_before_script_check(monkeypatch):
    _patch(monkeypatch, _store())
    _no_script_role(monkeypatch)
    assert _client().get("/api/shooting-days/nope/sides/pdf").status_code == 404
    assert _client().get("/api/shooting-days/nope/sides/status").status_code == 404
