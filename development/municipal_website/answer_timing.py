"""Opt-in per-request timings for the private load test."""

from contextlib import contextmanager
from contextvars import ContextVar
import json
import os
from time import perf_counter_ns
from uuid import uuid4

ENABLED = os.getenv('MUNICIPAL_ANSWER_TIMING') == '1'
_active = ContextVar('municipal_answer_timing', default=None)


@contextmanager
def request(log):
    trace = {'id': uuid4().hex, 'status': 'error', 'spans': []}
    started = perf_counter_ns()
    token = _active.set((started, trace['spans']))
    try:
        yield trace
    finally:
        _active.reset(token)
        trace['wall_ns'] = perf_counter_ns() - started
        log('answer timing %s', json.dumps(trace, separators=(',', ':')))


@contextmanager
def span(phase):
    active = _active.get()
    if active is None:
        yield None
        return
    request_start, spans = active
    started = perf_counter_ns()
    item = {'phase': phase, 'offset_ns': started - request_start}
    spans.append(item)
    try:
        yield item
    except Exception as error:
        item['error'] = type(error).__name__
        raise
    finally:
        item['wall_ns'] = perf_counter_ns() - started


def record_ollama(item, response):
    if item is not None:
        item['ollama_ns'] = {
            key: response[key] for key in ('total_duration', 'load_duration', 'prompt_eval_duration', 'eval_duration')
            if type(response.get(key)) is int and response[key] >= 0
        }
