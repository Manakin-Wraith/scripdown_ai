"""Tests for sides_service: source resolution, PDF cutting, download."""
import os
import re
import sys

import fitz
import pytest

sys.path.insert(0, os.path.join(os.path.dirname(__file__), ".."))

from services.sides_service import SidesError, cut_sides, download_source, resolve_source
from sides_support import MockSupabase, build_script_pdf


def _db(scripts, versions=()):
    return MockSupabase({"scripts": list(scripts), "script_versions": list(versions)})


def _version(vid, number, pdf_path, color=None):
    return {"id": vid, "script_id": "s1", "version_number": number,
            "revision_color": color, "pdf_path": pdf_path}


def test_resolve_source_prefers_latest_version_pdf():
    db = _db(
        [{"id": "s1", "file_path": "s1/orig.pdf", "preview_pdf_path": None}],
        [_version("v1", 1, "s1/revisions/v1.pdf", "blue"),
         _version("v2", 2, "s1/revisions/v2.pdf", "pink")],
    )
    assert resolve_source(db, "s1") == {
        "storage_path": "s1/revisions/v2.pdf",
        "version_id": "v2",
        "version_number": 2,
        "revision_label": "Pink rev",
    }


def test_resolve_source_latest_version_without_pdf_is_source_missing():
    db = _db(
        [{"id": "s1", "file_path": "s1/orig.pdf", "preview_pdf_path": None}],
        [_version("v1", 1, "s1/revisions/v1.pdf"), _version("v2", 2, None)],
    )
    with pytest.raises(SidesError) as exc:
        resolve_source(db, "s1")
    assert exc.value.code == "source_missing"
    assert "2" in exc.value.message


def test_resolve_source_no_versions_uses_preview_then_file_path():
    db = _db([{"id": "s1", "file_path": "s1/orig.pdf", "preview_pdf_path": "s1/preview.pdf"}])
    src = resolve_source(db, "s1")
    assert src["storage_path"] == "s1/preview.pdf"
    assert src["version_id"] is None and src["version_number"] is None
    assert src["revision_label"] == "Original"

    db = _db([{"id": "s1", "file_path": "s1/orig.pdf", "preview_pdf_path": None}])
    assert resolve_source(db, "s1")["storage_path"] == "s1/orig.pdf"


def test_resolve_source_fdx_without_preview_is_source_missing():
    db = _db([{"id": "s1", "file_path": "s1/orig.fdx", "preview_pdf_path": None}])
    with pytest.raises(SidesError) as exc:
        resolve_source(db, "s1")
    assert exc.value.code == "source_missing"


def test_resolve_source_unknown_script_is_not_found():
    with pytest.raises(SidesError) as exc:
        resolve_source(_db([]), "nope")
    assert exc.value.code == "not_found"


def _make_pdf(pages=5):
    doc = fitz.open()
    for i in range(1, pages + 1):
        page = doc.new_page()
        page.insert_text((72, 72), f"PAGE {i}", fontsize=12)
    data = doc.tobytes()
    doc.close()
    return data


def test_cut_sides_page_order_and_count():
    out = cut_sides(_make_pdf(), [4, 2], {4: "A stamp", 2: "B stamp"})
    doc = fitz.open(stream=out, filetype="pdf")
    assert doc.page_count == 2
    first, second = doc[0].get_text(), doc[1].get_text()
    assert "PAGE 4" in first and "A stamp" in first
    assert "PAGE 2" in second and "B stamp" in second
    assert "PAGE 2" not in first


def test_cut_sides_stamp_sits_in_bottom_margin_without_overlapping_content():
    src = fitz.open()
    page = src.new_page()
    # content that runs right down into the stamp zone
    page.insert_text((72, page.rect.height - 22), "LOW CONTENT", fontsize=12)
    out = cut_sides(src.tobytes(), [1], {1: "Day 1 stamp"})
    doc = fitz.open(stream=out, filetype="pdf")
    words = doc[0].get_text("words")
    stamp = [fitz.Rect(w[:4]) for w in words if w[4] in ("Day", "1", "stamp")]
    content = [fitz.Rect(w[:4]) for w in words if w[4] in ("LOW", "CONTENT")]
    assert stamp and content
    for s in stamp:
        assert s.y1 <= doc[0].rect.height
        assert not any(s.intersects(c) for c in content)


