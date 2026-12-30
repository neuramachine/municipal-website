"""Synthetic originals and test doubles. No historical answers or paid transport."""
from contextlib import closing
from copy import deepcopy
import sqlite3
from unittest import TestCase

import ledger as L
from . import approval as A, contract as C, investigation as I, passage_proof as P, store as S, workflow as W
from . import test_document as D, test_investigation as B, test_passage_proof as T, test_precision as F


def current(p):
    # These fixtures have the investigation-5 wire fields and terminal proof rules.
    return dict(p,investigation_policy=C.X.FEEDBACK)


def source(text):
    p=current(F.packet())
    p['excerpts']['1']=p['spans']['p1.001']=text
    p['text_recovery']['original']=C.digest(p['excerpts'])
    return P.plan(p)


class Citations(TestCase):
    def setUp(self):
        self.line='16 May 2025, Council Hall.'
        self.header='Minutes of the council meeting held on'
        self.attendance='Members: Smith, Brown'
        self.text='\n'.join((self.header,self.line,self.attendance))
        self.p=source(self.text)
        self.c=dict(source='p1.001',quote=self.line,field='date',value='meeting:2025-05-16')

    def test_quotation_and_qualifier_have_exact_original_dependencies(self):
        p=self.p
        loc={}
        claims={'date':self.c}
        self.assertEqual(P.citation_parts(p,claims,locations=loc),{'p1.001':['t1','t2']})
        hit,=loc['p1.001']
        self.assertEqual(self.text[hit['start']:hit['end']],self.line)
        ok=dict(accepted=dict(t1=self.header+'\n',t2=self.line+'\n',t3='Members Smith, Brown'))
        self.assertFalse(P.unverified(p,claims,ok))
        for key,value in [('t1','Proposed meeting on\n'),('t2',self.line.replace('16','15')+'\n')]:
            self.assertEqual(P.unverified(p,claims,dict(accepted=dict(ok['accepted'],**{key:value}))),['p1.001'])
        c=dict(self.c,corroboration=dict(self.c,quote=self.attendance))
        self.assertEqual(P.unverified(p,{'date':c},ok),['p1.001'])

    def test_correction_in_same_part_or_ambiguous_owner(self):
        p=source(self.text+'\n'+'tail\n'*8)
        self.assertEqual(P.citation_parts(p,{'date':self.c})['p1.001'],['t1'])
        original=P.original(p,'t1')
        def check(value):
            return P.unverified(p,{'date':self.c},dict(accepted={'t1':value}))
        self.assertFalse(check(original.replace('Members:', 'Members')))
        self.assertTrue(check(original.replace('Hall.', 'Hall,')))
        self.assertTrue(check(original.replace(self.header,'Proposed meeting on')))
        self.assertTrue(check(original.replace(self.attendance,self.line)))
        for text in (self.text+'\n'+self.text,self.text+'\n'+self.line):
            p=source(text)
            self.assertFalse(P.citation_parts(p,{'date':self.c})['p1.001'])

    def test_normalized_whitespace_keeps_offsets_and_other_occurrences_cannot_rescue(self):
        p=source(self.text.replace('16 May','16   May'))
        p['spans']['p1.001']=self.text
        loc={}
        P.citation_parts(p,{'date':self.c},locations=loc)
        hit,=loc['p1.001']
        self.assertEqual(p['excerpts']['1'][hit['start']:hit['end']],'16   May 2025, Council Hall.')
        p['spans']['p1.001']=self.attendance
        self.assertEqual(P.citation_parts(p,{'date':self.c})['p1.001'],[])

    def test_row_header_and_cells_remain_required(self):
        p=source('Neighbourhood\tCost\nNorth\t400\nSouth\t500')
        p['spans']['p1.001']='South\t500'
        rows={'topic':dict(source='p1.001',quote='South')}
        self.assertEqual(P.citation_parts(p,rows)['p1.001'],['t3','t1'])
        for header in ('Neighbourhood\tIncome\n',None):
            self.assertTrue(P.unverified(p,rows,dict(accepted=dict(t1=header,t3='South\t500'))))
        self.assertTrue(P.unverified(p,rows,dict(accepted=dict(t1=P.original(p,'t1'),t3='South\t501'))))

    def test_format_only_never_releases_raw_or_corrected_text(self):
        for text in ['broken word','Month2025 ,','\u200f:Speaker','Tax 1,500','Draft approved?']:
            p=source(text)
            proof=P.assess(p,{'proof.1':{'t1':T.row('format_only')}},set())
            self.assertFalse(proof['accept'] or P.passages(p,proof))
        p=source('Tax 1,500')
        a={'proof.1':{'t1':T.row('corrected','Tax 1,600')}}
        proof=P.assess(p,dict(a,**{'review.1':{'t1':T.row('format_only')}}),set())
        self.assertFalse(proof['accepted'])
        proof=P.assess(p,dict(a,**{'review.1':a['proof.1']}),set())
        self.assertFalse(proof['accepted'] or P.passages(p,proof))
        self.assertEqual(proof['history']['t1']['status'],'rejected')
        p=dict(p,investigation_policy=C.X.DEPENDENCIES)
        proof=P.assess(p,dict(a,**{'review.1':a['proof.1']}),set())
        row,=P.passages(p,proof)
        self.assertEqual((row['text'],row['transcription']),('Tax 1,600','corrected'))
        self.assertEqual(P.unverified(p,{'x':dict(source='p1.001',quote='Tax 1,500')},proof),['p1.001'])


