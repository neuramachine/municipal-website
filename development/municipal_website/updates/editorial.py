"""Bind reviewed decision content to an immutable private data edition."""
from pathlib import Path
import json

from inputs import SITE, WORK, PACKAGE, check, digest, read, sha
import resident_content as content
import decision_comparisons as comparisons
import manage

ROOT=SITE.parents[1]
AUTHOR=ROOT/content.EDITORIAL
VALIDATOR=manage.SUPPORT/'resident_content.py'
COMPARISON=manage.SUPPORT/'decision_comparisons.py'
COMPONENTS={content.FILE,str(COMPARISON),str(VALIDATOR)}
RECEIPT=WORK.parent/'reader-briefs-1223/verification.json'
# Only the exact reviewed migration may initialize the retained comparison edition.
MIGRATION='0646d44b9b8b1f44acc04ebd73616c519644ace73955edf1682e4bf782c0d07f'


def validators(root):
    return digest([sha(root/name) for name in (VALIDATOR,COMPARISON)])


def capture():
    book=read(AUTHOR)
    check(book['municipality']==content.CITY and book['format']==2
          and isinstance(book['decision_briefs'],dict),'Invalid resident authoring')
    cases=book['comparisons']
    check(all(isinstance(cases.get(k),dict) for k in comparisons.TYPES)
          and all(not s.get('warning') or cases['conflicts'].get(k) for k,s in cases['steps'].items()),
          'Comparison warnings require review')
    return dict(book=book,authoring=digest(book),validator=validators(ROOT))


def stage(site,inputs,citations):
    for name in (VALIDATOR,COMPARISON):
        target=site/name
        target.parent.mkdir(exist_ok=True,parents=True)
        target.write_bytes((ROOT/name).read_bytes())
    check(validators(site)==inputs['validator'],'Editorial dependency changed during build')
    prepared=content.prepare(inputs['book'],site/'resident',citations)
    (site/content.FILE).write_bytes(content.encoded(prepared))
    return dict(retained_manifest=sha(PACKAGE/'release.json'),authoring=inputs['authoring'],
                components=sorted(COMPONENTS))


def validate(folder,manifest):
    provenance=manifest.get('preview_origin')
    check(provenance and provenance['retained_manifest']==sha(PACKAGE/'release.json'),
          'Missing or stale private preview provenance')
    files=manifest['files']
    legacy=str(COMPARISON) not in files
    # Phase 3 packages are read-only. Check their original manifest, never load
    # their old module into a new candidate or consult the current authoring file.
    expected=({content.FILE,str(VALIDATOR),'development/municipal_reader/site/progress-timeline/change-cases.js'}
              if legacy else COMPONENTS)
    check(manifest['preview_only'] and manifest['resident_scope_approved'] is False
          and set(provenance['components'])==expected and expected<=files.keys()
          and all(sha(folder/'site'/k)==files[k] for k in expected),'Incomplete private content edition')
    prepared=json.loads(content.packaged(folder/'site',manifest))
    check(prepared['format']==(1 if legacy else 2),'Wrong content format for this package')
    return prepared


def pinned(db,table,base):
    db.execute(f'create table if not exists {table} (id text primary key, value text)')
    prior=db.execute(f'select id,value from {table}').fetchone()
    if prior:
        result=json.loads(prior[1])
        folder=Path(result['path'])
        check(prior[0]==base['identity'] and not folder.is_symlink()
              and sha(folder/'release.json')==result['manifest'],'Editorial baseline changed')
        manifest=read(folder/'release.json')
        validate(folder,manifest)
        check(manifest['preview_origin']['retained_manifest']==base['identity']
              and manifest['snapshot']==result['summary']['snapshot'],'Wrong editorial baseline')
        return result


