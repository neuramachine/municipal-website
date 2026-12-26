"""Explicit, private handoff. Only the Desk can decide whether an export is current."""
import argparse
from contextlib import closing
from hashlib import sha256
import json
import os
from pathlib import Path
import re
import subprocess
import sys
from zipfile import ZipFile

from inputs import CITY, CODE, NAME, WORK, REFRESH, DOCS, FILES, check, digest, encode, read, ro, sha, stamp
import admission
import workflow
import edition

DESK = REFRESH/'decision_pipeline'
FORMAT = 'decision-desk.verified-source.v1'
RIGHTS = ['resident wording','cited pages','decision catalogue','decision search','private inclusion']
DENIED = ('website_use','resident_display','search','generated_answers','publication','deployment')


def hash_ok(value):
    return isinstance(value,str) and re.fullmatch('[0-9a-f]{64}',value)


class VerifiedExport(dict):
    """The history receipt comes from the live Desk check, never from a transfer field."""
    recovery = None


def validate_export(ref):
    file = Path(ref['file'])
    work = file.parent.parent
    check(file.is_absolute() and file.resolve(strict=True)==file and file.parent.name=='exports'
          and (work/'.single-source').is_file(),'Missing originating workspace')
    raw = file.read_bytes()
    result = subprocess.run([str(DOCS/'.venv/bin/python'),'-B',str(DESK/'decision_history.py'),
                             '--work',str(work),'--file',str(file)],capture_output=True,timeout=120)
    check(result.returncode==0,'Desk validation failed. Check the original, grant, contract and reviews.')
    receipt = json.loads(result.stdout)
    h = sha256(raw).hexdigest()
    check(receipt.get('sha256')==h and file.read_bytes()==raw,'Transfer changed during validation')
    data = json.loads(raw)
    check(file.name==h+'.json' and receipt.get('valid') is True
          and receipt['format']==data['format']==FORMAT and receipt['file']==str(file)
          and receipt['sha256']==h and receipt['synthetic'] is data['synthetic'],'Transfer changed during validation')
    verified = VerifiedExport(data)
    if receipt.get('recovery'):
        proof = receipt['recovery']
        check(data['prior_processing']==dict(binding=proof['binding'],processing_revision=None)
              and hash_ok(proof['proof']),'Different predecessor')
        verified.recovery = proof
    return verified


def contract(data,ref):
    s,v,p = data['source'],data['verification'],data['permissions']
    check(data['format']==FORMAT and data['private'] is True and
          data['municipality']==dict(code=CODE,desk='authority-4100',resident=CITY,name=NAME,he='קצרין')
          and hash_ok(ref['sha']) and ref['sha']==s['sha256'] and ref['doc']==s['doc']=='doc-'+ref['sha'][:20],
          'Wrong source or authority')
    check(p['archive'] in ('review','legacy') and p['restrictions']=='private_register_only' and all(p[k] is False for k in DENIED)
          and all(p[k] is True for k in ('source_review','semantic_processing','evidence_available'))
          and hash_ok(p['authorization_digest']) and p['authorization_digest']==data['created_from']['grant'],
          'Wrong transfer permission scope')
    pages = s['physical_pages']
    check([x['page'] for x in pages]==list(range(1,len(pages)+1)) and pages and
          all(hash_ok(x[k]) for x in pages for k in ('image_sha256','text_sha256','reviewed_english_sha256')),
          'Missing physical evidence')
    items = data['decisions']
    check(items and v['version']=='1.1' and v['workflow']=='english-register' and v['status']=='verified'
          and not v['blocking_issues'] and v['audit']==dict(status='passed',files=1,pages=len(pages),decisions=len(items))
          and all(hash_ok(x) for x in (data['processing_revision'],v['rules'],v['processor'],s['manifest']))
          and data['meeting']['date_context']['role']=='meeting','Incomplete verification')
    checks = v['checks']
    check({'source','page','meeting','item'}<={x['phase'] for x in checks}
          and all(x['result'] in ('confirmed','corrected') and x['initial']!=x['independent']
                  and all(hash_ok(x[k]) for k in ('initial','independent','verdict')) for x in checks),
          'Missing independent review')
    check(len({x['register_id'] for x in items})==len({x['evidence_locator'] for x in items})==len(items),
          'Duplicate register decision')
    for item in items:
        check(hash_ok(item['revision']) and hash_ok(item['evidence_locator']) and item['resident_id'] is None
              and item['proof'] and all(type(x['page']) is int and 0<x['page']<=len(pages)
                  and x['english_quote'].strip() for x in item['proof']),'Invalid decision or page')


