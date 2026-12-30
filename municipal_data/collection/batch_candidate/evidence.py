"""Source-only, read-only intake. No catalogue labels, past answers or evaluation data."""
from contextlib import closing
from collections import Counter
import json
import archive_review
from . import formats
from pathlib import Path
import re
import time
import ledger as L
import attribution
import process
import reader
import reclassify
import review_source
import office_pages
import large_pdf
import topic_sources

PILOT = (33626,33625,33624,33623,33195,33073,33459,33644,33022,33556,33527,33119,
         32796,32717,30817,32415,30851,33650,33659,33660,33631,31579,31557,33621,
         27569,31098,30474,28336,31128,33407)
REVISION="structure-3"


def digest(value):
    return L.sha(L.encode(value).encode())


def renderer(bound):
    module=large_pdf if bound.get('large_pdf') else review_source
    return digest([bound['sha'],L.digest(Path(module.__file__))])


def completing(bound):
    """An existing edition may only receive a gap update, never a second import."""
    info=bound.get('archive_info') or {}
    return bool(bound.get('archive') and bound.get('stage')=='stored'
                and bound.get('step') in ('done','recover')
                and bound.get('status') not in (None,'sealed_not_opened','archive_original_only','archive_verified_passages')
                and info.get('metadata_digest') and (info.get('gaps') or info.get('text_pages')==0))


def original_extraction(item):
    if item['doc'] and not item['extraction']:
        return process.extract(L.original(item),item['media'],[])
    L.require(Path(item['extraction']).resolve().is_relative_to(L.STATE.resolve()), 'Foreign extraction')
    return process.candidate(item)


def origin(ident):
    with closing(L.ledger('ro')) as db, closing(L.connect(L.ARCHIVE,'ro')) as arc:
        item = L.get(db,'items',ident)
        city = item['city']
        L.require(arc.execute("SELECT 1 FROM municipal_collection_scope WHERE municipality=? "
                              "AND collection_decision='collect'", (city,)).fetchone(), 'Out of scope')
        L.require(not item['owner'] or (item['expires'] or 0) <= time.time(), 'In use')
        L.require(reader.visible(arc,item) or item['stage']=='held' and reclassify.eligible(db,arc,item),
                  'Restricted or quarantined document')
        L.require(not db.execute("SELECT 1 FROM issues WHERE entity='item' AND ref=? "
                                 "AND category='Storage' AND resolved IS NULL",(ident,)).fetchone(),
                  'Unresolved storage problem')
        L.original(item)
        receipt = process.capture(db,item)
        verified = attribution.publisher(db,item,resolve_base=True)
        status = None
        archive_info={}
        external_digest=None
        if item['doc']:
            row = arc.execute('SELECT retrieval_status,text_pages,metadata_json FROM documents WHERE id=? AND sha256=? '
                              'AND municipality=?',(item['doc'],item['sha'],city)).fetchone()
            L.require(row and row[0]!='sealed_not_opened','Archive identity changed')
            status = row[0]
            meta=json.loads(row[2] or '{}')
            external_digest=(meta.get('collection_evidence') or {}).get('external_publication_sha256')
            archive_info=dict(text_pages=row[1],gaps=archive_review.gaps(meta),
                         verification=meta.get('text_validation'),metadata_digest=digest(meta))
        links=[dict(city=c,url=attribution.public_url(u),url_hash=digest(u),proof=digest(v))
               for c,u,v in db.execute("SELECT city,url,proof FROM links WHERE item=? ORDER BY city,url",(ident,))]
        previous=[r[0] for r in db.execute("SELECT item FROM links WHERE city=? AND url=? AND item<>?",
                                          (city,item['url'],ident))]
        prior=arc.execute('SELECT document_id FROM source_urls WHERE url=?',(item['url'],)).fetchone()
        binding = dict(id=ident, city=city, sha=item['sha'], revision=item['revision'],
                       archive=item['doc'], status=status, receipt=digest(receipt),
                       published=verified,links=links,other_editions=sorted(previous),
                       other_archive=prior[0] if prior and prior[0]!=item['doc'] else None,
                       archive_info=archive_info,stage=item['stage'],step=item['step'],
                       saved=Path(item['extraction']).stem if item['extraction'] else None,
                       url=attribution.public_url(receipt['request_url'] if 'listing' in receipt else receipt['final_url']))
        if item['size'] and item['size']>L.NORMAL_BYTES:
            binding['large_pdf']=True
        if (not verified and not previous and (not item['doc'] or external_digest)
                and (not prior or prior[0] in (item['doc'],'doc-'+item['sha'][:20]))):
            import checkpoint_publication
            external=checkpoint_publication.national(db,item,receipt)
            if not external and item['origin']=='monitor':
                import web_discovery
                external=web_discovery.publication(db,item,receipt)
            if external and (not item['doc'] or digest(external)==external_digest):
                # Reproduce only the original government binding on readback.
                # Never add it retroactively to an older archive receipt.
                binding['external_publication']=external
        return item, binding


