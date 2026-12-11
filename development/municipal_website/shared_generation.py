"""Share identical generations within one website process. Search always runs afresh."""
from collections import OrderedDict
from concurrent.futures import Future
from threading import Lock
from time import monotonic


class SharedGeneration:
    def __init__(self, capacity=256, ttl=300):
        self.capacity = capacity
        self.ttl = ttl
        self.lock = Lock()
        self.pending = {}
        self.ready = OrderedDict()

    def run(self, key, generate, timeout):
        with self.lock:
            cached = self.ready.get(key)
            if cached and monotonic() < cached[0]:
                self.ready.move_to_end(key)
                return cached[1]
            pending = self.pending.get(key)
            owner = pending is None
            if owner:
                pending = self.pending[key] = Future()
        if not owner:
            return pending.result(timeout=timeout)
        try:
            value = generate()
        except BaseException as error:
            with self.lock:
                pending.set_exception(error)
                del self.pending[key]
            raise
        with self.lock:
            self.ready[key] = (monotonic() + self.ttl, value)
            self.ready.move_to_end(key)
            if len(self.ready) > self.capacity:
                self.ready.popitem(last=False)
            pending.set_result(value)
            del self.pending[key]
        return value
