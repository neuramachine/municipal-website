"""Registry tests use a separate municipal ledger and a disposable archive."""
import json
import unittest

import attribution
import ledger as L
import scope
import source_registry as registry
from test_collection import CITY, HOST, REGISTER, fixture
import test_collection

INDEX='https://publisher.test/index'
APPROVAL=dict(city=CITY,action='approve',kind='register',url=INDEX,title='Committee index',
              family='protocols',relation='committee',evidence='Listed on municipal site',confirmed=True)


def example():
    case=test_collection.Workflow()
    case.setUp()
    with case.arc:
        for ident,city,status in [('old',CITY,'open'),('protected',CITY,'sealed_not_opened'),
                                  ('other','Other city','open')]:
            case.arc.execute('INSERT INTO documents(id,municipality,retrieval_status) VALUES(?,?,?)',
                             (ident,city,status))
            case.arc.execute('INSERT INTO source_urls VALUES(?,?,?)',
                             ('https://publisher.test/'+ident+'.pdf',ident,'{}'))
    return case


class RegistryTest(unittest.TestCase):
    def setUp(self):
        self.case=example()
        self.addCleanup(self.case.doCleanups)
        self.db=self.case.db

    def test_archive_is_a_lead_only(self):
        hosts=registry.publishers(self.db,CITY)
        self.assertEqual([g['host'] for g in hosts],[HOST,'publisher.test'])
        self.assertTrue(hosts[0]['primary'])
        self.assertEqual(hosts[1]['archive'],1)
        self.assertEqual(hosts[1]['examples'],[dict(url='https://publisher.test/old.pdf',doc='old',kind='file')])
        self.assertEqual(registry.summary(self.db)[0]['indexes'],0)
        self.assertEqual(self.db.execute('SELECT count(*) FROM sources').fetchone()[0],0)
        with self.assertRaises(ValueError):
            scope.validate(self.db,dict(city=CITY,seed=INDEX))

    def test_scope_and_attribution(self):
        ident=registry.change(self.db,APPROVAL)['id']
        self.assertEqual(registry.summary(self.db)[0]['indexes'],1)
        spec=scope.validate(self.db,dict(city=CITY,seed=INDEX,onlySeed=True))
        self.assertEqual(scope.seed_row(self.db,spec,set())['id'],ident)
        with self.assertRaises(ValueError):
            scope.validate(self.db,dict(city=CITY,seed=INDEX+'/other'))
        self.assertEqual(json.loads(self.db.execute('SELECT hosts FROM authorities').fetchone()[0]),[HOST])
        self.case.poll(ident,REGISTER,'text/html')
        rows={r['url']:r for r in self.db.execute('SELECT * FROM sources')}
        link=rows['https://publisher.test/files/a.pdf']
        self.assertEqual(link['status'],'ready')
        self.assertEqual(rows['https://elsewhere.test/b.pdf']['status'],'check')
        self.assertEqual(rows['https://publisher.test/more']['status'],'check')
        self.assertEqual(registry.request_hosts(self.db,link,[HOST]),['publisher.test'])
        self.case.poll(link['id'],fixture())
        self.assertIsNone(attribution.publisher(self.db,L.get(self.db,'items',1)))
        registry.change(self.db,dict(action='pause',city=CITY,id=ident))
        self.assertEqual(registry.summary(self.db)[0]['indexes'],0)
        self.assertIsNone(scope.seed_row(self.db,spec,set()))
        with self.assertRaises(ValueError):
            scope.validate(self.db,dict(city=CITY,seed=INDEX))
        self.assertEqual(registry.request_hosts(self.db,link,[HOST]),['publisher.test'])
        registry.change(self.db,dict(action='resume',city=CITY,id=ident))
        self.assertEqual(registry.summary(self.db)[0]['indexes'],1)
        with self.assertRaises(ValueError):
            registry.change(self.db,APPROVAL)

    def test_reject_unsafe_and_unverified(self):
        for change in [dict(confirmed=False),dict(evidence=' '),dict(city='Other city'),dict(kind='json'),
                       dict(relation='unknown'),dict(family='unknown')]+[dict(url=u) for u in
                ('http://publisher.test/list','https://127.0.0.1/','https://a.local/','https://localhost/',
                 'https://user@publisher.test/list',INDEX+'#foo',INDEX+'?token=abc',INDEX+'.pdf')]:
            with self.subTest(change=change),self.assertRaises(ValueError):
                registry.change(self.db,{**APPROVAL,**change})
        self.assertFalse(self.db.execute('SELECT 1 FROM sources').fetchone())

    def test_existing_address_and_history(self):
        ident=self.case.route('file',INDEX+'.pdf',{'pointer':'original'})
        approval=dict(APPROVAL,kind='file',title='2025 minutes',url=INDEX+'.pdf')
        self.assertEqual(registry.change(self.db,approval)['id'],ident)
        self.assertEqual(json.loads(L.get(self.db,'sources',ident)['proof'])['pointer'],'original')
        for i in range(21):
            self.case.route('file',INDEX+str(i)+'.pdf')
        q=dict(city=CITY,host='publisher.test')
        page=registry.addresses(self.db,q)
        self.assertEqual((page['total'],len(page['items'])),(22,20))
        self.assertEqual(len(registry.addresses(self.db,dict(q,offset=20))['items']),2)
        row=registry.addresses(self.db,dict(q,search='Minutes'))['items'][0]
        self.assertEqual(row['approval']['evidence'],APPROVAL['evidence'])
        self.assertEqual([(lane,r['id']) for lane,r in scope.candidates(self.db,
            scope.validate(self.db,dict(city=CITY,lanes=['file'])),{},set())],[('file',ident)])
        with self.db:
            self.db.execute("INSERT INTO authorities VALUES('Other',2,'','','[]','{}',0,0)")
        with self.assertRaises(ValueError):
            registry.change(self.db,dict(action='pause',city='Other',id=ident))
        self.assertEqual(L.get(self.db,'sources',ident)['status'],'ready')
