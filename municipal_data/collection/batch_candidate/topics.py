"""Local evidence selection for newly sealed Verified fields packets."""
from collections import defaultdict
import re

import ledger as L

POLICY='topic-evidence-1'


def active(packet):
    return packet.get('topic_policy')==POLICY


def overlaps(a,b):
    if a['source']!=b['source'] or not a['quote'] or not b['quote']:
        return False
    short,long=sorted((a['quote'],b['quote']),key=len)
    return bool(re.search(r'(?<!\w)'+re.escape(short)+r'(?!\w)',long))


def consolidate(stage,candidates,index,audit):
    """Bind before deduplication. Keep a failed slot only for an entirely unbound topic."""
    for key,items in sorted(candidates.items()):
        valid={}
        for bound,submitted in items:
            if not bound:
                audit.append(dict(kind='invalid citation or value',stage=stage,claim=key,evidence=submitted))
            else:
                valid[L.encode(bound)]=bound
        if not valid:
            index[key]=(None,min((c for _,c in items),key=L.encode))
            continue
        ordered=sorted(valid.values(),key=lambda c:(c['source'],c['quote'],L.encode(c)))
        index[key]=(ordered[0],ordered[0])
        for pos,c in enumerate(ordered):
            audit.append(dict(kind='repeated evidence' if pos else 'valid citation',
                              stage=stage,claim=key,evidence=c))


def paired(notes,key,images,*,layout=False):
    """Keep mutually unique literal matches, including matches after an invalid first row."""
    left,right=([n['evidence'] for n in notes if n.get('claim')==key
                 and n.get('stage')==stage and n['kind'] in ('valid citation','repeated evidence')]
                for stage in ('initial','independent'))
    result=[]
    def matches(a,b):
        if layout:
            from . import precision as X
            if a['source']!=b['source'] or a.get('source_unit')!=b.get('source_unit'):
                return False
            if a['source'] in images:
                return X.space(a['quote'])==X.space(b['quote'])
            short,long=sorted((a['quote'],b['quote']),key=lambda v:len(X.space(v)))
            return bool(X.match(long,short))
        if a['source'] in images:
            return a['source']==b['source'] and a['quote']==b['quote']
        return overlaps(a,b)
    for a in left:
        found=[b for b in right if matches(a,b)]
        if len(found)==1 and sum(matches(x,found[0]) for x in left)==1:
            pair=dict(a,corroboration=found[0])
            if layout and a['source'] in images and a['quote']!=found[0]['quote']:
                pair['layout_normalized']=True
            result.append(pair)
    return result


def select(packet,claims,coverage,audit,held,*,mixed_topics=None):
    """Prefer independent, focused support. Frequency and document order carry no weight."""
    by_ref={r:coverage[sid][u] for sid,s in packet['sections'].items()
            for u in s['keys'] if u in coverage[sid] for r in packet['atoms'][u]['refs']}
    uses=defaultdict(set)
    for notes in audit.values():
        for n in notes:
            if n['kind'] in ('valid citation','repeated evidence') and n['claim'] in claims:
                uses[n['evidence']['source']].add(n['claim'])

    def strength(c):
        a=c['source']
        other=c.get('corroboration')
        shared=bool(other and overlaps(c,other))
        row=coverage[c['section']][c['source_unit']] if 'source_unit' in c else by_ref[a]
        rows=row.get('readings',[])
        focused=all(len(uses[v['source']])==1 for v in (c,other) if v)
        direct=len(rows)==2 and all(row['source']==a and row['status']=='topic' for row in rows)
        return (bool(other),focused,shared,direct,len(rows)==2 and all(len(set(r['topics']))==1 for r in rows))

    for key,first in list(claims.items()):
        if not key.startswith('topic/'):
            continue
        choices=[]
        for section in [first,*first.get('other_sections',[])]:
            sid=section['section']
            for candidate in [section,*section.get('supporting_rows',[])]:
                clean={k:v for k,v in candidate.items() if k not in ('other_sections','supporting_rows')}
                choices.append(dict(clean,section=sid))
        # Sorting is only a stable presentation choice among equally supported locations.
        choices.sort(key=lambda c:(c['source'],L.encode(c)))
        choices.sort(key=strength,reverse=True)
        best=choices[0]
        tied=[c['source'] for c in choices if strength(c)==strength(best)]
        other=best.get('corroboration')
        # Preserve qualifiers that can disappear in the shorter of two nested
        # literal citations. Keep both unedited readings and their provenance.
        fuller=bool(other and overlaps(best,other) and len(other['quote'])>len(best['quote']))
        mixed=(best.get('corroboration') is not None and best['source'] in packet['spans']
               and not strength(best)[1])
        audit[best['section']].append(dict(kind='topic selection',claim=key,
            state='needs materiality review' if mixed else 'selected',
            fuller_corroboration=fuller,
            equal_rank=tied if len(tied)>1 else [],
            uncertainty='Compare tied passages for directness before claiming a unique strongest source.'
                        if len(tied)>1 else '',
            criteria=['independent','dedicated passage','overlapping quotes','direct coverage','single subject unit'],
            candidates=[dict(evidence=c,strength=list(strength(c))) for c in choices]))
        if mixed:
            # Repeating a passing illustration in mixed passages does not establish significance.
            if mixed_topics is None:
                held.append('Materiality review required '+key+' at '+best['source'])
            else:
                # A verdict on one agenda matter does not cover another.
                seen=set()
                for c in choices:
                    unit=next(u for u in packet['sections'][c['section']]['keys']
                              if c['source'] in packet['atoms'][u]['refs'])
                    if unit not in seen:
                        mixed_topics[key,unit]=c
                        seen.add(unit)
            del claims[key]
        else:
            # Keep all other matters and supporting rows in the private audit. Only
            # the selected pair can be published, after the original evidence check.
            if fuller:
                first_read={k:v for k,v in best.items() if k not in ('section','corroboration')}
                best=dict(other,section=best['section'],corroboration=first_read)
            claims[key]=best
