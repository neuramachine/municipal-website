"""Project verified readings into usable passages. A page flag is never a citation."""
from collections import defaultdict
import re
from .contracts import require


def project(page, rows, issues, submissions):
    """Compatibility projection for pre-context replay only.

    Preserve both readers' boundaries. A held continuation blocks the adjoining
    sentence. A table has common context but each logical data row stands alone.
    """
    extent=set(range(1,len(page['lines'])+1))
    accepted={u['id']:u for _,_,u in rows.values() if u}
    represented={n for u in accepted.values() for n in u['lines']}
    missing=extent-represented
    held=[k for k,(_,_,u) in rows.items() if not u]
    blocked=set()
    incomplete=bool(held or issues or missing)
    cells=set()
    ends=defaultdict(list)
    links=set()
    for raw in submissions:
        for u in raw.values():
            span=u['lines']
            if not span or not set(span)<=extent:
                blocked.update(extent)  # no trustworthy location for this hold
                continue
            if u['cells']:
                cells.update(span)
            else:
                links.update(range(min(span),max(span)))
                ends[max(span)].append(all(re.search(r'[.!?。！？؟][\s"”’»)\]]*$',u[k])
                                           for k in ('original','english')))
    blocked.update(missing-cells)
    # A one-sided overlay (e.g. a watermark across two tables) keeps the
    # page incomplete. It is neither a table row nor an accepted qualification.
    def isolate(span,table):
        if not table and not (len(span)>1 and min(span) in cells and max(span) in cells):
            blocked.update(span)
    for key in held:
        for u in rows[key][:2]:
            if u:
                isolate(u['lines'],u['cells'])
    for issue in issues:
        isolate(issue['lines'],issue['table'])

    groups=[]
    for n in sorted(extent):
        if (n==1 or (n in cells)!=((n-1) in cells) or
                (n not in cells and n-1 not in links and ends[n-1] and all(ends[n-1]))):
            groups.append(set())
        groups[-1].add(n)
    allowed={}
    requires={}
    context=set()
    context_ok=True
    for span in groups:
        table=bool(span & cells)
        members={k:u for k,u in accepted.items() if set(u['lines'])<=span}
        valid=not (blocked & span)
        if table:
            # Identify headers by both readers' printed order, never by a
            # guessed account, row number or the order of generated IDs.
            headers=set()
            for side,raw in enumerate(submissions):
                first=next((i for i,x in raw.items() if x['cells'] and span.intersection(x['lines'])),None)
                header=next((u for a,b,u in rows.values() if u and u['id'] in members
                             and (a,b)[side]['sequence']==first),None)
                if header and not any(re.fullmatch(r'[-−]?\d[\d,.]*',v.strip()) for v in header['cells']):
                    headers.add(header['id'])
                elif incomplete:
                    valid=False
            if len(headers)>1 or not context_ok:
                valid=False
            if valid:
                for k in members:
                    requires[k]=sorted((context|headers)-{k})
            context=set()
            context_ok=True
        else:
            if valid:
                for k in members:
                    requires[k]=sorted(members.keys()-{k})
                context.update(members)
            else:
                context_ok=False
        if valid:
            allowed.update(members)
    withheld=sorted(accepted.keys()-allowed.keys())
    detail=dict(complete=not incomplete and not withheld,eligible=sorted(allowed),
                withheld=withheld,uncovered=sorted(missing),held=held,issues=issues)
    return allowed,requires,detail


def assessed(page,rows,issues):
    """The two readers supply passage boundaries and dependencies. No guesses
    from typography, punctuation, text order, cell contents or region overlap."""
    units={u['id']:u for _,_,u in rows.values() if u}
    missing=set(range(1,len(page['lines'])+1))-{n for u in units.values() for n in u['lines']}
    held=[k for k,(_,_,u) in rows.items() if not u]
    detail=dict(complete=not (held or issues or missing),eligible=sorted(units),
                withheld=[],uncovered=sorted(missing),held=held,issues=issues)
    return units,{k:[] for k in units},detail


