"""Bounded, source-only extraction corrections. The sealed excerpt map never changes."""
import re
import unicodedata

import ledger as L
from . import evidence as E

VERSION=1
OK=('faithful','format_only')


def horizontal(block,text):
    """Recover a single left-to-right run split into out-of-order PDF fragments.

    No word dictionary, font substitution, added glyphs or inference across gaps.
    """
    lines=block.get('lines',[])
    if len(lines)<2 or any(line['dir'][0]<.999 or line['wmode'] for line in lines):
        return
    before='\n'.join(''.join(c['c'] for s in line['spans'] for c in s['chars']) for line in lines).strip()
    if (not 4<=len(before)<=240 or '\n' not in before or text.count(before)!=1
            or any(unicodedata.bidirectional(c) in ('AL','R','NSM') or unicodedata.category(c)=='Cf'
                   for c in before)):
        return
    start=text.index(before)
    if text[:start].split('\n')[-1].strip() or text[start+len(before):].split('\n')[0].strip():
        return
    glyphs=[(c,s['size']) for line in lines for s in line['spans'] for c in s['chars'] if not c['c'].isspace()]
    if not glyphs or sum(c.isalnum() for c in before)<4:
        return
    height=min(size for c,size in glyphs)
    y=[c['origin'][1] for c,size in glyphs]
    if height<=0 or max(y)-min(y)>.08*height:
        return
    glyphs.sort(key=lambda pair:pair[0]['bbox'][0])
    for (a,_),(b,_) in zip(glyphs,glyphs[1:]):
        if not -.1*height<=b['bbox'][0]-a['bbox'][2]<=.12*height:
            return
    after=''.join(c['c'] for c,_ in glyphs)
    if after!=''.join(before.split()) and text.count(after)==0:
        return dict(before=before,after=after,box=list(block['bbox']))


def visual_layout(page):
    """Look for ink, form signatures and aligned rules, including closing annexes."""
    if page.first_annot or page.first_widget:
        return True
    if any(x['bbox'][3]>page.rect.height*.5 for x in page.get_image_info()):
        return True
    rules=[]
    for drawing in page.get_cdrawings():
        x,y,right,bottom=drawing['rect']
        if bottom-y>6 and any(part[0]=='c' for part in drawing['items']):
            return True
        if right-x>30 and bottom-y<3:
            if any(abs(y-top)<3 and (x>end+5 or right<start-5) for start,top,end in rules):
                return True
            rules.append((x,y,right))
    return False


def prepare(p,path,*,selective=False):
    """Run before document organization. Seal proposals, never send them to proof readers."""
    if not p['proof_needed'] or not p['excerpts'] or p['defects'] or p['format'] not in ('.pdf','.docx'):
        return p
    L.require(L.digest(path)==p['bound']['sha'],'Wrong recovery source')
    local={}
    focus={k:list(v) for k,v in p.get('proof_focus',{}).items()}
    atoms=dict(p['atoms'])
    images=dict(p['images'])
    if p['format']=='.pdf':
        import pymupdf
        with pymupdf.open(path,filetype='pdf') as pdf:
            L.require(len(pdf)==p['coverage']['units'],'Changed page count')
            for k,text in p['excerpts'].items():
                n=int(k)
                page=pdf[n-1]
                ref=f'p{n}.image'
                L.require(1<=n<=len(pdf) and p['proof_images'][ref]==dict(page=n),'Wrong recovery page')
                risks=[]
                flags=p['coverage'].get('flags',{}).get(k,[])
                if 'table' in flags or n in p['coverage'].get('table_units',[]) or re.search(r'\S[ \t]{3,}\S',text):
                    risks.append('table rows, column headings and corresponding values')
                # A numeric string is a useful check if a proof is requested,
                # but is not itself a reason to send a classification image.
                numeric=bool(re.search(r'\d[./:-]\s*\d|\d\s*\n\s*\d|\d{5,}',text))
                if numeric:
                    risks.append('dates, times, numeric separators and order')
                if selective and ref not in images and visual_layout(page):
                    risks.append('inspect marks, signatures and layout')
                if re.search(r'[\ue000-\uf8ff]|\w\n[^\w\s]\n\w',text) or 'suspect order' in flags:
                    risks.append('fragmented or suspect characters')
                if k not in set(map(str,p['coverage']['ocr'])) and 'table' not in flags and not page.rotation:
                    blocks=page.get_text('rawdict',flags=pymupdf.TEXTFLAGS_TEXT)['blocks']
                    edits=[e for b in blocks if (e:=horizontal(b,text))]
                    if edits:
                        risks.append('physical order of text fragments sharing a baseline')
                        local[k]=dict(method='PDF glyph positions',page=n,edits=edits)
                visual=k in focus or len(risks)>int(selective and numeric)
                if risks:
                    focus.setdefault(k,[]).append(dict(check=', '.join(risks),page_view='full'))
                # Never leave the classification readers dependent on suspicious extracted text alone.
                if (visual or selective and n in (1,len(pdf))) and ref not in images:
                    key=next(key for key,a in atoms.items() if a['unit']==n)
                    atoms[key]=dict(atoms[key],refs=[*atoms[key]['refs'],ref])
                    images[ref]=dict(page=n)
    else:
        for k,v in p.get('word_evidence',{}).items():
            if v['printed'] and v['xml']!=p['excerpts'][k]:
                local[k]=dict(method='Word XML and unique print lines',page=v['printed']['page'],
                              edits=[dict(before=p['excerpts'][k],after=v['xml'])])
    L.require(L.digest(path)==p['bound']['sha'],'Changed recovery source')
    return dict(p,atoms=atoms,images=images,proof_focus=focus,
                text_recovery=dict(version=VERSION,sha=p['bound']['sha'],original=E.digest(p['excerpts']),local=local))


