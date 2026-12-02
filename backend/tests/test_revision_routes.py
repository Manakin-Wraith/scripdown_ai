import os, sys
sys.path.insert(0, os.path.join(os.path.dirname(__file__), ".."))
import io
import threading
import pytest

import routes.supabase_routes as sr
import services.revision_service as rs
import middleware.authorization as authz


def _client():
    from app import app
    app.config["TESTING"] = True
    return app.test_client()


@pytest.fixture(autouse=True)
def _bypass_auth(monkeypatch):
    monkeypatch.setattr("middleware.auth.DEV_MODE", True)


def _as_role(monkeypatch, role):
    monkeypatch.setattr(authz, "get_script_role", lambda sid, uid: role)


class FakeScenesTable:
    """Just enough of the query builder for the `scenes` select in
    import_revision: .select().eq('script_id', ...).order(...).execute()."""
    def __init__(self, rows):
        self._rows = rows
        self._script_id = None

    def select(self, *a, **k):
        return self

    def eq(self, col, val):
        if col == 'script_id':
            self._script_id = val
        return self

    def order(self, *a, **k):
        return self

    def execute(self):
        data = [r for r in self._rows if r.get('script_id') == self._script_id]
        return type("R", (), {"data": data})()


class FakeInsertOnlyTable:
    """Records inserts for tables import_revision writes to without reading
    back (analysis_jobs)."""
    def __init__(self, rows):
        self._rows = rows
        self._payload = None

    def insert(self, payload):
        self._payload = payload
        return self

    def execute(self):
        self._rows.append(self._payload)
        return type("R", (), {"data": [self._payload]})()


class FakeVersionsTable:
    """select().eq().order().limit().execute() and insert().execute() on
    script_versions."""
    def __init__(self, rows):
        self._rows = rows
        self._payload = None
        self._pdf_path = None

    def select(self, *a, **k):
        return self

    def eq(self, col, val):
        if col == 'pdf_path':
            self._pdf_path = val
        return self

    def order(self, *a, **k):
        return self

    def limit(self, *a, **k):
        return self

    def insert(self, payload):
        self._payload = payload
        return self

    def execute(self):
        if self._payload is not None:
            row = {"id": "v-new", **self._payload}
            self._rows.append(row)
            return type("R", (), {"data": [row]})()
        if self._pdf_path is not None:
            hit = [r for r in self._rows if r.get("pdf_path") == self._pdf_path]
            return type("R", (), {"data": hit})()
        data = sorted(self._rows, key=lambda r: r["version_number"], reverse=True)
        return type("R", (), {"data": data[:1]})()


class FakeStorage:
    def __init__(self, uploads, fail):
        self._uploads, self._fail = uploads, fail
        self.buckets = []
        self.removed = []

    def from_(self, bucket):
        self.buckets.append(bucket)
        return self

    def remove(self, paths):
        self.removed.append(paths)

    def upload(self, path, data, options=None):
        if self._fail:
            raise RuntimeError("storage down")
        self._uploads.append((path, data, options))


class FakeSupabase:
    def __init__(self, scenes=None, versions=None, upload_fails=False):
        self._scenes = scenes or []
        self.analysis_jobs = []
        self.versions = versions if versions is not None else []
        self.uploads = []
        self.storage = FakeStorage(self.uploads, upload_fails)

    def table(self, name):
        if name == 'script_versions':
            return FakeVersionsTable(self.versions)
        if name == 'scenes':
            return FakeScenesTable(self._scenes)
        if name == 'analysis_jobs':
            return FakeInsertOnlyTable(self.analysis_jobs)
        raise AssertionError(f"import_revision unexpectedly queried table {name}")


def _pdf_file(name="revision.pdf"):
    return {"file": (io.BytesIO(b"%PDF-1.4 fake"), name)}


def _fdx_file(name="revision.fdx"):
    return {"file": (io.BytesIO(b"<FinalDraft/>"), name)}


# ---------------------------------------------------------------------------
# Auth / authorization
# ---------------------------------------------------------------------------

def test_import_revision_requires_auth(monkeypatch):
    monkeypatch.setattr("middleware.auth.DEV_MODE", False)
    resp = _client().post(
        "/api/scripts/s1/versions/import",
        data=_pdf_file(), content_type="multipart/form-data",
    )
    assert resp.status_code == 401


