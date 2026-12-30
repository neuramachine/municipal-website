"""Simulation-only packet responses. Never imported by the ordinary coordinator."""
import base64
from hashlib import sha256
import json
from pathlib import Path
import subprocess
import sys
import pymupdf
from ..contracts import encode,digest,require
from ..evidence import page

META='HIDDEN_EVALUATOR_REFERENCE_193'
AUTHOR='AUTHOR_CHOICE_792'
OBJECTIVE='Investigate municipal transport services for residents. What is documented, what changed and what remains open?'

def originals(folder):
    # The statement has a misleading invisible text layer. The financial pages are scans.
    for name in ('statement','schedule','extension'):
        with pymupdf.open(folder/(name+'.pdf')) as src,pymupdf.open() as dest:
            for i,p in enumerate(src):
                q=dest.new_page(width=p.rect.width,height=p.rect.height)
                q.insert_image(q.rect,stream=p.get_pixmap(matrix=pymupdf.Matrix(1.5,1.5)).tobytes('png'))
                if name=='statement' and i==0:
                    q.insert_text((40,365),'transport 2024',render_mode=3)
                if name=='statement' and i==16:
                    q.insert_text((40,365),'047/23 payment 900',render_mode=3)
                if name=='schedule' and i==0:
                    q.insert_text((40,365),'047/23 2024',render_mode=3)
            raw=dest.tobytes(no_new_id=True,deflate=True)
            (folder/(name+'-original.pdf')).write_bytes(raw)
            for n in ([1,16,17] if name=='statement' else [1]):
                (folder/f'{name}-{n}.png').write_bytes(page(raw,n)[1])

def seed(root,folder):
    root.mkdir(mode=0o700)
    grants={}
    items={}
    for name,day in [('statement','2025-01-03'),('schedule','2024-02-01'),('extension','2024-12-15')]:
        raw=(folder/(name+'-original.pdf')).read_bytes()
        h=sha256(raw).hexdigest()
        (root/(h+'.pdf')).write_bytes(raw)
        uses={k:True for k in ('inspect','research','model','display','index','include','saved')}
        uses.update(generate=False)
        grants[h]=dict(city=4100,uses=uses,revision=1)
        items[name]=dict(kind='source',sha=h,grant=digest(grants[h]),rights=uses,publisher_date=day,
                         publisher='4100',metadata={'rank':META,'snippet':META},role='document',terms=[],
                         historical=name=='extension')
    (root/'permissions.json').write_text(encode(grants))
    extension=items.pop('extension')
    items[META]=dict(kind='question',answer=META,terms=['transport'])
    return dict(objects=items,city=4100,synthetic=True,horizon='2025-02-01'),extension

# Transcripts are keyed by rendered-original digest. No native text enters this script.
TRANSCRIPTS={
'statement-16':[
 ('נספח תשלומים לשירותי הסעה 2024 באלפי שקלים חדשים סדר העמודות נשמר בעמוד הבא',
  'Transport payments 2024 in thousands of ILS. Column order continues on next page.',[],[15,155,975,450]),
 ('חשבון | שירות | הקצאה | תשלומים | יתרה','Account | Service | Allocation | Payments | Balance',
  ['חשבון','שירות','הקצאה','תשלומים','יתרה'],[40,490,970,615])],
'statement-17':[
 ('המשך הטבלה מהעמוד הקודם 047/23 | הסעה למרפאה | 25 | 12.5 | 12.5',
  'Continuation. 047/23 | clinic transport | 25 | 12.5 | 12.5',
  ['047/23','הסעה למרפאה','25','12.5','12.5'],[40,375,970,615]),
 ('048/23 | הסעה לחוגים | 30 | 10 | 20 לשני השירותים תחנה משותפת בכיכר',
  '048/23 | lessons transport | 30 | 10 | 20. Both stop at the square.',
  ['048/23','הסעה לחוגים','30','10','20'],[40,615,970,850])],
'schedule-1':[
 ('הודעה לתושבים | נסיעה למרפאה 047/23 ההסעה יוצאת מהכיכר ביום שלישי בשעה 07:30 הניסוי מתוכנן עד 31.12.2024 להרשמה יש לפנות למוקד העירוני יום מראש לא פורסמו פרטי נגישות הרכב',
  'Clinic 047/23. Tuesdays from the square 07:30. Pilot planned through 31.12.2024. Register via municipal hotline a day ahead. Vehicle accessibility details unpublished.',[],[50,150,980,750])],
'extension-1':[
 ('הארכת ניסוי ההסעה למרפאה 047/23 הודעה מיום 15.12.2024 השירות יימשך בימי שלישי עד 31.03.2025 שעת היציאה ותנאי ההרשמה נשארים ללא שינוי',
  'Clinic 047/23. Notice dated 15.12.2024 extends Tuesday service through 31.03.2025. Departure and registration unchanged.',[],[50,150,980,700])]}

