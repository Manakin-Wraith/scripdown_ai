"""Tests for sides_service: source resolution, PDF cutting, download."""
import os
import sys

import fitz
import pytest

sys.path.insert(0, os.path.join(os.path.dirname(__file__), ".."))

from services.sides_service import SidesError, cut_sides, download_source, resolve_source
from sides_support import MockSupabase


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
