"""Let the investigator choose searches, source pages, ordering, and when to stop."""
from collections import defaultdict
import re
import unicodedata
from ..contracts import require, obj, STR, INT, array, digest, encode

PICK = obj(doc=STR, pages=array(INT))
QUERY = obj(terms=array(STR), offset=INT)
PLAN = obj(searches=array(QUERY), reason=STR)
CHOICE = obj(open=array(PICK), searches=array(QUERY), reason=STR)
STAGED = obj(open=array(PICK), searches=array(QUERY), reason=STR, read_first=INT)
TOPICS = obj(subjects=array(obj(topic=STR, documents=array(STR), reason=STR)), reason=STR)

SEARCH = """Act as a resourceful municipal researcher. Find original evidence to reconstruct this
subject across the whole collection over time. No existing article or target events are available.
Propose up to 10 short Hebrew search queries. Each terms array is AND on ONE physical page, independent
of word order. Each term is a literal substring ignoring spaces and punctuation. A multiword term
must occur together. Use distinctive terms alone too. Try alternate forms and spellings. Offset=0
for each new query. The search also uses public catalogue titles as leads only. No claims yet."""
SELECT = """You have an archive search browser. Choose which originals to read and whether to keep
looking. Build a thorough history, including earlier and later actions, objections and missing proof.
Look across different documents and document types, not only votes. Distinguish different projects
or similarly named entities. A single file may contain several unrelated projects. Search snippets,
listings and file labels are clues only. Prefer specific records with substantive details and
look for adjacent continuations, units, approval lines, meeting dates and relevant first pages.
Keep the pages that establish dates and scope as well as the passage describing the action.
The notebook shows earlier proposed pages even when a later search displaced them. Review it
before final selection, checking for distinct records from different times. A matching page can
be an agenda or a passing reference. Look for the substantive discussion and its outcome.
Use the requested page numbers (1 through total) with the supplied doc handle. Use open as your
complete best selection so far including earlier picks you want to KEEP. Choose within the per-topic
document and page maximums. When available, use the remaining searches deliberately: follow a new
lead, test for missing changes, correct references, page an unfinished query with its next offset,
or use shorter/alternative Hebrew phrases. When ready or on the last round use searches=[]. Give
a short reason for selection and gaps. Do not copy snippet claims as factual findings."""
READ_FIRST = """When the first readings could change which pages you need, put priority pages first
in open and set read_first to how many to inspect now. Leave room within the page limit. Return no
searches in this case. After those pages are independently checked you can use one remaining
selection round to choose the rest, including other pages in any of your shortlisted documents.
You can revise the provisional choices based on the gaps. To keep searching or read the whole
selection without a second choice, set read_first to zero. Account for significant earlier leads
that would be left unread in your reason. A full page allowance is not a target."""
PREVIEW = """Every page selected will be read independently at least twice. If a preview could
help, put those pages first, set read_first to their count and return no searches. Use one remaining
round to see short native text extracts, drop or add pages before sending images. Otherwise set
read_first to zero. Favor complete evidence for distinct actions over filling the page quota."""
NOMINATE = """Browse these municipal catalogue clues with no assigned topic. Suggest subjects of
concrete resident interest worth investigating. Prefer a specific evolving story over broad subject
areas. Consider non-decision evidence, implementation, costs, access, dates and conflicting signals.
Supply up to the requested number, a neutral Hebrew topic label without conclusions, exact document
handles, and a short reason to investigate. Distinct documents may be related or merely share a word.
No factual claims from these locators."""


def norm(value):
    return ''.join(c for c in unicodedata.normalize('NFKD', value).casefold() if c.isalnum())


def around(text, terms):
    chars, offsets = [], []
    for i, ch in enumerate(text):
        value = norm(ch)
        chars.extend(value)
        offsets.extend([i]*len(value))
    line = ''.join(chars)
    hits = [offsets[line.index(t)] for t in terms if t in line]
    if not hits:
        return text[:200]
    start = max(0, min(hits)-72)
    excerpt = text[start:start+216]
    if max(hits) >= start+216:
        excerpt += ' … '+text[max(hits)-38:max(hits)+65]
    return excerpt