def test_cut_sides_draws_a_strike_out_over_the_given_ranges_and_labels_it():
    src = fitz.open()
    page = src.new_page()
    page.insert_text((72, 100), "KEEP THIS SCENE", fontsize=12)
    page.insert_text((72, 300), "OTHER SCENE TEXT", fontsize=12)
    out = cut_sides(src.tobytes(), [1], {1: "Day 1 stamp"}, strikes={1: [(280.0, 400.0)]})
    doc = fitz.open(stream=out, filetype="pdf")
    out_page = doc[0]
    text = out_page.get_text()
    assert "NOT THIS DAY" in text and "KEEP THIS SCENE" in text and "OTHER SCENE TEXT" in text
    drawn = [fitz.Rect(d["rect"]) for d in out_page.get_drawings()]
    assert drawn, "expected the strike-out to be drawn"
    assert all(r.y0 >= 276 and r.y1 <= 402 for r in drawn)  # the block, give or take 2pt padding
    # nothing is drawn over the kept scene
    assert not any(r.intersects(fitz.Rect(0, 80, 612, 110)) for r in drawn)


def test_cut_sides_keeps_strike_outs_out_of_the_footer_margin():
    src = fitz.open()
    src.new_page()
    out = cut_sides(src.tobytes(), [1], {1: "Day 1 stamp"}, strikes={1: [(700.0, 792.0)]})
    doc = fitz.open(stream=out, filetype="pdf")
    drawn = [fitz.Rect(d["rect"]) for d in doc[0].get_drawings()]
    assert drawn and all(r.y1 <= doc[0].rect.height - 40 for r in drawn)


def test_cut_sides_rejects_empty_and_duplicate_pages():
    pdf = _make_pdf(3)
    with pytest.raises(SidesError) as exc:
        cut_sides(pdf, [], {})
    assert exc.value.code == "no_pages"
    with pytest.raises(ValueError):
        cut_sides(pdf, [2, 2], {2: "x"})
    with pytest.raises(ValueError):
        cut_sides(pdf, [4], {4: "x"})


def test_download_source_returns_bytes():
    db = MockSupabase()
    db.storage.from_("scripts").files["s1/a.pdf"] = b"%PDF"
    assert download_source(db, "s1/a.pdf") == b"%PDF"


def test_download_source_failure_is_storage_error():
    db = MockSupabase()
    db.storage.from_("scripts").error = RuntimeError("boom")
    with pytest.raises(SidesError) as exc:
        download_source(db, "s1/a.pdf")
    assert exc.value.code == "storage_error"


def test_download_source_empty_is_storage_error():
    with pytest.raises(SidesError) as exc:
        download_source(MockSupabase(), "missing.pdf")
    assert exc.value.code == "storage_error"


# ---- status and generation ----

import services.sides_service as svc  # noqa: E402

# Scene 14 runs pages 1-2, scene 15 pages 3-4, scene 16 pages 5-6: each heading is
# the first thing on its page, so the previous scene ends on the page before.
# The scenes table's own page numbers below are deliberately different (the
# parser's screenplay-page estimate), to prove they are never used for cutting.
SIX_PAGE_PDF = build_script_pdf([
    [("heading", "14", "INT. HOUSE - DAY"), ("text", "PAGE 1")],
    [("page_no", "1."), ("text", "PAGE 2")],
    [("page_no", "2."), ("heading", "15", "INT. HOUSE - NIGHT"), ("text", "PAGE 3")],
    [("page_no", "3."), ("text", "PAGE 4")],
    [("page_no", "4."), ("heading", "16", "EXT. GARDEN - DAY"), ("text", "PAGE 5")],
    [("page_no", "5."), ("text", "PAGE 6")],
])


