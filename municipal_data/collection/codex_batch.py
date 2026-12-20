"""One short-lived App Server per classification slot. Never share reader transcripts."""
from contextlib import contextmanager, ExitStack
from contextvars import ContextVar
from threading import Lock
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
        self.key=self.server=self.register=None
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


def register(raw,base,host):
    """Only reuse parsing after the caller rechecks the publisher and bytes."""
    from document_links_2020 import extract
    batch=current.get()
    key=(L.sha(raw),base,host)
    if batch and batch.register and batch.register[0]==key:
        return batch.register[1]
    result=extract(raw,base,[host])
    if batch and len(raw)<=1_000_000:
        batch.register=key,result
    return result