def inspect_pdf(path, sections):
    import pymupdf
    flags = {}
    with pymupdf.open(path,filetype='pdf') as pdf:
        L.require(len(pdf)==len(sections),'PDF page count mismatch')
        for i, page in enumerate(pdf,1):
            text=sections[str(i)]
            images = [ (pymupdf.Rect(x['bbox']) & page.rect).get_area()/page.rect.get_area()
                       for x in page.get_image_info() ]
            reasons = []
            if sum(images)>=.22:
                reasons.append('image')
            if len(text.strip())<60 or '\ufffd' in text or len(page.get_text())>3*max(1,len(text)):
                reasons.append('sparse or suspect')
            if len(page.get_cdrawings())>=24 or len(re.findall(r'\d+',text))>=90:
                reasons.append('table')
            if reasons:
                flags[i]=reasons
    return flags


def layout(path,doc):
    """Original structure only. Numeric list markers propose boundaries, never labels."""
    import pymupdf
    sections=doc['sections']
    flags=inspect_pdf(path,sections)
    headings={}
    with pymupdf.open(path,filetype='pdf') as pdf:
        for _,title,n in pdf.get_toc():
            if n>0:
                headings.setdefault(str(n),[]).append(title)
        for n,page in enumerate(pdf,1):
            text=sections[str(n)]
            if (any(ord(c)<32 and c not in '\t\r\n' for c in text)
                    or re.search(r'[\ue000-\uf8ff]',text) or
                    len(re.findall(r'(?<!\w)\w(?!\w)',text))>max(16,len(text.split())*.4)):
                flags.setdefault(n,[]).append('suspect order')
            if page.rotation:
                flags.setdefault(n,[]).append('rotated')
    return flags,headings


def passages(key,text):
    n=int(key)
    rows=topic_sources.passages({'native':{key:text}},[n]).get(n,{})
    if ''.join(''.join(rows.values()).split())!=''.join(text.split()):
        rows={f'p{n}.{j//280+1:03}':text[j:j+280] for j in range(0,len(text),280)}
    return list(rows.values())


