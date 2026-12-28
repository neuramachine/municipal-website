"""Incremental, private resident investigations. This module never infers meaning."""
from copy import deepcopy
from pathlib import Path
import re

import resident_questions as questions
import resident_sources as sources
import story_inbox
from inputs import check, digest, read, sha
from municipal_research import permit
from subject_sources import rank, words


def all_questions(data):
    return {q['id']:q for p in data['projects'] for q in p['questions']}


def observe(city, originals, classification=None):
    """An arrival is an observation by the archive, not the date printed in a PDF."""
    check(all(info['code']==city and info['sha']==h for h, info in originals.items()),
          'Different authority or document')
    return story_inbox.observation(str(city), originals, set(originals), classification or {})


def assignment(data, before, after, hints=None):
    """Offer leads, including low-ranked questions, to one researcher per change.

    Archive identity and existing dependencies are facts. Search order is only
    a convenience. Only the researcher can decide impact or open a new subject.
    """
    check(before['parent']==after['parent'],'Mixed investigation scopes')
    changes = story_inbox.changes(before,after)
    if not changes:
        return None
    rows = questions.inventory_rows(data)
    directory = all_questions(data)
    terms = {k:set(words(' '.join((q['title'],q['teaser'],q['versions'][-1]['answer'],
             q['versions'][-1]['lead'])))) for k,q in directory.items()}
    entries = {}
    affected = set()
    for h,why in changes.items():
        exact = questions.affected(rows,{h})
        affected.update(exact)
        permitted = after['rows'].get(h,{}).get('reader',False)
        leads = rank(terms,set(words((hints or {}).get(h,'')))) if permitted else []
        entries[h] = dict(**why, permitted=permitted, required=exact,
                          leads=[k for k in leads if k not in exact])
    # Access-denied files, old conversations and resident preferences never enter the packet.
    index = {k:dict(title=q['title'],prior=q['versions'][-1]['revision']) for k,q in directory.items()}
    return dict(version=digest([before['version'],after['version'],index,entries]),
                before=before['version'],after=after['version'],documents=entries,
                affected=sorted(affected),questions=index,
                instruction='Inspect the actual permitted evidence and prior dependencies. You choose which '
                'questions to revisit or open. Account for each changed document and all required references. '
                'Distinguish a repeated mention, a changed answer, a correction and a remaining uncertainty. '
                'Lead the answer with the practical conclusion or the specific fact still unverified. '
                'Use your judgment about what matters now: service availability, a verified actionable '
                'deadline, material progress, a surprising finding, financial significance, a documented '
                'place link, what changes for a follower of this exact question, or a consequential unknown. '
                'Explain the concrete consequence in effect. Do not invent urgency, infer personal interests '
                'or treat proximity as applicability. Keep repeated facts and unchanged answers silent. '
                'Separate execution from availability. Explain what a correction replaces and why. '
                'Record claim, reason, limits, action, evidence and notification per affected question for '
                'independent review. Search order never constitutes evidence.')


def without(data, denied):
    """Do not fall back to stale advice when a cited source loses permission."""
    dirty = set(questions.affected(questions.inventory_rows(data), set(denied)))
    if not dirty:
        return data
    result = deepcopy(data)
    for p in result['projects']:
        p['questions'] = [q for q in p['questions'] if q['id'] not in dirty]
        p['matches'] = [m for m in p['matches'] if m.get('question') not in dirty]
    result['projects'] = [p for p in result['projects'] if p['questions']]
    for interest in result['interests']:
        interest['picks'] = [v for v in interest['picks'] if v['question'] not in dirty]
    result['interests'] = [v for v in result['interests'] if v['picks']]
    result['notices'] = questions.announcements(result['projects'])
    # Lenses are compiled from the surviving revisions, never copied across a withdrawal.
    result.pop('continuing',None)
    return result


