"""Build the signed edition's local search index. Use --catalog-only for a fresh
complete text catalog without an encoder, running Reader or website connection.
The default command adds vectors to the physical index made by archive_pages.py.
"""
import argparse
from contextlib import closing
import json
import os
from pathlib import Path
import socket
import subprocess
import tempfile
import time

import numpy as np

import compare_resident_models as paired


def encode(index, pages, cache, out):
    import archive_pages
    import retrieval_vectors
    transfer = retrieval_vectors.Store(cache)
    keys, rows, batch = [], [], []
    try:
        for location, text in archive_pages.vector_inputs(index, pages):
            keys.append(location)
            batch.append(text)
            if len(batch)==12:
                rows.extend(transfer.encode(batch))
                batch=[]
                if len(keys)%120==0:
                    print('Encoded',len(keys),flush=True)
        if batch:
            rows.extend(transfer.encode(batch))
        if not rows or transfer.digest!=index.settings['encoder'] or len(keys)!=len(rows):
            raise RuntimeError('Incomplete vectors or wrong encoder')
        matrix=np.asarray(rows,dtype='<f2')
        if matrix.shape!=(len(keys),index.matrix.shape[1]) or not np.isfinite(matrix).all():
            raise RuntimeError('Invalid vectors')
        with tempfile.NamedTemporaryFile(dir=out.parent,delete=False) as fp:
            np.savez(fp,binding=archive_pages.key(index.settings['signature']),
                     encoder=transfer.digest,items=json.dumps(keys),vectors=matrix)
            tmp=Path(fp.name)
        if out.exists():
            tmp.unlink()
            raise FileExistsError(out)
        tmp.replace(out)
    finally:
        transfer.db.close()
    return len(rows)


def load_edition(root, state):
    os.environ.update(MUNICIPAL_SEARCH_STATE=str(state),
                      MUNICIPAL_RESEARCH_INDEX=str(root/'research.sqlite3'),
                      MUNICIPAL_REVIEWED_ENRICHMENT=str(root/'reviewed-search.sqlite3'))
    import resident_server
    resident_server.DATA=root
    return resident_server.Edition()


def catalog_only(state):
    """Finish all formats before making the database visible. Never replace a live index."""
    import archive_pages
    root, _ = paired.local_rag.development_data()
    state.mkdir(parents=True, exist_ok=True, mode=0o700)
    with tempfile.TemporaryDirectory(dir=state) as stage:
        app = load_edition(root, Path(stage))
        index = app.catalog.research
        signature = index.settings['signature']
        pages = archive_pages.destination(app.catalog, signature)
        target = state / pages.name
        if target.is_symlink() or target.exists():
            raise FileExistsError(target)
        archive_pages.build(app.catalog, signature, app.publications)
        counts = archive_pages.add_publications(index, pages, originals=root)
        if any(kind.startswith('failed_') for kind in counts):
            raise ValueError('Native page processing failed')
        os.link(pages, target)
        print('Catalog', target.name, counts, flush=True)


def build(state):
    root,manifest=paired.local_rag.development_data()
    if paired.dev()['snapshot']!=manifest['snapshot']:
        raise RuntimeError('Wrong local edition')
    with socket.socket() as probe:
        probe.bind(('127.0.0.1',0))
        port=probe.getsockname()[1]
    api=f'http://127.0.0.1:{port}/api/'
    os.environ['MUNICIPAL_OLLAMA_API']=api
    import archive_pages
    import official_web
    import retrieval_vectors
    app=load_edition(root,state)
    index=app.catalog.research
    index.web=index.catalog.web=official_web.WebIndex(paired.local_rag.weekly/'state'/index.city,index,
                                  {d:r['sha256'] for d,r in app.publications.items()})
    if index.web.key!=paired.dev()['web']:
        raise RuntimeError('Wrong website edition')
    index.public.sync()
    pages=archive_pages.destination(index.catalog,index.settings['signature'])
    out=pages.with_suffix('.npz')
    if out.exists() or not pages.is_file() or pages.is_symlink():
        raise ValueError('Need completed archive pages and an unused destination')
    print('Catalog',archive_pages.add_publications(index,pages,originals=root),flush=True)
    cache=pages.with_suffix('.vectors-cache')
    with paired.local_rag.model_service(port) as worker:
        for _ in range(80):
            pid=subprocess.run(['/usr/sbin/lsof','-nP','-t',f'-iTCP:{port}','-sTCP:LISTEN'],
                               timeout=5,capture_output=True,text=True).stdout.strip()
            if pid or worker.poll() is not None:
                break
            time.sleep(.15)
        if (pid!=str(worker.pid) or paired.read(api+'version')!=paired.read(paired.BASE+'version')
                or paired.installed(api,'tags').get(retrieval_vectors.MODEL)!=index.settings['encoder']):
            raise RuntimeError('Missing pinned local encoder')
        retrieval_vectors.API=api
        print('Isolated encoder',worker.pid,port,flush=True)
        count=encode(index,pages,cache,out)
    if worker.poll() is None:
        raise RuntimeError('Encoder still running')
    cache.unlink()
    print('Completed',count,flush=True)


if __name__=='__main__':
    os.umask(0o077)
    parser=argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--state',type=Path,required=True)
    parser.add_argument('--catalog-only', action='store_true',
                        help='Build a new native text catalog from the verified local edition, without vectors.')
    args=parser.parse_args()
    (catalog_only if args.catalog_only else build)(args.state.resolve())
