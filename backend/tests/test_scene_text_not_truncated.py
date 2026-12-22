"""Scene text must be stored and sent to the AI in full (no 5,000-char cut)."""
from types import SimpleNamespace

from services.scene_records import build_scene_record


def _parsed_scene(text):
    return SimpleNamespace(
        scene_text=text, text_start=0, text_end=len(text),
        scene_number_original='1', scene_order=1, int_ext='INT', setting='HOUSE',
        time_of_day='DAY', page_start=1, page_end=3, location_hierarchy=[],
        shot_type=None, speakers={}, transitions=[], parse_method='grammar',
        length_eighths=None,
    )


def test_build_scene_record_keeps_full_text():
    text = 'INT. HOUSE - DAY\n' + ('She crosses the room.\n' * 1500)
    assert len(text) > 20000
    record = build_scene_record(_parsed_scene(text))
    assert record['scene_text'] == text


def test_no_scene_text_slice_in_ingest_or_prompt():
    import pathlib
    root = pathlib.Path(__file__).resolve().parent.parent
    for rel in ('services/scene_records.py', 'routes/supabase_routes.py'):
        src = (root / rel).read_text()
        assert 'scene_text[:5000]' not in src, rel
        assert 'scene_text[:8000]' not in src, rel
