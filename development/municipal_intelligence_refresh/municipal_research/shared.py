"""Opt-in private source readings. The Desk remains the authority for the sealed review."""
from collections import defaultdict
from hashlib import sha256
import json
from pathlib import Path
import subprocess

import pymupdf
from . import evidence,ledger
from .contracts import CONTRACT,digest,encode,require,reading_numbers,navigation,passage_request
from .permit import file_sha,private

ROOT=Path(__file__).resolve().parents[3]
DESK=Path(__file__).resolve().parent.parent/'decision_pipeline/agent_desk.py'
USES=(*evidence.PROCESS,'checked_reading')


def request(root,snapshot,key,objective,work):
    """Preview the exact consent request without granting anything or copying English."""
    private(root)
    require(work.resolve(strict=True)==work and root!=work and not snapshot.get('catalogue')
            and not (root/'permissions.json').is_symlink() and snapshot['city']==4100,
            'Expected separate private research workspace outside qualification')
    selected=snapshot['objects'][key]
    item=ledger.source_slice(snapshot).get(selected.get('sha'))
    require(selected.get('kind')=='source' and item and ledger.permitted(selected,*USES)
            and item['grant']==selected['grant'],'Not an enrolled source with explicit reuse rights')
    # The producer reviews the entire original. A page-only grant cannot authorize this view.
    evidence.original(root,item,*USES)
    seal=work/'research/checked.seal.json'
    require(seal.is_file() and seal.resolve(strict=True)==seal,
            'Missing checked source seal. Revalidate older optimized reviews with direct_reading.py --work.')
    receipt=json.loads(seal.read_bytes())
    if receipt.get('format')=='decision-desk.direct-source.v1':
        require(receipt.get('eligible') is True and not snapshot['synthetic'],
                'Optimized source withheld for issuer, date or unresolved evidence scope')
    db=root/'research.sqlite3'
    require(db.resolve(strict=True)==db and db.is_file(),'Unexpected case ledger')
    return dict(purpose='private municipal source review',city=4100,case=str(root),desk=str(work),
                ledger=[db.stat().st_dev,db.stat().st_ino],
                synthetic=snapshot['synthetic'],key=key,original=item['sha'],seal=file_sha(seal),
                grant=item['grant'],input=digest(ledger.projection(selected)),objective=objective,
                horizon=snapshot['horizon'],contract=CONTRACT,renderer=evidence.RENDER,
                locator_version=navigation.VERSION)


def preview(root,key,objective,work):
    require((root/'research.sqlite3').is_file(),'Missing research case')
    with ledger.db(root) as c:
        spec=request(root,ledger.current(c),key,objective,work)
    return dict(request=spec,consent_path=str(work/('share-'+digest(spec)+'.json')))


def checked_locator(original,count,text,expected):
    """Rebuild physical line offsets from the authorized producer's exact text."""
    require(isinstance(text,list) and len(text)==count,'Incomplete source locator')
    doc=navigation.Document(original,count,dict(enumerate(text,1)))
    require(doc.binding()==expected,'Source index differs from the approved original')
    return doc


