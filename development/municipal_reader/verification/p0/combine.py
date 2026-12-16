"""Build two disposable test packages from pinned Git trees and retained editions."""
import argparse
from pathlib import Path
import subprocess
import sys
from tempfile import TemporaryDirectory
from run_p0 import regression, require, save, load, digest

REPO=regression.REPO


def git(*args):
    return subprocess.check_output(['git','-C',REPO,*args]).decode().strip()


def combine(args):
    base=git('merge-base',args.development,args.deployment)
    def delta(rev):
        require(git('rev-parse',rev)==rev,'Use full revision pins')
        return set(git('diff','--name-only',base,rev).splitlines())
    deploy=delta(args.deployment)
    require(not delta(args.development)&deploy,'Resolve overlapping runtime edits independently')
    sys.path.insert(0,str(regression.WEB/'deployment/macos'))
    from build_resident import stage_code,snapshot_id
    summary={}
    with TemporaryDirectory() as tmp:
        source=Path(tmp)
        stage_code(REPO,source,args.deployment,reader=True)
        for label,folder,pin,rev in [('previous',args.previous,args.previous_sha256,args.deployment),
                                     ('candidate',args.candidate,args.sha256,args.development)]:
            require(digest(folder/'release.json')==pin,'Wrong retained edition')
            target=args.output/label
            require(not target.exists(),'Output already present')
            regression.copy_private(folder,target)
            m=load(target/'release.json')
            site=target/'site'
            def hashes():
                return {str(p.relative_to(site)):digest(p) for p in sorted(site.rglob('*')) if p.is_file()}
            require(m['files']==hashes(),'Input inventory mismatch')
            stage_code(REPO,site,rev,reader=True)
            for name in sorted(deploy):
                if (source/name).is_file():
                    (site/name).write_bytes((source/name).read_bytes())
            files=hashes()
            require(snapshot_id(files)==m['snapshot'],'Data changed')
            overlay={k:v for k,v in files.items() if m['files'].get(k)!=v}
            require(not any(k.startswith('resident/') for k in overlay),'Resident overlay prohibited')
            if args.distinct_transport and label=='previous':
                # A byte-distinguishable rollback fixture, without modifying a
                # retained edition, changing a label or hiding a readiness failure.
                for name in ('resident/publishers.json',):
                    with (site/name).open('ab') as out:
                        out.write(b' \n')
                    require(load(site/name)==load(folder/'site'/name),'Changed data')
                    files[name]=digest(site/name)
                m.update(snapshot=snapshot_id(files),qa_transport_fixture=True)
            m.update(files=files,commit=rev,interfaces=dict(reader=rev,original=rev),release=label,
                     preview_only=True,resident_scope_approved=False,development_overlay=overlay,
                     deployment_revision=args.deployment,source_manifest=pin)
            save(target/'release.json',m)
            summary[label]=dict(revision=rev,deployment=args.deployment,source=str(folder),source_manifest=pin,
                                manifest=digest(target/'release.json'),snapshot=m['snapshot'],count=len(files),
                                overlay=overlay,preview_only=True)
            print(label,summary[label]['manifest'],m['snapshot'],len(files),len(overlay))
    save(args.output/'packages.json',summary)


if __name__=='__main__':
    parser=argparse.ArgumentParser(description=__doc__)
    for key in ('development','deployment','candidate','previous','output','sha256','previous-sha256'):
        parser.add_argument('--'+key,required=True,type=Path if key in ('candidate','previous','output') else str)
    parser.add_argument('--distinct-transport',action='store_true')
    combine(parser.parse_args())
