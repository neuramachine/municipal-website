"""Private, source-bound research projection. No embedding, synthesis or production writes."""
from contextlib import closing
from copy import deepcopy
import json
from pathlib import Path
import sqlite3
import shutil
import sys
from inputs import REFRESH,CITY,check,digest,encode,ro
sys.path.insert(0,str(REFRESH))
import build_research_index as builder
import source_passages as sp
import retrieval_vectors
import evidence_selection
import research_index
import research_targets as targets
from municipal_research.evidence import verify
from municipal_research.ledger import permitted

FORMAT='4100/knowledge/3'
def doc(h):
    return 'doc-'+h[:20]

def source_refs(item):
    refs={}
    for u in item['evidence']:
        refs.setdefault(u['sha'],set()).add(u['physical'])
    result=[dict(sha=h,pages=sorted(p),title='מסמך מקור',format='pdf') for h,p in sorted(refs.items())]
    if item.get('opening'):
        # Honor an explicitly verified first page without dropping any secondary source.
        h,n=item['opening']['sha'],item['opening']['physical']
        check(h in refs and n in refs[h],'Uncited opening page')
        result.sort(key=lambda row:row['sha']!=h)
        result[0]['pages'].sort(key=lambda page:page!=n)
    return result

def eligible(item,bank,*rights):
    return all(u['sha'] in bank and u['grant']==bank[u['sha']]['grant']
               and permitted(bank[u['sha']],'inspect','include',*rights) for u in item['evidence'])

def answer_text(text,limits):
    """Keep an independently reviewed answer and its own qualifications together."""
    return text+'\n\n'+limits if limits else text


def website(base,graph,placements,bank,*,include_limits=False):
    """Patch only explicitly placed intents in the frozen parent. Decision and unrelated rows pass through."""
    t=deepcopy(base)
    issues={x['id'] for x in t['issues'] if x['city']==CITY}
    events={}
    held=[]
    projected={}
    for key,x in sorted(graph.items(),key=lambda pair:(
            pair[1].get("date","") if pair[1].get("issue_group") else "",pair[0])):
        if x['kind'] not in ('answer','event_copy'):
            continue
        issue=placements.get(x['subject'])
        standalone=(x['kind']=='answer' and x.get('standalone') is True and
                    x['subject'] in placements and issue is None and x['subject'] not in issues)
        if (issue not in issues and not standalone) or not eligible(x,bank,'display','saved'):
            held.append(key)
            continue
        check(x.get('claims') and all(graph.get(i,{}).get('revision')==v for i,v in x['claims'].items()),
              'Stale editorial dependency')
        refs=source_refs(x)
        if x['kind']=='event_copy':
            # A multi-document milestone needs an unambiguous primary dated source.
            primary=refs if len(refs)==1 else [s for s in refs if bank[s['sha']].get('publisher_date')==x['date']]
            if not x['date'] or len(primary)!=1:
                held.append(key)
                continue
            refs=primary
        for ref in refs:
            h=ref['sha']
            check(t['source_copies'].get(h,doc(h))==doc(h),'Conflicting original')
            t['source_copies'][h]=doc(h)
            if doc(h) in t['source_formats']:
                check(t['source_formats'][doc(h)]=='application/pdf','Conflicting published format')
            else:
                t['source_formats'][h]='pdf'
        ident='research-'+key[:22]
        projected[ident]=key
        if x['kind']=='event_copy':
            check(ident not in t['events'],'Parent event collision')
            seq=max([e['seq'] for e in t['events'].values() if e['issue']==issue],default=0)+1
            role={'meeting':'מועד הישיבה','issued':'תאריך המסמך'}.get(x['date_role'],x['date_role'])
            t['events'][ident]=dict(id=ident,issue=issue,record=None,kind='evidence',heading=x['title'],
                body=x['value'],observed=x['date'],display_date=x['date'],date_role=role,
                pages=refs[0]['pages'],source=refs[0],source_title=refs[0]['title'],issuer='קצרין',
                role=role,seq=seq)
            events[ident]=x
    for ident,key in projected.items():
        x=graph[key]
        if x['kind']!='answer':
            continue
        check(not any(q['id']==ident for q in t['questions']+t['menu_questions']),'Parent intent collision')
        refs=[k for k,e in events.items() if e['subject']==x['subject'] and set(e['support'])<=set(x['support'])]
        text=answer_text(x['value'],x['limits']) if include_limits else x['value']
        part=dict(text=text,basis='מסמכי מקור',refs=refs,sources=source_refs(x))
        t['questions'].append(dict(city=CITY,id=ident,issue=placements[x['subject']],title=x['title'],
            category='מידע לתושב',answer=text,records=[],citations=refs,parts=[part]))
        t['menu_questions'].append(dict(city=CITY,id=ident,kind='question',title=x['title'],audience='resident',
            rank=len(t['menu_questions'])+1,records=[],terms=x['title'],detail={},priority_order=1))
    return t,projected,held

