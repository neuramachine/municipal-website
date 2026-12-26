"""Edition-bound structured evidence for the private, single-project research path."""
import json
import sqlite3
import sys
from contextlib import closing
from types import SimpleNamespace
from inputs import CITY, REFRESH, check, digest, encode, read, sha, ro
sys.path.insert(0,str(REFRESH))
import build_research_index
import decision_claims
import evidence_selection
import public_records
import public_search
import reader_facts
import research_index
import source_reader
from municipal_research.cedar.evidence import original, page
from municipal_research.cedar.ledger import permitted

def cells(line):
    return [x.strip() for x in line.split('|')]

def locator(item,n,lines,first,last):
    return dict(doc='doc-'+item['sha'][:20],sha=item['sha'],physical=n,lines=[first,last],
                quote='\n'.join(lines[first-1:last]),passage=digest('\n'.join(lines)))

def bind(case):
    """Bind the independently chosen header to its printed coordinate, row key and unit context."""
    decision,=case.scope['decisions']
    anchor=case.objects[decision]
    source,=anchor['uses']
    key=case.scope['source']
    facts=case.accepted
    for name,value in facts.items():
        checked=case.findings[name]
        check(checked['result'] in ('corrected','confirmed') and checked['final']['value']==value,
              'Proposed value differs from reviewed result')
    account=facts['account_link']
    check(anchor['account']==account and key!=source,'Cross-project link')
    refs=case.findings['expenditure']['proof']
    check({x['source'] for x in refs}=={key},'Ambiguous table')
    physical,={x['physical'] for x in refs}
    rows=case.checked[key,physical].splitlines()
    title,heading,row_number=sorted(x['line'] for x in refs)
    header,row=cells(rows[heading-1]),cells(rows[row_number-1])
    check(len(header)==len(row) and header.count(facts['expenditure'])==1 and row[0]==account,
            'Unbound column or account')
    col=header.index(facts['expenditure'])
    name,table,period,currency,units=cells(rows[title-1])
    value=public_records.amount(row[col]).replace(',','')
    check(value and value==row[col] and units=='units','Unsupported scale or lexical value')
    proof=case.findings['account_link']['proof']
    check({x['source'] for x in proof}=={source,key} and
            {x['line'] for x in proof if x['source']==key}=={title,heading,row_number},'Missing endpoint')
    p,={x['physical'] for x in proof if x['source']==source}
    vote=case.checked[source,p].splitlines()
    check(account in decision_claims.references('\n'.join(vote)) & source_reader.references(rows[row_number-1])
            and all(x in '\n'.join(vote) for x in row[1:3]),'No independent identity match')
    for target in ('event','answer'):
        evidence={(x['source'],x['physical'],x['line']) for x in case.findings[target]['proof']}
        check(all((x['source'],x['physical'],x['line']) in evidence for x in proof),'Unbound Hebrew change')
    endpoint=locator(case.objects[source],p,vote,1,len(vote))
    table_ref=locator(case.objects[key],physical,rows,title,row_number)
    table_ref.update(table=table,row_key=account,row=row_number,header=heading,column=col+1,
                     header_path=[table,header[col]],printed=row[col])
    money=dict(subject=decision,account=account,issuer=name,stage='reported expenditure',period=period,
               basis='period',original=row[col],amount=value,currency=currency,scale=1,vat=None,
               gross=None,source_date=case.objects[key]['date'],date_role='report date',evidence=table_ref)
    edge=dict(subject=decision,revision=anchor['revision'],predicate='reported against',object=account,
              basis='reviewed inference',evidence=[endpoint,table_ref],scope=row[1:3])
    return dict(assertion=money,relationship=edge,uncertainty=dict(status='unresolved',
                missing=case.findings['completion']['final']['value'],searched=[x['sha'] for x in case.objects.values()
                if x['kind']=='source']),discovery=dict(aliases=[account,*row[1:3]],use='routing only'))