class History:
    """Reconcile the packaged resident graph, including sources outside the archive."""
    def __init__(self,base):
        self.base = base
        self.folder = Path(base['path'])
        check(sha(self.folder/'release.json')==base['manifest'],'Wrong parent manifest')
        self.manifest = read(self.folder/'release.json')
        check(self.manifest['preview_only'] and not self.manifest['resident_scope_approved']
              and not self.manifest.get('replay') and not self.manifest.get('decision_admissions'),
              'Expected a verified catalogue proposal')
        self.root = self.folder/'site/resident'
        def load(name):
            check(sha(self.root/name)==self.manifest['files']['resident/'+name],'Stale parent '+name)
            return read(self.root/name)
        self.publishers = load('publishers.json')
        self.citations = dict(self.manifest['citations'])
        self.versions = load('packing-parity.json')['approved_citation_versions']
        self.timeline = t = load('timeline.json')
        self.presentation = p = load('presentation.json')
        self.aliases = load('evidence-aliases.json')
        self.issues = {x['id']:x for x in t['issues']}
        self.records = {}
        episodes = {x['id']:x for x in p['episodes']}
        evidence = {x['id']:x for x in p['evidence']}
        for r in t['records']:
            key = r['id']
            event = t['events'][r['milestone']]
            ep = episodes[key]
            ev = evidence[ep['evidence_ids'][0]]
            doc = self.aliases[ev['id']]
            pub = self.publishers[doc]
            version = pub.get('source_version',{})
            h = pub['sha256']
            original = version.get('publisher_sha256',h)
            pages = ev['physical_pages']
            scope = version.get('publisher_pages')
            check(key not in self.records and event['record']==key and ep['municipality_id']==CITY
                  and h==self.manifest['citations'][doc]==event['source']['sha']==ev['document_sha256']
                  and t['source_copies'][h]==doc and pages and set(pages)==set(event['pages'])
                  and (scope is None or all(0<i<=len(scope) for i in pages)),'Unbound historical decision '+key)
            if old:=version.get('replaces_sha256'):
                replacement = self.versions[old]
                check(replacement['document_id']==doc and replacement['sha256']==h
                      and replacement['provenance']==version,'Wrong historical replacement')
            self.records[key] = dict(doc=doc,sha=h,original=original,scope=scope,pages=pages,
                evidence=ev['id'],historical=ep['document_id'],issue=r['issue'],event=event['id'],
                title=event['heading'],revision=digest([ep,event,ev]),action=event.get('action_locator'))
        check(len(self.records)==len(episodes)==len(p['episodes']),'Historical identity mismatch')

    def match(self,data,item):
        s = data['source']
        h = s['sha256']
        urls = set(s['publisher']['urls'])
        docs,competing = [],[]
        for doc,pub in self.publishers.items():
            v = pub.get('source_version',{})
            if h in (pub['sha256'],v.get('publisher_sha256'),v.get('replaces_sha256')):
                docs.append(doc)
            elif (doc in s['aliases'] or urls.intersection(pub['urls'])
                  or any(digest(u)==s['publisher']['url_digest'] for u in pub['urls'])):
                competing.append(doc)
        same = {k:r for k,r in self.records.items() if r['doc'] in docs or r['original']==h
                or r['historical']=='citizen-document:'+h}
        # An already approved excerpt takes precedence over another listing of its full original.
        limited = {r['doc'] for r in same.values() if r['scope'] and r['original']==h}
        if limited:
            docs = sorted(limited)
        exact = [k for k,v in same.items() if v['action']==item['evidence_locator']]
        hold = ''
        if data['prior_processing'] is not None and not (isinstance(data,VerifiedExport) and data.recovery):
            hold = 'Prior processing needs reconciliation'
        if item['relationships'] or s['review']['other_editions'] or competing:
            hold = 'Review competing editions, correction or predecessor'
        if len(docs)!=1:
            hold = 'Missing or ambiguous website citation'
        citation = None
        pages = sorted({p['page'] for p in item['proof']})
        if len(docs)==1:
            doc = docs[0]
            pub = self.publishers[doc]
            version = pub.get('source_version',{})
            scope = version.get('publisher_pages')
            if pub['sha256']!=self.citations.get(doc) or pub['mime']!='application/pdf' or doc in self.base.get('summary',{}).get('hidden',[]):
                hold = 'Missing or restricted website original'
            elif scope and not set(pages)<=set(scope):
                hold = 'Outside approved citation pages'
            elif version and pub['sha256']!=h and not scope:
                hold = 'Derivative needs independent page mapping'
            elif version and version.get('publisher_sha256',h)!=h:
                hold = 'Use the approved publisher identity'
            else:
                citation = dict(doc=doc,sha=pub['sha256'],pages=[scope.index(p)+1 for p in pages] if scope else pages,
                                scope=scope,url=pub['urls'][0])
        return dict(matches=same,competing=competing,exact=exact,hold=hold,citation=citation,pages=pages)