def cautions(rows,issues,reported):
    """Keep one-sided observations available for inspection, never in English evidence."""
    result=list(reported)
    for x,y,u in rows.values():
        if u:
            continue
        for v in (x,y):
            if v:
                result.append(dict(lines=v['lines'],scope='document',aspect='unknown',
                    reason='Reading not independently established',observed=v['original']))
    for issue in issues:
        result.append(dict(lines=issue['lines'],scope='page',aspect='unknown',reason=issue['reason']))
    return result


def references(out,pages):
    """Compile explicit page/region anchors. Never infer a unit from proximity."""
    rows=out['units']
    starts=defaultdict(list)
    for n,row in enumerate(rows,1):
        if row['lines']:
            starts[f"{row['page']}:{row['lines'][0]}"].append(n)
    groups=[]
    errors={}
    for n,row in enumerate(rows,1):
        if not row['requires']:
            continue
        group=dict(units=[n],requires=[])
        groups.append(group)
        for token in row['requires']:
            anchor,_,prefix=token.strip().partition(' ')
            hits=[j for j in starts[anchor] if rows[j-1]['original'].startswith(prefix)]
            issue=''
            if len(hits)!=1:
                issue='unknown' if not hits else 'ambiguous'
            elif hits[0]==n:
                issue='self reference'
            elif pages[rows[hits[0]-1]['page']]['document']!=pages[row['page']]['document']:
                issue='different document'
            group['requires'].append(0 if issue else hits[0])
            if issue:
                errors.setdefault('u'+str(n),[]).append(dict(reference=token,problem=issue))
    return groups,errors


def correct(groups,errors,reply,rows,pages):
    """Accept a unique, complete remapping for a known owner only. No deletions."""
    answers=defaultdict(list)
    for x in reply['corrections']:
        answers[x['id']].append(x)
    for group in groups:
        n,=group['units']
        owner='u'+str(n)
        if owner not in errors or len(answers[owner])!=1:
            continue
        x,=answers[owner]
        labels={'u'+str(i):i for i,u in enumerate(rows,1) if i!=n and
                pages[u['page']]['document']==pages[rows[n-1]['page']]['document']}
        old=group['requires']
        # A known locator is already bound to one row in this reader's packet.
        # Permit literal echoes in place, never reinterpret a bad locator by proximity.
        refs=[valid if valid and token==submitted else labels.get(token)
              for token,submitted,valid in zip(x['requires'],rows[n-1]['requires'],old)]
        if (x['reason'].strip() and len(refs)==len(old)==len(x['requires']) and len(set(refs))==len(refs)
                and all(refs) and all(not a or a==b for a,b in zip(old,refs))):
            group['requires']=refs
            del errors[owner]


def context_issues(out,pages):
    """Older positional lists may lack an owner. Scope a connected missing
    reference only by the same-document constraint, never by a guessed ordinal."""
    rows=out['units']
    docs={n:pages[u['page']]['document'] for n,u in enumerate(rows,1)}
    links=defaultdict(set)
    for group in out['context']:
        unknown=set(group['units']+group['requires'])-docs.keys()
        for n in unknown:
            links[n].update(unknown)
            links[n].update(group['requires'])
    for i,g in enumerate(out['context'],1):
        missing=set(g['units'])-docs.keys()
        invalid=set(g['requires'])-docs.keys()
        bad=[n for n in g['units'] if n in docs and (not g['requires'] or
             any(m==n or docs.get(m)!=docs[n] for m in g['requires']))]
        if g['units'] and not missing and not bad:
            continue
        held=set()
        if missing or not g['units']:
            seen=set()
            todo=list(missing or g['requires'])
            while todo:
                n=todo.pop()
                if n in seen:
                    continue
                seen.add(n)
                if n in docs:
                    held.add(docs[n])
                else:
                    todo.extend(links[n])
            if len(held)!=1:
                held={p['document'] for p in pages.values()}
        yield dict(group=i,missing=sorted(missing),invalid=sorted(invalid),affected=bad,
                   documents=sorted(held),reason=f'Context group {i}: unknown dependents {sorted(missing)}, '
                   f'invalid requirements {sorted(invalid)}, self, missing or foreign support for {bad}. '
                   f'Use existing same-document units 1..{len(rows)}. No renumbering applied.')


