"""Local command for a private edition, with no imports from the evaluation harness."""
from contextlib import contextmanager, ExitStack, redirect_stdout
import argparse
import json
import os
from pathlib import Path
from urllib.request import urlopen
import sys
sys.path.insert(0,str(Path(__file__).resolve().parents[1]))
from search import Search, saved, llm, check, read, editions, vectors, CITY
import answer_verifier


def enriched_review(current, enriched):
    """A context update may add annotations, never swap texts or undo a hold."""
    from content_export import review_data
    from content_inventory import reading_digest
    check(current['withdrawn_reviews']==enriched['withdrawn_reviews'] and
          all(pin in current.get('studies',[]) for pin in enriched.get('studies',[])),
          'Different withdrawals or study permissions')

    def readings(meta):
        rows={}
        for key,record in review_data(meta['review']).items():
            src=record['source']
            identity=reading_digest(src)
            check(identity not in rows,'Ambiguous reading identity')
            rows[identity]=(record['final'],key in meta['held_readings'],src.get('context',[]))
        return rows

    before,after=readings(current),readings(enriched)
    check(before.keys()==after.keys() and all(
          old[:2]==after[k][:2] and all(note in after[k][2] for note in old[2])
          for k,old in before.items()),'Context must preserve every reading, restriction and decision')
    return enriched['review']


def refresh_updates(home,base=None,context_from=None):
    """Use the producer's completion ledger and recheck the resulting private candidate."""
    import content_export
    pointer=read(home/'current.json')
    with redirect_stdout(sys.stderr):
        key=content_export.stage_updates(pointer,base=base)
        if context_from is not None:
            current,_=content_export.pinned(home/'exports',key)
            enriched,_=content_export.pinned(home/'exports',context_from)
            check(enriched['previous']==pointer['export'] and enriched['edition']==pointer['edition']
                  and enriched['receipt']==pointer['receipt'],'Stale context export')
            review=enriched_review(current,enriched)
            if review!=current['review']:
                key=content_export.stage(pointer,studies=current['studies'],review=review)
    check(read(home/'current.json')==pointer,'Changed active Reader')
    return key


@contextmanager
def session(cache,review=None,pin=None,*,combined=False,archive=None,staged=None,ranker_python=None,
            refresh=False,context_from=None,select=False,check_coverage=False):
    """One authenticated local service for the batch, stopped even on an exception."""
    home = editions.jobs.folder('simulation')
    check(cache.parent.resolve() == cache.parent and cache.parent.stat().st_mode & 0o077 == 0
          and not cache.is_relative_to(home.parent) and cache.name.endswith('.offline.sqlite3'),
          'Use a private offline cache outside the edition workspace')
    if cache.exists():
        check(cache.stat().st_mode & 0o077 == 0 and cache.stat().st_nlink == 1, 'Unsafe existing index')
    check(combined or not archive, 'Archive pins require --combined')
    check(combined or staged is None, 'A staged export requires --combined')
    check(combined or ranker_python is None, 'Reranking requires --combined')
    check(combined or not (refresh or select), 'Private updates and selection require --combined')
    check(select or not check_coverage, 'Use --check-coverage with --combined --select')
    check(refresh or context_from is None,'Use --context-from with --refresh-updates')
    if refresh:
        staged=refresh_updates(home,staged,context_from)
    with ExitStack() as stack:
        export = None
        if combined:
            from content_export import open_current
            from history import open_reader
            from unified import Combined
            export = stack.enter_context(open_current(home,staged=staged))
            binding = export.manifest.get('review')
            expected = (Path(binding['path']),binding['sha']) if binding else (None,None)
            check((review,pin) in ((None,None),expected), 'Use the active export review')
            review,pin = expected
        stack.enter_context(saved.offline())
        models = {**saved.models(),answer_verifier.MODEL:answer_verifier.DIGEST}
        with urlopen(llm.OLLAMA+'tags',timeout=6) as r:
            installed = {m['name']:m['digest'] for m in json.load(r)['models']}
        check(all(installed.get(k)==v for k,v in models.items()), 'Pinned comparison models unavailable')
        search = Search(home,cache,review=review,pin=pin,export=export)
        if combined:
            ranker=None
            if ranker_python is not None:
                import reranking
                from inputs import DOCS
                ranker=stack.enter_context(reranking.local(ranker_python,DOCS))
                models[ranker.identity['model']]=ranker.identity['sha']
            search = Combined(stack.enter_context(open_reader(search,cache.parent,export,archive)),ranker,
                              select=select,check_coverage=check_coverage)
            search.stats['staged']=staged
        yield search, models


if __name__ == '__main__':
    os.umask(0o077)
    ap=argparse.ArgumentParser(description=__doc__)
    ap.add_argument('input',type=Path,help='Private JSON array of Reader query payloads')
    ap.add_argument('cache',type=Path)
    ap.add_argument('--review',type=Path)
    ap.add_argument('--pin')
    ap.add_argument('--combined',action='store_true',help='Join the active private export and approved local Reader')
    ap.add_argument('--archive',type=Path,help='Optional trusted JSON map of archive paths to SHA-256 digests')
    ap.add_argument('--staged',help='Inspect a verified successor export without making it active')
    ap.add_argument('--refresh-updates',action='store_true',help='Collect completed simulation studies, optionally retaining --staged study permissions')
    ap.add_argument('--context-from',help='Preserve reviewed annotations for the same readings using this private export digest')
    ap.add_argument('--select',action='store_true',help='Select existing passages instead of writing new claims in combined search')
    ap.add_argument('--check-coverage',action='store_true',help='Check requested facts in a separate local reading of the same packet')
    ap.add_argument('--ranker-python',type=Path,help='Enable local Qwen reranking using this MLX interpreter')
    args=ap.parse_args()
    queries=read(args.input)
    with session(args.cache,args.review,args.pin,combined=args.combined,
                 archive=read(args.archive) if args.archive else None,staged=args.staged,
                 ranker_python=args.ranker_python,refresh=args.refresh_updates,
                 context_from=args.context_from,select=args.select,check_coverage=args.check_coverage) as (search,models):
        current=llm.MODEL
        try:
            for name in (current,answer_verifier.MODEL):
                llm.MODEL=name
                for case in queries:
                    payload={'municipality':CITY,**case}
                    payload.setdefault('scope','city')
                    trace={}
                    with redirect_stdout(sys.stderr):
                        answer=search.answer(payload,trace)
                    print(json.dumps(dict(edition=search.edition['edition'],model=name,id=case.get('id'),
                                         staged=search.stats.get('staged') if args.combined else None,
                                         index=search.history.export.manifest['index'] if args.combined else None,
                                         answer=answer,trace=trace),ensure_ascii=False),flush=True)
        finally:
            llm.MODEL=current