class Browser:
    """No familiarity, website metadata or reference-based ranking. Query pagination is explicit."""
    def __init__(self, inv, blocked=()):
        self.inv = inv
        self.docs = {}
        self.listing, self.rows, self.heads = {}, {}, {}
        for h, d in sorted(inv.handles.items()):
            if h in blocked or not inv.state[d]['searchable']:
                continue
            key = 'd'+h[:7]
            require(key not in self.docs, 'Ambiguous browser handle')
            self.docs[key] = d
            self.rows[key] = {n:norm(v) for n,v in inv.text[d].items() if v}
            listing = inv.listings.get(d) or {}
            self.listing[key] = ' '.join(str(listing.get(k) or '') for k in ('title','label')).strip()[:185]
            self.heads[key] = inv.text[d].get(1,'')[:110]

    def summary(self, key):
        return dict(doc=key,total=self.inv.state[self.docs[key]]['total'],listing=self.listing[key],lead=self.heads[key])

    def panel(self, requests, limit=90):
        cards, items = {}, []
        seen = set()
        for q in requests:
            terms = tuple(sorted(set(norm(s) for s in q['terms'] if norm(s))))
            offset = q['offset']
            if not terms or len(terms)>7 or any(len(t)>72 for t in terms) or (terms,offset) in seen or offset<0:
                continue
            seen.add((terms,offset))
            hits = []
            for key, pages in self.rows.items():
                scores = []
                for n, text in pages.items():
                    if all(t in text for t in terms):
                        scores.append((sum(text.count(t) for t in terms),n))
                scores.sort(key=lambda row:(-row[0],row[1]))
                listed = norm(self.listing[key])
                title = all(t in listed for t in terms)
                if scores or title:
                    hits.append((key,scores,title))
            hits.sort(key=lambda r:(-int(r[2]),-bool(r[1]),-sum(freq for freq,_ in r[1]),r[0]))
            width = max(8,limit//max(1,min(10,len(requests))))
            batch = hits[offset:offset+width]
            selected = []
            for key,scores,title in batch:
                card = cards.setdefault(key,dict(**self.summary(key),matches={}))
                selected.append(key)
                for freq,n in scores[:4]:
                    if len(card['matches'])>=5:
                        break
                    card['matches'].setdefault(str(n),around(self.inv.text[self.docs[key]][n],terms))
            items.append(dict(query=q,count=len(hits),documents=selected,
                              next=offset+len(batch) if offset+len(batch)<len(hits) else -1))
            if len(items)==10:
                break
        # Bounded packets. Keep every selected document visible, shortening snippet windows first.
        for width in (210,135,70,36):
            if len(encode(cards))<52500:
                break
            for x in cards.values():
                x['lead']=x['lead'][:width//2]
                x['listing']=x['listing'][:width]
                x['matches']={n:s[:width] for n,s in x['matches'].items()}
        return dict(results=items,cards=list(cards.values()))

    def validate(self, selections, visible, limits):
        pairs, docs, errors = [], set(), []
        for entry in selections:
            doc = entry['doc']
            if doc not in visible or doc not in self.docs:
                errors.append('Unseen document '+doc[:25])
                continue
            state = self.inv.state[self.docs[doc]]
            for n in entry['pages']:
                if n not in state['allowed']:
                    errors.append(f'Unknown page {doc}/{n} of {state["total"]}')
                elif (doc,n) not in pairs:
                    if len(pairs)>=limits['pages'] or (doc not in docs and len(docs)>=limits['documents']):
                        errors.append(f'Over reading budget: {doc}/{n} was not selected')
                    else:
                        pairs.append((doc,n))
                        docs.add(doc)
        return pairs, sorted(set(errors))

    def choose(self, case, topic, leads=(), *, adaptive=False):
        limits = case.limits
        native=getattr(case,'scope',{}).get('language')=='he'
        available = dict(documents=limits['documents'],pages=limits['pages'])
        body = dict(subject=topic,limits=available)
        plan = case.ask('investigate',SEARCH,body,PLAN)
        prior, visible, pairs, issues = [], set(), [], []
        shortlist=defaultdict(set)
        for step in range(limits['searches']):
            board = self.panel(plan['searches'])
            if step==0:
                for key in leads:
                    if key in self.docs and not any(card['doc']==key for card in board['cards']):
                        board['cards'].append(self.summary(key))
            visible.update(card['doc'] for card in board['cards'])
            for k,n in pairs:
                shortlist[k].add(n)
            old = [self.summary(k) for k in sorted(set(k for k,n in pairs))]
            packet = dict(**body,**board,previous=prior[-3:],selected=old,corrections=issues[:14],
                          rounds_remaining=limits['searches']-step-1)
            notebook=[]
            for key,numbers in shortlist.items():
                entry=dict(**self.summary(key),proposed={str(n):self.inv.text[self.docs[key]].get(n,'')[:110]
                                                        for n in sorted(numbers)})
                notebook.append(entry)
            can_pause=adaptive and packet['rounds_remaining']>0 and limits['pages']>1
            task=SEARCH+' '+SELECT+(' '+(PREVIEW if native else READ_FIRST) if can_pause else '')
            if native:
                # A document can occur on multiple query pages, in the shortlist and in
                # the previous selection. Send its text once, keeping every page handle.
                by_doc={x['doc']:x for x in packet['cards']}
                packet['selected']=pairs
                packet['previous']=[dict(why=x['why'],searches=x['searches']) for x in prior[-3:]]
                for entry in notebook:
                    card=by_doc.get(entry['doc'])
                    if card:
                        for k in ('total','listing','lead'):
                            del entry[k]
                    # The deliberation and all physical page numbers survive across rounds.
                    # Preview text is fetched once after the investigator chooses a shortlist.
                    entry['proposed']=list(map(int,entry['proposed']))
                for card in packet['cards']:
                    if card['listing'] and card.get('matches') or not card['lead']:
                        del card['lead']
                    if not card['listing']:
                        del card['listing']
            if len(encode(packet))+len(encode(notebook))+len(task)+1000<limits['characters']:
                packet['notebook']=notebook
            else:
                packet['notebook']={k:sorted(v)for k,v in shortlist.items()}
            plan = case.ask('select',task,packet,STAGED if can_pause else CHOICE)
            pairs,issues = self.validate(plan['open'],visible,limits)
            early=plan.get('read_first',0) if can_pause else 0
            if early and (type(early) is not int or not 0<early<=len(pairs) or
                          (not native and early>=limits['pages']) or plan['searches']):
                issues.append('Use zero while searching or choose a valid first set with page capacity left')
            prior.append(dict(open=plan['open'][:10],why=plan['reason'][:780],
                              searches=[x['query']for x in board['results']]))
            if not (issues or plan['searches']):
                break
        result=dict(pages=[dict(doc=k,physical=n,sha=self.inv.docs[self.docs[k]]['sha']) for k,n in pairs],
                    gaps=issues,plan=plan['reason'])
        if early:
            for doc,n in pairs:
                shortlist[doc].add(n)
            result['checkpoint']=dict(count=early,leads=[dict(doc=k,pages=sorted(v))for k,v in shortlist.items()])
        return result

    def unprompted(self, case, count):
        """Cover every searchable document, without a seeded subject, expected answer or hidden shortlist."""
        keys = sorted(self.docs)
        leads = []
        for start in range(0,len(keys),80):
            group = keys[start:start+80]
            rows = []
            for k in group:
                card=self.summary(k)
                native=self.inv.text[self.docs[k]]
                nums=sorted(self.rows[k])
                card['other']=[native[n][:105]for n in dict.fromkeys([nums[len(nums)//2],nums[-1]]) if n!=1]
                if getattr(case,'scope',{}).get('language')=='he':
                    card['other']=list(dict.fromkeys(v for v in card['other'] if v and v!=card['lead']))
                    card={k:v for k,v in card.items() if v}
                rows.append(card)
            suggestions=case.ask('browse',NOMINATE,dict(documents=rows,maximum=6),TOPICS)
            for entry in suggestions['subjects'][:6]:
                docs = sorted(set(entry['documents']) & set(group))
                if docs:
                    leads.append(dict(topic=entry['topic'][:180],documents=docs,reason=entry['reason'][:350]))
        verdict=case.ask('choose subjects',NOMINATE+" Choose the strongest distinct subjects across these lists. "
                         "Check the reasons as leads only. Include subjects that can be tracked over time.",
                         dict(nominations=leads,maximum=count),TOPICS)
        return self.chosen(verdict,self.docs,count)

    @staticmethod
    def chosen(verdict, documents, count):
        """Keep the investigator's order. Persisted JSON maps have their keys sorted."""
        chosen={}
        for rec in verdict['subjects']:
            title=rec['topic'].strip()
            nominations=sorted(set(rec['documents']) & documents.keys())
            if 0<len(title)<=180 and nominations:
                chosen.setdefault(title,nominations[:8])
            if len(chosen)>=count:
                break
        return chosen

