# backend/tests/test_schedule_layout_route.py
import os, sys
sys.path.insert(0, os.path.join(os.path.dirname(__file__), ".."))
import pytest
from unittest.mock import MagicMock
import routes.schedule_routes as sr
import middleware.authorization as authz

URL = "/api/schedules/sch1/layout"
BASE = {"d1": ["a", "b"]}
LAYOUT = {"d1": ["b", "a"]}


def _client():
    from app import app
    app.config["TESTING"] = True
    return app.test_client()


@pytest.fixture(autouse=True)
def _bypass_auth(monkeypatch):
    monkeypatch.setattr("middleware.auth.DEV_MODE", True)
    monkeypatch.setattr(sr, "get_user_id", lambda: "u1")


def _setup(monkeypatch, role="member", rpc_result="ok"):
    monkeypatch.setattr(authz, "get_script_role", lambda sid, uid: role)
    monkeypatch.setattr(authz, "_lookup_script_id", lambda *a, **k: "s1")
    mock = MagicMock()
    mock.rpc.return_value.execute.return_value.data = rpc_result
    monkeypatch.setattr(sr, "supabase", mock)
    return mock


def _put(body):
    return _client().put(URL, json=body)


def test_requires_member(monkeypatch):
    mock = _setup(monkeypatch, role="viewer")
    assert _put({"base": BASE, "layout": LAYOUT}).status_code == 403
    mock.rpc.assert_not_called()


def test_saves_layout(monkeypatch):
    mock = _setup(monkeypatch)
    r = _put({"base": BASE, "layout": LAYOUT})
    assert r.status_code == 200
    assert r.get_json() == {"success": True}
    mock.rpc.assert_called_once_with(
        "save_schedule_layout",
        {"p_schedule_id": "sch1", "p_base": BASE, "p_layout": LAYOUT})


def test_stale_base(monkeypatch):
    _setup(monkeypatch, rpc_result="conflict")
    r = _put({"base": BASE, "layout": LAYOUT})
    assert r.status_code == 409
    assert r.get_json()["error"] == (
        "This schedule changed since you opened it. "
        "Discard your changes to load the latest.")


def test_invalid_layout(monkeypatch):
    _setup(monkeypatch, rpc_result="invalid")
    assert _put({"base": BASE, "layout": LAYOUT}).status_code == 400


def test_duplicate_scene_on_a_day(monkeypatch):
    mock = _setup(monkeypatch)
    mock.rpc.return_value.execute.side_effect = Exception(
        "{'code': '23505', 'message': 'duplicate key'}")
    assert _put({"base": BASE, "layout": LAYOUT}).status_code == 400


@pytest.mark.parametrize("body", [
    {}, {"base": BASE}, {"base": BASE, "layout": []},
    {"base": BASE, "layout": {"d1": "a"}},
])
def test_missing_body(monkeypatch, body):
    mock = _setup(monkeypatch)
    assert _put(body).status_code == 400
    mock.rpc.assert_not_called()


def test_days_have_stable_order(monkeypatch):
    mock = _setup(monkeypatch, role="viewer")
    tables = {"shooting_days": MagicMock(), "shooting_day_scenes": MagicMock()}
    tables["shooting_days"].select.return_value.eq.return_value.order.return_value \
        .execute.return_value.data = [{"id": "d1"}]
    by_sort = tables["shooting_day_scenes"].select.return_value.eq.return_value.order
    by_sort.return_value.order.return_value.execute.return_value.data = []
    mock.table.side_effect = lambda name: tables[name]

    assert _client().get("/api/schedules/sch1/days").status_code == 200
    assert by_sort.call_args[0] == ("sort_order",)
    assert by_sort.return_value.order.call_args[0] == ("id",)