SQL="""
create table settings(data text);
create table knowledge_objects(id text primary key,revision text,kind text,subject text,stage text,payload text);
create index by_stage on knowledge_objects(subject,stage);
create table knowledge_keys(namespace text,key text,subject text,primary key(namespace,key,subject));
create table knowledge_edges(id text primary key,src text,dst text,relation text);
create table knowledge_locators(id text primary key,sha text,page integer,locator text);
create table knowledge_support(object text,evidence text,primary key(object,evidence));
create index reverse_support on knowledge_support(evidence);
create table items(kind text,id text,title text,body text,details text,unique(kind,id));
create virtual table terms using fts5(words,detail=none);
create table vector_inputs(kind text,id text,input text,digest text,primary key(kind,id));
"""

def title_key(title):
    return digest(' '.join(title.split()))

def prepare(folder,base,presentation,graph,placements,bank,previous=None,plan=None,*,versions=None,
            include_limits=False,withdrawn_titles=(),headings=None):
    plan=plan or {}
    edits=plan.get('targets',{})
    parent=json.loads((previous/'timeline.json').read_bytes()) if plan.get('parent') else base
    # In the exceptional case where a legacy ID collides with our own derived ID, only
    # an explicitly bound row can be removed before the collision check.
    clean=deepcopy(base)
    for key,spec in edits.items():
        ident=spec['id']
        if ident=='research-'+key[:22]:
            clean['events'].pop(ident,None)
            for name in ('questions','menu_questions'):
                clean[name]=[q for q in clean[name] if q['id']!=ident]
    timeline,projected,held=website(clean,graph,placements,bank,include_limits=include_limits)
    withdrawn=targets.apply(timeline,parent,graph,projected,plan) if edits else []
    retired={k for v in edits.values() for k in v.get('retire_claims',[])}
    check(retired<=graph.keys(),'Unknown claim to retire')
    while True:
        linked={k for k,x in graph.items() if set(x.get('claims',{})) & retired}
        if linked<=retired:
            break
        retired.update(linked)
    check(not retired.intersection(projected.values()),'Retired assertion still displayed')
    eligible_graph={k:x for k,x in graph.items() if x['kind'] not in ('referral','answer','event_copy')
                    and k not in retired and eligible(x,bank,'index')}
    for k in projected.values():
        check(eligible(graph[k],bank,'index','saved','display') and
              set(graph[k]['claims'])<=eligible_graph.keys(),'Unpaired website claim')
    for name,data in [('timeline',timeline),('presentation',presentation)]:
        (folder/(name+'.json')).write_text(encode(data))
    rows=builder.research(timeline,presentation,dict(city=CITY,questions=[],renters=[],sources={}),
                          CITY,versions or {})
    # Work on a private copy of the verified predecessor. Keep untouched FTS,
    # evidence, graph and encoder rows in place. Only switch the pair after validation.
    path=folder/'knowledge.sqlite3'
    if previous:
        shutil.copyfile(previous/'knowledge.sqlite3',path)
    inventory={}
    with closing(sqlite3.connect(path)) as c,c:
        def saved_titles():
            return {title_key(title) for title, in c.execute("select title from items where kind='question'")}
        prior_titles=set(withdrawn_titles)
        if not previous:
            c.executescript(SQL)
        else:
            old_settings=json.loads(c.execute('select data from settings').fetchone()[0])
            check(old_settings['format']==FORMAT,'Incompatible predecessor')
            prior_titles.update(saved_titles(), old_settings.get('withdrawn_titles',()))
            c.execute('delete from settings')
        before={(k,i):d for k,i,d in c.execute('select kind,id,digest from vector_inputs')}
        prior=dict(c.execute('select id,revision from knowledge_objects'))
        kept={k for k,x in eligible_graph.items() if prior.get(k)==x['revision']}
        outdated=set(prior)-kept
        subjects={r[1] for r in c.execute('select id,subject from knowledge_objects') if r[0] in outdated}
        c.executemany('delete from knowledge_keys where subject=?',[(s,) for s in subjects])
        for key in sorted(outdated):
            c.execute('delete from knowledge_objects where id=?',(key,))
            c.execute('delete from knowledge_edges where id=?',(key,))
            c.execute('delete from knowledge_support where object=?',(key,))
        for key,x in sorted(eligible_graph.items()):
            if key in kept and x['subject'] not in subjects:
                continue
            for unit in ([] if key in kept else x['evidence']):
                loc={k:v for k,v in unit.items() if k not in ('english','reason','status')}
                c.execute('insert or ignore into knowledge_locators values(?,?,?,?)',
                          (unit['id'],unit['sha'],unit['physical'],encode(loc)))
                c.execute('insert into knowledge_support values(?,?)',(key,unit['id']))
            if key not in kept:
                payload={k:v for k,v in x.items() if k not in ('reason','evidence')}
                c.execute('insert into knowledge_objects values(?,?,?,?,?,?)',
                          (key,x['revision'],x['kind'],x['subject'],x['stage'],encode(payload)))
            def register(ns,text):
                c.execute('insert or ignore into knowledge_keys values(?,?,?)',(ns,text,x['subject']))
            register('subject',x['subject'])
            if x.get('issue_group'):
                register('reviewed_issue',x['issue_group'])
            if x['kind']=='money':
                register('account',x['money'][0]['account'])
            if x['kind']=='identifier':
                register('identifier',x['value'])
            if x['kind']=='alias':
                register('alias',evidence_selection.normalize(x['value']))
            # A reviewed actor/target link stays a property of that specific
            # assertion. Never infer a relationship by matching nearby names.
            if key not in kept and (x['kind'] in ('relation','dependency') or
                    (x.get('entity') and x.get('target') and 'outcome' in x and x['kind']!='gap')):
                c.execute('insert into knowledge_edges values(?,?,?,?)',
                          (key,x.get('entity',x['subject']),x.get('target_entity',x['target']),
                           x.get('outcome') or x['stage'] or x['kind']))
        c.execute('delete from knowledge_locators where id not in (select evidence from knowledge_support)')
        def remove_route(pair):
            c.execute('delete from terms where rowid in (select rowid from items where kind=? and id=?)',pair)
            c.execute('delete from items where kind=? and id=?',pair)
            c.execute('delete from vector_inputs where kind=? and id=?',pair)
        refreshed=[]
        for r in rows:
            ident=r['id'].split('#')[0]
            if ident not in projected:
                continue
            x=graph[projected[ident]]
            if not eligible(x,bank,'index') or not set(x['claims'])<=eligible_graph.keys():
                continue
            # Generated answer bodies are neither evidence nor material for the encoder.
            if r['kind']=='part':
                expected={(doc(s['sha']),tuple(s['pages'])) for s in source_refs(x)}
                check(set(r['links'])==expected,'Part citation drift')
                continue
            text=r['title']+('\n'+r['text'] if r['text'] else '')
            if r['kind']=='question' and any('outcome' in graph[k] for k in x['claims']):
                # Include checked aliases in routing only. Never index the generated answer body.
                terms=sorted(v['value'] for v in eligible_graph.values() if v['kind']=='alias'
                             and v['subject']==x['subject'] and eligible(v,bank,'local_answer'))
                text='\n'.join(dict.fromkeys([text,*terms]))
            pair=r['kind'],r['id']
            details=encode(dict(route_only=True,claims=x['claims'],links=source_refs(x)))
            value=text[:1600]
            fingerprint=digest([retrieval_vectors.MODEL,value])
            inventory[pair]=fingerprint
            if before.get(pair)==fingerprint:
                old=c.execute('select title,body,details from items where kind=? and id=?',pair).fetchone()
                if tuple(old[:2])==(r['title'],r['text']):
                    if old[2]!=details:
                        c.execute('update items set details=? where kind=? and id=?',(details,*pair))
                        refreshed.append(pair)
                    continue
            remove_route(pair)
            rid=c.execute('insert into items values(?,?,?,?,?)',(*pair,r['title'],r['text'],details)).lastrowid
            c.execute('insert into terms(rowid,words) values(?,?)',(rid,' '.join(sorted(sp.vocabulary(text)))))
            c.execute('insert into vector_inputs values(?,?,?,?)',(*pair,value,fingerprint))
        for pair in sorted(before.keys()-inventory.keys()):
            remove_route(pair)
        check(dict(c.execute('select id,revision from knowledge_objects'))==
              {k:x['revision'] for k,x in eligible_graph.items()},'Incremental graph drift')
        for key,x in eligible_graph.items():
            if x['kind']=='money':
                m=x['money'][0]
                loc={u['id']:u for u in x['evidence']}
                check(loc[m['row']]['cells'][m['column']-1]==m['printed'] and
                      loc[m['header']]['cells'][m['column']-1]==m['label'],'Invalid monetary locator')
        check({i for _,i in inventory}==set(projected),'Unpaired retrieval route')
        settings=dict(format=FORMAT,targets=edits,withdrawn=withdrawn,retired=sorted(retired),
            reused_objects=sorted(kept),written_objects=sorted(eligible_graph.keys()-kept),
            removed_objects=sorted(prior.keys()-eligible_graph.keys()),refreshed_routes=sorted(refreshed),objects={k:x['revision'] for k,x in eligible_graph.items()},
            encoder=retrieval_vectors.MODEL,encoder_digest=None,embedding_state='pending',generation=False,
            changed_inputs=sorted(k for k,h in inventory.items() if before.get(k)!=h),
            unchanged_inputs=sorted(k for k,h in inventory.items() if before.get(k)==h),
            removed_inputs=sorted(before.keys()-inventory.keys()),projected=projected,held=held)
        # A former saved question must not silently fall back to broad project search.
        # Keep no copy of its title, body or citations after withdrawal.
        if headings:
            for routes in headings.values():
                for route in routes:
                    check(route['claims'] and all(k in eligible_graph and eligible_graph[k]['revision']==rev
                          for k,rev in route['claims'].items()),'Unpaired heading route')
            settings['headings']=headings
        removed=prior_titles-saved_titles()-set(headings or {})
        if removed:
            settings['withdrawn_titles']=sorted(removed)
        c.execute('insert into settings values(?)',(encode(settings),))
    return settings

