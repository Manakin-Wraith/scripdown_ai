"""Access control for report and timeline segment endpoints.

These blueprints use the Supabase service-role client (RLS bypassed), so this
is the app-layer authorization. Roles come from middleware.authorization so
production members are treated the same as everywhere else.
"""

from middleware.authorization import get_script_role, ROLE_RANK, SCRIPT_NOT_FOUND


def script_access(client, script_id, user_id, min_role='viewer'):
    """Return 'ok' | 'forbidden' | 'not_found' for (script_id, user_id).

    'ok' if the user's effective role on the script (owner, direct member or
    production member) is at least `min_role`.
    """
    role = get_script_role(script_id, user_id, client=client)
    if role is SCRIPT_NOT_FOUND:
        return 'not_found'
    if role is None or ROLE_RANK.get(role, 0) < ROLE_RANK[min_role]:
        return 'forbidden'
    return 'ok'


def report_script_id(client, report_id):
    """Return the report's script_id, or None if the report does not exist."""
    res = client.table('reports').select('script_id').eq('id', report_id).limit(1).execute()
    return res.data[0]['script_id'] if res.data else None
