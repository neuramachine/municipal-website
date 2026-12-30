"""Independent reconstruction, one resolution per disputed item, and source-bound revisions."""
from collections import defaultdict
from copy import deepcopy
import json
import re
from .contracts import digest,encode,require,validate_item
from .ledger import db
from . import regions

def identity(item):
    fields=[4100,item['kind'],item['subject'],item['key']]
    if item['kind']=='money':
        fields.extend(item['money'][0][k] for k in ('account','period','basis'))
    return digest(fields)

def material(row):
    return {k:v for k,v in row.items() if k!='reason'}

def objective(row):
    # Coordinates nominate a region only. Retain exact content, identifiers, roles and numbers.
    row=regions.comparable(row)
    free={'english','title','value','limits','reason','key','subject'}
    # Names and worker slots can vary. Printed identifiers, including leading zeroes, cannot.
    if 'subject' in row and re.search(r'\d',row['subject']):
        free.remove('subject')
    return [{k:v for k,v in row.items() if k not in free},
            {k:sorted(re.findall(r'\d+(?:[./,-]\d+)*',v)) for k,v in row.items() if k in free-{'reason'}}]

def canonical(response,phase,handles,pages,units):
    result={}
    ordinals=defaultdict(int)
    rows=deepcopy(response['units' if phase=='translate' else 'items'])
    if phase=='translate':
        rows.sort(key=lambda u:(u['page'],u['box'],u['original']))
    for row in rows:
        if phase=='translate':
            h=row.pop('page')
            require(h in handles and handles[h] in pages,'Unknown translation page')
            require(row['original'].strip() and row['english'].strip(),'Missing original or English reading')
            if row['status']!='supported':
                require(row.get('reason','').strip(),'Missing uncertainty explanation on '+h)
            else:
                row.setdefault('reason','')
            page=handles[h]
            ordinals[page]+=1
            require(len(row['box'])==4,'Incomplete region')
            x,y,r,b=row['box']
            require(0<=x<r<=1000 and 0<=y<b<=1000 and
                    all(cell in row['original'] for cell in row['cells'] if cell),'Invalid region or cells')
            row.update(pages[page],ordinal=ordinals[page])
            key=digest([page,row['ordinal']])
        else:
            validate_item(row,phase,{h:units[v] for h,v in handles.items() if v in units})
            row['support']=sorted(handles[h] for h in row['support'])
            for m in row['money']:
                for name in ('row','header','units'):
                    m[name]=handles[m[name]]
            key=identity(row)
        require(key not in result,'Ambiguous identity or duplicate finding')
        result[key]=row
    return result

def anchor(row):
    # Only evidence and typed scope participate in pairing. A pair is not an acceptance.
    if 'kind' not in row:
        return (regions.source(row),regions.words(row))
    money=tuple((m['account'],m['period'],m['basis'],m['row']) for m in row['money'])
    return (row['kind'],tuple(row['support']),money,row['date'],row['date_role'],row['stage'],
            row['target'],tuple(re.findall(r'\d+(?:[./-]\d+)*',row['subject'])))

def reconcile(initial,independent):
    if any('original' in r for rows in (initial,independent) for r in rows.values()):
        return regions.align(initial,independent)[1]
    # Match unique source anchors first. Leave ambiguous many-to-many matches out of admission.
    a,b=defaultdict(list),defaultdict(list)
    for rows,index in [(initial,a),(independent,b)]:
        for key,x in rows.items():
            index[anchor(x)].append(key)
    paired={}
    used=set()
    for ref,keys in a.items():
        other=b[ref]
        if len(keys)==len(other)==1:
            paired[keys[0]]=independent[other[0]]
            used.add(other[0])
        else:
            for k in keys:
                if k in other and material(initial[k])==material(independent[k]):
                    paired[k]=independent[k]
                    used.add(k)
    for k,x in independent.items():
        if k in used:
            continue
        # The same slot alone is insufficient where the evidence scope changed.
        paired[k if k not in initial else digest(['unmatched',k])]=x
    return paired

def review(case,phase,selected,units):
    # Freeze the two complete source reconstructions before even enumerating disagreements.
    first,author,images=case.assignment(phase,selected,units)
    initial=canonical(first,phase,author,case.pages,units)
    second,blind,_=case.assignment(phase,selected,units,blind=True)
    independent=canonical(second,phase,blind,case.pages,units)
    if phase=='translate':
        initial,independent=regions.align(initial,independent)
    else:
        independent=reconcile(initial,independent)
    choices={}
    for k in sorted(initial.keys()|independent.keys()):
        a,b=initial.get(k),independent.get(k)
        if a and b and regions.comparable(material(a))==regions.comparable(material(b)) and a['status']!='unresolved':
            continue
        if a and b:
            choices[k]=sorted([a,b],key=encode)
    verdicts={}
    if choices:
        labels={'x'+str(i):key for i,key in enumerate(choices)}
        redacted={x:[material(option) for option in choices[k]] for x,k in labels.items()}
        final,_,_=case.assignment('resolve',selected,units,disputes=redacted,task=phase)
        results=final['verdicts']
        require(len(results)==len(labels) and {v['dispute'] for v in results}==set(labels),'Invalid dispute set')
        for v in results:
            key=labels[v['dispute']]
            options=choices[key]
            require(v['reason'].strip() and (v['action']=='unresolved' or 0<=v['option']<len(options)),
                    'Invalid adjudication')
            if v['action']=='equivalent':
                require(len(options)==2 and objective(options[0])==objective(options[1]),
                        'Objective disagreement cannot be waived by paraphrase')
            verdicts[key]=v
    accepted={}
    for key in sorted(initial.keys()|independent.keys()):
        a,b=initial.get(key),independent.get(key)
        v=verdicts.get(key)
        row=a if not v or v['action']=='equivalent' else (
            None if v['action']=='unresolved' else choices[key][v['option']])
        reason=(v or row or b)['reason']
        if not a or not b:
            row=None
            reason='Missing independent counterpart or ambiguous evidence scope'
        elif row and 'key' in row:
            # Only harmless naming variation can inherit the author slot.
            if v and v['action']=='select' and row['subject']!=a['subject']:
                row=None
                reason='Conflicting subject identity needs explicit resolution'
            else:
                row=dict(row,key=a['key'])
        if row and phase=='translate' and (not a or not b or regions.words(a)!=regions.words(b)):
            row=None
            reason='Unverified original evidence'
        if row and 'kind' in row and any(anchor(row)==anchor(x) for x in accepted.values()):
            row=None
            reason='Duplicate or ambiguous assertion on the same evidence'
        result='unable_to_judge' if not row or row['status']=='unresolved' else (
            'rejected' if row['status']=='rejected' else 'confirmed' if row==a else 'corrected')
        record=dict(phase=phase,initial=a,independent=b,alternatives=choices.get(key),adjudication=v,
                    final=row,result=result,reason=reason,method=case.provider,human=False,
                    tasks=case.seq,uncertainty=(row or a or b).get('limits',''))
        with db(case.root,True) as c:
            args=case.job,phase+'/'+key
            c.execute('insert or ignore into findings values(?,?,?,?)',(*args,digest(record),encode(record)))
            require(c.execute('select revision from findings where job=? and field=?',args).fetchone()[0]
                    ==digest(record),'Conflicting judgement')
        case.reviews[phase+'/'+key]=digest(record)
        if result in ('confirmed','corrected'):
            accepted[key]=row
        else:
            case.holds.append(dict(key=key,phase=phase,result=result,reason=record['reason']))
    return accepted
