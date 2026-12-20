"""Audit the two prepared samples against local originals and read-only historical evidence."""
from collections import Counter
import json
import ledger as L
from . import evidence as E, store as S, workflow as W, report, history, contract as C


def check_packet(p):
    import pymupdf
    W.recheck(p)
    i=p['bound']['id']
    item,_=E.origin(i)
    path=L.original(item)
    sections=p['sections']
    L.require(sorted(k for s in sections.values() for k in s['keys'])==sorted(p['atoms']),
              'Repeated or unassigned structural unit')
    assigned=[ref for s in sections.values() for ref in C.refs(p,s)]
    L.require(sorted(assigned)==sorted([*p['spans'],*p['images']]),'Unassigned evidence')
    known=set(assigned)
    L.require(all(r in known for s in sections.values() for r in s['context']),'Broken context')
    L.require(sum(s['metadata'] for s in sections.values())==1,'Invalid metadata scope')
    if p['format']=='.pdf':
        with pymupdf.open(path,filetype='pdf') as pdf:
            c=p['coverage']
            L.require(len(pdf)==c['units'],'Physical page count changed')
            pages={n:[] for n in range(1,len(pdf)+1)}
            for s in sections.values():
                for key in s['keys']:
                    a=p['atoms'][key]
                    pages[a['unit']].extend(a['refs'])
            margins={}
            for n,refs in pages.items():
                L.require(refs,'Unassigned physical page')
                image=f'p{n}.image'
                if str(n) in c['flags']:
                    L.require(image in refs,'Missing required visual route')
                if image in refs:
                    L.require(p['images'][image]==dict(page=n),'Wrong render binding')
                    continue
                # Count all nonspace characters against the source layer. This does
                # not attest to reading order or any meaning ascribed to a passage.
                page=pdf[n-1]
                src=page.get_text()
                sent=''.join(p['spans'][r] for r in refs)
                # Margin positions belong to the locally reconstructed reading order.
                # Prove each removed margin equals an earlier one, then add it back
                # before comparing with the original unmodified PDF character layer.
                lines=E.process.pdf_text(page,src).strip().splitlines()
                for j,line in enumerate(lines,1):
                    key=f'p{n}:line{j}'
                    repeat=c['repeated_margins'].get(key)
                    if repeat:
                        L.require(margins[repeat]==line,'Changed repeated margin')
                        sent+=line
                    elif j<=2 or j>=len(lines)-1:
                        margins[key]=line
                L.require(Counter(''.join(src.split()))==Counter(''.join(sent.split())),
                          f'Content mismatch {i} physical page {n}')
    return str(path)


def audit(db,ids):
    L.require(db.execute('PRAGMA integrity_check').fetchone()[0]=='ok' and
              not db.execute('PRAGMA foreign_key_check').fetchall(),'Database integrity failure')
    L.require(not db.execute('SELECT 1 FROM jobs').fetchone() and S.setting(db,'limit') is None,
              'Offline check is only for an unsent sample')
    summary=report.report(db)
    L.require(set(ids)=={r['id'] for r in summary['documents']},'Sample changed')
    totals=Counter()
    for r in summary['documents']:
        i=r['id']
        if r['state']=='blocked':
            info=S.setting(db,'blocked/'+str(i))
            if info:
                r['sha']=info['bound']['sha']
                r['city']=info['bound']['city']
            continue
        p=S.packet(db,i)
        r['original']=check_packet(p)
        rows=db.execute("SELECT * FROM requests WHERE doc=? AND state='queued'",(i,)).fetchall()
        if r['state']=='deferred':
            L.require(not rows,'Deferred document queued')
            continue
        L.require({x['section'] for x in rows}==set(p['sections']),'Request plan incomplete')
        for row in rows:
            sid=row['section']
            a=W.message(db,i,'initial',sid)
            b=C.body(p,'independent',{'initial':'INJECTED_TEST_ANSWER'},S.setting(db,'config'),sid)
            L.require(a['input']==b['input'] and 'INJECTED_TEST_ANSWER' not in L.encode(b),'Blind read changed')
            L.require(W.identity(db,i,'initial',a,sid)==row['id'],'Request identity changed')
        totals.update(documents=1,sections=len(rows),structural_units=len(p['atoms']),
                      visual_routes=len(p['images']),pdf_pages=p['coverage']['units'] if p['format']=='.pdf' else 0,
                      fresh_proofs=int(p['proof_needed']))
    summary['planned_only']=dict(totals)
    return summary


def run(holdout):
    saved=history.replay()
    with S.open_pilot() as db:
        candidate=audit(db,E.PILOT)
    with S.open_pilot('holdout') as db:
        sample=audit(db,holdout)
    prior=saved['documents']
    for r in candidate['documents']:
        if prior[r['id']].get('sha'):
            L.require(prior[r['id']]['sha']==r['sha'],'Different pilot original')
    for field in ('sha','city','id'):
        L.require(not {r[field] for r in sample['documents']} & {r[field] for r in candidate['documents']},
                  'Holdout overlaps diagnostic by '+field)
    return dict(historical=saved,diagnostic=candidate,holdout=sample,
                original_gaps=dict(missing_views=sum(len(r.get('gaps',[])) for r in prior.values()),
                  omitted_passages=sum(r.get('omitted',0) for r in prior.values())),
                limits='Offline structure and receipt checks only. Historical ratings are AI assessments. No new source labels or inference.' )
