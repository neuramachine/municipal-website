"""One short-lived App Server per classification slot. Never share reader transcripts."""
from contextlib import contextmanager, ExitStack
from contextvars import ContextVar
from functools import lru_cache
from threading import Lock
from types import MappingProxyType
import time

import codex_plan
import ledger as L

current=ContextVar('municipal_codex_batch',default=None)
MAX_DOCUMENTS=4
MAX_TURNS=16
IDLE_SECONDS=45


class Batch:
    def __init__(self):
        self.lock=Lock()
        self.stack=ExitStack()
        self.reset()

    def reset(self):
        self.key=self.server=None
        self.documents=self.turns=self.last=0
        self.stack.close()

    def release(self,run=None,*,shutdown=False):
        # The scheduler polls from several workers. Only the active document
        # can release its own process while it is using the transport.
        if not self.lock.acquire(blocking=False):
            return
        try:
            if self.key and (shutdown or self.key[0]==run or time.monotonic()-self.last>=IDLE_SECONDS):
                self.reset()
        finally:
            self.lock.release()

    @contextmanager
    def document(self,job):
        key=(job['run'],job['city'],job['model'],job['effort'])
        with self.lock:
            if key!=self.key or time.monotonic()-self.last>=IDLE_SECONDS:
                self.reset()
            self.key=key
            self.documents+=1
            token=current.set(self)
            try:
                yield
            except BaseException:
                self.reset()
                raise
            finally:
                current.reset(token)
                self.last=time.monotonic()
                if self.documents>=MAX_DOCUMENTS or self.turns>=MAX_TURNS:
                    self.reset()

    def acquire(self):
        if self.turns>=MAX_TURNS:
            self.stack.close()
            self.server=None
            self.turns=0
        if self.server is None:
            self.server=self.stack.enter_context(codex_plan.session(L.running,review=True))
        self.turns+=1
        client,_=self.server
        client.deadline=time.monotonic()+20
        return self.server


@contextmanager
def session():
    batch=current.get()
    if batch is None:
        with codex_plan.session(L.running,review=True) as server:
            yield server
    else:
        yield batch.acquire()


def _parse_register(raw,base,host):
    from document_links_2020 import extract
    result=extract(raw,base,[host])
    result['items']=tuple(MappingProxyType(item) for item in result['items'])
    return MappingProxyType(result)


# The same public register may be checked once per page receipt, including
# during API approval with no signed-in batch. Keep one immutable parse only.
_last_register=lru_cache(maxsize=1)(_parse_register)


def register(raw,base,host):
    """Reuse only the parse. The caller still authenticates every source and pointer."""
    parse=_last_register if len(raw)<=4_000_000 else _parse_register
    return parse(raw,base,host)
