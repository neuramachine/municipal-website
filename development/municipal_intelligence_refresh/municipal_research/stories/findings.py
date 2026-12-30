"""Hebrew evidence independent of editorial placement, reviewed on the same source images."""
from ..contracts import STR, array, choice, digest, obj

DRAFT = """ Also record concise, reusable findings separately from cards, even without an
editorial change. Decide which facts matter. Prefer a few distinct, useful claims over a
transcript. Write Hebrew, no personal details. Each finding must stand alone. Include the
subject and identifiers, supported conclusion, stage, necessary context, conditions and
limitations. List significant public entities and their roles when useful. A material
conflict can itself be documented without guessing its resolution.
Give each relevant printed date or period and its role, each figure with its units and scope
(including population, exclusions, row and full headings where applicable). For a relationship
give from_page (basis) and to_page (related evidence), the type and its precise effect
and scope. For a change, from_page is the original and to_page is the update acting on
that original. State what the update does to the original. Do not infer order from file
arrival. Supersession needs explicit evidence of replacement. Distinguish authorization,
progress and demonstrated implementation. Do not assume a new
document replaces an old one. Cite every necessary page with short exact Hebrew quotations,
including qualifications. Supply a short basis for each finding. Use [] or "" if inapplicable.
Never use old website copy as evidence. Omit claims you cannot support."""

ALIGN = """ IDs AK and BK are independent research findings, separate from the website cards.
Compare these only with one another. Require agreement on all material details, scope, sources,
relationships, dates, quantities and limitations. Send omissions, conflicting details and
unpaired findings to visual adjudication. No agreement between a card and a finding."""

RESOLVE = """ Assess pending AK/BK findings separately from cards. Inspect the original images.
For each distinct supported conclusion use rulings with compared IDs, a short basis, and
either take one whole ID or provide a complete corrected finding with revised. Retain meaningful
limitations. Omit unsupported findings and explain omissions in reason. Do not restate settled
findings. A finding can stand even if the website is unchanged or its placement is uncertain."""


def schema(pages,pending=None):
    page=choice(*pages)
    item=obj(subject=STR,statement=STR,stage=STR,context=STR,conditions=STR,limits=STR,
             entities=array(obj(name=STR,role=STR,page=page)),
             dates=array(obj(value=STR,role=STR,page=page)),
             quantities=array(obj(printed=STR,unit=STR,scope=STR,page=page)),
             relations=array(obj(from_page=page,to_page=page,
                  kind=choice('clarifies','amends','supersedes','conflicts','progress','implements','other'),
                  effect=STR,scope=STR)),
             support=array(obj(page=page,quote=STR)),basis=STR)
    if pending:
        ref=choice(*pending)
        item=dict(anyOf=[obj(take=ref,compared=array(ref),basis=STR),
                         obj(revised=item,compared=array(ref),basis=STR)])
    return array(item)


def proposals(first,second):
    return {side+'K'+str(i):row for side,draft in [('A',first),('B',second)]
            for i,row in enumerate(draft.get('findings',[]),1)}


def problems(row,refs):
    """Check citations, never infer the meaning of text, a number or a date."""
    errors=[]
    if not all(row[k].strip() for k in ('subject','statement','basis')):
        errors.append('Missing finding, subject or basis')
    cited={x['page'] for x in row['support']}
    if not cited or not cited<=refs.keys() or not all(x['quote'].strip() for x in row['support']):
        errors.append('Missing original passage')
    for key,fields in [('entities',('name','role')),('dates',('value','role')),('quantities',('printed','scope'))]:
        if any(v['page'] not in cited or not all(v[k].strip() for k in fields) for v in row[key]):
            errors.append('Incomplete or uncited '+key)
    for edge in row['relations']:
        if not ({edge['from_page'],edge['to_page']}<=cited and edge['effect'].strip()
                and edge['scope'].strip()):
            errors.append('Missing relationship endpoint or scope')
    return errors


def corroborated(row,papers):
    """A quote selected for direct agreement must occur in the other independent reading."""
    key=row['take']
    confirmed={(s['page'],s['quote'].strip()) for k in row['compared'] if k[0]!=key[0]
               for s in papers[k]['support']}
    return all((s['page'],s['quote'].strip()) in confirmed for s in papers[key]['support'])


def assemble(papers,refs,agreed,pending,judged,reason):
    """Keep the two independent readings, decisions and unresolved items separately."""
    accepted,holds,accounted={},{},set()
    for method,rows,allowed in [('agreement',agreed,set(papers)-set(pending)),
                                ('visual',judged,set(pending))]:
        for row in rows:
            ids=set(row['compared'])
            if (not ids or not ids<=allowed or not row['basis'].strip() or
                    ('take' in row and row['take'] not in ids)):
                continue
            if method=='agreement' and ('take' not in row or {k[0] for k in ids}!={'A','B'}
                    or not corroborated(row,papers)):
                continue
            value=papers[row['take']] if 'take' in row else row['revised']
            issues=problems(value,refs)
            if issues:
                continue
            pages={s['page']:refs[s['page']] for s in value['support']}
            key=digest([{k:v for k,v in value.items() if k!='basis'},pages])
            accounted.update(ids)
            accepted.setdefault(key,dict(value=value,pages=pages,compared=sorted(ids),method=method,
                reason=row['basis'],status='corrected' if 'revised' in row else 'confirmed'))
    for k in sorted(set(papers)-accounted):
        holds[k]=dict(status='needs_review',reason=reason or 'No independently supported resolution')
    return dict(accepted=accepted,held=holds,originals={k:digest(v) for k,v in papers.items()},
                method='independent AI',human=False)
