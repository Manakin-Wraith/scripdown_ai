"""Revision import against the real column layout.

The older revision tests use a fake client that accepts any column, which let
the code write columns (`full_text`, `content_hash`) that don't exist. This
fake rejects them the way PostgREST does (PGRST204).
"""
import os, sys
sys.path.insert(0, os.path.join(os.path.dirname(__file__), ".."))

import services.revision_service as rs
from services.screenplay_parser import ParsedScene
from tests.test_revision_service import FakeClient, FakeTable

# Live production columns (read from PostgREST 2026-11-30) + migration 063.
COLUMNS = {
    "scenes": """id script_id scene_number scene_order int_ext setting time_of_day scene_text
        description text_start text_end page_start page_end characters props wardrobe makeup_hair
        special_fx vehicles analysis_status is_manual created_at updated_at is_omitted omitted_at
        original_scene_number locked_scene_number revision_number parent_scene_id
        merged_into_scene_id page_length_eighths location_parent location_specific
        location_hierarchy location_canonical shot_type speakers transitions parse_method""".split(),
    "script_versions": """id script_id version_number version_label revision_color content
        content_hash page_count is_locked is_shooting_script locked_at locked_by created_by
        created_at updated_at imported_at notes pdf_path""".split(),
    "scene_history": "id scene_id version_id change_type previous_data changed_at changed_by".split(),
}


class StrictTable(FakeTable):
    def execute(self):
        if self._op in ("insert", "update"):
            payloads = self._payload if isinstance(self._payload, list) else [self._payload]
            for p in payloads:
                unknown = set(p) - set(COLUMNS[self.name])
                assert not unknown, f"{self.name} has no column(s) {sorted(unknown)}"
                if self._op == "insert" and self.name == "scenes":
                    assert p.get("scene_order") is not None, "scenes.scene_order is NOT NULL"
        return super().execute()


class StrictClient(FakeClient):
    def table(self, name):
        return StrictTable(self.store, name)


def _parsed(order, heading, body, number=None):
    return ParsedScene(
        scene_number_original=number or str(order), scene_order=order, int_ext="INT",
        setting=heading, time_of_day="NIGHT", page_start=order, page_end=order,
        text_start=0, text_end=0, content_hash="x",
        scene_text=f"INT. {heading} - NIGHT\n\n{body}", parse_method="grammar",
    )


def _stored(order, heading, body, **extra):
    """A scene row as the upload writes it; `setting` may since have been
    rewritten by AI analysis."""
    return {
        "id": f"sc{order}", "script_id": "s1", "scene_number": str(order),
        "scene_order": order, "int_ext": "INT", "setting": f"INT. {heading} - NIGHT",
        "time_of_day": "NIGHT", "scene_text": f"INT. {heading} - NIGHT\n\n{body}",
        "analysis_status": "complete", "revision_number": 0, **extra,
    }


KITCHEN = "Anna chops onions while the radio plays an old song about the sea."
HALL = "Ben drags a heavy trunk across the floorboards and curses quietly."
ATTIC = "Cara finds a bundle of letters tied with red string under the eaves."
CELLAR = "A generator coughs into life and every bulb in the house flickers."


def _revise(monkeypatch, old, parsed):
    monkeypatch.setattr(rs, "parse_screenplay", lambda *a, **k: (parsed, {"parse_method": "grammar"}))
    new = rs.extract_scenes_from_pdf("revision.pdf")
    return new, rs.diff_script_versions(old, new)


def _types(diffs):
    return sorted(d.change_type.value for d in diffs)


def test_same_script_again_is_all_unchanged_even_after_analysis_rewrote_settings(monkeypatch):
    old = [_stored(1, "KITCHEN", KITCHEN), _stored(2, "HALL", HALL)]
    _, diffs = _revise(monkeypatch, old, [_parsed(1, "KITCHEN", KITCHEN), _parsed(2, "HALL", HALL)])
    assert _types(diffs) == ["unchanged", "unchanged"]


