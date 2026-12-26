"""Replay old intake evidence. Never grants crawler or network permissions."""
from contextlib import closing
from datetime import datetime, timezone
import json
from pathlib import Path
import re
from urllib.parse import quote, unquote, urlsplit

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


def _catalogue_reply(path,method,entity):
    response=_record(path)
    call,=response['calls']
    L.require(response['isSuccess'] is True and call['isSuccess'] is True
              and call['methodName']==method and call['parameters']['safeId']==entity,
              'Changed public catalogue response')
    return call['callResult']['data']


def catalogue_record(db,item,link):
    """Reconstruct the exact public listing and file identity before any recheck."""
    from bs4 import BeautifulSoup
    city,url=item['city'],item['url']
    t=_record(link['transfer_receipt'])
    row,=[v for v in _record(link['intake'])['items'] if v.get('capture_receipt')==link['transfer_receipt']]
    candidate=row['candidate']
    record=candidate['publisher_catalogue_record']
    entity=record['entity']
    L.require(item['origin']=='checkpoint' and not link.get('capture') and 'capture' not in t
              and not t['failure'] and not row['failure'] and row['capture']==t
              and city==link['municipality']==candidate['city']
              and url==link['url']==candidate['url']==t['url']
              and link['literal_parent_receipt']==candidate['publisher_capture_receipt']==record['register_capture_receipt']
              and t['path']==item['path'] and t['http_status']==200 and t['sha256']==item['sha']
              and t['register_listed_bytes']==t['bytes']==item['size']==L.original(item).stat().st_size
              and t['media']==t['received_media']==t['mime_type']==item['media'],
              'Changed catalogue transfer')
    parent,raw=_page(link['literal_parent_receipt'],city)
    page=parent['capture']
    root=L.domain(db.execute('SELECT home FROM authorities WHERE city=?',(city,)).fetchone()[0])
    portal=record['record_url']
    L.require(page['request_url']==page['final_url'] and _https(page['final_url'])==root
              and record['register_sha256']==page['sha256']
              and portal==t['portal_record_url'] and _https(storage.public(portal))
              and not urlsplit(portal).query and urlsplit(portal).fragment.split('?')[0]=='/item-details/'+entity
              and BeautifulSoup(raw,'html.parser').find('a',href=portal) is not None
              and not db.execute('SELECT 1 FROM links WHERE (item=? OR url=?) AND city<>?',
                                 (item['id'],url,city)).fetchone(),
              'Unverified municipal catalogue link')
    view=_catalogue_reply(t['entity_readback'],'getEntityView',entity)
    files=_catalogue_reply(t['visible_catalogue_receipt'],'getEntityFilesForEntry',entity)
    # Catalogues can list several copies with identical names and sizes.
    # Require one file ID matching the actual historical transfer route.
    f,=[v for v in files if v['fileName']==t['publisher_filename'] and v['fileSize']==item['size']
        and urlsplit(url).path=='/api/Files/'+entity+'/'+v['fileId'].replace('/','_')+'/UrlFull']
    fid=f['fileId'].replace('/','_')
    dest=t['final_url']
    L.require(view['isBlockEntityForCurrentUser'] is False and f['isAccessCopy'] is True
              and f['accessLevel']==0 and f['mimeType']==item['media']
              and f['entityId']==view['entity']['id'] and f['entityId'].replace('/','_')==entity
              and all(re.fullmatch(r'[A-Za-z0-9_-]+',v) for v in (entity,fid))
              and _https(url) and url==storage.public(url)
              and urlsplit(url).path=='/api/Files/'+entity+'/'+fid+'/UrlFull'
              and _https(dest) and dest==storage.public(dest) and Path(f['fileName']).name==f['fileName']
              and unquote(urlsplit(dest).path).endswith('/'+entity+'/'+f['fileName']),
              'Unverified public catalogue object')
    identity=dict(id=item['id'],listing=portal,entity=entity,fileId=fid,parent_sha256=page['sha256'],
                  endpoint=url,final_url=dest)
    return identity,t,parent['observed_at'],storage.digest([link,row,parent,view,files])


def catalogue_check(db,item,link,guest):
    """A later anonymous download proves public access separately from the old transfer."""
    identity,t,listed,source_hash=catalogue_record(db,item,link)
    methods=guest['guest']
    observed=guest['observed_at']
    L.require(set(methods)=={'getSystemSettings','getEntityView','getEntityFilesForEntry'}
              and all(re.fullmatch('[0-9a-f]{64}',h) for h in (*methods.values(),t['catalogue_route_response_sha256'],
                                                               guest['route_sha256'],guest['target_sha256']))
              and datetime.fromisoformat(listed)<=datetime.fromisoformat(t['observed_at'])
              <datetime.fromisoformat(observed)<=datetime.now(timezone.utc)
              and guest==dict(identity,guest=methods,route_sha256=guest['route_sha256'],target_sha256=guest['target_sha256'],
                  http_status=200,body_sha256=item['sha'],bytes=item['size'],authentication='none',
                  request_method='GET',observed_at=observed,received_media=item['media']),
              'Missing matching anonymous catalogue download')
    return dict(download=guest,source_sha256=source_hash,
                download_sha256=storage.digest(guest))


def catalogue_capture(db,item,link):
    records=db.execute("SELECT info FROM events WHERE entity='item' AND ref=? AND action='catalogue_rechecked'",
                       (item['id'],)).fetchall()
    L.require(len(records)==1,'Missing or ambiguous public catalogue recheck')
    proof=json.loads(records[0][0])
    guest=proof['download']
    L.require(proof==catalogue_check(db,item,link,guest),'Changed public catalogue evidence')
    return dict(request_url=item['url'],final_url=guest['final_url'],request_method='GET',authentication='none',
                http_status=200,bytes=item['size'],sha256=item['sha'],media=item['media'],path=item['path'],
                observed_at=guest['observed_at'],catalogue_sha256=storage.digest(proof))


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