def test_import_revision_forbidden_for_viewer(monkeypatch):
    _as_role(monkeypatch, "viewer")
    resp = _client().post(
        "/api/scripts/s1/versions/import",
        data=_pdf_file(), content_type="multipart/form-data",
    )
    assert resp.status_code == 403


# ---------------------------------------------------------------------------
# Input validation
# ---------------------------------------------------------------------------

def test_import_revision_missing_file_returns_400(monkeypatch):
    _as_role(monkeypatch, "member")
    monkeypatch.setattr(sr, "supabase", FakeSupabase())
    resp = _client().post(
        "/api/scripts/s1/versions/import",
        data={}, content_type="multipart/form-data",
    )
    assert resp.status_code == 400
    assert "file" in resp.get_json()["error"].lower()


def test_import_revision_rejects_unsupported_format(monkeypatch):
    _as_role(monkeypatch, "member")
    monkeypatch.setattr(sr, "supabase", FakeSupabase())
    resp = _client().post(
        "/api/scripts/s1/versions/import",
        data=_pdf_file(name="revision.docx"), content_type="multipart/form-data",
    )
    assert resp.status_code == 400
    assert "pdf" in resp.get_json()["error"].lower()
    assert "fdx" in resp.get_json()["error"].lower()


def test_import_revision_accepts_fdx(monkeypatch):
    _as_role(monkeypatch, "member")
    monkeypatch.setattr(sr, "supabase", FakeSupabase(scenes=[]))
    monkeypatch.setattr(rs, "extract_scenes_from_fdx", lambda path: [
        {"scene_number": "1", "int_ext": "INT", "setting": "KITCHEN",
         "time_of_day": "DAY", "full_text": "text", "page_start": 1,
         "page_end": 1, "content_hash": "h1"},
    ])

    def _boom_if_pdf_extractor_called(*a, **k):
        raise AssertionError("FDX upload must not go through extract_scenes_from_pdf")
    monkeypatch.setattr(rs, "extract_scenes_from_pdf", _boom_if_pdf_extractor_called)

    resp = _client().post(
        "/api/scripts/s1/versions/import",
        data={**_fdx_file(), "apply_changes": "false"},
        content_type="multipart/form-data",
    )
    assert resp.status_code == 200
    body = resp.get_json()
    assert body["preview"] is True
    assert body["diff_summary"]["added"] == 1


# ---------------------------------------------------------------------------
# Preview vs. apply behavior
# ---------------------------------------------------------------------------

def test_import_revision_preview_mode_does_not_write(monkeypatch):
    _as_role(monkeypatch, "member")
    monkeypatch.setattr(sr, "supabase", FakeSupabase(scenes=[
        {"id": "sc1", "script_id": "s1", "scene_number": "1",
         "int_ext": "INT", "setting": "KITCHEN", "time_of_day": "DAY",
         "scene_text": "INT. KITCHEN - DAY"},
    ]))
    monkeypatch.setattr(rs, "extract_scenes_from_pdf", lambda path: [
        {"scene_number": "1", "int_ext": "INT", "setting": "KITCHEN", "time_of_day": "DAY",
         "scene_text": "INT. KITCHEN - DAY"},
        {"scene_number": "2", "int_ext": "EXT", "setting": "DESERT", "time_of_day": "NIGHT",
         "scene_text": "EXT. DESERT - NIGHT"},
    ])

    applied = {"called": False}
    def _boom_if_called(*a, **k):
        applied["called"] = True
        raise AssertionError("apply_revision_changes must not run in preview mode")
    monkeypatch.setattr(rs, "apply_revision_changes", _boom_if_called)
    monkeypatch.setattr(rs, "create_version_record", _boom_if_called)

    resp = _client().post(
        "/api/scripts/s1/versions/import",
        data={**_pdf_file(), "apply_changes": "false"},
        content_type="multipart/form-data",
    )
    assert resp.status_code == 200
    body = resp.get_json()
    assert body["preview"] is True
    assert body["diff_summary"]["added"] == 1  # scene 2 is new
    assert applied["called"] is False


