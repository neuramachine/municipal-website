"""Read-only source lookups for a provisional citation. No transport or storage."""
import re
from . import contract as C, passage_proof as P, precision as X

# One structural correction and one further changed site or requested view.
# A distinct confirmation can check a newly selected original once.
LIMIT=2

SUBSTANCE="""
For every subject distinguish direct evidence from procedure_only, incidental or uncertain.
An agenda title, a committee name, tabling or forwarding a record, or routine administration
alone does not establish discussion of the named subject. Check the actual work, service,
measure, condition or problem in the printed matter. This applies to every registry ID,
even if both readers agree or mark it essential. Classify the procedure itself only when
there is substantive evidence for that category. For supported or select set basis to direct
and copy the specific words establishing substance into substance, verbatim within the
cited quote (or one of the site's pieces). Explain what they establish in context, including
qualifications on either side. Otherwise withhold that subject. For other choices leave
substance empty and use the applicable non-direct basis. An omission check is separate."""


def direct(d,pieces=()):
    """Bind the subject judgment to the same evidence as its classification citation."""
    text=d.get('substance','')
    quotes=[row['quote'] for row in pieces] if pieces else [d['quote']]
    return (d.get('basis')=='direct' and any(c.isalnum() for c in text)
            and any((hit:=X.match(quote,text)) and hit['literal']==text for quote in quotes))

RULES="""
Use conflict for incompatible original evidence, damaged for illegible evidence, missing
for absent support and withheld for semantic disagreement. Do not vote again on a verdict.
For a reader-flagged dependency judge the actual consequence of omitting that subject.
Choose immaterial only with a distinct exact anchor and context establishing that omission
cannot affect identity, document function, retention, date, safe use or another field.
Explain why and leave value empty. This excludes the subject. It cannot authorize any
field or clear a warning.
Only when locatable is true may you instead propose supported with a new explicit
original site for the assigned registered subject. Another reader must check that site.
When feedback is present the previous reference failed. Inspect the indexed original
locations and surrounding text, including any table header. They are leads only.
Correct a structural error with supported and a different exact, independently located
anchor. Do not change the value or move a quote to another occurrence. Alternatively,
when select is offered, set source to a candidate ID, unit to its owner and quote to
its first piece exactly. Verify ALL pieces together against the printed original.
Selection is provisional. A separate check and passage proof are required.
The reader_index is a list of search leads. An incomplete lead only locates a prefix.
Do not assume it supplies the meaning or context. Consult the actual printed source.
Where inspect is offered, a literal query also returns occurrences with surrounding
paragraphs on already visible pages. Never repeat a lookup. Otherwise leave lookup
fields empty. If no defensible new evidence exists, stop and explain the gap."""

CONFIRM="""
Independently check the new original site in confirmation. Inspect all pieces together,
including the preceding qualifier, boundaries and ownership. No earlier verdict is given.
Return supported only if the entire site explicitly supports the assigned subject.
Use the first piece's real source and exact quote. Otherwise withhold. No more lookups."""

TOPIC_REPAIR="""
The previous topic citation failed. Keep value equal to the assigned subject ID.
Use only choices offered for this question. Check meaning, ownership and all qualifiers
on the printed original. Index fragments, especially incomplete ones, are only leads.
For correct_citation use supported with a different exact anchor linked to a reader
at that source. For an image use a unique quotation within the reader's image quote.
Never move the failed words to another occurrence.
For select the candidate ID replaces the normal source reference. Copy its id to
source, its unit to unit and the exact first piece's quote to quote, preserving line
breaks. Check the preceding context and ALL pieces together. Set exact, owned and
supports true only if all three checks pass. Explain the context and reason.
Selection requires a separate check. When supported is absent, no direct citation
is available. If inspect is offered use a new page, region or literal search, including
on visible pages. Leave lookup fields empty otherwise. Use withheld for a semantic
disagreement, conflict for incompatible evidence, damaged for illegibility, missing
for absent evidence and unresolved for doubt."""


def direct_possible(p,rows):
    """Image-only evidence must admit a unique substring of a reader quotation."""
    if p['format']!='.pdf' or any(r['source'] not in p['images'] for r in rows):
        return True
    # Every substring of a repeated whole quote repeats too. An absent native
    # index match says nothing about a reader's directly observed image.
    return any(r['admissible'] and len(list(X.matches(
        p['excerpts'][str(p['atoms'][u]['unit'])],r['quote'])))<2
        for r in rows for u in r['units'])


