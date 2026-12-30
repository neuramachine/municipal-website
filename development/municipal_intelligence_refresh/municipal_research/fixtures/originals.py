"""Fixed originals, generated once offline with the bundled PDF runtime."""
import sys
from pathlib import Path
from reportlab.pdfgen.canvas import Canvas
from reportlab.pdfbase import pdfmetrics
from reportlab.pdfbase.ttfonts import TTFont

root=Path(sys.argv[1])
pdfmetrics.registerFont(TTFont('H','/System/Library/Fonts/Supplemental/Arial.ttf'))
def text(value,x,y,size=18):
    canvas.setFont('H',size)
    canvas.drawRightString(x,440-y,value[::-1] if any('א'<=c<='ת' for c in value) else value)

for name,total in [('statement',33),('schedule',2),('extension',1)]:
    canvas=Canvas(str(root/(name+'.pdf')),pagesize=(760,440),invariant=True)
    for n in range(1,total+1):
        canvas.setFillColorRGB(.04,.29,.25)
        text('קצרין   |   מסמך תרגול בלבד',724,42,16)
        text(f'{n:02d} / {total:02d}',109,42,14)
        canvas.setStrokeColorRGB(.08,.45,.4)
        canvas.line(35,382,725,382)
        canvas.setFillColorRGB(.1,.18,.26)
        if name=='statement' and n in (16,17):
            text('נספח תשלומים לשירותי הסעה',724,110,25)
            text('2024',225,110,24)
            text('באלפי שקלים חדשים',724,156)
            text('סדר העמודות נשמר בעמוד הבא' if n==16 else 'המשך הטבלה מהעמוד הקודם',724,190,16)
            lines=[['חשבון','שירות','הקצאה','תשלומים','יתרה']] if n==16 else [
                ['047/23','הסעה למרפאה','25','12.5','12.5'],
                ['048/23','הסעה לחוגים','30','10','20']]
            for i,line in enumerate(lines):
                for j,cell in enumerate(line):
                    x=725-j*138
                    canvas.setFillColorRGB(.9,.95,.94)
                    canvas.rect(x-138,440-268-i*51,137,49,stroke=0,fill=1)
                    canvas.setFillColorRGB(.1,.18,.26)
                    text(cell,x-10,252+51*i,16)
            if n==17:
                text('לשני השירותים תחנה משותפת בכיכר',724,363,16)
        elif name=='schedule' and n==1:
            text('הודעה לתושבים   |   נסיעה למרפאה',724,110,26)
            text('047/23',183,110)
            text('ההסעה יוצאת מהכיכר ביום שלישי בשעה',724,169)
            text('07:30',340,169)
            text('הניסוי מתוכנן עד',724,216)
            text('31.12.2024',510,216)
            text('להרשמה יש לפנות למוקד העירוני יום מראש',724,265)
            text('לא פורסמו פרטי נגישות הרכב',724,312)
        elif name=='extension':
            text('הארכת ניסוי ההסעה למרפאה',724,110,25)
            text('047/23',180,110)
            text('הודעה מיום',724,168)
            text('15.12.2024',565,168)
            text('השירות יימשך בימי שלישי עד',724,221)
            text('31.03.2025',430,221)
            text('שעת היציאה ותנאי ההרשמה נשארים ללא שינוי',724,275)
        elif name=='statement' and n==1:
            text('דוח שירותים לתושב',724,110,26)
            text('2024',222,110)
            text('תחבורה קהילתית ופעילויות פנאי',724,175)
        else:
            text('תחזוקת מבני ציבור   |   רישום תקופתי',724,110,23)
            text('בדיקות שוטפות של מערכות התאורה במועדון',724,183)
            text('בוצעה החלפת נורות באולם המרכזי',724,229)
        canvas.showPage()
    canvas.save()
