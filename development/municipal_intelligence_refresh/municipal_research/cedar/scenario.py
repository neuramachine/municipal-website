"""Invented originals and an existing synthetic reviewed parent. No Desk or resident imports."""
from hashlib import sha256
import pymupdf as pdf
from .contracts import POLICY

ORIGINALS={
 'minutes':[['Katzrin | Synthetic council minutes | 2022-06-09',
             'Council approved 0314-22 | Cedar School | Library extension',
             'Condition: subject to matching funds. This is authorization only.']],
 'audit':[['Katzrin | Synthetic capital report | 2024-03-10',
           'Accounts 0314-22 and 0315-22 are listed in schedule 4 on page 2.',
           'Cedar School works: see motion 0811-23 (minutes not attached).'],
          ['Katzrin | Schedule 4 | 2023-01-01 to 2023-12-31 | ILS | units',
           'Account | Institution | Project | Budget | Period expenditure | Cumulative',
           '0314-22 | Cedar School | Library extension | 480000 | 480000 | 600000',
           '0315-22 | Cedar School | Science lab | 230000 | 110000 | 170000',
           'Financial report only. No handover certification is included.']]}
QUESTION='מה ידוע על הרחבת הספרייה בבית הספר ארז?'
OLD='המועצה אישרה את הרחבת הספרייה בכפוף למימון משלים. בהחלטה אין נתונים על ההוצאה בפועל או על השלמת העבודות.'
SENTINEL='PRIVATE_AUTHOR_73F92'

def seed(root):
    root.mkdir(mode=0o700,parents=True,exist_ok=False)
    sources={}
    for key,pages in ORIGINALS.items():
        with pdf.open() as d:
            for n,lines in enumerate(pages,1):
                page=d.new_page(width=790,height=350)
                page.insert_text((38,42),'4100   /   SYNTHETIC EXERCISE                                          %02d'%n,
                                 fontsize=14,color=(0,.35,.29),fontname='hebo')
                for i,line in enumerate(lines):
                    y=89+i*40
                    if len(lines)>3 and i in (1,2,3):
                        line=' | '.join(text.ljust(width) for text,width in
                                       zip(line.split(' | '),(7,12,17,6,18,10))).rstrip()
                    if i==1 and len(lines)>3:
                        page.draw_rect((33,y-21,762,y+10),color=None,fill=(.87,.95,.92))
                    page.insert_text((38,y),line,fontsize=15 if not i else 13,fontname='cour')
                page.draw_line((38,295),(755,295),color=(.3,.6,.55))
                page.insert_text((38,319),'Katzrin   /   Municipal archive   /   Simulation material only',fontsize=11)
            raw=d.tobytes(no_new_id=True)
        h=sha256(raw).hexdigest()
        (root/(h+'.pdf')).write_bytes(raw)
        sources[key]=dict(kind='source',sha=h,role='financial report' if key=='audit' else 'minutes',
                          date='2024-03-10' if key=='audit' else '2022-06-09',historical=True,
                          rights={r:r!='generate' for r in POLICY['rights']},grant=1,
                          terms=['Cedar School','0314-22'],metadata={'private_note':SENTINEL})
    objects=dict(minutes=sources['minutes'],
        approval=dict(kind='decision',reviewed=True,revision='parent-1',uses=['minutes'],account='0314-22',
                      subject='Cedar School library extension',date='2022-06-09',terms=['0314-22']),
        library=dict(kind='issue',uses=['approval'],title='הרחבת הספרייה בבית הספר ארז · הדגמה',
                     terms=['Cedar School','0314-22']),
        vote=dict(kind='event',uses=['approval','library'],title='אישור מותנה להרחבת הספרייה'),
        association=dict(kind='relationship',uses=['library','vote']),
        question=dict(kind='question',uses=['association'],title=QUESTION,answer=OLD),
        park=dict(kind='issue',title='גן השכונה · הדגמה',terms=['Park']))
    return dict(city=4100,horizon='2025-01-01',synthetic=True,objects=objects),sources['audit']