def question_route(c,query):
    """A saved title can locate its reviewed evidence. Never return the generated prose as proof."""
    # A pasted line break must not turn an exact question into a broad topic search.
    # Apply the same whitespace equivalence to active, duplicate and retired titles.
    words=query.split()
    rows=[json.loads(data) for title,data in c.execute("select title,details from items where kind='question'")
          if title.split()==words]
    # Additional Reader titles are routing keys only. A heading can lead to checked
    # quotations, never to its generated description as evidence.
    for data, in c.execute('select data from settings'):
        rows.extend(json.loads(data).get('headings',{}).get(title_key(query),[]))
    if not rows:
        return None
    if len(rows)!=1:
        return set(),set()
    route=rows[0]
    claims=route.get('claims')
    check(route.get('route_only') is True and isinstance(claims,dict) and claims,'Missing question evidence')
    subjects=set()
    for key,revision in claims.items():
        obj=c.execute('select subject,revision,kind from knowledge_objects where id=?',(key,)).fetchone()
        check(obj and obj[1]==revision and obj[2] not in ('alias','event_copy','answer'),
              'Stale question evidence')
        subjects.add(obj[0])
    return subjects,set(claims)


def routes(c,query):
    """Find subjects from reviewed terms. This only routes to evidence, never to an answer."""
    exact=question_route(c,query)
    if exact is not None:
        return exact[0]
    return subject_routes(c,query)


