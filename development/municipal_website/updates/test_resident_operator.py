"""Exercise owner controls and scope checks without dispatch or editing the live state."""
from unittest import TestCase
from unittest.mock import patch

import content_control as control
from inputs import CODE,digest
import resident_actions as operator
import resident_dispatch as dispatch
import resident_intake as intake
import resident_preview as preview
import resident_revision as rev
import resident_state as state
import test_resident_revision as fixtures


class Operator(TestCase):
    def setUp(self):
        self.f=fixtures.Revisions()
        self.f.setUp()
        self.addCleanup(self.f.doCleanups)
        f=self.f
        self.home=f.home
        self.key=intake.save(f.home,'editions',f.base)
        intake.put(f.home,'current.json',dict(edition=self.key))
        case,_,_=intake.record(f.home,self.key,f.base,f.observed,{})
        f.brief['case']=case
        self.case=case
        self.mode='resident-test'
        self.enterContext(patch.dict(control.resident,{self.mode:(f.home,32458)}))
        self.enterContext(patch.object(intake,'observe',return_value=(f.observed,4,f.reader)))
        self.enterContext(patch.object(intake.updates,'publisher_hint',return_value='test'))
        self.enterContext(patch.object(preview.story_inbox,'baseline',return_value=(f.parent,f.site,{})))
        self.enterContext(patch.object(rev,'inspect',return_value=(dict(parent=str(f.reader),
            edition=self.key),f.base,f.observed,f.f.desk,f.doc,f.site)))
        self.enterContext(patch.object(dispatch,'selection'))

    def req(self,action,owner=True,**extra):
        return operator.act(self.mode,{'action':action,'case':self.case,'edition':self.key,**extra},owner)

    def test_model_hint_and_read_only_inspection_boundaries(self):
        state_before=operator.summary(self.home,self.case,True)
        self.assertEqual((state_before['model'],state_before['effort']),('gpt-6.3-astra','medium'))
        mode='resident-local-review-a-before'
        with patch.object(preview.jobs,'latest',return_value=(None,self.f.reader)), \
             patch.object(preview,'WORK',self.home.parent):
            with self.assertRaisesRegex(ValueError,'separate private simulation'):
                preview.open_pair(self.home,self.f.reader,self.f.parent,mode)
            self.req('open')
            with patch.dict(control.resident,{},clear=True):
                with self.assertRaisesRegex(ValueError,'completed private comparison'):
                    preview.open_pair(self.home,self.f.reader,self.f.parent,mode)
            with self.assertRaisesRegex(ValueError,'Unknown content scope'):
                control.invoke('review-a','write',{'action':'process'})

    def test_actions_require_current_owner_scope(self):
        for action in ('scan','open','process','rollback','approve'):
            with self.assertRaisesRegex(ValueError,'launcher'):
                self.req(action,False)
            with self.assertRaisesRegex(ValueError,'Outdated'):
                self.req(action,edition='0'*64)
            with self.assertRaisesRegex(ValueError,'launcher'):
                self.req(action,account='some other login')
        with self.assertRaisesRegex(ValueError,'Unknown'):
            self.req('publish')
        self.assertFalse(dispatch.folder(self.home,self.case).exists())

    def test_preview_compare_rollback_and_no_repeat(self):
        current=self.req('open')
        self.assertEqual(set(current['views']),{'before'})
        with patch.object(dispatch,'process') as run:
            both=self.req('process')
            self.assertEqual(current['views']['before'],both['views']['before'])
            self.assertEqual(both['views']['after']['questions'],1)
            with self.assertRaisesRegex(ValueError,'already'):
                self.req('process')
            run.assert_called_once_with(self.home,self.case)
        q=rev.proposal(self.home,self.case)
        dest=dispatch.folder(self.home,self.case)/'review'
        dest.mkdir(parents=True,mode=0o700)
        intake.put(dest,'replay.json',self.f.doc)
        private=operator.comparison(self.home,q,True)
        self.assertEqual(private['cards'][0]['answer'],self.f.row['answer'])
        self.assertEqual(private['cards'][0]['pages'][0]['sha'],self.f.h)
        self.assertNotIn('cards',operator.comparison(self.home,q,False))
        prior=dict(events={'a':dict(issue=private['cards'][0]['project'],heading='Selection recorded',
                    display_date='2021',date_role='Vote',source_title='Minute',body='unrelated text'),
                    'b':dict(issue='other',heading='Different tender')})
        with patch.object(dispatch.story_inbox,'baseline',return_value=(self.f.parent,prior,{})):
            checked=operator.comparison(self.home,q,True,parent=self.f.reader)
            self.assertEqual(checked['cards'][0]['history'],['2021 · Vote · Selection recorded · Minute'])
        with patch.object(dispatch.story_inbox,'baseline',return_value=('changed',prior,{})):
            with self.assertRaisesRegex(ValueError,'Different project'):
                operator.comparison(self.home,q,True,parent=self.f.reader)
        self.req('approve')
        self.assertEqual(state.pointer(self.home),q['target'])
        with self.assertRaisesRegex(ValueError,'Outdated'):
            self.req('approve')
        self.req('rollback',edition=q['target'])
        self.assertEqual(state.pointer(self.home),self.key)
        self.assertEqual(self.req('open'),both)

    def test_public_section_links_survive_private_evidence_redaction(self):
        import json
        with patch.object(dispatch,'process'):
            self.req('process')
        with (patch.object(preview.jobs,'latest',return_value=(4,self.f.reader)),
              patch.object(dispatch,'reviewed',return_value=(self.f.f.desk,self.f.doc)),
              patch.object(preview,'watched',return_value=lambda:None)):
            packet,allowed=preview.open_pair(self.home,self.f.reader,self.f.parent,'resident-local-resident-test-after')
        self.assertTrue(allowed())
        site=json.loads(packet['timeline'])
        q=site['resident_questions']['projects'][0]['questions'][0]
        latest=q['versions'][-1]
        self.assertNotIn('knowledge',latest)
        self.assertTrue(all(not set(p)&{'image','grant','source_review'} for p in latest['proof']))
        self.assertEqual({g['id'] for g in packet['sections']},set(self.f.row['views']))
        for group in packet['sections']:
            self.assertEqual(group['items'],[dict(question=q['id'],revision=latest['revision'])])

    def test_failed_sample_withholds_whole_answer_and_cannot_be_approved(self):
        with patch.object(dispatch,'process'):
            self.req('process')
        original=rev.proposal(self.home,self.case)
        review=self.f.doc['deliveries'][0]['topics'][0]['review']
        basis=dict(proposal=digest(original),evidence=digest('independent assessment'))
        with self.assertRaisesRegex(ValueError,'review scope'):
            rev.propose(self.home,self.case,screen=dict(basis,exclude={'wrong':'incorrect source'}))
        with self.assertRaisesRegex(ValueError,'review scope'):
            rev.propose(self.home,self.case,screen=dict(basis,proposal='other',exclude={review:'issue'}))
        reject=dict(basis,exclude={review:'Scope not established.'})
        filtered=rev.propose(self.home,self.case,screen=reject)
        self.assertEqual(rev.propose(self.home,self.case),original)
        self.assertEqual(rev.proposal(self.home,self.case),filtered)
        self.assertEqual(filtered['before'],original['before'])
        self.assertEqual(len(filtered['held']),1)
        self.assertEqual(filtered['held'][0]['review'],review)
        self.assertFalse(filtered['changed'] or filtered['after']['questions'] or filtered['after']['rows'])
        self.assertTrue(operator.comparison(self.home,filtered,False)['screened'])
        self.assertEqual(self.req('open')['views']['after'],filtered['after'])
        with self.assertRaisesRegex(ValueError,'inspection only'):
            self.req('approve')
        self.assertEqual(state.pointer(self.home),self.key)
        hold=rev.screen_path(self.home,self.case)
        hold.unlink()
        with self.assertRaisesRegex(ValueError,'Missing independent review'):
            self.req('approve')
        intake.put(hold.parent,hold.name,dict(filtered,screen=dict(reject,exclude={})),replace=True)
        with self.assertRaisesRegex(ValueError,'review binding'):
            rev.proposal(self.home,self.case)

    def test_after_withdrawal_no_preview_or_approval(self):
        with patch.object(dispatch,'process'):
            self.req('process')
        changed=dict(self.f.observed,denied={self.f.h:'grant removed'})
        with patch.object(intake,'observe',return_value=(changed,4,self.f.reader)):
            self.assertIn('stale',operator.status(self.home,self.mode,False))
            with self.assertRaisesRegex(ValueError,'changed'):
                self.req('open')
            with self.assertRaisesRegex(ValueError,'changed'):
                self.req('approve')
        self.assertEqual(state.pointer(self.home),self.key)

    def test_held_pages_use_the_sealed_originals_and_never_the_raw_text(self):
        issue=dict(group='delivery1.read.1',gap=dict(hold='Incomplete binding',
              data=dict(pages=['I2','I1','I2','unbound'],original='private',sha='ignored')))
        checked=dict(refs={'I1':dict(sha=self.f.h,physical=5),'I2':dict(sha=self.f.h,physical=2)})
        review=dict(job='reviewed',fields={'delivery1.read.1.checked':digest(checked)})
        self.assertEqual(operator.gap_pages(self.home,review,{'gap':'No date'}),[])
        with patch.object(dispatch.story_review,'database'),patch.object(
                dispatch.story_review,'stored',return_value=checked):
            self.assertEqual(operator.gap_pages(self.home,review,issue),
                [dict(sha=self.f.h,page=p,title='test') for p in (2,5)])
            checked['refs']['I1']['physical']=6
            with self.assertRaisesRegex(ValueError,'Changed reading'):
                operator.gap_pages(self.home,review,issue)

    def test_poll_that_straddles_completion_keeps_the_next_refresh(self):
        def finishes(*args):
            control.operation.pop(self.mode,None)
            return False
        def view(*args):
            return dict(views=dict(after=dict(view='target')))
        with patch.dict(control.operation,{self.mode:'open'}),patch.object(control,'invoke',side_effect=view):
            with patch.object(control,'ready',side_effect=finishes):
                intermediate=control.status(self.mode,True)
            self.assertTrue(intermediate['busy'])
            self.assertEqual(intermediate['operation'],'open')
            with patch.object(control,'ready',return_value=True):
                final=control.status(self.mode,True)
            self.assertFalse(final['busy'])
            self.assertIn('after',final['previews'])

    def test_owner_sees_the_specific_reading_gap(self):
        delivery=self.f.doc['deliveries'][0]
        delivery['holds']=[dict(group='delivery1.read.1',gap='The publication date is unclear.'),
                           dict(gap=dict(hold='Unbound passage',data='private raw answer')),
                           dict(gaps=['Insufficient context','Missing continuation'])]
        with patch.object(dispatch,'process'):
            self.req('process')
        proposal=rev.proposal(self.home,self.case)
        dest=dispatch.folder(self.home,self.case)/'review'
        dest.mkdir(parents=True,mode=0o700)
        intake.put(dest,'replay.json',self.f.doc)
        private=operator.comparison(self.home,proposal,True)
        self.assertEqual([x['reason'] for x in private['holds']],
                         ['The publication date is unclear.','Unbound passage',
                          'Insufficient context','Missing continuation'])
        self.assertNotIn('private raw answer',str(private))
        self.assertNotIn('holds',operator.comparison(self.home,proposal,False))
        self.assertEqual(list(operator.evidence_holds(dict(gaps=[[],[]]))),
                         [dict(reason='Unresolved evidence')])

    def test_only_preselected_registered_identity(self):
        home=self.home
        choice=dict(profile=digest('current'),standing=digest('policy'),city=CODE,workflow='resident',publication=False)
        with patch.object(dispatch.story_approval,'HOME',home),patch.object(dispatch,'bank',return_value={'registration':digest('pinned')}),patch.object(dispatch,'account_choice',return_value=choice),patch.object(dispatch.permit,'OWNER',home):
            self.assertEqual(dispatch.selected_profile(),digest('pinned'))
            intake.put(home,'profile.json',dict(name='registered'))
            intake.put(home,'resident-choice.json',choice)
            self.assertEqual(dispatch.selected_profile(),choice['profile'])
            intake.put(home,'resident-choice.json',dict(choice,profile='changed'),replace=True)
            with self.assertRaisesRegex(ValueError,'account'):
                dispatch.selected_profile()
