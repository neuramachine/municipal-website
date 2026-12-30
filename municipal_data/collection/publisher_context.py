"""Public register navigation. It cannot authenticate a document fact or exclude a file."""
from contextlib import closing
import json
from functools import lru_cache
from pathlib import Path
from urllib.parse import urldefrag, unquote, urlsplit

from bs4 import BeautifulSoup
import ledger as L

WINDOW = 24


def clipped(value, size=240):
    return ' '.join(str(value).split())[:size]


@lru_cache(maxsize=2)
def listing_rows(raw, kind, base, expanded=False):
    """Index by the exact discovery pointer. Ambiguous HTML links have no row."""
    if kind=='table':
        from registers import table_entries
        data=json.loads(raw)
        rows={}
        for _,url,_,pointer in table_entries(data,base):
            row=data['items'][pointer['record']]
            cells=[clipped(f.get('Caption',''),50)+' '+clipped(f['Value'],100)
                   for f in row['Fields'] if f.get('Value') and isinstance(f['Value'],(str,int,float))
                   and not str(f['Value']).lstrip().startswith(('{','http'))]
            rows[L.encode(pointer)]=(url,clipped(' | '.join(cells)))
        return rows
    if kind:
        return {}
    html=BeautifulSoup(raw,'html.parser')
    rows={}
    containers={}
    heading=None
    if expanded:
        # Expose the publisher's structure as navigation, without form values,
        # credentials, script contents, or query strings.
        rows[None]=dict(title=clipped(html.title.get_text(' '),100) if html.title else '',
            controls=[clipped(x.get_text(' ',strip=True),140)
                      for x in html.select('select, [role=navigation], nav[aria-label]')[:4]],
            relations=[clipped(x.get_text(' ',strip=True),70)
                       for x in html.select('a[rel~=prev], a[rel~=next], [aria-current=page]')[:5]])
    for a in html.find_all(['a','h1','h2','h3','h4','h5','h6']):
        if a.name!='a':
            heading=a
            continue
        if 'href' not in a.attrs:
            continue
        href=a['href']
        row=a.find_parent(['tr','li'])
        if href in rows:
            # An icon and a description may link to the same file in one
            # physical row. Never combine dates across two distinct rows.
            if not expanded or not row or containers[href] is not row:
                rows[href]=None
            continue
        containers[href]=row
        block=a.find_parent(['section','article','main','nav','table'])
        fields={'link':clipped(a.get_text(' ',strip=True) or a.get('title',''),100)}
        if row:
            fields['row']=clipped(row.get_text(' ',strip=True))
        if heading:
            fields['preceding_heading']=clipped(heading.get_text(' ',strip=True),90)
        if block:
            fields['container']=block.name
        if expanded:
            if row and row.name=='tr' and (table:=row.find_parent('table')):
                if header:=table.find('thead'):
                    fields['columns']=clipped(header.get_text(' ',strip=True),120)
            if not fields['link']:
                fields['link']=clipped(unquote(urlsplit(href).path.rsplit('/',1)[-1]),90)
        rows[href]=(None,fields)
    return rows


def prefix(city, years):
    return 'listing-order/1/'+L.sha(L.encode([city,sorted(years)]).encode())+'/'