def structure(doc,flags,headings,images,sheets,word,*,keep_repeats=False):
    ext=doc['extension']
    pdf=ext=='.pdf'
    contents=doc['sections']
    spans,atoms,repeats={},{},{}
    margins=Counter()
    if pdf:
        for text in contents.values():
            lines=text.strip().splitlines()
            margins.update(set(lines[:2]+lines[-2:]))
    seen={}
    for key,text in sorted(contents.items(),key=lambda kv:int(kv[0])):
        n=int(key)
        pic=f'p{n}.image'
        if pdf and n in flags:
            atoms[f'p{n}']=dict(unit=n,kind='visual',refs=[pic])
            continue
        if not text.strip():
            continue
        if pdf:
            lines=text.strip().splitlines()
            for j in sorted(set(range(min(2,len(lines))))|set(range(max(0,len(lines)-2),len(lines)))):
                line=lines[j]
                if margins[line]>=3 and len(line.strip())>=8:
                    if line in seen:
                        repeats[f'p{n}:line{j+1}']=seen[line]
                        # An exact margin match is a layout hint, never permission
                        # to borrow the meaning of a line from another page.
                        if not keep_repeats:
                            lines[j]=''
                    else:
                        seen[line]=f'p{n}:line{j+1}'
            text='\n'.join(lines).strip()
            if not text:
                atoms[f'p{n}']=dict(unit=n,kind='visual',refs=[pic])
                images[pic]=dict(page=n)
                continue
        if ext=='.xlsx':
            for addr,cell in sheets[key]['cells'].items():
                if cell['visible'] is not None and cell['visible'].strip():
                    spans[f's{n}.{addr}']=cell['visible']
            refs=[r for r in spans if r.startswith(f's{n}.')]
            for j in range(0,len(refs),80):
                atoms[f's{n}.{j//80+1}']=dict(unit=n,kind='cells',refs=refs[j:j+80])
            continue
        parts=re.split(r'(?m)(?=^[ \t]*\d{1,3}[.)][ \t]+\S)',text) if pdf else [text]
        for j,part in enumerate(parts,1):
            if not part.strip():
                continue
            pieces=passages(key,part.strip())
            for start in range(0,len(pieces),32):
                prefix=f'u{n}.{j}.{start//32+1}'
                rows={prefix+'.'+str(k):v for k,v in enumerate(pieces[start:start+32],1)}
                kind='numbered' if len(parts)>1 and j>1 else 'paragraph' if word else 'passage'
                atoms[prefix]=dict(unit=n,kind=kind,refs=list(rows))
                spans.update(rows)
    if not pdf:
        for ref in images:
            atoms[ref]=dict(unit=0,kind='print',refs=[ref])
    L.require(atoms,'No reliable evidence')
    # Pack whole ranges. Keep a boundary passage or image on both sides as context only.
    groups=[]
    block=[]
    size=views=0
    units=set()
    for key,a in atoms.items():
        chars=sum(len(spans.get(r,'')) for r in a['refs'])
        count=sum(r in images for r in a['refs'])
        n=a['unit']
        if block and (views+count>5 or size+chars>15000 or len(block)>=24
                      or n not in units and (len(units)>=12 or str(n) in headings)):
            groups.append(block)
            block=[]
            units=set()
            size=views=0
        block.append(key)
        size+=chars
        views+=count
        units.add(n)
    if block:
        groups.append(block)
    sections={}
    for j,keys in enumerate(groups):
        context=[]
        if j:
            context.append(atoms[groups[j-1][-1]]['refs'][-1])
        if j+1<len(groups):
            context.append(atoms[groups[j+1][0]]['refs'][0])
        sections[f's{j+1:04}']=dict(keys=keys,context=context,metadata=j==0)
    return spans,atoms,sections,repeats


def excerpt(text,limit=1600):
    # Never cut mid-row, grapheme or word. Record only one continuous prefix.
    text=text.strip()
    if len(text)>limit:
        end=text.rfind('\n',0,limit+1)
        text=text[:end].rstrip() if end>0 else ''
    return text if any(c.isalnum() for c in text) else ''


def prepare(ident,*,selective=False):
    item,bound=origin(ident)
    path=L.original(item)
    saved=None
    if item['extraction']:
        L.require(Path(item['extraction']).resolve().is_relative_to(L.STATE.resolve()),'Foreign extraction')
        saved=process.candidate(item)
    return build(path,bound,process.extract(path,item['media'],[]),saved,selective=selective,item=item)


