"""Source-bound inventory for the private Reader. No generation or ranking."""
from collections import defaultdict
import json
from pathlib import Path
import subprocess
from urllib.parse import urlsplit

from inputs import CITY, SITE, check, digest, encode, read, ro, sha
import content_editions as editions
from municipal_research import permit
import published_reading as screens

EXTRACT = SITE/'data/reader-panels.json'
PROJECT = Path(__file__).with_name('panel_export.mjs')


def rights(*, attributed=False, evidence=False, local=False):
    # These are ceilings within the active private workspace, never public grants.
    return dict(index=True, attributed=attributed, evidence=evidence,
                local_reviewed_quote=local, publication=False, external_model=False)


def revision(kind, key, origin, payload, uses, deps):
    # Keep layout order in the stored Reader metadata, outside the knowledge identity.
    if kind=='question' and (menu:=payload['metadata'].get('menu')):
        content = {k:v for k,v in menu.items() if k!='rank'}
        payload = dict(payload,metadata=dict(payload['metadata'],menu=content))
    return digest([key,origin,payload,uses,deps])


def entry(kind, ident, origin, payload, uses, deps=()):
    deps = sorted(set(deps))
    key = kind+':'+ident
    return key, dict(kind=kind, id=ident, origin=origin, uses=uses, payload=payload,
                     dependencies=deps, revision=revision(kind,key,origin,payload,uses,deps))


def add(rows, *args):
    key, value = entry(*args)
    check(key not in rows, 'Duplicate knowledge identity '+key)
    rows[key] = value


def catalogue(resident, timeline, release):
    versions = read(resident/'packing-parity.json')['approved_citation_versions']
    aliases = defaultdict(dict)
    for original, v in versions.items():
        aliases[v['document_id']][original] = v
    copies = {doc:h for h,doc in timeline['source_copies'].items()}
    check(len(copies)==len(timeline['source_copies']), 'Conflicting document copies')
    docs = {}
    with ro(resident/'corpus.sqlite3') as db:
        for doc,h,status,raw in db.execute('select id,sha256,retrieval_status,metadata_json from documents'):
            if doc not in copies:
                continue
            check(h==copies[doc]==release['citations'][doc], 'Different original version')
            metadata = json.loads(raw or '{}')
            docs[doc] = dict(sha=h, format=timeline['source_formats'][doc], status=status,
                             version=metadata.get('source_version'), citations=aliases[doc],
                             admission=release.get('preview_admissions',{}).get(doc))
    check(docs.keys()==copies.keys(), 'Unknown original')
    return docs


def source_rows(resident, docs):
    # Bodies stay in the retained full research index, with its vectors and term IDs.
    with ro(resident/'research.sqlite3') as db:
        for ident,title,body,raw in db.execute("select id,title,body,details from items where kind='source'"):
            loc = json.loads(raw)
            doc = loc['doc']
            check(docs[doc]['sha']==loc['sha'], 'Different indexed original')
            yield entry('source',ident,'original_index',dict(locator=loc,content=digest([title,body])),
                        rights(evidence=True), ['document:'+doc])


