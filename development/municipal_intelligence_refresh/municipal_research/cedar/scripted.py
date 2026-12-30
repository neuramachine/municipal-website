"""Deterministic simulation only. Each turn gets a fresh process with a single role script."""
import base64
from pathlib import Path
import json
import subprocess
import sys
from .contracts import RULES, SCHEMA, digest, encode, require

# Values below model a visual reader for three known rendered fixture images only.
PAGES={
 '2fa974f4682129dcade507c9171c32871fc8b810524f70ed63366272106d3edc':"""Katzrin | Synthetic capital report | 2024-03-10
Accounts 0314-22 and 0315-22 are listed in schedule 4 on page 2.
Cedar School works: see motion 0811-23 (minutes not attached).""",
 '688c9675300c380e959a06111077b46772457dccd740c058f3223c11a26e6b83':"""Katzrin | Schedule 4 | 2023-01-01 to 2023-12-31 | ILS | units
Account | Institution  | Project           | Budget | Period expenditure | Cumulative
0314-22 | Cedar School | Library extension | 480000 | 480000             | 600000
0315-22 | Cedar School | Science lab       | 230000 | 110000             | 170000
Financial report only. No handover certification is included.""",
 'fd56e217feafcd429bca156c3fddc59f23d5a8558d0d1aa4164d298c6359efc6':"""Katzrin | Synthetic council minutes | 2022-06-09
Council approved 0314-22 | Cedar School | Library extension
Condition: subject to matching funds. This is authorization only."""}

COMMON = """
import json,sys,base64,hashlib,os
payload=json.load(sys.stdin)
p=payload['packet']
assert not os.access('/Users',os.R_OK)
images={k:hashlib.sha256(base64.b64decode(v)).hexdigest() for k,v in payload['images'].items()}
assert images=={h:d['image'] for h,d in p['evidence'].items()}
rows=[]
def emit(action='submit',query='',reason='All assigned items accounted for'):
    print(json.dumps(dict(action=action,query=query,reason=reason,findings=rows)))
    sys.exit()
def add(field,value,reason,cites,status='supported'):
    if field in p.get('disputes',p['fields']):
        rows.append(dict(field=field,value=value,reason=reason,cites=cites,status=status))
"""
SEARCH = """
prior=p['previous_searches']
if not prior:
    emit('inventory','Cedar School','Locate original records for the institution')
docs=sorted(prior[0]['result'],key=lambda x:x['date'])
if len(docs)!=2: emit('hold','inventory','Need complete inventory')
first,last=docs[0]['handle'],docs[-1]['handle']
tasks=[('document',last),('page',last+'/1'),('page',last+'/2'),('identifier','0314-22'),
       ('earlier',docs[-1]['date']),('later',docs[0]['date']),('related','Science lab'),
       ('document',first),('page',first+'/1'),('refer','0811-23')]
if len(prior)<=len(tasks):
    emit(*tasks[len(prior)-1],reason='Check endpoints, alternatives and missing records')
emit()
"""
READ = """
for h,img in images.items():
    add(h,transcript[img],'Read all original body lines in physical order',[h])
emit()
"""
SEMANTIC = """
english=p['checked_english']
m=next(h for h,v in english.items() if 'council minutes' in v)
t=next(h for h,v in english.items() if 'Cumulative' in v)
a=next(h for h,v in english.items() if 'motion' in v)
proof=[m+':2',m+':3',t+':1',t+':2',t+':3']
add('account_link','0314-22','The account, institution and work scope agree across both pages',proof)
add('completion','handover certificate needed','Neither approval nor spending establishes delivery',
    [t+':5',a+':3'],'unresolved')
add('event','בדוח הכספי לשנת 2023 נרשמה הוצאה של 480,000 ש״ח להרחבת הספרייה.',
    'Annual expenditure for the matched account',proof)
add('answer','המועצה אישרה את הרחבת הספרייה בכפוף למימון משלים. בשנת 2023 דווחה בחשבון 0314-22 הוצאה של 480,000 ש״ח. אין במסמכים אישור שהעבודות הושלמו.',
    'Distinguish conditional approval, expenditure and handover',proof+[t+':5'])
"""
INITIAL = """
add('expenditure','Budget','AUTHOR_ONLY_428 Selected the first equal value', [t+':1',t+':2',t+':3'])
add('other_project','0315-22','Shared institution suggests the same works',[m+':2',t+':4'])
emit(reason='AUTHOR_ONLY_428 Provisional interpretation')
"""
REVIEW = """
add('expenditure','Period expenditure','The period heading identifies column five',[t+':1',t+':2',t+':3'])
add('other_project','0315-22','Different account and work scope',[m+':2',t+':4'],'unsupported')
emit(reason='Independent reconstruction from supplied pages')
"""
SANDBOX='(version 1)(allow default)(deny network*)(deny file-write*)(deny file-read* (subpath "/Users"))(deny process-fork)'

def turn(packet,images):
    phase=packet['phase']
    code=COMMON
    if phase=='search':
        code+=SEARCH
    elif phase=='reading':
        code+='transcript='+repr(PAGES)+'\n'+READ
    else:
        code+=SEMANTIC+(INITIAL if packet['role']=='relationship' else REVIEW)
    envelope=dict(packet=packet,rules=RULES,schema=SCHEMA,
                  images={k:base64.b64encode(v).decode() for k,v in images.items()})
    if packet['role']=='independent':
        require(all(marker not in encode(envelope)+code for marker in
                ('PRIVATE_AUTHOR','AUTHOR_ONLY','previous_searches','prior_objects','source_path','/Users/igor')),
                'Blind context contamination')
    binary=str(Path(sys.executable).resolve())
    proc=subprocess.run(['/usr/bin/sandbox-exec','-p',SANDBOX,binary,'-I','-B','-S','-c',code],
        cwd='/',env={'LANG':'en_US.UTF-8'},input=encode(envelope).encode(),capture_output=True,timeout=12)
    require(proc.returncode==0,'Scripted worker failed '+proc.stderr.decode()[-400:])
    return json.loads(proc.stdout),dict(mode='scripted',program=digest(code),visibility=digest(envelope),
                                      user_files=False,network=False)
