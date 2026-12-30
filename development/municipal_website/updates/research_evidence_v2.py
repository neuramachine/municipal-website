"""Private resident evidence /2. Use a trusted pin and a live, guarded Reader."""
from collections import defaultdict
from copy import deepcopy
from pathlib import Path

import research_evidence as v1
from inputs import WORK, CODE, check, digest, read, sha, stamp

FORMAT='resident-evidence/2'
ROOTS=v1.ROOTS+('reading-set',)


def positions(anchors,answers):
    """Proofs name a reviewed version and literal text. Never align by similarity."""
    out=[]
    for a in anchors:
        item=answers.get(a['review'])
        if not item or a['field'] not in v1.reusable.FIELDS or not a['span'].strip():
            return None
        field,span=item[a['field']],a['span']
        if 'start' in a:
            start=a['start']
        else:
            start=field.find(span)
            if field.find(span,start+1)!=-1:
                return None
        if (type(start)!=int or start<0 or field[start:start+len(span)]!=span or
                a.get('version',item['version'])!=item['version']):
            return None
        out.append(dict(review=a['review'],version=item['version'],field=a['field'],
                        start=start,end=start+len(span),span_digest=digest(span)))
    return out


def project(studies,levels,*,lookup=False,archive=()):
    """Archive is context only. Never mix earlier decisions or competing answer versions."""
    live=deepcopy(studies)
    floor=1 if lookup else 2
    current_pages=set()
    unresolved={h for s in live for h in s['unassigned']}
    extras={}
    def level(p):
        return min(levels.get(digest(page),0) for page in p['pages'])
    for study in live:
        for g in study['groups']:
            current_pages.update(digest(p) for v in g['checked'].values() for p in v['pages'])
            for key,record in g['assertions'].items():
                f=record['finding']
                mapped=positions(f['anchors'],g['answers'])
                refs={p for role in v1.reusable.ROLES for p in f[role]}
                for gap in f['gaps']:
                    if 'examined' not in gap:
                        continue  # Legacy gap, no extra scope implied.
                    if (not gap.get('scope','').strip() or not gap['resolve'].strip()
                            or not gap['examined'] or not set(gap['examined'])<=refs & g['checked'].keys()):
                        mapped=None
                        break
                    gap['examined']=['checked-passage:'+digest({x:g['checked'][k][x]
                                     for x in v1.FACT_FIELDS}) for k in gap['examined']]
                releases=[]
                if mapped is not None:
                    for a in mapped:
                        ans=g['answers'][a['review']]
                        refs=[g['checked'][p] for p in ans['passages']]
                        allowed=min((level(v) for v in refs),default=0)
                        if not allowed or any(p['sha'] in study['unassigned'] for v in refs for p in v['pages']):
                            mapped=None
                            break
                        if allowed>=floor:
                            releases.append((a,'research-answer:'+ans['question_id']))
                        elif not record.get('standalone'):
                            mapped=None
                            break
                if mapped is None:
                    # Keep an invalid reference invalid, including its transitive dependents.
                    f['direct']=[]
                    continue
                ident=digest([study['binding']['case'],g['number'],key])
                extras['assertion:'+ident]=(releases,record.get('semantics',{}))
                f['anchors']=[]
    rows,log=v1.project(live,levels,lookup=lookup)
    for k,(spans,details) in extras.items():
        if k not in rows:
            continue
        row=rows[k]
        deps=list(row['dependencies'])
        for a,qid in spans:
            check(qid in rows and rows[qid]['payload']['version']==a['version'],'Stale mapped answer')
            deps.append(qid)
        payload=dict(row['payload'],anchors=[a for a,_ in spans])
        if details:
            payload['semantics']=details
        _,rows[k]=v1.inventory.entry(row['kind'],row['id'],row['origin'],payload,row['uses'],deps)
    # A reading set is a navigation root, never a fact or an answer. Keep all checked
    # context on this original together. Reject partial grants and unresolved documents.
    for i,study in enumerate([*studies,*archive]):
        previous=i>=len(studies)
        bundles=defaultdict(dict)
        for g in study['groups']:
            for p in g['checked'].values():
                h,={page['sha'] for page in p['pages']}
                ident=digest({k:p[k] for k in v1.FACT_FIELDS})
                bundles[h][ident]=p
        for h,bundle in bundles.items():
            if h in unresolved or h in study['unassigned'] or any(level(p)<floor for p in bundle.values()):
                continue
            if previous:
                # Only add older readings carrying genuinely additional physical pages.
                # Existing page identity includes the grant, image, PDF and renderer.
                bundle={k:p for k,p in bundle.items()
                        if any(digest(pg) not in current_pages for pg in p['pages'])}
                if not bundle:
                    continue
                current_pages.update(digest(pg) for p in bundle.values() for pg in p['pages'])
            check(all(p['english'].strip() and p['original'].strip() and p['review']
                      for p in bundle.values()),'Missing checked passage')
            refs=[]
            for ident,p in bundle.items():
                payload=dict(original_digest=digest(p['original']),**{k:p[k] for k in v1.FACT_FIELDS if k!='original'})
                k,row=v1.inventory.entry('checked-passage',ident,'independent_translation',payload,v1.USES)
                check(rows.setdefault(k,row)==row,'Incompatible checked versions')
                refs.append(k)
            job=study['binding']['key']
            v1.inventory.add(rows,'reading-set',digest([job,h]),'checked_source_context',
                dict(sha=h,job=job,passages=sorted(refs),scope='checked excerpts only',
                     complete=False,municipal_conclusion=False,earlier_review=previous),v1.USES,refs)
    for e in log['passages']:
        if e['disposition']=='withheld' and 'checked-passage:'+e['fact'] in rows:
            e['disposition']='context'
    check(all(set(r['dependencies'])<=rows.keys() for r in rows.values()),'Broken dependency')
    return rows,log


