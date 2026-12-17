"""Offline Reader safeguards. Run with the same edition and a fresh temporary state directory."""
from collections import Counter
from pathlib import Path
from unittest.mock import patch
from tempfile import TemporaryDirectory
import json
import os
import sys

with TemporaryDirectory() as state:
    sys.argv[2:] = [state,'0','--local-suggestions']
    from preview import edition, index, gateway, manifest, here, rs, web_sources
    from answer_records import bind
    from answer_enrichment import reviewed
    from reviewed_questions import ReviewedQuestions
    from client import lookup, ORIGIN, urlopen, ready
    from hashlib import sha256
    search=edition.reviewed
    ids=lambda query: [x['id'] for x in search.lookup(query)['questions']]
    def blocked(response):
        assert not response.get('statements') and not response.get('reviewed') and not response['results']

    assert ids('הנחה בהזנה או ויתור על ארוחות בגן')==['S08','S09']
    assert ids('קאנטרי למפונים')==['F44','F45']
    assert ids('שעות קבלת קהל בהנדסה בחמישי')==['S07']
    grades=ids('כמה עולה שישי פעיל בגמלא לכיתה ג׳')
    assert grades[0]=='F19' and not set(grades)&{'F17','F18'}
    assert not ids('קבלת קהל בגבייה בשנת 2016')
    assert not ids('שאלה שאין עבורה מקור במאגר')
    assert not ids('האם קיבלתי אישור תושב?')
    blocked(search.lookup('קאנטרי למפונים','S08'))
    blocked(search.lookup('קאנטרי למפונים','missing'))
    for key in ['S08','S09']:
        for q in search.cards[key]['questions']:
            assert search.lookup(q)['reviewed']==key
    checks=['different audiences','service and requested fact','date','letter qualifier','unknown',
            'private outcome','forged selection','duplicate wording routes']
    query='מישהו יודע איך לבטל ארוחות בגן?'
    first,alternate=search.cards['S09']['questions']
    assert [item['question'] for item in search.lookup(query)['questions']]==[alternate]
    assert search.lookup(query,'S09')['question']==alternate
    assert search.lookup(alternate.rstrip('?'))['question']==alternate
    from research_index import Resolution
    authority=search.authority
    with patch.object(search,'authority',side_effect=lambda q: Resolution.ABSTAIN if q==alternate else authority(q)):
        blocked(search.lookup(alternate.rstrip('?'),'S09'))
        assert all(item['question']!=alternate for item in search.lookup(query)['questions'])
    checks.extend(['matching alternative','formulation veto'])
    # Every direct/abstaining authority owns the request, even when the query is in the catalogue.
    q = search.cards['S09']['questions'][0]
    for provider in ('directory','services','pdfs','tenders'):
        with patch.object(getattr(index,provider),'lookup',return_value=[]):
            blocked(search.lookup(q))
            blocked(search.lookup(q,'S09'))
    checks.append('four authority vetoes')
    assert lookup(q,'S09','0'*64)['status']=='unavailable'
    blocked(lookup(q,'S08'))
    if not ready['approximate']:
        assert lookup(query)['status']=='ordinary'
        assert lookup(query,'S09')['status']=='unavailable'
    checks.append('stale version, forged ID and mode')
    with patch.dict(search.registered,{search.cards['S09']['spans'][0]['doc']:'0'*64}):
        blocked(search.lookup(q,'S09'))
    with patch.dict(search.cards['D01'],date='2000-01-01'):
        blocked(search.lookup(search.cards['D01']['questions'][0]))
    with patch.dict(search.cards['D01'],related=['missing']):
        blocked(search.lookup(search.cards['D01']['questions'][0]))
    with patch.dict(search.cards['R02'],date='2000-01-01'):
        blocked(search.lookup(search.cards['R02']['questions'][0],'R02'))
    checks.append('registry, decision and research dates and relationships')
    q='קאנטרי למפונים'
    s=search.cards['F45']['spans'][0]
    doc=s['doc']
    assert search.lookup(q,'F45')['reviewed']=='F45'
    with patch.object(index.web,'hidden',index.web.hidden|{doc}):
        blocked(search.lookup(q,'F45'))
    with patch.dict(index.catalog.rows[doc],retrieval_status='sealed_not_opened'):
        blocked(search.lookup(q,'F45'))
    with patch.dict(index.catalog.rows[doc],sha256='0'*64):
        blocked(search.lookup(q,'F45'))
    with patch.dict(s,start=s['start']+1):
        blocked(search.lookup(q,'F45'))
    path,kind,sha=index.catalog.source(doc)
    tampered=Path(state)/'tampered'
    tampered.write_bytes(path.read_bytes()+b' ')
    with patch.object(index.catalog,'source',return_value=(tampered,kind,sha)):
        blocked(search.lookup(q,'F45'))
    checks.extend(['hidden','sealed','version','offset','changed original'])
    r=search.cards['S09']['spans'][0]
    restriction=dict(department='office',doc=r['doc'],restricted=['email'],fields=dict(email='ganim@qatzrin.muni.il'))
    with patch.object(index.directory,'entries',[*index.directory.entries,(restriction,[],True)]):
        blocked(search.lookup('הנחה בהזנה או ויתור על ארוחות בגן','S09'))
    q='כמה כלבים מותר לי להכניס לגינת הכלבים ביחד'
    w,=[w for w in index.web.pages if w['doc']==search.cards['F51']['spans'][0]['doc']]
    for changes in [dict(active=False),dict(conflict=True),dict(dates=dict(w['dates'],expires='2000-01-01')),
                    dict(dates=dict(w['dates'],effective='2999-01-01'))]:
        with patch.dict(w,changes):
            blocked(search.lookup(q,'F51'))
    checks.extend(['restricted field','inactive','conflicting','expired','future effective'])
    from refresh import evaluate, verified_cards
    cards=verified_cards()
    with patch.dict(w,conflict=True):
        filtered=ReviewedQuestions(index,rs.DATA,here/'catalogue.json',search.version)
        assert filtered.db is None and 'F51' in filtered.withheld
        retained,rows=evaluate(filtered,cards)
        assert next(row for row in rows if row['id']=='F51')['reason']=='Inactive web record'
        assert 'F51' not in {c['id'] for c in retained} and filtered.lookup(alternate)['reviewed']=='S09'
        assert filtered.lookup(query)['status']=='ordinary'
    checks.append('per-answer withholding on refresh')
    vote=search.cards['D01']
    with patch.dict(vote['spans'][-1],quote='mismatch'):
        blocked(search.lookup(vote['questions'][0]))
    originals=(here/'source-reviews.jsonl').read_text().splitlines()
    proofs={reviewed(json.loads(line))['receipt'] for line in originals}
    assert len(originals)==len(proofs)==74 and proofs=={c['receipt'] for c in search.cards.values()}
    bad=json.loads(originals[0])
    bad['final']['questions'].append('invented')
    try: reviewed(bad)
    except ValueError: pass
    else: raise AssertionError('changed review')
    for modified in (dict(preview_only=True),dict(resident_scope_approved=False),dict(snapshot='changed')):
        from deployment.macos.manage import source_package
        try: source_package(rs.DATA.parents[1],manifest=json.dumps(dict(manifest,**modified)))
        except RuntimeError: pass
        else: raise AssertionError('wrong edition')
    try: ReviewedQuestions(index,rs.DATA,here/'catalogue.json','0'*64)
    except ValueError: pass
    else: raise AssertionError('wrong catalogue digest')
    checks.extend(['partial continuation','changed review','preview-only','missing approval','edition mismatch','catalogue hash'])
    # Reachability, distinct from the 72 held-out requests. Validate the complete answers, including navigation.
    register={**manifest['citations'],**web_sources(rs.DATA.parent,manifest)}
    menu=search.menu()
    assert menu['city']==index.city
    reachable={row['id']:row['questions'] for row in menu['rows']}
    assert len(reachable)==len(menu['rows'])==71
    assert sum(map(len,reachable.values()))==144
    assert all(set(row)=={'id','questions','subject','historical','date'} for row in menu['rows'])
    sources=set()
    exact_ms, selected_ms, displayed_sources = [], [], set()
    counts=Counter()
    unavailable=[]
    for key,card in search.cards.items():
        hits=bind(index,card)
        counts['spans']+=len(hits)
        for h,s in zip(hits,card['spans'],strict=True):
            doc=s['doc']
            assert register[doc]==s['sha']
            with urlopen(ORIGIN+f'/context-api/corpus-source/{doc}#page={s["page"]}',timeout=10) as resp:
                assert resp.status==200 and sha256(resp.read()).hexdigest()==s['sha']
            sources.add(doc)
        displayed=False
        for q in card['questions']:
            result=lookup(q)
            counts[result['status']]+=1
            assert (q in reachable.get(key,[]))==(result['status']=='answered')
            if result['status']=='answered':
                assert result['reviewed']==key
                exact_ms.append(result['ms'])
                selected=lookup(q,key)
                selected_ms.append(selected['ms'])
                assert selected['statements']==result['statements'] and selected['reviewed']==key
                for data in (result,selected):
                    for s,claim in zip(card['spans'],data['statements'],strict=True):
                        hit=data['results'][claim['reference']-1]
                        assert hit['source']==f"/context-api/corpus-source/{s['doc']}#page={s['page']}"
                        displayed_sources.add(s['doc'])
                assert [(x['text'],x['quote']) for x in result['statements']]==[(h['focus'],h['body']) for h in hits]
                if card['family']=='decision':
                    assert any(r['kind']=='decision' and any(k in r['href'] for k in card['related']) for r in result['results'])
                displayed=True
            else:
                blocked(result)
        if not displayed: unavailable.append(key)
        if displayed: counts['displayed_spans']+=len(hits)
    counts['sources']=len(sources)
    counts['displayed_sources']=len(displayed_sources)
    from statistics import median,quantiles
    for name,values in [('exact',exact_ms),('selection',selected_ms)]:
        print(name,len(values),'median ms',round(median(values),2),'p95',round(quantiles(values,n=100)[94],2))
    assert search.db.execute('select count(*) from formulations').fetchone()[0]==sum(len(c['questions']) for c in search.cards.values())
    checks.append('menu matches eligible formulations')
    search.db.close()
    with patch.dict(os.environ):
        del os.environ['MUNICIPAL_REVIEWED_QUESTIONS']
        del os.environ['MUNICIPAL_REVIEWED_QUESTIONS_SHA256']
        ordinary=rs.Edition()
        assert ordinary.reviewed is None
        assert all(b'name="reviewed-questions"' not in page for page,_ in ordinary.pages.values())
    checks.append('disabled by default')
    print(json.dumps(dict(checks=checks,counts=counts,no_direct_form=unavailable),ensure_ascii=False))