def apply_edits(text,edits):
    """All disjoint replacements use the original offsets. Never guess a repeated anchor."""
    if not 1<=len(edits)<=3:
        return
    spans=[]
    for edit in edits:
        before,after=edit['before'],edit['after']
        start=text.find(before)
        end=start+len(before)
        if (start<0 or start!=text.rfind(before) or before==after
                or max(len(before),len(after))>300 or min(sum(c.isalnum() for c in s) for s in (before,after))<4
                or not after.strip() or after!=after.strip()
                or text[:start].split('\n')[-1].strip() or text[end:].split('\n')[0].strip()
                or any((unicodedata.category(c) in ('Cc','Cf','Co') and c not in '\n\t') or c=='\ufffd' for c in after)):
            return
        spans.append((start,end,after))
    boundary=len(text)
    for start,end,after in sorted(spans,reverse=True):
        if end>boundary:
            return
        text=text[:start]+after+text[end:]
        boundary=start
    if len(text)<=1600:
        return text


def reading(text,row):
    """A patch cannot mask an unreadable region or a second unresolved defect."""
    findings=[v['finding'] for v in (row,*row.get('checks',{}).values())]
    if not row['complete'] or 'unreadable' in findings:
        return
    if all(f in OK for f in findings):
        return text if not row['edits'] else None
    if row['finding'] not in OK:
        return apply_edits(text,row['edits'])


def verify_scope(p,rows):
    """Only changed, repairable PDF excerpts without a deterministic reading need another reader."""
    from . import contract as C
    if 'text_recovery' not in p or p['format']!='.pdf':
        return
    C.check(rows,C.proof_schema(p))
    wanted=[k for k,text in p['excerpts'].items() if k not in p['text_recovery']['local']
            and reading(text,rows[k]) not in (None,text) and all(map(anchored,rows[k]['edits']))]
    if not wanted:
        return
    refs=[f'p{k}.image' for k in wanted]
    return dict(p,excerpts={k:p['excerpts'][k] for k in wanted},
                proof_images={r:p['proof_images'][r] for r in refs},
                proof_focus={k:p['proof_focus'][k] for k in wanted if k in p.get('proof_focus',{})},
                verification_only=True)