def _reviews(proofs):
    watched={}
    for name,value in proofs.items():
        p=Path(name)
        check(p.is_relative_to(WORK) and p.resolve()==p,'Nonlocal proof')
        watched[p]=stamp(v1.permit.private(p))
        check(sha(p)==value,'Changed supplementary review')
    def guard():
        check(all(not p.is_symlink() and stamp(p)==s for p,s in watched.items()),'Changed review')
    return guard


def stage(root,studies,history,*,archive=(),proofs=None,previous=None):
    """Trusted producer only. Opens the current source guards again on every read."""
    check(root.is_relative_to(WORK) and root.resolve()==root and root.name=='candidate'
          and root.parent.name.startswith('research-evidence-v2') and root.parent.parent==WORK,
          'Use a separate private v2 destination')
    check(studies and len({s['binding']['case'] for s in studies})==len(studies),'Competing editions')
    all_studies=[*studies,*archive]
    for s in all_studies:
        check(s['verified']==digest({k:v for k,v in s.items() if k!='verified'}),'Changed producer payload')
    verify=_reviews(proofs or {})
    levels,guard=v1.access(all_studies,history)
    projections={}
    for mode in ('lookup','local'):
        rows,account=project(studies,levels,lookup=mode=='lookup',archive=archive)
        projections[mode]=dict(rows=rows,account=account)
    bindings=[dict(binding=s['binding'],groups=[dict(checked={
        k:dict(pages=v['pages']) for k,v in g['checked'].items()}) for g in s['groups']]) for s in all_studies]
    data=dict(format=FORMAT,code=CODE,publication=False,parent=v1._pin(history),proofs=proofs or {},
              studies=bindings,levels=levels,projections=projections)
    head=root/'evidence-head.json'
    with v1.state.lock(v1.state.private_folder(root)):
        old=read(v1.permit.private(head))['pin'] if head.exists() else None
        pin=digest(data)
        check(old in (previous,pin),'Another v2 evidence version is current')
        verify()
        guard()
        v1.intake.save(root,'versions',data)
        verify()
        guard()
        if old!=pin:
            v1.intake.put(root,head.name,dict(pin=pin),replace=True)
    return pin


class View(v1.View):
    """Same inventory, delta, mappings and historical methods. Lookup is never an inference grant."""
    def __init__(self,root,pin,history,*,lookup=False):
        head=v1.permit.private(root/'evidence-head.json')
        start=stamp(head)
        check(read(head)==dict(pin=pin),'Superseded evidence version')
        data=v1.intake.load(root,'versions',pin)
        path=v1.permit.private(root/'versions'/(pin+'.json'))
        before=stamp(path)
        check(sha(path)==pin and data['format']==FORMAT and data['code']==CODE
              and not data['publication'] and data['parent']==v1._pin(history),'Wrong evidence version')
        verify=_reviews(data['proofs'])
        levels,watch=v1.access(data['studies'],history)
        check(levels==data['levels'],'Page access changed. Rebuild the private handoff.')
        def guard():
            verify()
            watch()
            check(not head.is_symlink() and stamp(head)==start and not path.is_symlink()
                  and stamp(path)==before,'Changed evidence handoff')
        self.guard=guard
        self.mode='lookup' if lookup else 'local'
        self._history=history
        self._rows=data['projections'][self.mode]['rows']
        guard()

    def bundle(self,key):
        self.guard()
        if key in self._rows and self._rows[key]['kind']=='reading-set':
            row=self._rows[key]
            records={i:deepcopy(self._rows[i]) for i in [key,*row['dependencies']]}
            self.guard()
            return dict(root=key,mode=self.mode,records=records,quotations=False,publication=False)
        result=super().bundle(key)
        # A retrospective copy mapping must not be interpreted apart from its answer.
        for record in tuple(result['records'].values()):
            if record['payload'].get('semantics',{}).get('scope')=='within reviewed answer':
                parent,=[i for i in record['dependencies'] if self._rows[i]['kind']=='research-answer']
                result['records'].update(super().bundle(parent)['records'])
        self.guard()
        return result