def packet(root, stage, data, code, watched):
    tag = stage['phase']
    check(re.fullmatch('[a-z0-9-]+',tag) and stage['city']==code and stage['human'] is False
          and stage['publication'] is False,'Wrong review scope')
    folder = permit.private(root/'reviews')
    def load(name):
        check(re.fullmatch('[a-z0-9-]+',name),'Invalid review key')
        file = permit.private(folder/(name+'.json'))
        check(sha(file)==stage['files'][name], 'Changed review '+name)
        watched.add(file)
        return read(file)
    language = stage['language']
    translation = load(language+'-language')
    load(language+'-translation')
    bundle = load(tag+'-packet')
    initial = load(tag+'-initial')
    other = load(tag+'-independent')
    ids = set(bundle['questions'])
    quiet = stage.get('unchanged',{})
    check(bundle['code']==code and bundle['as_of']==data['as_of'] and
          initial['packet_sha256']==other['packet_sha256']==stage['files'][tag+'-packet']
          and initial['human'] is other['human'] is False and other['method'] and
          initial['method'] and initial['method']!=other['method']
          and set(initial['answers'])==set(other['answers'])==ids
          and not (set(stage['answers']) & quiet.keys())
          and stage['answers'].keys() | quiet.keys()==ids,
          'Incomplete independent source review')
    arbs = load(tag+'-adjudication') if tag+'-adjudication' in stage['files'] else {}
    if arbs:
        check(arbs['human'] is False and arbs['packet_sha256']==other['packet_sha256']
              and arbs['method'] and set(arbs['answers'])<=ids,'Unbound adjudication')
    refs, titles = {}, {}
    prior = {}
    sections = {}
    for q in all_questions(data).values():
        for v in q['versions']:
            for proof in v['proof']:
                if 'page' in proof:
                    prior[proof['image'],proof['page']] = proof
                elif 'section' in proof:
                    sections[proof['sha'],proof['section']] = proof
    anchors = sources.checked_input(root,language,code,watched,
            prior={(p['sha'],p['page'],p['image']) for p in prior.values()})
    if 'context_sha256' in translation:
        context = load(language+'-context')
        check(translation['context_sha256']==stage['files'][language+'-context']
              and len(translation['context'])==len(context['passages'])
              and all(x['result']=='confirmed' and x['reason'] for x in translation['context'])
              and any(o['image']==context['physical']['image'] for o in bundle['originals'].values())
              and any(o['sectionText']==context['section'] for o in bundle['scope']['sections'].values()),
              'Different prior reading or unconfirmed context')
    for k,w in bundle['scope'].get('sections',{}).items():
        earlier = sections[w['sha'],w['section']]
        check(k not in bundle['originals'] and earlier['sectionText']==w['sectionText'],
              'Different archived passage')
        refs[k] = {n:v for n,v in earlier.items() if n not in ('title','note')}
        titles[w['sha']] = earlier['title']
    for k,p in bundle['originals'].items():
        image = permit.private(Path(p['file']))
        check(sha(image)==p['image'] and p['period'] in ('prior','new'),'Different physical page')
        watched.add(image)
        earlier = prior.get((p['image'],p['page']))
        if k in anchors:
            item = anchors[k]
            check(p['page']==item['page'] and p['image']==item['image'], 'Changed evidence anchor')
            if earlier:
                # A fresh reading of an older page retains its locator. Its
                # changed interpretation belongs to the new review receipt.
                check(earlier['sha']==item['sha'] and earlier['doc']==item['doc'],
                      'Different original for same page')
                item = {n:v for n,v in earlier.items() if n not in ('note','title')}
            else:
                check(p['period']=='new' and image.parent==root/'originals','Missing earlier review')
        else:
            check(earlier and p['period']=='prior','Missing independently checked source')
            item = {n:v for n,v in earlier.items() if n not in ('note','title')}
        refs[k] = item
        title = stage['titles'].get(k) or (earlier and earlier['title'])
        check(title,'Absent citation label')
        titles[item['sha']] = title
    for k in ids:
        first,blind = initial['answers'][k],other['answers'][k]
        allowed=set(refs)
        if k in quiet and bundle['scope'].get('classification'):
            allowed.add('scope.classification')
        for judgment in (first,blind):
            check(judgment['answer'] and judgment['reason'] and judgment['evidence']
                  and set(judgment['evidence'])<=allowed, 'Unsupported initial or independent reading')
        final = arbs.get('answers',{}).get(k)
        check(final or (first['label'],first['notice'])==(blind['label'],blind['notice']),
              'Unresolved source disagreement')
        if final:
            check(final['reason'] and final['evidence'] and set(final['evidence'])<=allowed,
                  'Unknown adjudicated reference')
        if k in quiet:
            current=all_questions(data)
            check(quiet[k] and questions.decision(first,blind,final)=='silent'
                  and all(current[q]['versions'][-1]['revision']==v for q,v in quiet[k].items()),
                  'Unconfirmed or stale decision to retain previous answer')
        else:
            check((final or blind)['label']==stage['answers'][k]['outcome']
                  and (final or blind)['label'] in ('supported','partial'),
                  'Unresolved source support')
    return initial['answers'], other['answers'], arbs.get('answers',{}), refs, titles