class RangeEvidence(TestCase):
    def corrected(self,p,value):
        rows={'t1':dict(T.row('corrected'),replacement=value.splitlines())}
        return P.assess(p,{'proof.1':rows,'review.1':deepcopy(rows)},set(),required={'t1'})

    def test_reflow_keeps_only_anchored_original_context(self):
        prefix='North\nWest\nLibrary\nRoad\nDay\nSchool\nAnnexe\n'
        heading='Do not authorize'
        quote='building permits'
        text=prefix+heading+'\n'+quote
        p=source(text)
        self.assertEqual(P.original(p,'t1'),text)
        claim=dict(source='p1.001',quote=quote,section='s0001')
        changed='North West Libray Road Day School Annexe\n'+heading+'\n'+quote
        proof=self.corrected(p,changed)
        self.assertEqual(proof['history']['t1']['intact_ranges'],[[len(prefix),len(text)]])
        self.assertFalse(P.passages(p,proof) or P.unverified(p,{'topic':claim},proof))
        self.assertEqual(P.original(p,'t1'),text)
        for other in [dict(claim,quote='Library'),dict(claim,section='s0002'),
                      dict(claim,corroboration=dict(claim,quote='Library')),
                      dict(claim,other_sections=[dict(claim,quote='Library')])]:
            self.assertTrue(P.unverified(p,{'topic':other},proof))
        for edit in [changed.replace('Do not ','Do '),changed.replace(quote,'building licences'),
                     changed.replace(heading,heading+'\nexcept'),changed.replace(quote,quote+' only'),
                     quote+'\n'+changed,changed+'\n'+quote,changed+'\nextra',
                     changed.replace('North West','building permits')]:
            self.assertTrue(P.unverified(p,{'topic':claim},self.corrected(p,edit)),edit)
        p['atoms']['other']=dict(unit=1,refs=['p1.001'])
        self.assertTrue(P.unverified(p,{'topic':claim},proof))

    def test_spelling_number_and_token_corrections_need_source_evidence(self):
        for raw,edit in [('Library','Libary'),('לוועדה המקומית','לועדה המקומית'),
                         ('12.05.2025','12.06.2025'),('lot31','lot 31'),
                         ('لا يسمح','يسمح'),('','Invented text')]:
            p=source(raw)
            proof=self.corrected(p,edit)
            self.assertFalse(P.passages(p,proof) or proof['accepted'])
            self.assertEqual(proof['history']['t1']['status'],'rejected')
            self.assertEqual(proof['history']['t1']['withheld'],edit)
            self.assertEqual(p['excerpts']['1'],raw)
        p=source('Road  closure')
        proof=P.assess(p,{'proof.1':{'t1':T.row('corrected','Road closure')}},set())
        self.assertEqual(proof['accepted'],{'t1':'Road closure'})

    def test_sealed_physical_reconstruction_must_agree(self):
        p=source('Box\n1234\nTest\nPage\nRow\nInk\nDate\nLead\nEnd')
        raw=P.original(p,'t1')
        p['text_recovery']['local']['1']=dict(method='PDF glyph positions',page=1,
            edits=[dict(before='Box\n1234',after='1234Box')])
        value=raw.replace('Box\n1234','1234Box')
        row=dict(T.row('corrected'),replacement=value.splitlines())
        proof=P.assess(p,{'proof.1':{'t1':row}},set())
        self.assertEqual(P.passages(p,proof)[0]['text'],value)
        self.assertTrue(P.unverified(p,{'c':dict(source='p1.001',quote='1234')},proof))
        self.assertFalse(self.corrected(p,value.replace('1234','1235'))['accepted'])

    def test_damaged_table_cannot_prove_a_row_or_release_cells(self):
        p=source('Category\tTotal\nRoads\t400\nWater\t900')
        p['spans']['p1.001']='Water\t900'
        claim=dict(source='p1.001',quote='Water')
        for wrong in [T.row('corrected','Category\tTax',True),T.row('incomplete',table=True),
                      T.row('corrected','Category\t',True)]:
            a=T.answers(p)
            a['proof.1']['t1']=wrong
            a['review.1']={'t1':wrong}
            proof=P.assess(p,a,set())
            self.assertTrue(P.unverified(p,{'topic':claim},proof))
            self.assertFalse(P.passages(p,proof))

    def test_blank_lines_and_year_dependencies_do_not_hide_changed_qualifiers(self):
        p=source('2025\nDraft\nNotice\nNew\nHall\nMeeting\nHeld\n\n16 May')
        text=p['excerpts']['1']
        self.assertEqual(P.original(p,'t1'),text)
        c=dict(source='p1.001',field='date',quote='16 May',value='meeting:2025-05-16')
        proof=self.corrected(p,text.replace('2025','2024'))
        self.assertTrue(P.unverified(p,{'date':c},proof))
        topic=dict(source='p1.001',field='topic',quote='16 May')
        self.assertFalse(P.unverified(p,{'topic':topic},proof))
        proof=self.corrected(p,text.replace('Held','Proposed'))
        self.assertTrue(P.unverified(p,{'topic':topic},proof))


