"""Dedicated synthetic harness. No verification override or fixture flag in the normal launcher."""
from pathlib import Path
import json
import os
import shutil
import sys
import sqlite3
from contextlib import closing
from tempfile import TemporaryDirectory
import inputs

REAL=inputs.DOCS/'runs/website-updates'
EVIDENCE=REAL/'phase5c1'
RUN=os.environ.get('WEBSITE_FIXTURE_RUN','integration')
if not RUN.isalnum():
    raise ValueError('Use a simple verification run name')
OUTPUT=REAL/'phase5c3'/RUN
TEST=REAL.parent/'decision-5c3-verification'/RUN
from desk_fixtures import fixtures,reference
RECOVERY=RUN.startswith('recovery')
EXPORT=fixtures()['recovery' if RECOVERY else 'ordinary']
SOURCE=EXPORT.parents[2]
FIXTURES=SOURCE.parent
REF=reference(EXPORT)
if __name__=='__main__':
    os.umask(0o077)
    inputs.WORK=TEST
from inputs import WORK, check, digest, encode, read, sha, ro
import decision_import as di
import workflow
import admission
import edition
import reader
sys.path.insert(0,str(inputs.HERE))
import server


class Fixture(di.Register):
    synthetic=True

    def __init__(self):
        check(WORK==TEST==TEST.resolve() and WORK!=REAL and di.WORK==WORK and workflow.WORK==WORK
              and edition.WORK==WORK and reader.WORK==WORK and admission.WORK==WORK,'Isolated workspace required')
        self.doc=REF['doc']
        self.publisher=dict(sha256=REF['sha'],mime='application/pdf',urls=['https://example.invalid/committee.pdf'])

    def load(self,ref):
        check(ref==REF,'Only the supplied synthetic transfer is permitted')
        return super().load(ref)

    def original(self,ref):
        check(ref==REF,'Unexpected test identity')
        return SOURCE/'sources/synthetic.pdf'

    def watch(self,ref):
        return [SOURCE/'decision-selections'/self.selection_key(ref),SOURCE/'database/corpus.sqlite3',
                SOURCE/'collection.sqlite3',SOURCE/'history.sqlite3',SOURCE/'pilot.sqlite3']

    def history(self,base):
        h=super().history(base)
        check(self.doc not in h.publishers,'Synthetic source leaked into parent')
        h.publishers[self.doc]=self.publisher
        h.citations[self.doc]=REF['sha']
        return h

    def supplement(self,history):
        return dict(doc=self.doc,publisher=self.publisher,stage=self.stage)

    def stage(self,root):
        check(root.is_relative_to(WORK/'candidates') and sha(self.original(REF))==REF['sha'],'Unsafe test catalogue')
        pubs=read(root/'publishers.json')
        title='הדגמה סינתטית בלבד – פרוטוקול ועדה 007'
        with TemporaryDirectory(dir=WORK) as temp:
            folder=Path(temp)
            shutil.copyfile(self.original(REF),folder/(REF['sha']+'.pdf'))
            (folder/'sources.json').write_text(encode([dict(sha256=REF['sha'],title=title,format='pdf',
                                                          url=self.publisher['urls'][0])]))
            edition.build_resident.add_verified_sources(folder,root,pubs,dict(required_source_sha256=[],
                catalog_ids=[],approved_additional_catalog_ids=[self.doc]),reproducible=True)
        (root/'publishers.json').write_text(encode(pubs))
        meta=encode(dict(catalog_title=title,catalog_date='2025-01-01',catalog_date_role='meeting'))
        with closing(sqlite3.connect(root/'corpus.sqlite3')) as db,db:
            db.execute('update documents set retrieval_status=?, metadata_json=? where id=?',(admission.STATUS,meta,self.doc))
            db.execute('insert into pages values(?,?,?)',(self.doc,1,''))
        with closing(sqlite3.connect(root/'research.sqlite3')) as db,db:
            db.execute('insert into documents values(?,?,?)',(self.doc,REF['sha'],meta))

    def test_catalogue(self,m):
        check(m['synthetic'] and m['citations'][self.doc]==REF['sha'] and
              all(b['identity']['source']==REF['sha'] for b in m['decision_admissions'].values()),'Wrong fixture')
        return {self.doc:REF['sha']}


