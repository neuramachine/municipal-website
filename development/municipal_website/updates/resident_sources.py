"""Read-only access to original resident evidence. No publication or dispatch."""
from contextlib import closing
from pathlib import Path
from urllib.parse import urlsplit
import json
import re
import sqlite3
import subprocess

from inputs import CODE, DOCS, check, digest, read, sha, stamp
import content_jobs
from municipal_research import permit
from municipal_research.stories import sources, visibility
import store
import story_inbox
import story_preview


def host(url):
    address = urlsplit(url or '')
    return (address.hostname or '').removeprefix('www.') if address.scheme == 'https' else ''


def original(code, fingerprint):
    """A Reader citation alone cannot grant access to an original."""
    check(re.fullmatch('[a-f0-9]{64}',fingerprint) and fingerprint not in content_jobs.text_holds(),
          'Held or invalid original')
    with closing(sqlite3.connect(store.CORPUS.as_uri()+'?mode=ro',uri=True)) as db:
        db.row_factory = sqlite3.Row
        rows = db.execute("""select d.*, c.primary_site_candidate, c.registry_name_he, c.validation_json
            from documents d join document_formats f on f.document_id=d.id
            join municipal_authority_catalog c on c.municipality=d.municipality
            where c.authority_code=? and d.sha256=? and f.media_type='application/pdf'
              and d.text_pages>0 and not exists (select 1 from context_document_exclusions x
                     where x.source_sha256=d.sha256)""",(code,fingerprint)).fetchall()
    check(len(rows)==1,'Original missing, ambiguous or restricted')
    row = rows[0]
    path = Path(row['source_path'])
    m = json.loads(row['metadata_json'])
    doc = 'doc-'+fingerprint[:20]
    status = row['retrieval_status']
    check(row['id']==doc and path.suffix.lower()=='.pdf' and path.is_file() and
          path.resolve()==path and path.parent.name=='originals' and
          path.parents[2]==DOCS/'municipal_data/sources' and
          store.archive_access(m,row['metadata_status'],fingerprint,status) is None and
          m.get('source_permissions') is None and m.get('issuer_relationship') in (None,'municipal')
          and not any(m.get(k) for k in ('restrictions','paid','paywall','requires_payment',
                                        'subscription_required','municipal_context_source')),
          'Ineligible original')
    if code == CODE:
        _,base,manifest = story_inbox.baseline(content_jobs.latest()[1])
        check(fingerprint in sources.available() and
              fingerprint in story_preview.eligible_originals(base,manifest),
              'No matching owner and Reader permission')
    else:
        # Local transfer studies require a validated official issuer. No
        # Katzrin registration or Reader permission transfers between cities.
        binding = json.loads(row['validation_json'] or '{}')
        domain = host(row['primary_site_candidate'])
        check(binding.get('result')=='confirmed' and
              binding.get('final_label')=='source_identity_matches_registry_authority'
              and binding.get('item_id')=='A'+str(code) and domain
              and host(m.get('source_url'))==domain and host(m.get('final_url'))==domain
              and status=='native_text_indexed' and row['metadata_status'] in (
                  'catalog_only_not_source_validated','primary_source_role_and_date_reviewed',
                  'codex_source_reviewed'), 'No direct, verified municipal source binding')
    info = dict(code=code, name=row['registry_name_he'], doc=doc, sha=fingerprint,
                pages=row['pages'], owner=digest(dict(row)), file=list(stamp(path)),
                url=m['source_url'], retrieved=m.get('retrieved_at'),
                publication=False, external_model=False)
    check(sha(path)==fingerprint and info['file']==list(stamp(path)),'Archive bytes changed')
    return path,info


def page_bytes(path, page):
    return subprocess.check_output(['pdftoppm','-singlefile','-f',str(page),'-l',str(page),
                                    '-scale-to','1540','-png',str(path)])


def prepare(root, code, fingerprint, pages):
    path,info = original(code,fingerprint)
    visibility.require_visible(path,fingerprint)
    check(pages and len(set(pages))==len(pages) and all(
          type(n) is int and 1<=n<=info['pages'] for n in pages),'Invalid page selection')
    images = {}
    for n in pages:
        file = permit.private(root/'originals')/(fingerprint[:12]+'-'+str(n)+'.png')
        pixels = page_bytes(path,n)
        if not file.exists():
            with file.open('xb') as stream:
                stream.write(pixels)
            file.chmod(0o600)
        check(permit.private(file).read_bytes()==pixels,'Page image differs from physical original')
        images[str(n)] = dict(file=file.name,sha=sha(file))
    check(sha(path)==fingerprint and info['file']==list(stamp(path)),'Changed during render')
    return dict(info=info,images=images)


def checked_input(root, name, code, paths, *, prior=()):
    """Bind limited English readings and independent reviews to physical pages."""
    def load(part):
        p=permit.private(root/'reviews'/(name+'-'+part+'.json'))
        paths.add(p)
        return read(p),sha(p)
    raw,key = load('translation')
    checked,signature = load('language')
    check(checked['input_sha256']==key and checked['human'] is False
          and set(raw['items'])==set(checked['items']),'Unverified translation scope')
    disputed = any(t['result']=='corrected' for v in checked['items'].values() for t in v['passages'])
    if disputed:
        folder=permit.private(root/'reviews')
        packet=permit.private(folder/'wording-packet.json')
        verdict=permit.private(folder/'wording-verdict.json')
        paths.update((packet,verdict))
        disputed_items=read(packet)['items']
        resolution=read(verdict)
        check(resolution['human'] is False and resolution['packet_sha256']==sha(packet)
              and resolution['method'],'Unbound translation resolution')
    anchors={}
    for ref,row in raw['items'].items():
        verified=checked['items'][ref]
        lines=verified['passages']
        check(verified['result'] in ('confirmed','corrected') and
              len(lines)==len(row['passages'])>0 and
              all(x['result'] in ('confirmed','corrected') and x['observed'] and x['final']
                  and x['reason'] for x in lines),'Translation requires review')
        h,n=row['sha'],row['physical']
        original_path,info=original(code,h)
        image=permit.private(Path(row['image']))
        reused=(h,n,row['image_hash']) in prior
        check((image.parent==root/'originals' or reused) and sha(image)==row['image_hash'] and
              1<=n<=info['pages'],'Different source image')
        if not reused:
            check(image.name==h[:12]+'-'+str(n)+'.png','Misdirected source page')
            # A fresh reading may add a page outside the original intake.
            # Pages already verified by prepare() can be reused directly.
            if image not in paths:
                check(page_bytes(original_path,n)==image.read_bytes(),'Unverified additional page')
        paths.update((image,original_path))
        final=[]
        for i,t in enumerate(lines):
            if t['result']=='corrected':
                slot=ref+'-'+str(i)
                pair=disputed_items[slot]
                chosen=resolution['items'][slot]
                check(pair['image_hash']==row['image_hash'] and
                      sorted(pair['options'])==sorted([row['passages'][i][2],t['final']])
                      and chosen['result']=='resolved' and chosen['reason'] and chosen['final'],
                      'Pending translation dispute')
                final.append(chosen['final'])
            else:
                final.append(t['final'])
        anchors[ref]=dict(sha=h,page=n,doc=info['doc'],image=row['image_hash'],
                          grant=digest(info),input=digest([key,signature,ref,final]))
    return anchors