def build(path,bound,doc,saved,*,selective=False,item=None):
    """Build the same structural plan for local sizing and for sealed Desk intake."""
    L.require(doc['sha256']==bound['sha'],'Original changed during extraction')
    ext=doc['extension']
    if saved:
        L.require(saved['sections'].keys()==doc['sections'].keys() and saved['extension']==ext,
                  'Candidate section layout changed')
    images,flags,headings,sheets,word={},{},{},{},{}
    original_text=''
    proof_needed=selective and completing(bound) or not bound['archive'] or not bound['archive_info']['text_pages'] or bound['status']=='image_only_needs_text'
    defects=[]
    extraction=saved or doc
    if ext=='.pdf':
        flags,headings=layout(path,doc)
        for n in (saved or doc)['ocr']:
            flags.setdefault(int(n),[]).append('OCR')
        # Immutable render plan. Do not allocate hundreds of images for a deferred document.
        images={f'p{n}.image':dict(page=n) for n in flags}
        if proof_needed and (not saved or not any(t.strip() for t in saved['sections'].values())):
            pages=doc['empty']
            if pages:
                try:
                    extraction=process.extract(path,'application/pdf',pages)
                except Exception as e:
                    defects.append('OCR failed: '+str(e)[:140])
    elif ext in review_source.OFFICE:
        render=review_source.prepare(item,dict(extension=ext,sections={}))
        images={f'p{i}.image':v for i,v in enumerate(render['images'],1)}
        if ext=='.xlsx':
            pages,sheets=formats.workbook(path,render['workbook'])
            doc=dict(doc,sections=pages)
            extraction=doc
            if any(c['visible'] is None for s in sheets.values() for c in s['cells'].values()):
                defects.append('Unsupported cell format or error. Check original table.')
        if ext=='.docx':
            word=formats.paragraphs(path)
    elif ext=='.html':
        text,original_text=formats.article(path)
        doc=dict(doc,sections={'1':text})
        extraction=doc
    elif ext in ('.txt','.csv'):
        original_text=path.read_text(encoding='utf-8-sig')
    else:
        raise ValueError('No original reader for '+ext)
    spans,atoms,sections,repeats=structure(doc,flags,headings,images,sheets,word,
                                           keep_repeats=selective and ext=='.pdf')
    excerpts={}
    proof_images={}
    if proof_needed:
        for key,text in sorted(extraction['sections'].items(),key=lambda kv:int(kv[0])):
            # Seal the entire source unit. The proof planner splits requests, never
            # the coverage window. Empty PDF pages still need a visual disposition.
            # Outer tabs can be real empty cells, including a blank final amount.
            value=text.strip(' \r\n')
            if not value and ext!='.pdf':
                continue
            if ext!='.pdf' and ('\ufffd' in value or any(ord(c)<32 and c not in '\t\n\r' for c in value)):
                defects.append('Damaged extraction in unit '+key)
            excerpts[key]=value
            if ext=='.pdf':
                proof_images[f'p{key}.image']=dict(page=int(key))
        if not excerpts:
            defects.append('No complete searchable excerpt')
        if len(original_text)>60000 or len(images)>6 and ext in review_source.OFFICE:
            defects.append('Text proof needs scoped original views')
        if ext in review_source.OFFICE:
            proof_images=images
    counts={k:len(v.strip()) for k,v in doc['sections'].items()}
    scans=[int(k) for k,v in counts.items() if not v and 'image' in flags.get(int(k),[])]
    mode=('scan or graphics' if len(scans)==len(counts) else 'mixed' if scans else 'native')
    coverage=dict(units=len(counts),unit=doc['locators'].get('unit','physical page' if ext=='.pdf' else
                  'sheet' if sheets else 'section'),flags={str(k):v for k,v in flags.items()},
                  text_chars=counts,scan_candidates=scans,mode=mode,headings=headings,word=word,
                  repeated_margins=repeats,sampled=False,omitted_passages=0,missing_visual=[],
                  table_units=[k for k,v in flags.items() if 'table' in v] or list(sheets),
                  print_pages=len(images) if ext in review_source.OFFICE else None,
                  extraction='saved' if saved else 'local',ocr=extraction['ocr'])
    L.require(L.digest(path)==bound['sha'],'Original changed')
    return dict(revision=REVISION,bound=bound,format=ext,spans=spans,images=images,coverage=coverage,
                sections=sections,atoms=atoms,sheets=sheets,proof_images=proof_images,defects=defects,
                proof_needed=proof_needed,excerpts=excerpts,original_text=original_text,
                extraction=digest(extraction),render=renderer(bound))


