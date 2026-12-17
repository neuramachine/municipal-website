"""Exercise optional packaging against real approved inputs, without staging an install."""
import json
from pathlib import Path
import sys
from tempfile import TemporaryDirectory

here=Path(__file__).resolve().parent
web=here.parents[1]
sys.path.insert(0,str(web/'deployment/macos'))
from build_resident import attach_questions, sha, WEB
from macos.manage import REVIEWED, reviewed_environment, snapshot_id, source_package


def rejected(fn):
    try:
        fn()
    except (RuntimeError,ValueError,KeyError):
        return
    raise AssertionError('Invalid component accepted')


if __name__=='__main__':
    root=Path(sys.argv[1]).resolve()
    _,approved=source_package(root.parents[1])
    path=Path(sys.argv[2])
    reference=json.loads((here/'catalogue.json').read_bytes())
    with TemporaryDirectory() as temp:
        site=Path(temp)
        component=site/REVIEWED
        component.parent.mkdir(parents=True)
        files=dict(approved['files'])
        files[str(WEB/'reviewed_questions.py')]=sha(web/'reviewed_questions.py')
        # A pending inventory must not enable the feature.
        pending=dict(approved,files=files,resident_scope_approved=False)
        assert not reviewed_environment(site,pending)
        attach_questions(site,pending,path,reference)
        assert snapshot_id(files)==approved['snapshot']
        assert not reviewed_environment(site,pending)
        assert not any(set(c)&{'reason','limit','aliases','initial','independent'}
                       for c in json.loads(component.read_bytes())['cards'])
        rejected(lambda: reviewed_environment(site,dict(pending,preview_only=True)))
        rejected(lambda: reviewed_environment(site,dict(pending,snapshot='0'*64)))
        component.write_bytes(component.read_bytes()+b' ')
        rejected(lambda: reviewed_environment(site,pending))
        modified=json.loads(path.read_bytes())
        bad=site/'bad.json'
        for field in ('research','reviewed','web'):
            bad.write_text(json.dumps(dict(modified,inputs=dict(modified['inputs'],**{field:'0'*64}))))
            rejected(lambda: attach_questions(site,pending,bad,reference))
        modified['cards'][0]['spans'][0]['answer']+='!'
        bad.write_text(json.dumps(modified))
        rejected(lambda: attach_questions(site,pending,bad,reference))
    print('Ordinary and pending configurations, stable snapshot, private fields, preview, stale, altered and forged inputs passed')
