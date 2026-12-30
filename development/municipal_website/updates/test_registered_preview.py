"""Local, synthetic regression of the protected bridge. No service or model calls."""
from copy import deepcopy
from contextlib import closing, nullcontext
import sqlite3
import tempfile
from pathlib import Path
import unittest
from unittest.mock import patch

import registered_preview as preview
import registered_answers as answers
import inputs
import private_unified
from municipal_research import ledger,registered_actions as ra


def packet():
    source=dict(kind="source",sha="a"*64,grant="g",rights={k:True for k in ra.RIGHTS})
    action=dict(register_id="a1",revision="v",subject="meeting",content="Conditional action",
                requirements={"p1":[],"p2":["p1"]},evidence_ids=["p1","p2"],limitations_by_passage={},
                proof=[dict(page=i,id="p"+str(i),original="דוגמה",english_quote="Example") for i in [1,2]],
                regions={"p1":[[1]],"p2":[[2]]})
    source.update(doc=preview.knowledge.doc(source["sha"]))
    data=dict(source=dict(doc=source["doc"],pages=2),coverage=dict(missing=["2.unread"]),
              verification=dict(human_review=False),meeting="2024-01-03")
    approved=dict(register="register",chain="chain",question="מה אישרה הוועדה?",evidence=["p2"],
                  actions={"a1":"v"},copy=dict(topic="הצבת ספסלים",reason="recorded action",
                  limits="אין מועד ביצוע",headline="הוועדה אישרה",event="ניתן אישור",answer="אושר בתנאי"))
    return source,data,approved,{"a1":action}


