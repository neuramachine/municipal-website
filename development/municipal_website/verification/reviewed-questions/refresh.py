"""Recheck the committed AI reviews against one approved Reader edition. No model or index build."""
import argparse
from datetime import date
import json
import os
from pathlib import Path
import sys
from tempfile import TemporaryDirectory

HERE = Path(__file__).resolve().parent
WEB = HERE.parents[1]
sys.path[:0] = [str(WEB), str(WEB/'deployment/macos')]
from answer_enrichment import reviewed
from answer_records import dependencies, fingerprint, permitted
from enrichment import check, digest, encode
from manage import LOOKUPS, source_package
from reviewed_questions import ReviewedQuestions, wording
from prepare import open_index

SEED = '99e1d365e48bbc30526b522d2ec88972896c89c81c598eca257f2ac0dabdb1ac'


def verified_cards():
    path = HERE/'catalogue.json'
    check(fingerprint(path)==SEED, 'Unexpected reference catalogue')
    check(fingerprint(HERE/'source-reviews.jsonl')=='84fe3c5e34a594d6ad074a6b6350d2eb3af2212aa9d469b1c1727dddcf01bb35'
          and fingerprint(HERE/'reviews.jsonl')=='4189392c73124edfe71a26c03090701d15b1dbd14497487042e181c455ffe09a',
          'Unexpected review ledger')
    reference = json.loads(path.read_bytes())
    cards = {}
    for line in (HERE/'source-reviews.jsonl').read_text().splitlines():
        card = reviewed(json.loads(line))
        key = card['id']
        card['id'] = reference['merged'].get(key,key)
        check(key not in cards, 'Duplicate original review')
        cards[key] = card
    for line in (HERE/'reviews.jsonl').read_text().splitlines():
        review = json.loads(line)
        proof = review.pop('proof')
        other = review['independent']
        card = cards[review['record']]
        check(proof==digest(review) and review['id']==other['id'] and other['reviewer']
              and other['reason'] and other['reference'] and other['uncertainty']
              and review['result']=='confirmed' and review['initial']['label']==other['label']==review['final']
              and card['receipt']==review['receipt']
              and any(all(s[k]==v for k,v in review['source'].items()) for s in card['spans']),
              'Changed wording review')
        if review['final']=='include':
            card['questions'].append(review['question'])
    check(list(cards.values())==reference['cards'], 'Catalogue differs from original reviews')
    return reference['cards']


def evaluate(search, cards):
    rows, retained = [], []
    for card in cards:
        key = card['id']
        reason = search.withheld.get(key)
        row = dict(id=key, receipt=card['receipt'], sources=[s['doc'] for s in card['spans']],
                   withheld={}, eligible=[])
        if reason is not None:
            row.update(reason=reason, action='withhold and review evidence before reuse')
        else:
            for q in card['questions']:
                if len(search.exact[wording(q)])!=1:
                    row['withheld'][q]='ambiguous formulation'
                elif not permitted(q,card):
                    row['withheld'][q]='privacy, date or identifier restriction'
                elif search.eligible(q,card):
                    row['eligible'].append(q)
                else:
                    row['withheld'][q]='specialist '+search.authority(q).name.lower()
            if row['eligible']:
                retained.append(dict(card,questions=row['eligible']))
                row['action']='reuse'
            else:
                row['action']='withhold under existing safeguards'
        rows.append(row)
    return retained,rows


def refresh(root, output):
    folder, manifest = source_package(root.parents[1])
    check(root==folder/'site/resident' and manifest['reader_only'], 'Approved Reader data required')
    for lookup in LOOKUPS:
        check(fingerprint(WEB/'data'/lookup.name)==manifest['files'][str(lookup)],
              'Use the target edition specialist tables')
    cards = verified_cards()
    output.mkdir(mode=0o700, parents=True, exist_ok=False)
    with TemporaryDirectory() as temp:
        os.environ.pop('MUNICIPAL_ANSWER_VERIFIER_API',None)
        index = open_index(root,manifest,temp)
        candidate = Path(temp)/'check.json'
        payload = dict(snapshot=manifest['snapshot'],inputs=dependencies(index),cards=cards)
        candidate.write_text(encode(payload))
        search = ReviewedQuestions(index,root,candidate,fingerprint(candidate))
        retained,rows = evaluate(search,cards)
        spans = [s for c in retained for s in c['spans']]
        summary = dict(snapshot=manifest['snapshot'], checked=len(cards), retained=len(retained),
                       formulations=sum(len(c['questions']) for c in retained),
                       spans=len(spans),documents=len({s['doc'] for s in spans}))
        report = dict(summary,date=date.today().isoformat(),seed=SEED,items=rows)
        (output/'validation.json').write_text(encode(report)+'\n')
        check(retained, 'No eligible reviewed answers')
        result = output/'catalogue.json'
        result.write_text(encode(dict(payload,cards=retained))+'\n')
        print(encode(dict(summary,sha256=fingerprint(result))))


if __name__=='__main__':
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('resident',type=Path)
    parser.add_argument('new_private_directory',type=Path)
    args = parser.parse_args()
    refresh(args.resident.resolve(),args.new_private_directory)
