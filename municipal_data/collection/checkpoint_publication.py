"""Replay old intake evidence. Never grants crawler or network permissions."""
from contextlib import closing
import json
from pathlib import Path
from urllib.parse import quote, urlsplit

import delegated_storage as storage
import ledger as L
from source_registry import public_host


def _record(path):
    path=Path(path).resolve()
    L.require(path.is_relative_to(L.COHORT) and path.is_file(),'Missing checkpoint receipt')
    return L.read(path)


def _body(receipt):
    path=Path(receipt['path']).resolve()
    L.require(path.is_relative_to(L.DATA) and path.is_file(),'Missing publisher page')
    raw=path.read_bytes()
    L.require(L.sha(raw)==receipt['sha256'],'Publisher page changed')
    return raw


def _https(url):
    parts=urlsplit(url)
    return parts.scheme=='https' and parts.netloc==parts.hostname and public_host(url)


def _page(path, city):
    saved=_record(path)
    r=saved['capture']
    L.require(saved['capture_receipt']==path and saved['observed_at'] and not saved['failure']
              and saved['lead']['city']==city and saved['lead']['url']==r['request_url']
              and r['request_method']=='GET' and r['authentication']=='none' and r['http_status']==200
              and r['media']=='text/html' and not r.get('redirects')
              and _https(r['request_url']) and _https(r['final_url']),'Missing public register')
    return saved,_body(r)


def literal_request(item,link,saved):
    """Accept only the recorded UTF-8 encoding of a literal, non-ASCII link.
    Never unquote, change escapes, normalize paths or change a host.
    """
    url=item['url']
    if item.get('origin')!='checkpoint' or url.isascii() or not _https(url):
        return False
    from document_links_2020 import extract
    lead=saved['lead']
    encoded=''.join(c if c.isascii() else quote(c) for c in url)
    row,=[r for r in _record(link['intake'])['items'] if r.get('capture_receipt')==link['transfer_receipt']]
    candidate=row['candidate']
    if not (link['municipality']==lead['city']==item['city']==candidate['city']
            and link['url']==candidate['url']==lead.get('publisher_url_before_encoding',url)==url
            and encoded==lead['url']==saved['capture']['request_url']
            and saved['capture_receipt']==link['transfer_receipt'] and row['capture']==saved['capture']
            and link['literal_parent_receipt']==candidate['publisher_capture_receipt']):
        return False
    parent,raw=_page(link['literal_parent_receipt'],item['city'])
    r=parent['capture']
    host=_https(url)
    parsed=extract(raw,r['final_url'],[host])
    return (host==_https(r['request_url'])==_https(r['final_url'])
            and _https(parsed['base_url'])==host and lead.get('register_response_sha256',r['sha256'])==r['sha256']
            and any(p['tag']=='a' and p['attribute']=='href' and p['resolved_url']==url
                    and p['canonical_url']==encoded and p==lead.get('literal_attachment',p) for p in parsed['items']))


def _intake(item,link,receipt):
    saved=_record(link['transfer_receipt'])
    L.require(item['origin']=='checkpoint' and not link.get('capture') and not saved['failure']
              and saved['capture_receipt']==link['transfer_receipt']
              and dict(saved['capture'],observed_at=saved['observed_at'])==receipt
              and saved['observed_at'] and receipt['request_method']=='GET'
              and receipt['authentication']=='none' and receipt['http_status']==200
              and receipt['sha256']==item['sha'] and receipt['bytes']==item['size']
              and receipt['request_url']==link['url']==item['url']==saved['lead']['url']
              and link['municipality']==item['city'] and not receipt.get('redirects')
              and _https(receipt['request_url']) and _https(receipt['final_url']),'Changed intake source')
    row,=[r for r in _record(link['intake'])['items'] if r.get('capture_receipt')==link['transfer_receipt']]
    L.original(item)
    return saved,row


def _home_redirect(db,city,parent,target):
    """An alternate host must be the destination of the registered homepage
    itself. A linked partner site or a lookalike spelling is insufficient.
    """
    home,code=db.execute('SELECT home,code FROM authorities WHERE city=?',(city,)).fetchone()
    with closing(L.connect(L.ARCHIVE,'ro')) as archive:
        L.require(archive.execute("SELECT 1 FROM sqlite_master WHERE type='table' "
                                  "AND name='municipal_authority_catalog'").fetchone(),
                  'Missing authority catalogue')
        site,validation=archive.execute('SELECT primary_site_candidate,validation_json FROM municipal_authority_catalog '
                                        'WHERE municipality=? AND authority_code=?',(city,code)).fetchone()
    valid=json.loads(validation)
    original=valid['original_source']
    L.require(valid['result']=='confirmed' and valid['final_label']=='source_identity_matches_registry_authority'
              and original['authority_code']==code and site==home==original['source_url']
              and urlsplit(home).path in ('','/') and not urlsplit(home).query,'Unverified authority homepage')
    _body(dict(path=original['source_path'],sha256=original['source_sha256']))
    # Historical register discovery records point back through the index.
    for _ in range(3):
        discovery=parent['lead']['discovery_evidence']
        parent,_=_page(discovery.get('parent_receipt') or discovery['parent'],city)
        capture=parent['capture']
        L.require(_https(capture['final_url'])==target,'Unverified alternate host')
        if capture['request_url']==home and urlsplit(capture['final_url']).path in ('','/'):
            return dict(home=home,final=storage.public(capture['final_url']),sha256=capture['sha256'])
    raise ValueError('Missing homepage redirect')


