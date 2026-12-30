"""Source-only tools for the opt-in reader. Addresses are local to one sealed packet."""
from bisect import bisect_right
from contextlib import closing
from pathlib import Path
import os
import re

import ledger as L
import document_investigation as investigation
import attribution
import process
import scope
import review_source
import office_pages
from . import date_evidence, evidence as E, formats, pricing, use_search, layout_review

LEGACY = 'source-agent-1'
V2 = 'source-agent-2'
V3 = 'source-agent-3'
V4 = 'source-agent-4'
V41 = 'source-agent-4.1'
V42 = 'source-agent-4.2'
V43 = 'source-agent-4.3'
V44 = 'source-agent-4.4'
V45 = 'source-agent-4.5'
V46 = 'source-agent-4.6'
V461 = 'source-agent-4.6.1'
V462 = 'source-agent-4.6.2'
V463 = 'source-agent-4.6.3'
V464 = 'source-agent-4.6.4'
V5 = 'source-agent-5'
CATALOGUE_FORMAT = 9
SOL_FORMAT = 10
DIRECT_DATE_POLICIES = (V464, V5)
DATE_POLICIES = (V463, *DIRECT_DATE_POLICIES)
REGISTER_POLICIES = (V461, V462, *DATE_POLICIES)
V47 = 'source-agent-4.7'
V48 = 'source-agent-4.8'
V49 = 'source-agent-4.9'
POLICY = V5
INFORMATION_DATE_VERSION = 6
DATE_REVIEW_VERSION = 2
DELIVERY_VERSION = 2
WORKSPACE_VERSION = 2
CRITICAL_REVIEW_VERSION = 4
# Latest enabled version for new work. Replaying a private candidate must
# never turn it on for a running collection.
COMPACT_REVIEW_VERSION = 4
SCOPE_INVESTIGATION = 2
SCOPE_TEXT_VERSION = 2
RELEVANCE_VERSION = 1
# The isolated cache trials have different date contracts. Keep their sealed inputs intact.
CACHE_TRIALS = (V47, V48, V49)
SPECIFIC_SUBJECT_POLICIES = (V49, V5)
SHARED_EVIDENCE_POLICIES = (V48, *SPECIFIC_SUBJECT_POLICIES)
CACHED_POLICIES = (V47, *SHARED_EVIDENCE_POLICIES)
SCREEN_POLICIES = (V46, *REGISTER_POLICIES, *CACHE_TRIALS)
SCOPE_POLICIES = (V45, *SCREEN_POLICIES)
OMISSION_POLICIES = (V43, V44, *SCOPE_POLICIES)
DEFINITION_POLICIES = (V42, *OMISSION_POLICIES)
PRESERVATION_POLICIES = (V41, *DEFINITION_POLICIES)
ARCHIVE_POLICIES = (V4, *PRESERVATION_POLICIES)
UPGRADABLE = ARCHIVE_POLICIES[:ARCHIVE_POLICIES.index(POLICY)]
SUBJECT_CHECKS = (V3, *ARCHIVE_POLICIES)
POLICIES = (LEGACY, V2, *SUBJECT_CHECKS)
MAX_VIEWS = 6
CATALOGUE_VIEWS = 16
MAX_CHARS = 24000
MAX_TOOLS = 24
# A text reader has four bounded inspection turns. A complete original
# fitting that allowance can be sent once instead of cycling through samples.
DOCUMENT_CHARS = 4 * MAX_CHARS


def active(p):
    return p.get('agent_policy') in POLICIES


def ordered(p):
    """Pin the delivery order and cache marks used by previously paid requests."""
    return p.get('agent_policy') == V5 and p.get('review_format') in (2, 3, 4, 5, 6, 7, 8, 9, SOL_FORMAT)


def sol_text(p):
    """Identify native text for evidence handling, independently of the reader model."""
    return (catalogue(p) and p['review_format']==SOL_FORMAT and p.get('catalogue_model')==pricing.SOL
            and not p['coverage']['ocr'] and not p.get('local_ocr_sha'))


def matched(p):
    """New text readers keep the same contract when changing provider."""
    return catalogue(p) and p['review_format'] >= 9


def catalogue(p):
    """A saved PDF keeps its original review format and evidence rules."""
    return p.get('agent_policy') == V5 and p.get('review_format') in (3, 4, 5, 6, 7, 8, 9, SOL_FORMAT)


def native_page(text):
    """Use the existing catalogue routing threshold for local scan recovery too."""
    return sum(c.isalnum() for c in text) >= 60


def searchable(p):
    if (p['format'] != '.pdf' or p['bound']['archive'] or p['coverage']['ocr']
            or p.get('scan', {}).get('mode') == 'full'):
        return False
    pages = p['coverage']['pages']
    # Routing measures text availability only. It makes no claim about reading
    # order, title, language, author, topic, date or transcription quality.
    return pages > 0 and 2 * sum(native_page(t) for t in p['excerpts'].values()) >= pages


def local_pdf_text(item, packet, *, saved=None):
    """Supplement missing or sparse text locally, preserving the native reading."""
    if saved is None:
        import local_ocr
        import pymupdf
        path = L.original(item)
        candidates = {int(k) for k,text in packet['excerpts'].items() if not native_page(text)}
        candidates.difference_update(packet['coverage']['ocr'])
        if not candidates:
            return
        if 'scan' in packet:
            pages = sorted(candidates.intersection(packet['scan']['pages']))
        else:
            with pymupdf.open(path, filetype='pdf') as pdf:
                pages = list(local_ocr.scans(pdf, candidates))
        if not pages:
            return
        obj, doc = process.extract_candidate(item, path, pages)
        saved = obj.stem
    else:
        L.require(re.fullmatch('[a-f0-9]{64}', saved), 'Invalid local OCR receipt')
        obj = L.STATE / 'objects' / saved[:2] / (saved + '.json')
        doc = E.original_extraction(dict(item, extraction=str(obj)))
    L.require(doc['extension']=='.pdf' and doc['sections'].keys()==packet['excerpts'].keys()
              and doc['sha256']==packet['bound']['sha'] and doc['ocr'], 'Local OCR source changed')
    packet['local_ocr_sha'] = saved
    for n in doc['ocr']:
        page = str(n)
        native, local = packet['excerpts'][page], doc['sections'][page]
        L.require(not native_page(native) and n not in packet['coverage']['ocr'],
                  'Local OCR cannot replace existing evidence')
        if local.strip() and local.strip() != native.strip():
            packet['excerpts'][page] = native + ('\n' if native else '') + local
            packet['coverage']['ocr'].append(n)


def text_pdf(p):
    """New PDF catalogue requests may also start from previously saved local OCR."""
    return (p['format'] == '.pdf' and not p['bound']['archive'] and p['coverage']['pages'] > 0
            and any(c.isalnum() for t in p['excerpts'].values() for c in t))


def authenticated(b, *, external=False):
    """External evidence authorizes investigation, never municipal attribution."""
    record=b.get('published')
    if external and b.get('external_publication'):
        if record or b['archive']:
            return False
        record=b['external_publication']
        if (not isinstance(record,dict) or not record.get('registered_name')
                or not record.get('publisher_host') or record['publisher_host']!=L.domain(b['url'])
                or not b['url'].startswith('https://')
                or not L.government_host(record['publisher_host']) and not
                (record.get('review_only') is True and record.get('shortlist_run') and record.get('intake_sha256'))):
            return False
        identity=record.get('candidate')
    else:
        identity=record.get('municipality') if isinstance(record,dict) else None
    return (isinstance(record, dict) and bool(b.get('city') and b.get('url') and b.get('sha'))
            and identity == b['city'] and record.get('file') == b['url']
            and record.get('sha256') == b['sha'] and (not b['archive'] or E.completing(b))
            and not b['other_editions'] and not b['other_archive']
            and all(v['city'] == b['city'] for v in b['links']))