def read(root,snapshot,spec):
    """Use the producer's interpreter and renderer, isolated from the research imports."""
    work=Path(spec['desk'])
    require(request(root,snapshot,spec['key'],spec['objective'],work)==spec,'Changed source or grant')
    receipt=json.loads((work/'research/checked.seal.json').read_bytes())
    producer=(DESK.with_name('direct_reading.py')
              if receipt.get('format')=='decision-desk.direct-source.v1' else DESK)
    proc=subprocess.run([ROOT/'.venv/bin/python','-E','-s','-B',producer,'--work',work,'--consume-checked'],
                        input=encode(spec).encode(),capture_output=True,timeout=90)
    require(proc.returncode==0,'Desk reading, live selection or sharing consent unavailable')
    source=json.loads(proc.stdout)
    require(source['sha']==spec['original'] and source['synthetic'] is spec['synthetic']
            and source['seal']==spec['seal'] and source['consent'],'Unbound checked reading')
    require(all(r['kind'] in ('material','date_only','detached') for r in source['uncertainty'].values()),
            'Unbounded original uncertainty')
    original=evidence.original(root,ledger.source_slice(snapshot)[source['sha']],*USES)
    with pymupdf.open(stream=original,filetype='pdf') as pdf:
        require(len(pdf)==len(source['pages']),'Different physical pages')
        # PyMuPDF versions can disagree on bidi order. Verify the sealed locator
        # independently of this runtime's rendering and keep it out of passages.
        seal=(work/'research/checked.seal.json').read_bytes()
        require(sha256(seal).hexdigest()==spec['seal'] and json.loads(seal)['source_index']==source['source_index'],
                'Changed source index seal')
        doc=checked_locator(source['sha'],len(pdf),source.pop('locator_text'),source['source_index'])
        for n,p in enumerate(source['pages'],1):
            require(p['physical']==n,'Incorrect physical page')
            raw=evidence.page(original,n)[1]
            # Desk shows annotations, research ordinarily hides them. Never substitute
            # a different visible record merely because the PDF hashes agree.
            rendered=pdf[n-1].get_pixmap(matrix=pymupdf.Matrix(1.5,1.5),alpha=False,annots=True)
            require(rendered.tobytes('png')==raw,'Annotation changes visible research evidence')
            p['research']=dict(sha=source['sha'],physical=n,image=sha256(raw).hexdigest(),renderer=evidence.RENDER)
    return source,doc


def bind(root,snapshot,scope,workspaces):
    require(scope['mode']=='target' and scope.get('workflow')=='investigation'
            and not scope['decisions'] and not scope['parent'] and set(workspaces)==set(scope['targets']),
            'Shared readings require an explicit private source target')
    result={}
    for key,work in workspaces.items():
        spec=request(root,snapshot,key,scope['objective'],work)
        h=spec['original']
        require(h not in result,'Duplicate shared original')
        source,_=read(root,snapshot,spec)
        result[h]=dict(request=spec,proof=digest(source))
    return result


def guard(c,root,job,scope,grant):
    """A separately signed target can never satisfy or resume a blind qualification."""
    from .qualification import check_limits
    check_limits(scope['limits'],paired=False)
    snap=ledger.current(c)
    require(not scope['synthetic'] and not snap['synthetic'] and not scope['catalogue']
            and not snap.get('catalogue') and not scope['parent'] and not scope['changes']
            and not scope['decisions'] and scope['mode']=='target' and scope['workflow']=='investigation'
            and scope['checked_sources'] and job==digest([4100,scope]) and scope['contract']==CONTRACT
            and grant['binding']['purpose']=='private municipal source review'
            and grant['binding']['checked_sources']==digest(scope['checked_sources'])
            and grant['pair']==digest([job,grant['profile'],'private municipal source review'])
            and not c.execute("select 1 from history where stage='qualification'").fetchone(),
            'Different private research scope')
    require({x['request']['key'] for x in scope['checked_sources'].values()}==set(scope['targets']),
            'Different approved source targets')
    for h in scope['checked_sources']:
        live(root,snap,scope,h)


def live(root,snapshot,scope,h,*,locator=False):
    entry=scope['checked_sources'][h]
    spec=entry['request']
    require(scope['mode']=='target' and scope.get('workflow')=='investigation' and not scope['parent']
            and not scope['decisions'] and spec['key'] in scope['targets'] and spec['original']==h
            and spec['objective']==scope['objective'] and spec['synthetic'] is scope['synthetic'],
            'Different evidence purpose')
    source,doc=read(root,snapshot,spec)
    require(digest(source)==entry['proof'],'Changed Desk permissions or evidence')
    return doc if locator else source