class Registered(unittest.TestCase):
    def setUp(self):
        self.a=packet()
        self.tmp=tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.root=Path(self.tmp.name).resolve()
        def fake(folder,src,n,*uses):
            return b"",dict(sha=src["sha"],physical=n,image="image"+str(n),renderer="fixture")
        self.render=patch.object(ra.evidence,"render",side_effect=fake)
        self.render.start()
        self.addCleanup(self.render.stop)
        self.snap,self.scope,self.layer,self.records=ra.project(self.root,[self.a],"parent")
        self.base=dict(issues=[],questions=[],menu_questions=[],events={},source_copies={},source_formats={})

    def test_live_read_sees_only_committed_rows_and_wal_commits(self):
        for journal in ("delete","wal"):
            p=self.root/(journal+".sqlite3")
            with self.subTest(journal=journal),closing(sqlite3.connect(p)) as writer, \
                    patch.object(inputs,"FILES",(p,)):
                self.assertEqual(writer.execute("pragma journal_mode="+journal).fetchone()[0],journal)
                writer.execute("create table grants(active integer)")
                writer.execute("insert into grants values(1)")
                writer.commit()
                before=inputs.live_epoch()
                writer.execute("update grants set active=0")
                with self.assertRaisesRegex(ValueError,"Uncheckpointed"):
                    inputs.checkpoint()
                with inputs.live_reader(p) as snapshot:
                    self.assertEqual(snapshot.execute("select * from grants").fetchall(),[(1,)])
                    with self.assertRaises(sqlite3.OperationalError):
                        snapshot.execute("update grants set active=1")
                    if journal=="wal":
                        writer.commit()
                        self.assertEqual(snapshot.execute("select * from grants").fetchall(),[(1,)])
                writer.commit()
                self.assertNotEqual(inputs.live_epoch(),before)
                with inputs.live_reader(p) as fresh:
                    self.assertEqual(fresh.execute("select * from grants").fetchall(),[(0,)])

    def test_revised_case_requires_unchanged_parent_and_no_chaining(self):
        child=self.root/"revised"
        child.mkdir(mode=0o700)
        grants=self.root/"permissions.json"
        marker=child/"review-case.json"
        for file in (grants,marker):
            file.touch(mode=0o600)
        original={"one":{"withdrawn":False}}
        grants.write_text(preview.encode(original))
        marker.write_text(preview.encode(dict(case=str(self.root),permissions=ra.digest(original))))
        self.assertEqual(ra.review_base(child),self.root)
        grants.write_text(preview.encode({"one":{"withdrawn":True}}))
        with self.assertRaisesRegex(ValueError,"prior case"):
            ra.review_base(child)
        grants.write_text(preview.encode(original))
        (self.root/"review-case.json").touch(mode=0o600)
        with self.assertRaisesRegex(ValueError,"prior case"):
            ra.review_base(child)

    def test_owner_views_are_pinned_together_and_changed_inventory_stops_processing(self):
        import workflow
        files=(self.root/"originals.sqlite3",self.root/"collection.sqlite3")
        for p in files:
            with closing(sqlite3.connect(p)) as db:
                db.execute("pragma journal_mode=wal")
                db.execute("create table grants(active integer)")
                db.execute("insert into grants values(1)")
                db.commit()
        with patch.object(inputs,"FILES",files),closing(sqlite3.connect(files[1])) as writer:
            with inputs.owner_snapshot() as (dbs,epoch):
                writer.execute("update grants set active=0")
                writer.commit()
                self.assertEqual([c.execute("select * from grants").fetchall() for c in dbs],[[(1,)],[(1,)]])
                self.assertIsNone(inputs.pinned_epoch(files,epoch))
            with inputs.ro(files[1]) as current:
                self.assertEqual(current.execute("select * from grants").fetchall(),[(0,)])
            self.assertNotEqual(inputs.live_epoch(),epoch)
        values=({"doc":{"allowed":True}},{"city":"city"},["hold"])
        with patch.object(workflow,"checkpoint",return_value=[2]), \
             patch.object(workflow,"owner_snapshot",return_value=nullcontext(([],[2]))), \
             patch.object(workflow,"pinned_epoch",return_value=[2]) as pin, \
             patch.object(workflow,"observe",return_value=(*values,[2])) as observe:
            self.assertEqual(workflow.current_inventory(*values,[2]),[2])
            observe.assert_not_called()
            self.assertEqual(workflow.current_inventory(*values,[1]),[2])
            pin.return_value=None
            with self.assertRaisesRegex(ValueError,"during recheck"):
                workflow.current_inventory(*values,[1])
            pin.return_value=[2]
            for i,change in enumerate(({"doc":{"allowed":False}},{"city":"other"},[])):
                fresh=list(values)
                fresh[i]=change
                observe.return_value=(*fresh,[2])
                with self.assertRaisesRegex(ValueError,"Stale inputs"):
                    workflow.current_inventory(*values,[1])

    def test_live_collection_writes_require_same_scoped_rows(self):
        import workflow
        with closing(sqlite3.connect(':memory:')) as db:
            db.execute('create table reviews(city, active)')
            db.execute("insert into reviews values('A', 1)")
            reader=workflow.CollectionReads(db)
            self.assertEqual(reader.execute('select active from reviews where city=?',('A',)).fetchall(),[(1,)])
            self.assertEqual(list(reader.cursor().execute("select active from reviews where city='B'")),[])
            db.execute("insert into reviews values('C', 1)")
            self.assertTrue(reader.matches(db))
            db.execute("insert into reviews values('B', 0)")
            self.assertFalse(reader.matches(db))
            db.execute("delete from reviews where city='B'")
            db.execute("update reviews set active=0 where city='A'")
            self.assertFalse(reader.matches(db))

    def test_compare_again_after_concurrent_unrelated_writes(self):
        import workflow
        state=[0]*18
        next_state=list(state)
        next_state[4]=1
        values=({'doc':1},{},[])
        with closing(sqlite3.connect(':memory:')) as db:
            db.execute('create table grants(allowed)')
            db.execute('insert into grants values(1)')
            def observe(path,*,snapshot):
                for source in snapshot[0][1:3]:
                    self.assertEqual(source.execute('select allowed from grants').fetchall(),[(1,)])
                return *values,state
            def snapshot():
                return nullcontext(([db]*6,state))
            def read_pair():
                return [snapshot(),nullcontext(([db]*6,next_state))]
            with patch.object(workflow,'observe',side_effect=observe), patch.object(
                    workflow,'owner_snapshot',side_effect=read_pair()),patch.object(
                    workflow,'pinned_epoch',side_effect=[None,next_state]):
                self.assertEqual(workflow.current_inventory(*values,[]),next_state)
            def changed(*args):
                db.execute('update grants set allowed=0')
            with patch.object(workflow,'observe',side_effect=observe), patch.object(
                    workflow,'owner_snapshot',side_effect=read_pair()),patch.object(
                    workflow,'pinned_epoch',side_effect=changed):
                with self.assertRaisesRegex(ValueError,'Stale inputs'):
                    workflow.current_inventory(*values,[])

    def test_pending_rollback_journal_does_not_revoke_a_pinned_snapshot(self):
        p=self.root/"source.sqlite3"
        with closing(sqlite3.connect(p)) as writer:
            writer.execute("pragma journal_mode=delete")
            writer.execute("create table source(active integer)")
            writer.execute("insert into source values(1)")
            writer.commit()
            with inputs.owner_snapshot((p,)) as (dbs,epoch):
                writer.execute("update source set active=0")
                self.assertNotEqual(inputs.live_epoch((p,)),epoch)
                self.assertEqual(dbs[0].execute("select active from source").fetchone()[0],1)
                self.assertIsNotNone(inputs.pinned_epoch((p,),epoch))
            writer.commit()
            with inputs.owner_snapshot((p,)) as (dbs,fresh):
                self.assertNotEqual(epoch,fresh)
                self.assertEqual(dbs[0].execute("select active from source").fetchone()[0],0)

    def test_read_attempts_leave_time_for_commits_and_remain_bounded(self):
        now=[0.]
        def advance(seconds):
            now[0]+=seconds
        with patch.object(inputs,"monotonic",side_effect=lambda:now[0]), \
             patch.object(inputs,"sleep",side_effect=advance) as pause:
            attempts=inputs.read_attempts()
            next(attempts)
            pause.assert_not_called()
            self.assertEqual(len(list(attempts)),11)
            self.assertTrue(1<now[0]<=2)
            attempts=inputs.read_attempts()
            next(attempts)
            now[0]+=1.99
            self.assertEqual(list(attempts),[])

    def test_live_change_rechecks_each_source_and_keeps_static_files_pinned(self):
        root=self.root
        parent=root/"parent"
        (parent/"site/resident").mkdir(parents=True)
        (root/"edition").mkdir()
        database=root/"upstream.sqlite3"
        for p in [database,parent/"release.json",root/"preview.json",root/"permissions.json",root/"research.sqlite3",
                  *(parent/"site/resident"/f for f in preview.FILES[:2]),*(root/"edition"/f for f in preview.FILES)]:
            p.touch()
        names=["one","two"]
        source={}
        for name in names:
            folder=root/name
            folder.mkdir()
            original=root/(name+".pdf")
            original.touch()
            source[name]=dict(path=str(original),grant="active")
            plan=dict(task=ra.document.TASK,inputs=dict(paths=dict(corpus=str(database)),doc=name),
                      work=str(folder),original=name,code={})
            (folder/"plan.json").write_text(preview.encode(plan))
        with patch.object(ra.document,"observed",side_effect=lambda paths,n,*args:source[n]) as observe, \
                patch.object(preview,"verify",side_effect=AssertionError("Unexpected replay")):
            racing=ra.brief.desk.scope.SourceCommit("changed")
            observe.side_effect=[racing,source["one"],source["two"]]
            active=preview.guard(root,parent,dict(edition="edition",briefs=names))
            self.assertEqual(observe.call_count,3)
            observe.side_effect=lambda paths,n,*args:source[n]
            self.assertTrue(active())
            observe.reset_mock()
            self.assertTrue(active())
            observe.assert_not_called()
            database.write_bytes(b"unrelated commit")
            self.assertTrue(active())
            self.assertEqual(observe.call_count,2)
            observe.side_effect=[racing,source["one"],source["two"]]
            database.write_bytes(b"other burst")
            self.assertTrue(active())
            observe.side_effect=lambda paths,n,*args:source[n]
            source["one"]["grant"]="withdrawn"
            database.write_bytes(b"withdrawal")
            self.assertFalse(active())
            source["one"]["grant"]="active"
            database.write_bytes(b"restored")
            self.assertTrue(active())
            (root/"permissions.json").write_bytes(b"changed evidence")
            self.assertFalse(active())

    def test_sealed_input_can_repeat_a_raced_read_only(self):
        folder=self.root/"one"
        folder.mkdir()
        (folder/"plan.json").write_text(preview.encode(dict(task=ra.document.TASK)))
        race=ra.brief.desk.scope.SourceCommit("overlap")
        with patch.object(ra,"document_inputs",side_effect=[race,ValueError("revoked")]) as read:
            with self.assertRaisesRegex(ValueError,"revoked"):
                ra.inputs(self.root,folder,"parent")
            self.assertEqual(read.call_count,2)
        with patch.object(ra,"document_inputs",side_effect=ValueError("revoked")) as read:
            with self.assertRaisesRegex(ValueError,"revoked"):
                ra.inputs(self.root,folder,"parent")
            read.assert_called_once_with(folder)
        with patch.object(ra,"document_inputs",side_effect=race) as read:
            with self.assertRaises(ra.brief.desk.scope.SourceCommit):
                ra.inputs(self.root,folder,"parent")
            self.assertEqual(read.call_count,2)

    def test_retains_context_and_rejects_tampering(self):
        layer=self.layer
        self.assertEqual(layer["verification"],"partial")
        self.assertEqual(len(layer["requires"]),2)
        self.assertEqual(sum(map(len,layer["requires"].values())),1)
        for change in ("revision","qualifications","reference","context"):
            x=deepcopy(layer)
            obj=next(iter(x["objects"].values()))
            if change=="revision":
                obj["value"]="other"
            elif change=="qualifications":
                obj["qualification_reviews"]={}
            elif change=="context":
                x["requires"][obj["support"][0]]=["absent"]
            else:
                obj["evidence"][0]["physical"]=3
            with self.assertRaises(ValueError):
                ledger.validate_evidence(x)

    def test_offline_selection_keeps_whole_answers_limits_and_separate_sources(self):
        cards=[(str(n),dict(question="question "+str(n),text="א"*820+str(n),
                            limits="scope "+str(n),sources=[dict(sha=str(n))])) for n in (1,2)]
        with patch.object(answers.answers,"lease",return_value=30), \
                patch.object(answers.answers,"chat",return_value=dict(references=[2,1])) as model:
            offered,refs,_=answers.select(" question 2 ",cards)
            model.assert_not_called()
            self.assertEqual((offered,refs),([cards[1]],[1]))
            offered,refs,_=answers.select("paraphrase",cards)
            result=[answers.statement(offered[r-1],r) for r in refs]
            self.assertEqual([s["sources"] for s in result],[c["sources"] for _,c in reversed(cards)])
            self.assertEqual(result[0]["quote"],cards[1][1]["text"])
            self.assertEqual(result[0]["text"],cards[1][1]["text"]+"\n\nscope 2")
            self.assertEqual(len(model.call_args.args[1]["passages"]),2)
            for invalid in ([0],[True],[3],"1",None):
                model.return_value=dict(references=invalid)
                with self.assertRaisesRegex(ValueError,"Unknown saved-answer"):
                    answers.select("query",cards)
            model.return_value=dict(references=[])
            self.assertFalse(answers.select("unrelated",cards)[1])
            cards[0][1]["text"]="X"*4000
            self.assertEqual(answers.select("query",cards)[0],[cards[1]])

    def test_offline_revocation_while_selecting_blocks_answer(self):
        app=answers.LocalAnswers.__new__(answers.LocalAnswers)
        app.models={"checked":True}
        app.cards={"s":("id",dict(question="saved"))}
        checks=iter([True,True,False])
        app.allowed=lambda:next(checks)
        with patch.object(answers,"models",return_value=app.models), \
                self.assertRaisesRegex(ValueError,"Changed evidence"):
            app.ask("saved")

    def test_offline_context_requires_a_reviewed_group_and_retains_separate_sources(self):
        cards=[(str(n),dict(question=str(n),text="passage "+str(n),issue_group=g,
                             limits="limit",sources=[n])) for n,g in enumerate(("one",None,"one",None))]
        rows=answers.assemble(cards,[3])
        self.assertEqual([(r["reference"],r["sources"],r["match"]) for r in rows],
                         [(3,[2],"selected"),(1,[0],"related context")])
        self.assertEqual(len(answers.assemble(cards,[1,3])),2)
        self.assertEqual(len(answers.assemble(cards,[2])),1)
        self.assertEqual(answers.assemble(cards,[]),[])

    def test_idempotent_intake_and_revocation(self):
        preview.case_ledger(self.root,True)
        with patch.object(ra,"inputs",return_value=self.a):
            args=self.root,[self.root/"one"],"parent"
            self.assertEqual(ra.ingest(*args,write=True),ra.ingest(*args,write=True))
            with ledger.db(self.root,True) as db:
                self.assertEqual(db.execute("select count(*) from revisions").fetchone()[0],1)
                db.execute("update findings set data='{}'")
            with self.assertRaises(ValueError):
                ra.ingest(*args)

    def test_case_ledger_checks_privacy_before_opening(self):
        with self.assertRaises(FileNotFoundError):
            preview.case_ledger(self.root,False)
        db=preview.case_ledger(self.root,True)
        self.assertFalse(db.stat().st_mode & 0o077)
        db.chmod(0o644)
        with self.assertRaises(ValueError):
            preview.case_ledger(self.root,True)

    def test_same_selection_reverifies_before_reusing_existing_edition(self):
        parent=self.root/"parent"
        parent.mkdir()
        (parent/"release.json").write_text("{}")
        saved=self.root/"preview.json"
        saved.write_text('{"briefs":["first"]}')
        saved.chmod(0o600)
        with patch("compare.inspect"), patch("reader.access_guard",return_value=lambda:True), \
                patch.object(preview.knowledge,"prepare",side_effect=AssertionError("rebuilt")), \
                patch.object(preview,"verify",return_value=({"edition":"old"},None,None)) as verified:
            identity=preview.sha(parent/"release.json")
            self.assertEqual(preview.build(self.root,parent,["first"]),{"edition":"old"})
            verified.assert_called_once_with(self.root,parent,identity)
            with self.assertRaisesRegex(ValueError,"another proposal"):
                preview.build(self.root,parent,["second"])
            verified.side_effect=ValueError("withdrawn")
            with self.assertRaisesRegex(ValueError,"withdrawn"):
                preview.build(self.root,parent,["first"])

    def test_held_source_cannot_be_used(self):
        graph=self.layer["objects"]
        base,placement=preview.placement(self.base,graph)
        bank=deepcopy(self.snap["objects"])
        h=self.a[0]["sha"]
        base["source_formats"][self.a[0]["doc"]]="application/pdf"
        out,projected,held=preview.knowledge.website(base,graph,placement,bank)
        self.assertEqual((len(out["questions"]),len(projected),held),(1,2,[]))
        self.assertEqual(out["source_formats"],base["source_formats"])
        complete,mapping,holds=preview.knowledge.website(base,graph,placement,bank,include_limits=True)
        self.assertEqual((mapping,holds),(projected,held))
        old,=out["questions"]
        new,=complete["questions"]
        self.assertEqual(old["answer"],self.a[2]["copy"]["answer"])
        card=answers.statement(("one",dict(text=old["answer"],limits=self.a[2]["copy"]["limits"])),1)
        self.assertEqual(new["answer"],"אושר בתנאי\n\nאין מועד ביצוע")
        self.assertEqual(new["answer"],new["parts"][0]["text"])
        self.assertEqual(new["answer"],card["text"])
        self.assertEqual(old["citations"],new["citations"])
        self.assertEqual(old["parts"][0]["sources"],new["parts"][0]["sources"])
        with self.assertRaises(ValueError):
            preview.placement(out,graph)
        bank[h]["withdrawn"]=True
        _,visible,held=preview.knowledge.website(base,graph,placement,bank)
        self.assertFalse(visible)
        self.assertEqual(len(held),2)
        answer=next(k for k,x in graph.items() if x["kind"]=="answer")
        with self.assertRaises(ValueError):
            answers.material(self.root,self.root,bank,self.layer,answer)

    def test_unverified_action_does_not_enter(self):
        self.a[2]["evidence"]=["other"]
        with self.assertRaises(ValueError):
            ra.project(self.root,[self.a],"parent")

    def test_new_citation_requires_both_current_grants(self):
        import admission
        src=self.a[0]
        h,d=src["sha"],src["doc"]
        record=dict(sha=h,review="signed",permissions=admission.CAPABILITIES,url="publisher")
        m=dict(citations={d:h},preview_admissions={d:record})
        src.update(collection="signed")
        with patch.object(admission,"verify_selection") as live,patch.object(admission,"original") as raw:
            with self.assertRaises(ValueError):
                preview.citation(self.base,m,src)
            src["rights"]["publication"]=False
            for change in (dict(collection="x"),dict(rights=dict(src["rights"],research=False)),
                           dict(rights=dict(src["rights"],reviewed_document=True))):
                with self.assertRaises(ValueError):
                    preview.citation(self.base,m,dict(src,**change))
            self.assertEqual(self.base["source_copies"],{})
            preview.citation(self.base,m,src)
            raw.assert_called_once_with(d,h,"publisher")
            self.assertEqual(self.base["source_copies"],{h:d})
            self.assertEqual(self.base["source_formats"],{d:"application/pdf"})
            self.assertFalse(record["permissions"]["answer_evidence"])
            live.side_effect=ValueError("revocation")
            with self.assertRaisesRegex(ValueError,"revocation"):
                preview.citation(self.base,m,src)

    def test_racing_original_is_reread_without_retrying_a_denial(self):
        import admission
        path=self.root/"source.pdf"
        with patch.object(inputs,"live_epoch",return_value=[2]), \
             patch.object(admission,"_read_original",side_effect=[
                 (path,(),[1]),(path,(),[2]),ValueError("withdrawn")
             ]) as source:
            self.assertEqual(admission.original("doc","sha"),path)
            self.assertEqual(source.call_count,2)
            with self.assertRaisesRegex(ValueError,"withdrawn"):
                admission.original("doc","sha")
            self.assertEqual(source.call_count,3)
        with patch.object(inputs,"live_epoch",return_value=[2]), \
             patch.object(admission,"_read_original",return_value=(path,(),[1])) as source:
            with self.assertRaisesRegex(ValueError,"Archive changed"):
                admission.original("doc","sha")
            self.assertEqual(source.call_count,3)

    def test_private_withdrawal_in_wal_revokes_existing_preview(self):
        import reader,admission
        p=self.root/"updates.sqlite3"
        def verify(*_):
            with inputs.ro(p) as current:
                if not current.execute("select active from grants").fetchone()[0]:
                    raise ValueError("withdrawn")
        with closing(sqlite3.connect(p)) as db,patch.object(reader,"WORK",self.root), \
             patch.object(inputs,"FILES",()),patch.object(admission,"APPROVALS",self.root/"absent"), \
             patch.object(admission,"verify_selection",side_effect=verify):
            db.execute("pragma journal_mode=wal")
            db.execute("create table grants(active integer)")
            db.execute("insert into grants values(1)")
            db.commit()
            guard=reader.access_guard(dict(preview_admissions={"doc":{}}))
            self.assertTrue(guard())
            db.execute("update grants set active=0")
            self.assertTrue(guard())
            db.commit()
            self.assertFalse(guard())

    def test_changed_database_requires_fresh_rights(self):
        import reader,admission
        m=dict(preview_admissions={"a":{}},preview_origin={"retained_manifest":"prior"})
        with patch.object(reader,"checkpoint",return_value=[1]) as epoch,patch.object(reader,"stamp",return_value=1),\
             patch.object(reader,"current_sources",side_effect=lambda _:epoch.return_value) as verify,\
             patch.object(admission,"verify_selection") as selection:
            guard=reader.access_guard(m)
            self.assertTrue(guard() and guard())
            self.assertEqual(verify.call_count,1)
            epoch.return_value=[2]
            self.assertTrue(guard())
            self.assertEqual(verify.call_count,2)
            epoch.return_value=[3]
            selection.side_effect=ValueError("withdrawn")
            self.assertFalse(guard())
            selection.side_effect=None
            verify.side_effect=ValueError("stale")
            self.assertFalse(guard())

    def test_points_have_their_own_support_and_do_not_turn_aliases_into_facts(self):
        self.assertEqual(ra.brief.STAGES,ra.contracts.STAGES)
        fact=dict(kind="fact",title="בדיקת בטיחות",value="אושרה בדיקת בטיחות ברחוב",
                  actor="ועדה",stage="authorization",outcome="אישור",target="",limits="",passages=["p1"])
        edge=dict(fact,kind="relation",target="צוות הבדיקה",passages=["p1","p2"],limits="אין הוכחת ביצוע")
        condition=dict(fact,kind="condition",value="בכפוף לבדיקה",passages=["p2"])
        self.a[2]["knowledge"]=dict(points=[fact,edge,condition],aliases=["מעבר הולכי רגל"])
        snap,_,layer,_=ra.project(self.root,[self.a],"parent")
        objs=layer["objects"]
        find=lambda kind: next(x for x in objs.values() if x["kind"]==kind)
        self.assertEqual(len(find("condition")["support"]),2)
        self.assertEqual(len(find("fact")["support"]),1)
        self.assertEqual(find("relation")["entity"],fact["actor"])
        self.assertEqual(find("relation")["target"],edge["target"])
        self.assertEqual(set(find("answer")["claims"]),{k for k,x in objs.items()
                          if x["kind"] not in ("alias","answer","event_copy")})
        edge["passages"]=["p1","other"]
        with self.assertRaisesRegex(ValueError,"Unregistered knowledge"):
            ra.project(self.root,[self.a],"parent")

    def test_route_requires_unique_subject_and_does_not_resolve_ties(self):
        import sqlite3
        db=sqlite3.connect(":memory:")
        self.addCleanup(db.close)
        db.executescript(preview.knowledge.SQL)
        def add(subject):
            db.execute("insert into knowledge_objects values(?,?,?,?,?,?)",
                (subject,"rev","fact",subject,"",preview.encode(dict(kind="fact",title="בדיקת בטיחות בכביש",
                    value="השאלה לא עסקה במועד הקמת אצטדיון"))))
        add("one")
        query="מתי אושרה בדיקת הבטיחות?"
        self.assertEqual(preview.knowledge.routes(db,query),{"one"})
        self.assertEqual(preview.knowledge.routes(db,"מתי ייבנו גשרים?"),set())
        self.assertEqual(preview.knowledge.routes(db,"מה מועד הקמת אצטדיון?"),set())
        self.assertEqual(preview.knowledge.routes(db,"בדיקת בטיחות מועד הקמת מרכז הקונגרסים"),set())
        add("two")
        self.assertEqual(2,len(preview.knowledge.routes(db,query)))
        db.commit()
        with patch.object(preview.knowledge,"ro",return_value=db):
            self.assertFalse(preview.knowledge.retrieve(self.root,self.root,{},query))

    def test_joint_discovery_keeps_distinct_accounts_permissions_and_dates(self):
        second=deepcopy(self.a)
        src,data,proposal,actions=second
        h1,h2=self.a[0]["sha"],"b"*64
        src.update(sha=h2,doc=preview.knowledge.doc(h2),grant="other")
        data.update(meeting="2024-01-06")
        proposal.update(question="מה קבעה הוועדה בהמשך?",actions={"a2":"v"})
        proposal["copy"]["topic"]="בדיקת הצבת ספסלים"
        actions["a2"]=dict(actions.pop("a1"),register_id="a2")
        a=dict(assessment="same_issue",reviewer="one",reason="common project",support={h1:["p1"],h2:["p2"]})
        link=dict(members={h1:ra.digest(self.a[2]),h2:ra.digest(proposal)},readings=[a,dict(a,reviewer="two")])
        self.a[0]["topic_review"]=src["topic_review"]=link
        snap,_,layer,_=ra.project(self.root,[self.a,second],"parent")
        base,placements=preview.placement(self.base,layer["objects"])
        out,mapping,held=preview.knowledge.website(base,layer["objects"],placements,snap["objects"])
        self.assertEqual((len(base["issues"]),len(set(placements.values())),len(mapping),held),(1,1,4,[]))
        events=[out["events"][e] for e in base["issues"][0]["history_stages"]]
        self.assertEqual([(e["source"]["sha"],e["seq"]) for e in events],[(h1,1),(h2,2)])
        self.assertEqual({tuple(q["citations"]) for q in out["questions"]},{(e["id"],) for e in events})
        for change in (dict(reviewer="one"),dict(assessment="separate"),dict(support={h1:["xxx"],h2:["p1"]})):
            link["readings"][1]=dict(a,reviewer="two")
            link["readings"][1].update(change)
            with self.assertRaises(ValueError):
                ra.project(self.root,[self.a,second],"parent")
        link["readings"][1]=dict(a,reviewer="two")
        proposal["question"]="מה השתנה?"
        with self.assertRaises(ValueError):
            ra.project(self.root,[self.a,second],"parent")

    def test_local_only(self):
        for service in ("https://www.govmap.gov.il","https://www.govmap.gov.il/api/search-service/autocomplete"):
            self.assertEqual(private_unified.local_policy("Content-Security-Policy","script-src 'self' "+service+";"),
                             "script-src 'self';")
        with patch.object(answers.vectors,"API","https://example.invalid/api/"):
            with self.assertRaises(ValueError):
                answers.models()