def municipal(db,item,link,receipt,root):
    saved,row=_intake(item,link,receipt)
    lead=saved['lead']
    city=item['city']
    L.require(lead['city']==city,'Different publisher record')
    if 'register_locator' in row:
        locator=row['register_locator']
        origin=lead['discovery_evidence']
        L.require(row['municipality']==city and row['url']==item['url'] and row['sha256']==item['sha']
                  and row['path']==item['path'] and origin['register_capture']==link['literal_parent_receipt']
                  and row['relation']==link['relationship']==origin['relationship']=='literal_register_attachment',
                  'Changed attachment locator')
        page,receipt_path,pointer=locator['publisher_page'],locator['publisher_receipt'],locator['literal_link']
    else:
        L.require(row['candidate']==lead and row['capture']==saved['capture'],'Changed publisher record')
        page,receipt_path,pointer=lead['publisher_page'],lead['publisher_capture_receipt'],lead['literal_publisher_link']
    L.require(receipt_path==link['literal_parent_receipt'],'Different parent register')
    parent,raw=_page(link['literal_parent_receipt'],city)
    r=parent['capture']
    host=_https(r['final_url'])
    L.require(_https(r['request_url'])==host==_https(item['url']) and page==r['final_url']
              and pointer['canonical_url']==item['url']
              and storage.digest(pointer) in storage._anchors(raw,r['final_url'],host),'Unverified register link')
    proof=dict(municipality=city,file=storage.public(receipt['final_url']),sha256=item['sha'],
               listing=storage.public(r['final_url']),listingSha256=r['sha256'],
               characterOffset=pointer['source_character_offset'],anchorSha256=storage.digest(pointer))
    if host!=root:
        L.require(receipt['final_url']==item['url'] and not any(
            host in json.loads(hosts) or host==L.domain(home) or host.endswith('.'+L.domain(home))
            for home,hosts in db.execute('SELECT home,hosts FROM authorities WHERE city<>?',(city,))),
            'Ambiguous publisher host')
        if host.endswith('.'+root):
            L.require(storage.automatic_target(db,city,item['url']),'Unverified municipal attachment')
        else:
            proof['homepageRedirect']=_home_redirect(db,city,parent,host)
    else:
        final=urlsplit(receipt['final_url'])
        L.require(storage.automatic_redirect(db,dict(city=city,url=item['url']),receipt['final_url'])
                  and final.path==urlsplit(item['url']).path and not final.query,'Unverified storage redirect')
    return proof


def national(db,item,receipt):
    """Bind only the government publication. The municipal lead is unverified.
    A search result cannot establish jurisdiction, issuer, date or applicability.
    """
    if item.get('origin')!='checkpoint' or item['media']!='application/pdf':
        return
    try:
        city=item['city']
        link=json.loads(db.execute('SELECT proof FROM links WHERE item=? AND city=? AND url=?',
                                  (item['id'],city,item['url'])).fetchone()[0])
        if link.get('relationship')!='national_original_candidate_municipality_requires_source_review':
            return
        saved,row=_intake(item,link,receipt)
        lead=saved['lead']
        host=_https(item['url'])
        code,name=db.execute('SELECT code,he FROM authorities WHERE city=?',(city,)).fetchone()
        if (host!=lead['domain'] or not host.endswith('.gov.il') or lead['city']!='Shared national'
                or not name or receipt['media']!='application/pdf' or receipt['final_url']!=item['url']
                or row['state']!='original_needs_scope_review' or row['url']!=item['url']
                or row['path']!=item['path'] or row['sha256']!=item['sha']
                or row['leads']!=lead['discovery_evidence'] or not any(
                    z['municipality']==city and str(z['authority_code'])==str(code)
                    and z['brave_receipt']==link['brave_receipt'] for z in row['leads'])
                or db.execute('SELECT 1 FROM links WHERE item=? AND city<>?',(item['id'],city)).fetchone()):
            return
        return dict(file=storage.public(item['url']),sha256=item['sha'],publisher_host=host,
                    candidate=city,registered_name=name,authority_code=code,intake_sha256=storage.digest(row))
    except (KeyError,ValueError,TypeError,OSError,AttributeError,IndexError):
        return