def test_import_revision_apply_mode_creates_version_and_applies(monkeypatch):
    _as_role(monkeypatch, "member")
    fake_supabase = FakeSupabase(scenes=[
        {"id": "sc1", "script_id": "s1", "scene_number": "1"},
    ])
    monkeypatch.setattr(sr, "supabase", fake_supabase)
    monkeypatch.setattr(rs, "extract_scenes_from_pdf", lambda path: [
        {"scene_number": "1"}, {"scene_number": "2"},
    ])
    monkeypatch.setattr(rs, "create_version_record",
                         lambda supa, sid, color, pdf_path=None, notes=None, version_number=None:
                         {"id": "v1", "version_number": 1, "revision_color": color})

    calls = {}
    def _apply(supa, sid, version_id, diffs, new_scenes):
        calls["version_id"] = version_id
        calls["diff_count"] = len(diffs)
        return {"added": 1, "modified": 0, "removed": 0, "unchanged": 0,
                "reanalysis_scene_ids": []}
    monkeypatch.setattr(rs, "apply_revision_changes", _apply)

    resp = _client().post(
        "/api/scripts/s1/versions/import",
        data={**_pdf_file(), "revision_color": "pink", "apply_changes": "true"},
        content_type="multipart/form-data",
    )
    assert resp.status_code == 200
    body = resp.get_json()
    assert body["success"] is True
    assert body["version"]["id"] == "v1"
    assert body["applied_stats"]["added"] == 1
    assert calls["version_id"] == "v1"
    # No changed scenes → no re-analysis job should be queued.
    assert body["reanalysis_job_id"] is None
    assert body["reanalysis_scene_count"] == 0
    assert fake_supabase.analysis_jobs == []


def test_import_revision_apply_mode_queues_reanalysis_for_changed_scenes(monkeypatch):
    _as_role(monkeypatch, "member")
    fake_supabase = FakeSupabase(scenes=[])
    monkeypatch.setattr(sr, "supabase", fake_supabase)
    monkeypatch.setattr(rs, "extract_scenes_from_pdf", lambda path: [])
    monkeypatch.setattr(rs, "create_version_record",
                         lambda supa, sid, color, pdf_path=None, notes=None, version_number=None:
                         {"id": "v1", "version_number": 1, "revision_color": color})
    monkeypatch.setattr(rs, "apply_revision_changes",
                         lambda supa, sid, version_id, diffs, new_scenes:
                         {"added": 1, "modified": 1, "removed": 0, "unchanged": 0,
                          "reanalysis_scene_ids": ["sc-new", "sc-modified"]})

    reanalysis_call = {}
    done = threading.Event()
    def _fake_worker(job_id, script_id, scene_ids):
        reanalysis_call["job_id"] = job_id
        reanalysis_call["script_id"] = script_id
        reanalysis_call["scene_ids"] = scene_ids
        done.set()
    monkeypatch.setattr(sr, "process_bulk_analysis_job", _fake_worker)

    resp = _client().post(
        "/api/scripts/s1/versions/import",
        data={**_pdf_file(), "apply_changes": "true"},
        content_type="multipart/form-data",
    )
    assert resp.status_code == 200
    body = resp.get_json()
    assert body["reanalysis_scene_count"] == 2
    assert body["reanalysis_job_id"] is not None

    assert done.wait(timeout=2), "background re-analysis worker never ran"
    assert reanalysis_call["script_id"] == "s1"
    assert reanalysis_call["scene_ids"] == ["sc-new", "sc-modified"]
    assert reanalysis_call["job_id"] == body["reanalysis_job_id"]

    # A queued analysis_jobs row was written up front, before the thread ran.
    assert len(fake_supabase.analysis_jobs) == 1
    job_row = fake_supabase.analysis_jobs[0]
    assert job_row["job_type"] == "revision_reanalysis"
    assert job_row["status"] == "queued"
    assert job_row["id"] == body["reanalysis_job_id"]


