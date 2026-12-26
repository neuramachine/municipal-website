"""Read-only preservation check for the Phase 6B integration."""
import json
from pathlib import Path
from urllib.request import urlopen
from inputs import WORK, FILES, sha, read, ro, check, digest

def capture():
    state = json.load(urlopen('http://127.0.0.1:32240/state',timeout=10))
    r = state['result']
    c = r['candidate']
    p = Path(c['path'])
    check(p == WORK/'candidates/31-bdbddb098e97' and sha(p/'release.json') == c['manifest']
          == '22da680b5bff96b0161f310475dbd71228a416ae22a4de529b3d8c78a9be4a07','Unexpected proposal')
    m = read(p/'release.json')
    check(m['snapshot']==c['summary']['snapshot'] and all(sha(p/'site'/k)==v for k,v in m['files'].items()), 'Changed parent')
    t = read(p/'site/resident/timeline.json')
    data = read(p/'site/resident/content.json')
    counts = dict(documents=len(m['citations']),decisions=sum(x['is_decision']==1 for x in t['records']),
                  **{k:len(t[k]) for k in ('events','issues','links','questions')},briefs=len(data['decision_briefs']),
                  **{k:len(data['comparisons'][k]) for k in ('groups','chains','steps','conflicts')})
    check(list(counts.values())==[2353,331,871,180,527,983,10,7,9,24,5],'Unexpected counts')
    with ro(WORK/'updates.sqlite3') as db:
        approvals = {k:digest([list(x) for x in db.execute('select * from '+k+' order by rowid')])
                     for k in ('reviews','exposure','scans')}
    return dict(counts=counts,manifest=c['manifest'],snapshot=m['snapshot'],path=str(p),scan=r['scan'],
                approved=digest(r['admissions']),history=approvals,verified_files=len(m['files']),
                package=digest(m['files']),historical={str(k):sha(k) for k in FILES[3:5]})

if __name__=='__main__':
    print(json.dumps(capture(),indent=2))