def locations(p,query,limit=6,*,preferred=()):
    """A literal index, never authority. Include context outside the proposed span."""
    if not 3<=len(X.space(query))<=600:
        return []
    results=[]
    for page,text in sorted(p['excerpts'].items(),key=lambda row:(int(row[0]) not in preferred,int(row[0]))):
        for hit in X.matches(text,query):
            start,end=hit['start'],hit['end']
            parts={k:v for k,v in p['passage_plan']['parts'].items() if v['unit']==page
                   and v['start']<end and start<v['end']}
            headers={v['header'] for v in parts.values() if v['header']}
            results.append(dict(page=page,start=start,end=end,literal=text[start:end],
                before=text[max(0,start-240):start],after=text[end:end+240],parts=list(parts),
                headers={k:P.original(p,k)[:600] for k in sorted(headers)}))
            if len(results)==limit:
                return results
    return results


def leads(p,q):
    """Index exact reader literals. A lead never changes or authenticates a citation."""
    result=[]
    for row in q.get('readings',[]):
        if not row.get('admissible') or not row.get('quote'):
            continue
        for u in row['units']:
            if u not in q['units']:
                continue
            page=str(p['atoms'][u]['unit'])
            text=p['excerpts'].get(page,'')
            # Report the longest verbatim whole-word prefix found in the index
            # when extraction splits the rest. No edit distance or token joins.
            tokens=row['quote'].split()[:60]
            while len(tokens)>=1:
                literal=' '.join(tokens)
                hit=next(X.matches(text,literal),None)
                if hit:
                    unique=X.match(text,literal)
                    if unique and sum(v.isalnum() for v in literal)>=4:
                        ref=row['source']
                        entry=dict(unit=u,source=ref,page=page,start=hit['start'],end=hit['end'],
                                   literal=hit['literal'],complete=X.space(row['quote'])==literal)
                        if entry not in result:
                            result.append(entry)
                    break
                tokens.pop()
            if len(result)==4:
                return result
    return result


def overlap(p,q,d,rows):
    """Two identical independent citations and an overlapping third on one unique line.

    Preserve all three strings. The *complete* line and preceding context still need
    passage proof. Never infer meaning from a common token or a different occurrence.
    """
    ref=d['source']
    if q['kind']!='topic' or ref in q.get('damaged_sources',[]) or q.get('lookup'):
        return
    page=str(p['atoms'][d['unit']]['unit'])
    text=p['excerpts'][page]
    if any(v['unit']==page and v['table'] for v in p['passage_plan']['parts'].values()):
        return
    pair=[r for r in rows if r['source']==ref and r['admissible']]
    if (len(pair)!=2 or {r['stage'] for r in pair}!=set(C.READS) or
            X.space(pair[0]['quote'])!=X.space(pair[1]['quote'])):
        return
    a,b=[P.citation_range(p,c,page) for c in (pair[0],d)]
    if not a or not b:
        return
    start,end=max(a['start'],b['start']),min(a['end'],b['end'])
    common=text[start:end]
    if (len(re.findall(r'\w+',common))<2 or not X.match(text,common) or
            re.search(r'[\n\r\t.!?;]',text[min(a['start'],b['start']):max(a['end'],b['end'])])):
        return
    return dict(page=page,reader=a,submission=b,intersection=[start,end],literal=common)


