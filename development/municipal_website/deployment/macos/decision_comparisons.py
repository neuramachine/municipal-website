"""Validate reviewed Katzrin comparisons, without inferring relationships from the timeline."""
from hashlib import sha256
import json
from urllib.parse import urlsplit
from zipfile import BadZipFile


def revision(value):
    return sha256(json.dumps(value, sort_keys=True, ensure_ascii=False, separators=(',', ':')).encode()).hexdigest()


def chain_binding(ids, steps):
    return revision([[key, steps[key]['decision_revision']] for key in ids])


def group_binding(group, chains):
    return revision([[[key, chains[key]['binding']] for key in group['chains']],
                     group['sources'], group.get('external'), group.get('related')])


def step_binding(decisions, key, step, register):
    """A register is a separate versioned source, never the decision's original."""
    decision = decisions.dependency(key, dict(step, doc='doc-'+step['sha'][:20], sha256=step['sha']))
    episode = decisions.episodes[key]
    event = decisions.timeline['events'][decisions.records[key]['milestone']]
    if (decision and step['date'] == episode['date'] and step['date_role'] == episode['date_role']
            and step['event_role'] == event['date_role']):
        return revision([decision, register, step.get('onlyPage', False)])


def prepare(book, decisions, archive, citations):
    # Keep known disputes independent of the tables. Removing a table or losing
    # a source must not re-enable a definitive outcome or a routine brief.
    conflicts = book['conflicts']
    steps, chains, groups, related = {}, {}, {}, {}
    copies = decisions.timeline['source_copies']
    checked = {}

    def source(sha, pages):
        doc = 'doc-'+sha[:20]
        if sha not in checked:
            publisher = decisions.publishers[doc]
            pdf = publisher['mime'] == 'application/pdf'
            if (not pdf and publisher['mime'] != 'text/plain' or
                    decisions.timeline.get('source_formats', {}).get(doc, publisher['mime']) != publisher['mime']
                    or copies.get(sha) != doc or citations.get(doc) != sha or publisher['sha256'] != sha):
                return False
            data = archive.read(doc+('.pdf' if pdf else '.txt'))
            if sha256(data).hexdigest() != sha:
                return False
            if pdf:
                import pymupdf
                with pymupdf.open(stream=data, filetype='pdf') as document:
                    checked[sha] = len(document)
            else:
                checked[sha] = 0
        return bool(pages) == bool(checked[sha]) and all(type(p) is int and 1 <= p <= checked[sha] for p in pages)

    invalid = (KeyError, IndexError, AttributeError, TypeError, ValueError, BadZipFile, RuntimeError)
    for key, step in book['steps'].items():
        register = conflicts.get(key)
        if step.get('warning') and not register:
            raise ValueError('Missing conflict register for '+key)
        try:
            pin = step_binding(decisions, key, step, register)
            if (not pin or step['decision_revision'] != pin or not step['label'] or not step['status']
                    or not source(step['sha'], [step['page']])):
                continue
        except invalid:
            continue
        item = {k:v for k,v in step.items() if k != 'review_ref'}
        if key in conflicts:
            try:
                valid = register and step.get('warning') and source(register, [])
            except invalid:
                valid = False
            if not valid:
                item.pop('warning', None)
                item['status'] = 'נדרש בירור'
        steps[key] = item

    # Validate each explicit chain separately. A shared table or hearing cannot
    # create a chronological relationship, even when all documents are present.
    assigned = set()
    for key, chain in book['chains'].items():
        ids = chain['members']
        if not ids or len(set(ids)) != len(ids) or assigned.intersection(ids):
            raise ValueError('Ambiguous decision chain '+key)
        assigned.update(ids)
        if not all(k in steps for k in ids):
            continue
        dates = [steps[k]['date'] for k in ids]
        if dates == sorted(dates) and chain['binding'] == chain_binding(ids, steps):
            chains[key] = chain

    for key, group in book['groups'].items():
        try:
            members = [k for chain in group['chains'] for k in chains[chain]['members']]
            external = group.get('external')
            if external and (urlsplit(external[1]).scheme != 'https' or not urlsplit(external[1]).hostname):
                continue
            if (not members or len(set(members)) != len(members)
                    or group['binding'] != group_binding(group, chains)
                    or not all(k not in conflicts or steps[k].get('warning') for k in members)
                    or not all(source(sha, pages) for _,sha,*pages in group['sources'])
                    or not group['lead'] or not group['columns'] or not group['rows']
                    or any(len(row) != len(group['columns'])+1 for row in group['rows'])):
                continue
        except invalid:
            continue
        groups[key] = group
    for key, link in book['related'].items():
        peers = link['members']
        if (peers and all(k in steps and steps[k].get('warning') for k in peers)
                and link['binding'] == chain_binding(peers, steps)):
            related[key] = link
    return dict(steps=steps, chains=chains, groups=groups, conflicts=conflicts, related=related)


# Only resident-facing values participate in semantic comparisons. Validation
# revisions, private review references and unrelated catalogue changes do not.
TYPES = {'groups':'comparison', 'chains':'decision_chain', 'steps':'decision_step',
         'related':'related_decisions', 'conflicts':'conflict_warning'}


def visible(book):
    objects = {}
    for family, name in TYPES.items():
        for key, row in book.get(family, {}).items():
            if family == 'conflicts':
                message = book['steps'].get(key, {}).get('warning')
                if not message:
                    continue
                value = dict(register=row, warning=message)
            else:
                value = {k:v for k,v in row.items() if k not in
                         ('binding','review_ref','review_revision','decision_revision','review_status',
                          'human_review','evidence_id','warning')}
            objects[name+':'+key] = value
    return objects