def subject_routes(c,query):
    if c.execute("select 1 from settings, json_each(settings.data,'$.withdrawn_titles') "
                 "where value=? limit 1",(title_key(query),)).fetchone():
        return set()
    subjects={r[0] for r in c.execute("""select subject from knowledge_keys
            where (namespace in ('subject','account','identifier') and key=?) or (namespace='alias' and key=?)""",
            (query,evidence_selection.normalize(query)))}
    if subjects:
        return subjects
    words={w for w in sp.tokens(sp.compact(query)) if w not in sp.QUESTION_WORDS and len(w)>1}
    found={}
    for subject,data in c.execute("select subject,payload from knowledge_objects"):
        obj=json.loads(data)
        # Route on subjects and reviewed names. Words inside qualifications
        # and account text can refer to an expressly unsupported event.
        text=" ".join(obj.get(k,"") for k in ("title","actor","target"))
        if obj.get("kind")=="alias":
            text+=" "+obj["value"]
        found.setdefault(subject,set()).update(sp.vocabulary(sp.compact(text)))
    # Keep every competing match. A loose wording can suggest a route but cannot
    # break a tie between two supported subjects.
    # As in the source-page search, require coverage of at least half the query.
    return {s for s,terms in found.items()
            if sum(bool(sp.forms(w)&terms) for w in words)>=max(2,len(words)/2)}