def same_example(current):
    # Compare reviewed source and actions. Topics are now derived from the subject.
    path=REAL.parent/'decision-5c1-synthetic/work/exports/869aa75e1d5d49f0511c250057edeee606c90b4f00e416ef32ec8acad846cfab.json'
    check(sha(path)==path.stem,'Changed historical fixture')
    prior=read(path)
    check(current['synthetic'] and current['verification']['evidence_review']==2 and
          current['source']['sha256']==prior['source']['sha256'] and
          current['source']['physical_pages']==prior['source']['physical_pages'] and
          current['meeting']==dict(prior['meeting'],authority_proof=current['meeting']['authority_proof']) and
          len(current['decisions'])==len(prior['decisions']) and
          all(dict(old,revision=new['revision'],scope='authorization',operative=new['operative'],
                   topics=[old['subject']])==new and len(new['operative'])==len(new['proof'])
              for old,new in zip(prior['decisions'],current['decisions'])), 'Needs new independent source review')


def init():
    current=Fixture().load(REF)
    check(bool(current.recovery)==RECOVERY,'Unexpected history')
    same_example(current)
    OUTPUT.mkdir(mode=0o700,parents=True,exist_ok=True)
    WORK.mkdir(mode=0o700,parents=True,exist_ok=True)
    check(not (WORK/'updates.sqlite3').exists(),'Existing verification workspace')
    with ro(REAL/'updates.sqlite3') as source,closing(sqlite3.connect(WORK/'updates.sqlite3')) as target:
        source.backup(target)
    data=di.latest()
    check(data['candidate']['manifest']=='22da680b5bff96b0161f310475dbd71228a416ae22a4de529b3d8c78a9be4a07',
          'A different website proposal is active')
    check(not read(Path(data['candidate']['path'])/'release.json').get('decision_admissions'),'Wrong baseline')
    return data


def packet(row,*,revision=False,pending=False):
    review=read(EVIDENCE/'review.json')
    saved=next(r for r in review['rows'] if r['id']==row['id'])
    check(review['sha256']==REF['sha'] and saved['pages']==row['identity']['pages'],'Wrong reviewed pages')
    original=saved['final']
    new=bool(original['condition'])
    copy=dict(title=original['revision_title'] if revision else original['title'],summary=original['summary'],
        conditions=[original['condition']] if new else [],qualifications=[],uncertainty=[],authority='ועדה 007',
        role='החלטת ועדה לדוגמה',outcome='אישור בתנאים' if new else 'אישור',date_role='מועד הישיבה',
        source_title='הדגמה סינתטית בלבד – פרוטוקול ועדה 007',identity_resolution='distinct',relationship=None,
        issue=None if pending else 'katzrin/test-funding' if new else 'katzrin/tenders-committee',
        new_issue=dict(title='הדגמה בלבד – בקשה 0411',status='אישור בכפוף למימון',why='',affected='',gap='')
                  if new and not pending else None)
    copy['issue_revision']=di.placement(di.History(di.latest()['candidate']),copy['issue'])
    return dict(identity=row['identity'],copy=copy,review=dict(binding=digest([row['identity'],copy]),
                author='Fixture author',independent='Independent AI source review',result=saved['result'],
                source_checked=True,evidence_sha256=sha(EVIDENCE/'review.json'),method='synthetic_ai',
                new_issue_approved=new and not pending))