def website(objects,rev):
    """Use the reviewed timeline, menu, episode and citation formats. No new decision records."""
    a=objects['approval']
    he=objects['question']
    before=objects['vote']['title']
    source=objects['minutes']['sha']
    doc='doc-'+source[:20]
    issues=[dict(id=k,city=CITY,title=objects[k]['title'],place='',why='',affected='',gap='',status='הדגמה',
                 council_questions=[],history_stages=[]) for k in ('library','park')]
    answer=rev['accepted']['answer'] if rev else he['answer']
    def event(key,heading,body,title,n,h,date,role):
        return dict(id=key,issue='library',record='approval' if key=='vote' else None,
            kind='decision' if key=='vote' else 'evidence',heading=heading,body=body,observed=date,
            display_date=date,date_role=role,pages=[n],issuer='קצרין',seq=1 if key=='vote' else 2,
            source_title=title,source=dict(sha=h,format='pdf',title=title),role=role)
    events={'vote':event('vote',before,he['answer'],'פרוטוקול המועצה · הדגמה',1,source,a['date'],'meeting')}
    copies={source:doc}
    links=[]
    if rev:
        fact=rev['knowledge']['assertion']
        ev=fact['evidence']
        copies[ev['sha']]=ev['doc']
        events['report']=event('report','דיווח כספי על הרחבת הספרייה',rev['accepted']['event'],
                              'דוח כספי · הדגמה',ev['physical'],ev['sha'],fact['source_date'],'reported')
        links.append(dict(id='financial-link',issue='library',source='vote',target='report',kind='financial'))
    cites=list(reversed(events))
    question=dict(id='library-status',city=CITY,issue='library',title=he['title'],category='חינוך',
        answer=answer,records=['approval'],citations=cites,parts=[dict(text=answer,refs=cites,basis='מסמכים')])
    menu=dict(id=question['id'],city=CITY,kind='question',title=he['title'],audience='resident',rank=1,
              records=['approval'],terms='ארז ספרייה חינוך',detail={},priority_order=1,relevance_year=2024)
    record=dict(id='approval',issue='library',milestone='vote',is_decision=1,original_live=True,
                role='decision',decision_type='approval',decision_subject=before)
    t=dict(cities=[dict(id=CITY,label='הדגמה')],issues=issues,records=[record],events=events,
           questions=[question],menu_questions=[menu],links=links,web=[],source_copies=copies,
           source_formats={k:'pdf' for k in copies})
    episode=dict(id='approval',municipality_id=CITY,date=a['date'],subject=before,summary=he['answer'],
                 meeting_id='session',document_id=doc,evidence_ids=['e1'],claim_ids=[],uncertainty_ids=[],
                 action=before,is_protocol_decision=True,decision_type='approval',decision_subject=before)
    pres=dict(municipalities=[dict(id=CITY,name='קצרין')],episodes=[episode],evidence=[dict(id='e1',
              document_id=doc,document_sha256=source,physical_pages=[1],primary_page=1,source_urls=[])],
              meetings=[],claims=[],uncertainties=[],topic_graph=dict(nodes=[],assignments=[],scenarios=[]),
              hebrew_presentation=dict(records={},topics={},statuses={}),resident_context_cities=[],resident_city_questions={},
              citizen_questions=[],resident_decision_context={},item_source_passages={},source_highlights={},
              research_mode={},question_subjects={},inactive_question_subjects={})
    return t,pres

def build(folder,root,objects,revision):
    t,pres=website(objects,revision)
    for name,data in [('timeline',t),('presentation',pres)]:
        (folder/(name+'.json')).write_text(encode(data))
    routes=build_research_index.research(t,pres,dict(city=CITY,questions=[],renters=[],sources={}),CITY,{})
    minutes=objects['minutes']
    vote=page(original(root,minutes,'index'),1)[0].splitlines()
    approval=dict(subject='approval',stage='authorization',date_role='meeting',date=objects['approval']['date'],
                  revision=objects['approval']['revision'],condition=vote[2],evidence=locator(minutes,1,vote,1,len(vote)))
    knowledge={'approval':approval}
    if revision:
        knowledge.update(revision['knowledge'])
    with closing(sqlite3.connect(folder/'knowledge.sqlite3')) as c,c:
        c.execute('create virtual table routes using fts5(kind UNINDEXED,id UNINDEXED,body,links UNINDEXED)')
        c.execute('create table verified(kind text primary key,data text)')
        for r in routes:
            c.execute('insert into routes values(?,?,?,?)',(r['kind'],r['id'],r['title']+' '+r['text'],encode(r['links'])))
        for k,v in knowledge.items():
            if k=='discovery':
                c.execute("insert into routes values('alias','approval',?,'[]')",(' '.join(v['aliases']),))
            else:
                c.execute('insert into verified values(?,?)',(k,encode(v)))
    return {name:sha(folder/name) for name in ('timeline.json','presentation.json','knowledge.sqlite3')}

