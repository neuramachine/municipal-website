"""Read-only selection of checked passages from a live, authorized review.

The producer supplies authenticated units and uncertainty. Nothing in this
module grants access, promotes a reading or establishes document completeness.
"""
from collections import defaultdict

from document_investigation import checked_dependencies


def resolve(pages, requires, blocked, gaps, *, requested_pages=(), passages=()):
    """A passage request can fetch its own context. A page request never silently expands."""
    chosen = set(requested_pages)
    targets = set(passages)
    if bool(chosen) == bool(targets):
        raise ValueError('Specify pages or passage IDs')
    if (any(type(n) is not int or n < 1 for n in chosen)
            or not chosen <= set(pages.values()) | set(gaps) or not targets <= pages.keys()):
        raise ValueError('Unknown or unreviewed page or passage')
    if pages.keys() != requires.keys():
        raise ValueError('Incomplete prerequisite inventory')
    available = pages.keys() - set(blocked)
    ready = checked_dependencies(requires, available)
    needs = defaultdict(set)
    missing = defaultdict(set)
    if chosen:
        targets = {key for key, page in pages.items() if page in chosen}
        for n in chosen:
            missing[n].update(gaps.get(n, ()))
    result = set()
    for key in targets:
        page = pages[key]
        if key not in ready:
            missing[page].add(key)
            continue
        outside = {pages[k] for k in ready[key]} - chosen
        if chosen and outside:
            needs[page].update(outside)
            continue
        result.add(key)
        result.update(ready[key])
    requests = [dict(page=n, action='request_checked_pages', pages=sorted(values))
                for n, values in sorted(needs.items()) if values]
    requests.extend(dict(page=n, action='independent_source_review', regions=sorted(values))
                    for n, values in sorted(missing.items()) if values)
    return {key:ready[key] for key in pages if key in result}, requests


def select(*args, **kwargs):
    ready, requests = resolve(*args, **kwargs)
    return list(ready), requests