def authority_named(name,text,*,separators=False):
    """A citation anchor only. A match in a contact address proves nothing."""
    if separators:
        # Retain every letter and every word boundary. Publishers can typeset
        # a multi-word name with a space, a hyphen or a Hebrew maqaf.
        def words(value):
            return re.sub(r'(?<=\w)\s*[-‐‑–־]\s*(?=\w)', ' ', value)
        name,text=words(name),words(text)
    return re.search(r'(?<!\w)'+re.escape(' '.join(name.split()))+r'(?!\w)',' '.join(text.split())) is not None


def external_pdf(p):
    return (p.get('agent_policy')==V5 and p.get('review_format')==SOL_FORMAT and p.get('format')=='.pdf'
            and p.get('catalogue_model')==pricing.SOL and bool(p['bound'].get('external_publication')))


PDF_REVIEW_VERSION = 1


def efficient_pdf(p):
    return p.get('pdf_review') == PDF_REVIEW_VERSION and sol_text(p) and not p['bound']['archive']


def pdf_layout(item, packet):
    """Add navigation hints and report whether substantial opening text has word positions."""
    import pymupdf
    packet['pdf_review'] = PDF_REVIEW_VERSION
    hints = {}
    positioned = True
    try:
        with pymupdf.open(L.original(item)) as doc:
            for page in range(min(2,len(doc))):
                lines = {}
                words = doc[page].get_text('words')
                if not words and native_page(packet['excerpts'].get(str(page+1),'')):
                    positioned = False
                for x,y,right,_,word,*_ in words[:600]:
                    if re.fullmatch(r'[0-9./,:–-]+',word):
                        lines.setdefault(round(y),[]).append((x,right,word))
                rows = []
                for y,words in sorted(lines.items()):
                    if not 2 <= len(words) <= 8:
                        continue
                    parts = []
                    end = None
                    for x,right,word in sorted(words):
                        if end is not None and -0.5 <= x-end <= 1.5:
                            parts[-1] += word
                        else:
                            parts.append(word)
                        end = right
                    # Keep split numbers and multi-number rows, drop isolated punctuation.
                    values = [v.strip('.,:–-') for v in parts if any(c.isdigit() for c in v)]
                    if len(values)>1 or any(v not in [w.strip('.,:–-') for _,_,w in words] for v in values):
                        rows.append(values)
                    if len(rows)==6:
                        break
                if rows:
                    hints[str(page+1)] = rows
    except (ValueError, RuntimeError, OSError):
        return False
    if hints:
        packet['number_rows'] = hints
    return positioned


def archive_index(packet):
    """Keep the full archive review, with the same native addresses as new PDFs."""
    if (packet['agent_policy']!=V5 or not packet['bound']['archive'] or packet['format']!='.pdf'
            or packet['coverage']['ocr'] or not any(t.strip() for t in packet['excerpts'].values())):
        return
    doc=investigation.Document(packet['bound']['sha'],packet['coverage']['pages'],
                               {int(n):v for n,v in packet['excerpts'].items()})
    if len(doc.text)==doc.count:
        packet['archive_index']=dict(investigation=investigation.VERSION,source_index=doc.binding())


def prepare(i, *, policy=POLICY, ocr_mode="after", catalogue_model=''):
    item, bound = E.origin(i)
    if bound.get('external_publication'):
        L.require(policy==V5 and catalogue_model==pricing.SOL,'External originals require independent PDF review')
    try:
        packet = build(item, bound, policy=policy, ocr_mode=ocr_mode, prefer_cells=True,
                       publisher_register=policy==V5 and not bound['archive'],
                       register_caption=policy==V5 and not bound['archive'])
    except ValueError as exc:
        if (policy!=V5 or bound['archive'] or not str(exc).startswith('Source preparation failed.')
                or E.original_extraction(item)['extension']!='.xlsx'):
            raise
        packet = build(item, bound, policy=policy, ocr_mode=ocr_mode, cells=True)
    if policy == V5:
        # An empty index explicitly disables relationship claims on this source.
        packet['meeting_index'] = []
        if not bound['archive']:
            packet['focused_review'] = 1
            packet['information_dates'] = INFORMATION_DATE_VERSION
            if INFORMATION_DATE_VERSION==6:
                packet['date_review'] = DATE_REVIEW_VERSION
                packet['calendar_version'] = 1
                packet['workspace_version'] = WORKSPACE_VERSION
                packet['critical_review'] = CRITICAL_REVIEW_VERSION
                if packet['format']!='.pdf':
                    packet['unit_delivery']=1
        # Existing runs without a catalogue choice keep their full review.
        if catalogue_model and packet['format']=='.pdf' and not bound['archive']:
            L.require(catalogue_model in (pricing.SOL, pricing.LUNA, pricing.TERRA, scope.AGENT_CODEX_MODEL), 'Unknown catalogue model')
            local_pdf_text(item, packet)
            L.require(text_pdf(packet), 'No readable text after local OCR. Inspect the original locally.')
        version = SOL_FORMAT if catalogue_model==pricing.SOL else CATALOGUE_FORMAT
        packet['review_format'] = version if catalogue_model and text_pdf(packet) else 2
        archive_index(packet)
        if catalogue(packet):
            packet['catalogue_model'] = catalogue_model
            if version==SOL_FORMAT:
                packet['sol_all_pdfs']=True
                packet['investigation_version']=investigation.VERSION
                packet['delivery_version']=DELIVERY_VERSION
            native = sol_text(packet) and not bound['archive']
            positioned = native and pdf_layout(item, packet)
            if version==SOL_FORMAT and packet.get('information_dates')==6:
                packet['relevance_review']=RELEVANCE_VERSION
                # The shorter contract is for positioned PDF text. Keep the
                # existing review for local OCR and scans that expose a long
                # text alternative without selectable words. Replays keep
                # the version sealed at preparation, even after a restart.
                packet['compact_review']=COMPACT_REVIEW_VERSION if positioned else 4
                # Opt in only for a measured API trial. Seal the choice so a
                # restart or a change in the environment cannot alter receipts.
                if os.environ.get('COLLECTION_CACHE_OPENINGS') == '1':
                    packet['cache_opening'] = 1
            if native:
                date_evidence.supplement(item, packet)
    if policy in DIRECT_DATE_POLICIES and not item.get('doc'):
        import meetings
        index = meetings.catalogue(item) if policy == V5 else None
        if index:
            packet['meeting_index'] = index
        options=meetings.candidates(item,catalogue_rows=index)
        if not options:
            # The register may simply call it "Appendix". Use heading numbers as hints only.
            heading=packet['excerpts'].get('1','')[:240]
            options=meetings.candidates(item,' '.join(re.findall(r'(?<!\d)\d{2,6}(?!\d)',heading)),catalogue_rows=index)
        if options:
            packet['meeting_candidates']=options
    # 4.7 was limited to PDFs the readers could inspect in one group.
    # Choose before sealing. Rebuild and resume always honor the saved policy.
    if policy == V47 and packet['format'] == '.pdf' and packet['coverage']['pages'] > MAX_VIEWS:
        packet['agent_policy'] = V46
    return packet


