"""Read-only presentation of already authorized audit scopes.

Resolve only identity references whose meaning is known. Never join content,
and never resolve targets of denied events. Names are current directory names.
"""

PRINCIPAL_TARGETS = (
    'ACCOUNT_CREATED', 'ACCOUNT_ACCESS_CHANGED', 'ACCOUNT_PASSWORD_RESET',
    'ACCOUNT_SESSIONS_REVOKED', 'WORKSPACE_MEMBER_SET',
    'WORKSPACE_MEMBER_REMOVED', 'WORKSPACE_OWNERSHIP_TRANSFERRED',
    'PROFILE_UPDATED',
)


def list_events(db, *, workspace_id=None, limit=25, offset=0,
                result=None, action=None, q=None, since=None, until=None):
    if not 1 <= limit <= 100 or not 0 <= offset <= 2**63-1:
        raise ValueError('Paginação inválida.')
    if since is not None and until is not None and since >= until:
        raise ValueError('Período inválido.')
    scope = 'e.workspace_id IS NULL' if workspace_id is None else 'e.workspace_id=?'
    params = list(PRINCIPAL_TARGETS)
    if workspace_id is not None:
        params.append(workspace_id)
    source = '''FROM audit_events e
        LEFT JOIN users actor ON actor.principal_id=e.actor_id
        LEFT JOIN users target ON target.principal_id=e.target_id
          AND e.result='success' AND e.action IN (''' + ','.join('?' for _ in PRINCIPAL_TARGETS) + ') WHERE ' + scope
    if result is not None:
        source += ' AND e.result=?'
        params.append(result)
    if action:
        source += ' AND e.action=?'
        params.append(action)
    if q and q.strip():
        term = '%' + q.strip().replace('!', '!!').replace('%', '!%').replace('_', '!_') + '%'
        source += """ AND (actor.username LIKE ? ESCAPE '!' OR actor.display_name LIKE ? ESCAPE '!'
          OR target.username LIKE ? ESCAPE '!' OR target.display_name LIKE ? ESCAPE '!'
          OR e.action LIKE ? ESCAPE '!')"""
        params.extend([term]*5)
    if since is not None:
        source += ' AND e.occurred_at>=?'
        params.append(since)
    if until is not None:
        source += ' AND e.occurred_at<?'
        params.append(until)
    counts = {'success': 0, 'denied': 0}
    counts.update(dict(db.execute('SELECT e.result, count(*) ' + source + ' GROUP BY e.result', params)))
    total = sum(counts.values())
    cursor = db.execute('''SELECT e.id, e.occurred_at, e.actor_id,
        e.action, CASE WHEN e.result='success' THEN e.target_id END AS target_id, e.result, e.correlation_id,
        actor.username AS actor_username, actor.display_name AS actor_display_name,
        target.username AS target_username, target.display_name AS target_display_name
        ''' + source + ' ORDER BY e.occurred_at DESC, e.id LIMIT ? OFFSET ?', (*params, limit, offset))
    columns = [column[0] for column in cursor.description]
    return {'total': total, 'counts': counts, 'items': [dict(zip(columns, row)) for row in cursor]}