def placement(history,issue):
    if issue not in history.issues:
        return None
    return digest([history.issues[issue],sorted(k for k,v in history.timeline['events'].items() if v['issue']==issue)])


def validate_copy(row,packet,history,synthetic):
    """External review attests to this exact presentation and issue placement, never a translation as a quote."""
    copy = packet['copy']
    review = packet['review']
    check(packet['identity']==row['identity'] and review['binding']==digest([row['identity'],copy])
          and review['author'].strip() and review['independent'].strip()
          and review['author'].strip().casefold()!=review['independent'].strip().casefold() and review['result']=='confirmed'
          and review['source_checked'] is True and hash_ok(review['evidence_sha256'])
          and review['method'] in (('synthetic_ai',) if synthetic else ('independent_ai','independent_human')),
          'Independent source and wording review required')
    check(set(copy)=={'title','summary','conditions','qualifications','uncertainty','authority','role','outcome',
                      'date_role','source_title','issue','issue_revision','new_issue','identity_resolution','relationship'},
          'Incomplete reviewed presentation')
    for field in ('title','summary','authority','role','outcome','date_role','source_title'):
        check(isinstance(copy[field],str) and re.search('[א-ת]',copy[field]),'Missing reviewed Hebrew '+field)
    item = row['item']
    for field in ('conditions','qualifications','uncertainty'):
        check(isinstance(copy[field],list) and all(isinstance(x,str) and x.strip() and x in copy['summary']
              for x in copy[field]),'Material qualification missing in summary')
    check(len(copy['conditions'])>=sum(f['kind']=='condition' for f in item['facts'])
          and (not item['limitations'] or copy['qualifications'] or copy['uncertainty']),
          'Conditions or limitations not accounted for')
    check(copy['relationship'] is None,'Ambiguous relationship requires review')
    check(copy['issue'] is None or isinstance(copy['issue'],str) and copy['issue'].strip(),'Invalid issue')
    check(copy['new_issue'] is None or copy['issue'] and isinstance(copy['new_issue'],dict)
          and copy['new_issue'],'Invalid new issue')
    match = row['match']
    resolution = copy['identity_resolution']
    if resolution in match['matches']:
        check(not match['exact'] or match['exact']==[resolution],'Conflicting historical identity')
        return resolution
    check(not match['exact'] and resolution=='distinct' and not match['hold'],'Historical identity unresolved')
    issue = copy['issue']
    if issue:
        check(copy['issue_revision']==placement(history,issue),'Changed issue membership needs review')
        new = copy['new_issue']
        if new:
            check(re.fullmatch('katzrin/[a-z0-9-]+',issue) and issue not in history.issues and
                  set(new)=={'title','status','why','affected','gap'} and all(isinstance(x,str) for x in new.values())
                  and new['title'].strip() and new['status'].strip()
                  and review.get('new_issue_approved') is True,'New issue needs its own review')
        else:
            check(issue in history.issues and history.issues[issue]['city']==CITY,'Missing issue')
    return None