def project(source,grant,selected):
    """Only selected pages enter the ledger. Resolve all dependencies before exposing any text."""
    blocked=set()
    gaps=defaultdict(list)
    for key,risk in source['uncertainty'].items():
        gaps[int(key.partition('.')[0])].append(key)
        blocked.update(risk['affected'])
    known={}
    requires={}
    proof=digest(source)
    headers={row['passage']:row['cells'] for row in source['passages'] if row['form']=='HEAD'}
    for i,row in enumerate(source['passages']):
        page=source['pages'][row['physical']-1]
        pid=row['passage']
        if row['limited'] or row['result'] not in ('confirmed','corrected'):
            blocked.add(pid)
        original=row['original']
        cells=[]
        english=row['english']
        if row['form']!='text':
            cells=[x.strip() for x in original.split('|')]
            if len(cells)==len(row['cells'])+2 and cells[0]==cells[-1]=='':
                cells=cells[1:-1]
            if (len(cells)!=len(row['cells']) or row['form']=='ROW' and (
                    row['header'] not in row['requires'] or len(headers.get(row['header'],[]))!=len(cells))
                    or any(bool(s)!=bool(t) or reading_numbers.TOKEN.findall(s)!=reading_numbers.TOKEN.findall(t)
                           or reading_numbers.currency(s)!=reading_numbers.currency(t)
                           for s,t in zip(cells,row['cells']))):
                blocked.add(pid)
            english=' | '.join(row['cells'])
        # The box is the envelope of the actual inspected views, often the full page.
        # Do not invent line coordinates or use a translated offset as a pixel position.
        l,t,r,b=zip(*(view['box'] for side in row['views'] for view in side))
        shared=dict(proof=proof,seal=source['seal'],renderer=source['renderer'],image=page['image'],
                    locator=row['locator'],passage=pid,result=row['result'],views=row['views'],
                    numbers=row['numbers'],state=row['state'],date_role=row['date_role'],iso=row['iso'],
                    header=row['header'],choice=row['choice'],finance=row['finance'])
        if row.get('source_dates'):
            shared['source_dates']=row['source_dates']
        unit=dict(page['research'],grant=grant,original=original,english=english,cells=cells,
                  box=[min(l),min(t),max(r),max(b)],sequence=i,ordinal=i+1,status='supported',
                  reason='Independently checked original',shared=shared)
        if row['word_joins']:
            unit['word_joins']=row['word_joins']
        unit['id']=digest(unit)
        known[pid]=unit
        requires[pid]=set(row['requires'])
    require(len(known)==len(source['passages']),'Repeated passage ID')
    physical={pid:u['physical'] for pid,u in known.items()}
    for n in selected:
        require(type(n) is int and 1<=n<=len(source['pages']),'Outside reviewed original')
        if n not in physical.values() and not gaps[n]:
            gaps[n].append(f'{n}.uncovered')
    resolved,requests=passage_request.resolve(physical,requires,blocked,gaps,requested_pages=selected)
    ready=resolved.keys()
    result={}
    for n in selected:
        members={k:u for k,u in known.items() if u['physical']==n}
        units={u['id']:u for k,u in members.items() if k in ready}
        needs={u['id']:sorted(known[k]['id'] for k in resolved[pid])
               for pid,u in members.items() if pid in ready}
        withheld=sorted(u['id'] for k,u in members.items() if k not in ready)
        detail=dict(eligible=sorted(units),withheld=withheld,held=sorted(gaps[n]),issues=[],uncovered=[],
                    limitations=[],complete=not (withheld or gaps[n]),shared=proof)
        for request in requests:
            if request['page']==n:
                if request['action']=='request_checked_pages':
                    detail['required_pages']=request['pages']
                else:
                    detail['review_regions']=request['regions']
        if gaps[n]:
            detail['uncertainty']={k:source['uncertainty'][k] for k in gaps[n] if k in source['uncertainty']}
        result[n]=(units,needs,detail)
    return result


def validate_source(root,snapshot,scope,layer,h):
    pages=layer['checked_sources'][h]
    require(pages and pages==sorted(set(pages)) and all(type(n) is int for n in pages),
            'Invalid selected page list')
    source=live(root,snapshot,scope,h)
    require(1<=min(pages)<=max(pages)<=len(source['pages']),'Outside reviewed original')
    expected=project(source,scope['checked_sources'][h]['request']['grant'],pages)
    coverage=layer['coverage'][h]['passages']
    require(coverage=={str(n):item[2] for n,item in expected.items()},'Changed shared coverage')
    actual={k:v for k,v in layer['units'].items() if v['sha']==h}
    units={k:v for group,_,_ in expected.values() for k,v in group.items()}
    require(units==actual and all(layer['requires'][k]==v for _,needs,_ in expected.values()
                                  for k,v in needs.items()),'Changed shared citation or prerequisite')


