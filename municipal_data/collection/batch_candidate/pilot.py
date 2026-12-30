"""Persistent searchable PDF pilot. Use one dedicated pilot file, never re-create on restart."""
from contextlib import closing
import sqlite3
from . import layout_review, reader_flow, agent_source
import ledger as L

LIMIT=100
NATIVE_LIMIT=20
PATH=L.STATE/"searchable-pilot-v7.sqlite3"

def native_path():
    return PATH.with_name('searchable-pilot-v8.sqlite3')


def admit(packet,path,*,native=False):
    if not native and not layout_review.eligible(packet):
        return False
    try:
        with closing(sqlite3.connect(path.as_uri()+'?mode=rw',uri=True,timeout=2)) as db, db:
            db.execute('begin immediate')
            if db.execute('select enabled from pilot').fetchall()!=[(1,)]:
                return False
            item=packet['bound']['id']
            sha=packet['bound']['sha']
            if db.execute('select count(*) from slots').fetchone()[0]>= (NATIVE_LIMIT if native else LIMIT):
                return False
            if db.execute('select 1 from slots where item=? and sha=?',(item,sha)).fetchone():
                return True
            return db.execute('insert or ignore into slots values(?,?)',(item,sha)).rowcount==1
    except sqlite3.Error:
        return False

def route(packet, *, signed=False):
    if native_path().is_file():
        if not signed or 'reader_flow' in packet:
            return
        # Preserve the pre-experiment contract even if the pilot is reopened.
        # Supporting later receipts does not qualify a reader for collection.
        trial=reader_flow.candidate(packet, version=5)
        if (trial is not packet and agent_source.current(trial)
                and admit(trial,native_path(),native=True)):
            packet['reader_flow']=trial['reader_flow']
        return
    if not PATH.is_file():
        return
    trial=packet.copy()
    if 'use_search' in trial:
        return
    run=trial.pop('nonbidder_run',None)
    layout_review.attach(trial,pilot=True)
    if 'layout_review' in trial and layout_review.valid(trial) and admit(trial,PATH):
        marker=trial['layout_review']
        packet['layout_review']=marker if run is None else dict(marker,declared_run=run)


def status():
    native=native_path().is_file()
    path=native_path() if native else PATH
    result=dict(version=8 if native else 7,limit=NATIVE_LIMIT if native else LIMIT,used=0,enabled=False)
    if path.is_file():
        try:
            with closing(sqlite3.connect(path.as_uri()+'?mode=ro',uri=True,timeout=.5)) as db:
                result['used']=db.execute('select count(*) from slots').fetchone()[0]
                result['enabled']=result['used']<result['limit'] and db.execute('select enabled from pilot').fetchall()==[(1,)]
        except sqlite3.Error:
            result['error']='unavailable'
    return result
