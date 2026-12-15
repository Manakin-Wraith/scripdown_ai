"""Regression guard: no API route is reachable without login unless it is
on an explicit allowlist (docs/rebuild/00-database-access.md).

Walks every registered route's decorator chain (no requests are made) and
fails if one lacks @require_auth and is not listed in PUBLIC_BY_DESIGN.
Adding a public route must be a deliberate, reviewed edit to this list.
"""
import os
import sys

sys.path.insert(0, os.path.join(os.path.dirname(__file__), ".."))

os.environ.setdefault('SUPABASE_URL', 'http://localhost')
os.environ.setdefault('SUPABASE_ANON_KEY', 'test')
os.environ.setdefault('SUPABASE_SERVICE_KEY', 'test')
os.environ.setdefault('RESEND_API_KEY', 'test')

import pytest

# endpoint -> why it is public
PUBLIC_BY_DESIGN = {
    'health_check': 'uptime probe',
    'payfast.payfast_notify': 'PayFast server-to-server ITN (validated by signature/IP)',
    'campaign_webhooks.resend_webhook': 'Resend webhook (svix signature, fails closed)',
    'campaign_webhooks.test_webhook': 'webhook reachability probe, returns a static body',
    'invite.get_invite_by_token': 'invite landing page for logged-out users (unguessable token)',
    'production.get_production_invite': 'invite landing page for logged-out users (unguessable token)',
    'reports.get_shared_report': 'share-link report (unguessable token)',
    'reports.download_shared_csv': 'share-link report (unguessable token)',
    'reports.download_shared_pdf': 'share-link report (unguessable token)',
    'reports.get_shared_printable': 'share-link report (unguessable token)',
    'beta.track_referral': 'landing-page referral form; only logs, touches no data',
    # optional_auth routes that do their own per-script check
    'supabase.get_scripts': 'returns only the caller\'s scripts (plus ownerless legacy ones); empty list when anonymous',
    'supabase.get_location_aliases': 'checks _user_can_access_script',
    'supabase.get_location_health': 'checks _user_can_access_script',
    'supabase.get_location_suggestions': 'checks _user_can_access_script',
    'supabase.get_location_health_counts': 'empty when anonymous',
}

# routes that must additionally be superuser-only
SUPERUSER_ONLY = {
    'auth.send_feature_announcement',
    'beta.send_launch_email',
    'beta.send_bulk_launch_emails',
    'email_analytics.get_metrics',
    'email_analytics.get_recent',
    'email_analytics.check_sent',
    'email_analytics.get_summary',
    'invite.test_email',
    'invite.email_status',
}


def _chain(fn):
    names = []
    while fn is not None:
        # co_qualname, not __qualname__: functools.wraps copies the latter.
        names.append(fn.__code__.co_qualname)
        fn = getattr(fn, '__wrapped__', None)
    return names


@pytest.fixture(scope='module')
def flask_app():
    import app as app_module
    return app_module.app


def test_every_route_requires_login_unless_allowlisted(flask_app):
    open_routes = []
    for rule in flask_app.url_map.iter_rules():
        if rule.endpoint == 'static' or rule.endpoint in PUBLIC_BY_DESIGN:
            continue
        chain = _chain(flask_app.view_functions[rule.endpoint])
        if not any(n.startswith('require_auth.') for n in chain):
            open_routes.append(f"{rule.rule} ({rule.endpoint})")
    assert not open_routes, (
        "Routes reachable without login and not in PUBLIC_BY_DESIGN:\n  "
        + "\n  ".join(sorted(open_routes))
    )


def test_allowlist_has_no_stale_entries(flask_app):
    endpoints = {r.endpoint for r in flask_app.url_map.iter_rules()}
    stale = sorted(set(PUBLIC_BY_DESIGN) - endpoints)
    assert not stale, f"Allowlist names routes that no longer exist: {stale}"


def test_email_and_analytics_routes_are_superuser_only(flask_app):
    missing = []
    for endpoint in sorted(SUPERUSER_ONLY):
        chain = _chain(flask_app.view_functions[endpoint])
        if not any(n.startswith('require_superuser.') for n in chain):
            missing.append(endpoint)
    assert not missing, f"Not superuser-gated: {missing}"


def test_resend_webhook_fails_closed_without_secret(flask_app, monkeypatch):
    monkeypatch.delenv('RESEND_WEBHOOK_SECRET', raising=False)
    monkeypatch.setenv('RESEND_WEBHOOK_SKIP_VERIFY', 'true')  # old bypass flag must do nothing
    resp = flask_app.test_client().post(
        '/api/campaigns/webhooks/resend', json={'type': 'email.sent', 'data': {}})
    assert resp.status_code == 503


def test_resend_webhook_rejects_bad_signature(flask_app, monkeypatch):
    monkeypatch.setenv('RESEND_WEBHOOK_SECRET', 'whsec_dGVzdA==')
    resp = flask_app.test_client().post(
        '/api/campaigns/webhooks/resend', json={'type': 'email.sent', 'data': {}},
        headers={'svix-id': 'msg_1', 'svix-timestamp': '1', 'svix-signature': 'v1,bad'})
    assert resp.status_code == 401


def test_server_client_never_uses_anon_key():
    from db import supabase_client
    assert supabase_client.get_supabase_client is not None
    # get_supabase_client must resolve to the admin client factory
    import inspect
    assert 'get_supabase_admin()' in inspect.getsource(supabase_client.get_supabase_client)


def test_anonymous_script_list_is_empty_and_touches_no_data(flask_app, monkeypatch):
    from routes import supabase_routes

    class Boom:
        def table(self, *_a, **_k):
            raise AssertionError("anonymous /api/scripts must not query the database")

    monkeypatch.setattr(supabase_routes, 'supabase', Boom())
    import middleware.auth as auth_mw
    monkeypatch.setattr(auth_mw, 'DEV_MODE', False)  # local .env may enable the dev bypass
    resp = flask_app.test_client().get('/api/scripts')
    assert resp.status_code == 200
    assert resp.get_json() == {'scripts': []}
