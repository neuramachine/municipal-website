"""Deterministic exercise inputs and packet replies. Never imported by the research runtime."""
import json
import re
from hashlib import sha256
import pymupdf
from ..contracts import digest,encode
from ..evidence import page

OBJECTIVE='Investigate the fictional municipal arts workshop equipment. Explain what is established and what is open.'
TITLE='האם אפשר להשתמש בתנור בבית האמנויות בשיעורים?'
ARCHIVE={
 1:[('מיזם 861 | תנור לבית האמנויות','Project 861 | Arts House kiln')],
 2:[('מיזם 861 | נבחר חדר לסדנה','Project 861 | A workshop room was selected')],
 3:[('מיזם 861 | הוכנה נקודת חשמל','Project 861 | Power point prepared')],
 4:[('מיזם 861 | נקבע מקום לתנור','Project 861 | Kiln location marked')],
 5:[('מיזם 861 | דוח התקנה','Project 861 | Installation report')],
 6:[('מיזם 861 | שימוש בשיעורים מחייב אישור בטיחות בכתב','Project 861 | Class use requires written safety approval')],
 7:[('מיזם 861 | עדכון 22.05.2025 | התנור הותקן ביום 19.05.2025',
     'Project 861 | Update 22.05.2025 | Kiln installed on 19.05.2025')],
 8:[('מיזם 861 | לתיק ההתקנה לא צורף אישור בטיחות','Project 861 | No safety approval attached to the installation file')],
 16:[('דוח מצטבר ליום 31.05.2025','Cumulative report as of 31.05.2025'),
     ('באלפי שקלים חדשים | המשך בעמוד הבא','Thousands of ILS | Continued on next page'),
     ('מיזם | תיאור | מאושר | הוצאה | יתרה','Project | Description | Approved | Expenditure | Balance',True)],
 17:[('861 | תנור לבית האמנויות | 48 | 31 | 17','861 | Arts House kiln | 48 | 31 | 17',True),
     ('816 | תיקון תנור במרכז הקהילתי | 52 | 48 | 4','816 | Community Centre kiln repair | 52 | 48 | 4',True)]}
DELIVERY=[('861 | התנור נמסר לבית האמנויות ביום 16.05.2025','861 | The kiln was delivered to the Arts House on 16.05.2025')]
APPROVAL=[('861 | לתנור בבית האמנויות התקבל אישור בטיחות בכתב ביום 24.05.2025',
           '861 | Written safety approval for the Arts House kiln was received on 24.05.2025')]

def original(pages,scanned):
    with pymupdf.open() as doc:
        for lines in pages:
            with pymupdf.open() as tmp:
                sheet=tmp.new_page(width=770,height=300)
                font='/System/Library/Fonts/Supplemental/Arial.ttf'
                for i,(s,*_) in enumerate(lines):
                    fields=s.split(' | ') if len(_)>1 else [s]
                    for j,f in enumerate(fields):
                        visual=re.sub(r'[0-9.]+',lambda match:match[0][::-1],f[::-1])
                        x=([704,432,298,185,70][j] if len(fields)>1 else 55)
                        sheet.insert_text((x,77+i*61),visual,fontname='Arial',fontfile=font,fontsize=16)
                if not scanned:
                    doc.insert_pdf(tmp)
                else:
                    p=doc.new_page(width=770,height=300)
                    p.insert_image(p.rect,stream=sheet.get_pixmap(matrix=pymupdf.Matrix(1.5,1.5)).tobytes('png'))
        return doc.tobytes(deflate=True,no_new_id=True)

def seed(root):
    root.mkdir(mode=0o700)
    grants,docs,readings={},{},{}
    for name,day,pages in [('archive','2025-06-11',[ARCHIVE.get(n,[('הודעה על גינון','Gardening notice')])
                                                   for n in range(1,34)]),
                           ('delivery','2025-06-15',[DELIVERY]),('approval','2025-05-24',[APPROVAL])]:
        raw=original(pages,name=='archive')
        h=sha256(raw).hexdigest()
        for n,lines in enumerate(pages,1):
            if name!='archive' or n in ARCHIVE:
                readings[sha256(page(raw,n)[1]).hexdigest()]=lines
        (root/(h+'.pdf')).write_bytes(raw)
        uses=dict(inspect=True,model=True,research=True,display=True,saved=True,index=True,include=True,generate=False)
        grants[h]=dict(city=4100,uses=uses,revision=1)
        docs[name]=dict(sha=h,grant=digest(grants[h]),publisher_date=day,rights=uses,kind='source',
                        publisher='4100',metadata={'snippet':'FORBIDDEN_OLD_ANSWER'},terms=['861'],
                        historical=name=='approval')
    late=docs.pop('approval')
    grant=grants.pop(late['sha'])
    (root/'permissions.json').write_text(encode(grants))
    late_bytes=(root/(late['sha']+'.pdf')).read_bytes()
    (root/(late['sha']+'.pdf')).unlink()
    return dict(city=4100,synthetic=True,objects=docs,horizon='2025-06-30'),(late,grant,late_bytes),readings

