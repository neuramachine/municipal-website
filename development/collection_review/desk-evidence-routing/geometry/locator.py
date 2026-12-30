"""Additional page-level alignment features. No interpretation of any number."""
from pathlib import Path
import importlib.util,re,math
spec=importlib.util.spec_from_file_location('basic',Path(__file__).resolve().parents[1]/'locator.py')
basic=importlib.util.module_from_spec(spec)
spec.loader.exec_module(basic)
choose,score=basic.choose,basic.score

def alignment(text,rows):
    compact=''.join(text.split())
    values=[s for row in rows for s in row]
    absent=[s for s in values if s not in text]
    unordered=[s for s in absent if s not in compact]
    fragments=[v for v in re.split(r'[^\d./:–,\-\s]+',text[:650]) if any(c.isdigit() for c in v)]
    return [len(values),len(absent),len(unordered),len(absent)/max(1,len(values)),
        *[max((sum(c.isdigit() for c in v)for v in vs),default=0)for vs in (absent,unordered)],
        *[max((sum(not c.isdigit() for c in v)for v in vs),default=0)for vs in (absent,unordered)],
        max((len(re.findall(r'\d+',v))for v in fragments if '\n' in v.strip()),default=0),
        max((len(v.strip().splitlines()) for v in fragments),default=0)]

def features(p):
    for n,row in enumerate(basic.features(p),1):
        k=str(n)
        yield [*row,*alignment(p['excerpts'].get(k,''),p.get('number_rows',{}).get(k,[]))]
def select(p,model):
    if p.get('compact_review')!=4 or p.get('date_warnings') or p.get('graphic_page') or p.get('scan',{}).get('mode','local')!='local':
        return []
    return choose([score(x,model)for x in features(p)],model['threshold'])
