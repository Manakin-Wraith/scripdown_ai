"""One `scenes` row from a parsed scene — shared by upload and revision import
so both write the same columns and the same text."""
from services.location_resolver import canonicalize_setting, derive_base_place
from utils.scene_calculations import calculate_eighths_from_content, calculate_eighths_from_pages


def build_scene_record(ps, full_text: str = '') -> dict:
    """`ps` is a ParsedScene. The caller adds `script_id`."""
    # Use scene text from parser (correct text source) with fallback
    scene_text = ps.scene_text or (full_text[ps.text_start:ps.text_end] if ps.text_start >= 0 else '')

    # Prefer an authoritative length supplied by the parser (e.g. Final Draft's
    # own paginated length); otherwise estimate from content, then page range.
    if getattr(ps, 'length_eighths', None):
        page_length_eighths = ps.length_eighths
    elif scene_text and len(scene_text.strip()) > 50:
        page_length_eighths = calculate_eighths_from_content(scene_text)
    elif ps.page_start and ps.page_end:
        page_length_eighths = calculate_eighths_from_pages(ps.page_start, ps.page_end)
    else:
        page_length_eighths = 8

    # Normalize the setting at ingestion so casing/whitespace/quote variants
    # (villa / viLLA / VILLA) never diverge into duplicate locations.
    canon_setting = canonicalize_setting(ps.setting)

    return {
        'scene_number': ps.scene_number_original,
        'scene_order': ps.scene_order,
        'int_ext': ps.int_ext,
        'setting': canon_setting,
        'time_of_day': ps.time_of_day,
        'scene_text': scene_text[:5000],
        'text_start': ps.text_start,
        'text_end': ps.text_end,
        'page_start': ps.page_start,
        'page_end': ps.page_end,
        'page_length_eighths': page_length_eighths,
        'is_manual': False,
        'analysis_status': 'pending',
        # ScreenPy enrichments
        'location_parent': ps.location_hierarchy[0] if ps.location_hierarchy else None,
        'location_specific': ps.location_hierarchy[-1] if len(ps.location_hierarchy) > 1 else None,
        'location_hierarchy': ps.location_hierarchy,
        'location_canonical': derive_base_place(
            canon_setting, ps.int_ext, ps.time_of_day, ps.location_hierarchy
        ),
        'shot_type': ps.shot_type,
        'speakers': list(ps.speakers.keys()) if ps.speakers else [],
        'transitions': ps.transitions or [],
        'parse_method': ps.parse_method or 'grammar',
    }
