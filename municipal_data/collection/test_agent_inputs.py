"""Optional diagnostic projections have no role in authorizing or recovering requests."""
from contextlib import closing
import json
from pathlib import Path
import sqlite3
from tempfile import TemporaryDirectory
from unittest import TestCase
from unittest.mock import patch

if __package__:
    from . import agent_inputs
else:
    import agent_inputs


class InputTests(TestCase):
    def setUp(self):
        self.root = Path(self.enterContext(TemporaryDirectory())).resolve()
        self.enterContext(patch.object(agent_inputs,'ROOT',self.root))
        self.source = self.root/'municipal_data/collection/state/field-reviews'
        self.home = self.root/'runs/municipal_decisions/hebrew'
        self.job = 'a'*16
        self.body = dict(instructions='Test task',input=[dict(role='user',content=[
            dict(type='input_text',text=json.dumps(dict(question='שאלה',cookie='private-value',
                nested='{"password":"private-value"}',email='private-value@example.test',
                contact='api_key=private-value',source='https://example.test/private-value'))),
            dict(type='input_image',image_url='data:image/png;base64,private-value')])])

    def database(self,path):
        path.parent.mkdir(parents=True,exist_ok=True)
        return self.enterContext(closing(sqlite3.connect(path)))

    def read(self,folder):
        path = folder/'private-inputs/previews.sqlite3'
        with closing(sqlite3.connect(path.as_uri()+'?mode=ro',uri=True)) as db:
            return db.execute('SELECT * FROM inputs').fetchall()

    def test_dedup_expiry_and_private_text(self):
        db = self.database(self.source/'19.sqlite3')
        with patch.object(agent_inputs.time,'time',return_value=1):
            agent_inputs.capture(db,'codex_a',self.body)
            agent_inputs.capture(db,'codex_a',dict(self.body,instructions='replacement'))
        (key,stamp,saved), = self.read(self.source)
        self.assertEqual((key,stamp),('19:codex_a',1))
        self.assertNotIn('private-value',saved)
        self.assertNotIn('replacement',saved)
        self.assertIn('שאלה',saved)
        self.assertEqual(json.loads(saved)['images'],1)
        self.assertEqual((self.source/'private-inputs/previews.sqlite3').stat().st_mode&0o777,0o600)
        agent_inputs.capture(db,'individual_b',self.body)
        self.assertEqual([r[0] for r in self.read(self.source)],['19:individual_b'])
        self.assertEqual(db.execute('SELECT count(*) FROM sqlite_master').fetchone()[0],0)

    def test_review_attempts_and_replay(self):
        db = self.database(self.source.parent/'runs.sqlite3')
        for attempt in ['first','first','first / retry 1']:
            agent_inputs.capture(db,(12,attempt),self.body)
        rows = self.read(self.source.parent)
        self.assertEqual(len(rows),2)
        self.assertTrue(all(key.startswith('review-12-') for key,_,_ in rows))

    def test_only_new_single_provider_requests(self):
        path = self.home/self.job
        api = self.database(path/'api/ledger.sqlite3')
        api.execute('CREATE TABLE requests(doc,role,turn)')
        request = ('document','first',1)
        api.execute('INSERT INTO requests VALUES(?,?,?)',request)
        direct = self.database(path/'direct/ledger.sqlite3')
        direct.execute('CREATE TABLE turns(rid)')
        direct.execute("INSERT INTO turns VALUES('old')")
        agent_inputs.capture(direct,(self.job,'old',None),self.body)
        agent_inputs.capture(api,(self.job,'resume',request),self.body)
        agent_inputs.capture(self.database(path/'evaluation/ledger.sqlite3'),(self.job,'blind',None),self.body)
        agent_inputs.capture(self.database(self.root/'other/ledger.sqlite3'),'secret',self.body)
        self.assertFalse((self.home/'private-inputs').exists())
        agent_inputs.capture(direct,(self.job,'direct',None),self.body)
        agent_inputs.capture(api,(self.job,'api',('document','second',1)),self.body)
        self.assertCountEqual([r[0] for r in self.read(self.home)],[self.job+':direct',self.job+':api'])

    def test_unwritable_preview_cannot_raise_or_modify_the_ledger(self):
        db = self.database(self.source/'10.sqlite3')
        (self.source/'private-inputs').write_text('occupied')
        agent_inputs.capture(db,'codex_1',self.body)
        self.assertEqual((self.source/'private-inputs').read_text(),'occupied')
        self.assertFalse(db.in_transaction)
