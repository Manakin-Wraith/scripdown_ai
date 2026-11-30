"""Omitted scenes stay out of reports unless explicitly asked for."""
import os, sys
sys.path.insert(0, os.path.join(os.path.dirname(__file__), ".."))
from unittest.mock import MagicMock

import pytest

from services.report_service import ReportService

SCENES = [
    {'id': 'new', 'scene_number': '1', 'setting': 'HOUSE', 'characters': ['ANA'],
     'int_ext': 'INT', 'page_length_eighths': 4, 'is_omitted': False},
    {'id': 'old', 'scene_number': '1', 'setting': 'BARN', 'characters': ['GHOST'],
     'int_ext': 'EXT', 'page_length_eighths': 8, 'is_omitted': True},
]


def _service():
    svc = ReportService.__new__(ReportService)
    svc.db = MagicMock()
    svc.db.get_script.return_value = {'title': 'T'}
    svc.db.get_scenes.return_value = SCENES
    return svc


@pytest.mark.parametrize("filters", [None, {}, {'characters': ['ANA', 'GHOST']}])
def test_report_leaves_out_omitted_scenes(filters):
    data = _service().aggregate_scene_data('s1', filters=filters)
    assert data['summary']['total_scenes'] == 1
    assert 'GHOST' not in data['characters']
    assert 'BARN' not in data['locations']


def test_omitted_scenes_can_still_be_requested():
    data = _service().aggregate_scene_data('s1', filters={'exclude_omitted': False})
    assert data['summary']['total_scenes'] == 2


def test_filter_choices_ignore_omitted_scenes():
    options = _service().get_filter_options('s1')
    assert options['characters'] == ['ANA']
    assert options['locations'] == ['HOUSE']
    assert options['scene_numbers'] == ['1']
    assert options['total_scenes'] == 1


def test_preview_total_counts_only_live_scenes():
    svc = _service()
    svc._render_report_html = lambda report: '<html></html>'
    out = svc.render_preview_html('s1', 'scene_breakdown')
    assert (out['match_count'], out['total_count']) == (1, 1)
