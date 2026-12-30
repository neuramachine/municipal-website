"""Read-only search preview and replay of saved Low evidence. Never dispatch or index."""
from collections import Counter
import re
import ledger as L
from . import contract as C, document as D, fidelity_review as F, paragraph_check as P, workflow as W, text_recovery


def page_preview(p,proof,query=None):
    """Private evidence viewer, independent of classification or decision approval."""
    W.recheck(p)
    b=p['bound']
    original=L.original(W.E.origin(b['id'])[0])
    L.require(L.digest(original)==b['sha'],'Original changed before page preview')
    states=text_recovery.page_states(p,proof)
    parts=text_recovery.passages(p,proof)
    if query is not None:
        term=' '.join(query.split()).casefold()
        L.require(term,'Empty search')
        parts=[v for v in parts if term in ' '.join(v['text'].split()).casefold()]
    return dict(id=b['id'],sha=b['sha'],original=str(original),pages=states,passages=parts,
                publication_authorized=False,decision_extraction_authorized=False)


def passages(p,result):
    """Use only verified excerpts or corroborated literals from an already indexed PDF."""
    gate=result['gates'].get('context_search',{}).get('state')
    if gate not in ('verified_excerpts','partial_excerpts','existing_index'):
        return []
    W.recheck(p)
    b=p['bound']
    L.require((b['id'],b['sha'])==(result['id'],result['sha256'])
              and result['classification'] in ('verified','context_only')
              and result['label']['decision']=='retain'
              and (gate=='partial_excerpts' or not result['gates']['searchable_text']['issues']),
              'Unverified context')
    if gate=='partial_excerpts':
        L.require(result['gates']['searchable_text']['state']=='partial' and not result['proof']['accept'],
                  'Invalid partial proof')
        return text_recovery.passages(p,result['proof'])
    if gate=='verified_excerpts':
        proof=result['proof']
        L.require(p['proof_needed'] and proof and proof['accept'],'Missing excerpt proof')
        if 'passage_plan' in p:
            return text_recovery.passages(p,proof)
        return [dict(source=k,text=v) for k,v in text_recovery.effective_excerpts(p,proof).items()]
    if p['format']!='.pdf':
        return []
    # Existing archive status does not certify any transcription. Check each quoted
    # string against the original page, including exact digits and punctuation.
    import process
    import pymupdf
    path=L.original(W.E.origin(b['id'])[0])
    L.require(not p['proof_needed'] and b['archive'] and b['archive_info']['text_pages']
              and L.digest(path)==b['sha'],'Archive or original changed')
    pages={ref:atom['unit'] for atom in p['atoms'].values() for ref in atom['refs']}
    found=[]
    seen=set()
    with pymupdf.open(path,filetype='pdf') as pdf:
        for claim in result['claims'].values():
            src,q=claim['source'],claim['quote']
            other=claim.get('corroboration',{})
            if (src not in pages or other.get('source')!=src or other.get('quote')!=q
                    or (src,q) in seen or not q.strip()):
                continue
            seen.add((src,q))
            n=pages[src]
            page=pdf[n-1]
            text=' '.join(process.pdf_text(page,page.get_text()).split())
            literal=' '.join(q.split())
            if (text.count(literal)==1 and re.search(r'(?<!\w)'+re.escape(literal)+r'(?!\w)',text)
                    and (src in p['images'] or q in p['spans'][src])):
                found.append(dict(source=src,page=n,text=q))
    L.require(L.digest(path)==b['sha'],'Original changed during preview')
    return found


def search(documents,query):
    """Search the isolated preview. Never return inferred fields or action dates."""
    term=' '.join(query.split()).casefold()
    L.require(term,'Empty query')
    return [dict(id=d['id'],sha=d['sha'],original=d['original'],**v)
            for d in documents if d['gates']['context_search']['state'] in ('verified_excerpts','partial_excerpts','existing_index')
            for v in d['passages'] if term in ' '.join(v['text'].split()).casefold()]


