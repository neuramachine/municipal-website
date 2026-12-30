"""Freeze the import tree before signing a story run. No data, credentials, or dispatch."""
from hashlib import sha256
from pathlib import Path
import os

def prepare(destination):
    """A concurrent edit to Collection Desk must not change the code of an in-flight job."""
    home=Path(__file__).resolve().parent
    project=home.parents[1]
    source=project/'municipal_data/collection'
    if not destination.is_absolute() or destination.resolve()!=destination or destination.exists():
        raise ValueError('Choose a new private worker directory')
    destination.parent.mkdir(mode=0o700,parents=True,exist_ok=True)
    destination.mkdir(mode=0o700)
    files=[p for p in (home/'municipal_research').rglob('*.py') if p.is_file()]
    files.extend([home/'decision_pipeline/reading_numbers.py',home/'story_review.py',home/'story_batch.py',
                  home/'story_approval.py',
                  source/'ledger.py',source/'codex_plan.py',source/'document_investigation.py',
                  source/'passage_request.py',source.parent/'tools/corpus.py',source.parent/'tools/source_copy.py'])
    copied={}
    for file in sorted(files):
        name=file.relative_to(project)
        target=destination/name
        target.parent.mkdir(mode=0o700,parents=True,exist_ok=True)
        raw=file.read_bytes()
        with target.open('xb') as out:
            os.fchmod(out.fileno(),0o400)
            out.write(raw)
        copied[str(name)]=sha256(raw).hexdigest()
    for name,expected in copied.items():
        path=project/name
        if expected!=sha256(path.read_bytes()).hexdigest() or expected!=sha256((destination/name).read_bytes()).hexdigest():
            raise ValueError('Processor changed while making the worker copy')
    # Closed studies also have to remain inspectable after a later development edit.
    archive=destination.parent/'processors'
    archive.mkdir(exist_ok=True,mode=0o700)
    if archive.resolve()!=archive:
        raise ValueError('Invalid processor archive')
    for name in ('codex_plan.py','ledger.py'):
        client=destination/'municipal_data/collection'/name
        raw=client.read_bytes()
        sealed=archive/(sha256(raw).hexdigest()+'.py')
        if not sealed.exists():
            with sealed.open('xb') as f:
                os.fchmod(f.fileno(),0o400)
                f.write(raw)
        if sealed.resolve()!=sealed or sealed.read_bytes()!=raw:
            raise ValueError('Archived client changed')
    (destination/'runs/website-updates/phase6c2/evaluator').mkdir(parents=True,mode=0o700)
    return copied


def retain_release(expected=None):
    """Install the trusted local development sources for later, read-only replay."""
    from tempfile import TemporaryDirectory
    import story_approval
    from municipal_research import contracts,permit
    from municipal_research.stories import runtime,series,sources
    releases=story_approval.WORK/'replay-releases'
    releases.mkdir(mode=0o700,exist_ok=True)
    key=runtime.code()
    # These releases are installed from the development checkout, never from a
    # mutable job directory. A shared client or reviewer can change on its own.
    name=contracts.digest(expected) if expected is not None else key
    dest=permit.private(releases)/name
    identity=dict(implementation=key,reviewer=series.reviewer_version(),contract=contracts.CONTRACT)
    if not dest.exists():
        with TemporaryDirectory(dir=releases) as directory:
            pending=Path(directory)/'release'
            files=prepare(pending/'worker')
            contracts.require(expected is None or expected==files,'Checkout changed during preparation')
            sources.save(pending/'release.json',dict(files=files,**identity))
            try:
                pending.rename(dest)
            except OSError:
                if not dest.exists():
                    raise
    receipt=permit.private(permit.private(dest)/'release.json')
    release=sources.read(receipt)
    contracts.require(all(release[k]==v for k,v in identity.items()) and
                      (expected is None or release['files']==expected),'Different replay release')
    verify_tree(dest,release['files'])
    return receipt


def verify_tree(dest,files):
    from municipal_research import permit
    from municipal_research.contracts import require
    tree=permit.private(dest/'worker')
    require(all(not p.is_symlink() for p in tree.rglob('*'))
            and {str(p.relative_to(tree)):permit.file_sha(permit.private(p))
                 for p in tree.rglob('*') if p.is_file()}==files,'Different installed replay software')
    return tree


