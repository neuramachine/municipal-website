"""Private resident simulation completion. Write only hashes. Project on read with live grants."""
from copy import deepcopy
from pathlib import Path

from inputs import CODE, WORK, check, digest, read, sha, stamp
import research_evidence as ev
import research_evidence_v2 as v2
import resident_dispatch as dispatch
import resident_intake as intake
import resident_revision as revision
import resident_state as state
from municipal_research import permit

FORMAT = 'resident-evidence/automatic-1'
ROOTS = v2.ROOTS


def check_member(home, binding, tip, pointer, observation, track):
    """Accept exactly the pending proposal or its private inclusion and their studied ancestors."""
    track(home/'editions'/(tip['target']+'.json'))
    target = intake.load(home, 'editions', tip['target'])
    last = target['research'][-1]
    pending = (pointer['edition'] == target['prior'] and observation['case'] == last['case']
               and not (pointer.get('rollback') and pointer.get('case') == last['case']))
    check(str(home) == binding['base'] == tip['home'] and target['mode']=='simulation'
          and target['code']==CODE and not target['publication']
          and (pending or pointer['edition']==tip['target'])
          and any((s['case'],s['review'])==(binding['case'],binding['review']) for s in target['research']),
          'Superseded or unrelated resident research')
    return target['archive']['parent']


def _study(home, case, *, reopen=False):
    proposal = revision.proposal(home, case)
    job = dispatch.folder(home, case)
    check('screen' not in proposal and
          read(permit.private(job/'case/desk.json'))['resident_updates'].get('evidence_version')=='private-v1'
          and read(permit.private(job/'intake.json'))['mode']=='simulation', 'Expected private simulation')
    # Reopening verifies the exact already-replayed result against the trusted pin below.
    def closed(_):
        return read(permit.private(job/'review/replay.json'))
    return ev.study(job, home, home/'views'/proposal['after']['view'],
                    audit=closed if reopen else ev.story_worker_copy.audit_closed, managed=True)


def complete(home, case):
    """Called after proposal materialization, including zero authored answers. No index promotion."""
    check(home.resolve()==home and home.is_relative_to(WORK),'Expected private resident workspace')
    proposal = revision.proposal(home,case)
    study = _study(home, case)
    root = state.private_folder(home/'evidence')
    with state.lock(home), state.lock(root):
        prior, base = intake.current(home)
        check(base['mode']=='simulation' and proposal['base']==prior and
              read(permit.private(home/'observed.json'))['case']==case and
              proposal==revision.proposal(home,case),'Resident proposal changed during staging')
        path = root/'accepted-inputs'/(prior+'.json')
        earlier = []
        if path.exists():
            data = intake.load(root,'versions',read(permit.private(path))['pin'])
            check(data['target']==prior and data['home']==str(home),'Different predecessor')
            earlier = data['studies']
        item = dict(case=case,verified=study['verified'])
        data = dict(format=FORMAT,home=str(home),target=proposal['target'],code=CODE,
                    publication=False,studies=earlier+[item])
        pin = intake.save(root,'versions',data)
        intake.put(state.private_folder(root/'accepted-inputs'),proposal['target']+'.json',dict(pin=pin))
        head = root/'evidence-head.json'
        if not head.exists() or read(permit.private(head))!=dict(pin=pin):
            intake.put(root,head.name,dict(pin=pin),replace=True)
        return pin


def active(studies, versions, replaced, *, reader=None):
    """Remove superseded source interpretations, retaining independent reviewed meaning."""
    result = deepcopy(studies)
    newer = set()
    for study in reversed(result):
        for g in study['groups']:
            g['checked'] = {k:p for k,p in g['checked'].items()
                            if not any(page['sha'] in newer for page in p['pages'])}
            g['answers'] = {k:a for k,a in g['answers'].items()
                            if (reader is None or study['binding']['parent']==reader)
                            and versions.get(a['question_id'])==(k,a['version'])
                            and set(a['passages'])<=g['checked'].keys()}
            for rec in g['assertions'].values():
                f = rec['finding']
                anchors = f['anchors']
                scope = rec.get('semantics',{}).get('scope')
                if rec.get('standalone') and scope=='independent':
                    f['anchors'] = [a for a in anchors if v2.positions([a],g['answers'])]
                elif (scope!='within reviewed answer' or rec.get('standalone') is not False
                      or len({a['review'] for a in anchors})!=1 or not v2.positions(anchors,g['answers'])):
                    f['direct'] = []
                if (any(gap['state']=='restricted' for gap in f['gaps']) or
                        (f['requires'] and not f['relation'].strip())):
                    f['direct'] = []
        newer.update(replaced[study['binding']['case']])
    return result


