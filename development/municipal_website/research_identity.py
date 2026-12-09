"""One public city identity for registered aliases in research responses.

Keep persisted records and exact source-review bindings unchanged. Apply this
projection only after answer admission, so the browser receives matching city
identifiers in decisions, questions, answer bindings, routes and map context.
"""
from collections import Counter
from municipal_intelligence_refresh import corpus_api


def aliases():
    """Prefer the established website ID; keep existing bookmarked links valid."""
    result = {}
    for existing_id, catalog_name in corpus_api.CATALOG_ALIASES.items():
        catalog_id = corpus_api.city_id(catalog_name)
        if catalog_id in result and result[catalog_id] != existing_id:
            raise ValueError('Conflicting registered municipality aliases')
        if catalog_id != existing_id:
            result[catalog_id] = existing_id
    return result


def params(value):
    mapping = aliases()
    return {k: mapping.get(v, v) if k in {'municipality', 'city'} else v for k, v in value.items()}


def project(value):
    mapping = aliases()

    def walk(item):
        if isinstance(item, str):
            # Exact identifier equality only; never rewrite quotations, source
            # URLs, document IDs, story IDs or arbitrary substrings.
            return mapping.get(item, item)
        if isinstance(item, list):
            return [walk(v) for v in item]
        if isinstance(item, dict):
            result = {}
            for key, entry in item.items():
                mapped = mapping.get(key, key)
                # Prefer the existing public city's saved label on a collision.
                if mapped in result and key != mapped:
                    continue
                result[mapped] = walk(entry)
            return result
        return item

    out = walk(value)
    if not isinstance(out, dict) or not isinstance(out.get('episodes'), list) or not isinstance(out.get('municipalities'), list):
        return out
    groups = {}
    for original in value['municipalities']:
        public_id = mapping.get(original['id'], original['id'])
        groups.setdefault(public_id, []).append(original)
    municipalities = []
    counts = Counter(e['municipality_id'] for e in out['episodes'])
    for public_id, rows in groups.items():
        preferred = next((r for r in rows if r['id'] == public_id), rows[0])
        combined = walk(preferred)
        for row in rows:
            for key, entry in walk(row).items():
                combined.setdefault(key, entry)
        if len(rows) > 1:
            # Both rows describe the same catalog. Do not sum its document
            # count; decisions themselves retain their distinct stable IDs.
            source_counts = {r['source_count'] for r in rows if r.get('source_count') is not None}
            if len(source_counts) > 1:
                raise ValueError('Conflicting source counts for registered aliases')
            combined['episode_count'] = counts[public_id]
            combined['registered_alias_ids'] = [r['id'] for r in rows]
        municipalities.append(combined)
    out['municipalities'] = municipalities
    out.setdefault('research_mode', {})['municipality_aliases'] = mapping
    return out