def website_rows(t, presentation, geo, versions, docs, historical=None, cards=None):
    """Re-use the full builder, including its exclusions, citation versions and comparison links."""
    actual = editions.knowledge.builder.research(t,presentation,geo,CITY,versions)
    records = {r['id']:r for r in t['records']}
    indexed = {k:{x['id']:x for x in presentation[k]} for k in ('evidence','claims','uncertainties')}
    by_issue = defaultdict(list)
    for e in t['events'].values():
        by_issue[e['issue']].append('event:'+e['id'])
    rows = {}
    for item in actual:
        kind, ident, meta = item['kind'], item['id'], item['metadata']
        key = kind+':'+ident
        prior = historical.get(key) if historical is not None else None
        deps = set()
        for doc,pages in item['links']:
            check(doc in docs, 'Unbound website reference')
            deps.add('document:'+doc)
        if prior and kind=='issue':
            # The serializer sorts event keys. Keep publication order for existing citations.
            old = prior['payload']['links']
            item['links'] = [l for l in old if l in item['links']] + [l for l in item['links'] if l not in old]
        if kind=='decision':
            record = records[ident]
            item['record'] = record
            item['support'] = {name:[indexed[name][ref] for ref in meta[ids]]
                for name,ids in [('evidence','evidence_ids'),('claims','claim_ids'),('uncertainties','uncertainty_ids')]}
            deps.add('event:'+record['milestone'])
        if kind=='issue':
            deps.update(by_issue[ident])
        if kind=='question':
            deps.update('part:'+ident+'#'+str(i+1) for i in range(len(meta['parts'])))
        for ref in (meta.get('refs') if kind=='part' else meta.get('citations') if kind=='question' else ()) or ():
            deps.add(ref if ref.startswith('web:') else 'event:'+ref)
        for rec in meta.get('records') or []:
            if isinstance(rec,str) and rec in records:
                deps.add('decision:'+rec)
        for pair in meta.get('detail',{}).get('parts',[]):
            deps.add(':'.join(pair))
        if cards:
            owner = meta['parent'] if kind=='part' else ident
            if owner in cards and kind in ('event','question','part'):
                deps.add('card:'+cards[owner])
        origin = 'historical_referenced' if item['links'] else 'historical_unlinked'
        if historical is not None and (not prior or any(x.startswith('card:') for x in deps)):
            origin = 'private_website'
        add(rows, kind, ident, origin, item, rights(attributed=True), deps)
    for doc,data in docs.items():
        add(rows,'document',doc,'catalogue',data,rights())
    web = defaultdict(list)
    for row in t['web']:
        web[row['sha']].append(row)
    for h, citations in web.items():
        add(rows,'web',h,'historical_referenced',dict(citations=citations),rights(attributed=True),
            ['document:'+t['source_copies'][h]])
    for row in t['links']:
        add(rows,'relationship',digest([row[k] for k in ('issue','src','dst','relation')]),
            'registered_relationship',row,rights(attributed=True), ['event:'+row['src'],'event:'+row['dst']])
    for row in presentation['topic_graph']['assignments']:
        add(rows,'assignment',row['id'],'registered_relationship',row,rights(attributed=True),
            ['decision:'+row['episode_id'],*('topic:'+k for k in row['topic_ids'])])
    return rows


def validate_history(resident, rows):
    found = set()
    with ro(resident/'research.sqlite3') as db:
        for kind,ident,title,body,raw in db.execute("select * from items where kind!='source'"):
            key = kind+':'+ident
            item = rows[key]['payload']
            check(key not in found and (title,body)==(item['title'],item['text']) and
                  digest(json.loads(raw))==digest(dict(links=item['links'],metadata=item['metadata'])),
                  'Historical index and authenticated site disagree at '+key)
            found.add(key)
    check(found=={k for k,v in rows.items() if 'metadata' in v['payload']}, 'Historical membership differs')


def project(timeline, presentation, content, content_hash, edition):
    raw = encode(dict(timeline=timeline,presentation=presentation,content=content,
                      contentHash=content_hash,edition=edition))
    result = subprocess.run(['node',str(PROJECT)],input=raw.encode(),stdout=subprocess.PIPE,
                            stderr=subprocess.PIPE,timeout=45)
    check(result.returncode==0,'Offline Reader field projection failed: '+result.stderr.decode()[-800:])
    obj = json.loads(result.stdout)
    check(all(sha(SITE.parent/p)==h for p,h in obj['files'].items()), 'Reader changed during projection')
    return obj


def panel_card(row):
    return [row['title'],[[f['heading'], f['text']] for f in row['fields']]]


