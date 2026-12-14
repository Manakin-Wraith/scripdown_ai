"""Scheduled reports print a scene's location and set, as the schedule does."""
import os, sys
sys.path.insert(0, os.path.join(os.path.dirname(__file__), ".."))

import pytest

from services.report_service import ReportService


def _data(setting, location_canonical='SCHOOL'):
    scene = {'scene_number': '1', 'int_ext': 'INT', 'time_of_day': 'DAY',
             'setting': setting, 'location_canonical': location_canonical,
             'characters': [], 'page_length_eighths': 4}
    return {'days': [{'day_number': 1, 'shoot_date': '2026-12-14', 'scenes': [scene],
                      'total_eighths': 4, 'cast': [], 'locations': ['SCHOOL']}]}


def _printed(report, data):
    svc = ReportService.__new__(ReportService)
    if report.startswith('csv_'):
        headers, rows = getattr(svc, '_' + report)(data)
        return rows[0][headers.index('Setting')]
    return getattr(svc, '_render_' + report)(data)


REPORTS = ['one_liner', 'shooting_schedule', 'csv_one_liner', 'csv_shooting_schedule']


@pytest.mark.parametrize('report', REPORTS)
def test_scheduled_report_keeps_the_set(report):
    assert 'SCHOOL - CLASSROOM' in _printed(report, _data('SCHOOL - CLASSROOM'))


@pytest.mark.parametrize('report', REPORTS)
@pytest.mark.parametrize('setting', ['', None])
def test_scheduled_report_falls_back_to_the_location(report, setting):
    out = _printed(report, _data(setting))
    assert 'SCHOOL' in out and 'None' not in out
