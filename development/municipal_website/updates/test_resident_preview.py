"""Mechanical resident preview checks using small local examples only."""
from concurrent.futures import ThreadPoolExecutor
from copy import deepcopy
from pathlib import Path
from threading import Event
from unittest import TestCase
from unittest.mock import patch

from inputs import digest
import content_export as export
import resident_questions as guide
from story_inbox import changes


def observation(rows):
    return dict(rows=rows, parent='parent', version=digest(['parent', rows]))


def question(name, actions):
    history = []
    for i, (notice, event) in enumerate(actions):
        source = 'a' if i == 0 else 'b'
        version = dict(notice=notice, development=event, message=event,
                       proof=[dict(sha=source, doc='copy', page=1, note='scope')],
                       previous=history[-1]['revision'] if history else None,
                       answer='limited result', missing='unknown', why='rationale', action='next',
                       lead='original', when='event date', review='ai', scope='partial',
                       result='confirmed', resolution=None, coverage='pages seen', decisions=[])
        history.append(dict(version,revision=digest([name,version])))
    return dict(id=name, title='question', versions=history)


def project(*questions):
    return dict(id='subject', label='subject', questions=list(questions))


class QuestionUpdates(TestCase):
    def test_concurrent_requests_each_recheck_access(self):
        parent = Path('private-parent')
        first, waiting, release, withdrawn = (Event() for _ in range(4))
        def check_access():
            if not first.is_set():
                first.set()
                self.assertTrue(release.wait(5))
                return
            if withdrawn.is_set():
                raise ValueError('Access withdrawn')
        with (patch.object(guide.jobs,'latest',return_value=(None,parent)),
              patch.object(guide,'sha',return_value='release'),
              patch.object(guide,'assemble',return_value=({},'edition',check_access))):
            _, allowed = guide.open_pair(parent,parent,'release','resident-questions')
        def next_request():
            waiting.set()
            return allowed()
        with ThreadPoolExecutor(max_workers=2) as pool, patch('sys.stderr'):
            a = pool.submit(allowed)
            self.assertTrue(first.wait(5))
            b = pool.submit(next_request)
            self.assertTrue(waiting.wait(5))
            withdrawn.set()
            release.set()
            self.assertTrue(a.result())
            self.assertFalse(b.result())

    def test_repeat_correction_and_silent_sibling(self):
        entry = ('baseline','start')
        news = ('inform','shared')
        first = question('first', [entry,news,news,('correct','shared')])
        other = question('second', [entry,news,('silent','extra'),('hold','unresolved')])
        untouched = question('third', [entry,('silent','shared')])
        notices = guide.announcements([project(first, other, untouched)])
        self.assertEqual([n['questions'] for n in notices], [['first','second'],['first']])
        self.assertNotEqual(notices[0]['id'], notices[1]['id'])
        self.assertEqual([n['step'] for n in notices], [2,4])
        self.assertEqual(guide.announcements([project(first,other,untouched)]), notices)

    def test_independent_judgment_is_required(self):
        a = dict(notice='inform', reason='consider')
        b = dict(label='partial', notice='hold', reason='uncertain link', evidence=['P1'])
        with self.assertRaises(ValueError):
            guide.decision(a, b)
        self.assertEqual(guide.decision(a,b,b),'hold')
        self.assertEqual(guide.decision(a,dict(b,notice='inform')),'inform')
        for edit in (dict(label='validation_incomplete'),dict(reason=''),dict(evidence=[])):
            with self.assertRaises(ValueError):
                guide.decision(a,dict(b,**edit),b)

    def test_missing_support_or_replacement_during_hold(self):
        body = dict.fromkeys(['answer','effect','missing','lead','inquiry','action','heading','why','when'], 'text')
        body.update(notice='hold', result='corrected', references={'P1':'look'}, delta='new')
        a = dict(notice='inform', reason='proposal')
        b = dict(notice='hold', reason='not supported', label='partial', evidence=['P1'])
        args = [body,a,b,b,dict(P1=dict(sha='h',page=5)),dict(answer='prior',revision='r'),'step',{'h':'source'}]
        with self.assertRaises(ValueError):
            guide.reviewed_version(*args)
        body['answer']='prior'
        self.assertEqual(guide.reviewed_version(*args)['previous'], 'r')
        body['references']={'P2':'extra'}
        with self.assertRaises(ValueError):
            guide.reviewed_version(*args)

    def test_mixed_media_and_restricted_inputs(self):
        sha, html = 'a'*64, 'b'*64
        p=dict(doc='d'+sha[:7],page=2,image='i',period='new')
        refs=dict(P1=dict(sha=sha,physical=2,image='i',grant='g'))
        packet=dict(originals=dict(P1=p),sections={'W'+html[:7]:dict(version=html,sections={'4':'text'})})
        sections={(html,4):dict(sectionText='text',sha=html,section=4)}
        copies={h:'doc-'+h[:20] for h in [sha,html]}
        args = [packet,dict(pages=refs,original=sha),copies,sections]
        result=guide.evidence_handles(*args,set())
        self.assertEqual(result['P1']['page'],2)
        self.assertNotIn('page',result['W'+html[:7]+':4'])
        for h in (sha,html):
            with self.assertRaises(ValueError):
                guide.evidence_handles(*args,{h})
        p['image']='different'
        with self.assertRaises(ValueError):
            guide.evidence_handles(*args,set())
        p['image']='i'
        sections[html,4]['sectionText']='tampered'
        with self.assertRaises(ValueError):
            guide.evidence_handles(*args,set())

    def test_same_bytes_record_change_and_no_historical_retrieval(self):
        a = question('one',[('baseline','old'),('inform','new')])
        b = question('two',[('baseline','old')])
        data=dict(projects=[project(a,b)])
        rows=guide.inventory_rows(data)
        self.assertEqual([k for k,x in rows.items() if 'metadata' in x['payload']],['question:one','question:two'])
        self.assertTrue(all(not x['uses']['publication'] and not x['uses']['external_model'] for x in rows.values()))
        self.assertFalse(rows['question:one']['uses']['evidence'])
        self.assertEqual(guide.affected(rows, {'unrelated'}), [])
        base=observation({'b':dict(classification='old',owner='authority',reader=True,file='unchanged')})
        now=deepcopy(base['rows'])
        now['b']['classification']='revised'
        delta=changes(base,observation(now))
        self.assertEqual(delta['b']['kind'],'reclassified')
        self.assertEqual(guide.affected(rows,delta),['one'])
        self.assertEqual(guide.affected(rows,changes(base,base)),[])
        self.assertEqual(guide.affected(rows,changes(base,observation({}))),['one'])
        self.assertEqual(guide.affected(rows,{'a'}), ['one','two'])
        revs=export.revisions(rows)
        self.assertTrue(all(r[0]=='unchanged' and not r[3] for r in export.compare(revs,revs,set()).values()))
        a['versions'][1]['previous']='detached'
        with self.assertRaises(ValueError):
            guide.inventory_rows(data)