def panel_record(key, panel, timeline, rows):
    check(screens.CARD.fullmatch(key) and key.split(':')[0] in ('finance','insight','official'),
          'Unexpected panel identity')
    deps = {'decision:'+r for r in panel['records']}
    for field in panel['fields']:
        for source in field['sources']:
            if source.get('sha'):
                deps.add('document:'+timeline['source_copies'][source['sha']])
            path = urlsplit(source.get('href','')).path
            if path.startswith('/context-api/corpus-source/'):
                deps.add('document:'+path.rsplit('/',1)[-1])
    for dep in list(deps):
        if dep in rows:
            deps.update(rows[dep]['dependencies'])
    if not deps<=rows.keys():
        return None
    value = dict(panel, bindings={k:rows[k]['revision'] for k in sorted(deps)})
    return entry('panel',key,'historical_referenced' if deps else 'historical_unlinked',
                 value,rights(attributed=True),deps)[1]


def panels(base, current, old, new, a, b, previous=None):
    """Revalidate stale file-level extracts using each published field AND its sources."""
    extract = read(EXTRACT)
    check(extract['city']==CITY and a['files']==b['files'], 'Inconsistent Reader projection')
    pins, held = {}, {}
    for key in sorted(set(extract['cards'])|set(a['panels'])|set(b['panels'])|set(previous or {})):
        prior, now = a['panels'].get(key), b['panels'].get(key)
        if not prior or not now or panel_card(prior)!=extract['cards'].get(key):
            held[key] = 'missing or different published field'
            continue
        original = panel_record(key,prior,base,old)
        active = panel_record(key,now,current,new)
        if not original or original!=active or previous is not None and previous.get(key)!=original['revision']:
            held[key] = 'changed or retired panel, source or decision'
            continue
        pins[key] = original['revision']
        old['panel:'+key] = original
        new['panel:'+key] = active
    return pins, held

def checked_facts(root, state):
    """Recheck non-displayed passages against their own grants, never the card's wording."""
    from municipal_research import evidence
    facts = {k:v for k,v in state['graph'].items() if v['kind']=='fact'}
    retired = {tuple(p) for edit in state['retirements'] for p in edit['retired']}
    for story in state['reviewed_stories']:
        route = story['change']
        if route['action']=='correct':
            continue  # The approved correction itself is already in the graph.
        subject = route['target'] or story['id']
        keys = {k for c in story['cards'] if c['kind']!='decision' and c['id'] not in state['superseded']
                for k in c['support']}
        for k in keys:
            pages = story['checked'][k]['pages']
            if any(p['sha'] not in state['bank'] or (p['sha'],p['physical']) in retired or
                   state['permissions'][p['sha']]['source']!=p['grant'] for p in pages):
                continue
            units = [editions.preview.unit_for(p,k,state['bank']) for p in pages]
            fact = editions.preview.checked_fact(story,subject,k,units)
            key = fact['id']
            if key in facts:
                check(facts[key]==fact, 'Different checked evidence for the same identity')
                continue
            for u in units:
                h = u['sha']
                case = state['paths'][h]
                obj = read(permit.private(case/'snapshot.json'))['objects'][h]
                evidence.original(case,obj,*evidence.PROCESS,pages=[u['physical']])
                evidence.verify(root,state['bank'][h],u,'inspect','index','include')
            facts[key] = fact
    return facts


