"""Remove one unlinked approved original in an isolated copy, then re-admit the same bytes."""
from contextlib import closing
from pathlib import Path
import json
import os
import sqlite3
import subprocess
import tempfile

from inputs import PACKAGE, WORK, check, encode, observe, ro, sha, read
import admission
import edition
import workflow
import impact

DOCUMENT='doc-03a5674a8d3f8f273cfe'


def run(root):
    doc=DOCUMENT
    base=edition.verify()
    rows,mapping,_,epoch=observe(PACKAGE/'site/resident')
    source=base['catalogue'][doc]
    h=source['sha']
    pub=base['publishers'][doc]
    check(base['approved'][doc]==rows[doc]['actual']==h and not rows[doc]['restricted']
          and set(impact.relationships(base)[0][doc])=={'catalogue'}
          and doc not in base['hidden'] and not pub.get('source_version') and h not in base['versions']
          and source['status']=='image_only_needs_text','Requires an approved, unlinked image-only original')
    check(doc in read(PACKAGE/'site/resident/packing-parity.json')['catalog_ids'],'Unregistered source')
    before=root/'before'
    after=root/'after'
    root.mkdir(mode=0o700,parents=True,exist_ok=False)
    with tempfile.TemporaryDirectory(dir=root) as folder:
        stage=Path(folder)
        subprocess.run(['/bin/cp','-cR',str(PACKAGE/'site'),str(stage/'site')],check=True)
        resident=stage/'site/resident'
        with closing(sqlite3.connect(resident/'corpus.sqlite3')) as db:
            pages=list(db.execute('select page,raw_text from pages where document_id=? order by page',(doc,)))
            check(pages and not any(text for n,text in pages),'Replay would change searchable content')
            for table,key in [('pages','document_id'),('source_urls','document_id'),('documents','id')]:
                db.execute('delete from '+table+' where '+key+'=?',(doc,))
            db.commit()
        subprocess.run(['/usr/bin/zip','-qd',str(resident/'official-sources.zip'),doc+'.pdf'],check=True)
        with closing(sqlite3.connect(resident/'research.sqlite3')) as db:
            db.execute('delete from documents where id=?',(doc,))
            db.commit()
        del base['catalogue'][doc], base['publishers'][doc]
        del base['timeline']['source_copies'][h],base['timeline']['source_formats'][doc]
        (resident/'publishers.json').write_text(encode(base['publishers']))
        (resident/'timeline.json').write_text(encode(base['timeline']))
        edition.rebuild(resident,{})
        base['manifest']=edition.preview_manifest(stage,base['manifest'],{},
                            changed=edition.MUTABLE|edition.BINDINGS,replay=True)
        base['weekly']=edition.compare.inspect(stage)
        edition.indexes(resident,base['catalogue'])
        stage.rename(before)
    # Reuse the exact retained display fields, SHA and publisher. No invented Collection merge or operator event.
    base['replay_folder']=before
    base['retained_replay']={doc:dict(sha=h,meta=source['meta'],url=pub['urls'][0],review=base['identity'],
                                      pages=[n for n,_ in pages])}
    items,patches,totals=workflow.plan(base,rows,{doc:'addition'},rows,mapping['register'])
    entry,=[x for x in items if x['state']=='proposed']
    check(entry['doc']==doc and len(patches)==29,'Replay scope changed')
    additions={doc:entry['review']['proposal']}
    proposed=edition.build(base,patches,after,additions)
    check(read(after/'release.json')['citations']==read(PACKAGE/'release.json')['citations']
          and read(after/'site/resident/timeline.json')==read(PACKAGE/'site/resident/timeline.json')
          and read(after/'site/resident/publishers.json')==read(PACKAGE/'site/resident/publishers.json'),
          'Replay failed to recover approved sources')
    check(epoch==workflow.checkpoint() and admission.approvals()[1]==base['approval_id'],'Stale replay')
    result=dict(document=doc,record=additions[doc],approval_file=str(admission.APPROVALS),
                original=str(admission.original(doc,h)),retained=str(PACKAGE/'release.json'),
                before=base['weekly'][0],after=proposed['summary'],corrections=len(patches),
                before_manifest=sha(before/'release.json'),after_manifest=proposed['manifest'])
    (root/'result.json').write_text(encode(result))
    print(root,doc,'Restored all approved identities and bindings')


if __name__=='__main__':
    import sys
    os.umask(0o077)
    root=Path(sys.argv[1]).resolve()
    if sys.argv[2:]==['--serve']:
        import signal
        sys.path.insert(0,str(Path(__file__).resolve().parent))
        import server
        result=read(root/'result.json')
        signal.signal(signal.SIGTERM,lambda *_:sys.exit(0))
        try:
            for side in ('before','after'):
                server.launch('replay-'+side,root/side,result[side+'_manifest'],result[side]['snapshot'])
            print('Replay ready on 32243 and 32244',flush=True)
            signal.pause()
        finally:
            for name in list(server.children):
                server.stop(name)
    else:
        run(root)