def run(cmd):
    reg=Fixture()
    if cmd=='init':
        init()
        return
    reader.PORTS.update(retained=32251,candidate=32252)
    reader.private_unified.PORTS.update(retained=32255,candidate=32256)
    if cmd=='shadow':
        reader.PORTS['candidate']=32253
        reader.private_unified.PORTS['candidate']=32254
        folder,identity=sys.argv[2:]
        check(Path(folder).resolve().is_relative_to(TEST/'candidates'),'Outside test folder')
        reader.serve(Path(folder),'candidate',identity,register=reg)
        return
    if cmd=='worker':
        folder,name,identity=sys.argv[2:]
        reader.serve(Path(folder),name,identity,register=reg)
        return
    if cmd=='serve':
        server.ADDRESS=('127.0.0.1',32250)
        server.ORIGIN='http://127.0.0.1:32250'
        server.register=reg
        server.ENV['WEBSITE_FIXTURE_RUN']=RUN
        server.reader_command=[sys.executable,'-B','-u',__file__,'worker']
        def frozen(request):
            check(request is None,'Document actions disabled in the isolated fixture')
            result=di.latest()
            result['retained']=result['candidate']
            result['baseline']=result['candidate']['summary']
            return result
        server.scan=frozen
        server.parent=lambda:frozen(None)
        server.serve()
        return
    if cmd=='inspect':
        print(reg.inspect(REF,'Synthetic operator','Inspect only the supplied synthetic decisions'))
        return
    base=di.latest()['candidate']
    with ro(WORK/'updates.sqlite3') as db:
        rows=reg.rows(di.events(db),reg.history(base))
    if cmd=='fault':
        # Mutate a disposable readback copy at the last check. Never touch the Desk or its PDF.
        import decision_edition as builder
        from unittest.mock import patch
        from urllib.request import urlopen
        with ro(WORK/'updates.sqlite3') as db:
            log=di.events(db)
        selected=[row for row in rows if row['active']]
        check(len(selected)==2,'Run after both inclusions')
        before=sha(WORK/'updates.sqlite3')
        def preview():
            with urlopen('http://127.0.0.1:32256/api/resident-content') as response:
                return response.headers['X-Municipal-Edition'],response.read()
        prior=preview()
        if RECOVERY:
            from urllib.error import HTTPError
            marker=SOURCE/'work/.single-source'
            saved=marker.with_suffix('.offline')
            check(not saved.exists() and marker.read_text()==log[0]['recovery']['binding'],'Wrong fixture predecessor')
            marker.rename(saved)
            try:
                try:
                    reg.rows(log,reg.history(base))
                except ValueError as exc:
                    check('Predecessor' in str(exc),str(exc))
                else:
                    raise AssertionError('Unverifiable predecessor accepted')
                for port in (32252,32256):
                    for url in ('/api/resident-content','/context-api/corpus-source/'+REF['doc']):
                        try:
                            with urlopen(f'http://127.0.0.1:{port}'+url,timeout=10):
                                raise AssertionError('Stale recovery preview')
                        except HTTPError as e:
                            check(e.code==409,'Unexpected stale preview status')
                print('Unavailable predecessor blocked the prepared revision and both active previews, including PDF.')
            finally:
                saved.rename(marker)
            check(preview()==prior,'Restored proof failed revalidation')
        with TemporaryDirectory(dir=WORK/'candidates') as directory:
            test=Path(directory)
            pdf=test/'copy.pdf'
            shutil.copyfile(reg.original(REF),pdf)
            dest=test/'failed'
            history=reg.history(base)
            def changed():
                pdf.write_bytes(b'changed during build')
                reg.rows(log,history)
            with patch.object(reg,'original',return_value=pdf):
                entry=read(OUTPUT/'workflow.json')['F']
                active=reg.guard(read(Path(entry['folder'])/'release.json'),entry['manifest'])
                check(active(),'Valid approval not available')
                pdf.unlink()
                check(not active(),'Missing supporting original remained visible')
                shutil.copyfile(SOURCE/'sources/synthetic.pdf',pdf)
                check(active(),'Exact authorized original did not recover')
                print('Missing source blocked immediately. Matching bytes revalidated.')
                try:
                    builder.build(history,selected,dest,reg.supplement(history),changed)
                except ValueError as e:
                    check('Selection changed' in str(e),str(e))
                else:
                    raise AssertionError('Changed source was accepted')
            check(list(test.iterdir())==[pdf],'Interrupted candidate left behind')
        check(sha(WORK/'updates.sqlite3')==before and prior==preview(),'Last valid candidate changed')
        print('Final source check rejected the modified copy. No staging residue. Ledger and preview unchanged.',prior[0])
        return
    if cmd in ('prepare','revise','restore','pending'):
        for i in ([0,1] if cmd=='prepare' else [0]):
            reg.prepare(base,packet(rows[i],revision=cmd=='revise',pending=cmd=='pending'))
    else:
        raise ValueError('Unknown fixture operation')


if __name__=='__main__':
    run(sys.argv[1])