def events(db):
    if not db.execute("select 1 from sqlite_master where name='decision_reviews'").fetchone():
        return []
    return [json.loads(x) for x, in db.execute('select value from decision_reviews order by id')]


def append(db,event):
    db.execute('create table if not exists decision_reviews(id integer primary key,value text not null)')
    event.setdefault('at',workflow.now())
    db.execute('insert into decision_reviews(value) values(?)',(encode(event),))


def authorization(log,key):
    approved,active,packet,last = {},None,None,None
    for e in log:
        if e.get('id')!=key:
            continue
        last = e['action']
        if last=='prepare':
            packet = e['packet']
        elif last=='approve':
            check(e['rights']==RIGHTS and e['checked'] is True and packet and e['binding']==digest(packet),
                  'Invalid website grant')
            approved[e['binding']] = digest(e)
        elif last=='include':
            check(e['binding'] in approved and e['binding']==digest(packet),'No active website grant')
            active = (packet,approved[e['binding']])
        elif last in ('withdraw','revoke','hold'):
            active = None
            if last!='withdraw':
                approved.clear()
    return packet,approved,active,last


class Register:
    """One deliberately selected transfer at a time. No discovery by scanning Desk directories."""
    synthetic = False

    def load(self,ref):
        data = validate_export(ref)
        check(data['synthetic'] is self.synthetic,'Synthetic transfer forbidden in the genuine importer')
        contract(data,ref)
        return data

    def original(self,ref):
        return admission.original(ref['doc'],ref['sha'])

    def history(self,base):
        return History(base)

    def inspect(self,ref,reviewer,reason):
        check(reviewer.strip() and reason.strip(),'Private inspection authorization required')
        data = self.load(ref)
        check(sha(self.original(ref))==ref['sha'] and sha(Path(ref['file']))==Path(ref['file']).stem,'Changed original or transfer')
        with workflow.exclusive(),closing(workflow.database()) as db,db:
            prior = events(db)
            entry = dict(action='inspect',ref=ref,reviewer=reviewer,reason=reason,
                         transfer=Path(ref['file']).stem,revision=data['processing_revision'])
            if data.recovery:
                entry['recovery']=data.recovery
            if prior:
                check(prior[0]['ref']==ref and prior[0]['transfer']==entry['transfer'],'Separate selection required')
            else:
                append(db,entry)
        return [x['register_id'] for x in data['decisions']]

    def rows(self,log,history):
        first = log[0]
        ref = first['ref']
        data = self.load(ref)
        check(first.get('recovery')==data.recovery,'Predecessor evidence changed since inspection')
        check(first['action']=='inspect' and first['transfer']==Path(ref['file']).stem==sha(Path(ref['file'])) and
              first['revision']==data['processing_revision'] and sha(self.original(ref))==ref['sha'],
              'Selection changed since inspection')
        rows = []
        for item in data['decisions']:
            key = item['register_id']
            m = history.match(data,item)
            citation = m['citation']
            issue = None
            identity = dict(register=key,revision=item['revision'],processing=data['processing_revision'],
                            source=ref['sha'],doc=ref['doc'],pages=m['pages'],citation=citation,
                            transfer=first['transfer'],evidence=item['evidence_locator'],
                            reconciliation=digest([m['matches'],m['competing']]))
            if data.recovery:
                identity['predecessor_proof']=data.recovery['proof']
            packet,approved,active,last = authorization(log,key)
            resident = 'desk-'+digest([CITY,ref['sha'],item['evidence_locator']])[:24]
            row = dict(id=key,identity=identity,resident=resident,match=m,item=item,meeting=data['meeting'],
                       synthetic=self.synthetic,review=data['verification']['method'],active=None,copy=None,
                       grant=None,actions=[],state='awaiting editorial preparation',impact=[],previous=None)
            if data['prior_processing'] is not None:
                row['predecessor']=dict(binding=data['prior_processing']['binding'], recovered=bool(data.recovery))
            if m['matches']:
                row['state']='possible duplicate'
                row['resident']=m['exact'][0] if len(m['exact'])==1 else None
            if m['hold']:
                row['state']=m['hold']
            if packet:
                existing = validate_copy(row,packet,history,self.synthetic)
                row.update(copy=packet['copy'],editorial=digest(packet),review=packet['review']['method'],resident=resident)
                issue = packet['copy']['issue']
                if existing:
                    row.update(resident=existing,state='existing decision')
                elif not issue:
                    row.update(state='awaiting issue assignment')
                else:
                    binding = digest(packet)
                    permitted = approved.get(binding)
                    row.update(state='ready for inclusion' if permitted else 'awaiting website authorization',
                               actions=['include','revoke'] if permitted else ['approve','hold'])
                    if active:
                        old,grant = active
                        check(not validate_copy(row,old,history,self.synthetic) and not m['hold']
                              and grant==approved.get(digest(old)),'Invalidated decision')
                        row.update(active=old['copy'],grant=grant,active_revision=digest(old))
                        if old==packet:
                            row.update(state='included',actions=['withdraw','revoke'])
                        else:
                            row['actions']+=['withdraw']+([] if permitted else ['revoke'])
                    if last in ('withdraw','revoke','hold'):
                        row['state']={'withdraw':'withdrawn','revoke':'revoked','hold':'held'}[last]
                    if issue in history.issues:
                        related = {e['id'] for e in history.timeline['events'].values() if e['issue']==issue}
                        row['impact']=[q['id'] for q in history.timeline['questions'] if q['issue']==issue or related.intersection(q['citations'])]
                previous = [e['binding'] for e in log if e.get('id')==key and e['action']=='include']
                earlier = [e['packet']['copy'] for e in log if e.get('id')==key and e['action']=='prepare'
                           and digest(e['packet']) in previous and digest(e['packet'])!=digest(packet)]
                row['previous'] = earlier[-1] if earlier else None
            row['permission']='approved' if packet and digest(packet) in approved else 'not granted'
            if active:
                row['permission']='active' if active[0]==packet else row['permission']+' for draft, previous revision active'
            row['token'] = digest([first['transfer'],key,len(log),row.get('editorial'),row['state']])
            rows.append(row)
        return rows

    def prepare(self,base,packet):
        with workflow.exclusive(),closing(workflow.database()) as db,db:
            log = events(db)
            hist = self.history(base)
            rows = self.rows(log,hist)
            key = packet['identity']['register']
            row = next(r for r in rows if r['id']==key)
            existing = validate_copy(row,packet,hist,self.synthetic)
            check(not row['active'] or (not existing and packet['copy']['issue']),'Withdraw before unlinking')
            append(db,dict(action='prepare',id=key,packet=packet))

    def action(self,rows,req):
        row = next((r for r in rows if r['id']==req.get('id')),None)
        check(row and req['token']==row['token'] and req['action'] in row['actions'],'Stale decision action')
        check(req['reviewer'].strip() and req['reason'].strip(),'Reviewer and reason required')
        entry = dict(id=row['id'],action=req['action'],binding=row['editorial'],
                     reviewer=req['reviewer'],reason=req['reason'])
        if req['action']=='approve':
            check(req.get('checked') is True and req.get('rights')==RIGHTS,'Explicit decision rights required')
            entry.update(checked=True,rights=RIGHTS)
        return entry

    def evidence(self,key,number):
        with ro(WORK/'updates.sqlite3') as db:
            log = events(db)
        ref = log[0]['ref']
        data = self.load(ref)
        item = next(i for i in data['decisions'] if i['register_id']==key)
        check(number in [x['page'] for x in item['proof']] and sha(Path(ref['file']))==log[0]['transfer'],
              'Unapproved evidence page')
        import pymupdf
        result=latest()
        history=self.history(result['candidate'] or result['retained'])
        match=history.match(data,item)
        citation=match['citation']
        limited=[r for r in match['matches'].values() if r['scope']]
        if limited:
            check(citation and citation['scope'] and number in citation['scope'],'Restricted citation')
            with ZipFile(history.root/'official-sources.zip') as archive:
                raw=archive.read(citation['doc']+'.pdf')
            check(sha256(raw).hexdigest()==citation['sha'],'Changed limited citation')
            number=citation['scope'].index(number)+1
        else:
            raw = self.original(ref).read_bytes()
            check(sha256(raw).hexdigest()==ref['sha'],'Wrong original')
        with pymupdf.open(stream=raw,filetype='pdf') as pdf:
            return pdf[number-1].get_pixmap(matrix=pymupdf.Matrix(1.5,1.5),alpha=False).tobytes('png')

    def supplement(self,history):
        return None

    def source_current(self,log):
        first=log[0]
        ref=first['ref']
        data=self.load(ref)
        check(first.get('recovery')==data.recovery,'Predecessor no longer verified')
        check(sha(Path(ref['file']))==first['transfer']==Path(ref['file']).stem
              and sha(self.original(ref))==ref['sha'],'Transfer or original unavailable')

    def update(self,result,req=None):
        """Layer explicitly reviewed decisions over a completed catalogue scan. Never edit its processing receipt."""
        import decision_edition as builder
        with workflow.exclusive(),closing(workflow.database()) as db:
            log = events(db)
            if not log:
                check(not req,'No verified selection')
                return result
            base = result['candidate'] or result['retained']
            hist = self.history(base)
            try:
                self.source_current(log)
            except (OSError,ValueError,KeyError,TypeError,subprocess.SubprocessError):
                # Do not display a stale transfer, even as an operator preview.
                with db:
                    for key in {e['id'] for e in log if 'id' in e}:
                        _,approved,active,_=authorization(log,key)
                        if approved or active:
                            append(db,dict(id=key,action='revoke',reviewer='Website Updates',
                                           reason='Originating verification or source invalidated'))
                return dict(result,decision_problem='Transfer invalidated. Review the current Desk authorization and evidence.')
            rows = self.rows(log,hist)
            entry = self.action(rows,req) if req else None
            if entry:
                entry['at']=workflow.now()
                log.append(entry)
                if entry['action'] in ('withdraw','revoke','hold'):
                    # A withdrawal takes effect even if rebuilding the remaining set fails.
                    with db:
                        append(db,entry)
                    entry=None
                rows = self.rows(log,hist)
            selected = [r for r in rows if r['active']]
            binding = builder.bindings(selected)
            key = digest([base['manifest'],binding,sha(Path(__file__)),sha(Path(builder.__file__)),
                          sha(Path(edition.__file__))])
            output = dict(result,decisions=rows,decision_rights=RIGHTS,decision_base=base,checked=workflow.now())
            def current():
                check(sha(hist.folder/'release.json')==base['manifest'],'Parent changed')
                for doc,record in hist.manifest['preview_admissions'].items():
                    admission.verify_selection(doc,record)
                check(builder.bindings(self.rows(log,hist))==binding,'Decision changed during build')
            cached = db.execute('select outcome from processing where id=?',(key,)).fetchone()
            candidate = None
            if selected:
                if cached:
                    candidate = json.loads(cached[0])
                    workflow.candidate_ok(candidate)
                    check(read(Path(candidate['path'])/'release.json')['decision_admissions']==binding,'Wrong cached approval')
                else:
                    import secrets
                    folder = WORK/'candidates'/('decisions-'+key[:12]+'-'+secrets.token_hex(4))
                    candidate = builder.build(hist,selected,folder,self.supplement(hist),current)
                output.update(candidate=candidate,reused=bool(cached))
            current()
            with db:
                if entry:
                    append(db,entry)
                if candidate and not cached:
                    db.execute('insert into processing values(?,?,?)',(key,result['scan'],encode(candidate)))
                db.execute('create table if not exists decision_builds(id integer primary key, at text, scan integer, manifest text, selection text)')
                db.execute('insert into decision_builds(at,scan,manifest,selection) values(?,?,?,?)',
                           (workflow.now(),result['scan'],(candidate or base)['manifest'],encode(binding)))
            return output

    def guard(self,manifest,identity):
        """Recheck live grants on every request. Revalidate the Desk whenever its inputs change."""
        from threading import Lock
        check(manifest.get('synthetic') is self.synthetic,'Wrong decision environment')
        database = WORK/'updates.sqlite3'
        with ro(database) as db:
            first = events(db)[0]
            check(db.execute('select 1 from decision_builds where manifest=? and selection=?',
                  (identity,encode(manifest['decision_admissions']))).fetchone(),'Unregistered decision candidate')
        ref = first['ref']
        file = Path(ref['file'])
        work = file.parent.parent
        source = self.original(ref)
        lock = Lock()
        previous = None
        def token():
            paths = [file,source,work/'.single-source',work/'desk.sqlite3',database]
            if first.get('recovery'):
                prior=Path(first['recovery']['workspace'])
                paths.extend([prior,prior/'.single-source',prior/'desk.sqlite3'])
                for name in ('pages','packets'):
                    paths.extend(sorted(p for p in (prior/name).rglob('*') if p.is_file()))
            paths.extend(sorted(p for p in DESK.glob('*.py')))
            for name in ('pages','packets'):
                paths.extend(sorted(p for p in (work/name).rglob('*') if p.is_file()))
            paths.extend([DESK/'taxonomy.json',*self.watch(ref)])
            for path in list(paths):
                if path.suffix=='.sqlite3' and any(Path(str(path)+suffix).exists() for suffix in ('-journal','-wal')):
                    paths.extend(p for p in path.parent.glob(path.name+'-*') if not p.name.endswith('-shm'))
            return [stamp(p) for p in paths]
        def allowed():
            nonlocal previous
            try:
                with lock:
                    state = token()
                    if state!=previous:
                        data = self.load(ref)
                        check(first.get('recovery')==data.recovery and
                              (data['prior_processing'] is None or data.recovery),'Prior processing changed')
                        check(sha(file)==first['transfer'] and sha(source)==ref['sha'],'Source changed')
                        with ro(database) as db:
                            log = events(db)
                        for k,b in manifest['decision_admissions'].items():
                            _,_,active,_ = authorization(log,k)
                            check(b['identity'].get('predecessor_proof')==(data.recovery or {}).get('proof'),
                                  'Prior processing proof mismatch')
                            check(active and active[1]==b['grant'] and digest(active[0])==b['revision']
                                and active[0]['identity']==b['identity'] and b['identity']['processing']==data['processing_revision'],
                                'Inactive decision')
                        check(state==token(),'Source changed during revalidation')
                        previous=state
                return True
            except Exception:
                return False
        return allowed

    def watch(self,ref):
        return [DOCS/'runs/decision-selections'/self.selection_key(ref), FILES[0], FILES[1], FILES[3], FILES[4]]

    def selection_key(self,ref):
        return digest(['authority-4100',ref['sha']])[:24]


