"""Independent readings come from original pixels. Wording and scope are adjudicated by Codex."""
from collections import defaultdict
from hashlib import sha256
from .. import evidence
from ..contracts import require, obj, STR, array, choice, digest, encode

READING = """You are an independent source reader, not the municipal researcher. Inspect each
original image. Native search text may be reversed, scrambled, cropped or from a different column.
Use it only for navigation. Read and closely translate into English all material relevant to the
subject, one concise cohesive passage per item. Include the exact Hebrew words supporting the
translation (separate non-contiguous quotes with …). The researcher may have requested a page for
context alone. Read the original title, source or meeting identifier, heading and date even if
the substantive item appears on a different page, making the limits clear. Preserve the grammatical
gender of attributed public roles where explicit in the source, so later Hebrew can be faithful.
Distinguish role, office, bidder, operator and project owner exactly as worded. Preserve all
projects in shared approvals, substantive examples in specifications, and the context of
both support and opposition. Never assign another project to this subject. Include any needed headings, dates, prior and
new amounts, verbs, names of bodies, units, vote, conditions, implementation status and contrary
language, even on a different page of that file. Include a document header or date when relevant
to a later passage in the same document. Supply all supporting image IDs including dependent context.
Different doc handles are different originals. Do not merge actions across files. Preserve actual
date roles, partial dates, incomplete clauses, uncertainty and ambiguity. Do not infer facts, legal
status, expenditure, a date from an identifier, or votes across subjects. Avoid including any private
identifiers. Put only verifiable readings under passages, explaining limits. Put genuinely unreadable
or unresolved material under unresolved, with page and missing context. No municipal conclusions.
Keep it concise, normally 1-3 relevant passages per image. Use [] for none."""
RECONCILE = """Two blind source readers have now independently inspected these pages. Retain agreed
readings without altering their meaning. Resolve only actual wording, coverage and interpretation
differences against the images, including omissions. Inspect the exact supporting lines. A pagination
or grouping difference need not cause rejection. Keep all individually supported content, isolate
uncertain subclaims and retain qualifications. Keep only final, fully checked English and its original
wording. For every passage list the applicable reader item IDs from both readings where available.
Where one reader alone saw something, explicitly check against the pixels, cite that reading and
explain the correction. If neither saw it or support is uncertain, keep it unresolved. Preserve evidence
from related pages in that document when the reading depends on it. No invented translation."""

def packs(rows, limit):
    by_doc = defaultdict(list)
    for rec in rows:
        by_doc[rec['sha']].append(rec)
    packet = []
    for group in by_doc.values():
        group.sort(key=lambda p:p['physical'])
        if packet and len(group)+len(packet)>limit:
            yield packet
            packet=[]
        while len(group)>limit:
            yield group[:limit]
            group=group[limit:]
        packet.extend(group)
    if packet:
        yield packet


def schema(pages, readings=None):
    fields=dict(pages=array(choice(*pages)),original=STR,english=STR,limits=STR)
    if readings:
        fields.update(compared=array(choice(*readings)),basis=STR)
    return obj(passages=array(obj(**fields)),unresolved=array(STR),reason=STR)


def initial(items, prefix):
    return {prefix+str(i):v for i,v in enumerate(items['passages'],1)}


def accepted(verdict, both, refs, inventory, review):
    out, issues = {}, list(verdict.get("unresolved",[]))
    for item in verdict['passages']:
        pages = list(dict.fromkeys(item['pages']))
        ids = list(dict.fromkeys(item['compared']))
        ok=bool(ids and pages and item['english'].strip() and item['original'].strip() and item['basis'].strip())
        ok=ok and set(ids)<=both.keys() and set(pages)<=refs.keys()
        if ok:
            seen={p for k in ids for p in both[k]['pages'] if p in refs}
            ok=bool(set(pages)&seen) and len({refs[p]['sha'] for p in pages})==1
        if not ok:
            issues.append(dict(hold='Incomplete or foreign evidence binding',data=item))
            continue
        traces = [refs[p] for p in pages]
        record=dict(original=item['original'],english=item['english'],limits=item['limits'],pages=traces,
                    compared=ids,review=review,basis=item['basis'])
        key='p'+digest([record['original'],record['english'],record['limits'],traces])[:12]
        out[key]=record
    return out,issues


def read(case, subject, selection, batch):
    result, holds = {}, []
    for group_id,group in enumerate(packs(selection,case.limits['images']),1):
        images,refs,guides = {},{},[]
        for pos,rec in enumerate(group,1):
            h,n=rec['sha'],rec['physical']
            doc=case.inv.handles[h]
            src=case.inv.docs[doc]
            handle='I'+str(pos)
            case.active.add(h)
            pixels,proof=evidence.render(case.root,src,n,*evidence.PROCESS)
            refs[handle]=dict(**proof,grant=src['grant'])
            images[handle]=pixels
            native=case.inv.text[doc].get(n,'')
            guides.append(dict(image=handle,doc=rec['doc'],physical=n,
                               total=case.inv.state[doc]['total'],locator=native[:3100]))
        body=dict(subject=subject,pages=guides,images={k:v['image'] for k,v in refs.items()})
        entry=f'{batch}.read.{group_id}'
        first=case.ask('original',READING,body,schema(images),images)
        case.keep(entry+'.initial',first)
        second=case.ask('original',READING,body,schema(images),images)
        case.keep(entry+'.independent',second)
        both=initial(first,'A')|initial(second,'B')
        check=dict(subject=subject,pages=[{k:v for k,v in x.items() if k!='locator'} for x in guides],
                   images=body['images'],readings=both,omissions=[first['unresolved'],second['unresolved']])
        if not both:
            holds.append(dict(group=entry,gaps=check['omissions'],explanation=[first['reason'],second['reason']]))
            continue
        if first['passages']==second['passages'] and first['unresolved']==second['unresolved']:
            verdict=dict(passages=[dict(x,compared=[f'A{i}',f'B{i}'],basis='Identical independent readings')
                                   for i,x in enumerate(first['passages'],1)],
                         unresolved=first['unresolved'],reason='No disputed items')
        elif len(encode(check))+len(READING+RECONCILE)+900<case.limits['characters']:
            verdict=case.ask('translation review',READING+' '+RECONCILE,check,schema(images,both),images)
        else:
            holds.append(dict(group=entry,gaps=['Combined readings over packet limit']))
            continue
        rev=case.keep(entry+'.checked',dict(inputs=digest(check),decision=verdict,refs=refs))
        ready,issues=accepted(verdict,both,refs,case.inv,rev)
        result.update(ready)
        holds.extend(dict(group=entry,gap=x)for x in issues)
    return result, holds

