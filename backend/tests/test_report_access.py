"""Owner-or-member access checks for report endpoints."""
import os, sys
sys.path.insert(0, os.path.join(os.path.dirname(__file__), ".."))

from utils.report_access import script_access, report_script_id


class _FakeResp:
    def __init__(self, data): self.data = data


class _FakeQ:
    def __init__(self, rows): self._rows = rows
    def select(self, *a, **k): return self
    def eq(self, *a, **k): return self
    def limit(self, *a, **k): return self
    def execute(self): return _FakeResp(self._rows)


class _FakeClient:
    def __init__(self, scripts=None, members=None, reports=None, production=None):
        self._t = {
            'scripts': scripts or [],
            'script_members': members or [],
            'reports': reports or [],
            'production_members': production or [],
        }
    def table(self, name): return _FakeQ(self._t.get(name, []))


def test_owner_is_ok():
    c = _FakeClient(scripts=[{'user_id': 'u1'}])
    assert script_access(c, 's1', 'u1') == 'ok'


def test_member_is_ok():
    c = _FakeClient(scripts=[{'user_id': 'owner'}], members=[{'role': 'member'}])
    assert script_access(c, 's1', 'u2') == 'ok'


def test_stranger_is_forbidden():
    c = _FakeClient(scripts=[{'user_id': 'owner'}], members=[])
    assert script_access(c, 's1', 'u2') == 'forbidden'


def test_missing_script_is_not_found():
    c = _FakeClient(scripts=[])
    assert script_access(c, 's1', 'u1') == 'not_found'


def test_report_script_id_found():
    c = _FakeClient(reports=[{'script_id': 's9'}])
    assert report_script_id(c, 'r1') == 's9'


def test_report_script_id_missing():
    c = _FakeClient(reports=[])
    assert report_script_id(c, 'r1') is None


def _production(access, role='crew', **kw):
    return _FakeClient(scripts=[{'user_id': 'owner', 'production_id': 'p1'}],
                       production=[{'role': role, 'script_access': access}], **kw)


def test_production_member_with_edit_may_view_and_edit():
    for role in ('crew', 'admin'):
        c = _production('edit', role)
        assert script_access(c, 's1', 'u2') == 'ok'
        assert script_access(c, 's1', 'u2', 'member') == 'ok'


def test_production_member_with_view_may_only_view():
    c = _production('view')
    assert script_access(c, 's1', 'u2') == 'ok'
    assert script_access(c, 's1', 'u2', 'member') == 'forbidden'


def test_production_member_without_script_access_is_forbidden():
    assert script_access(_production('none'), 's1', 'u2') == 'forbidden'


def test_no_user_is_forbidden():
    assert script_access(_production('edit'), 's1', None) == 'forbidden'