def append(data, stage, reviews, *, expected):
    """Integrate a checked response once. The request names exact prior revisions."""
    first, independent, arb, refs, titles = reviews
    result = deepcopy(data)
    result.pop('continuing',None)
    existing = {p['id']:p for p in result['projects']}
    ids = set(all_questions(result))
    handled = set()
    for spec in stage['projects']:
        ident = spec['id']
        p = existing.get(ident)
        if p is None:
            p = dict(id=ident,icon=spec['icon'],label=spec['label'],matches=[],questions=[])
            result['projects'].append(p)
            existing[ident] = p
        # A later source can add useful context to just one of two answers.
        # Rewriting the other one creates a false revision and a false alert.
        members={q['id']:q for q in p['questions']}
        target=[s['id'] for s in spec['questions']]
        check(p['label']==spec['label'] and target and len(set(target))==len(target),
              'Duplicate question or different investigation')
        for s in spec['questions']:
            q=members.get(s['id'])
            if q is None:
                check(s['id'] not in ids and expected[s['id']] is None,'Duplicate question identity')
                ids.add(s['id'])
                q=dict(id=s['id'],title=s['title'],teaser=s['teaser'],versions=[])
                p['questions'].append(q)
            k = s['key']
            check(k not in handled and q['title']==s['title'],'Question key was reassigned')
            handled.add(k)
            history = q['versions']
            prev = history[-1] if history else None
            check((prev['revision'] if prev else None)==expected[q['id']], 'Stale answer context')
            copy = dict(stage['answers'][k],when=spec['when'],message=spec['message'],
                        coverage=spec['coverage'],development=digest([ident,stage['files'][stage['phase']+'-packet']]))
            v = questions.reviewed_version(copy,first[k],independent[k],arb.get(k),refs,prev,
                                           stage['phase'],titles)
            if k in arb:
                v['scope'] = arb[k]['label']
                v['revision'] = digest({n:x for n,x in v.items() if n!='revision'})
            v['decisions'] = []
            if copy.get('retain_decisions'):
                check(prev and {(r['sha'],r.get('page'),r.get('section')) for r in prev['proof']}
                      <= {(r['sha'],r.get('page'),r.get('section')) for r in v['proof']},
                      'Cannot carry a prior decision without its original evidence')
                v['decisions'] = prev['decisions']
            history.append(v)
    check(handled==set(independent)-stage.get('unchanged',{}).keys()
          and handled==set(stage['answers']) and len(ids)==len(all_questions(result)),
          'Wrong question coverage')
    result['notices'] = questions.announcements(result['projects'])
    return result