def recovered_rows(p,prior):
    """Apply the independently bound one-paragraph receipt only to its failed row."""
    scoped=F.failed_paragraph(p,prior)
    receipt=P.receipt()
    key,=scoped['excerpts']
    saved=next(d for d in L.read(P.PLAN)['documents'] if d['id']==receipt['id'])
    L.require(prior['proof']==saved['prior_proof'],'Changed original proof observations')
    rows=prior['proof']['observations']
    body=C.body(scoped,'proof',{},W.models(),render=True)
    L.require(receipt==L.read(F.ROOT/'proof.json') and receipt['input_sha256']==C.digest(body)
              and receipt['paragraph']==key and receipt['id']==prior['id'] and receipt['sha']==prior['sha256']
              and receipt['previous']==rows[key] and receipt['source']==p['word_evidence'][key]
              and receipt['answer']['finding'] in ('faithful','format_only')
              and all(p['word_evidence'].get(k,{}).get('printed') and p['word_evidence'][k]['xml']==text
                      for k,text in p['excerpts'].items()),'Proof recovery not bound to these excerpts')
    combined={**rows,key:receipt['answer']}
    C.check(combined,C.proof_schema(p))
    return combined


def replay():
    previous=L.read(F.PREVIOUS)
    L.require(F.H.replay()==previous,'Historical results changed')
    impact=previous['impact']
    docs=[]
    for old,p,answers,prior,path in F.cases():
        i=p['bound']['id']
        earlier=next(d for d in previous['documents'] if d['id']==i)
        before=C.digest(answers)
        r=earlier['result']
        scope='historical hold'
        recovery=None
        if old['profile']==D.ROUTED:
            scope='same adjudication inputs'
            reads=dict(answers)
            failures=[]
            if i==impact['id']:
                sid=impact['section']
                a=answers[sid]
                L.require(C.body(old,'adjudicate',a,W.models(),sid,impact_only=True)==
                          C.body(p,'adjudicate',a,W.models(),sid,impact_only=True),'Impact changed')
                reads[sid]=dict(a,adjudicate={**a['adjudicate'],**impact['answer']})
            for sid in p['sections']:
                a=reads[sid]
                if 'adjudicate' in a and C.body(old,'adjudicate',a,W.models(),sid)!=C.body(p,'adjudicate',a,W.models(),sid):
                    # Even an unchanged cN name may now describe different evidence.
                    reads[sid]={k:a[k] for k in C.READS}
                    scope='readers only for changed alternatives'
            if i==P.DOC:
                L.require(answers['document']['proof']==prior['proof']['observations'],'Proof readings changed')
                reads['document']=dict(proof=recovered_rows(p,prior))
                recovery=str(F.ROOT/'proof.json')
            elif p['proof_needed'] and p.get('proof_focus'):
                L.require(prior['proof'] and not prior['proof']['accept'],'Do not repeat a successful proof')
                reads.pop('document',None)
                failures.append(('document','proof','Failed original proof retained. New spot checks not run.'))
            r=C.resolve(p,reads,failures=failures)
            if scope=='same adjudication inputs':
                L.require(all(r[k]==earlier['result'][k] for k in ('claims','disputed','coverage')),
                          'Changed classification evidence')
        else:
            L.require(r['state']=='held','Unexpected historical release')
        L.require(C.digest(answers)==before and not r['merge_authorized'] and not r['decision_extraction_authorized']
                  and not r['gates']['searchable_text']['publication_authorized'],'Changed evidence or release')
        gates=dict(r['gates'])
        gates.setdefault('context_search',dict(state='held',publication_authorized=False))
        gates.setdefault('governing_date',dict(state=D.date_state(False,r['date_context'],r['audit'])))
        gates.setdefault('archive',dict(state=r['state'],merge_authorized=False))
        docs.append(dict(id=i,city=p['bound']['city'],sha=p['bound']['sha'],original=earlier['original'],
                         ledger=str(path),scope=scope,gates=gates,passages=passages(p,r),
                         issues=r['issues'],date_notes=r['date_notes'],date_context=r['date_context'],
                         date_gate_passed=r['date_gate_passed'],proof=r['proof'] or prior['proof'],
                         recovery=recovery,focus=p.get('proof_focus',{}),
                         date_warnings=[dict(w,section=sid) for sid,rows in r['audit'].items()
                                        for w in rows if w.get('field')=='date'],
                         bindings=sum(w['kind']=='single passage' for rows in r['audit'].values() for w in rows)))
    counts={k:dict(Counter(d['gates'][k]['state'] for d in docs))
            for k in ('classification','archive','context_search','governing_date','decision_extraction')}
    return dict(documents=docs,counts=counts,deferred=previous['deferred'],previous=str(F.PREVIOUS),
                human_review=False,new_requests=0,scope='Offline routing only. No new quality score or publication.')
