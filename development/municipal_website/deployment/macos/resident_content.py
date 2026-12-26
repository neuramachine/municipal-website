"""Prepare Katzrin editorial copy separately from searchable source evidence."""
from hashlib import sha256
import json
from pathlib import Path
from zipfile import BadZipFile, ZipFile

CITY = 'municipality-katzrin'
ROUTE = '/api/resident-content'
FILE = 'resident/content.json'
EDITORIAL = Path('development/municipal_website/data/decision-briefs.json')
INPUTS = ('timeline.json', 'presentation.json', 'publishers.json', 'evidence-aliases.json')


def encoded(value):
    return json.dumps(value, sort_keys=True, separators=(',', ':'), ensure_ascii=False,
                      allow_nan=False).encode()


def digest(value):
    return sha256(encoded(value)).hexdigest()


def indexed(rows):
    result = {}
    for row in rows:
        key = row['id']
        result[key] = row if key not in result else None
    return result


class Decisions:
    def __init__(self, timeline, presentation, publishers, aliases):
        self.timeline = timeline
        self.records = indexed(timeline['records'])
        self.issues = indexed(timeline['issues'])
        self.episodes = indexed(presentation['episodes'])
        self.claims = indexed(presentation['claims'])
        self.evidence = indexed(presentation['evidence'])
        self.hebrew = presentation['hebrew_presentation']
        self.passages = presentation['item_source_passages']
        self.context = presentation.get('resident_decision_context', {})
        self.publishers = publishers
        self.aliases = aliases

    def dependency(self, key, copy):
        """Pin only this decision's wording, qualifications, review and cited passage."""
        record = self.records[key]
        event = self.timeline['events'][record['milestone']]
        issue = self.issues[record['issue']]
        episode = self.episodes[key]
        claims = [self.claims[k] for k in episode['claim_ids']]
        view = self.passages['views']['record:'+key]
        evidence = self.evidence[copy['evidence_id']]
        sha, doc, page = copy['sha256'], copy['doc'], copy['page']
        if not (self.timeline['cities'][0]['id'] == issue['city']
                == episode['municipality_id'] == CITY
                and record['original_live'] and record['is_decision'] and episode['is_protocol_decision']
                and event['record'] == key and event['id'] == record['milestone']
                and event['issue'] == record['issue'] and event['observed'] == episode['date']
                and episode['review_status'] == copy['review_status']
                and episode['human_review'] == copy['human_review'] and not episode['uncertainty_ids']
                and claims and all(c['episode_id'] == key for c in claims)
                and not any(row.get('warning') or row.get('conflict') for row in (record, event, episode))
                and self.publishers[doc]['mime'] == 'application/pdf'
                and self.publishers[doc]['sha256'] == event['source']['sha'] == evidence['document_sha256'] == sha
                and event['source']['format'] == 'pdf'
                and self.timeline.get('source_formats', {}).get(doc, 'application/pdf') == 'application/pdf'
                and self.timeline['source_copies'][sha] == self.aliases[evidence['id']] == doc == 'doc-'+sha[:20]
                and evidence['document_id'] == episode['document_id'] == 'citizen-document:'+sha
                and evidence['id'] in episode['evidence_ids'] and evidence['id'] in view['evidence_ids']
                and view['coverage'] == 'supported' and view['episode_id'] == key
                and type(page) is int and page > 0 and page in event['pages'] and page in evidence['physical_pages']
                and any(p['page'] == page and p['evidence_id'] == evidence['id'] for p in view['passages'])):
            return None
        scope = {name: issue.get(name) for name in ('status', 'affected', 'gap', 'why')}
        return digest([record, event, episode, claims, scope, self.hebrew['records'][key],
                       self.hebrew.get('qualifiers', {}).get(key), self.context.get(key),
                       self.passages['presentation_corrections'].get('record:'+key), view, evidence,
                       doc, page, copy['review_revision']])


def prepare(editorial, resident, citations):
    raw = {name: (resident/name).read_bytes() for name in INPUTS}
    decisions = Decisions(*(json.loads(value) for value in raw.values()))
    if editorial['municipality'] != CITY or editorial['format'] not in (1, 2):
        raise ValueError('Invalid resident editorial edition')
    briefs = {}
    verified = {}
    with ZipFile(resident/'official-sources.zip') as archive:
        comparisons = editorial['comparisons']
        if editorial['format'] == 2:
            if __package__:
                from . import decision_comparisons
            else:
                import decision_comparisons
            comparisons = decision_comparisons.prepare(comparisons, decisions, archive, citations)
            warnings = comparisons['conflicts']
        else:
            # Read-only compatibility for immutable brief-only editions.
            warnings = comparisons['warnings']
        for key, copy in editorial['decision_briefs'].items():
            try:
                if key in warnings or not all(
                        isinstance(copy[f], str) and copy[f].strip() for f in ('title','what','who','why')):
                    continue
                expected = decisions.dependency(key, copy)
                if not expected or expected != copy['decision_revision']:
                    continue
                doc = copy['doc']
                if doc not in verified:
                    verified[doc] = sha256(archive.read(doc+'.pdf')).hexdigest()
                if citations[doc] != copy['sha256'] or verified[doc] != citations[doc]:
                    continue
            except (KeyError, TypeError, IndexError, AttributeError, BadZipFile):
                # A broken or withdrawn dependency never lends its copy to another decision.
                continue
            fields = {k: copy[k] for k in ('title','what','who','why','doc','page','sha256','evidence_id',
                                          'decision_revision','review_status','human_review','review_revision')}
            briefs[key] = dict(fields, revision=digest([CITY, key, fields]))
    return dict(format=editorial['format'], municipality=CITY, comparisons=comparisons,
                inputs={k: sha256(v).hexdigest() for k,v in raw.items()}, decision_briefs=briefs)


def packaged(site, manifest):
    """Older releases have no resource. Never consult working copy data for a release."""
    files = manifest['files']
    if FILE not in files:
        return None
    if __package__:
        from .manage import snapshot_id
    else:
        from manage import snapshot_id
    if manifest.get('snapshot') != snapshot_id(files):
        raise ValueError('Mismatched resident edition')
    raw = (site/FILE).read_bytes()
    content = json.loads(raw)
    if (sha256(raw).hexdigest() != files[FILE]
            or any(files.get('resident/'+name) != content['inputs'][name] for name in INPUTS)
            or content != prepare(content, site/'resident', manifest['citations'])):
        raise ValueError('Stale or invalid resident content')
    return raw