class Catalog:
    def __init__(self,root,objects):
        self.root=root
        self.rows={'doc-'+x['sha'][:20]:dict(x,sha256=x['sha']) for x in objects.values() if x['kind']=='source'}

    def source(self,doc):
        h=self.rows[doc]['sha256']
        return self.root/(h+'.pdf'),'application/pdf',h

    def eligible(self,doc,pages):
        return doc in self.rows and permitted(self.rows[doc],'inspect','index') and all(n>0 for n in pages)

    def reopen(self,ref):
        item=self.rows[ref['doc']]
        line=public_records.Line(ref['doc'],'pdf',ref['quote'],page=ref['physical'])
        check(public_search.verified(SimpleNamespace(catalog=self),line) and item['sha']==ref['sha'],'Stale evidence')
        text=page(original(self.root,item,'inspect','index'),line.page)[0]
        start,end=ref['lines']
        check(ref['passage']==digest(text) and ref['quote']=='\n'.join(text.splitlines()[start-1:end]),
              'Original span drift')
        if 'column' in ref:
            lines=text.splitlines()
            headers=cells(lines[ref['header']-1])
            row=cells(lines[ref['row']-1])
            col=ref['column']-1
            check(headers[col]==ref['header_path'][-1] and row[0]==ref['row_key'] and row[col]==ref['printed'],
                  'Different table field')
        return ref

def retrieve(root,folder,objects,query,subject='approval',field='bundle',selection=None):
    """Local typed packet selector. No generated answer or vector fallback."""
    if subject!='approval' or selection not in (None,subject):
        return []
    with ro(folder/'knowledge.sqlite3') as c:
        facts={k:json.loads(v) for k,v in c.execute('select * from verified')}
        ids=evidence_selection.identifiers(query)
        # A mixed or incomplete subject must not inherit the first project's packet.
        if ids and (ids!={objects['approval']['account']} or query.strip()!=objects['approval']['account']):
            return []
        if not ids:
            tokens=evidence_selection.normalize(query).split()
            if not tokens or len(tokens)>12:
                return []
            term=' AND '.join('"'+x.replace('"','""')+'"' for x in tokens)
            matched=c.execute('select id from routes where routes match ?',(term,)).fetchall()
            selected=reader_facts.requested_identifier(query,[('מספר החשבון','relationship')])
            if selected:
                field=selected
            else:
                labels=[objects['library']['title'],objects['question']['title'],objects['approval']['subject']]
                if 'relationship' in facts:
                    labels.append(facts['relationship']['scope'][-1])
                if not matched or evidence_selection.normalize(query) not in {evidence_selection.normalize(v) for v in labels}:
                    return []
    if field!='bundle' and field not in facts:
        return []
    catalog=Catalog(root,objects)
    refs=[catalog.reopen(facts['approval']['evidence'])]
    if 'assertion' in facts:
        link=facts['relationship']
        money=facts['assertion']
        check(link['subject']==money['subject']==subject and money['account']==link['object']
              ==objects[subject]['account'] and link['revision']==facts['approval']['revision']
              and link['evidence']==[refs[0],money['evidence']],'Endpoint revision mismatch')
        refs.append(catalog.reopen(money['evidence']))
    result=dict(unit='research_evidence',subject=subject,evidence=refs,verified=facts if field=='bundle'
                else {field:facts[field]},generation=False)
    check(research_index.resolution([result]) is research_index.Resolution.ABSTAIN,'Unsafe synthesis route')
    return [result]