def _scene(sid, number, rev, start, end=None, script_id="s1"):
    return {"id": sid, "script_id": script_id, "scene_number": number, "scene_order": 0,
            "revision_number": rev, "page_start": start, "page_end": end}


def _link(day_id, scene_id, sort_order):
    return {"id": f"link-{day_id}-{scene_id}", "shooting_day_id": day_id, "scene_id": scene_id,
            "sort_order": sort_order}


def _world(day_scenes=("sc1", "sc2", "sc3"), versions=None, issues=(), shoot_date="2026-12-14",
           pdf=SIX_PAGE_PDF):
    """One script s1 on one schedule; day d1 (Day 3) carries `day_scenes` in order."""
    if versions is None:
        versions = [_version("v1", 1, "s1/revisions/v1.pdf", "blue")]
    store = {
        "scripts": [{"id": "s1", "file_path": "s1/orig.pdf", "preview_pdf_path": None,
                     "production_id": "p1"}],
        "script_versions": list(versions),
        "shooting_schedules": [{"id": "sch1", "script_id": "s1"}],
        "shooting_days": [{"id": "d1", "schedule_id": "sch1", "day_number": 3,
                           "shoot_date": shoot_date}],
        "scenes": [_scene("sc1", "14", 0, 1, 2), _scene("sc2", "15", None, 2, 3),
                   _scene("sc3", "16", 1, 5)],
        "shooting_day_scenes": [_link("d1", sid, i) for i, sid in enumerate(day_scenes)],
        "shooting_day_sides": list(issues),
    }
    db = MockSupabase(store)
    if pdf is not None:
        db.storage.from_("scripts").files["s1/revisions/v1.pdf"] = pdf
    return db


def _issue(snapshot, generated_at="2026-12-10T10:00:00+00:00", day_id="d1", version_number=1):
    return {"id": f"iss-{day_id}-{generated_at}", "shooting_day_id": day_id,
            "script_version_id": "v1", "version_number": version_number,
            "revision_label": "Blue rev", "scene_snapshot": snapshot, "generated_by": "u0",
            "generated_at": generated_at}


def _snap(sid, number, rev, *_stored_pages):
    return {"scene_id": sid, "scene_number": number, "revision_number": rev}


FULL_SNAPSHOT = [_snap("sc1", "14", 0, 1, 2), _snap("sc2", "15", 0, 2, 3), _snap("sc3", "16", 1, 5)]


@pytest.fixture
def use_db(monkeypatch):
    def _use(db):
        monkeypatch.setattr(svc, "get_supabase_admin", lambda: db)
        return db
    return _use


def _page_texts(pdf_bytes):
    doc = fitz.open(stream=pdf_bytes, filetype="pdf")
    try:
        return [p.get_text() for p in doc]
    finally:
        doc.close()


def _page_markers(pdf_bytes):
    """['PAGE 1', 'PAGE 3', ...]: which source pages ended up in the output."""
    return [re.search(r"PAGE \d", t).group(0) for t in _page_texts(pdf_bytes)]


def test_generate_strikes_out_scenes_that_are_not_on_the_day_and_keeps_the_rest(use_db):
    shared = build_script_pdf([
        [("heading", "14", "INT. HOUSE - DAY"), ("text", "SCENE 14 ACTION"),
         ("heading", "15", "INT. HOUSE - NIGHT"), ("text", "SCENE 15 ACTION")],
        [("page_no", "1."), ("text", "SCENE 15 CONTINUES")],
    ])
    use_db(_world(day_scenes=("sc2",), pdf=shared))  # the day has scene 15 only
    result = svc.generate("d1", "u1")

    doc = fitz.open(stream=result["pdf"], filetype="pdf")
    first, second = doc[0], doc[1]
    assert first.get_text().count("NOT THIS DAY") == 1
    assert "NOT THIS DAY" not in second.get_text()
    heading_15_y = next(b[1] for b in first.get_text("blocks") if b[4].startswith("15"))
    drawn = [fitz.Rect(d["rect"]) for d in first.get_drawings()]
    assert drawn and all(r.y1 <= heading_15_y for r in drawn)   # only scene 14's block
    assert not second.get_drawings()


