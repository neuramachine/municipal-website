"""Approved interpretations are citable texts. They never become original quotations."""
from dataclasses import dataclass

from inputs import check, encode
import research_knowledge as knowledge


@dataclass(frozen=True)
class Interpretation:
    key: str
    revision: str
    origin: str
    status: str
    receipt: str
    title: str
    text: str
    pages: tuple
    notes: tuple
    claims: tuple
    local: bool
    values: tuple

    def in_scope(self, allowed):
        return allowed is None or all((d,n) in allowed for d,h,n in self.pages)


def project(row, search):
    """Read an authenticated active export entry, never a research draft or a UI projection."""
    if not row['uses']['index'] or not row['uses']['attributed']:
        return
    state=search.state
    payload=row['payload']
    key=row['key']
    pages=[]
    claims=()
    notes=[]
    values=[]
    if (row['kind'],row['origin'])==('card','reviewed_conclusion'):
        link=payload['binding']
        check(link==state['links'][row['id']] and row['id'] not in state['superseded'],
              'Superseded conclusion')
        status,receipt=payload['review'],link['review']
        claims=tuple(link['claims'])
        if not claims or any(k not in search.blocks or search.blocks[k].revision!=rev
                             for k,rev in link['claims'].items()):
            return
        support={(h,n) for k in claims for h,n in search.blocks[k].pages}
        declared={(s['sha'],n) for s in link['sources'] for n in s['pages']}
        check(support==declared, 'Missing support for reviewed conclusion')
        pages=[(knowledge.doc(h),h,n) for h,n in sorted(declared)]
        title,text=link['heading'],payload['text']
        if payload.get('date_role') and payload.get('date'):
            notes.append(payload['date_role']+' · '+payload['date'])
            values.append(payload['date'])
        if payload.get('limits'):
            notes.append(payload['limits'])
    elif (row['kind'],row['origin'])==('finding','reviewed_finding'):
        value=payload['finding']
        status,receipt=payload['status'],payload['review']
        title,text=value['subject'],value['statement']
        check(set(payload['pages'])=={s['page'] for s in value['support']}, 'Incomplete finding')
        for name,p in sorted(payload['pages'].items()):
            h=p['sha']
            doc=state['site']['source_copies'][h]
            check(p['document']=='document:'+doc, 'Unbound finding page')
            if h in state['bank']:
                check(state['bank'][h]['grant']==p['grant'], 'Changed source grant')
            pages.append((doc,h,p['physical']))
        # Retain source-local handles for relationships across files. Do not
        # promote the study's support snippets to separate verbatim readings.
        details={k:value[k] for k in ('stage','context','conditions','entities','dates',
                                      'quantities','relations','limits') if value.get(k)}
        if details:
            notes.append(encode(details))
        # Internal page handles and cross-references are locators, never figures.
        values.extend(v['value'] for v in value.get('dates',()))
        values.extend(v['printed'] for v in value.get('quantities',()))
    else:
        return
    check(pages and receipt and status in ('confirmed','corrected') and text.strip(),
          'Missing reviewed interpretation')
    if any((d,n) in search.withdrawn_pages or any([h,n] in r['retired'] for r in state['retirements'])
           for d,h,n in pages):
        return
    local=all(h in state['model_access'] for _,h,_ in pages)
    return Interpretation(key,row['revision'],row['origin'],status,receipt,title,text,
                          tuple(pages),tuple(notes),claims,local,tuple(values))


def index(search, export):
    for key, in export.db.execute("select key from entries where kind in ('card','finding') order by key"):
        item=project(export.get(key),search)
        if not item:
            continue
        search.interpretations[key]=item
        if not item.local:
            continue  # Even an embedding or a reranker is a model call.
        if item.claims:
            # Reuse the approved card's existing embedding. Identity and
            # qualifications come from this edition, even on a vector hit.
            route='card/'+key.removeprefix('card:')
            check(route in search.routes, 'Missing active card route')
            search.interpretation_routes[route]=key
        else:
            content='\n'.join((item.title,item.text,*item.notes))
            for i in range(0,len(content),1100):
                route=f'{key}/{i}'
                search.routes[route]=(content[max(0,i-120):i+1100],(),item.revision)
                search.interpretation_routes[route]=key