def test_import_revision_apply_mode_failed_version_returns_500(monkeypatch):
    _as_role(monkeypatch, "member")
    monkeypatch.setattr(sr, "supabase", FakeSupabase(scenes=[]))
    monkeypatch.setattr(rs, "extract_scenes_from_pdf", lambda path: [])
    monkeypatch.setattr(rs, "create_version_record",
                         lambda supa, sid, color, pdf_path=None, notes=None, version_number=None: None)

    resp = _client().post(
        "/api/scripts/s1/versions/import",
        data={**_pdf_file(), "apply_changes": "true"},
        content_type="multipart/form-data",
    )
    assert resp.status_code == 500


# ---------------------------------------------------------------------------
# Revised PDF is stored in Storage and recorded on the version row
# ---------------------------------------------------------------------------

def _real_version_flow(monkeypatch, fake):
    """Apply path with the real create_version_record against the fake."""
    _as_role(monkeypatch, "member")
    monkeypatch.setattr(sr, "supabase", fake)
    monkeypatch.setattr(rs, "extract_scenes_from_pdf", lambda path: [])
    monkeypatch.setattr(rs, "extract_scenes_from_fdx", lambda path: [])
    monkeypatch.setattr(rs, "apply_revision_changes",
                         lambda *a, **k: {"added": 0, "modified": 0, "removed": 0,
                                          "unchanged": 0, "reanalysis_scene_ids": []})


def test_apply_pdf_revision_uploads_pdf_and_stores_path(monkeypatch):
    fake = FakeSupabase(versions=[{"script_id": "s1", "version_number": 2}])
    _real_version_flow(monkeypatch, fake)
    order = []
    real_create = rs.create_version_record

    def _create(*a, **k):
        order.append(len(fake.uploads))
        return real_create(*a, **k)
    monkeypatch.setattr(rs, "create_version_record", _create)

    resp = _client().post(
        "/api/scripts/s1/versions/import",
        data={**_pdf_file(), "apply_changes": "true"},
        content_type="multipart/form-data",
    )
    assert resp.status_code == 200
    assert len(fake.uploads) == 1
    path, data, options = fake.uploads[0]
    assert path.startswith("s1/revisions/v3-") and path.endswith(".pdf")
    assert data == b"%PDF-1.4 fake"
    assert options == {"content-type": "application/pdf", "upsert": "false"}
    assert fake.storage.buckets == ["scripts"]
    assert order == [1]  # the upload happened before the version row
    assert resp.get_json()["version"]["pdf_path"] == path
    assert fake.versions[-1]["pdf_path"] == path


def test_each_upload_gets_a_unique_key(monkeypatch):
    fake = FakeSupabase()
    _real_version_flow(monkeypatch, fake)
    for _ in range(2):
        _client().post(
            "/api/scripts/s1/versions/import",
            data={**_pdf_file(), "apply_changes": "true"},
            content_type="multipart/form-data",
        )
    assert len(fake.uploads) == 2
    assert fake.uploads[0][0] != fake.uploads[1][0]


def test_apply_fdx_revision_leaves_pdf_path_null(monkeypatch):
    fake = FakeSupabase()
    _real_version_flow(monkeypatch, fake)
    resp = _client().post(
        "/api/scripts/s1/versions/import",
        data={**_fdx_file(), "apply_changes": "true"},
        content_type="multipart/form-data",
    )
    assert resp.status_code == 200
    assert fake.uploads == []
    assert fake.versions[-1]["pdf_path"] is None


def test_failed_upload_creates_no_version_row(monkeypatch):
    fake = FakeSupabase(upload_fails=True)
    _real_version_flow(monkeypatch, fake)
    resp = _client().post(
        "/api/scripts/s1/versions/import",
        data={**_pdf_file(), "apply_changes": "true"},
        content_type="multipart/form-data",
    )
    assert resp.status_code == 500
    assert "error" in resp.get_json()
    assert fake.versions == []


def test_version_row_number_matches_uploaded_path_number(monkeypatch):
    fake = FakeSupabase(versions=[{"script_id": "s1", "version_number": 2}])
    _real_version_flow(monkeypatch, fake)
    calls = []

    def _next(supa, sid):
        calls.append(1)
        return 3 if len(calls) == 1 else 99  # a later call would disagree
    monkeypatch.setattr(rs, "next_version_number", _next)

    resp = _client().post(
        "/api/scripts/s1/versions/import",
        data={**_pdf_file(), "apply_changes": "true"},
        content_type="multipart/form-data",
    )
    assert resp.status_code == 200
    assert fake.uploads[0][0].startswith("s1/revisions/v3-")
    assert fake.versions[-1]["version_number"] == 3
    assert len(calls) == 1