def retrieve(root,folder,bank,query,*,kind=None,stage=None,period=None,selection=None):
    """Keep distinct accounts. A tie needs a single independently reviewed issue."""
    with ro(folder/'knowledge.sqlite3') as c:
        exact=question_route(c,query)
        subjects,claims=exact if exact is not None else (subject_routes(c,query),None)
        if not subjects or (selection is not None and selection not in subjects):
            return []
        group=None
        if len(subjects)>1:
            bound=[(s,k) for s,k in c.execute(
                "select subject,key from knowledge_keys where namespace='reviewed_issue'") if s in subjects]
            if {s for s,_ in bound}!=subjects or len({k for _,k in bound})!=1:
                return []
            group=bound[0][1]
        selected=[selection] if selection is not None else sorted(subjects)
        hits=[]
        rendered={}
        ids=','.join('?' for _ in selected)
        for key,data in c.execute("select id,payload from knowledge_objects where subject in ("+ids+
                                  ") and kind!='alias' order by subject,id",selected):
            if claims is not None and key not in claims:
                continue
            x=json.loads(data)
            check(not group or x.get('issue_group')==group,'Changed topic membership')
            if (kind and x['kind']!=kind) or (stage and x['stage']!=stage):
                continue
            if period and not any(m['period']==period for m in x['money']):
                continue
            locators=[json.loads(r[0]) for r in c.execute("""select locator from knowledge_locators
                    join knowledge_support on evidence=id where object=? order by sha,page,id""",(key,))]
            check(locators and {u['id'] for u in locators}==set(x['support']),'Incomplete evidence')
            for loc in locators:
                from municipal_research.evidence import render
                source=bank[loc['sha']]
                if group:
                    check(digest(source.get('topic_review'))==group,'Changed topic review')
                check(loc['grant']==source['grant'] and permitted(source,'inspect','include','index'),
                      'Changed research permission')
                page=loc['sha'],loc['physical']
                if page not in rendered:
                    rendered[page]=render(root,source,loc['physical'],'inspect','include','index')[1]
                actual=rendered[page]
                check(all(actual[k]==loc[k] for k in actual),'Original pixels changed')
            hits.append(dict(unit='reviewed_evidence',item=x,originals=locators,generation=False))
        check(research_index.resolution(hits)==research_index.Resolution.ABSTAIN,'Unexpected synthesis')
        return hits