def test_inserted_scene_does_not_shift_breakdowns_onto_wrong_rows(monkeypatch):
    old = [_stored(1, "KITCHEN", KITCHEN), _stored(2, "HALL", HALL), _stored(3, "ATTIC", ATTIC)]
    _, diffs = _revise(monkeypatch, old, [
        _parsed(1, "KITCHEN", KITCHEN), _parsed(2, "CELLAR", CELLAR),
        _parsed(3, "HALL", HALL), _parsed(4, "ATTIC", ATTIC),
    ])
    assert _types(diffs) == ["added", "unchanged", "unchanged", "unchanged"]
    matched = {d.old_scene["id"]: d.new_scene["scene_number"] for d in diffs if d.old_scene}
    assert matched == {"sc1": "1", "sc2": "3", "sc3": "4"}


def test_two_new_scenes_never_claim_the_same_old_scene(monkeypatch):
    old = [_stored(1, "KITCHEN", KITCHEN)]
    _, diffs = _revise(monkeypatch, old, [
        _parsed(1, "KITCHEN", KITCHEN), _parsed(2, "KITCHEN", CELLAR),
    ])
    assert _types(diffs) == ["added", "unchanged"]


def test_apply_writes_only_real_columns_and_renumbers(monkeypatch):
    client = StrictClient()
    client.store["scenes"] = [
        _stored(1, "KITCHEN", KITCHEN), _stored(2, "HALL", HALL), _stored(3, "ATTIC", ATTIC),
    ]
    new, diffs = _revise(monkeypatch, [dict(s) for s in client.store["scenes"]], [
        _parsed(1, "CELLAR", CELLAR), _parsed(2, "KITCHEN", KITCHEN),
        _parsed(3, "HALL", HALL + " Then Ben stops and listens."),
    ])
    version = rs.create_version_record(client, "s1", "blue", notes="draft 2")
    stats = rs.apply_revision_changes(client, "s1", version["id"], diffs, new)

    assert (stats["added"], stats["modified"], stats["removed"], stats["unchanged"]) == (1, 1, 1, 1)
    rows = {s["id"]: s for s in client.store["scenes"]}
    assert (rows["sc1"]["scene_number"], rows["sc1"]["scene_order"]) == ("2", 2)
    assert rows["sc1"]["analysis_status"] == "complete"  # breakdown kept
    assert rows["sc2"]["scene_text"].endswith("listens.")
    assert rows["sc2"]["analysis_status"] == "pending"
    assert rows["sc3"]["is_omitted"] is True
    added = [s for s in client.store["scenes"] if s["id"] not in ("sc1", "sc2", "sc3")][0]
    assert added["scene_order"] == 1 and added["scene_text"].startswith("INT. CELLAR")
    assert added["page_length_eighths"] >= 1


def test_locked_scene_keeps_its_number(monkeypatch):
    client = StrictClient()
    client.store["scenes"] = [_stored(1, "KITCHEN", KITCHEN, locked_scene_number="1")]
    new, diffs = _revise(monkeypatch, [dict(s) for s in client.store["scenes"]], [
        _parsed(1, "CELLAR", CELLAR), _parsed(2, "KITCHEN", KITCHEN),
    ])
    rs.apply_revision_changes(client, "s1", "v1", diffs, new)
    assert client.store["scenes"][0]["scene_number"] == "1"


def test_omitted_scene_stays_quiet_when_absent_and_is_restored_when_back(monkeypatch):
    old = [_stored(1, "KITCHEN", KITCHEN), _stored(2, "HALL", HALL, is_omitted=True)]
    _, diffs = _revise(monkeypatch, old, [_parsed(1, "KITCHEN", KITCHEN)])
    assert _types(diffs) == ["unchanged"]
    _, diffs = _revise(monkeypatch, old, [_parsed(1, "KITCHEN", KITCHEN), _parsed(2, "HALL", HALL)])
    assert _types(diffs) == ["modified", "unchanged"]


def test_revision_with_no_detected_scenes_is_refused(monkeypatch):
    monkeypatch.setattr(rs, "parse_screenplay", lambda *a, **k: ([], {}))
    try:
        rs.extract_scenes_from_pdf("revision.pdf")
    except ValueError as e:
        assert "No scenes" in str(e)
    else:
        raise AssertionError("an unparseable revision must not omit every scene")
