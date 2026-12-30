"""Bounded retries for OpenAI HTTP requests. A request ID is not an idempotency key."""
from contextlib import contextmanager
from contextvars import ContextVar
from email.utils import parsedate_to_datetime
from http.client import HTTPException
import json
import logging
import random
import re
import time


BACKOFF = (1, 2)
MAX_WAIT = 30
UNAVAILABLE = (408, 500, 502, 503, 504, 520, 522, 524)
DENIALS = frozenset({
    'invalid_api_key', 'permission_denied', 'insufficient_permissions', 'insufficient_scope',
    'access_denied', 'account_deactivated', 'unsupported_country_region_territory',
    'model_not_found', 'invalid_token', 'token_expired', 'insufficient_quota',
    'billing_hard_limit_reached', 'credit_balance_exhausted', 'usage_limit_reached',
    'usage_limit_exceeded', 'organization_spend_limit_exceeded',
})
_guard = ContextVar('api_retry_guard', default=None)


class RetryBoundary(BaseException):
    """A caller stopped between attempts. Only the transport can attest the prior outcome."""
    retry = None


@contextmanager
def guard(check):
    """Keep the job's stop checks local to its worker, including nested model calls."""
    token = _guard.set(check)
    try:
        yield
    finally:
        _guard.reset(token)


def reconnect(params, thread, turn, seen):
    """Let the signed-in client reconnect on the same turn. Never start a replacement."""
    if (params.get('willRetry') is not True or not turn or params.get('turnId') != turn
            or params.get('threadId') != thread or seen >= 5):
        return False
    error = params.get('error') or {}
    info = error.get('codexErrorInfo')
    if not isinstance(info, dict) or len(info) != 1:
        return False
    code, details = next(iter(info.items()))
    if code not in ('responseStreamConnectionFailed', 'responseStreamDisconnected', 'httpConnectionFailed'):
        return False
    status = details.get('httpStatusCode') if isinstance(details, dict) else None
    diagnostic = (str(error.get('message', '')) + ' ' + str(error.get('additionalDetails', ''))).lower()
    return (status in (None, 403, 429, *UNAVAILABLE)
            and not any(reason in diagnostic for reason in DENIALS)
            and not any(reason in diagnostic for reason in ('access denied', 'permission', 'challenge',
                         'retry-after', 'retry_after'))
            and not re.search(r'x-should-retry\s*:\s*false', diagnostic))


def rejected(status, raw):
    """Only retry a write on an explicit refusal with no sign of accepted work."""
    if status not in (403, 429):
        return False
    if not isinstance(raw, (str, bytes)):
        return False
    try:
        data = json.loads(raw)
    except ValueError:
        # A proxy can return a bare error or an HTML Forbidden page.
        return not raw.lstrip().startswith((b'{', b'[') if isinstance(raw, bytes) else ('{', '['))
    if not isinstance(data, dict) or data.get('status') not in (None, status, str(status)):
        return False
    error = data.get('error', data)
    if isinstance(error, str):
        error = {'code': error}
    if not isinstance(error, dict):
        return False
    for part in (data, error):
        if any(k in part for k in ('id', 'usage', 'output', 'response_id')):
            return False
        if any(str(part.get(k)).lower() in DENIALS for k in ('code', 'type')):
            return False
    return True


def delay(attempt, header):
    seconds = BACKOFF[attempt] + random.random()
    if isinstance(header, str) and header.strip():
        try:
            header = header.strip()
            if header.isascii() and header.isdigit():
                if len(header) > 6:
                    return None
                seconds = max(seconds, int(header))
            else:
                seconds = max(seconds, parsedate_to_datetime(header).timestamp() - time.time())
        except (ValueError, TypeError, OverflowError, OSError):
            pass
    # Do not shorten the provider's requested wait to fit our retry window.
    return seconds if seconds <= MAX_WAIT else None


def request(connection, method, path, *, headers, timeout, body=None, limit=None,
            check=None, read_timeout=None, start_attempt=0):
    """Return the final HTTP status, request ID and bytes inside the caller's one reservation."""
    safe = method == 'GET' or path == '/v1/responses/input_tokens'
    if not 0 <= start_attempt <= len(BACKOFF):
        raise ValueError('Invalid retry position')
    for attempt in range(start_attempt, len(BACKOFF) + 1):
        if attempt > start_attempt:
            if check:
                check()
            if guard_check := _guard.get():
                try:
                    guard_check()
                except RetryBoundary as stop_retry:
                    # Reached only after an eligible response and its full backoff.
                    # POST transport failures and uncertain writes never get here.
                    if method == 'POST':
                        stop_retry.retry = (status, trace, attempt)
                    raise
        conn = connection('api.openai.com', timeout=timeout)
        phase, status, trace = 'connect', None, None
        stop = False
        try:
            if read_timeout:
                conn.connect()
            phase = 'upload'
            conn.request(method, path, headers=headers, body=body)
            phase = 'response_headers'
            if read_timeout:
                conn.sock.settimeout(read_timeout)
            response = conn.getresponse()
            status = response.status
            get = getattr(response, 'getheader', lambda name: None)
            trace = get('x-request-id')
            stop = (str(get('x-should-retry')).strip().lower() == 'false'
                    or get('cf-mitigated') == 'challenge' or status in (401, 402))
            phase = 'response_body'
            raw = response.read() if limit is None else response.read(limit if status == 200 else 65536)
            if stop or attempt == len(BACKOFF) or not (safe and status in UNAVAILABLE or rejected(status, raw)):
                return status, trace, raw
            wait = delay(attempt, get('retry-after'))
            if wait is None:
                return status, trace, raw
        except (OSError, HTTPException) as error:
            error.transport = (phase, status, trace)
            # A failed POST may already have been processed. Preserve the
            # existing unknown-submission and reconciliation paths.
            if stop or method != 'GET' or attempt == len(BACKOFF):
                raise
            wait = delay(attempt, None)
        finally:
            conn.close()
        logging.getLogger(__name__).warning('OpenAI %s, retry %d/%d in %.1fs',
            'HTTP %d' % status if status else 'connection interrupted', attempt + 1, len(BACKOFF), wait)
        time.sleep(wait)