def amend(row, attrs, deps):
    return ev.inventory.entry(row['kind'], row['id'], row['origin'], dict(row['payload'],**attrs),
                              row['uses'],deps)[1]


def project(studies, levels, *, lookup=False):
    # An optional span can disappear because of another source in the article.
    # Preserve the independently supported record without indexing the article.
    studies=deepcopy(studies)
    for study in studies:
        for g in study['groups']:
            available={key for key,p in g['checked'].items() if p['pages'] and
                all(levels.get(digest(page),0)>=(1 if lookup else 2) and
                    page['sha'] not in study['unassigned'] for page in p['pages'])}
            for rec in g['assertions'].values():
                if rec.get('standalone') and rec.get('semantics',{}).get('scope')=='independent':
                    f=rec['finding']
                    f['anchors']=[a for a in f['anchors'] if
                        a['review'] in g['answers'] and set(g['answers'][a['review']]['passages'])<=available]
    rows, report = v2.project(studies, levels, lookup=lookup)
    for s in studies:
        for g in s['groups']:
            def ident(k):
                return 'assertion:'+digest([s['binding']['case'],g['number'],k])
            for k,rec in g['assertions'].items():
                key=ident(k)
                if key not in rows:
                    continue
                f=rec['finding']
                links=sorted({ident(x) for x in f.get('related',[]) if x!=k and ident(x) in rows
                              and x not in f['requires'] and f['relation'].strip()})
                if links:
                    rows[key]=amend(rows[key],dict(related=links),rows[key]['dependencies'])
    return rows, report


class View(v2.View):
    """The pin is a closed producer receipt, never a grant. Open one permission mode per view."""
    def __init__(self,root,pin,history,*,lookup=False):
        home=root.parent
        check(root==home/'evidence' and root.is_relative_to(WORK) and root.resolve()==root,
              'Expected private evidence handoff')
        head=permit.private(root/'evidence-head.json')
        first=stamp(head)
        check(read(head)==dict(pin=pin),'Superseded evidence version')
        tip=intake.load(root,'versions',pin)
        path=permit.private(root/'versions'/(pin+'.json'))
        initial=stamp(path)
        check(sha(path)==pin and tip['format']==FORMAT and tip['home']==str(home)
              and tip['code']==CODE and not tip['publication'],'Different evidence version')
        studies=[]
        for item in tip['studies']:
            s=_study(home,item['case'],reopen=True)
            check(s['verified']==item['verified'],'Changed study after closed-job replay')
            studies.append(s)
        last=revision.proposal(home,tip['studies'][-1]['case'])
        check(last['target']==tip['target'],'Different resident target')
        packet=last['after']['view']
        data=state.verify_packet(home/'views'/packet,packet)['body']['data']
        versions={q['id']:(v['review'],v['revision']) for q in intake.follow.all_questions(data).values()
                  for v in q['versions'][-1:]}
        target=intake.load(home,'editions',tip['target'])
        replaced={r['case']:r['documents'] for r in target['research']}
        current=active(studies,versions,replaced,reader=target['archive']['parent'])
        levels, watch=ev.access(current,history,resident_tip=tip)
        def guard():
            watch()
            check(not head.is_symlink() and stamp(head)==first and not path.is_symlink()
                  and stamp(path)==initial,'Reopen changed private handoff')
        self.guard=guard
        self.mode='lookup' if lookup else 'local'
        self._history=history
        self._rows,_=project(current,levels,lookup=lookup)
        guard()