def reviewed_rows(rows, root, state):
    """Only active, independently adjudicated conclusions. Findings precede their consumers."""
    import content_rag
    copies = state['site']['source_copies']
    for key, obj in checked_facts(root,state).items():
        refs = {u['sha'] for u in obj['evidence']}
        check(refs and all(state['permissions'][h]['uses']['index'] and
                           state['permissions'][h]['uses']['include'] for h in refs), 'Missing research rights')
        deps = ['document:'+copies[h] for h in refs]
        data = dict(finding=obj, grants={h:state['permissions'][h] for h in refs},
                    access={h:state['model_access'].get(h) for h in refs})
        local = refs<=state['model_access'].keys() and obj['value']==obj['quotation']
        add(rows,'fact',key,'reviewed_original',data,rights(evidence=True,local=local),deps)
    # These are the very same files authenticated by the independent study replay.
    # Carry only the signed-off version and limits, never a reviewer draft or reason.
    audits = {digest(r):r for path in state['watched'] if path.name=='review.json'
              for r in read(path).get('rows',{}).values() if r.get('accepted')}
    for key, link in state['links'].items():
        text = content_rag.reviewed_text(state['site'], key, link)
        check(text and link['claims'] and key not in state['superseded'], 'Unverified or retired conclusion')
        review = audits[link['review']]
        agreed = review['accepted']
        check(agreed['id']==key and review['status'] in ('confirmed','corrected') and
              agreed['body']==text, 'Different independently reviewed text')
        deps = ['fact:'+k for k in link['claims']]
        check(all(rows['fact:'+k]['payload']['finding']['revision']==rev for k,rev in link['claims'].items()),
              'Stale reviewed finding')
        add(rows,'card',key,'reviewed_conclusion',dict(binding=link,text=text,review=review['status'],
            date=agreed.get('date'),date_role=agreed.get('role'),limits=review.get('limits')),
            rights(attributed=True),deps)


def reading_digest(src):
    """Adding or revising context must not restore a withdrawn transcription."""
    return digest({k:v for k,v in src.items() if k!='context'})


def retired_reviews(bundle, previous, withdraw):
    original = {k:reading_digest(item['source']) for k,item in bundle.items()}
    retired = set(withdraw)
    check(retired <= original.keys() | set(original.values()), 'Unknown withdrawal')
    retired.update(previous)
    return sorted(retired | {original[k] for k in retired & original.keys()})


def independent_pages(rows, root, state, bundle, *, admitting=False, retired=()):
    """Admit whole reviewed sections. Never salvage parts of a failed review or a draft card."""
    from offline_search import search
    held = {}
    for key, src in search.approved(bundle):
        h, page = src['sha'], src['physical']
        anchors = src.get('anchors',{})
        if admitting and anchors:
            check(search.current_source(state,src), 'Wrong originating page anchors')
        grant = state['permissions'].get(h,{})
        if (key in retired or reading_digest(src) in retired or h not in state['bank'] or not src['access'] or
                state['model_access'].get(h)!=src['access'] or grant.get('source')!=src['grant'] or
                not all(grant['uses'].get(k) for k in ('inspect','index','include','research')) or
                set(anchors).intersection(state['superseded']) or
                any([h,page] in edit['retired'] for edit in state['retirements'])):
            held[key] = 'withdrawn, superseded or unavailable grant'
            continue
        search.verify_page(root,state,src)
        review = bundle[key]
        # Reviewed annotations are inside the source digest. Never parse numerical
        # semantics, repair missing cells or use a reviewer's commentary as evidence.
        check(review['result'] in ('corrected','confirmed') and type(page) is int and page>0,
              'Incomplete independent original review')
        annotations = src.get('context',[])
        check(isinstance(annotations,list) and all(isinstance(note,dict) and
              isinstance(note.get('passages'),list) and note['passages'] and
              all(type(n) is int and 0<=n<len(src['passages']) for n in note['passages'])
              for note in annotations), 'Unbound reviewed context')
        loc = digest([h,page,src.get('section','')])
        record = dict(review=key, source=src, permission=grant, human=review['human'],
                      review_status=review['result'], restrictions={
                          role:review[role].get('uncertainty','') for role in
                          ('initial','independent','adjudication') if review.get(role)})
        add(rows,'reading',loc,'reviewed_original',record,rights(evidence=True,local=True),
            ['document:'+state['site']['source_copies'][h]])
    for key, item in bundle.items():
        if item['final']!='supported':
            held[key] = 'unsupported or unresolved'
    return held
