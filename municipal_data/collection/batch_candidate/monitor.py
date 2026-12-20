"""Provider progress for the isolated worker. No model dispatch here."""
import json
import re
import time

import ledger as L
from . import store as S

POLL_SECONDS = 30
DEFAULT_MINUTES = 15


def log(db, kind, detail):
    S.event(db, kind, detail)
    if isinstance(detail, dict) and 'idle_s' in detail:
        line = ('{batch} · {status} · {completed}/{total} completed · {failed} failed · '
                '{idle_s}s idle · {timeout_s}s warning').format(**detail)
        if detail['errors']:
            line += ' · ' + L.encode(detail['errors'])
    else:
        line = L.encode(detail)
    print(time.strftime('%Y-%m-%d %H:%M:%S'), kind, line, flush=True)


def identifier(value):
    # Keep the raw receipt in SQLite. Never echo document text or provider payloads.
    return value if isinstance(value, str) and re.fullmatch(r'[A-Za-z0-9_.-]{1,160}', value) else None


def problem(line):
    response = line.get('response') or {}
    body = response.get('body') or {}
    error = line.get('error') or body.get('error') or {}
    status = response.get('status_code')
    if status == 200 and not error:
        return None
    code = identifier(error.get('code')) if isinstance(error, dict) else None
    return dict(http=status if type(status) is int else None, code=code,
                request_id=identifier(response.get('request_id')))


def server_errors(db):
    # Include previous trials, where a failed line was stored with a generic message.
    for row in db.execute("""SELECT doc,section,stage,response,0 AS previous FROM requests
                             WHERE state='error' AND response IS NOT NULL
                             UNION ALL SELECT r.doc,r.section,r.stage,t.response,1
                             FROM retries t JOIN requests r ON r.id=t.id WHERE t.response IS NOT NULL"""):
        try:
            error = problem(json.loads(row['response']))
        except (AttributeError, ValueError, TypeError):
            continue
        if error:
            yield dict(doc=row['doc'], section=row['section'], stage=row['stage'],
                       previous_attempt=bool(row['previous']), **error)


def observe(db, api, row, result):
    """Called only after verifying the remote batch, input file and local job ID."""
    now = int(time.time())
    state = json.loads(row['detail'] or '{}')
    seconds = state.get('timeout_s', DEFAULT_MINUTES * 60)
    status = result['status']
    counts = result.get('request_counts') or {}
    total, done, failed = (counts.get(k) for k in ('total', 'completed', 'failed'))
    valid = (all(type(n) is int and n >= 0 for n in (total, done, failed))
             and done + failed <= total and total > 0)
    # Changes to unrelated provider fields and stale counts cannot reset the timer.
    finished = done + failed if valid else 0
    if status != state.get('status') or finished > state.get('high_water', 0):
        state['progress_at'] = now
    idle = max(0, now - state['progress_at'])
    state.update(status=status, checked_at=now, idle_s=idle, timeout_s=seconds,
                 high_water=max(finished, state.get('high_water', 0)),
                 completed=done, failed=failed, total=total)
    errors = result.get('errors') or {}
    state['errors'] = [identifier(e.get('code')) for e in errors.get('data') or []
                       if isinstance(e, dict)] if isinstance(errors, dict) else []
    stalled = status in ('validating', 'in_progress', 'finalizing') and idle >= seconds
    kind = 'batch progress'
    if status == 'cancelling' and idle >= 600:
        kind = 'cancellation overdue'
    elif stalled or idle >= min(300, seconds // 2):
        kind = 'no batch progress'
    with db:
        db.execute('UPDATE jobs SET detail=? WHERE id=?', (L.encode(state), row['id']))
        log(db, kind, dict(batch=row['remote'], **state))