def latest():
    with ro(WORK/'updates.sqlite3') as db:
        return json.loads(db.execute("select result from scans where status='complete' order by id desc limit 1").fetchone()[0])


def main():
    os.umask(0o077)
    parser=argparse.ArgumentParser(description=__doc__)
    cmd=parser.add_subparsers(dest='action',required=True)
    inspect=cmd.add_parser('inspect')
    for key in ('file','doc','sha','reviewer','reason'):
        inspect.add_argument('--'+key,required=True)
    inspect.add_argument('--authorize-private-inspection',action='store_true',required=True)
    cmd.add_parser('identities')
    cmd.add_parser('binding').add_argument('draft',type=Path)
    prepare=cmd.add_parser('prepare')
    prepare.add_argument('packet',type=Path)
    prepare.add_argument('--evidence',type=Path,required=True)
    args=parser.parse_args()
    reg=Register()
    if args.action=='inspect':
        print(reg.inspect(dict(file=args.file,doc=args.doc,sha=args.sha),args.reviewer,args.reason))
        return
    result=latest()
    base=result['candidate'] or result['retained']
    if args.action=='prepare':
        packet=read(args.packet)
        check(sha(args.evidence)==packet['review']['evidence_sha256'],'Wrong independent review evidence')
        reg.prepare(base,packet)
    elif args.action=='binding':
        draft=read(args.draft)
        copy=draft['copy']
        copy['issue_revision']=placement(reg.history(base),copy['issue'])
        print(encode(dict(identity=draft['identity'],copy=copy,binding=digest([draft['identity'],copy]))))
    else:
        with ro(WORK/'updates.sqlite3') as db:
            rows=reg.rows(events(db),reg.history(base))
        print(encode([r['identity'] for r in rows]))


if __name__=='__main__':
    main()