def test_generate_strikes_nothing_when_every_scene_on_the_pages_is_on_the_day(use_db):
    use_db(_world())  # the day has scenes 14, 15, 16: every scene in the PDF
    doc = fitz.open(stream=svc.generate("d1", "u1")["pdf"], filetype="pdf")
    assert all("NOT THIS DAY" not in p.get_text() and not p.get_drawings() for p in doc)


def test_generate_records_issue_with_full_day_snapshot(use_db):
    db = use_db(_world())
    result = svc.generate("d1", "u1")

    texts = _page_texts(result["pdf"])
    assert _page_markers(result["pdf"]) == [f"PAGE {i}" for i in range(1, 7)]
    assert "Day 3 · Mon 14 Dec · Sc 14 · Blue rev" in texts[0]
    assert "Day 3 · Mon 14 Dec · Sc 15 · Blue rev" in texts[2]
    assert result["filename"] == "Sides - Day 3 - 2026-12-14.pdf"
    assert result["unpaged_scenes"] == [] and result["dropped_pages"] == []

    (row,) = db.store["shooting_day_sides"]
    assert row["shooting_day_id"] == "d1"
    assert row["script_version_id"] == "v1"
    assert row["version_number"] == 1
    assert row["revision_label"] == "Blue rev"
    assert row["generated_by"] == "u1"
    assert row["scene_snapshot"] == FULL_SNAPSHOT  # null revision_number stored as 0


def test_generate_empty_day_raises_no_pages(use_db):
    db = use_db(_world(day_scenes=()))
    with pytest.raises(SidesError) as exc:
        svc.generate("d1", "u1")
    assert exc.value.code == "no_pages"
    assert db.store["shooting_day_sides"] == []


def test_generate_scenes_not_found_in_the_pdf_raise_no_pages(use_db):
    db = _world()
    for scene in db.store["scenes"]:
        scene["scene_number"] = "99" + scene["scene_number"]  # printed nowhere in the PDF
    use_db(db)
    with pytest.raises(SidesError) as exc:
        svc.generate("d1", "u1")
    assert exc.value.code == "no_pages"
    assert "could be found in the script PDF" in exc.value.message
    assert db.store["shooting_day_sides"] == []


def test_generate_ignores_the_scenes_tables_page_numbers(use_db):
    db = _world()
    for scene in db.store["scenes"]:
        scene["page_start"], scene["page_end"] = 40, 41  # parser estimates, not PDF pages
    use_db(db)
    result = svc.generate("d1", "u1")
    assert _page_markers(result["pdf"]) == [f"PAGE {i}" for i in range(1, 7)]
    assert result["unpaged_scenes"] == []


def test_generate_reports_a_scene_missing_from_the_pdf_and_prints_the_rest(use_db):
    db = _world()
    db.store["scenes"][1]["scene_number"] = "15X"  # heading not in this PDF
    use_db(db)
    result = svc.generate("d1", "u1")
    assert result["unpaged_scenes"] == ["15X"]
    assert _page_markers(result["pdf"]) == ["PAGE 1", "PAGE 2", "PAGE 5", "PAGE 6"]


def test_generate_unknown_day_is_not_found(use_db):
    use_db(_world())
    with pytest.raises(SidesError) as exc:
        svc.generate("nope", "u1")
    assert exc.value.code == "not_found"