class SecondaryEvidence(TestCase):
    def setUp(self):
        p=F.packet()
        self.header='Held12.06.25'
        self.quote='Held 12.06.25'
        p['excerpts']['1']=self.header+'\n'+p['excerpts']['1']
        p['excerpts']['2']=p['spans']['p2.001']=self.header
        p['atoms']['b']=dict(unit=2,refs=['p2.001','p2.image'])
        p['sections']['s0001']['keys'].append('b')
        p['images']['p2.image']=p['proof_images']['p2.image']=dict(page=2)
        p['coverage']['units']=2
        self.p=current(C.X.prepare(p))
        self.a=F.pair()
        for a in self.a.values():
            a['visuals']=[dict(source='p2.image',legible=True,observation=self.quote)]
            a['coverage'].append(dict(unit='b',source='p2.001',locator='',status='incidental',
                                      topics=[],reason='Repeated heading'))
        self.w=F.warning('classification',field='date',kind='caution',source='p2.001',
                         subjects=[],literal=self.header,reason='Running date')
        self.a['initial']['uncertain']=[self.w]

    def finish(self,**kw):
        self.p['text_recovery']['original']=C.digest(self.p['excerpts'])
        self.p=P.plan(self.p)
        return B.finish(self.p,dict(s0001=deepcopy(self.a)),lambda q:B.finding(q,**dict(
            dict(quote=self.quote,context='Repeated heading',reason='No impact on meeting date'),**kw))
            if q['kind']=='scope' else B.finding(q))

    def test_damaged_secondary_rejected_without_authorizing_it(self):
        r=self.finish()
        self.assertTrue(A.eligible(self.p,r))
        issue,=[v for v in r['resolution_issues'] if 'secondary' in v]
        self.assertEqual(issue['outcome'],'rejected')
        self.assertEqual(issue['judgment']['quote'],self.quote)
        self.assertFalse(issue['secondary']['used_as_support'])
        self.assertEqual(r['meeting_date'],'2025-06-12')
        self.assertNotIn('p2.001',r['source_ranges'])
        self.assertNotIn(self.header,[v['text'] for v in P.passages(self.p,r['proof'])])
        self.p['investigation_policy']=C.X.DOCUMENT
        self.assertTrue(self.finish()['blocked'])

    def test_strict_secondary_and_unknown_scope(self):
        r=self.finish(quote=self.header)
        self.assertTrue(A.eligible(self.p,r))
        self.assertEqual(r['observations'][0]['outcome'],'observation')
        for changes in [dict(choice='unresolved'),dict(owned=False),dict(unit='a'),
                        dict(quote='Held 13.06.25'),dict(quote='Held 12.06.25 or 13.06.25'),
                        dict(quote='Signed 12.06.25')]:
            self.assertTrue(self.finish(**changes)['blocked'],changes)
        for scope in ('unknown','restriction','unreadable'):
            self.w['scope']=scope
            self.assertTrue(self.finish(choice='unresolved')['blocked'])

    def test_conflict_ambiguous_site_or_missing_primary_blocks(self):
        self.w['kind']='conflict'
        self.assertTrue(self.finish()['blocked'])
        self.w['kind']='caution'
        for text in [self.header+'\n'+self.header,self.header+'\nSigned 12.06.25']:
            self.p['excerpts']['2']=self.p['spans']['p2.001']=text
            self.assertTrue(self.finish()['blocked'])
        self.p['excerpts']['2']=self.p['spans']['p2.001']=self.header
        self.p['excerpts']['1']=self.p['excerpts']['1'].replace(self.header,'Held13.06.25')
        self.assertTrue(self.finish()['blocked'])
        self.p['excerpts']['1']=self.header+'\n'+self.p['spans']['p1.001']
        self.a['independent']['claims'].remove(D.field(self.a['independent'],'date'))
        self.assertTrue(self.finish()['blocked'])