def assess(p,rows,second):
    from . import contract as C
    plan=p['text_recovery']
    C.check(rows,C.proof_schema(p))
    L.require(plan['version']==VERSION and plan['sha']==p['bound']['sha']
              and plan['original']==E.digest(p['excerpts']) and plan['local'].keys()<=rows.keys(),
              'Unbound correction plan')
    scope=verify_scope(p,rows)
    if second is not None:
        L.require(scope,'Unexpected correction review')
        C.check(second,C.proof_schema(scope))
    effective=dict(p['excerpts'])
    history={}
    for k,text in p['excerpts'].items():
        row=rows[k]
        candidate=reading(text,row)
        local=plan['local'].get(k)
        if not local and candidate==text:
            continue
        record=history[k]=dict(original=text,proposed=candidate,status='needs_review',local=local)
        if local:
            expected=apply_edits(text,local['edits'])
            record.update(method=local['method'],page=local['page'])
        elif scope and k in scope['excerpts'] and second:
            expected=reading(text,second[k])
            record.update(method='independent original page readings',page=int(k),review=second[k])
        else:
            record['reason']='No complete independent correction'
            continue
        if expected and candidate:
            other=local or second[k]
            record['corroborated']=[e for e in row['edits'] if any(
                e['before']==v['before'] and e['after']==v['after'] for v in other['edits'])]
        if not candidate or candidate==text or candidate!=expected:
            record['reason']='Incomplete or disagreeing original readings'
            continue
        effective[k]=candidate
        record['status']='verified'
    proof=dict(source_sha256=plan['sha'],original_sha256=plan['original'],text_sha256=E.digest(effective),observations=rows,
               corrections=history,accept=all(v['status']=='verified' for v in history.values()))
    proof['passages_sha256']=E.digest(passages(p,proof))
    return proof


def anchored(edit):
    """Require a stable textual anchor for model-only repairs, not a guessed standalone value."""
    before,after=edit['before'],edit['after']
    words=lambda s:set(re.findall(r'[^\W\d_]+',s))
    numbers=lambda s:re.findall(r'\d+(?:[./:,-]\d+)*',s)
    digits=lambda s:sorted(c for c in s if c.isdigit())
    if sum(map(len,words(before)&words(after)))<4:
        return False
    if len(numbers(after))>=len(numbers(before)) or digits(before)==digits(after):
        return True
    # A single misread glyph within a word can look like a standalone quantity.
    return (len(before)==len(after) and all(
        a==b or a.isdigit() and b.isalpha() and (
            len(after[j+1:j+5])==4 and after[j+1:j+5].isalpha()
            or j>=4 and after[j-4:j].isalpha())
        for j,(a,b) in enumerate(zip(before,after))))


def same_context(source,quote,before,after):
    """Bind a citation to the same passage and surrounding lines in reading order."""
    if not quote or source.count(quote)!=1 or before.count(source)!=1 or after.count(source)!=1:
        return False
    # The quotation may be just a number. Include the complete source span and
    # its neighboring lines, including labels on a separate line or in a header.
    def window(text):
        start=text.index(source)
        end=start+len(source)
        return (text[:start].count('\n'),text[:start].split('\n')[-2:],
                text[end:].split('\n')[:2])
    return window(before)==window(after)


def restored_image_date(p,proof,claim,answers):
    """An original image date can corroborate an OCR repair, never the converse."""
    from . import document as D, passage_proof as P
    src=claim['source']
    quote=claim['quote']
    if (src not in p['images'] or not re.fullmatch(r'p\d+\.image',src)
            or not any(ch.isalpha() for ch in quote)):
        return False
    page=int(src[1:-6])
    if page not in p['coverage'].get('ocr',[]):
        return False
    for stage in ('initial','independent'):
        read=answers.get(stage,{})
        dates=[v for v in read.get('claims',[]) if v['field']=='date']
        if (len(dates)!=1 or dates[0]['source']!=src or dates[0]['value']!=claim['value']
                or not any(v['source']==src and v['legible'] for v in read.get('visuals',[]))
                or D.recover_literal(dates[0]['quote'],quote)!=quote):
            return False
    # Require one self-contained line at its original offset. Unchanged
    # digits alone cannot establish a date or its role.
    key=str(page)
    change=proof['corrections'].get(key)
    if not change or quote in change['original'] or change['proposed'].count(quote)!=1:
        return False
    for k,value in proof['accepted'].items():
        if p['passage_plan']['parts'][k]['unit']!=key or value.strip()!=quote:
            continue
        raw=P.original(p,k)
        numbers=lambda text:re.findall(r'\d+(?:[-./:]\d+)*',text)
        return (len(raw.strip().splitlines())==1 and numbers(raw)==numbers(quote)
                and sum(D.dated_line(claim['value'].split(':')[1],line)
                        for line in change['original'].splitlines())==1
                and len(proof['history'][k]['readings'])>=2)
    return False