def baseline(db,base,work):
    """Keep the pinned Phase 3 package intact and freeze its equivalent successor once."""
    import edition
    result=pinned(db,'comparison_baseline',base)
    if result:
        return result
    legacy=pinned(db,'editorial_baseline',base)
    folder=work/'comparison-baseline'
    evidence=read(RECEIPT)
    verified=evidence['editions']['verified_baseline']
    check(verified['snapshot']==base['manifest']['snapshot'] and all(
          base['manifest']['files']['resident/'+k]==v for k,v in verified['inputs'].items()),
          'Wrong legacy data for verified editorial baseline')
    # Pre-existing source review binds the reviewed brief wording and all its dependencies.
    inputs=capture()
    prepared=content.prepare(inputs['book'],PACKAGE/'site/resident',base['manifest']['citations'])
    cases=prepared['comparisons']
    check(inputs['authoring']==MIGRATION and [len(cases[k]) for k in
          ('groups','chains','steps','conflicts','related')]==[7,9,24,5,1]
          and len([s for s in cases['steps'].values() if s.get('warning')])==5,
          'Initial comparisons differ from the reviewed migration')
    if legacy:
        old=resource(legacy)[0]
        check(old['decision_briefs']==prepared['decision_briefs'] and
              old['comparisons']['warnings']==sorted(cases['conflicts']),'Changed Phase 3 content')
    check({k:v['revision'] for k,v in prepared['decision_briefs'].items()}==
          {k:v['brief_revision'] for k,v in evidence['records'].items() if v['result']=='pass'}
          and len(prepared['decision_briefs'])==len(evidence['records'])==len(inputs['book']['decision_briefs']),
          'Initial editorial baseline differs from the reviewed edition')
    if folder.exists():
        # Recovery after the atomic rename but before SQLite commit.
        manifest=read(folder/'release.json')
        check(validate(folder,manifest)==prepared and manifest['preview_origin']['retained_manifest']==base['identity']
              and not manifest['preview_admissions'],'Unverified baseline left after interruption')
        result=dict(path=str(folder),manifest=sha(folder/'release.json'),titles=[],
                    summary=edition.compare_candidate(base,folder,{},[],{}))
    else:
        result=edition.build(base,{},folder,{},editorial_inputs=inputs)
    with db:
        db.execute('insert into comparison_baseline values(?,?)',(base['identity'],json.dumps(result)))
    return result


def differences(before,after,book):
    old=before['decision_briefs']
    new=after['decision_briefs']
    authored=book['decision_briefs']
    changes=[]
    for key in sorted(old.keys()|new.keys()|authored.keys()):
        a,b=old.get(key),new.get(key)
        if key in authored and not b:
            kind='withheld'
            reason=('Comparison warning' if key in book['comparisons']['conflicts'] else
                    'Decision, qualifications, review, source or physical page no longer validates')
        elif not b:
            kind,reason='withdrawn','Removed from editorial authoring'
        elif not a:
            kind,reason='new','New validated decision brief'
        elif any(a[k]!=b[k] for k in ('title','what','who','why','doc','page','sha256')):
            kind,reason='modified','Reviewed wording or source reference changed'
        else:
            continue
        changes.append(dict(id=key,type='Decision brief',kind=kind,before=a,after=b,reason=reason,
                            validation='verified' if b else 'withheld' if kind=='withheld' else 'withdrawn'))
    return changes


def resource(result):
    folder=Path(result['path'])
    manifest=read(folder/'release.json')
    return validate(folder,manifest), manifest['preview_origin']['authoring']


def affected(book,family,key):
    chains=book.get('chains',{})
    groups=book.get('groups',{})
    ids=set()
    if family in ('steps','conflicts'):
        ids.add(key)
    if family in ('chains','related'):
        ids.update(book.get(family,{}).get(key,{}).get('members',[]))
    selected={key} if family=='chains' else set()
    if family=='groups':
        selected.update(groups.get(key,{}).get('chains',[]))
        for chain in selected:
            ids.update(chains.get(chain,{}).get('members',[]))
    selected.update(k for k,v in chains.items() if ids.intersection(v['members']))
    tables={k for k,v in groups.items() if selected.intersection(v['chains'])
            or (family=='related' and v.get('related')==key)}
    return ids,selected,tables


def comparison_differences(before,after,book):
    old,new,authored=(item.get('comparisons',{}) for item in (before,after,book))
    a,b,wanted=map(comparisons.visible,(old,new,authored))
    changes=[]
    names={v:k for k,v in comparisons.TYPES.items()}
    for obj in sorted(a.keys()|b.keys()|wanted.keys()):
        name,key=obj.split(':',1)
        family=names[name]
        left,right=a.get(obj),b.get(obj)
        if not right and obj in wanted:
            kind,reason='withheld','Decision, evidence, review or membership no longer validates'
        elif left==right:
            continue
        elif not right:
            kind,reason='withdrawn','Removed from editorial authoring'
        elif not left:
            kind,reason='new','New validated content'
        else:
            fields=sorted(k for k in left.keys()|right.keys() if left.get(k)!=right.get(k))
            kind,reason='modified','Changed '+', '.join(fields)
        ids,chains,tables=[sorted(set.union(*values)) for values in zip(
            *(affected(c,family,key) for c in (old,new,authored)))]
        def sources(c):
            links=[]
            for identity in ids:
                step=c.get('steps',{}).get(identity)
                if step:
                    links.append([step['label'],step['sha'],step['page']])
                    if step.get('warning'):
                        links.append(['Register',c['conflicts'][identity]])
            return links
        changes.append(dict(id=key,type=name.replace('_',' ').capitalize(),kind=kind,reason=reason,
                            before=left,after=right,decisions=ids,chains=chains,groups=tables,
                            originals=dict(retained=sources(old),candidate=sources(new))))
    def counts(c):
        return {family:sum(k.startswith(name+':') for k in c) for family,name in comparisons.TYPES.items()}
    return dict(before=counts(a),after=counts(b),changes=changes)