def test_orphan_pdf_removed_when_version_record_is_none(monkeypatch):
    fake = FakeSupabase()
    _real_version_flow(monkeypatch, fake)
    monkeypatch.setattr(rs, "create_version_record", lambda *a, **k: None)
    resp = _client().post(
        "/api/scripts/s1/versions/import",
        data={**_pdf_file(), "apply_changes": "true"},
        content_type="multipart/form-data",
    )
    assert resp.status_code == 500
    assert fake.storage.removed == [[fake.uploads[0][0]]]


def test_pdf_kept_when_apply_changes_raises(monkeypatch):
    # The version row exists and points at the PDF, so the file must stay.
    fake = FakeSupabase()
    _real_version_flow(monkeypatch, fake)

    def _boom(*a, **k):
        raise RuntimeError("apply failed")
    monkeypatch.setattr(rs, "apply_revision_changes", _boom)
    resp = _client().post(
        "/api/scripts/s1/versions/import",
        data={**_pdf_file(), "apply_changes": "true"},
        content_type="multipart/form-data",
    )
    assert resp.status_code == 500
    assert "apply failed" in resp.get_json()["error"]  # original error not masked
    assert fake.storage.removed == []
    assert fake.versions[-1]["pdf_path"] == fake.uploads[0][0]


def test_create_raises_before_insert_removes_pdf(monkeypatch):
    fake = FakeSupabase()
    _real_version_flow(monkeypatch, fake)

    def _boom(*a, **k):
        raise RuntimeError("insert failed")
    monkeypatch.setattr(rs, "create_version_record", _boom)
    resp = _client().post(
        "/api/scripts/s1/versions/import",
        data={**_pdf_file(), "apply_changes": "true"},
        content_type="multipart/form-data",
    )
    assert resp.status_code == 500
    assert fake.storage.removed == [[fake.uploads[0][0]]]


def test_create_raises_after_insert_keeps_pdf(monkeypatch):
    fake = FakeSupabase()
    _real_version_flow(monkeypatch, fake)
    real_create = rs.create_version_record

    def _insert_then_raise(*a, **k):
        real_create(*a, **k)
        raise RuntimeError("post-insert failure")
    monkeypatch.setattr(rs, "create_version_record", _insert_then_raise)
    resp = _client().post(
        "/api/scripts/s1/versions/import",
        data={**_pdf_file(), "apply_changes": "true"},
        content_type="multipart/form-data",
    )
    assert resp.status_code == 500
    assert fake.storage.removed == []
    assert len(fake.versions) == 1


def test_failed_cleanup_does_not_mask_original_error(monkeypatch):
    fake = FakeSupabase()
    _real_version_flow(monkeypatch, fake)
    monkeypatch.setattr(rs, "create_version_record", lambda *a, **k: None)

    def _rm_boom(paths):
        raise RuntimeError("remove failed")
    fake.storage.remove = _rm_boom
    resp = _client().post(
        "/api/scripts/s1/versions/import",
        data={**_pdf_file(), "apply_changes": "true"},
        content_type="multipart/form-data",
    )
    assert resp.status_code == 500
    assert resp.get_json()["error"] == "Failed to create version record"


def test_preview_only_import_does_not_upload(monkeypatch):
    fake = FakeSupabase()
    _real_version_flow(monkeypatch, fake)
    resp = _client().post(
        "/api/scripts/s1/versions/import",
        data={**_pdf_file(), "apply_changes": "false"},
        content_type="multipart/form-data",
    )
    assert resp.status_code == 200
    assert fake.uploads == []
    assert fake.versions == []


# ---------------------------------------------------------------------------
# GET /pdf-url serves the latest revision's PDF
# ---------------------------------------------------------------------------