def build(item, bound, *, policy=POLICY, ocr_mode="after", cells=False, prefer_cells=False,
          publisher_register=False,register_caption=False):
    path = L.original(item)
    L.require(policy in POLICIES and authenticated(bound,external=policy==V5) and item['city'] == bound['city'],
              'Missing publisher or conflicting original')
    doc = E.original_extraction(item)
    ext = doc['extension']
    texts = doc['sections']
    if external:=bound.get('external_publication'):
        L.require(ext=='.pdf' and any(authority_named(external['registered_name'],t,separators=policy==V5)
                                     for t in texts.values()),
                  'No citable municipal name in this external original. Verify jurisdiction before classification.')
    flags, headings, images = {}, {}, {}
    direct=None
    if prefer_cells and ext=='.xlsx' and policy==V5 and not bound['archive']:
        # A print converter can move the same heading on successive renders.
        # Use the actual sheet and cell addresses when no print evidence is needed.
        direct=formats.original_cells(path,complete=True)
    if ext == '.pdf':
        flags, headings = E.layout(path, doc)
        for n in doc['ocr']:
            flags.setdefault(n, []).append('OCR')
        pages = len(texts)
    elif direct:
        texts=direct
        pages=0
    elif cells:
        L.require(ext=='.xlsx' and policy==V5 and not bound['archive'],'Invalid workbook fallback')
        texts=formats.original_cells(path)
        pages=0
    elif ext in review_source.OFFICE:
        if policy==V5:
            images=office_pages.prepare(item,ext)
        else:
            printed = review_source.prepare(item, dict(extension=ext, sections={}))
            images = {f'p{n}.image': v for n, v in enumerate(printed['images'], 1)}
        pages = len(images)
    elif ext in ('.txt', '.csv'):
        L.require(texts == {'1': path.read_text(encoding='utf-8-sig')}, 'Changed source text')
        pages = 0
    elif ext == '.html':
        # Use the actual article markup. Never release HTML as a searchable transcription.
        texts = {'1': formats.article(path)[1]}
        pages = 0
    else:
        raise ValueError('Original viewer unavailable for ' + ext)
    L.require(L.digest(path) == bound['sha'], 'Changed original')
    packet = dict(agent_policy=policy, revision=E.REVISION, classification_mode='verify',
                source_review=True, selective=True, proof_needed=True, bound=bound,
                format=ext, extraction=bound['saved'], excerpts=texts, images=images,
                coverage=dict(units=len(texts), pages=pages, ocr=doc['ocr'], headings=headings,
                              flags={str(k): v for k, v in flags.items()}),
                render=E.renderer(bound))
    if cells or direct:
        packet['literal_cells']=True
        if direct:
            packet['direct_cells']=1
    if ocr_mode != 'after' and ext == '.pdf':
        import local_ocr
        import pymupdf
        L.require(ocr_mode in ('local','targeted','full'), 'Unknown scan mode')
        with pymupdf.open(path, filetype='pdf') as pdf:
            pages = list(local_ocr.scans(pdf))
        if pages:
            packet['scan'] = dict(mode=ocr_mode, pages=pages)
    if policy in REGISTER_POLICIES and ext == '.pdf':
        with closing(L.ledger('ro')) as db:
            register = attribution.register_date(db, item, whole_row=policy in DATE_POLICIES,
                                                 include_caption=register_caption)
            if not register and publisher_register and (bound.get('published') or {}).get('anchorSha256'):
                register=attribution.register_date(db,item,whole_row=True,publication=bound['published'],
                                                   include_caption=register_caption)
        if register:
            packet['register_date'] = register
    return packet


def seal_guidance(p):
    # Keep previous receipts and experimental reader contracts reproducible.
    if (p.get('compact_review')==4 and p.get('focused_review')==1 and p.get('format')=='.pdf'
            and not p['bound']['archive'] and not any(k in p for k in
                ('reader_flow','layout_review','record_review','cache_opening','developer_rules'))):
        p['evidence_guidance']=1
        hit=use_search.candidate(p)
        if hit:
            p['notice_hint']=hit


def rebuild(item, packet):
    original = build(item, packet['bound'], policy=packet['agent_policy'], cells=packet.get('literal_cells',False),
                     prefer_cells='direct_cells' in packet,
                     publisher_register=bool(packet.get('register_date',{}).get('anchorSha256')),
                     register_caption=packet.get('critical_review')==4,
                     ocr_mode=packet.get('scan', {}).get('mode', 'after'))
    if packet['agent_policy'] in SCOPE_POLICIES and 'scope_years' in packet:
        original['scope_years']=packet['scope_years']
        if packet.get('require_year') and packet['agent_policy'] in REGISTER_POLICIES:
            original['require_year']=True
    if packet.get('information_dates') in (1,2,3,4,5,6) and packet['agent_policy']==V5 and not packet['bound']['archive']:
        if 'focused_review' in packet:
            original['focused_review'] = 1
        original['information_dates'] = packet['information_dates']
        if packet.get('date_review') in (1,DATE_REVIEW_VERSION) and packet['information_dates']==6:
            original['date_review'] = packet['date_review']
            # A new parser can change which correction comes next. Historical
            # requests must reconstruct the original validation decisions.
            if 'calendar_version' in packet:
                L.require(type(packet['calendar_version']) is int and packet['calendar_version']==1,
                          'Unknown calendar validation version')
                original['calendar_version']=1
            if 'workspace_version' in packet:
                version=packet['workspace_version']
                L.require(type(version) is int and version in (1,WORKSPACE_VERSION),'Unknown evidence workspace')
                original['workspace_version'] = version
                if 'critical_review' in packet and version==2:
                    critical=packet['critical_review']
                    L.require(type(critical) is int and critical in (1,2,3,CRITICAL_REVIEW_VERSION),
                              'Unknown critical field review')
                    original['critical_review']=critical
                if 'unit_delivery' in packet and version==2 and original['format']!='.pdf':
                    original['unit_delivery']=1
    if ordered(packet):
        original['review_format'] = packet['review_format']
    if 'archive_index' in packet:
        archive_index(original)
    if catalogue(packet) and packet['review_format'] >= 8 and 'local_ocr_sha' in packet:
        local_pdf_text(item, original, saved=packet['local_ocr_sha'])
    if catalogue(packet):
        original['catalogue_model'] = packet.get('catalogue_model')
        if 'sol_all_pdfs' in packet and original.get('review_format')==SOL_FORMAT:
            original['sol_all_pdfs']=True
            if 'investigation_version' in packet:
                original['investigation_version']=investigation.VERSION
                if 'delivery_version' in packet:
                    version=packet['delivery_version']
                    L.require(type(version) is int and version in (1,DELIVERY_VERSION),'Unknown investigation delivery')
                    original['delivery_version']=version
        if 'relevance_review' in packet and original.get('information_dates')==6 and original.get('review_format')==SOL_FORMAT:
            original['relevance_review']=RELEVANCE_VERSION
        if 'compact_review' in packet:
            L.require(valid_review(packet), 'Unknown compact review contract')
            original['compact_review']=packet['compact_review']
            if 'cache_opening' in packet:
                original['cache_opening'] = 1
        if efficient_pdf(packet):
            pdf_layout(item, original)
            date_evidence.supplement(item, original, replay=True, saved=packet.get("date_ocr_sha"))
            if packet.get('delivery_version')==2 and 'graphic_page' in packet:
                # Only the page number is a navigation hint. Replay the exact
                # sealed image, without depending on the current OCR installation.
                n=packet['graphic_page']
                L.require(type(n) is int and n in (1,original['coverage']['pages']),'Invalid graphic date page')
                original['graphic_page']=n
    if packet['agent_policy']==V5 and 'meeting_index' in packet:
        original['meeting_index']=packet['meeting_index']
    if 'meeting_candidates' in packet:
        # Frozen hints are part of the authenticated request. Recheck the chosen parent at storage.
        original['meeting_candidates']=packet['meeting_candidates']
    if packet.get('scope_investigation') or 'date_relevance' in packet:
        seal_scope(original, item['id'], previous=packet, item=item)
    if 'record_review' in packet:
        L.require(valid_review(packet), 'Invalid record review')
        original['record_review']=packet['record_review']
    if 'developer_rules' in packet:
        L.require(valid_review(packet), 'Invalid signed-in rule placement')
        original['developer_rules']=True
    if 'reader_flow' in packet:
        L.require(valid_review(packet), 'Invalid reader flow')
        original['reader_flow']=packet['reader_flow']
        if packet['reader_flow']>=4:
            from . import reader_flow
            reader_flow.seal_overlay(original,item)
    if 'layout_review' in packet:
        # Navigation only. Never consult current deployment settings or weights on replay.
        L.require(layout_review.valid(packet), 'Invalid layout review binding')
        original['layout_review'] = packet['layout_review']
    if 'nonbidder_run' in packet:
        L.require(valid_review(packet), 'Invalid non-bidder declaration')
        original['nonbidder_run'] = packet['nonbidder_run']
    if 'use_search' in packet:
        L.require(use_search.valid(packet), 'Invalid use search binding')
        original['use_search'] = use_search.candidate(original)
        L.require(original['use_search'] == packet['use_search'], 'Changed use search candidate')
    if 'evidence_guidance' in packet or 'notice_hint' in packet:
        seal_guidance(original)
        L.require('evidence_guidance' in original and valid_review(packet)
                  and original.get('notice_hint')==packet.get('notice_hint'),'Changed evidence guidance')
    if selected := packet.get('selected_review'):
        fields={'job','signature','model'}
        if 'effort' in selected:
            L.require(selected['effort']=='low' and selected['model']=='gpt-6.3-astra','Invalid selected review effort')
            fields.add('effort')
        L.require(set(selected)==fields and type(selected['job']) is int
                  and selected['job']>0 and isinstance(selected['model'],str) and selected['model']
                  and len(selected['signature'])==64 and packet['bound']['step']=='merge',
                  'Invalid selected review binding')
        original['selected_review']=selected
    return original


