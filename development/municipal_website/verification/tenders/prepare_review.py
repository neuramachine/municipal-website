"""Prepare blind source locations. Each numbered span receives its own review."""
from extract import folder, read, save, re, Path, sys, ZipFile, parse

# Additional exact spans from labeled schedules, tax qualifications and notices.
patterns = {
    'extension':r'(?:ניתנת ארכה להגשת המכרז עד לתאריך [\d.]+ שעה [\d:]+|ארכה מכרז מס. [\d/]+|המכרז הוארך (?:עד לתאריך |ל)[\d./]+|הארכת מועד אחרון להגשת מכרז [\d/]+ עד לתאריך [\d.]+|הארכת מועד הגשת טפסי המכרז)',
    'amendment':r'קובץ המכרז הראשי עודכן ביום [\d.]+, [^.]+',
    'clarification':r'מועד (?:אחרון לשאלות הבהרה|הגשת שאלות הבהרה)\s*[-–]?\s*\d{1,2}/\d{1,2}/\d{4}(?: בשעה \d+:\d+)?',
    'meeting':r'כנס מציעים (?:יתקיים [^.]+?קצרין|– (?:חובה )?[\d/]+ בשעה [\d:]+(?: \([^)]+\))?)',
    'completed_meeting':r'ביום [א-ת]+ [\d/]+ התקיים סיור מציעים[^.]*',
    'price_terms':r'(?:כל משתתף במכרז ישלם סך של [\d,]+ ₪ [^.]{0,65}עבור רכישת מסמכי המכרז|רכישת מסמכי מכרז סך של [\d,]+ ₪ \+ מע"מ|עלות מכרז : -[.]\d+₪[.])',
}

def prepare(root):
    data=read(folder/'initial.json')
    selected, locations={},{}
    with ZipFile(root/'official-sources.zip') as archive:
        for doc,r in data.items():
            if r['layout']!='detail':
                continue
            f=r['fields']
            if not re.fullmatch(r'\d{1,3}/20\d\d',f.get('number','')):
                continue
            # First release prioritizes rich detail pages and explicit version notices.
            if not (('price' in f and not re.search('מוקפא|מטווח', f['title'])) or
                    'cancellation' in f or 'הארכת מועד' in r['description'] or
                    'הוארך' in r['description'] or 'מועד הגשת שאלות הבהרה' in r['description'] or
                    re.search('עמדות טעינה|משאיות מזון|נפגעי התמכרויות',f['title'])):
                continue
            _,body,rows,_=parse(archive.read(r['member']))
            fields=dict(f)
            for key,pattern in patterns.items():
                if match:=re.search(pattern,r['description']):
                    fields[key]=match[0]
            if 'completed_meeting' in fields:
                fields['meeting']=fields['meeting'].split(fields['completed_meeting'])[0].strip()
            snippets={}
            for key,text in fields.items():
                if key in ('number','published','closing','title'):
                    continue
                pos=body.index(text)
                snippets[key]=(pos,pos+len(text))
            order=sorted(snippets,key=snippets.get)
            locations[doc]=dict(member=r['member'],sha=r['sha'],spans=[snippets[k] for k in order])
            selected[doc]=dict(fields=fields,spans=order,reason='Single labeled table row and literal, topic-bound source spans. A table closing is a listing only. Independent validation required before serving.')
    save(folder/'proposals.json',selected)
    save(folder/'locations.json',locations)
    print(len(selected))
if __name__=='__main__':prepare(Path(sys.argv[1]))
