"""Compute metrics only from separately reviewed, source-bound judgments.

The reviewer first records an independent reference from original evidence.
Only after that can the evaluation compare both systems' predictions and inspect
citations. The receipt contains the resulting aligned topic IDs and claim checks.
"""
import ledger as L
from . import evidence as E


def summarize(records,assessments):
    L.require(assessments and len({r['id'] for r in assessments})==len(assessments),
              'No reviews or duplicate reviews')
    groups={'candidate':[]}
    if all('baseline' in records[r['id']] for r in assessments):
        groups['baseline']=[]
    for audit in assessments:
        current=records[audit['id']]
        L.require(audit['sha256']==current['sha256'] and audit['prediction_sha256']==E.digest(current),
                  'Assessment does not bind this original and result')
        L.require(audit['result'] in ('confirmed','corrected') and audit['source_only'] is True
                  and audit['reviewer'].strip() and audit['source_reference'].strip()
                  and audit['independent_record'].strip() and audit['reason'].strip(),
                  'Independent source validation incomplete')
        gold=audit['reference_topics']
        L.require(isinstance(gold,list) and len(gold)==len(set(gold)),'Duplicate reference topic')
        for system,rows in groups.items():
            a=audit[system]
            keys=set(current[system])
            L.require(set(a['metadata'])=={'municipality','role','title','date'}
                      and set(a['citations'])==keys and
                      set(a['topics'])=={k for k in keys if k.startswith('topic/')},
                      'Incomplete field or citation checks')
            L.require(all(type(v) is bool for v in [*a['metadata'].values(),*a['citations'].values(),
                                                     a['false_approval']]),'Unresolved checks')
            # A supported topic beyond a sampled list must not be called false.
            # Require an explicit source finding of unsupported evidence.
            aligned=[v for v in a['topics'].values() if v in gold]
            L.require(len(set(aligned))==len(aligned) and
                      set(a['topics'].values())<=set(gold)|{'unsupported','supported_extra'},
                      'Missing topic decision or duplicated match')
            if system=='candidate' and 'units' in current:
                L.require(set(a['sections'])==set(current['units']) and
                          all(type(v) is bool for v in a['sections'].values()),'Incomplete section checks')
                L.require(a['fidelity'] in ('verified','failed','not_applicable','held') and
                          a['outcome'] in ('correct_hold','unnecessary_hold','correct_resolution',
                                           'incorrect_approval','incorrect_exclusion'),
                          'Incomplete disposition or text review')
                L.require(a['false_approval']==(a['outcome']=='incorrect_approval') and
                          (a['outcome'] in ('correct_hold','unnecessary_hold'))==(current['candidate_status']=='held'),
                          'Disposition does not match saved state')
                L.require((a['fidelity']=='not_applicable')==(not current['proof_needed'] or
                          current['candidate_status']=='excluded'),'Wrong text verification scope')
            rows.append((a,len(aligned),len(gold)))
    metrics={}
    for system,rows in groups.items():
        def ratio(a,b):
            return a/b if b else None
        metrics[system]=dict(
            metadata_accuracy={k:sum(r['metadata'][k] for r,_,_ in rows)/len(rows)
                               for k in ('municipality','role','title','date')},
            topic_precision=ratio(sum(v!='unsupported' for r,_,_ in rows for v in r['topics'].values()),
                                  sum(len(r['topics']) for r,_,_ in rows)),
            topic_recall=ratio(sum(n for _,n,_ in rows),sum(n for _,_,n in rows)),
            unsupported_topics=sum(v=='unsupported' for r,_,_ in rows for v in r['topics'].values()),
            citation_validity=ratio(sum(sum(r['citations'].values()) for r,_,_ in rows),
                                    sum(len(r['citations']) for r,_,_ in rows)),
            false_approvals=sum(r['false_approval'] for r,_,_ in rows))
        if all('sections' in r for r,_,_ in rows) and system=='candidate':
            from collections import Counter
            metrics[system].update(missing_sections=sum(not v for r,_,_ in rows for v in r['sections'].values()),
                         outcomes=dict(Counter(r['outcome'] for r,_,_ in rows)),
                         text_fidelity=dict(Counter(r['fidelity'] for r,_,_ in rows)))
    return dict(metrics,reviewed=[r['id'] for r in assessments],
                excluded=sorted(set(records)-{r['id'] for r in assessments}))