def sequence_map(rows):
    return {i+1:key for key,u in rows.items() for i in u.get('sequences',[u['sequence']])}


def review_groups(disputes,readings,reports):
    """Keep transitively dependent alternatives together, including across pages.
    Sharing a clear heading does not merge otherwise independent data rows."""
    edges=defaultdict(set)
    for side,out in zip(readings,reports):
        keys=sequence_map(side)
        for g in out.get('context',[]):
            for i in g['units']:
                if i in keys:
                    edges[keys[i]].update(keys[j] for j in g['requires'] if j in keys)
    groups={k:{k} for k in disputes}
    for key in disputes:
        seen=set()
        todo=[key]
        while todo:
            n=todo.pop()
            if n in seen:
                continue
            seen.add(n)
            todo.extend(edges[n])
        merged=set().union(*(groups[n] for n in seen if n in groups))
        for n in merged:
            groups[n]=merged
    emitted=set()
    for k in disputes:
        if k not in emitted:
            emitted.update(groups[k])
            yield [j for j in disputes if j in groups[k]]


def bind_context(batch,pages,reviewed,submissions):
    """Resolve each reader's own positional references before taking the union."""
    blocked=set()
    needs={k:set() for units,_,_ in batch.values() for k in units}
    for side,out in enumerate(submissions):
        target={}
        for rows in reviewed.values():
            for a,b,u in rows.values():
                if u:
                    source=(a,b)[side]
                    for i in source.get('sequences',[source['sequence']]):
                        target[i+1]=u['id']
        for problem in context_issues(out,pages):
            for h,p in pages.items():
                if p['document'] in problem['documents']:
                    blocked.update(batch[h][0])
        for group in out['context']:
            ids=group['units']
            for i in ids:
                if i not in target:
                    continue
                k=target[i]
                doc=pages[out['units'][i-1]['page']]['document']
                refs=group['requires']
                if not refs or any(j==i or j not in target or
                        pages[out['units'][j-1]['page']]['document']!=doc for j in refs):
                    blocked.add(k)
                else:
                    needs[k].update(target[j] for j in refs)
    close(batch,needs,blocked)


def connect(batch,links,pages):
    """A dependency reported by either reader can restrict use, never grant it."""
    if not links:
        return
    at=defaultdict(set)
    needs={}
    for h,(units,local,_) in batch.items():
        for k,u in units.items():
            for n in u['lines']:
                at[h,n].add(k)
            needs[k]=set(local[k])
    blocked=set()
    for link in links:
        h,n,target,m=(link[k] for k in ('page','line','needs_page','needs_line'))
        require(h in pages and 1<=n<=len(pages[h]['lines']),'Unknown dependent passage')
        parents=at[target,m]
        if (not parents or pages[target]['document']!=pages[h]['document']
                or len(parents)>1):  # no unique support in a shared table box
            blocked.update(at[h,n])
        else:
            for k in at[h,n]:
                needs[k].update(parents)
    close(batch,needs,blocked)


def close(batch,needs,blocked):
    # Close indirect links and cycles before exposing any fragment.
    for k,refs in needs.items():
        pending=list(refs)
        while pending:
            more=needs[pending.pop()]-refs
            pending.extend(more)
            refs.update(more)
        refs.discard(k)
    for units,local,detail in batch.values():
        for k in list(units):
            if k in blocked or needs[k] & blocked:
                detail['complete']=False
                detail['withheld'].append(k)
                detail['eligible'].remove(k)
                del units[k],local[k]
            else:
                local[k]=sorted(needs[k])
