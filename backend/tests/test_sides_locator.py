"""Locating scenes in a script PDF by their printed scene number + heading.

PDFs come from sides_support.build_script_pdf, which mimics a real screenplay
PDF as seen through get_text("blocks").
"""
import os
import sys

sys.path.insert(0, os.path.join(os.path.dirname(__file__), ".."))

import pytest

from services.sides_locator import normalize_scene_number, scan_pdf, strike_ranges
from sides_support import build_script_pdf as _build_pdf


def test_scene_is_located_on_its_heading_page():
    pdf = _build_pdf([
        [("text", "VIDEO VILLAGE title page")],
        [("heading", "1", "EXT. HOUSE - DAY"), ("text", "action")],
        [("page_no", "2."), ("text", "more action"), ("heading", "2", "INT. HOUSE - NIGHT"), ("text", "x")],
    ])
    result = scan_pdf(pdf)
    assert result["page_count"] == 3
    assert result["ranges"]["1"] == (2, 3)
    assert result["ranges"]["2"] == (3, 3)


def test_scene_ends_on_previous_page_when_next_heading_starts_its_page():
    pdf = _build_pdf([
        [("heading", "1", "EXT. HOUSE - DAY"), ("text", "action")],
        [("page_no", "1."), ("text", "continues")],
        [("page_no", "2."), ("heading", "2", "INT. HOUSE - NIGHT"), ("text", "x")],
    ])
    ranges = scan_pdf(pdf)["ranges"]
    assert ranges["1"] == (1, 2)
    assert ranges["2"] == (3, 3)


def test_two_scenes_on_one_page_share_it():
    pdf = _build_pdf([
        [("heading", "1", "EXT. HOUSE - DAY"), ("text", "a"),
         ("heading", "2", "INT. HOUSE - NIGHT"), ("text", "b")],
    ])
    ranges = scan_pdf(pdf)["ranges"]
    assert ranges["1"] == (1, 1)
    assert ranges["2"] == (1, 1)


def test_last_scene_runs_to_the_last_page():
    pdf = _build_pdf([
        [("heading", "1", "EXT. HOUSE - DAY"), ("text", "a")],
        [("page_no", "1."), ("text", "b")],
        [("page_no", "2."), ("text", "c")],
    ])
    assert scan_pdf(pdf)["ranges"]["1"] == (1, 3)


def test_lettered_scene_numbers_are_found():
    pdf = _build_pdf([
        [("heading", "12", "INT. HOUSE - DAY"), ("text", "a"),
         ("heading", "12A", "INT. HOUSE - LATER"), ("text", "b")],
    ])
    ranges = scan_pdf(pdf)["ranges"]
    assert set(ranges) == {"12", "12A"}


def test_duplicate_printed_number_keeps_the_first_occurrence():
    pdf = _build_pdf([
        [("heading", "5", "INT. HOUSE - DAY"), ("text", "a")],
        [("page_no", "1."), ("heading", "5", "INT. HOUSE - DAY AGAIN"), ("text", "b")],
    ])
    assert scan_pdf(pdf)["ranges"]["5"][0] == 1


def test_pdf_without_numbered_headings_gives_no_ranges():
    pdf = _build_pdf([[("text", "just prose, no scene numbers")],
                      [("page_no", "1."), ("text", "INT. HOUSE - NIGHT with no number")]])
    result = scan_pdf(pdf)
    assert result["ranges"] == {}
    assert result["page_count"] == 2


def test_corrupt_pdf_raises_value_error():
    with pytest.raises(ValueError):
        scan_pdf(b"not a pdf")


@pytest.mark.parametrize("raw,expected", [
    ("13", "13"), (" 13 ", "13"), ("12a", "12A"), ("13.", "13"), (13, "13"), (None, ""),
])
def test_normalize_scene_number(raw, expected):
    assert normalize_scene_number(raw) == expected


# ---- scene regions on a page, and which of them to strike out ----

def _owners(result, page):
    return [owner for owner, _y0, _y1 in result["regions"][page]]


def test_regions_split_a_shared_page_by_scene_and_carry_text_from_the_previous_page():
    pdf = _build_pdf([
        [("heading", "1", "EXT. HOUSE - DAY"), ("text", "a")],
        [("page_no", "1."), ("text", "continues scene 1"),
         ("heading", "2", "INT. HOUSE - NIGHT"), ("text", "b"),
         ("heading", "3", "INT. HOUSE - LATER"), ("text", "c")],
        [("page_no", "2."), ("text", "continues scene 3")],
    ])
    result = scan_pdf(pdf)
    assert _owners(result, 1) == ["1"]
    assert _owners(result, 2) == ["1", "2", "3"]   # text above heading 2 belongs to scene 1
    assert _owners(result, 3) == ["3"]
    regions = result["regions"][2]
    # regions are contiguous top to bottom, in page coordinates
    assert regions[0][1] < regions[0][2] <= regions[1][1] < regions[1][2] <= regions[2][1]


def test_region_before_the_first_heading_has_no_owner():
    pdf = _build_pdf([[("text", "title page")], [("heading", "1", "EXT. HOUSE - DAY"), ("text", "a")]])
    result = scan_pdf(pdf)
    assert _owners(result, 1) == [None]


def test_page_with_no_content_has_no_regions():
    pdf = _build_pdf([[("heading", "1", "EXT. HOUSE - DAY")], [("page_no", "1.")]])
    assert scan_pdf(pdf)["regions"].get(2, []) == []


def test_strike_ranges_cover_only_other_scenes_on_the_chosen_pages():
    pdf = _build_pdf([
        [("heading", "1", "EXT. HOUSE - DAY"), ("text", "a"),
         ("heading", "2", "INT. HOUSE - NIGHT"), ("text", "b"),
         ("heading", "3", "INT. HOUSE - LATER"), ("text", "c")],
        [("page_no", "1."), ("text", "continues scene 3")],
    ])
    result = scan_pdf(pdf)
    strikes = strike_ranges(result["regions"], pages=[1, 2], relevant={"2"})
    assert len(strikes[1]) == 2          # scenes 1 and 3 struck, scene 2 kept
    assert strikes[2] == [result["regions"][2][0][1:]]   # scene 3's carried-over text
    assert strike_ranges(result["regions"], pages=[1], relevant={"1", "2", "3"}) == {}


def test_strike_ranges_never_strike_text_without_an_owner_or_unlisted_pages():
    pdf = _build_pdf([[("text", "title page")], [("heading", "1", "EXT. HOUSE - DAY"), ("text", "a")]])
    result = scan_pdf(pdf)
    assert strike_ranges(result["regions"], pages=[1, 2], relevant={"1"}) == {}
    assert strike_ranges(result["regions"], pages=[1], relevant=set()) == {}