class Document(TestCase):
    def setUp(self):
        self.p=current(F.packet())
        self.a=F.pair()
        self.g={'s0001':self.a}

    def finish(self,reply=B.finding):
        return B.finish(self.p,deepcopy(self.g),reply)

    def test_supported_function_replaces_overinterpretation_and_auxiliary_holds(self):
        for a in self.a.values():
            D.field(a,'purpose')['value']='Adopted all provisions of an unseen annex'
            a['uncertain']=[F.warning('missing_annex',kind='missing'),F.warning('detail',field='decision')]
        before=deepcopy(self.a)
        r=self.finish()
        self.assertTrue(A.eligible(self.p,r))
        self.assertEqual(r['label']['purpose'],'Record the proceedings of a municipal council meeting.')
        self.assertNotIn('unseen annex',r['label']['evidence'])
        self.assertEqual(r['label']['topics'],['culture'])
        self.assertEqual(len(r['observations']),4)
        self.assertEqual(list(r['investigation']['history']),['s0001/topic/culture'])
        self.assertEqual(before,self.a)
        r['label']['purpose']='Adopted all provisions of an unseen annex'
        with self.assertRaises(ValueError):
            A.eligible(self.p,r)

    def test_unregistered_subject_even_when_flagged_cannot_supply_minimum(self):
        self.p['investigation_policy']=C.X.RANGES  # Historical exclusion without an impact question.
        for a in self.a.values():
            F.add_topic(a,'new.culture')
            a['essential_topics']=['new.culture']
        r=self.finish()
        self.assertTrue(A.eligible(self.p,r))
        self.assertEqual(r['excluded_proposals'],['new.culture'])
        self.assertEqual(r['label']['topics'],['culture'])
        for a in self.a.values():
            a['claims'].remove(D.field(a,'topic'))
            a['coverage'][0]['topics']=['new.culture']
        r=self.finish()
        self.assertFalse(r['label']['topics'] or r['questions'] or r['proof']['accepted'])
        self.assertTrue(r['blocked'])

    def test_optional_topic_excluded_without_investigation(self):
        for a in self.a.values():
            F.add_topic(a,'education')
        self.a['initial']['uncertain']=[F.warning('optional_topic',subjects=['education'])]
        r=self.finish()
        self.assertEqual(r['withheld_topics'],['education'])
        self.assertEqual(r['topic_coverage'],'partial')
        self.assertNotIn('s0001/topic/education',r['investigation']['history'])
        self.assertTrue(A.eligible(self.p,r))

    def test_prior_format_only_result_cannot_gain_new_approval(self):
        p=dict(self.p,investigation_policy=I.PREVIOUS)
        g=deepcopy(self.g)
        B.decide(p,g)
        g['proof.1']=dict(proof={'t1':T.row('format_only')})
        r=C.resolve(p,g)
        self.assertEqual(r['state'],'pending_approval')
        with self.assertRaisesRegex(ValueError,'Formatting evidence'):
            A.eligible(p,r)
        self.assertTrue(A.eligible(p,r,already_stored=True))  # immutable recovery comparison only

    def test_source_restriction_needs_original_scope_judgment(self):
        original=self.p['excerpts']['1']
        summary='These minutes summarize proceedings.'
        limit='Public indexing is prohibited.'
        for notice,choice,quote,ok in [(limit,'restricted',limit,False),(summary,'unresolved',summary,False),
                                       (summary,'description_only','Council meeting',False),
                                       (summary,'description_only',summary,True)]:
            self.p=source(original+' '+notice)
            self.a['initial']['uncertain']=[F.warning('restriction',kind='caution',field='role',literal=notice)]
            r=self.finish(lambda q:B.finding(q,choice=choice,quote=quote) if q['kind']=='scope' else B.finding(q))
            self.assertEqual(r['state']=='pending_approval',ok)
            if ok:
                self.assertTrue(A.eligible(self.p,r))
            else:
                self.assertFalse(r['proof']['accepted'])
                with self.assertRaises(ValueError):
                    A.eligible(self.p,r)

    def test_mandatory_date_and_signature_are_separate(self):
        signature='Signature date ____'
        self.p=source(self.p['excerpts']['1']+' '+signature)
        for a in self.a.values():
            D.field(a,'date')['quote']='Council meeting on 2025-06-12'
            a['date_notes']=[dict(role='signature',source='p1.001',value='',quote=signature)]
            a['uncertain']=[F.warning('classification',field='date',kind='missing',literal=signature)]
        r=self.finish()
        self.assertTrue(r['date_gate_passed'] and A.eligible(self.p,r))
        self.assertEqual(r['meeting_date'],'2025-06-12')
        self.assertTrue(all(n['action_date'] is None for n in r['date_notes']))
        self.a['independent']['uncertain'][0]['kind']='conflict'
        self.assertTrue(self.finish(lambda q:B.finding(q,choice='unresolved')
                                    if q['kind']=='scope' else B.finding(q))['blocked'])

    def test_missing_date_stops_before_subjects_or_proof(self):
        for a in self.a.values():
            a['claims'].remove(D.field(a,'date'))
            a['meeting_status']='undated'
        r=self.finish(lambda q:B.finding(q,choice='unresolved'))
        self.assertEqual(list(r['investigation']['history']),['s0001/field/date'])
        self.assertTrue(r['investigation']['skipped'])
        self.assertFalse(r['pending_resolution'] or r['proof']['accepted'] or r['date_gate_passed'])
        self.assertEqual(r['state'],'held')
        self.assertEqual(r['gates']['investigation']['fields']['issuer'],'skipped')
        self.assertEqual({f for i in r['resolution_issues'] if i['outcome']=='blocked' for f in i['fields']},{'date'})

    def test_pending_role_does_not_report_a_failed_date(self):
        D.field(self.a['independent'],'role')['value']='committee_minutes'
        r=C.resolve(self.p,self.g,preview=True)
        gate=r['gates']['investigation']
        self.assertEqual(gate['fields']['date'],'investigation_required')
        self.assertFalse(gate['eligible'] or gate['insufficient_essential_evidence'])

    def test_missing_required_subject_does_not_trigger_unanswerable_questions(self):
        self.p['investigation_policy']=C.X.RANGES  # Preserve the historical early stop.
        self.a['initial']['essential_topics']=['education']
        r=self.finish()
        self.assertTrue(r['blocked'])
        self.assertFalse(r['investigation']['history'] or r['proof']['accepted'])
        self.assertIn('education',r['withheld_topics'])
        self.assertTrue(r['investigation']['skipped'])

    def test_different_governing_roles_and_missing_issuer(self):
        for role,basis in [('budget','reporting'),('public_notice','issued'),('committee_minutes','meeting')]:
            for a in self.a.values():
                c=D.field(a,'date' if any(c['field']=='date' for c in a['claims']) else 'reporting')
                c.update(field='reporting' if basis=='reporting' else 'date',
                         value=basis+(':2025' if basis=='reporting' else ':2025-06-12'))
                D.field(a,'role')['value']=role
                a['meeting_status']='dated' if basis=='meeting' else 'not_applicable'
            r=self.finish()
            self.assertTrue(A.eligible(self.p,r))
            self.assertEqual(r['label']['year_field'],basis)
            self.assertFalse(r['gates']['decision_extraction']['authorized'])
        for a in self.a.values():
            a['claims'].remove(D.field(a,'issuer'))
        r=self.finish(lambda q:B.finding(q,choice='unresolved'))
        self.assertEqual(r['state'],'held')

    def test_unrelated_site_or_annex_cannot_prove_a_topic(self):
        self.p['spans']['another']='An unrelated programme.'
        self.p['atoms']['a']['refs'].append('another')
        self.p['excerpts']['1']+='\nAn unrelated programme.'
        self.p=C.X.prepare(P.plan(self.p))
        self.a['initial']['uncertain']=[F.warning('missing_annex',kind='missing')]
        for ref,quote in [('another','An unrelated programme'),('p1.001','Invented contract terms')]:
            r=self.finish(lambda q:B.finding(q,source=ref,quote=quote))
            self.assertTrue(r['blocked'])
            self.assertFalse(r['label']['topics'])

    def test_two_rejected_quotes_do_not_authorize_a_different_site_in_the_same_span(self):
        for a in self.a.values():
            a['essential_topics']=['culture']
            D.field(a,'topic')['quote']='Nonexistent event'
        r=self.finish()
        self.assertTrue(r['blocked'])
        self.assertFalse(r['label']['topics'])

    def two_groups(self):
        p,g=F.two_sections()
        p['atoms']['b']['refs'].insert(0,'p2')
        p['spans']['p2']=p['excerpts']['2']
        for a in g['s0002'].values():
            a['claims'][0].update(source='p2',quote='Second page',value='education')
            a['coverage'][0]['topics']=['education']
        p['excerpts']['1']+='\nLocal\nRoad\nWest\nRoad\nEast\nRoad\nDay\nSchool'
        p['text_recovery']['original']=C.digest(p['excerpts'])
        self.p,self.g=current(C.X.prepare(P.plan(p))),g
        def reply(q):
            return B.finding(q,source='p2',quote='Second page',value='education') if q['section']=='s0002' else B.finding(q)
        while C.resolve(self.p,self.g,preview=True)['pending_resolution']:
            B.decide(self.p,self.g,reply)

    def test_unusable_essential_passage_stops_before_next_group(self):
        self.two_groups()
        self.g['proof.1']=dict(proof={'t1':T.row('format_only')})
        r=C.resolve(self.p,self.g)
        self.assertTrue(r['blocked'])
        self.assertEqual(r['proof']['skipped'],['proof.2'])
        self.assertFalse(r['proof']['pending'])
        self.assertEqual(r['proof']['history']['t2']['status'],'skipped')
        self.assertEqual(r['gates']['investigation']['fields']['topic/education'],'skipped')
        self.assertFalse(any('education' in issue['id'] and issue['outcome']=='blocked'
                             for issue in r['resolution_issues']))

    def test_rejected_transcription_does_not_stop_remaining_groups_or_authorize_search(self):
        self.two_groups()
        first=P.original(self.p,'t1').splitlines()[0]
        self.assertEqual(len(self.p['passage_plan']['parts']),2)
        rows=dict(t1=dict(T.row('corrected'),replacement=[first,'Local Road West Road East Road Day Schol']))
        self.g['proof.1']=dict(proof=rows)
        r=C.resolve(self.p,self.g,preview=True)
        self.assertEqual(r['proof']['history']['t1']['status'],'pending')
        self.assertEqual(r['proof']['pending'][0],'review.1')
        self.g['review.1']=dict(proof=deepcopy(rows))
        r=C.resolve(self.p,self.g,preview=True)
        self.assertEqual(r['proof']['history']['t1']['status'],'rejected')
        self.assertEqual(r['proof']['pending'],['proof.2'])
        self.assertEqual(r['gates']['investigation']['fields']['date'],'verified')
        self.assertEqual(r['gates']['investigation']['fields']['topic/education'],'requires_proof')
        self.assertFalse(r['blocked'] or r['gates']['investigation']['eligible'])
        with self.assertRaises(ValueError):
            A.eligible(self.p,r)
        self.g['proof.2']=dict(proof={'t2':T.row()})
        r=C.resolve(self.p,self.g)
        self.assertEqual(r['state'],'pending_approval')
        self.assertEqual(r['meeting_date'],'2025-06-12')
        self.assertEqual([row['text'] for row in A.eligible(self.p,r)],['Second page'])
        self.assertEqual(r['label']['topics'],['culture','education'])
        self.assertFalse(r['gates']['decision_extraction']['authorized'])

    def test_missing_optional_response_is_rejected_while_other_evidence_is_pending(self):
        self.two_groups()
        invalid=C.decode('{}',P.schema(self.p,['t2']),'proof',isolated=True)
        self.g['proof.2']=dict(proof=invalid)
        r=C.resolve(self.p,self.g,preview=True)
        self.assertEqual(r['proof']['pending'],['proof.1'])
        self.assertEqual(r['proof']['history']['t2']['status'],'rejected')
        self.assertEqual(r['proof']['rejected']['proof.2'],invalid['_rejected'])
        self.assertEqual(r['gates']['investigation']['fields']['topic/education'],'withheld')
        self.assertNotIn('education',r['label']['topics'])
        self.assertFalse(r['blocked'])
        self.g['proof.1']=dict(proof={'t1':T.row()})
        r=C.resolve(self.p,self.g)
        self.assertEqual([row['part'] for row in A.eligible(self.p,r)],['t1'])
        self.assertEqual(r['label']['topics'],['culture'])

    def test_conflicting_issuer_or_wrong_municipality_cannot_pass(self):
        D.field(self.a['initial'],'issuer')['value']='Other issuer'
        r=self.finish(lambda q:B.finding(q,choice='unresolved') if q.get('field')=='issuer' else B.finding(q))
        self.assertTrue(r['blocked'])
        D.field(self.a['initial'],'municipality')['value']='Other city'
        with self.assertRaisesRegex(ValueError,'identity'):
            self.finish()

    def test_early_exclusion_does_not_buy_unrelated_section(self):
        p,g=F.two_sections()
        p=current(p)
        for a in g['s0001'].values():
            D.field(a,'decision')['value']='exclude'
        with closing(S.init(sqlite3.connect(':memory:'))) as db:
            db.execute("insert into docs values(?,?,?,'ready',null,null)",(1,C.digest(p),L.encode(p)))
            W.advance_fields(db,p,{'s0001':g['s0001']},set(),[])
            self.assertEqual(db.execute('select state from docs').fetchone()[0],'held')
            self.assertFalse(db.execute('select * from requests').fetchall())
