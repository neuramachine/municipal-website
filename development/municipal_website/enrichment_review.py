"""Review only proposed search wording. Upstream decision judgments remain authoritative."""
from contextlib import closing
from hashlib import file_digest
import json
from pathlib import Path
import sqlite3
from tempfile import TemporaryDirectory
from zipfile import ZipFile

import enrichment as e
from enrichment import check, encode
import source_passages as sp


def proposal(db,k):
    row = db.execute('SELECT card FROM active WHERE k=? AND needed',(k,)).fetchone()
    wording = e.selected(db,k)
    check(row and wording,'missing wording or retired source')
    return dict(k=k,decision=json.loads(row[0]),wording=wording)


def packet(db,archive,output,limit):
    check(1<=limit<=1000,'invalid review limit')
    packets = []
    with ZipFile(archive) as z:
        members = {Path(name).stem:name for name in z.namelist() if '/' not in name}
        for k, in db.execute("""SELECT DISTINCT k FROM work JOIN active USING(k)
                WHERE needed AND problem='' AND k NOT IN (SELECT k FROM approvals) ORDER BY k"""):
            item = proposal(db,k)
            source = item['decision']
            name = members[source['doc']]
            with z.open(name) as f:
                check(file_digest(f,'sha256').hexdigest()==source['sha'],'wrong original bytes')
            packets.append(dict(**item,packet_hash=e.digest(item),archive=str(archive.resolve()),member=name,
                rules='Check only the new search wording against the cited original and reviewed subject. '
                      'Inspect PDF pages visually. Reject unsupported premises, new entities, conflated '
                      'decisions and unresolved ambiguity. Do not re-extract decisions or change facts.'))
            if len(packets)==limit:
                break
    check(packets,'no wording awaiting review')
    with output.open('x',encoding='utf8') as f:
        for item in packets:
            f.write(encode(item)+'\n')
    with db:
        for item in packets:
            db.execute('INSERT OR IGNORE INTO packets VALUES(?,?,?)',
                       (item['k'],item['member'],item['packet_hash']))
    return dict(packets=len(packets),path=str(output.resolve()))


def record(db,records):
    check(records,'empty review')
    with db:
        for item in records:
            k = item['k']
            proof = db.execute('SELECT member,hash FROM packets WHERE k=?',(k,)).fetchone()
            check(proof and item['packet_hash']==proof['hash']==e.digest(proposal(db,k)),
                  'stale or missing review packet')
            check(item['source_checked'] is True and item['independent_codex'] is True and
                  type(item['approved']) is bool and all(isinstance(item[x],str) and item[x].strip()
                  for x in ('reviewer','reason','reference','uncertainty')),'missing source review')
            if proof['member'].lower().endswith(('.pdf','.jpg','.jpeg','.png')):
                check(item['visual_checked'] is True,'visual review required')
            db.execute('INSERT INTO approvals VALUES(?,?)',(k,encode(item)))
    return dict(checked=len(records),approved=sum(r['approved'] for r in records))


def build(db,output):
    """Fresh compact search sidecar, with no changes to the resident edition or desk."""
    check(not output.exists(),'use a new output path')
    signature = json.loads(db.execute('SELECT data FROM src.settings').fetchone()[0])['signature']
    with TemporaryDirectory(dir=output.parent) as folder:
        pending = Path(folder)/'index'
        with closing(sqlite3.connect(pending)) as out:
            out.executescript("""
                CREATE TABLE pointers(query TEXT,doc TEXT,sha TEXT,page INTEGER,quote TEXT,record TEXT);
                CREATE TABLE metadata(signature TEXT,version TEXT);
                CREATE TABLE decisions(id TEXT PRIMARY KEY, origin TEXT, doc TEXT, sha TEXT, pages TEXT,
                    card TEXT, questions TEXT, aliases TEXT, reviewed_wording INTEGER, site_row INTEGER);
                CREATE TABLE links(id TEXT, rid INTEGER, PRIMARY KEY(id,rid));
                CREATE TABLE sightings(id TEXT, page INTEGER, kind TEXT, value TEXT, fact TEXT, proof TEXT);
                CREATE INDEX occurrences ON sightings(kind,value);
                CREATE VIRTUAL TABLE hints USING fts5(id UNINDEXED,words);
            """)
            out.execute('INSERT INTO metadata VALUES(?,?)',(encode(signature),e.VERSION))
            out.executemany('INSERT INTO pointers VALUES(?,?,?,?,?,?)',db.execute('SELECT * FROM pointers'))
            count = generated = 0
            for row in db.execute("""SELECT * FROM active LEFT JOIN approvals USING(k) ORDER BY id"""):
                card = json.loads(row['card'])
                questions = json.loads(row['questions'])
                aliases = []
                reviewed = False
                if row['needed'] and row['record'] and json.loads(row['record'])['approved']:
                    approved = proposal(db,row['k'])
                    check(json.loads(row['record'])['packet_hash']==e.digest(approved),'changed wording')
                    wording = approved['wording']
                    e.validate(wording)
                    questions.extend(wording['questions'])
                    aliases = wording['aliases']
                    reviewed = True
                    generated += 1
                ident = card['id']
                out.execute('INSERT INTO decisions VALUES(?,?,?,?,?,?,?,?,?,?)',
                            (ident,card['origin'],card['doc'],card['sha'],encode(card['pages']),
                             row['card'],encode(questions),encode(aliases),reviewed,card['rid']))
                out.executemany('INSERT INTO links VALUES(?,?)',((ident,i) for i in json.loads(row['rows'])))
                words = [card['subject'],*card['topics'],*questions,*aliases]
                for fact in card['facts']:
                    proof = card['proof'][fact['proof']]
                    out.execute('INSERT INTO sightings VALUES(?,?,?,?,?,?)',
                                (ident,proof['page'],fact['kind'],fact['value'],encode(fact),encode(proof)))
                    words.append(fact['value'])
                out.execute('INSERT INTO hints VALUES(?,?)',(ident,' '.join(sorted(sp.vocabulary(' '.join(words))))))
                count += 1
            check(count,'no reviewed decisions with searchable pages')
            out.commit()
            check(out.execute('PRAGMA integrity_check').fetchone()[0]=='ok','invalid export')
            links = out.execute('SELECT count(*) FROM links').fetchone()[0]
            sightings = out.execute('SELECT count(*) FROM sightings').fetchone()[0]
        output.hardlink_to(pending)
    return dict(records=count,links=links,upstream_sightings=sightings,approved_new_wording=generated,
                path=str(output.resolve()))
