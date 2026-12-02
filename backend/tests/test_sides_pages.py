from services.sides_pages import (
    evaluate_staleness,
    revision_label,
    select_pages,
    stamp_text,
)


def sc(scene_id, number, start, end):
    return {"scene_id": scene_id, "scene_number": number, "page_start": start, "page_end": end}


def entry(scene_id, number, rev):
    return {"scene_id": scene_id, "scene_number": number, "revision_number": rev}


# ---- select_pages ----

def test_shared_page_included_once_in_first_scene_order():
    result = select_pages([sc("a", "14", 3, 4), sc("b", "15", 4, 5)], 10)
    assert result["pages"] == [3, 4, 5]
    assert result["scenes_by_page"] == {3: ["14"], 4: ["14", "15"], 5: ["15"]}
    assert result["unpaged"] == []
    assert result["dropped_pages"] == []


def test_pages_follow_day_order_not_page_order():
    result = select_pages([sc("a", "30", 9, 9), sc("b", "2", 2, 2)], 10)
    assert result["pages"] == [9, 2]


def test_null_page_end_means_single_page():
    result = select_pages([sc("a", "5", 7, None)], 10)
    assert result["pages"] == [7]


def test_page_end_before_start_means_single_page():
    result = select_pages([sc("a", "5", 7, 3)], 10)
    assert result["pages"] == [7]


def test_unpaged_scene_reported():
    result = select_pages([sc("a", "12", None, None), sc("b", "13", 2, 2)], 10)
    assert result["unpaged"] == ["12"]
    assert result["pages"] == [2]
    assert "12" not in [n for ns in result["scenes_by_page"].values() for n in ns]


def test_pages_beyond_page_count_dropped():
    result = select_pages([sc("a", "9", 9, 11)], 10)
    assert result["pages"] == [9, 10]
    assert result["dropped_pages"] == [11]


def test_corrupt_page_end_is_bounded_by_page_count():
    result = select_pages([sc("a", "9", 9, 10**12)], 10)
    assert result["pages"] == [9, 10]
    assert result["dropped_pages"] == list(range(11, 20))


# ---- stamp_text ----

def test_stamp_text_full():
    assert (
        stamp_text(3, "2026-12-14", ["14", "15"], "Blue rev")
        == "Day 3 · Mon 14 Dec · Sc 14, 15 · Blue rev"
    )


def test_stamp_text_without_date():
    assert stamp_text(3, None, ["14"], "Original") == "Day 3 · Sc 14 · Original"


def test_stamp_text_null_scene_number_shows_question_mark():
    assert stamp_text(1, None, ["14", None], "Original") == "Day 1 · Sc 14, ? · Original"


# ---- revision_label ----

def test_revision_label():
    assert revision_label(None, None) == "Original"
    assert revision_label("blue", 2) == "Blue rev"
    assert revision_label("", 3) == "Rev 3"


# ---- evaluate_staleness ----

def test_unchanged_scenes_not_stale():
    snap = [entry("a", "1", 0), entry("b", "2", 0)]
    result = evaluate_staleness(snap, list(snap), 1, 2)
    assert result["out_of_date"] is False
    assert result["newer_version"] is True
    assert result["changed_scenes"] == []


def test_revision_number_increase_is_changed():
    result = evaluate_staleness([entry("a", "1", 0)], [entry("a", "1", 1)], 1, 1)
    assert result["out_of_date"] is True
    assert result["changed_scenes"] == ["1"]
    assert result["newer_version"] is False


def test_added_scene():
    result = evaluate_staleness([entry("a", "1", 0)], [entry("a", "1", 0), entry("b", "2", 0)], 1, 1)
    assert result["out_of_date"] is True
    assert result["added_scenes"] == ["2"]


def test_removed_scene_including_deleted_from_script():
    snap = [entry("a", "1", 0), entry("b", None, 0)]
    result = evaluate_staleness(snap, [entry("a", "1", 0)], 1, 1)
    assert result["out_of_date"] is True
    assert result["removed_scenes"] == ["?"]
