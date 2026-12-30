"""One additional invented notice for the transport confirmation check."""
import sys
from reportlab.pdfgen.canvas import Canvas
from reportlab.pdfbase import pdfmetrics
from reportlab.pdfbase.ttfonts import TTFont
pdfmetrics.registerFont(TTFont('H','/System/Library/Fonts/Supplemental/Arial.ttf'))
canvas=Canvas(sys.argv[1],pagesize=(760,440),invariant=True)
canvas.setFont('H',20)
for n,value in enumerate(['קצרין | תרגול בלבד','מוקד עירוני | אישור מועד סיום הניסוי','הסעה למרפאה',
                          '047/23','מועד הסיום המתוכנן נשאר','31.03.2025','20.01.2025']):
    canvas.drawRightString(700,385-n*48,value[::-1] if any('א'<=c<='ת' for c in value) else value)
canvas.save()
