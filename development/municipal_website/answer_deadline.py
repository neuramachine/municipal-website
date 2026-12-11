"""Share one deadline across an answer request's retrieval and model calls."""
from contextlib import contextmanager
from contextvars import ContextVar
from time import monotonic

# Leave the browser a second to receive and display the timeout response.
ANSWER_SECONDS = 14
_deadline = ContextVar('answer_deadline', default=None)


@contextmanager
def budget():
    token = _deadline.set(monotonic() + ANSWER_SECONDS)
    try:
        yield
    finally:
        _deadline.reset(token)


def remaining(cap=None):
    end = _deadline.get()
    if end is None:
        return cap
    left = end - monotonic()
    if left <= 0:
        raise TimeoutError('Municipal answer deadline elapsed')
    return left if cap is None else min(left, cap)


@contextmanager
def locked(lock):
    timeout = remaining()
    acquired = lock.acquire() if timeout is None else lock.acquire(timeout=timeout)
    if not acquired:
        raise TimeoutError('Municipal answer deadline elapsed while waiting for retrieval')
    try:
        yield
    finally:
        lock.release()
