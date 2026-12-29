"""Offline field integrity and Reader screen-boundary checks."""
from hashlib import sha256
from pathlib import Path
from tempfile import TemporaryDirectory
from types import SimpleNamespace
from unittest import TestCase
from unittest.mock import Mock

import decision_claims as dc
import gateway
from municipal_directory import department_terms, field_request, same_terms, words
import reader_facts as facts


class ReaderFields(TestCase):
    def test_simultaneous_archive_views_share_one_render(self):
        from concurrent.futures import ThreadPoolExecutor
        from threading import Event
        from unittest.mock import patch
        import reader_views
        entered, release = Event(), Event()
        def render(*args, **kwargs):
            entered.set()
            if not release.wait(3):
                raise AssertionError('renderer did not release')
            return SimpleNamespace(stdout=b'preview')
        with TemporaryDirectory() as tmp, patch.object(reader_views.subprocess,'run',side_effect=render) as runner:
            path = Path(tmp)/'record.html'
            path.write_text('<main>Official source</main>')
            digest = sha256(path.read_bytes()).hexdigest()
            with ThreadPoolExecutor(max_workers=2) as pool:
                a = pool.submit(reader_views.archive_page,path,digest)
                self.assertTrue(entered.wait(2))
                b = pool.submit(reader_views.archive_page,path,digest)
                release.set()
                self.assertEqual(a.result(),b'preview')
                self.assertEqual(b.result(),b'preview')
                self.assertEqual(runner.call_count,1)

    def test_paired_comparison_sees_non_statement_answers_and_guidance(self):
        from verification.compare_resident_models import differences
        def result(**kw):
            return dict(results=[], statements=[], calls=[], ms=1, **kw)
        def sample(name):
            obs = dict(text=name, extract_sha='abc', sources=[dict(source=name,original_sha=name)])
            return result(status='answered', observation=obs)
        def pair(k, a, b):
            return {'id':k,'8B':a,'27B':b,'matching_inputs':None}
        checks = differences([pair('samples',sample('A'),sample('B')),
            pair('advice',result(status='insufficient_evidence',reason='delivery'),
                          result(status='insufficient_evidence',reason='permit')),
            pair('identical',sample('A'),sample('A'))])
        self.assertEqual(checks['different_answers'],['samples','advice'])
        self.assertEqual(checks['different_sources'],['samples'])
        self.assertEqual(checks['no_chat'],['samples','advice','identical'])

    def test_unverified_outcome_and_explicit_historical_negative(self):
        line = 'לפי המסמך במועד הדיון טרם החלו העבודות בשטח.'
        unit = dict(statement=line, excerpt=line, subject='בקשת בנייה', date_role='licensing_meeting_date')
        def classify(question, kind, selected):
            choice = dict(request=kind, gap='none', lead='S1')
            return dc.status_gap(question,[unit],choice,{'S1':selected})
        query = 'האם במועד הדיון כבר החלו העבודות בשטח?'
        self.assertEqual(classify(query,'outcome_only',line),('decision','none'))
        self.assertEqual(classify(query,'outcome_only','הוועדה אישרה את הבקשה.')[0],'outcome_only')
        self.assertEqual(classify('כמה מבקרים יש שם היום?', 'decision',line)[1],'live')
        self.assertEqual(classify('האם כבר הונפק היתר למתקן?', 'decision',line)[1],'permit')

    def test_absent_amount_and_conditional_funding(self):
        def answer(question, text, refs):
            reply = dict(request='decision', support='partial', gap='amount', refs=refs,
                         requested_amount='other',supported_amount='other',lead='S1')
            hit = dict(body=text,focus=dict(date='2025-01-01',subject='שדרוג רחוב',text=text))
            feedback = {}
            out = dc.select(Mock(return_value=reply), question, 0, [hit], {}, True, feedback)
            self.assertEqual(feedback['reason'],'amount')
            return out
        q = 'מה הסכום שאושר?'
        note = 'התכנית אושרה. לא צוין סכום.'
        self.assertFalse(answer(q, note, [1]))
        self.assertTrue(answer('האם אושר התקציב ובאיזה סכום?',note,[1])[0]['focus']['limit'])
        amount = 'התכנית אושרה. הוצגו 5 מיליון ש״ח.'
        self.assertEqual(answer(q,amount,[1])[0]['focus']['text'],amount)
        self.assertFalse(answer(q,amount,[]))

    def test_context_rejects_unbound_or_mixed_scopes(self):
        def ok(**selection):
            return gateway.valid_context(selection, {'a','b'}, {'doc':'sha'})
        self.assertTrue(ok(records=['a','b'], directory='map'))
        self.assertTrue(ok(records=['a'], links=[['doc',2]], directory='a'*64))
        self.assertTrue(ok(records=[], parent='a', doc='doc', page=2))
        for s in (dict(records=['a'],directory='map'), dict(records=[],parent='b'),
                  dict(records=[],doc='doc',page=1,parent='missing'),
                  dict(records=[],doc='doc',page=1,directory='map'),
                  dict(records=['a'],directory='https://example.org'),
                  dict(records=['a'],topic='a title or question'),
                  dict(records=['a'],links=[['absent',1]]), dict(records=['a'],links=[['doc',False]]),
                  dict(records=['a'],links=[['doc',1]]*97),dict(records=['a'],links=[],pages=[['doc',1]])):
            self.assertFalse(ok(**s),s)

    def test_final_source_boundaries(self):
        source = dict(unit='reviewed_field', ident='doc', page=2, pages=[2])
        linked = dict(records=['a'], links=[['doc',2]])
        self.assertTrue(dc.within(linked,source))
        self.assertFalse(dc.within(linked,dict(source,pages=[2,3])))
        self.assertFalse(dc.within(linked,dict(source,ident='other')))
        parent = dict(records=[], doc='doc', page=3, parent='a')
        hit = dict(source, unit='reviewed_claim', focus=dict(record='a',parent_page=2))
        self.assertTrue(dc.within(parent, hit))
        self.assertFalse(dc.within(parent, dict(hit, ident='other')))
        self.assertFalse(dc.within(dict(parent,parent='b'),hit))
        self.assertFalse(dc.within(dict(records=['a'],pages=[['doc',2]]),dict(hit,pages=[2,3])))
        scoped = dict(records=['a'],directory='a'*64)
        contact = dict(unit='official_contact',ident='doc',page=1,pages=[1],directory='a'*64)
        self.assertTrue(dc.within(scoped,contact))
        self.assertFalse(dc.within(scoped,dict(contact,directory='b'*64)))
        self.assertFalse(dc.within(dict(records=['a']),contact))

    def test_radius_does_not_implicitly_select_one_naming_vote(self):
        fields = facts.ReaderFacts.__new__(facts.ReaderFacts)
        row = dict(kind='naming', subject='רובע 8', name='הגבעה', principle='עיקרון',
                   vote='פה אחד', street_count=5, rationale='נימוק', doc='d', pages=[2])
        fields.rows = [(row, dict(record='vote', observed='2024'))]
        fields.verify = Mock(return_value=False)
        area = dict(records=['vote', 'project'], directory='map')
        chat = Mock()
        self.assertIsNone(fields.lookup(None, 'מה מתוכנן כאן?', '', area, chat, 0))
        fields.verify.assert_not_called()
        fields.lookup(None, 'מה השם של רובע 8?', '', area, chat, 0)
        fields.verify.assert_called_once_with(None, row)
        fields.verify.reset_mock()
        fields.lookup(None, 'מה הוחלט?', 'vote', None, chat, 0)
        fields.verify.assert_called_once_with(None, row)
        chat.assert_not_called()

    def test_different_permit_number_never_crosses_open_page(self):
        row = dict(kind='permit',doc='doc',pages=[1],number='7834',block='3200',parcel='35',lot='97')
        fields = facts.ReaderFacts.__new__(facts.ReaderFacts)
        fields.rows = [(row,{})]
        chat = Mock(side_effect=AssertionError('No compatible source'))
        result = fields.lookup(SimpleNamespace(places={}), 'היתר 7835', '', dict(doc='doc', page=1), chat, 0)
        self.assertFalse(result)
        chat.assert_not_called()

    def test_screen_must_reference_exact_plan_row(self):
        plan = dict(plan='12-3456',basis='טבלת זכויות', rows=[[110,4,1],[111,5,None],[112,4,2]])
        self.assertIsNone(facts.floors(plan,{'777'},{'110'}))
        self.assertIsNone(facts.floors(plan,set(),set()))
        _, fields, quote = facts.floors(plan,{'111'},{'110'})
        self.assertIn('ריק',fields[0])
        self.assertNotIn('110',quote)
        self.assertNotIn('0',quote)
        _, fields, _ = facts.floors(plan,set(),{'110','112'})
        self.assertEqual(len(fields),2)
        self.assertIn('קומה אחת',fields[0])

    def test_text_row_missing_values_and_date(self):
        table = dict(locality='עיר',section='מקבלים',columns=['שם','מקומי','ארצי'],
                     rows=[['נסיעות','***','12,345','0.1%','0.4%','01/03/2022']])
        self.assertIsNone(facts.recipients(table,'נסיעות באפריל 2022'))
        self.assertIsNone(facts.recipients(table,'נסיעות בתל אביב במרץ 2022'))
        self.assertIsNone(facts.recipients(table,'נסיעות לגברים במרץ 2022'))
        self.assertIsNone(facts.recipients(table,'נסיעות ב-02/03/2022'))
        self.assertIsNone(facts.recipients(table,'נסיעות במרץ 2023'))
        _, fields, _ = facts.recipients(table,'נסיעות במרץ 2022')
        self.assertIn('***',fields[0])
        self.assertNotIn('12,345',fields[0])
        self.assertNotIn('0.1',fields[0])
        self.assertIn('12,345',fields[2])

    def test_unknown_and_forged_choices_abstain(self):
        for refs in ([], [True], [0], [3], [1,'other'], ['invented']):
            self.assertFalse(facts.choose(Mock(return_value=dict(support='supported',fields=refs)),
                                          0,'q','title',['a','b']))
        reply = dict(support='supported', fields=[2], text='invented')
        self.assertEqual(facts.choose(Mock(return_value=reply),0,'q','title',['one','two']),['two'])

    def test_only_exact_verified_text_can_enter(self):
        with TemporaryDirectory() as tmp:
            path = Path(tmp)/'table'
            path.write_text('כותרת\nמספר\nעיר\n32\n')
            key = sha256(path.read_bytes()).hexdigest()
            row = dict(doc='doc',pages=[1],sha=key,mime='text/plain',kind='recipients',
                       first_line=1,section='כותרת',columns=['מספר'],rows=[['עיר','32']])
            index = SimpleNamespace(catalog=SimpleNamespace(rows={'doc':{'sha256':key}},
                                    source=lambda doc:(path,'text/plain',key)))
            self.assertTrue(facts.ReaderFacts.verify(index,row))
            self.assertFalse(facts.ReaderFacts.verify(index,dict(row,rows=[['עיר','23']])))
            path.write_text('כותרת\nמספר\nעיר\n23\n')
            self.assertFalse(facts.ReaderFacts.verify(index,row))

    def test_department_language_preserves_role_and_name(self):
        role = words('מנהלת המחלקה לתרבות ופנאי')
        for q in ('לאיזה מספר מתקשרים לתרבות ופנאי?', 'טלפון המחלקה לתרבות ופנאי'):
            wanted, rest = field_request(words(q))
            self.assertEqual(wanted, {'phone'})
            self.assertTrue(same_terms(department_terms(rest),department_terms(role[1:])))
        self.assertFalse(same_terms(words('אורי תרבות ופנאי'), department_terms(role[1:])))

    def test_single_owner_annotation_requires_all_pages(self):
        event = dict(id='moment',pages=[4,5],source=dict(sha='verified'))
        part = dict(kind='source_update',review=['r'],text='first',refs=['moment'],
                    sources=[dict(sha='verified',pages=[4,5])])
        q = dict(parts=[part,dict(part,text='second')])
        self.assertEqual(dc.bound_update(q,event,'verified',[4,5]),'second')
        self.assertFalse(dc.bound_update(q,event,'verified',[5]))
        self.assertFalse(dc.bound_update(q,event,'stale',[4,5]))
        q['parts'][1]['refs']=['another']
        self.assertFalse(dc.bound_update(q,event,'verified',[4,5]))

    def test_selector_and_page_label_must_match(self):
        self.assertTrue(dc.identifier_request('מה מספר התיק?', 'תיק 654-3/2020'))
        self.assertFalse(dc.identifier_request('מה מספר התיק השני?', 'תיק 654-3/2020'))
        for label in ('תיק 654-3/2020','מספר תיק 654-3/2020'):
            self.assertTrue(dc.identifier_request('מה מספר התיק?',label))
            for q in ('מה הטלפון של התיק?', 'מה כתובת התיק?', 'מה מספר הפקס של התיק?',
                      'מה שם התיק?', 'מה פרטי התיק?', 'מה מספר התיק ושל מי הוא?'):
                self.assertFalse(dc.identifier_request(q,label),q)
            chat = Mock(return_value=dict(request='decision',support='direct',refs=[1],lead='identifier',gap='none'))
            hit = dict(body='הוחלט לאשר',focus=dict(text='אושר',selector=label,record='id',subject='תיק',date='2026-10-01'))
            self.assertFalse(dc.select(chat,'מה מספר הטלפון של התיק?',None,[hit],{},True))
            self.assertTrue(chat.called)
        labels = [('מספר תיק','file'), ('חלקה','parcel')]
        self.assertEqual(facts.requested_identifier('מה מספר התיק שמופיע בעמוד?',labels), 'file')
        self.assertIsNone(facts.requested_identifier('מה מספר התיק של השכן?',labels))
        self.assertIsNone(facts.requested_identifier('מה מספר התיק ומי היזם?',labels))

    def test_comparison_never_consumes_original_descriptions(self):
        lines = ['One complete description']
        def hit(k):
            return dict(body='quote',focus=dict(text='approval', subject='building', record=k,
                         date='2021-08-01', details=list(lines)))
        hits = [hit('a'),hit('b')]
        chat = Mock(return_value=dict(request='decision', support='direct', gap='none',
                                      refs=[2,1], descriptions=[]))
        result = dc.select(chat,'',0,hits,{'a':['x'],'b':['x']},True)
        self.assertEqual(len(result),2)
        for h in result:
            self.assertEqual(h['focus']['details'],lines)
            self.assertEqual(h['focus']['description'],lines[0])

    def test_only_a_whole_signed_set_of_page_images_is_usable(self):
        import pymupdf
        with TemporaryDirectory() as tmp:
            path = Path(tmp)/'minutes.pdf'
            with pymupdf.open() as pdf:
                for text in ('Meeting in one town','Vote in a second town'):
                    pdf.new_page().insert_text((20,60),text)
                pdf.save(path)
            sha = sha256(path.read_bytes()).hexdigest()
            with pymupdf.open(path) as pdf:
                pages = []
                for i, p in enumerate(pdf, 1):
                    img = p.get_pixmap()
                    pages.append(dict(page=i,image_width=img.width,image_height=img.height,
                                      image_sha256=sha256(img.tobytes('png')).hexdigest()))
            self.assertTrue(dc.reviewed_images(path,sha,pages,{}))
            self.assertFalse(dc.reviewed_images(path,sha,[],{}))
            self.assertFalse(dc.reviewed_images(path,sha,[pages[0],dict(pages[1],page=1)],{}))
            self.assertFalse(dc.reviewed_images(path,sha,[dict(pages[0],image_height=1)],{}))
            self.assertFalse(dc.reviewed_images(path,sha,[pages[0],dict(pages[1],image_sha256='old')],{}))

    def test_lookups_show_whole_sentences_and_keep_conditions(self):
        item = dict(body='Approved subject to review',focus=dict(text='First sentence. Second finding.',
                    subject='Meeting',record='decision',date='2022-04-05'))
        def selected(lead):
            chat = Mock(return_value=dict(request='decision',support='direct',refs=[1],gap='none',lead=lead))
            hit = dict(item,focus=item['focus'].copy())
            return dc.select(chat,'What was found?',None,[hit],{},True)[0]['focus']
        self.assertEqual(selected('S2')['brief'],'First sentence. Second finding.')
        item['focus']['text'] = 'Significant context. '*7+'Second finding.'
        self.assertEqual(selected('S8')['brief'],'Second finding.')
        self.assertNotIn('brief',selected('A fabricated answer'))
        self.assertNotIn('brief',selected('S25'))
        item['focus']['text'] += '\nCorrection and material reservation.'
        self.assertNotIn('brief',selected('S1'))

    def test_distinct_asking_samples_and_stale_scope(self):
        for municipality in ('עיר א','עיר ב'):
            a = dict(source='board', publisher='Board', date='2024-03-05',url='https://board.example/',
                     count=4,amounts=[8500,2000,2000,4000],source_sha='a'*64)
            b = dict(source='stats', publisher='Stats', date=a['date'],url='https://stats.example/',
                     count=42,reported_median=4800,source_sha='b'*64)
            obs = dict(samples=[a,b], topic='area-1', extract_sha='x')
            geo = dict(renters=[dict(id=obs['topic'], sources=['board','stats'])],
                       sources={s['source']:dict(as_of=s['date'],origin=s['publisher'],url=s['url']) for s in (a,b)})
            data = dict(asking_rents=obs, asking_rents_digest=facts.digest(obs))
            self.assertEqual(facts.checked_samples(data,geo),obs)
            result = facts.observation_result(obs,['board','stats'],'compare')
            self.assertEqual([r['median'] for r in result['sources']],[3000,4800])
            self.assertIn('1,800',result['text'])
            self.assertIsNone(facts.observation_result(obs,['stats','stats'],'compare'))
            self.assertIsNone(facts.observation_result(obs,['board'],'compare'))
            self.assertIsNone(facts.observation_result(obs,['board'],'paid'))
            forbidden = Mock(side_effect=AssertionError)
            def query(text, topic='area-1'):
                return facts.observation_lookup(obs,text,municipality,topic,forbidden,0)
            self.assertEqual(query('מה החציון בפברואר 2024?')['reason'],'observation_date')
            self.assertEqual(query('מה החציון ב-07/03/2024?')['reason'],'observation_date')
            self.assertEqual(query('מה המחיר היום?')['reason'],'observation_live')
            self.assertIsNone(query('מה החציון?','other'))
            def selected(q, fields):
                chat = Mock(return_value=dict(basis='listed',metric='median',fields=fields))
                return facts.observation_lookup(obs,q,municipality,'area-1',chat,0)
            self.assertEqual(selected('מה החציון של Board?', [1,2])['observation']['sources'][0]['median'],3000)
            self.assertEqual(len(selected('מה החציון של Board?', [1,2])['observation']['sources']),1)
            for choice in ([2], [True], [3], []):
                self.assertEqual(selected('מה החציון של Board?',choice)['reason'],'observation_scope')
            self.assertEqual(selected('מה החציון?', [1])['reason'],'observation_scope')
            geo['sources']['stats']['as_of'] = '2024-03-04'
            self.assertIsNone(facts.checked_samples(data,geo))
            geo['sources']['stats']['as_of'] = b['date']
            a['amounts'].pop()
            data['asking_rents_digest'] = facts.digest(obs)
            self.assertIsNone(facts.checked_samples(data,geo))

    def test_observation_scope_cannot_carry_text_or_unbound_claims(self):
        def valid(**fields):
            return gateway.valid_context(dict(records=[],**fields),set(),{})
        self.assertTrue(valid(topic='reviewed-topic'))
        self.assertFalse(valid(topic='not a valid identifier'))
        self.assertFalse(valid(topic='t',text='answer'))
        self.assertFalse(valid(topic='t',page=1))
        server = SimpleNamespace(records=set(), citations={}, reader_sources=None)
        raw = dict(status='answered', results=[], statements=[], observation=dict(text='unbound'))
        result = gateway.Proxy.approved_results(SimpleNamespace(server=server),raw,'/context-api/ask')
        self.assertEqual(result['status'],'unavailable')

    def test_page_fields_are_exact_and_ignore_hidden_and_external_content(self):
        from municipal_services import Services
        service = Services.__new__(Services)
        service.municipality='יישוב'
        with TemporaryDirectory() as tmp:
            path = Path(tmp)/'captured.html'
            path.write_text('<nav>ספרייה 1972</nav><main><p hidden>ספרייה 2021</p>'
                            '<p>הספרייה נפתחה בשנת 1992.</p><script>ספרייה 2024</script></main>')
            key = sha256(path.read_bytes()).hexdigest()
            src = dict(title='ספרייה',media_type='text/html',retrieval_status='native_text_indexed',sha256=key)
            catalog = SimpleNamespace(rows={'doc':src},source=lambda doc:(path,'text/html',key))
            def answer(n):
                def select(_,packet,*args,**kwargs):
                    self.assertEqual(packet['fields'],[(1,'הספרייה נפתחה בשנת 1992.')])
                    return dict(support='direct',field=n)
                return service.page_fact('מתי נפתחה הספרייה?',catalog,'doc',select,None)
            self.assertEqual(answer(1)[0]['body'],'הספרייה נפתחה בשנת 1992.')
            self.assertFalse(answer(True))
            self.assertFalse(answer(2))
            path.write_text('<main><p>הספרייה נפתחה בשנת 2000.</p></main>')
            self.assertFalse(answer(1))

    def test_form_checks_label_against_its_own_required_control(self):
        from municipal_services import Services
        service = Services.__new__(Services)
        service.municipality = 'יישוב'
        with TemporaryDirectory() as tmp:
            path = Path(tmp)/'form.html'
            def answer(n, required='required', extra=''):
                path.write_text('<main><label for="a">קומה (חובה)</label>'
                    f'<input id="a" type="number" {required} value="private">'
                    '<label for="b">מספר פנייה (חובה)</label><input id="b" required>'+extra+'</main>')
                key = sha256(path.read_bytes()).hexdigest()
                row = dict(title='טופס',media_type='text/html',retrieval_status='native_text_indexed',sha256=key)
                catalog = SimpleNamespace(rows={'doc':row},source=lambda doc:(path,'text/html',key))
                def select(_,packet,*args,**kwargs):
                    self.assertNotIn('private',str(packet))
                    return dict(field=n)
                return service.page_fact('האם חובה לציין קומה בטופס?',catalog,'doc',select,None)
            self.assertEqual(answer(1)[0]['body'],'קומה (חובה)')
            self.assertFalse(answer(2))
            self.assertFalse(answer(1,required=''))
            self.assertFalse(answer(1,required='hidden required'))
            self.assertFalse(answer(1,extra='<input id="a">'))
