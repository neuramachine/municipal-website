"""Open local resident research on the current Reader without replacing the shared export."""
from contextlib import contextmanager
import json
from pathlib import Path
from tempfile import TemporaryDirectory
from types import SimpleNamespace

import content_editions as editions
import content_export as export
import content_inventory as inventory
from inputs import SITE, WORK, check, digest, read, sha
import resident_intake as intake
from municipal_research import permit


def projection(home):
    """Only stage a changed presentation over the same verified, approved baseline."""
    pointer=read(permit.private(home/'current.json'))
    meta,_=export.pinned(home/'exports',pointer['export'])
    files={k:sha(SITE.parent/k) for k in meta['projection']}
    if files==meta['projection']:
        return None
    check(meta['edition']==pointer['edition'] and meta['receipt']==pointer['receipt']
          and meta['extract']==sha(inventory.EXTRACT) and meta['projector']==sha(inventory.PROJECT),
          'Different Reader or projector')
    # Serialize only private builders. open_current revalidates the pinned
    # index, live grants, active predecessor and all watched inputs on use.
    cache=intake.state.private_folder(WORK/'resident-projections')
    name=digest([pointer,files])+'.json'
    with intake.state.lock(cache):
        if (cache/name).exists():
            key=read(permit.private(cache/name))['key']
        else:
            key=export.stage(pointer,studies=meta.get('studies'))
            intake.put(cache,name,dict(key=key))
    staged,_=export.pinned(home/'exports',key)
    check(all(staged.get(k)==meta.get(k) for k in
              ('base','parent','edition','receipt','review','withdrawn_reviews'))
          and staged['projection']==files and staged['studies']==meta.get('studies',[]) and staged['previous']==pointer['export'] and not staged['publication'],
          'Different source or review scope in staged Reader')
    return key


@contextmanager
def current():
    # Resolve the installed offline receiver using the private launcher path.
    import search, history
    home=editions.jobs.folder('simulation')
    with export.open_current(staged=projection(home)) as x, TemporaryDirectory(dir=WORK) as scratch:
        edition,state=editions.verify(home,Path(editions.current(home)['path']))
        bundle=export.review_data(x.manifest['review']) or {}
        withdrawn=set(x.manifest['withdrawn_reviews'])
        excluded=set(x.manifest['held_readings'])|withdrawn
        excluded.update(k for k,item in bundle.items() if inventory.reading_digest(item['source']) in withdrawn)
        holds,gone=search.review_blocks(bundle,excluded,withdrawn)
        additions={k:s for k,s in search.approved(bundle) if k not in excluded}
        blocks={}
        for k,raw in x.db.execute("select id,payload from entries where kind='fact' and json_extract(uses,'$.local_reviewed_quote')=1"):
            f=json.loads(raw)['finding']
            check(f['id']==k and f['kind']=='fact' and f['value']==f['quotation'] and f['evidence']
                  and all(u['sha'] in state['model_access'] for u in f['evidence']),'Inactive reviewed quotation')
            pages=tuple(dict.fromkeys((u['sha'],u['physical']) for u in f['evidence']))
            blocks[k]=search.Block(k,f['subject'],f['title'],pages,f['quotation'],f['qualifications'],f['revision'])
        s=SimpleNamespace(edition=edition,state=state,guard=x.guard,blocks=blocks,additions=additions,
                          held_pages=holds,withdrawn_pages=gone)
        with history.open_reader(s,Path(scratch),x) as h:
            h.resident_projection=Path(scratch)
            yield h
            h.guard()