def affected_citations(p,proof,claims,notes=(),*,answers=None):
    """A repair cannot validate an earlier classification made from the damaged text."""
    pages={int(k) for k,v in proof['corrections'].items()
           if v['status']=='verified' or 'passage_plan' in p and v['original']!=v['proposed']}
    if not pages:
        return []
    spans={r:str(a['unit']) for a in p['atoms'].values() if a['unit'] in pages for r in a['refs']}
    affected=set()
    restored=(p.get('source_review') and answers and 'date' in claims
              and restored_image_date(p,proof,claims['date'],answers))
    for key,claim in [*claims.items(),*(('date',v) for v in notes)]:
        if restored and key=='date' and claim['source']==claims['date']['source']:
            # Auxiliary visual observations are never action dates. Their role
            # conflicts are checked independently in document.metadata.
            continue
        for c in [claim,*claim.get('other_sections',[]),*claim.get('supporting_rows',[])]:
            for v in (c,c.get('corroboration',{})):
                src=v.get('source')
                if src not in spans or src not in p['spans'] and key not in ('date','reporting'):
                    continue
                change=proof['corrections'][spans[src]]
                quote=v['quote']
                if not same_context(p['spans'].get(src,quote),quote,change['original'],change['proposed']):
                    affected.add(key)
    return sorted(affected)


def effective_excerpts(p,proof):
    """Recover only the verified map for consumers. Raw evidence stays immutable."""
    excerpts=dict(p['excerpts'])
    if 'corrections' in proof:
        L.require(proof['source_sha256']==p['bound']['sha'] and proof['original_sha256']==E.digest(excerpts),
                  'Changed original excerpts')
        for k,v in proof['corrections'].items():
            if v['status']=='verified' or 'passage_plan' in p:
                L.require(excerpts[k]==v['original'],'Correction anchor changed')
                excerpts[k]=v['proposed']
    L.require(proof['text_sha256']==E.digest(excerpts),'Changed excerpt proof')
    return excerpts


def passages(p,proof):
    """Independent source ranges for private search, never a stitched transcription."""
    if not proof or 'corrections' not in proof:
        return []
    if 'passage_plan' in p:
        from . import passage_proof
        return passage_proof.passages(p,proof)
    effective=effective_excerpts(p,proof)
    out=[]
    for k,text in p['excerpts'].items():
        word=p.get('word_evidence',{}).get(k)
        if word and word['xml']!=effective[k]:
            continue
        page=int(k) if p['format']=='.pdf' else (
            p.get('word_evidence',{}).get(k,{}).get('printed') or {}).get('page')
        def add(start,end,value):
            if any(c.isalnum() for c in value):
                out.append(dict(source=k,page=page,start=start,end=end,text=value))
        change=proof['corrections'].get(k)
        if not change or change['status']=='verified':
            add(0,len(text),effective[k])
            continue
        # No partial text if the reviewer could not localize all damage, or
        # if a row needs the surrounding table to establish column semantics.
        row=proof['observations'][k]
        other=change.get('local') or change.get('review')
        if (p['format']!='.pdf' or page in p['coverage'].get('table_units',[])
                or any(v.get('finding')=='alignment' for source in (row,other or {})
                       for v in (source,*source.get('checks',{}).values()))
                or reading(text,row) is None):
            continue
        edits=list(row['edits'])
        if other:
            if change.get('local'):
                if apply_edits(text,other['edits']) is None:
                    continue
            elif reading(text,other) is None:
                continue
            edits.extend(other['edits'])
        # Exclude the union of both readers' edit ranges. Restore only exact,
        # independently corroborated replacements as separate searchable passages.
        cursor=0
        for e in sorted(edits,key=lambda e:text.index(e['before'])):
            start=text.index(e['before'])
            end=start+len(e['before'])
            if cursor<start:
                add(cursor,start,text[cursor:start])
            if cursor<=start and e in change.get('corroborated',[]):
                add(start,end,e['after'])
            cursor=max(cursor,end)
        if cursor<len(text):
            add(cursor,len(text),text[cursor:])
    if 'passages_sha256' in proof:
        L.require(proof['passages_sha256']==E.digest(out),'Changed searchable passages')
    return out


def page_states(p,proof):
    """The original remains available even with no usable transcription."""
    count=p['coverage']['units'] if p['format']=='.pdf' else p['coverage'].get('print_pages')
    states={str(n):'original_only' for n in range(1,(count or 0)+1)}
    for part in passages(p,proof):
        if part['page']:
            state=proof['corrections'].get(part['source'],{}).get('status','verified')
            states[str(part['page'])]='partial' if state!='verified' else 'verified_excerpts'
    for change in (proof or {}).get('corrections',{}).values():
        page=str(change.get('page'))
        if change['status']!='verified' and states.get(page)=='verified_excerpts':
            states[page]='partial'
    return states
