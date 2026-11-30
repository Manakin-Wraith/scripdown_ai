"""Segment routes: reading needs view access, changing needs edit access."""
import os, sys
sys.path.insert(0, os.path.join(os.path.dirname(__file__), ".."))
from unittest.mock import MagicMock
import pytest
import routes.segment_routes as sg

WRITES = [
    ("post", "/api/scripts/s1/segments", {"name": "Dream"}),
    ("patch", "/api/segments/g1", {"color": "red"}),
    ("delete", "/api/segments/g1", None),
    ("post", "/api/segments/g1/scenes", {"scene_ids": ["sc1"]}),
    ("delete", "/api/segments/g1/scenes/sc1", None),
]


@pytest.fixture
def setup(monkeypatch):
    monkeypatch.setattr("middleware.auth.DEV_MODE", True)
    monkeypatch.setattr(sg, "get_user_id", lambda: "u1")
    monkeypatch.setattr(sg, "recalculate_story_days", lambda *a, **k: None)

    def as_role(role):
        db = MagicMock()
        db.get_timeline_segment.return_value = {"script_id": "s1", "name": "Dream"}
        db.get_scene_script_id.return_value = "s1"
        db.get_timeline_segments.return_value = []
        db.create_timeline_segment.return_value = {}
        db.update_timeline_segment.return_value = {}
        monkeypatch.setattr(sg, "db", db)
        monkeypatch.setattr("utils.report_access.get_script_role", lambda *a, **k: role)
        from app import app
        app.config["TESTING"] = True
        return app.test_client(), db
    return as_role


def _call(client, method, url, body):
    return getattr(client, method)(url, **({"json": body} if body else {}))


@pytest.mark.parametrize("method,url,body", WRITES)
def test_viewer_cannot_change_segments(setup, method, url, body):
    client, db = setup("viewer")
    assert _call(client, method, url, body).status_code == 403
    for write in (db.create_timeline_segment, db.update_timeline_segment,
                  db.delete_timeline_segment, db.update_scene):
        write.assert_not_called()


@pytest.mark.parametrize("method,url,body", WRITES)
def test_member_can_change_segments(setup, method, url, body):
    client, _ = setup("member")
    assert _call(client, method, url, body).status_code in (200, 201)


def test_viewer_can_list_segments(setup):
    client, _ = setup("viewer")
    assert client.get("/api/scripts/s1/segments").status_code == 200