def word_screen(item, packet):
    """Reuse the exact Office print, including headers, tables and embedded graphics."""
    import pymupdf
    with office_pages.printed(item,packet['format']) as (folder,manifest):
        if manifest.keys()!=packet['images'].keys():
            return
        if any(isinstance(v,dict) for v in packet['images'].values()) and manifest!=packet['images']:
            return
        pages={}
        views=[]
        size=0
        with pymupdf.open(folder/'source.pdf') as doc:
            if len(doc)!=packet['coverage']['pages']:
                return
            for n,page in enumerate(doc,1):
                text=page.get_text()
                size+=len(text)
                if size>DOCUMENT_CHARS or '\ufffd' in text:
                    return
                pages[str(n)]=text
                if n==1 or len(text.strip())<60 or page.get_image_info() or len(page.get_cdrawings())>=24:
                    views.append(f'p{n}.image')
                    if len(views)>review_source.MAX_PAGES:
                        return
        if sum(4*(((folder/f"{manifest[k]['page']}.jpg").stat().st_size+2)//3)
               for k in views)>review_source.MAX_IMAGES:
            return
        return dict(pages=pages,views=views)


def seal_scope(packet, i, *, previous=None, item=None):
    # Never change the evidence contract on replay of an existing request.
    if (packet.get('information_dates')==6 and packet.get('require_year') and packet.get('scope_years')
            and (previous is None or previous.get('date_relevance')==1)):
        packet['date_relevance']=1
        if (packet.get('format')=='.xlsx' and packet.get('unit_delivery')
                and not packet['bound']['archive'] and len(packet['excerpts'])>1
                and (packet['coverage']['pages'] or packet.get('direct_cells'))
                and (previous is None or 'sheet_screen' in previous)):
            from . import sheet_screen
            try:
                selection=sheet_screen.screen(item or E.origin(i)[0],packet)
            except (OSError, RuntimeError, ValueError, KeyError, sheet_screen.BadZipFile):
                if previous is not None:
                    raise
                selection=None
            if selection:
                packet['sheet_screen']=selection
        if (packet.get('format') in ('.docx','.doc','.rtf') and packet.get('unit_delivery')
                and packet['coverage']['pages']>MAX_VIEWS
                and not any(str(y) in text for text in packet['excerpts'].values() for y in packet['scope_years'])
                and not (packet.get('date_warnings') or packet.get('meeting_candidates')
                         or packet.get('register_date') or packet['coverage'].get('ocr'))
                and (previous is None or 'word_screen' in previous)):
            original=item or E.origin(i)[0]
            try:
                screen=word_screen(original,packet)
            except (OSError, RuntimeError, ValueError):
                # Optional navigation may fail. Never downgrade a sealed review.
                if previous is not None:
                    raise
                return
            if screen:
                packet['word_screen']=screen
    if not (packet.get('delivery_version') and packet.get('relevance_review')
            and packet.get('scope_years') and packet.get('require_year')):
        return
    packet['scope_investigation']=(1 if previous and previous.get('scope_investigation')==1
                                   else SCOPE_INVESTIGATION)
    if previous is None or 'scope_text_version' in previous:
        packet['scope_text_version']=(1 if previous and previous.get('scope_text_version')==1
                                      else SCOPE_TEXT_VERSION)
    import publisher_context
    publisher_context.attach(packet, i, previous=previous)


def current_catalogue(p):
    if p['review_format']==SOL_FORMAT:
        return text_pdf(p) and p.get('catalogue_model')==pricing.SOL
    if p['review_format'] >= 8:
        return text_pdf(p) and p.get('catalogue_model') in (pricing.LUNA, pricing.TERRA, scope.AGENT_CODEX_MODEL)
    return searchable(p) and p.get('catalogue_model') == pricing.LUNA


def current(p):
    return (active(p) and valid_review(p) and p['revision'] == E.REVISION and p['classification_mode'] == 'verify'
            and (current_catalogue(p) if catalogue(p) else 'catalogue_model' not in p)
            and p['selective'] and p['source_review'] and p['proof_needed']
            and authenticated(p['bound'],external=external_pdf(p)) and p['extraction'] == p['bound']['saved']
            and p['coverage']['units'] == len(p['excerpts'])
            and not {'resolution_policy', 'investigation_policy', 'read_policy'}.intersection(p)
            and p['render'] == E.renderer(p['bound']))


def valid_review(p):
    if 'calendar_version' in p and (type(p['calendar_version']) is not int or p['calendar_version']!=1
            or p.get('information_dates')!=6 or p.get('agent_policy')!=V5 or not p.get('date_review')):
        return False
    if 'evidence_guidance' in p and (type(p['evidence_guidance']) is not int or p['evidence_guidance']!=1
            or p.get('compact_review')!=4 or p.get('format')!='.pdf'):
        return False
    if 'notice_hint' in p and ('evidence_guidance' not in p or not use_search.valid(p,field='notice_hint')):
        return False
    if 'record_review' in p:
        if (type(p['record_review']) is not int or p['record_review'] not in (2, 3, 5, 6, 7)
                or (p['record_review']==7 and not p.get('developer_rules'))
                or p.get('information_dates') != 6
                or not (p.get('developer_rules') is True or p.get('reader_flow') == 9)):
            return False
    if 'developer_rules' in p:
        from . import reader_flow
        if p['developer_rules'] is not True or 'reader_flow' in p or not reader_flow.eligible(p):
            return False
    if 'number_view' in p and (p.get('reader_flow') != 9 or p['number_view'] is not True):
        return False
    if 'overlay_page' in p and (p.get('reader_flow') not in (4,5,6,7,8,9) or type(p['overlay_page']) is not int
            or type(p.get('coverage',{}).get('pages')) is not int
            or not 1 <= p['overlay_page'] <= p['coverage']['pages']):
        return False
    if 'reader_flow' in p:
        from . import reader_flow
        if not reader_flow.eligible(p, p['reader_flow']):
            return False
    # Pre-existing workers keep the precise questions their receipts authenticate.
    if 'layout_review' in p and not layout_review.valid(p):
        return False
    if 'nonbidder_run' in p and not (
            type(p['nonbidder_run']) is int and p['nonbidder_run'] > 0
            and p.get('compact_review') == 4 and p.get('focused_review') == 1
            and p.get('bound', {}).get('archive') is None and p.get('format')=='.pdf'):
        return False
    if 'use_search' in p and (not p.get('nonbidder_run') or not use_search.valid(p)):
        return False
    if 'cache_opening' in p and not (
            p.get('compact_review') in (2,3,4,5,6,7) and type(p['cache_opening']) is int and p['cache_opening'] == 1):
        return False
    return 'compact_review' not in p or (
        type(p['compact_review']) is int and p['compact_review'] in (1,2,3,4,5,6,7)
        and p.get('format')=='.pdf' and 'graphic_page' not in p
        and catalogue(p) and p['review_format']==SOL_FORMAT and p.get('catalogue_model')==pricing.SOL
        and p.get('information_dates')==6 and p.get('workspace_version')==2
        and p.get('critical_review')==4 and p.get('delivery_version')==2 and p.get('relevance_review')==1)


class Source:
    """An address selects exact offsets. A display boundary never establishes meaning."""
    def __init__(self, packet, *, role='initial'):
        L.require(valid_review(packet),'Unknown compact review contract')
        self.p = packet
        if 'archive_index' in packet:
            rebuilt=dict(packet)
            del rebuilt['archive_index']
            archive_index(rebuilt)
            L.require(rebuilt.get('archive_index') and rebuilt['archive_index']==packet['archive_index'],
                      'Changed archive index')
        self.catalogue = catalogue(packet)
        self.text_first = self.catalogue and packet['review_format'] >= 8
        # Format 8 sends text first and permits focused visual follow-ups only.
        self.view_limit = CATALOGUE_VIEWS if self.catalogue and packet['review_format'] >= 6 else MAX_VIEWS
        if self.text_first:
            self.view_limit = 2
        self.pdf = packet['format'] == '.pdf'
        self.pages = packet['coverage']['pages']
        self.skipped_units = set()
        self.skipped_pages = set()
        if 'sheet_screen' in packet:
            from . import sheet_screen
            self.skipped_units, self.skipped_pages = sheet_screen.exclusions(packet)
        self.role = role
        self.workspace = 'workspace_version' in packet
        if 'critical_review' in packet:
            L.require(type(packet['critical_review']) is int and packet['critical_review'] in (1,2,3,CRITICAL_REVIEW_VERSION)
                      and packet.get('workspace_version')==2 and packet.get('information_dates')==6,
                      'Unknown critical field review')
        if 'caption' in packet.get('register_date',{}):
            L.require(packet.get('critical_review')==4 and packet['register_date']['document']==packet['bound']['sha'],
                      'Register caption must match the reviewed file')
        self.unit_delivery='unit_delivery' in packet
        if 'direct_cells' in packet:
            L.require(type(packet['direct_cells']) is int and packet['direct_cells']==1
                      and packet['format']=='.xlsx' and packet.get('literal_cells') is True
                      and self.unit_delivery and not self.pages and not packet['images'],
                      'Invalid direct workbook evidence')
        if self.unit_delivery:
            L.require(not self.pdf and packet.get('workspace_version')==2
                      and type(packet['unit_delivery']) is int and packet['unit_delivery']==1,
                      'Unknown text unit delivery')
        if self.workspace:
            L.require(type(packet['workspace_version']) is int and packet['workspace_version'] in (1,WORKSPACE_VERSION)
                      and packet.get('date_review')==DATE_REVIEW_VERSION and packet['agent_policy']==V5
                      and not packet['bound']['archive'], 'Unknown evidence workspace')
        self.document = None
        self.unit_index = None
        self.compact = False
        if 'delivery_version' in packet:
            L.require(type(packet['delivery_version']) is int and packet['delivery_version'] in (1,DELIVERY_VERSION)
                      and 'investigation_version' in packet,
                      'Unknown investigation delivery')
        if 'graphic_page' in packet:
            n=packet['graphic_page']
            L.require(packet.get('critical_review')!=4 and packet.get('delivery_version')==2 and efficient_pdf(packet) and self.pdf
                      and type(n) is int and n in (1,self.pages) and str(n) in packet['excerpts'],
                      'Invalid graphic date page')
        if 'investigation_version' in packet:
            L.require(packet['investigation_version']==investigation.VERSION and self.text_first
                      and self.pdf and packet.get('sol_all_pdfs'), 'Unknown document investigation')
            self.document = investigation.Document(packet['bound']['sha'], self.pages,
                {int(n):t for n,t in packet['excerpts'].items()}, ocr=packet['coverage']['ocr'])
            self.lines = {str(n):x for n,x in self.document.offsets.items()}
            self.sizes = {u:len(x)-1 for u,x in self.lines.items()}
            self.compact = 'delivery_version' in packet and (
                self.whole_date_review() or bool(packet.get('scope_investigation')))
            return
        if self.workspace and not self.pdf and packet['excerpts']:
            # Office text units and printed pages have unrelated numbers. Reuse the
            # shared interval workspace without granting a print view for a text unit.
            units={int(n):text for n,text in packet['excerpts'].items()}
            self.unit_index=investigation.Document(packet['bound']['sha'],max(units),units,width=MAX_CHARS)
            self.lines={str(n):x for n,x in self.unit_index.offsets.items()}
            self.sizes={u:len(x)-1 for u,x in self.lines.items()}
            return
        self.lines = {}
        for unit, text in packet['excerpts'].items():
            offsets = [0]
            for line in text.splitlines(keepends=True):
                end = offsets[-1] + len(line)
                if packet['agent_policy'] != LEGACY:
                    # Even a single unwrapped article must be possible to inspect.
                    width = (investigation.LINE_WIDTH if 'archive_index' in packet
                             else MAX_CHARS // MAX_TOOLS if self.text_first else MAX_CHARS)
                    offsets.extend(range(offsets[-1]+width,end,width))
                offsets.append(end)
            self.lines[unit] = offsets
        self.sizes = {u: len(x)-1 for u, x in self.lines.items()}

    def overview(self):
        c = self.p['coverage']
        return dict(format=self.p['format'], print_pages=self.pages, lines=self.sizes,
                    **({'sheet_screen':self.p['sheet_screen']} if self.skipped_units else {}),
                    headings=c['headings'], layout_hints=c['flags'], ocr=c['ocr'],
                    publication=self.p['bound']['published'])

    def compact_units(self):
        """Supply a bounded original as one source, independent of paragraph count."""
        if self.unit_delivery and self.unit_index:
            # A paragraph is a text address, not an extra tool invocation.
            # Bound both source and address overhead. Text-only workbooks get
            # the same maximum full-text allowance as complete PDF openings.
            sizes=sorted(((u,n) for u,n in self.sizes.items() if u not in self.skipped_units),
                         key=lambda pair:int(pair[0]))
            keys=[f't{u}:1-{n}' for u,n in sizes if n]
            if (len(keys)<=512 and sum(n for _,n in sizes)<=2048
                    and sum(len(self.p['excerpts'][u]) for u,_ in sizes)<=self.unit_budget()):
                return keys
            return []
        if (not self.unit_index or self.pages>self.view_limit or
                sum(map(len,self.p['excerpts'].values()))>MAX_CHARS):
            return []
        keys=[f't{u}:1-{n}' for u,n in self.sizes.items() if n]
        return keys if len(keys)+self.pages<=MAX_TOOLS else []

    def unit_budget(self):
        return DOCUMENT_CHARS if self.unit_delivery and not self.pages else MAX_CHARS

    def inspection(self, ref):
        """Clip an inspection to real lines. Citations always use strict location()."""
        key=self.address(ref)
        m=re.fullmatch(r't([1-9]\d*):([1-9]\d*)-([1-9]\d*)',key)
        if m and int(m[2])<=self.sizes.get(m[1],0)<int(m[3]):
            return f't{m[1]}:{m[2]}-{self.sizes[m[1]]}'
        return key

    def date_correction(self):
        return self.p.get('date_review') and (self.text_first or self.unit_index and not self.pages)

    def displayed(self, ref, keys):
        """Only exact views or completely contained line intervals count as delivered."""
        key=self.address(ref)
        if key in keys:
            return True
        match=re.fullmatch(r't([1-9]\d*):([1-9]\d*)-([1-9]\d*)',key)
        if not match:
            return False
        unit,a,b=match.groups()
        return int(a)<=int(b) and contains(keys,unit,int(a),int(b))

    def address(self, ref):
        """Expand exact shorthand only. This neither opens nor grants a citation."""
        key = ref.strip()
        if re.fullmatch(r'p[1-9]\d*', key):
            return key + '.image'
        if re.fullmatch(r't[1-9]\d*', key) and key[1:] in self.sizes:
            if self.unit_delivery and not self.sizes[key[1:]]:
                return key
            return key + ':1-' + str(self.sizes[key[1:]])
        if re.fullmatch(r't[1-9]\d*:[1-9]\d*', key):
            return key + '-' + key.split(':')[1]
        return key

    def select(self, refs, seen):
        """A PDF interval identifies its own full view, but cannot grant unseen pixels."""
        keys = list(dict.fromkeys(self.address(k) for k in refs))
        for key in list(keys):
            if key.startswith('t') and self.pdf and not self.text_first:
                page = self.location(key)['page']
                view = f'p{page}.image'
                L.require(view in seen, f'Open {view} before citing {key}')
                if view not in keys:
                    keys.append(view)
        return keys

    def reopen(self, refs):
        """Use exact locations for recovery. Never run a submitted citation as a search."""
        commands = {}
        for ref in refs:
            key = self.address(ref)
            try:
                if key.startswith('p'):
                    self.view(key)
                else:
                    loc = self.location(key)
                    if self.pdf and not self.text_first:
                        commands[f"p{loc['page']}.image"] = None
                commands[key] = None
            except ValueError:
                # A broken line or region address can locate its page for the
                # next inspection. It still grants no evidence at submission.
                hint = re.match(r'[pt]([1-9]\d*)(?=[:.])', key)
                if self.pdf and not self.text_first and hint and hint[1] in self.lines:
                    commands[f'p{hint[1]}.image'] = None
                continue
        views = [k for k in commands if k.startswith('p')]
        text = [k for k in commands if k.startswith('t')]
        if ordered(self.p):
            # Match the public page order across readers. open() returns any overflow
            # for explicit inspection. Reopening never grants an unserved address.
            views.sort(key=lambda k: (int(k[1:k.index('.')]), not k.endswith('.image')))
            return views + text
        return (views[:MAX_VIEWS] + text)[:MAX_TOOLS]

    def location(self, key):
        match = re.fullmatch(r't([1-9]\d*):([1-9]\d*)-([1-9]\d*)', key)
        L.require(match, 'Use tUNIT:FIRST-LAST')
        unit, first, last = match.groups()
        a, b = int(first), int(last)
        L.require(unit in self.lines and a <= b <= self.sizes[unit], 'Unknown text range')
        if self.document:
            return self.document.locate(int(unit),a,b)
        start, end = self.lines[unit][a-1], self.lines[unit][b]
        return dict(source=unit, page=int(unit) if self.pdf else None, start=start, end=end,
                    text=self.p['excerpts'][unit][start:end])

    def view(self, key):
        m = re.fullmatch(r'p([1-9]\d*)\.(?:image|region([1-9]))', key)
        L.require(m and int(m[1]) <= self.pages and (self.pdf or not m[2]), 'Unknown original view')
        if not self.pdf:
            return self.p['images'][key]
        # Keep a second reader from checking the same downsampled digits.
        # This changes the resolution of an existing view, never the page set.
        if not m[2] and (self.p.get('graphic_page')==int(m[1]) or
                         self.p.get('critical_review')==4 and self.role=='independent' and self.document):
            return dict(page=int(m[1]))
        if self.catalogue and not m[2]:
            return dict(page=int(m[1]), preview=True)
        return dict(page=int(m[1]), **(dict(region=int(m[2])) if m[2] else {}))

    def next_coverage(self, seen):
        """Choose the next bounded delivery only when the agent asks for coverage."""
        missing = self.missing(seen)
        if self.catalogue:
            return missing[:1]
        if self.pdf:
            pages = (re.match(r'[pt]([0-9]+)', key)[1] for key in missing)
            return list(dict.fromkeys(f'p{page}.image' for page in pages))[:MAX_VIEWS]
        return missing[:MAX_VIEWS if self.pages else MAX_TOOLS]

    def open(self, commands, *, budget=None, requested=()):
        """Only results included in the next receipted input grant citation rights."""
        texts, views, searches, errors = {}, {}, {}, []
        # Retain the bounded original when a reader adds a view or search.
        # Otherwise successive calls can keep displacing each other's pages.
        whole = self.text_opening() if budget is None and self.whole_date_review() else []
        complete = bool(whole) and set(whole).issubset(commands)
        left = (DOCUMENT_CHARS if self.document else 60000) if complete else (budget or MAX_CHARS)
        limit = len(whole) + MAX_TOOLS if complete else MAX_TOOLS
        if self.unit_delivery and budget is None:
            units=self.compact_units()
            if units and commands[:len(units)]==units:
                limit=len(units)+MAX_TOOLS
                left=self.unit_budget()
        paginate = self.p['agent_policy'] == V5
        # The normal two views are sufficient for comparisons. An explicitly
        # requested group of textless or damaged scans may exceed the three
        # inspection turns even on a short work. Never add pages to a request.
        view_limit = self.view_limit
        if self.text_first and self.pdf and self.p.get('compact_review',0)>=4 and requested:
            pages={self.address(k) for k in requested if k.startswith('p')}
            # Allow one complete comparison of a short scan, only if the
            # reader specifically requested all three pages with a reason.
            short_scan=(self.p['compact_review']>=5 and self.pages==3 and
                        pages=={f'p{n}.image' for n in self.p['coverage']['ocr']})
            if len(pages)>=3 and (short_scan or all(
                    k.endswith('.image') and self.sizes.get(k[1:-6])==0 for k in pages)):
                view_limit=3
        remaining = []
        meetings = {}

        def read(key):
            nonlocal left
            if key in texts:
                return
            loc = self.location(key)
            unit = loc['source']
            start,end = map(int,key.split(':')[1].split('-'))
            offsets,text = self.lines[unit],self.p['excerpts'][unit]
            if len(loc['text']) > left:
                L.require(paginate, 'Narrow the requested line range')
                last = bisect_right(offsets, offsets[start-1] + left) - 1
                remaining.append(f't{unit}:{last+1}-{end}')
                if last < start:
                    return
                end = last
                key = f't{unit}:{start}-{end}'
            left -= offsets[end] - offsets[start-1]
            texts[key] = [[n if self.p['agent_policy']==LEGACY else f't{unit}:{n}',
                           text[offsets[n-1]:offsets[n]]] for n in range(start,end+1)]

        for key in commands[:limit]:
            try:
                if self.p['agent_policy'] != LEGACY:
                    key = self.address(key)
                if paginate and key.startswith('meeting:'):
                    term = key[8:].strip().casefold()
                    L.require(1 <= len(term) <= 80 and any(ch.isalnum() for ch in term),
                              'Supply a literal title fragment or session identifier')
                    hits = [r for r in self.p.get('meeting_index',[]) if term in r['title'].casefold()]
                    meetings[key] = dict(total=len(hits), rows=[
                        {k:r[k] for k in ('title','date','parent')} for r in hits[:12]])
                    continue
                if self.document and key.startswith('context:'):
                    hits = [f't{n}:{a}-{b}' for n,a,b in self.document.contexts(key[8:].strip())]
                    searches[key] = hits
                    for hit in hits:
                        if len(texts)>=limit:
                            remaining.append(hit)
                        else:
                            read(hit)
                    continue
                if key.startswith('find:'):
                    q = key[5:].strip().casefold()
                    L.require(0 < len(q) <= 120, 'Supply a short literal search')
                    # Addresses only. A match does not grant access to the surrounding text.
                    hits = []
                    for u, text in self.p['excerpts'].items():
                        offsets = self.lines[u]
                        for j in range(1,len(offsets)):
                            line = text[offsets[j-1]:offsets[j]].rstrip('\r\n')
                            if q in line.casefold():
                                hits.append(f't{u}:{j}-{j}')
                                if len(hits) == 50:
                                    break
                        if len(hits) == 50:
                            break
                    searches[key] = hits
                    continue
                if key.startswith('p'):
                    if paginate and len(views) >= view_limit:
                        self.view(key)
                        remaining.append(key)
                        continue
                    L.require(len(views) < view_limit, 'Request remaining views next turn')
                    views[key] = self.view(key)
                    if not self.pdf or not key.endswith('.image'):
                        continue
                    unit = key[1:-6]
                    if not self.sizes[unit]:
                        continue
                    if self.catalogue and (unit != '1' or len(self.p['excerpts'][unit]) > 1800):
                        # The complete image is evidence. Long text can still be
                        # opened explicitly. Never grant a range for a preview.
                        continue
                    key = 't' + unit
                if re.fullmatch(r't[1-9]\d*', key) and key[1:] in self.lines:
                    if self.unit_delivery:
                        L.require(self.sizes[key[1:]],'Empty text unit. Use a nonempty address in results.')
                    key += ':1-' + str(self.sizes[key[1:]])
                read(key)
            except ValueError as exc:
                errors.append([key, str(exc)])
        out = dict(text=texts, matches=searches, errors=errors)
        if meetings:
            out['meetings'] = meetings
        if paginate:
            remaining.extend(commands[limit:])
            if remaining:
                out['remaining'] = list(dict.fromkeys(remaining))
        elif len(commands) > MAX_TOOLS:
            errors.append(['limit', 'Some commands omitted'])
        return out, views

    def focused_scope(self):
        # The eligibility reader saw every page and identified a concern.
        # Start catalogue readers on original ranges around that concern.
        return (self.p.get('scope_text_version')==2 and self.document is not None
                and bool(self.p['coverage']['ocr']) and bool(getattr(self,'scope_pages',None))
                and sum(map(len,self.document.text.values()))>MAX_CHARS)

    def whole_date_review(self):
        # A sampled old document can hide a later contract or budget. Include
        # all pages of moderate-size works when a year rejection is possible.
        selected = self.p.get('scope_years')
        if self.document:
            return (not self.focused_scope() and self.pages<=64 and len(self.document.text)==self.pages
                    and sum(map(len,self.document.text.values()))<=(
                        MAX_CHARS if self.p.get('scope_investigation')==1 else DOCUMENT_CHARS))
        if not (self.text_first and self.pdf and self.p.get('information_dates')==6
                and selected and self.pages<=36):
            return False
        text = self.p['excerpts'].values()
        return sum(map(len,text))<=60000 and (bool(self.p.get('date_warnings')) or
                not any(str(year) in page for year in selected for page in text))

    def relevance_review(self):
        return (self.p.get('relevance_review')==RELEVANCE_VERSION and self.p.get('require_year')
                and bool(self.p.get('scope_years')))

    def incomplete_original(self, seen):
        if self.document:
            return len(self.coverage(seen)['complete'])!=self.pages
        return any(f'p{n}.image' not in seen and
                   (not text.strip() or self.address(f't{n}') not in seen)
                   for n,text in self.p['excerpts'].items())

    @staticmethod
    def intervals(refs):
        return [tuple(map(int,m.groups())) for ref in refs
                if (m:=re.fullmatch(r't(\d+):(\d+)-(\d+)',ref))]

    def restore(self, output, seen, opening, *, chars=60000):
        """Keep original evidence in this reader's context, without sharing votes."""
        if self.workspace:
            # A draft can cite part of an earlier delivery. Never widen it across
            # a gap, or use a search hit or another role's citation as permission.
            opening=[key for key in opening if self.displayed(key,seen)]
        previous = self.intervals(dict.fromkeys([*opening,*sorted(seen)]))
        current = self.intervals(output['text'])
        index=self.document or self.unit_index
        windows=index.workspace(current,previous,chars=chars,limit=2*MAX_TOOLS)
        if self.workspace:
            # Restore large spans first so a cited subrange appears just once.
            windows.sort(key=lambda w:w[1]-w[2])
        for n,a,b in windows:
            key=f't{n}:{a}-{b}'
            if self.workspace and self.displayed(key,output['text']):
                continue
            if key not in output['text'] and (key in seen or self.workspace and self.displayed(key,seen)):
                output['text'][key]=[[key,self.location(key)['text']]]

    def cited_text(self, refs):
        """Use cited text first. A page hint can locate text, never grant pixels."""
        text = [r for r in refs if r.startswith('t')]
        for ref in refs:
            page = re.fullmatch(r'p([1-9]\d*)\..+', ref)
            if page and self.sizes.get(page[1]):
                text.append('t'+page[1])
        return self.reopen(text)

    def with_context(self, refs, budget):
        """Allow for headings and continuations across page breaks on long works."""
        if sum(map(len,self.document.text.values())) <= MAX_CHARS:
            if self.p.get('delivery_version')==2 and self.whole_date_review():
                full=self.text_opening()
                gap=sum(len(self.location(k)['text']) for k in full if not self.displayed(k,refs))
                if full and gap<=MAX_CHARS//6:
                    return full
            return refs
        cited = self.intervals(refs)
        pages = {n for n,_,_ in cited}
        adjacent = sorted({p for n in pages for p in (n-1,n+1)
                           if p not in pages and self.sizes.get(str(p))})
        neighbors = [(n,1,self.sizes[str(n)]) for n in adjacent]
        windows = self.document.workspace(cited, neighbors, chars=budget, limit=MAX_TOOLS)
        return [f't{n}:{a}-{b}' for n,a,b in windows]

    def coverage(self, seen):
        ranges = self.intervals(seen)
        images = {int(m[1]) for ref in seen if (m:=re.fullmatch(r'p(\d+)\.image',ref))}
        return self.document.coverage(ranges,images)

    def year_passages(self, pages):
        # Navigation only. Reserve at most a third of the normal opening for
        # context around selected years. Keep real line addresses for citations.
        years=set(map(str,self.p['scope_years']))
        result=[]
        for n in pages:
            page=self.p['excerpts'][str(n)]
            lines=self.lines[str(n)]
            for hit in re.finditer(r'(?<!\d)[12]\d{3}(?!\d)',page):
                if hit[0] not in years:
                    continue
                center=bisect_right(lines,hit.start())
                start=end=center
                while start>1 and lines[end]-lines[start-2]<=500:
                    start-=1
                while end<len(lines)-1 and lines[end+1]-lines[start-1]<=1000:
                    end+=1
                result.append(f't{n}:{start}-{end}')
                if len(result)>=MAX_TOOLS//3:
                    return result
                break
        return result

    def text_opening(self, role=None):
        """Preserve historical deliveries and keep new readers' searches independent."""
        pages = [n for n in range(1, self.pages+1) if self.p['excerpts'][str(n)].strip()]
        if self.whole_date_review():
            return [self.address(f't{n}') for n in pages]
        if self.document:
            terms=list(map(str,self.p.get('scope_years',())))
            if self.p.get('scope_investigation')==2 and terms:
                # The shared index locates compact endpoints. Also offer exact
                # OCR literals split across lines, without changing any offsets.
                from .relevance import split_dates
                terms.extend(split_dates(self.document.text.values(),max(terms)))
            if self.focused_scope():
                # Literal anchors only guide navigation. Do not expose votes.
                terms.extend(self.document.text[n] for n in sorted(self.scope_pages))
            windows = self.document.opening(terms,chars=MAX_CHARS,limit=MAX_TOOLS,
                backwards=(role or self.role)=='independent')
            return [f't{n}:{a}-{b}' for n,a,b in windows]
        focus=[]
        if self.relevance_review() and (len(pages)>MAX_TOOLS or
                sum(self.lines[str(n)][-1] for n in pages)>MAX_CHARS):
            focus=self.year_passages(pages)
        limit=MAX_TOOLS-len(focus)
        if len(pages) > limit:
            pages = [pages[i*(len(pages)-1)//(limit-1)] for i in range(limit)]
        remaining = MAX_CHARS-sum(len(self.location(k)['text']) for k in focus)
        if sum(self.lines[str(n)][-1] for n in pages) <= remaining:
            return list(dict.fromkeys([self.address(f't{n}') for n in pages]+focus))
        result = []
        for i, n in enumerate(pages):
            lines = self.lines[str(n)]
            end = bisect_right(lines, remaining // (len(pages)-i)) - 1
            if end and self.p['excerpts'][str(n)][:lines[end]].strip():
                result.append(f't{n}:1-{end}')
                remaining -= lines[end]
        return list(dict.fromkeys(result+focus))

    def required(self, seen, *, role=None):
        """Catalogue findings require inspected originals, not a full-text certification."""
        if self.text_first:
            return [k for k in self.text_opening(role) if k not in seen]
        if self.catalogue:
            return [f'p{n}.image' for n in self.catalogue_pages() if f'p{n}.image' not in seen]
        return self.missing(seen)

    def catalogue_pages(self):
        if self.pages <= (self.view_limit if self.p['review_format'] >= 6 else 4):
            return list(range(1, self.pages+1))
        # Prefer a substantial text sample over a blank page or a numerical
        # table. This only selects a view. The agents interpret its contents.
        middle = self.pages//2 + 1
        def weight(n):
            return sum(c.isalpha() for c in self.p['excerpts'][str(n)]), -abs(n-middle)
        return [1, 2, max(range(3, self.pages), key=weight), self.pages]

    def missing(self, seen):
        if self.pages and not self.pdf:
            return [f'p{n}.image' for n in range(1, self.pages+1)
                    if n not in self.skipped_pages and f'p{n}.image' not in seen]
        missing = []
        units = self.sizes.items()
        if self.p['agent_policy'] == V5:
            units = sorted(units, key=lambda pair: int(pair[0]))
        for u, size in units:
            if u in self.skipped_units or f'p{u}.image' in seen:
                continue
            if self.pdf and (int(u) in (1, self.pages) or u in self.p['coverage']['flags']
                             or int(u) in self.p.get('scan', {}).get('pages', ())
                             or not self.p['excerpts'][u].strip()):
                missing.append(f'p{u}.image')
            elif self.p['agent_policy'] == V5:
                # Only missing intervals are returned. Adjacent paid deliveries
                # count as one continuous interval, never as unseen text.
                offsets = self.lines[u]
                start = 0
                for a,b in sorted(tuple(map(int, k.split(':')[1].split('-'))) for k in seen
                                  if k.startswith(f't{u}:')) + [(size+1,size)]:
                    while start < a-1:
                        end = min(a-1,bisect_right(offsets,offsets[start]+MAX_CHARS)-1)
                        missing.append('t'+u if not start and end==size else f't{u}:{start+1}-{end}')
                        start = end
                    start = max(start,b)
            elif self.p['agent_policy'] != LEGACY and self.lines[u][-1]>MAX_CHARS:
                offsets = self.lines[u]
                start = 0
                while start < size:
                    end = bisect_right(offsets,offsets[start]+MAX_CHARS)-1
                    if not contains(seen,u,start+1,end):
                        missing.append(f't{u}:{start+1}-{end}')
                    start = end
            elif not contains(seen, u, 1, size):
                missing.append('t' + u)
        return missing

    def evidence(self, keys, seen):
        L.require(keys and len(set(keys)) == len(keys), 'Missing or duplicated evidence')
        refs = {}
        for key in keys:
            if key == 'publisher':
                refs[key] = self.p['bound']['published']
            elif key.startswith('p'):
                L.require(key in seen, 'Original view not received ' + key)
                view = self.view(key)
                refs[key] = view if self.pdf else dict(page=int(key[1:-6]))
            else:
                loc = self.location(key)
                a, b = map(int, key.split(':')[1].split('-'))
                L.require(contains(seen, loc['source'], a, b) and loc['text'].strip(),
                          'No delivered text for ' + key)
                refs[key] = loc
        originals = [k for k in keys if k.startswith('p') and k != 'publisher']
        if self.text_first:
            # Exact, delivered intervals can support catalogue fields. Transcription
            # still calls evidence with the actual page image for each reader.
            L.require(originals or any(k.startswith('t') for k in refs), 'Cite delivered text or an original view')
        elif self.pages:
            L.require(originals, 'Cite the original view')
            if self.pdf:
                pages = {refs[k]['page'] for k in originals}
                L.require(all(v['page'] in pages and f"p{v['page']}.image" in seen
                              for k, v in refs.items() if k.startswith('t')),
                          'Link each text range to its original page')
        else:
            L.require(any(k.startswith('t') for k in keys), 'Cite the original text')
        return refs


def contains(seen, unit, first, last):
    ranges = sorted(tuple(map(int, k.split(':')[1].split('-'))) for k in seen if k.startswith(f't{unit}:'))
    for a, b in ranges:
        if a > first:
            break
        first = max(first, b+1)
    return first > last