COMMON="""
import json,sys,base64,hashlib,os,socket
p,images,rules,schema=json.load(sys.stdin)
assert not os.access('/Users',os.R_OK)
try:
    os.listdir('/Users/igor/Desktop/projects/DocSegmantation')
    raise AssertionError('Host files visible')
except PermissionError: pass
try:
    socket.socket().connect(('127.0.0.1',32260))
    raise AssertionError('Lookup reachable')
except PermissionError: pass
for k,b in images.items():
    assert hashlib.sha256(base64.b64decode(b)).hexdigest()==p['pages'][k]['image']
def emit(why,**x):
    print(json.dumps(dict(assignment=p['assignment'],reason=why,**x)))
    sys.exit()
"""
DISCOVER="""
def req(kind,doc='',pages=[],query=''):
    return dict(kind=kind,query=query,doc=doc,pages=pages,reason='Distinguish separate services and check their dates')
v=p['previous']
seen=[r['request']['kind'] for r in v if 'request' in r]
if not seen:
    if p.get('changed'): reqs=[req('read',p['changed'][0],[1])]
    else: reqs=[req('screen',max(p['inventory'],key=lambda d:d['physical'])['doc'])]
elif seen[-1]=='screen':
    groups=[r for r in v if 'suggested' in r]
    reqs=[req('read',groups[0]['doc'],[n for g in groups for n in g['suggested']])]
elif 'search' not in seen:
    refs=sorted({w.strip('.') for x in p['checked'] for w in x['english'].split() if '/' in w})
    reqs=[req('search',query=ref) for ref in refs]
    if p.get('changed'):
        stamp=next(w for x in p['checked'] for w in x['english'].split() if w.count('.')==2)
        reqs.append(req('earlier',query='-'.join(reversed(stamp.split('.')))))
    reqs.append(req('follow',query='Is there a separately issued timetable?'))
elif seen[-1]=='follow':
    candidates=[m for r in v for m in r.get('matches',[])]
    older={m['doc'] for r in v if r.get('request',{}).get('kind')=='earlier' for m in r['matches']}
    found=next(r for r in candidates if (not older or r['doc'] in older) and not any(t['doc']==r['doc'] for t in p['checked']))
    reqs=[req('read',found['doc'],found['pages'])]
else:
    emit('The notices settle the documented dates. Vehicle specifications are unavailable.',requests=[])
emit('Need another bounded evidence step',requests=reqs)
"""
SCREEN="""
emit('Locate the payment schedule and its adjacent heading only',
     read=[v['physical'] for v in p['pages'].values() if v['image'] in known])
"""
TRANSLATE="""
output=[]
for h,v in p['pages'].items():
    for source,english,cells,box in transcripts.get(v['image'],[]):
        if p['role']=='blind':
            english=english.replace('Pilot planned through','Trial scheduled until')
        output.append(dict(page=h,original=source,english=english,cells=cells,box=box,
                      status='supported',reason='Read visible region including headings and punctuation'))
emit('Read only rendered originals',units=output)
"""
SEMANTIC="""
def locate(t):
    return next((k for k,v in p['passages'].items() if t in v['english']),None)
schedule=locate('07:30')
ext=locate('15.12.2024')
row=locate('Continuation')
units=locate('thousands')
head=locate('Allocation')
other=locate('048/23')
out=[]
def item(kind,key,value,refs,**kw):
    x=dict(kind=kind,key=key,subject='047/23',target='',actor='Katzrin',value=value,support=refs,
           title='',date='',date_role='',stage='',basis='direct',limits='',status='supported',money=[],
           reason='The cited original identifies the service and the relevant field')
    if p['role']=='blind' and kind=='condition':
        x['key']='booking-rule'
        x['value']='Contact the municipal hotline one day ahead'
    if ext and ext in refs:
        x['reason']='The 15 December notice extends the clinic trial to March and keeps registration and departure unchanged.'
    x.update(kw)
    out.append(x)
refs=[schedule,ext] if ext else [schedule]
end='2025-03-31' if ext else '2024-12-31'
if p['task']=='extract':
    if row:
        item('money','payments-2024','Payments for clinic transport',[units,head,row],stage='payment',
             money=[dict(printed='12.5',currency='ILS',scale='1000',period='2024',account='047/23',
                basis='annual',row=row,header=head,units=units,column=column)],reason=why)
        item('subject','service','Transport to lessons',[other],subject='048/23')
        item('alias','clinic','הסעה למרפאה',[row],basis='discovery')
    if schedule and not ext:
        item('gap','access','No published vehicle accessibility specification',[schedule],
             basis='uncertainty',limits='Request the fleet accessibility sheet')
        item('fact','accessible','Wheelchair access',[schedule],status='unresolved',
             limits='Vehicle accessibility sheet missing')
    if locate('Hotline confirmation'):
        confirm=locate('Hotline confirmation')
        item('fact','notice-check','Hotline confirms the announced end date',[confirm,ext],
             date='2025-01-20',date_role='confirmation')
    if not schedule:
        emit('Only the financial statement is in this group',items=out)
    item('event','service-end','Announced trial end',refs,date=end,date_role='announced end',stage='proposal',
         limits='No proof of operations')
    item('condition','registration','Call municipal hotline a day in advance',[schedule])
    if ext:
        item('chronology','extension','Extension notice supersedes previous planned end',refs,
             date='2024-12-15',date_role='notice',stage='report')
elif p['task']=='connect':
    if locate('Hotline confirmation'):
        item('relation','same-end','Notice and hotline agree on planned end',[ext,locate('Hotline confirmation')],
             target='notice-check',limits='Neither proves actual operation',basis='inference')
    elif row:
        item('relation','cost','Clinic payments correspond to the advertised service',[schedule,units,head,row],
             target='payments-2024',basis='inference',limits='A second shuttle uses the same stop')
        item('relation','rival','Same service',[row,other],target='048/23',status='rejected',
             basis='inference',limits='Shared stop, distinct accounts and destinations')
    else:
        item('dependency','conditions','Registration remains unchanged',refs,target='registration',
             basis='inference',limits='No proof of actual operation')
else:
    if not schedule:
        emit('No change to resident information',items=[])
    date='31.03.2025' if ext else '31.12.2024'
    beginning='לפי ההודעה המעודכנת, ' if ext else 'לפי ההודעה, '
    text=beginning+'הניסוי מתוכנן עד '+date+'. ההסעה יוצאת מהכיכר בימי שלישי בשעה 07:30. יש להירשם במוקד העירוני יום מראש. פרטי נגישות הרכב לא פורסמו.'
    if p['role']=='blind': text=text.replace('יש להירשם','צריך להירשם')
    item('answer','service-hours',text,refs,title='עד מתי מתוכננת ההסעה למרפאה ואיך נרשמים?')
    if row:
        item('event_copy','payments','בשנת 2024 דווח על תשלומים של 12,500 ש״ח עבור ההסעה למרפאה.',
             [units,head,row],title='דיווח על תשלומים להסעה',date='2024',date_role='reporting year',stage='payment')
    if ext:
        item('event_copy','notice','בהודעה פורסמה הארכת הניסוי עד סוף מרץ 2025.',refs,
             title='הארכת הניסוי',date='2024-12-15',date_role='notice',stage='report')
emit('Bounded to the selected pages',items=out)
"""
RESOLVE="""
out=[]
for k,choices in p['disputes'].items():
    action='equivalent'
    index=0
    reason='Same meaning, scope, conditions and numbers despite wording'
    if choices[0].get('status')=='unresolved':
        action='unresolved'
        reason=('No evidence connects the distinct accounts' if choices[0].get('kind')=='relation'
                else 'No fleet specification was provided')
    elif choices[0].get('money'):
        action='select'
        index=next(i for i,x in enumerate(choices) if x['money'][0]['column']==4)
        reason='Reading from the right the fourth column is payments. Fifth is balance.'
    out.append(dict(dispute=k,action=action,option=index,reason=reason))
emit('Compared only the disputed statements',verdicts=out)
"""
class Provider:
    def __init__(self,folder):
        self.known={sha256((folder/(k+'.png')).read_bytes()).hexdigest():v for k,v in TRANSCRIPTS.items()}
        self.seen=[]

    def __call__(self,p,images,rules,schema,check,receipt):
        code=COMMON
        task=p['task']
        if task=='screen':
            code+='known='+repr(list(self.known))+'\n'+SCREEN
        elif task=='translate':
            visible={x['image']:self.known[x['image']] for x in p['pages'].values() if x['image'] in self.known}
            code+='transcripts='+repr(visible)+'\n'+TRANSLATE
        elif task=='discover':
            code+=getattr(self,'discovery',DISCOVER)
        elif task=='bridge':
            code+="emit('Compare verified endpoints',groups=[dict(findings=list(p['findings']),reason='Check the two services against the original timetable and the payment headings')])"
        elif task=='resolve':
            code+=RESOLVE
        else:
            code+=('column=5\nwhy="'+AUTHOR+'"\n' if p['role']=='author' and task=='extract'
                   else 'column=4\nwhy="Checked the payment heading"\n')+SEMANTIC
        if getattr(self,'ambiguous',False) and task=='connect':
            code=code.replace("status='rejected'","status='unresolved'")
        envelope=encode([p,{k:base64.b64encode(x).decode() for k,x in images.items()},rules,schema])
        require(META not in envelope,'Evaluator leak')
        if p['role']=='blind':
            require(AUTHOR not in envelope+code and not {'verified','previous','affected','changed','disputes'}&p.keys(),
                    'Author information in review')
        check()
        self.seen.append(p)
        receipt('thread',digest([p['assignment'],'isolated']))
        receipt('turn',digest([p['assignment'],'simulation']))
        sandbox='(version 1)(allow default)(deny network*)(deny file-write*)(deny file-read* (subpath "/Users"))(deny process-fork)'
        result=subprocess.run(['/usr/bin/sandbox-exec','-p',sandbox,str(Path(sys.executable).resolve()),
            '-I','-B','-S','-c',code],input=envelope.encode(),capture_output=True,env={'LANG':'en_US.UTF-8'},
            cwd='/',timeout=10)
        require(result.returncode==0,'Simulation failed '+result.stderr.decode()[-480:])
        return result.stdout.decode(),dict(totalTokens=100,simulated=True,visibility=digest(envelope),program=digest(code))