def test_generate_changed_only_cuts_only_changed_scenes_pages(use_db):
    db = _world(issues=[_issue(FULL_SNAPSHOT)])
    db.store["scenes"][2]["revision_number"] = 2  # scene 16 revised
    use_db(db)

    result = svc.generate("d1", "u1", changed_only=True)

    texts = _page_texts(result["pdf"])
    assert _page_markers(result["pdf"]) == ["PAGE 5", "PAGE 6"]
    assert all("Sc 16" in t for t in texts)
    new_row = db.store["shooting_day_sides"][-1]
    assert [s["scene_id"] for s in new_row["scene_snapshot"]] == ["sc1", "sc2", "sc3"]
    assert new_row["scene_snapshot"][2]["revision_number"] == 2


def test_generate_changed_only_includes_added_scenes(use_db):
    use_db(_world(issues=[_issue(FULL_SNAPSHOT[:2])]))
    pdf = svc.generate("d1", "u1", changed_only=True)["pdf"]
    assert _page_markers(pdf) == ["PAGE 5", "PAGE 6"]


def test_generate_changed_only_without_changes_raises_nothing_changed(use_db):
    db = use_db(_world(issues=[_issue(FULL_SNAPSHOT)]))
    with pytest.raises(SidesError) as exc:
        svc.generate("d1", "u1", changed_only=True)
    assert exc.value.code == "nothing_changed"
    assert len(db.store["shooting_day_sides"]) == 1


def test_generate_changed_only_without_previous_issue_raises_nothing_changed(use_db):
    use_db(_world())
    with pytest.raises(SidesError) as exc:
        svc.generate("d1", "u1", changed_only=True)
    assert exc.value.code == "nothing_changed"


def test_generate_missing_storage_file_is_storage_error(use_db):
    db = use_db(_world(pdf=None))
    with pytest.raises(SidesError) as exc:
        svc.generate("d1", "u1")
    assert exc.value.code == "storage_error"
    assert db.store["shooting_day_sides"] == []


def test_generate_download_exception_message_hides_raw_error(use_db):
    db = use_db(_world())
    db.storage.from_("scripts").error = RuntimeError("secret bucket detail")
    with pytest.raises(SidesError) as exc:
        svc.generate("d1", "u1")
    assert exc.value.code == "storage_error"
    assert "secret bucket detail" not in exc.value.message


def test_generate_corrupt_pdf_is_storage_error(use_db):
    db = use_db(_world(pdf=b"not a pdf at all"))
    with pytest.raises(SidesError) as exc:
        svc.generate("d1", "u1")
    assert exc.value.code == "storage_error"
    assert db.store["shooting_day_sides"] == []


def test_generate_source_missing_propagates(use_db):
    use_db(_world(versions=[_version("v1", 1, None)]))
    with pytest.raises(SidesError) as exc:
        svc.generate("d1", "u1")
    assert exc.value.code == "source_missing"


def test_generate_stamps_without_a_date(use_db):
    use_db(_world(shoot_date=None))
    result = svc.generate("d1", "u1")
    assert "Day 3 · Sc 14 · Blue rev" in _page_texts(result["pdf"])[0]
    assert result["filename"] == "Sides - Day 3 - undated.pdf"


def test_generate_scene_without_a_number_is_reported_not_printed(use_db):
    db = _world()
    db.store["scenes"][0]["scene_number"] = None
    use_db(db)
    result = svc.generate("d1", "u1")
    assert result["unpaged_scenes"] == ["?"]
    assert _page_markers(result["pdf"]) == ["PAGE 3", "PAGE 4", "PAGE 5", "PAGE 6"]


def test_generate_date_with_time_part_is_stamped(use_db):
    use_db(_world(shoot_date="2026-12-14T00:00:00"))
    result = svc.generate("d1", "u1")
    assert "Mon 14 Dec" in _page_texts(result["pdf"])[0]
    assert result["filename"] == "Sides - Day 3 - 2026-12-14.pdf"