def candidates(p,q,d):
    """Expand a located site only within its owner. Never stitch disjoint rows.

    A repeated string is not a site. Require a unique enclosing range, exact
    adjacent spans, and both readings pointing into that range. Each piece gets
    its own ordinary binding, independent check and proof dependency.
    """
    u,ref=d['unit'],d['source']
    if q['kind']!='topic' or q.get('lookup') or u not in q['units'] or not d['quote']:
        return []
    atom=p['atoms'][u]
    page=str(atom['unit'])
    text=p['excerpts'][page]
    native=[k for k in atom['refs'] if k in p['spans']]
    if ref not in native or any(v['unit']==page and v['table'] for v in p['passage_plan']['parts'].values()):
        return []
    site=P.citation_range(p,d,page)
    if not site or len(X.units(p,ref))!=1:
        return []
    i=native.index(ref)
    rows=[r for r in q['readings'] if u in r['units'] and r['value']==d['value'] and r['quote']]
    # Expand over a split line or one adjacent extraction boundary on either side.
    # The packet order alone never proves adjacency.
    for keys in ([ref],native[max(0,i-1):i+1],native[i:i+2]):
        if set(keys).intersection(q.get('damaged_sources',())):
            continue
        spans=[X.match(text,p['spans'][k]) for k in keys]
        if not all(spans) or any(a['end']>=b['start'] or
                text[a['end']:b['start']].strip() or text[a['end']:b['start']].count('\n')>1
                for a,b in zip(spans,spans[1:])):
            continue
        left,right=spans[0]['start'],spans[-1]['end']
        block=text[left:right]
        if len(block)>1200 or not X.match(text,block) or X.space(block)==X.space(d['quote']):
            continue
        links={}
        for row in rows:
            if row['source'] not in keys and row['source'] not in p['images']:
                continue
            hit=X.match(block,row['quote'])
            if not hit or left+hit['end']<=site['start'] or left+hit['start']>=site['end']:
                continue
            if row['source'] in keys:
                bound=P.citation_range(p,row,page)
                if not bound or bound['start']!=left+hit['start']:
                    continue
            links[row['stage']]=(left+hit['start'],left+hit['end'])
        if set(links)!=set(C.READS):
            continue
        # Retain the whole qualifying line as a dependency, even if it starts
        # before the submitted quote. Expand forward to disambiguate the site
        # instead of dragging unrelated earlier lines into its proof.
        start=min(a for a,b in links.values())
        if len(keys)==1 and start>=site['context_start']:
            start=site['start']
        else:
            start=max(left,text.rfind('\n',0,min(start,site['start']))+1)
        stop=max(site['end'],*(b for a,b in links.values()))
        while True:
            end=text.find('\n',stop,right)
            end=end if end>=0 else right
            if X.match(text,text[start:end]) and X.space(text[start:end])!=X.space(d['quote']):
                break
            if end==right or not text[end+1:right].strip():
                break
            stop=end+1
        if not X.match(text,text[start:end]):
            continue
        pieces=[]
        for k,s in zip(keys,spans):
            a,b=max(start,s['start']),min(end,s['end'])
            if a<b:
                pieces.append(dict(source=k,quote=text[a:b],start=a,end=b))
        if len(pieces)!=len(keys):
            continue
        if any(sum(c.isalnum() for c in v['quote'])<4 or X.space(v['quote'])==X.space(d['quote'])
               for v in pieces):
            continue
        ranges=[P.citation_range(p,v,page) for v in pieces]
        if not all(ranges) or any(hit['start']!=v['start'] or hit['end']!=v['end']
                                  for hit,v in zip(ranges,pieces)):
            continue
        context=ranges[0]['context_start']
        if any(a<context or b>end for a,b in links.values()):
            continue
        return [dict(id=f'{u}@{page}.{start}-{end}',unit=u,page=page,pieces=pieces,
                     preceding=text[context:start],context_start=context)]
    return []


def action(d):
    """Action identity ignores prose, whitespace and claimed confidence."""
    if not d:
        return {}
    keys=('page','region','query') if d['choice']=='inspect' else ('unit','source','quote','value')
    return {k:X.space(d[k]) for k in keys}


def report(p,q,d,history,code,reason,*,recover=False):
    attempts=[action(v['answer']) for v in history]
    turn=q.get('feedback',{}).get('turn',0)+1
    candidates_here=[]
    anchors=[]
    actions=[]
    hits=[]
    if d and recover:
        hits=locations(p,d['quote'],preferred={p['atoms'][u]['unit'] for u in q['units']})
        previous=q.get('feedback',{})
        progress=not previous or hits and hits!=previous['locations']
        if turn<=LIMIT and progress and attempts[-1] not in attempts[:-1]:
            candidates_here=candidates(p,q,d)
            anchors=leads(p,q)
            if any(len(c['pieces'])>1 for c in candidates_here):
                code,reason='missing_context','Reader quotation crosses adjacent spans. Inspect both pieces and the preceding qualifier together.'
            elif d['unit'] in q['units'] and sum(
                    h['page']==str(p['atoms'][d['unit']]['unit']) for h in hits)>1:
                code,reason='ambiguous_ownership',reason+' The words repeat on the assigned page. Compare sites and use a unique enclosing anchor.'
            actions=['correct_citation']
            if candidates_here:
                if not direct_possible(p,q['readings']):
                    actions=[]
                actions.append('select')
            if turn<LIMIT and 'inspection' not in q:
                actions+=['search','page','region'] if p['format']=='.pdf' else ['search']
    requirements=['exact original','unique owner','qualifiers and context','independent support']
    if q.get('field') in ('date','reporting'):
        requirements.append('explicit printed value and governing role, no inferred year')
    if q['kind']=='topic':
        requirements.append('substantive registered matter at a reader-supported site')
    if q['kind']=='dependency':
        requirements.append('positive evidence of safe omission without changing any mandatory field')
    if q['kind']=='scope':
        requirements.append('resolve the complete warning and any restrictions on use')
    return dict(claim=q['id'],turn=turn,code=code,reason=reason,attempted=d or {},
                attempts=attempts,locations=hits,units=q['units'],reader_index=anchors,candidates=candidates_here,
                outstanding=requirements,actions=actions)