class _ViewerTable:
    def __init__(self, name, versions):
        self.name, self._versions = name, versions

    def select(self, *a, **k):
        return self

    def eq(self, *a, **k):
        return self

    def order(self, *a, **k):
        return self

    def limit(self, *a, **k):
        return self

    def single(self):
        return self

    def execute(self):
        if self.name == 'script_versions':
            return type("R", (), {"data": self._versions})()
        return type("R", (), {"data": {
            "file_path": "s1/orig.pdf", "file_name": "orig.pdf", "title": "T",
            "preview_pdf_path": "s1/preview.pdf"}})()


class _ViewerSupabase:
    def __init__(self, versions):
        self._versions = versions
        self.signed = []
        self.storage = self

    def from_(self, bucket):
        return self

    def create_signed_url(self, path, ttl):
        self.signed.append(path)
        return {"signedURL": f"https://signed/{path}"}

    def table(self, name):
        return _ViewerTable(name, self._versions)


def test_pdf_url_serves_latest_version_pdf_when_present(monkeypatch):
    _as_role(monkeypatch, "viewer")
    fake = _ViewerSupabase([{"version_number": 2, "pdf_path": "s1/revisions/v2.pdf"}])
    monkeypatch.setattr(sr, "supabase", fake)
    resp = _client().get("/api/scripts/s1/pdf-url")
    assert resp.status_code == 200
    assert fake.signed == ["s1/revisions/v2.pdf"]


def test_pdf_url_ignores_version_pdf_in_another_scripts_folder(monkeypatch):
    _as_role(monkeypatch, "viewer")
    fake = _ViewerSupabase([{"version_number": 2, "pdf_path": "other-script/revisions/v1.pdf"}])
    monkeypatch.setattr(sr, "supabase", fake)
    resp = _client().get("/api/scripts/s1/pdf-url")
    assert resp.status_code == 200
    assert fake.signed == ["s1/preview.pdf"]


def test_pdf_url_falls_back_when_latest_version_has_no_pdf(monkeypatch):
    _as_role(monkeypatch, "viewer")
    fake = _ViewerSupabase([{"version_number": 2, "pdf_path": None}])
    monkeypatch.setattr(sr, "supabase", fake)
    resp = _client().get("/api/scripts/s1/pdf-url")
    assert resp.status_code == 200
    assert fake.signed == ["s1/preview.pdf"]


# ---------------------------------------------------------------------------
# GET /versions, /versions/<id>, /versions/<id>/diff — smoke coverage
# ---------------------------------------------------------------------------

class FakeVersionsSupabase:
    """Minimal chainable stub for the plain select() calls these GET
    endpoints issue directly against `supabase`."""
    def __init__(self, versions=None, history=None):
        self._versions = versions or []
        self._history = history or []

    def table(self, name):
        rows = self._versions if name == 'script_versions' else self._history
        return _ChainTable(rows)


class _ChainTable:
    def __init__(self, rows):
        self._rows, self._filters, self._single = rows, [], False

    def select(self, *a, **k):
        return self

    def eq(self, col, val):
        self._filters.append((col, val))
        return self

    def order(self, *a, **k):
        return self

    def single(self):
        self._single = True
        return self

    def execute(self):
        data = [r for r in self._rows if all(r.get(c) == v for c, v in self._filters)]
        if self._single:
            return type("R", (), {"data": data[0] if data else None})()
        return type("R", (), {"data": data})()


def test_get_script_versions_returns_list(monkeypatch):
    _as_role(monkeypatch, "member")
    monkeypatch.setattr(sr, "supabase", FakeVersionsSupabase(versions=[
        {"id": "v1", "script_id": "s1", "version_number": 1},
    ]))
    resp = _client().get("/api/scripts/s1/versions")
    assert resp.status_code == 200
    assert resp.get_json()["total"] == 1


def test_get_script_versions_forbidden_for_viewer(monkeypatch):
    _as_role(monkeypatch, "viewer")
    resp = _client().get("/api/scripts/s1/versions")
    assert resp.status_code == 403


def test_get_version_details_404_when_missing(monkeypatch):
    _as_role(monkeypatch, "member")
    monkeypatch.setattr(sr, "supabase", FakeVersionsSupabase(versions=[]))
    resp = _client().get("/api/scripts/s1/versions/missing")
    assert resp.status_code == 404