def _same_candidate(candidate,lead):
    """A recorded retry can add its failed predecessor, never change the lead."""
    if candidate==lead:
        return True
    previous=lead.get('prior_transient_failure_receipt')
    if not previous or 'prior_transient_failure_receipt' in candidate:
        return False
    before=_record(previous)
    return (dict(candidate,prior_transient_failure_receipt=previous)==lead
            and before['capture_receipt']==previous and before['lead']==candidate
            and bool(before['failure'] and before['observed_at']) and not before['capture'])


def _direct_attachment(db,item,row,lead,pointer,receipt,host,root):
    """Reopen a particular publicly captured attachment. Grant no host or crawl rights."""
    from document_links_2020 import DOCUMENT_SUFFIXES
    city,url=item['city'],item['url']
    other=_https(url)
    target=urlsplit(url)
    code=db.execute('SELECT code FROM authorities WHERE city=?',(city,)).fetchone()[0]
    L.require((host==root or host.endswith('.'+root)) and other and other!=host
              and 'register_locator' in row and row['relation']=='literal_register_attachment'
              and lead['discovery_evidence']['original_literal']==row['literal_register_reference']==url
              and str(row['authority_code'])==str(code) and lead['domain']==other
              and pointer['route_kind']=='attachment_external' and not target.query
              and Path(target.path).suffix.lower() in DOCUMENT_SUFFIXES
              and row['http_status']==200 and not row['failure'] and row['media']==item['media']==receipt['media']
              and receipt['final_url']==url and receipt['path']==item['path'],
              'Missing exact public attachment')
    for home,hosts in db.execute('SELECT home,hosts FROM authorities WHERE city<>?',(city,)):
        domain=L.domain(home)
        L.require(not any(h in json.loads(hosts) or h==domain or h.endswith('.'+domain)
                          for h in (host,other)), 'Ambiguous register or attachment host')
    L.require(not db.execute('SELECT 1 FROM sources WHERE city<>? AND url=?',(city,url)).fetchone()
              and not db.execute('SELECT 1 FROM links WHERE city<>? AND url=?',(city,url)).fetchone()
              and not any(g['city']!=city and storage.covers(g,url,storage.digest(url)) for g in storage.grants(db)),
              'Conflicting attachment ownership')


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
        L.require(_same_candidate(row['candidate'],lead) and row['capture']==saved['capture'],'Changed publisher record')
        page,receipt_path,pointer=lead['publisher_page'],lead['publisher_capture_receipt'],lead['literal_publisher_link']
    L.require(receipt_path==link['literal_parent_receipt'],'Different parent register')
    parent,raw=_page(link['literal_parent_receipt'],city)
    r=parent['capture']
    host=_https(r['final_url'])
    L.require(_https(r['request_url'])==host and page==r['final_url']
              and pointer['canonical_url']==item['url']
              and storage.digest(pointer) in storage._anchors(raw,r['final_url'],host),'Unverified register link')
    proof=dict(municipality=city,file=storage.public(receipt['final_url']),sha256=item['sha'],
               listing=storage.public(r['final_url']),listingSha256=r['sha256'],
               characterOffset=pointer['source_character_offset'],anchorSha256=storage.digest(pointer))
    if host!=_https(item['url']):
        _direct_attachment(db,item,row,lead,pointer,receipt,host,root)
    elif host!=root:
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


def _national_lead(lead,row,link,city,code):
    if lead['city']=='Shared national':
        return row['leads']==lead['discovery_evidence'] and any(
            z['municipality']==city and str(z['authority_code'])==str(code)
            and z['brave_receipt']==link['brave_receipt'] for z in row['leads'])
    # Older single-authority intakes kept the discovery receipt on the
    # attachment instead. It can bind the candidate, never the jurisdiction.
    if (lead['city']!=city or lead.get('route')!='attachment' or 'discovery_evidence' in lead
            or lead.get('direct_official_publisher_receipt')!=link['brave_receipt']
            or row['leads']!=[dict(municipality=city,title=lead['title_hint'],brave_receipt=link['brave_receipt'])]):
        return False
    path=Path(link['brave_receipt']).resolve()
    if path.parent!=L.FINAL.parent/'brave' or not path.name.endswith('.receipt.json'):
        return False
    saved=L.read(path)
    results=path.with_name(path.name.removesuffix('.receipt.json')+'.json')
    return (saved['status']=='success' and saved['evidence_role']=='discovery_only'
            and not results.is_symlink() and L.digest(results)==saved['sha256']
            and any(r['url']==lead['url'] for r in L.read(results)['web']['results']))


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
        if (host!=lead['domain'] or not host.endswith('.gov.il')
                or not name or receipt['media']!='application/pdf' or receipt['final_url']!=item['url']
                or row['state']!='original_needs_scope_review' or row['url']!=item['url']
                or row['path']!=item['path'] or row['sha256']!=item['sha']
                or not _national_lead(lead,row,link,city,code)
                or db.execute('SELECT 1 FROM links WHERE item=? AND city<>?',(item['id'],city)).fetchone()):
            return
        return dict(file=storage.public(item['url']),sha256=item['sha'],publisher_host=host,
                    candidate=city,registered_name=name,authority_code=code,intake_sha256=storage.digest(row))
    except (KeyError,ValueError,TypeError,OSError,AttributeError,IndexError):
        return
