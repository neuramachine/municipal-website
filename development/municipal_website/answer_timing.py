"""Request-local measurements shared by operations and the private load test."""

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
        if log is not None:
            log('answer timing %s', json.dumps(trace, separators=(',', ':')))


def summary():
    """Fixed fields only. The gateway attaches these to the one terminal operation."""
    active = _active.get()
    if active is None:
        return '[]'
    result = []
    for item in active[1]:
        row = {k:item[k] for k in ('phase','error','http','model','input','output','request') if k in item}
        row['ms'] = round(item.get('wall_ns',0)/1_000_000)
        if len(result)<20:
            result.append(row)
        elif 'error' in row and not any('error' in r for r in result):
            result[-1] = row
    return json.dumps(result,separators=(',',':'))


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
        if type(getattr(error,'code',None)) is int:
            item['http'] = error.code
        raise
    finally:
        item['wall_ns'] = perf_counter_ns() - started


def record_ollama(item, response):
    if item is not None:
        if isinstance(response.get('model'),str):
            item['model'] = response['model'][:96]
        for key,field in (('prompt_eval_count','input'),('eval_count','output')):
            if type(response.get(key)) is int:
                item[field] = response[key]
        item['ollama_ns'] = {
            key: response[key] for key in ('total_duration', 'load_duration', 'prompt_eval_duration', 'eval_duration')
            if type(response.get(key)) is int and response[key] >= 0
        }