def attach(p, ident, *, previous=None):
    """Freeze a small group once per listing snapshot and year selection."""
    proof=p['bound'].get('published') or {}
    digest=proof.get('listingSha256')
    if not digest or (previous is not None and 'listing_context' not in previous):
        return
    try:
        with closing(L.ledger('ro')) as db:
            item=L.get(db,'items',ident)
            link=db.execute('SELECT proof FROM links WHERE item=? AND city=? AND url=?',
                            (ident,item['city'],item['url'])).fetchone()
            sid=json.loads(link[0])['source']
            src=L.get(db,'sources',sid)
            trail=json.loads(src['proof'])
            rec,ptr=trail['receipt'],trail['pointer']
            path=Path(rec['path']).resolve()
            if (src['city']!=item['city'] or src['url']!=item['url'] or not path.is_relative_to(L.DATA)
                    or digest!=rec['sha256'] or proof.get('sha256')!=item['sha']):
                return
            kind=proof.get('registerKind')
            if kind:
                if L.sha(L.encode(ptr).encode())!=proof.get('pointerSha256'):
                    return
            elif ptr['source_byte_offset']!=proof['offset']:
                return
            raw=path.read_bytes()
            if L.sha(raw)!=digest:
                return
            expanded=p.get('scope_investigation')==2
            rows=listing_rows(raw,kind,rec['final_url'],expanded)

            def context(row):
                other=json.loads(row['proof'])
                if other.get('receipt',{}).get('sha256')!=digest or other.get('parent')!=trail['parent']:
                    return
                point=other['pointer']
                if expanded and kind in ('json','sitemap'):
                    # Only the verified file pointer is available on these feeds.
                    return clipped(unquote(urlsplit(point['literal_value']).path)[-160:])
                pair=rows.get(L.encode(point) if kind else point['decoded_value'])
                if not pair:
                    return
                target=pair[0] or urldefrag(point['resolved_url']).url
                if target==row['url']:
                    return pair[1]

            current=context(src)
            if not current:
                return
            first=sid//WINDOW*WINDOW
            key=prefix(item['city'],p['scope_years'])+digest+'/'+str(first)
            group={}
            # A dated link can retain an old capture after the publisher refreshes
            # the listing. Keep its own context but do not buy obsolete ordering.
            fresh=previous is None and L.get(db,'sources',trail['parent'])['sha']==digest
            if (previous is not None and previous.get('listing_group') or
                    fresh and not db.execute('SELECT 1 FROM meta WHERE key=?',(key,)).fetchone()):
                for row in db.execute("""SELECT id,url,proof FROM sources WHERE city=? AND kind='file'
                      AND id>=? AND id<? AND id!=? ORDER BY id""",(item['city'],first,first+WINDOW,sid)):
                    code=str(row['id'])
                    if previous is not None and code not in previous['listing_group']:
                        continue
                    if detail:=context(row):
                        group[code]=detail
            p['listing_context']=current
            if group:
                p.update(listing_group=group,listing_key=key)
                if rows.get(None):
                    p['listing_structure']=rows[None]
    except (ValueError,TypeError,OSError,IndexError,AttributeError,KeyError):
        # An unavailable navigation hint must not make an original unavailable.
        return


def remember(db, packet, answer):
    group=packet.get('listing_group')
    order=answer.get('listing_order')
    if not group or not order:
        return
    early=set(order['prioritize'])
    late=set(order['later'])
    if early & late or not (early|late)<=group.keys():
        return
    ranks={k:-1 if k in early else 1 for k in early|late}
    with L.worker_write(db):
        db.execute('INSERT OR IGNORE INTO meta(key,value) VALUES(?,?)',(packet['listing_key'],L.encode(ranks)))


def ranks(db, spec, years):
    if not spec.get('requireYear') or not spec.get('agentReview') or spec.get('history'):
        return {}
    result={}
    for key,value in db.execute("SELECT key,value FROM meta WHERE key GLOB ?",(prefix(spec['city'],years)+'*',)):
        digest=key.split('/')[-2]
        order=json.loads(value)
        for sid,url in db.execute("""SELECT s.id,s.url FROM sources s
                JOIN sources parent ON parent.id=json_extract(s.proof,'$.parent') AND parent.city=s.city
                WHERE s.city=? AND s.id IN (SELECT value FROM json_each(?)) AND parent.sha=?
                AND json_extract(s.proof,'$.receipt.sha256')=parent.sha""",(spec['city'],L.encode(list(order)),digest)):
            result[url]=order[str(sid)]
    return result