def arrive(root,prior,extra):
    late,grant,raw=extra
    path=root/'permissions.json'
    path.write_text(encode({**json.loads(path.read_bytes()),late['sha']:grant}))
    (root/(late['sha']+'.pdf')).write_bytes(raw)
    return dict(prior,objects=dict(prior['objects'],approval=late))

def req(kind,value,pages=None):
    return dict(kind=kind,source_or_query=value,pages=pages or [],reason='Trace installation and subsequent evidence')

class Script:
    def __init__(self,readings,second=False):
        self.readings=readings
        self.second=second
        self.calls=[]
        self.steps=0

    def __call__(self,p,images,rules,schema,check,receipt):
        task=p['task']
        assert 'FORBIDDEN_OLD_ANSWER' not in encode(p)
        if p['role']=='blind':
            assert not set(p).intersection({'previous','affected','changes','findings','strategy','comparison','candidates'})
            assert 'AUTHOR_ONLY' not in encode(p)
        self.calls.append(dict(task=task,role=p['role'],images=len(images),characters=len(encode(p))+len(rules)))
        out=self.reply(p,images)
        if 'unaffected' in schema['properties'] and 'unaffected' not in out:
            # The legacy partial fixture removes the disputed workshop location
            # and all its dependents before asking about use, dates and spending.
            assert all(a==['unknown'] for a in p['restrictions'].values())
            out.update(unaffected=list(p['restrictions']),
                       reason='No submitted conclusion uses the disputed workshop location.')
        out.setdefault('reason','Scripted checking of supplied synthetic evidence')
        if 'assignment' in schema['properties']:
            out['assignment']=p['assignment']
        return encode(out),dict(totalTokens=20)

    def reply(self,p,images):
        task=p['task']
        blind=p['role']=='blind'
        if task=='screen':
            return dict(read=[v['physical'] for v in p['pages'].values() if v['physical'] in ARCHIVE])
        if task=='reading':
            units=[]
            for k,v in p['pages'].items():
                assert sha256(images[k]).hexdigest()==v['image']
                lines=self.readings[v['image']]
                assert len(lines)==len(v['lines']),(lines,v['lines'])
                for i,(s,en,*cells) in enumerate(lines,1):
                    units.append(dict(page=k,lines=[i],original=s,english=en,cells=s.split(' | ') if cells else [],status='clear'))
            return dict(units=units)
        if task=='discover':
            scan=next(v['doc'] for v in p['inventory'] if v['physical']==33)
            self.steps+=1
            if self.second:
                late=next(v['doc'] for v in p['inventory'] if v['publication']=='2025-05-24')
                if self.steps==1:
                    return dict(requests=[req('read',late,[1])])
                if self.steps==2:
                    assert any(x['kind']=='gap' for x in p['affected'])
                    return dict(requests=[req('join',f'{late}:1 {scan}:6 {scan}:7 {scan}:8')])
                return dict(requests=[])
            if self.steps==1:
                return dict(requests=[req('screen',scan)])
            if self.steps==2:
                selected=[n for r in p['previous'] for n in r.get('suggested',[])]
                assert selected==sorted(ARCHIVE)
                return dict(requests=[req('read',scan,selected)])
            if self.steps==3:
                return dict(requests=[req('follow','Is delivery of the kiln separately documented?')])
            if self.steps==4:
                assert any(x.get('outcome')=='supporting' for x in p['previous'])
                notice=next(x['doc'] for x in p['inventory'] if x['physical']==1)
                return dict(requests=[req('join',f'{scan}:1 {scan}:16 {scan}:17 {notice}:1')])
            return dict(requests=[])
        if task=='pursue':
            return dict(requests=[req('search','861')])
        if task=='inspect_hits':
            hits=[x for r in p['previous'] for x in r.get('matches',[])]
            assert len(hits)==1
            return dict(requests=[req('read',hits[0]['doc'],hits[0]['pages'])])
        if task=='outcome':
            return dict(outcome='supporting',findings=list(p['findings']))
        if task=='comparison':
            if self.second and p['stage']=='research':
                assert all(len(v)==1 and 'approval' in v[0] and 'classes' not in v[0]
                           for v in p['earlier_gaps'].values())
            return dict(verdicts=[dict(id=k,decision='confirm',reason='Same dates, condition and cited evidence',
                corroboration=[j for j,y in p['comparison'].items() if x.get('kind')==y.get('kind') and
                    set(x.get('cites',x.get('claims')))==set(y.get('cites',y.get('claims')))])
                for k,x in p['candidates'].items()])
        if task=='editorial':
            return self.write(p,blind)
        assert task=='research'
        return self.study(p,blind)

    def study(self,p,blind):
        units=p['passages']
        def line(n,ordinal=0):
            return [k for k,x in units.items() if x['physical']==n][ordinal]
        def like(word):
            return next(k for k,x in units.items() if word in x['english'])
        out=dict(findings=[],links=[],tables=[])
        def add(kind,text,cites,subject='861',target=None,dates=None):
            row=dict(kind=kind,subject=subject,statement=text,cites=cites,dates=dates or [],
                     reason='Independently scripted source check' if blind else 'AUTHOR_ONLY printed evidence')
            if target:
                row['target']=target
            out['links' if target else 'findings'].append(row)
        if p['joint_review']:
            if self.second:
                add('resolution','Written approval received 24.05.2025 after the earlier missing attachment.',
                    [line(6),line(8),like('was received')])
            else:
                add('connection','The delivery and financial row concern the same Arts House kiln.',
                    [like('Arts House kiln'),like('delivered'),line(16,2),line(17)],target=like('delivered'))
                add('distinct','The community centre repair is a separate project.',
                    [like('delivered'),line(16,2),line(17),line(17,1)],target='816')
        elif len(units)==1:
            if self.second:
                add('authorization','Written approval was received on 24.05.2025.',list(units))
                add('gap','The approval notice does not establish that classes have begun.',list(units))
            else:
                add('delivery','Kiln delivered to the Arts House on 16.05.2025.',list(units))
        elif any(u['physical']==16 for u in units.values()):
            out['tables'].append(dict(header=line(16,2),units=line(16,1),period=line(16),rows=[line(17),line(17,1)],
                columns=['owner','label','approved','expenditure','balance'],currency='ILS',scale=1000,
                basis='cumulative',reason='Table heading continues onto the following page'))
            add('fact','The community centre repair was reported separately.',[line(17,1)],'816')
        else:
            add('condition','Class use requires written safety approval.',[line(6)])
            add('installation','Update 22.05.2025 reports installation on 19.05.2025.',[line(7)],
                dates=[dict(date=d,role=r,cite=line(7)) for d,r in [('22.05.2025','report'),('19.05.2025','installation')]])
            add('report','No safety approval attached to installation file.',[line(8)])
            add('gap','As of 30.06.2025 the supplied file does not establish receipt of written approval.' if blind
                else 'Receipt of written approval is unknown in these records through 2025-06-30.',[line(6),line(8)])
        return out

    def write(self,p,blind):
        def keys(subject,*stages):
            return [k for k,v in p['knowledge'].items() if v['subject']==subject and v['kind'] in stages]
        answers=[]
        if keys('861','condition'):
            earlier='התנור הותקן ב־19.5.2025. לשימוש בשיעורים נדרש אישור בטיחות בכתב. האישור לא צורף לתיק ההתקנה. '
            if keys('861','resolution'):
                detail='לפי המסמך הנוסף, האישור התקבל ב־24.5.2025. אין בו דיווח על תחילת השיעורים.'
                stage='resolution'
            else:
                detail='מהמסמכים שנבדקו עד 30.6.2025 לא ניתן לדעת אם האישור התקבל.'
                stage='gap'
            answers.append(dict(question=TITLE,answer=earlier+detail.replace('לא ניתן','אי אפשר') if blind else earlier+detail,
                claims=keys('861','condition','installation','report',stage,'authorization','gap'),reason='Condition and dated evidence'))
        if keys('816','fact'):
            answers.append(dict(question='כמה הוצא על תיקון התנור במרכז הקהילתי?',
                answer='לפי הדוח ליום 31.5.2025, הוצאו על התיקון 48,000 ש״ח.',
                claims=keys('816','fact','expenditure'),reason='Expenditure column for the repair only'))
        return dict(answers=answers)
