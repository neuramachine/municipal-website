"""Immutable local answer editions. One mutable pointer per authority, no publication."""
from contextlib import contextmanager
import fcntl
import json
import os
from pathlib import Path
import re
import tempfile

import content_export as export
import content_inventory as inventory
from inputs import check, digest, read, ro, sha
from municipal_research import permit
from municipal_research.stories.sources import save
import resident_followup as follow
import resident_questions as questions
from subject_sources import words, rank


def private_folder(p):
    p.mkdir(mode=0o700,exist_ok=True)
    return permit.private(p)


def rows_for(data):
    rows=questions.inventory_rows(data)
    # The presentation groups reference the selected, independently reviewed
    # answer versions. A group is never a new primary source.
    for group in data.get('continuing',{}).get('collections',[]):
        dependencies=['answer-version:'+s['revision'] for s in group['steps']]
        inventory.add(rows,'resident-collection',group['id'],'reviewed_navigation',group,
                      inventory.rights(attributed=True),dependencies)
    return rows


def verify_packet(folder, key):
    check(re.fullmatch('[0-9a-f]{64}',key),'Invalid private version')
    record=read(permit.private(folder/'receipt.json'))
    check(record['edition']==key==digest(record['body'])
          and record['index']==sha(permit.private(folder/export.DB)),'Modified private edition')
    return record


def verify_records(folder, rows, diff, resident):
    if resident is not None:
        export.verify_index(folder,resident,rows,diff)
    else:
        # No JOIN, even to an empty Katzrin allowlist, in a different municipality.
        with ro(folder/export.DB) as db:
            check(db.execute('pragma integrity_check').fetchall()==[('ok',)],'Invalid database')
            items = {k:dict(kind=t,id=i,revision=v,origin=o,uses=json.loads(u),
                            dependencies=json.loads(d),payload=json.loads(p))
                     for k,t,i,v,o,u,d,p in db.execute('select * from entries')}
            changes = {k:list(values) for k,*values in db.execute('select * from changes')}
            check(items==rows and changes==diff,'Changed authority inventory')


def build(root, body, previous, resident=None):
    key=digest(body)
    dest=root/key
    rows=rows_for(body['data'])
    diff=export.compare(export.revisions(previous),export.revisions(rows),set())
    if not dest.exists():
        with tempfile.TemporaryDirectory(dir=root) as staging:
            candidate=Path(staging)/'edition'
            candidate.mkdir(mode=0o700)
            index=candidate/export.DB
            export.write_index(index,rows,diff)
            verify_records(candidate,rows,diff,resident)
            record=dict(edition=key,body=body,index=sha(index))
            save(candidate/'receipt.json',record)
            candidate.rename(dest)
    else:
        verify_packet(permit.private(dest),key)
        verify_records(dest,rows,diff,resident)
    return key,rows


@contextmanager
def lock(root):
    with (root/'.lock').open('a+b') as f:
        fcntl.flock(f,fcntl.LOCK_EX)
        try:
            yield
        finally:
            fcntl.flock(f,fcntl.LOCK_UN)


def pointer(store):
    f=store/'current.json'
    if not f.exists():
        return None
    key=read(permit.private(f))['edition']
    check(re.fullmatch('[0-9a-f]{64}',key),'Invalid edition pointer')
    return key


def activate(root, code, sequence, guard, *, resident=None, expected=None):
    """Rebuild and check every prior binding. Never replace a newer local edition."""
    check(type(code) is int and code>0 and sequence,'Invalid local authority')
    home=private_folder(private_folder(root/'state')/str(code))
    with lock(home):
        active=pointer(home)
        check(active==expected,'A different update finished first')
        previous, history={}, []
        for data,receipt in sequence:
            check(receipt['code']==code and receipt['data']==digest(data),'Mixed review/edition')
            body=dict(code=code,prior=history[-1] if history else None,data=data,review=receipt)
            key,previous=build(home,body,previous,resident)
            history.append(key)
        check(active is None or active in history, 'Local edition would be overwritten')
        guard()
        if active!=key:
            with tempfile.TemporaryDirectory(dir=home) as tmp:
                p=Path(tmp)/'current.json'
                save(p,dict(edition=key))
                check(pointer(home)==active,'Concurrent edition change')
                os.replace(p,home/'current.json')
        return home/key,history


def search(items,query,projects=None):
    # Preserve compound references as a unit. A shared year is not a match
    # for a different reference. This orders links, never resolves a claim.
    if query in items:
        return [query]
    def numbers(text):
        return set(re.findall(r'\d+(?:[-,./]\d+)+%?|\d+%',text))
    required=numbers(query)
    terms=set(words(query))
    index,headings={},{}
    for k,v in items.items():
        m=v['metadata']
        topic=(projects or {}).get(m.get('project'),'')
        heading=topic+' '+v['title']
        passage=' '.join([heading,v['text'],m['action'],m.get('change') or '',*m.get('aliases',[]),
                          *(r['purpose'] for r in m['references'])])
        if required<=numbers(passage):
            index[k]=set(words(passage))
            headings[k]=set(words(heading))
    # Rank the same way for all authorities. Supplement exact tokens with
    # longer shared word endings so attached Hebrew prefixes can differ.
    for text in [*index.values(),*headings.values()]:
        text.update(t for t in terms if len(t)>=4 and t.isalpha() and any(
            abs(len(w)-len(t))<=2 and (w.endswith(t) or (len(w)>=4 and t.endswith(w))) for w in text))
    matches=rank(index,terms)
    # One shared word is too little for a multiword query. A bare year
    # cannot substitute for a word. Exact compound references stand alone.
    lexical={t for t in terms if not t.isdecimal()}
    if not required and lexical:
        minimum=min(2,len(lexical))
        matches=[k for k in matches if len(index[k]&lexical)>=minimum]
    complete=[k for k in matches if terms<=index[k]]
    if complete:
        matches=complete
    return sorted(matches,key=lambda k:(items[k]['title']!=query,
                  -len(terms&index[k]),-len(terms&headings[k])))


def lookup(folder, code, query, *, guard, pinned=None):
    """Return reviewed answers and locators only. A text match is a navigation aid."""
    guard()
    check(isinstance(query,str) and 1<=len(query.strip())<=200,'Empty or oversized query')
    info=verify_packet(permit.private(folder),folder.name)
    def selected():
        return pointer(folder.parent) if pinned is None else pinned()
    check(info['body']['code']==code and selected()==folder.name,'Outdated or mixed authority')
    with ro(folder/export.DB) as db:
        items={i:json.loads(payload) for i,payload in db.execute(
            "select id,payload from entries where kind='question'")}
        topics={i:json.loads(payload)['label'] for i,payload in db.execute(
            "select id,payload from entries where kind='resident-topic'")}
    ordered=search(items,query,topics)
    results=[]
    for ident in ordered[:6]:
        item=items[ident]
        m=item['metadata']
        results.append(dict(id=ident,title=item['title'],answer=m['finding'],unknown=m['unresolved'],
                            action=m['action'],proof=m['references'],revision=m['revision']))
    guard()
    check(selected()==folder.name,'Edition changed during retrieval')
    return dict(edition=folder.name,code=code,results=results)
