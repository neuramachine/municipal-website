"""Private, read-only Collection evidence. The caller must authorize the selected original.

Do not serialize this inventory into a model packet. A receipt authenticates what
a reader reported, not what the reported observation means.
"""
import json
import re

import document_investigation as navigation


def approved(collection, receipt, document):
    """Reopen the exact proposal selected by the live approval/permissions check."""
    rows = collection.execute('select payload from merge_proposals where item=? and signature=?',
                              (receipt['item'], receipt['signature'])).fetchall()
    if len(rows) != 1:
        raise ValueError('Missing or ambiguous approved Collection evidence')
    payload = json.loads(rows[0][0])
    proof = payload['field_review']
    result = proof['resolution']
    if not (navigation.digest(payload) == receipt['signature']
            and navigation.digest(proof) == receipt['review_sha256']
            and proof['original_sha256'] == document.original == result['sha256']
            and payload['item']['id'] == receipt['item']
            and result['validation'] == 'independently_reviewed'
            and result['classification'] == 'verified' and result['date_gate_passed'] is True
            and not result.get('resolution_issues')):
        raise ValueError('Changed or unverified Collection evidence')
    return result


def precision(value):
    # Report only the resolution of the supplied normalization. Never complete it.
    for scale, pattern in [('day', r'\d{4}-\d\d-\d\d'), ('month', r'\d{4}-\d\d'), ('year', r'\d{4}')]:
        if re.fullmatch(pattern, value or ''):
            return scale
    return 'unresolved'


def project(result, document):
    """Project an authenticated review without modifying the receipt or linking subjects."""
    index = result.get('catalogue_review') or {}
    current = (index.get('investigation') == navigation.VERSION
               and index.get('source_index') == document.binding())
    anchors = {}

    def locate(ref):
        if ref in anchors:
            return anchors[ref]
        anchor = anchors[ref] = dict(status='unbound')
        if m := re.fullmatch(r'p(\d+)\.(image|region[1-9])', ref):
            if int(m[1]) in document.text:
                anchor.update(status='visual_locator', page=int(m[1]), view=m[2])
        elif current and (m := re.fullmatch(r't(\d+):(\d+)-(\d+)', ref)):
            try:
                loc = document.locate(*map(int, m.groups()))
            except ValueError:
                return anchor
            anchor.update(loc, status='ocr_locator' if loc['page'] in document.ocr else 'native_locator')
        return anchor

    notes = {entry['stage']: entry for entry in result.get('date_notes', [])}
    observations = []
    fields = []
    readings = result.get('readings', {})
    for role in dict.fromkeys([*notes, *readings]):
        rows = readings.get(role, {}).get('rows', {})
        note = notes.get(role, rows.get('date', {}))
        for obs in note.get('observations', []):
            for ref in obs.get('refs', []):
                locate(ref)
            observations.append(dict(reader=role, status='provisional', observation=obs,
                                     reading_status=note.get('status'),
                                     precision='undated' if obs.get('undated') else precision(obs.get('normalized'))))
        # Keep exact cited locations, even when the field itself is disputed.
        # Never group identities by matching digits, spelling, page or proximity.
        for key, row in rows.items():
            if not row.get('refs'):
                continue
            for ref in row['refs']:
                locate(ref)
            fields.append(dict(reader=role, field=key, refs=row['refs'], status='provisional',
                               reading_status=row['status'], printed=row.get('printed', ''),
                               context=row.get('reason', '')))

    catalogue = []
    check = result.get('judgments', {}).get('date', {})
    for role, value in (result.get('label') or {}).get('dates', {}).items():
        if (check.get('result') in ('confirmed', 'corrected') and check.get('final') == f'{role}:{value}'
                and result.get('date_gate_passed') is True):
            catalogue.append(dict(role=role, value=value, precision=precision(value), review=check))
    groups = []
    for n, group in enumerate(result.get('information_dates') or [], 1):
        refs = group.get('refs', []) + group.get('independent_refs', [])
        locations = [locate(k) for k in refs]
        bound = (current and group.get('refs') and group.get('independent_refs')
                 and all(loc['status'] in ('visual_locator', 'native_locator') for loc in locations))
        groups.append(dict(number=n, group=group, status='reviewed' if bound else 'receipt_only'))

    # Only the original, standalone transcriptions already certified by both readers.
    proof = result.get('proof', {})
    originals = []
    for part in proof.get('passages', []):
        ref = part['part']
        anchor = locate(ref)
        history = proof['history'][ref]
        if (anchor['status'] == 'native_locator' and proof['source_sha256'] == document.original
                and history.get('status') == 'verified' and history.get('standalone') is True
                and set(history.get('readers', [])) == {'initial', 'independent'}
                and part['transcription'] == 'original' and part['text'] == proof['accepted'].get(ref)
                and all(part[k] == anchor[k] for k in ('page', 'source', 'start', 'end', 'text'))):
            originals.append(ref)
    return dict(original=document.original, index='current' if current else 'legacy' if not index else 'incompatible',
                anchors=anchors, observations=observations, field_locations=fields, catalogue=catalogue,
                information_dates=groups, verified_originals=originals, semantic_input=False, publication=False)


def inventory(collection, receipt, document):
    result = approved(collection, receipt, document)
    return dict(project(result, document), approval={k:receipt[k] for k in
                ('item', 'run', 'signature', 'review_sha256', 'merged_at')})


def discovery(document, result, *, chars):
    """Use original locations to fit omitted evidence into a bounded native preview.

    Both readers still receive all original pages. Never forward any reader's
    interpretation, normalized value, labels or private notes.
    """
    preview = document.navigation(chars=chars)
    if not any(len(v) > chars for v in document.text.values()):
        return preview
    view = project(result, document)
    if view['index'] != 'current':
        return preview
    refs = set(view['verified_originals'])
    # Also retain the exact intervals independently cited for the same field.
    # Agreement about a location alone does not verify its text or interpretation.
    cited = {}
    for field in view['field_locations']:
        for ref in field['refs']:
            cited.setdefault((field['field'],ref),set()).add(field['reader'])
    refs.update(ref for (_,ref),readers in cited.items() if {'initial','independent'} <= readers)
    for entry in view['information_dates']:
        if entry['status'] == 'reviewed':
            refs.update(entry['group']['refs'])
            refs.update(entry['group']['independent_refs'])
    for page, text in document.text.items():
        if len(text) <= chars:
            continue
        # Preserve both edges, with at most a third of the existing space for
        # complete, non-overlapping ranges found in the omitted middle.
        edge = chars // 3
        cursor = edge
        pieces = [text[:edge]]
        remaining = chars - 2*edge - 1
        for a, b in sorted({(loc['start'],loc['end']) for ref in refs
                            if (loc := view['anchors'][ref])['status'] == 'native_locator'
                            and loc['page'] == page}):
            if cursor <= a < b <= len(text)-edge and b-a+1 <= remaining:
                pieces.append(text[a:b])
                remaining -= b-a+1
                cursor = b
        if len(pieces) > 1:
            preview[str(page)] = '…'.join([*pieces, text[-edge:]])
    return preview