def review_binding(sealed, current):
    """Keep later references to the identical external URL outside the sealed review."""
    publication = sealed.get('external_publication')
    if not publication or publication != current.get('external_publication'):
        return current
    original_links = sealed['links']
    if not original_links or any(link['city'] != sealed['city'] for link in original_links):
        return current
    added = [link for link in current['links'] if link not in original_links]
    primary_urls = {link['url_hash'] for link in original_links if link['url'] == publication['file']}
    if added and all(link['city'] != sealed['city'] and link['url_hash'] in primary_urls for link in added):
        return dict(current, links=[link for link in current['links'] if link in original_links])
    return current


def _render_source(p, receipt):
    from .store import delta
    item,b=origin(p['bound']['id'])
    b=review_binding(p['bound'],b)
    # A crash can leave the approved archive commit ahead of the ledger.
    # Only receipt replay may render this exact unchanged, already approved item.
    # Approval still verifies the archive bytes, metadata, signature and every search row.
    recovering=(receipt and b==p['bound'] and b['step']=='approved_storage'
                and not b['archive'] and not b['other_editions']
                and b['other_archive']=='doc-'+b['sha'][:20]
                and all(link['city']==b['city'] for link in b['links']))
    L.require((recovering or delta(p['bound'],b) in ('unchanged','additional URL'))
              and p['render']==renderer(b),
              'Stale source or rendering contract')
    return item


def materialize(p,images,*,receipt=False):
    if images and p.get('format') in review_source.OFFICE and any(isinstance(v,dict) for v in images.values()):
        return office_pages.materialize(_render_source(p,receipt),p,images)
    crops={k:v for k,v in images.items() if isinstance(v,dict) and 'region' in v}
    if crops:
        # Use the Desk's fixed, overlapping close-ups. No user paths or arbitrary renderer options.
        views=materialize(p,{k:v for k,v in images.items() if k not in crops},receipt=receipt)
        item=_render_source(p,receipt)
        for k,spec in crops.items():
            n,region=spec['page'],spec['region']
            L.require(p['format']=='.pdf' and k==f'p{n}.region{region}' and
                      type(n) is int and 1<=n<=p['coverage']['units'],'Invalid inspection page')
            views[k]=large_pdf.prepare(item,dict(extension='.pdf',sections={}),
                         p['coverage']['units'],[n],region=region)['images'][0]
        return {key:views[key] for key in images}
    selected=[v['page'] for v in images.values() if isinstance(v,dict)]
    if not selected:
        return images
    item=_render_source(p,receipt)
    views=large_pdf.prepare(item,dict(extension='.pdf',sections={}),p['coverage']['units'],selected)
    pages={f'p{i}.image':v for i,v in zip(selected,views['images'],strict=True)}
    for key, spec in images.items():
        if isinstance(spec,dict) and spec.get('preview'):
            # One fixed half-size catalogue view. Region tools keep the original
            # renderer's high resolution. Replay checks the rendered bytes.
            import base64
            import pymupdf
            pix=pymupdf.Pixmap(base64.b64decode(pages[key]))
            if max(pix.width,pix.height)>1200:
                pix.shrink(1)
                pages[key]=base64.b64encode(pix.tobytes('jpeg',jpg_quality=90)).decode()
    return pages