def test_generate_skips_day_scene_deleted_from_scenes_table(use_db):
    db = _world()
    db.store["scenes"] = [s for s in db.store["scenes"] if s["id"] != "sc2"]
    use_db(db)
    result = svc.generate("d1", "u1")
    snapshot = db.store["shooting_day_sides"][0]["scene_snapshot"]
    assert [s["scene_id"] for s in snapshot] == ["sc1", "sc3"]
    assert _page_markers(result["pdf"]) == ["PAGE 1", "PAGE 2", "PAGE 5", "PAGE 6"]


def test_get_status_never_issued_is_not_out_of_date(use_db):
    use_db(_world())
    assert svc.get_status("d1") == {
        "available": True, "reason": None, "message": None, "latest_issue": None,
        "out_of_date": False, "changed_scenes": [], "added_scenes": [], "removed_scenes": [],
        "newer_version": False,
    }


def test_get_status_after_revision_flags_changed_scenes(use_db):
    db = _world(issues=[_issue(FULL_SNAPSHOT, "2026-12-10T10:00:00+00:00"),
                        _issue([_snap("sc1", "14", 0, 1, 2)], "2026-12-01T09:00:00+00:00")])
    db.store["scenes"][0]["revision_number"] = 1
    use_db(db)
    status = svc.get_status("d1")
    assert status["available"] is True
    assert status["latest_issue"] == {"generated_at": "2026-12-10T10:00:00+00:00",
                                      "revision_label": "Blue rev", "generated_by": "u0"}
    assert status["out_of_date"] is True
    assert status["changed_scenes"] == ["14"]
    assert status["added_scenes"] == [] and status["removed_scenes"] == []


def test_get_status_null_revision_matches_snapshot_zero(use_db):
    # scene 15 has revision_number None now; the snapshot recorded 0
    use_db(_world(issues=[_issue(FULL_SNAPSHOT)]))
    status = svc.get_status("d1")
    assert status["out_of_date"] is False and status["changed_scenes"] == []


def test_get_status_newer_version_alone_is_not_out_of_date(use_db):
    db = _world(issues=[_issue(FULL_SNAPSHOT)])
    db.store["script_versions"].append(_version("v2", 2, "s1/revisions/v2.pdf", "pink"))
    use_db(db)
    status = svc.get_status("d1")
    assert status["newer_version"] is True
    assert status["out_of_date"] is False


def test_get_status_removed_scene_row_deleted_from_scenes_table(use_db):
    db = _world(issues=[_issue(FULL_SNAPSHOT)])
    db.store["scenes"] = [s for s in db.store["scenes"] if s["id"] != "sc2"]
    use_db(db)
    status = svc.get_status("d1")
    assert status["out_of_date"] is True
    assert status["removed_scenes"] == ["15"]


def test_get_status_source_missing_is_unavailable(use_db):
    use_db(_world(versions=[_version("v1", 1, None)]))
    status = svc.get_status("d1")
    assert status["available"] is False
    assert status["reason"] == "source_missing"
    assert "Revision 1" in status["message"]


def test_get_status_empty_day_is_no_pages(use_db):
    use_db(_world(day_scenes=()))
    status = svc.get_status("d1")
    assert status["available"] is False and status["reason"] == "no_pages"
    assert status["message"]


def test_get_status_unknown_day_is_not_found(use_db):
    use_db(_world())
    with pytest.raises(SidesError) as exc:
        svc.get_status("nope")
    assert exc.value.code == "not_found"


def _multi_day_world(n_days):
    """Day d1 as in _world (issued, then scene 14 revised), plus days d2..dn on
    script s2 (no versions). Even days have an issue; d3 has no scenes."""
    db = _world(issues=[_issue(FULL_SNAPSHOT)])
    db.store["scenes"][0]["revision_number"] = 3
    s = db.store
    s["scripts"].append({"id": "s2", "file_path": "s2/orig.pdf", "preview_pdf_path": None,
                         "production_id": "p1"})
    s["shooting_schedules"].append({"id": "sch2", "script_id": "s2"})
    for i in range(2, n_days + 1):
        did = f"d{i}"
        s["shooting_days"].append({"id": did, "schedule_id": "sch2", "day_number": i,
                                   "shoot_date": None})
        if i == 3:
            continue
        s["scenes"].append(_scene(f"x{i}", f"{i}0", 0, i, script_id="s2"))
        s["shooting_day_scenes"].append(_link(did, f"x{i}", 0))
        if i % 2 == 0:
            s["shooting_day_sides"].append(
                _issue([_snap(f"x{i}", f"{i}0", 0, i)], day_id=did, version_number=None))
    return db


