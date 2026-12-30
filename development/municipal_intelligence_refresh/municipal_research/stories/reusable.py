"""Optional private assertion annotations within the two existing investigations and referee."""
from collections import Counter
from ..contracts import STR, array, choice, digest, encode, obj

ROLES=('direct','context','qualification','contrary')
STATES=('explicit_negative','document_absence','unresolved','conflicting','unexamined','restricted')
FIELDS=('answer','limit','effect','role','event_date','deadline','when','change')
GUIDE="""
After the copy, use any remaining space for concise private findings. Include useful material
outside the answers, even from background sources. Never expand the copy for this. Return []
if none. Give each a short unique key, scope in subject, a Hebrew statement, its inseparable
limit and a brief source reason. Cite checked IDs by function: direct, context, qualification,
contrary. Attach necessary headers, units, exclusions, dates with roles, actors, conditions,
scope, status and later changes as applicable. Use facets for useful role/value pairs only.
Describe a proven relationship in relation and cite all sides. Use requires for other necessary
finding keys. No links by association. In anchors copy exact distinctive spans from your copy
and name the field. Use [] for independent material. For gaps give the specific scope and
possible resolving evidence. Distinguish recorded refusal from silence, conflicting accounts,
unresolved, unexamined or inaccessible material. Never generalize an absence. No personal data."""
RESOLVE="""
Also resolve only the supplied private finding differences against checked passages and images.
Group competing IDs in compared once each, including omissions. Supply the faithful findings
or [] to withhold, with reason and every inspected image handle. Match anchors to final copy.
These findings cannot determine the resident copy. Follow the private finding rules below.
""" + GUIDE


def finding(handles):
    return obj(key=STR,subject=STR,statement=STR,limit=STR,reason=STR,relation=STR,requires=array(STR),
               facets=array(obj(role=STR,value=STR)),anchors=array(obj(field=choice(*FIELDS),span=STR)),
               gaps=array(obj(state=choice(*STATES),detail=STR,resolve=STR)),
               **{k:array(choice(*handles)) for k in ROLES})


def differences(first,second):
    remaining={'B'+str(n):r for n,r in enumerate(second)}
    same,other=[],{}
    for n,r in enumerate(first):
        match=next((k for k,v in remaining.items() if r==v),None)
        if match:
            same.append((remaining.pop(match),dict(result='confirmed',compared=['A'+str(n),match])))
        else:
            other['A'+str(n)]=r
    return same,other|remaining


def referee(packet,rules,schema,other,limit):
    if other and len(encode(packet))+len(encode(other))+len(rules+RESOLVE)+1200<=limit:
        packet=dict(packet,private_differences=other)
        group=obj(compared=array(choice(*other)),reason=STR,pages=array(choice(*packet['pages'])),
                  findings=array(finding(packet['passages'])))
        return packet,rules+RESOLVE,obj(**schema['properties'],private_checks=array(group))
    return packet,rules,schema


def settle(same,other,checks,passages):
    accepted=list(same)
    counts=Counter(k for c in checks for k in c['compared'])
    for c in checks:
        ids=c['compared']
        if not ids or not c['reason'].strip() or any(k not in other or counts[k]!=1 for k in ids):
            continue
        for f in c['findings']:
            refs={p for role in ROLES for p in f[role]}
            if not refs<=passages.keys() or not all(set(passages[p]['pages'])<=set(c['pages']) for p in refs):
                continue
            accepted.append((f,dict(result='corrected',compared=ids,reason=c['reason'],pages=c['pages'])))
    return accepted


def normalize(entries,keys,items,receipts):
    """A disputed or truncated mapping has no authority over other copy or findings."""
    counts=Counter(f['key'] for f,_ in entries)
    out={}
    for f,verdict in entries:
        name=f['key']
        if (not name.strip() or counts[name]!=1 or not f['direct'] or
            not all(f[x].strip() for x in ('subject','statement','reason')) or
            any(p not in keys for role in ROLES for p in f[role]) or
            any(not g['detail'].strip() for g in f['gaps'])):
            continue
        anchors=[]
        for a in f['anchors']:
            matches=[t for t in items if a['span'].strip() and a['span'] in t['row'][a['field']]]
            if len(matches)!=1:
                break
            anchors.append(dict(a,review=matches[0]['review']))
        else:
            record=dict(f,anchors=anchors)
            del record['key']
            record.update({role:[keys[k] for k in f[role]] for role in ROLES})
            out[name]=dict(finding=record,verdict=verdict,review=digest([receipts,verdict,record]))
    return out
