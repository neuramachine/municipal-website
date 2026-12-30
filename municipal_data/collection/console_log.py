"""Read-only operational transcript shared by the desktop terminal and the browser."""
from contextlib import closing
from datetime import datetime
import json
import re
import time
import unicodedata

import ledger as L

SCHEMA="""
CREATE TABLE IF NOT EXISTS transcript(
 id INTEGER PRIMARY KEY, run INTEGER, at REAL, event TEXT, body TEXT);
CREATE INDEX IF NOT EXISTS transcript_run ON transcript(run,id);
CREATE TRIGGER IF NOT EXISTS new_run AFTER INSERT ON runs BEGIN
 INSERT INTO transcript(run,at,event,body) VALUES (new.id,new.created,'Settings',new.spec);
END;
CREATE TRIGGER IF NOT EXISTS job_change AFTER UPDATE OF status ON runs BEGIN
 INSERT INTO transcript(run,at,event,body) VALUES (new.id,new.updated,new.status,new.message);
END;
CREATE TRIGGER IF NOT EXISTS step_in AFTER INSERT ON steps BEGIN
 INSERT INTO transcript(run,at,event,body) VALUES (new.run,new.at,new.lane||' input',new.detail);
END;
CREATE TRIGGER IF NOT EXISTS step_out AFTER UPDATE OF status ON steps BEGIN
 INSERT INTO transcript(run,at,event,body) VALUES (new.run,strftime('%s','now'),new.lane||' '||new.status,new.detail);
END;
"""

def record(db,run,event,data):
    with db:
        db.execute('INSERT INTO transcript(run,at,event,body) VALUES(?,?,?,?)',
                   (run,time.time(),event,L.encode(data)))

def clean(text):
    text=re.sub(r'(?i)sk-[a-z0-9_-]{8,}|bearer\s+[^\s"]+','[hidden]',text)
    text=re.sub(r'(?i)(https?://[^?"\s]+)\?[^"\s]+',r'\1?[hidden]',text)
    # Publisher strings must not emit terminal escapes, carriage returns or bidi controls.
    return ''.join(ch for ch in text if unicodedata.category(ch) not in ('Cc','Cf'))

def page(db,run=0,after=0,before=0,batch=0):
    cond,args=[],[]
    for expr,value in [('run=?',run),('t.id>?',after),('t.id<?',before)]:
        if value:
            cond.append(expr)
            args.append(value)
    if batch:
        cond.append('t.run IN (SELECT run FROM batches WHERE batch=?)')
        args.append(batch)
    order='ASC' if after else 'DESC'
    sql="""SELECT t.*,r.city FROM transcript t JOIN runs r ON r.id=t.run WHERE """
    rows=db.execute(sql+(' AND '.join(cond) or '1')+' ORDER BY t.id '+order+' LIMIT 50',args)
    lines=[]
    for row in rows:
        stamp=datetime.fromtimestamp(row['at']).strftime('%Y-%m-%d %H:%M:%S')
        event=row['event']
        # A successful worker step can return an unresolved classification.
        # Explain that distinction without rewriting the stored transcript.
        if event=='classify ok':
            try:
                outcome=json.loads(row['body'])
            except (TypeError,ValueError):
                outcome=None
            if isinstance(outcome,dict) and outcome.get('stage')=='held':
                event='Classification held'
        elif event=='Automatic review':
            event='Automatic review requested · Reason for review'
        lines.append(dict(id=row['id'],text=clean(f"{stamp}  #{row['run']} {row['city']}  {event}  {row['body']}")))
    return lines if after else lines[::-1]

if __name__=='__main__':
    import argparse
    parser=argparse.ArgumentParser()
    parser.add_argument('--run',type=int,default=0)
    parser.add_argument('--all',action='store_true',help='Start at the first recorded event')
    args=parser.parse_args()
    cursor=-1 if args.all else 0
    print('Collection desk  •  Live activity  •  Ctrl+C closes this viewer only',flush=True)
    try:
        while True:
            with closing(L.connect(L.STATE/'runs.sqlite3','ro')) as db:
                lines=page(db,args.run,cursor)
            for line in lines:
                print(line['text'],flush=True)
                cursor=line['id']
            if len(lines)<50:
                time.sleep(1)
    except KeyboardInterrupt:
        pass
