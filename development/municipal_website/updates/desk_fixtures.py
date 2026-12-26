"""Provision immutable, processor-specific synthetic transfers using the Desk's interpreter."""
from pathlib import Path
import json
import os
import sys

if __name__=='__main__':
    # Called only from the verification workspace. The two projects both have a test_investigation.
    desk=Path(sys.argv[1]).resolve(strict=True)
    sys.path.insert(0,str(desk))
    import decision_knowledge as knowledge
    import desk_scope
    import pymupdf
    os.umask(0o077)
    if sys.argv[2]=='live':
        file=Path(sys.argv[3])
        view=knowledge.live(file.parent.parent,file)
        if not view['synthetic']:
            raise ValueError('Exercise only')
        print(json.dumps(view))
    else:
        import fcntl
        from tempfile import mkdtemp
        from test_passages import receipt
        from test_investigation import Example,run,scripted,table_fixture,table_response,transfer
        base=Path(sys.argv[2])
        base.mkdir(parents=True,exist_ok=True)
        stamp=desk_scope.fingerprint([desk_scope.contract(),pymupdf.__version__])
        pointer=base/(stamp+'.json')
        with (base/'provision.lock').open('a') as lock:
            fcntl.flock(lock,fcntl.LOCK_EX)
            if not pointer.exists():
                root=Path(mkdtemp(dir=base,prefix='synthetic-'))
                files=dict(ordinary=receipt(root/'ordinary'), recovery=receipt(root/'recovery',recovery=True))
                for name,answer in [('current',scripted),('table',table_response)]:
                    folder=root/name
                    folder.mkdir()
                    f=Example(folder,table_fixture()) if name=='table' else Example(folder)
                    run(f,answer)
                    files[name]=Path(transfer.export(f.work)['file'])
                temp=root/'transfers.json'
                temp.write_text(json.dumps({k:str(v) for k,v in files.items()},indent=2))
                os.link(temp,pointer)
            print(pointer.read_text())
else:
    from functools import cache
    import subprocess
    from inputs import DOCS,REFRESH,read,check
    from decision_knowledge import changes,dependencies
    def call(*args):
        cmd=[DOCS/'.venv/bin/python','-I','-B',Path(__file__),REFRESH/'decision_pipeline',*args]
        return json.loads(subprocess.check_output(cmd,timeout=120))

    @cache
    def fixtures():
        base=DOCS/'runs/website-updates/phase6c0/desks'
        paths={k:Path(v) for k,v in call(base).items()}
        check(all(p.resolve(strict=True)==p and p.is_relative_to(base) for p in paths.values()),'Unsafe fixture path')
        return paths

    def reference(file):
        data=read(file)
        check(data['synthetic'] is True,'Synthetic fixture required')
        return dict(file=str(file),doc=data['source']['doc'],sha=data['source']['sha256'])

    def live(work,file):
        check(file.parent.parent==work and file in fixtures().values(),'Not a verification transfer')
        return call('live',file)
