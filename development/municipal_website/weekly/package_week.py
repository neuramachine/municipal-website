"""Build an isolated Reader candidate on the verified public data, without installing it."""
import os
from pathlib import Path
import shutil
import subprocess
import sys
import tempfile

from prepare import SITE, baseline, check, read, save, week
import build_resident as build
from manage import web_sources, check_lookups, snapshot_id
from official_web import digest, encoded

# Preview the router with its directory and service providers from the same checkout.
OVERLAY = ['official_web.py','research_index.py','municipal_directory.py','municipal_services.py'] + ['deployment/macos/'+name+'.py' for name in
                                 ('build_resident','service','manage','preflight')]


def stage(work):
    config = read(work/'config.json')
    run = work/week()
    plan, collection = read(run/'plan.json'), read(run/'collection.json')
    base, old = baseline(config)
    check(plan['snapshot'] == old['snapshot'] and old['commit'] == plan['base'], 'Baseline changed')
    root = work/'state'/plan['city']
    key = collection['latest']
    check(key == read(root/'current.json')['active'], 'Review receipts changed')
    checkout = SITE.parents[1]
    commit = subprocess.check_output(['git','-C',checkout,'rev-parse','HEAD'],text=True).strip()
    releases = work/'candidate/releases'
    releases.mkdir(exist_ok=True,parents=True)
    with tempfile.TemporaryDirectory(dir=releases) as tmp:
        target = Path(tmp)/'candidate'
        # Clone approved files only. Leave all maps, layouts, account settings,
        # Reader assets and base data exactly as installed.
        site = target/'site'
        site.mkdir(parents=True)
        for name in old['files']:
            dst = site/name
            dst.parent.mkdir(parents=True, exist_ok=True)
            if not name.startswith('resident/web-copies/') and name != 'resident/official-web.json':
                shutil.copyfile(base/'site'/name,dst)
        resident = site/'resident'
        # Do not retain an empty directory left by a prior edition.
        if (resident/'web-copies').exists():
            (resident/'web-copies').rmdir()
        code = Path(tmp)/'committed'
        build.stage_code(checkout, code, commit, reader=True)
        for directory in (build.WEB,build.MACOS):
            for src in (code/directory).glob('*.py'):
                if src.name not in {'refresh_official.py','resident_server.py','map_objects.py'}:
                    shutil.copyfile(src,site/src.relative_to(code))
        edits = {}
        for name in OVERLAY:
            source = SITE/name
            destination = site/build.WEB/name
            if source.read_bytes()!=destination.read_bytes():
                edits[name] = build.sha(source)
                shutil.copyfile(source,destination)
        build.attach_official_web(root, resident, key)
        check_lookups(site,old['citations'],plan['city'])
        files = {str(p.relative_to(site)):build.sha(p) for p in sorted(site.rglob('*')) if p.is_file()}
        snapshot = snapshot_id(files)
        release = 'weekly-'+plan['week'].lower()+'-'+digest(encoded(files))[:10]
        data = dict(old,release=release,commit=commit,snapshot=snapshot,files=files,
                    resident_scope_approved=False,base_release=old['release'])
        if edits:
            data.update(preview_only=True,development_overlay=edits)
        web_sources(site,data)
        build.dump(target/'release.json',data)
        folder = releases/release
        if folder.exists():
            check(read(folder/'release.json')==data,'Existing candidate differs')
        else:
            target.rename(folder)
        save(run/'build.json',dict(package=str(folder),release=release,snapshot=snapshot,
             base=str(base),state=key,commit=commit,overlay=edits))
    print('Staged',folder)
    return folder


if __name__=='__main__':
    os.umask(0o077)
    stage(Path(sys.argv[1]).resolve())