def finished_deliveries(root):
    """Verify a signed budget stop between deliveries, without generating a candidate or a new call."""
    import story_review as review
    from municipal_research import permit,worker
    from municipal_research.contracts import require,digest
    from municipal_research.stories import sources,study

    class Boundary(Exception):
        pass

    class Prefix(review.Replay):
        def dispatch(self,packet,images,rules,schema):
            if self.seq<=count:
                return super().dispatch(packet,images,rules,schema)
            require(packet['role']=='discover editorial changes'
                    and self.seq==count+1 and not self.events.get(self.seq)
                    and self.tokens+worker.reserve(packet,images,rules,schema)>self.limits['tokens'],
                    'Not a verified pre-dispatch budget stop between deliveries')
            raise Boundary

    with review.database(root) as db:
        db.execute('begin')
        key,scope,status=review.job_info(db)
        closure=permit.private(review.approval_records(key)/(key+'.revoked'))
        require(status=='partial' and scope.get('deliveries')
                and sources.read(closure)['state']==status
                and not db.execute("select 1 from turns where state!='returned'").fetchone(),
                'Only a closed batch with no unresolved submission can be inspected')
        count=db.execute('select count(*) from turns').fetchone()[0]
        audit=Prefix(root,db,partial=True)
        try:
            study.execute(audit)
        except Boundary:
            pass
        else:
            raise ValueError('No unfinished delivery')
        audit.live()
        done=[review.stored(db,key,f'delivery{i}') for i in range(1,len(scope['deliveries'])+1)
              if f'delivery{i}' in audit.verified]
        remaining=scope['deliveries'][len(done):]
        require(done and remaining and [d['documents'] for d in done]==scope['deliveries'][:len(done)]
                and db.execute('select count(*) from findings').fetchone()[0]==len(audit.verified)
                and db.execute("select reason from jobs").fetchone()[0]=='Insufficient prospective token reserve'
                and not {'candidate','receipt','pending'}.intersection(audit.verified),
                'Unexpected fields, receipts or stopping point')
        return dict(job=key,state='partial',deliveries=done,untouched=remaining,fields=audit.verified,
                    ledger=permit.file_sha(root/'research.sqlite3'),assignments=count,tokens=audit.tokens,
                    usage=dict(audit.cost),threads=len(audit.threads),image_views=audit.images,
                    model=audit.grant['profile']['model'],effort=audit.grant['profile']['effort'],
                    originals_checked=True,approved_for_publication=False,publication=False,decision_admission=False)


def audit_closed(root,*,prefix=False):
    """Rebuild a signed receipt from an installed release, never from a job-supplied program."""
    import json,subprocess,sys
    import story_review as review
    from municipal_research import permit
    from municipal_research.contracts import require,digest
    from municipal_research.stories import runtime,sources,series
    import story_approval
    releases=story_approval.WORK/'replay-releases'
    inventory=root.parent/'operator/files.json'
    installed=None
    if inventory.is_file():
        installed=releases/digest(sources.read(permit.private(inventory)))
    with review.database(root) as db:
        job,scope,status=review.job_info(db)
        require(status==('partial' if prefix else 'review') and scope.get('deliveries'),'Expected a closed batch')
        if not prefix and (not installed or not installed.exists()) and scope['implementation']==runtime.code() and scope['reviewer']==series.reviewer_version():
            return review.audit(root)
        started,=db.execute("select detail from history where job=? and stage='started'",(job,)).fetchall()
        review.signed_job(root,job,scope,json.loads(started[0]))
    require(permit.private(review.approval_records(job)/(job+'.revoked')).is_file(),'Unclosed research')
    # Older releases were installed under the signed stories implementation.
    dest=permit.private(installed if installed and installed.exists() else releases/scope['implementation'])
    release=sources.read(permit.private(dest/'release.json'))
    files=release['files']
    code='development/municipal_intelligence_refresh/'
    stories=code+'municipal_research/stories/'
    require(all(release[k]==scope[k] for k in ('contract','implementation','reviewer'))
            and files[code+'story_review.py']==scope['reviewer']
            and digest({k[len(stories):]:v for k,v in files.items() if k.startswith(stories)})==scope['implementation']
            and (dest!=installed or digest(files)==dest.name),
            'Different installed replay software')
    tree=verify_tree(dest,files)
    # The installed tree has no user-selected entry point. Offline audit also
    # reconstructs every packet, evidence binding, turn, signature and result.
    script="""import sys,contextlib,json
from pathlib import Path
sys.path[:0]=sys.argv[3:]
import story_review
with contextlib.redirect_stdout(sys.stderr):
    if sys.argv[2]=='prefix':
        from development.municipal_intelligence_refresh.story_worker_copy import finished_deliveries
        result=finished_deliveries(Path(sys.argv[1]))
    else:
        result=story_review.audit(Path(sys.argv[1]))
print(json.dumps(result))
"""
    program=tree/code
    result=subprocess.run([sys.executable,'-IB', '-c',script,str(root),'prefix' if prefix else 'full',str(program),
                           str(Path(__file__).resolve().parent/'decision_pipeline'),str(tree),
                           str(Path(__file__).resolve().parents[2])],
                          cwd=tree,capture_output=True,timeout=280)
    require(result.returncode==0,'Closed study failed independent offline replay')
    return json.loads(result.stdout)


if __name__=='__main__':
    import argparse
    parser=argparse.ArgumentParser(description=__doc__)
    parser.add_argument('destination',type=Path,help='Unused operator/worker folder beside the case')
    args=parser.parse_args()
    os.umask(0o077)
    tree=args.destination.absolute()
    files=prepare(tree)
    print('Verified',len(files),'files in',tree)
    print('Prepend this directory to PYTHONPATH for planning, preflight, execution and replay')
    print(tree/'development/municipal_intelligence_refresh')
