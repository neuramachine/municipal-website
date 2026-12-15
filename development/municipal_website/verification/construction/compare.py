"""Material differences after comparison of the two separate visual passes."""
from select_pages import folder,read,save,check

def batches(kind):
    rows={}
    for path in sorted(folder.glob(kind+'-*.json')):
        batch=read(path)
        check(not rows.keys() & batch.keys(),str(path))
        rows.update(batch)
    return rows

def differences():
    sources=read(folder/'sources.json')
    a,b=batches('initial'),batches('independent')
    check(a.keys()==b.keys()==sources.keys(),'Incomplete comparison')
    # Omission of ancillary works in either excerpt does not negate the shared scope.
    # Flag differences in quantities, authorization, or works within the shared text.
    result={}
    for doc,original in a.items():
        other=b[doc]
        fields=[key for key in ('kind','permit','application','online','date','lot','lot_text',
                'block','parcel','units','buildings') if original.get(key)!=other.get(key)]
        if other.get('role', 'printed')!=original['role']:
            fields.append('role')
        if original['kind']=='start' and original['authority']!=other['authority']:
            fields.append('authority')
        if original['kind']!='start' and original['address']!=other['address']:
            fields.append('address')
        if original['kind']=='utility' or ('חפירה' in original['scope'])!=('חפירה' in other['scope']) or ('קומות' in original['scope'])!=('קומות' in other['scope']):
            fields.append('scope')
        if not other.get('condition'):
            fields.append('condition')
        if fields:
            result[doc]=dict(sha=sources[doc]['sha'],fields={k:[original.get(k),other.get(k)] for k in fields})
    return result

if __name__=='__main__':
    data=differences()
    for d,v in data.items():print(d,v['fields'])
    save(folder/'disagreements.json',data)