def _days_for(db):
    script_by_schedule = {sch["id"]: sch["script_id"] for sch in db.store["shooting_schedules"]}
    return [{"day_id": d["id"], "day_number": d["day_number"], "shoot_date": d["shoot_date"],
             "script_id": script_by_schedule[d["schedule_id"]], "schedule_id": d["schedule_id"]}
            for d in db.store["shooting_days"]]


@pytest.fixture
def production_db(use_db, monkeypatch):
    def _make(n_days):
        db = use_db(_multi_day_world(n_days))
        calls = []

        def fake_list(production_id, user_id):
            calls.append((production_id, user_id))
            return _days_for(db)
        monkeypatch.setattr(svc.call_sheet_service, "list_shoot_days", fake_list)
        return db, calls
    return _make


def test_get_production_statuses_matches_get_status_for_each_day(production_db):
    _db_, calls = production_db(4)
    statuses = svc.get_production_statuses("p1", "u1")
    assert calls == [("p1", "u1")]
    assert set(statuses) == {"d1", "d2", "d3", "d4"}
    for day_id, status in statuses.items():
        assert status == svc.get_status(day_id), day_id
    assert statuses["d1"]["changed_scenes"] == ["14"]
    assert statuses["d2"]["latest_issue"] is not None
    assert statuses["d3"]["reason"] == "no_pages"


def test_get_production_statuses_query_count_does_not_grow_with_days(production_db):
    tables = ("scenes", "latest_shooting_day_sides", "shooting_day_sides", "shooting_day_scenes",
              "script_versions", "scripts")
    counts = []
    for n in (2, 6):
        db, _ = production_db(n)
        svc.get_production_statuses("p1", "u1")
        counts.append({t: db.select_counts.get(t, 0) for t in tables})
    assert counts[0] == counts[1]
    assert counts[0]["scenes"] == 1 and counts[0]["latest_shooting_day_sides"] == 1
    assert counts[0]["shooting_day_scenes"] == 1 and counts[0]["shooting_day_sides"] == 0


def test_bulk_reads_page_past_the_row_cap(use_db, monkeypatch):
    # Scaled-down PostgREST cap: every read returns at most 2 rows; 7 links, 7 scenes.
    monkeypatch.setattr(svc, "PAGE_SIZE", 2)
    db = _world(day_scenes=[f"sc{i}" for i in range(1, 8)])
    db.store["scenes"] += [_scene(f"sc{i}", str(10 + i), 0, 6) for i in range(4, 8)]
    db.max_rows = 2
    use_db(db)

    svc.generate("d1", "u1")

    snapshot = db.store["shooting_day_sides"][0]["scene_snapshot"]
    assert [s["scene_id"] for s in snapshot] == [f"sc{i}" for i in range(1, 8)]
    assert db.select_counts["shooting_day_scenes"] == 4  # 2 + 2 + 2 + 1
    assert db.select_counts["scenes"] == 4


def test_latest_issue_is_newest_by_generated_at_whatever_the_insert_order(use_db):
    old_full = _issue(FULL_SNAPSHOT, "2026-12-01T09:00:00+00:00")
    new_partial = _issue(FULL_SNAPSHOT[:2], "2026-12-10T10:00:00+00:00")
    for issues in ([old_full, new_partial], [new_partial, old_full]):
        use_db(_world(issues=issues))
        status = svc.get_status("d1")
        assert status["latest_issue"]["generated_at"] == "2026-12-10T10:00:00+00:00"
        assert status["added_scenes"] == ["16"]