def check_membership(scope,layer):
    entries=scope.get('checked_sources',{})
    pages=layer.get('checked_sources',{})
    require(set(pages)<=set(entries) and bool(entries)==('checked_sources' in layer)
            and all((h in pages)==bool(layer['coverage'].get(h,{}).get('passages')) for h in entries)
            and all(('shared' in u)==(u['sha'] in pages) and
                    (u['sha'] not in entries or u['sha'] in pages) for u in layer['units'].values()),
            'Unregistered source reading')
    if entries:
        require(not layer['publication_eligible'] and scope['mode']=='target' and not layer['parent'],
                'Private source scope changed')


def validate(c,scope,layer,*,selective=False):
    """Recheck both checked and ordinary sources. Only the filtered view can skip a stale original."""
    check_membership(scope,layer)
    if not scope.get('checked_sources'):
        return
    root=private(Path(c.execute('pragma database_list').fetchone()[2]).parent)
    snapshot=ledger.current(c)
    require(snapshot['city']==4100 and not snapshot.get('catalogue')
            and snapshot['synthetic'] is scope['synthetic'] and snapshot['horizon']==scope['horizon']
            and digest(snapshot)==c.execute('select id from current').fetchone()[0],
            'Different private research boundary')
    current=ledger.source_slice(snapshot)
    prior=ledger.source_slice(json.loads(c.execute('select data from snapshots where id=?',
                                                  (layer['snapshot'],)).fetchone()[0]))
    invalid=set()
    native=defaultdict(dict)
    for u in layer['units'].values():
        if u['sha'] not in layer['checked_sources']:
            # validate_evidence already authenticated every unit. Render each page binding once.
            native[u['sha']][u['physical'],u['image'],u['renderer'],u['grant']]=u
    for h in sorted(layer['checked_sources'].keys()|native.keys()):
        try:
            if h in layer['checked_sources']:
                validate_source(root,snapshot,scope,layer,h)
            else:
                require(h in current and current[h]==prior[h],'Changed source access')
                for u in native[h].values():
                    require(current[h]['grant']==u['grant'],'Changed source access')
                    evidence.verify(root,current[h],u,*evidence.PROCESS)
        except (ValueError,KeyError,OSError,TypeError,subprocess.SubprocessError):
            if not selective:
                raise
            invalid.add(h)
    if not selective:
        require(current==prior and ledger.binding(snapshot,scope['bindings'])==scope['bindings'],
                'Different case inventory')
    return invalid,current!=prior


def current_objects(root,revision):
    """Selective, read-only view. An invalidated case stays closed for reuse and execution."""
    private(root)
    require((root/'research.sqlite3').is_file(),'Missing case')
    with ledger.db(root) as c:
        layer=ledger._reviewed_history(c,revision,CONTRACT)
        scope,state=c.execute('select scope,state from jobs where id=?',(layer['job'],)).fetchone()
        scope=json.loads(scope)
        require(scope.get('checked_sources') and state in ('proposed','invalidated')
                and c.execute("select 1 from history where job=? and stage='proposed' and detail=?",
                              (layer['job'],encode(revision))).fetchone(),'Inactive private case')
        invalid,inventory_changed=validate(c,scope,layer,selective=True)
        graph=layer['objects']
        withdrawn={k for k,x in graph.items() if any(u['sha'] in invalid for u in x['evidence'])
                   or x.get('coverage_scope')=='inventory' and (invalid or inventory_changed)}
        while True:
            more={k for k,x in graph.items() if withdrawn.intersection(x['claims'])}-withdrawn
            if not more:
                break
            withdrawn.update(more)
        return dict(objects={k:x for k,x in graph.items() if k not in withdrawn},
                    withdrawn=sorted(withdrawn),unavailable=sorted(invalid),publication_eligible=False)

