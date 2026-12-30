"""Share one deadline across an answer request's retrieval and model calls."""
from collections import deque
from contextlib import contextmanager
from threading import Condition
from contextvars import ContextVar
from time import monotonic

# Leave the browser a second to receive and display the timeout response.
ANSWER_SECONDS = 14
_deadline = ContextVar('answer_deadline', default=None)


@contextmanager
def budget(started=None):
    # A nested answer call must inherit any time already spent in the queue.
    if _deadline.get() is not None:
        yield
        return
    token = _deadline.set((monotonic() if started is None else started) + ANSWER_SECONDS)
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


class AnswerQueue:
    """FIFO admission for a bounded number of resident requests per model host."""

    def __init__(self, capacity, waiting=2):
        self.capacity = capacity
        self.waiting = waiting
        self.active = 0
        self.pending = deque()
        self.condition = Condition()

    def acquire(self):
        # The request's existing deadline includes the wait. No worker or
        # question is left behind when a caller times out or the queue fills.
        with budget(), self.condition:
            if self.active + len(self.pending) >= self.capacity + self.waiting:
                return False
            ticket = object()
            self.pending.append(ticket)
            try:
                while self.pending[0] is not ticket or self.active >= self.capacity:
                    self.condition.wait(remaining())
                remaining()
                self.active += 1
                return True
            finally:
                self.pending.remove(ticket)
                self.condition.notify_all()

    def release(self):
        with self.condition:
            if not self.active:
                raise ValueError('Answer slot released twice')
            self.active -= 1
            self.condition.notify_all()