def test_get_production_statuses_no_days_is_empty(use_db, monkeypatch):
    use_db(_world())
    monkeypatch.setattr(svc.call_sheet_service, "list_shoot_days", lambda p, u: [])
    assert svc.get_production_statuses("p1", "u1") == {}


# ---- final review fixes ----

def test_omitted_day_scene_is_removed_and_its_old_pages_are_not_cut(use_db):
    db = _world(issues=[_issue(FULL_SNAPSHOT)])
    db.store["scenes"][2]["is_omitted"] = True  # a revision omitted scene 16 (pages 5-6)
    use_db(db)

    status = svc.get_status("d1")
    assert status["out_of_date"] is True
    assert status["removed_scenes"] == ["16"]
    assert status["changed_scenes"] == [] and status["added_scenes"] == []

    pdf = svc.generate("d1", "u1")["pdf"]
    assert _page_markers(pdf) == ["PAGE 1", "PAGE 2", "PAGE 3", "PAGE 4"]  # not scene 16's pages 5-6
    new_row = db.store["shooting_day_sides"][-1]
    assert [s["scene_id"] for s in new_row["scene_snapshot"]] == ["sc1", "sc2"]

    new_row["generated_at"] = "2026-12-20T10:00:00+00:00"  # the DB default in production
    assert svc.get_status("d1")["out_of_date"] is False


def test_all_day_scenes_omitted_is_no_pages(use_db):
    db = _world()
    for scene in db.store["scenes"]:
        scene["is_omitted"] = True
    use_db(db)
    status = svc.get_status("d1")
    assert status["available"] is False and status["reason"] == "no_pages"
    with pytest.raises(SidesError) as exc:
        svc.generate("d1", "u1")
    assert exc.value.code == "no_pages"


def test_production_statuses_drop_omitted_scenes_like_get_status(production_db):
    db, _ = production_db(4)
    next(s for s in db.store["scenes"] if s["id"] == "x4")["is_omitted"] = True
    statuses = svc.get_production_statuses("p1", "u1")
    assert statuses["d4"] == svc.get_status("d4")
    assert statuses["d4"]["removed_scenes"] == ["40"]
    assert statuses["d4"]["reason"] == "no_pages"


@pytest.mark.parametrize("case, script_patch, versions", [
    ("version", {}, [_version("v1", 1, "other-script/revisions/v1.pdf")]),
    ("preview", {"preview_pdf_path": "other-script/preview.pdf"}, []),
    ("file", {"file_path": "other-script/orig.pdf"}, []),
    ("traversal", {"file_path": "s1/../other-script/orig.pdf"}, []),
])
def test_source_path_outside_the_script_folder_is_source_missing(case, script_patch, versions):
    script = {"id": "s1", "file_path": "s1/orig.pdf", "preview_pdf_path": None, **script_patch}
    with pytest.raises(SidesError) as exc:
        resolve_source(_db([script], versions), "s1")
    assert exc.value.code == "source_missing", case


def test_require_script_access_missing_script_is_not_found(use_db, monkeypatch):
    from middleware.authorization import SCRIPT_NOT_FOUND
    use_db(_world())
    monkeypatch.setattr(svc, "get_script_role", lambda *a, **k: SCRIPT_NOT_FOUND)
    with pytest.raises(SidesError) as exc:
        svc.require_script_access("d1", "u1")
    assert exc.value.code == "not_found"


def test_require_script_access_no_role_is_forbidden_and_role_passes(use_db, monkeypatch):
    use_db(_world())
    monkeypatch.setattr(svc, "get_script_role", lambda *a, **k: None)
    with pytest.raises(SidesError) as exc:
        svc.require_script_access("d1", "u1")
    assert exc.value.code == "forbidden"
    monkeypatch.setattr(svc, "get_script_role", lambda *a, **k: "viewer")
    assert svc.require_script_access("d1", "u1") is None
