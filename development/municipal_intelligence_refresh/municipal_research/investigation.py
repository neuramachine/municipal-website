"""Joint source investigation across bounded groups and verified parent revisions. No evaluator or fixture access."""
from collections import Counter,defaultdict
from datetime import date
from decimal import Decimal
import re
import time
from . import assignments as a,contracts as c,evidence,ledger,regions,review,passages,lead,shared
from .coordinator import Case,Stop,FinishDiscovery,InvalidReturn,packet_problem,worker
from .contracts import digest,encode,require,reading_numbers

DATE=re.compile(r'(?<!\d)(\d{4}[-/.]\d{1,2}[-/.]\d{1,2}|\d{1,2}[-/.]\d{1,2}[-/.]\d{4})(?!\d)')
NUMBER=re.compile(r'(?<!\d)-?\d+(?:,\d{3})*(?:\.\d+)?')

def dates(s):
    result=[]
    for value in DATE.findall(s):
        x,y,z=re.split('[-/.]',value)
        if len(x)!=4:
            x,z=z,x
        result.append(date(int(x),int(y),int(z)).isoformat())
    return result

def numbers(s):
    # In a digit-word-digit compound the second hyphen joins a word to
    # a digit. Keep unary signs, including a minus following whitespace.
    s=re.sub(r'(?<=\d)-[^\W\d_]+-(?=\d)', ' ',s).replace('−','-')
    return [n.replace(',','') for n in NUMBER.findall(DATE.sub(' ',s))]+dates(s)

def check_values(text,units,extra=()):
    source=' '.join(reading_numbers.interpreted(u['original'],u.get('word_joins')) for u in units)
    require(set(numbers(text))<=(set(numbers(source))|set(extra)),'Number or date outside cited evidence')

def scope_limit(row,horizon,claims):
    # The inventory boundary can describe a knowledge gap. It is never source evidence.
    if row.get('kind')=='gap':
        text=row['statement']
    elif 'answer' in row and any(g['kind']=='gap' and g.get('coverage_through')==horizon for g in claims):
        text=row['answer']
    else:
        return ''
    return horizon if horizon in dates(text) else ''

def reading(row,pages):
    """The v4/v5 box form is also accepted as provisional input for archived submissions."""
    row=dict(row)
    row.pop('requires',None)  # bound after independent comparison
    h=row['page']
    require(h in pages,'Unknown original page')
    page=pages[h]
    if 'lines' in row:
        lines=row['lines']
        require(lines and all(1<=i<=len(page['lines']) for i in lines)
                and sorted(lines)==list(range(min(lines),max(lines)+1)),'Invalid line selection')
        x,y,r,b=zip(*(page['lines'][i-1] for i in lines))
        row['box']=[min(x),min(y),max(r),max(b)]
        if isinstance(row['status'],dict):
            status=row['status']
            require(status['word_joins'] and status['reason'].strip() and not row['cells'],
                    'Word joins require explained prose')
            row.update(status='supported',word_joins=status['word_joins'],reason=status['reason'])
        else:
            status=row['status'].strip()
            row['status']='supported' if status.lower()=='clear' else 'unresolved'
            row['reason']='' if row['status']=='supported' else status
    require(row['status']=='supported','Uncertain reading. '+row.get('reason',''))
    require(row['original'].strip() and row['english'].strip(),'Missing original or English')
    require(len(row['box'])==4 and any(regions.overlap(row,dict(box=b)) for b in page['lines']),'Unlocated text')
    original=reading_numbers.interpreted(row['original'],row.get('word_joins'))
    require(Counter(numbers(original))==Counter(numbers(row['english'])),'Different numerical reading')
    if 'word_joins' in row:
        require(not reading_numbers.monetary(row['english']) and
                reading_numbers.TOKEN.findall(original)==reading_numbers.TOKEN.findall(row['english']),
                'Word join changed other printed numbers')
    require(not row['cells'] or not regions.words(row)[0],'Inconsistent printed cell boundaries')
    if row['cells']:
        english=row['english'].split('|')
        require(len(english)==len(row['cells']) and all(
            numbers(left)==numbers(right) and bool(left.strip())==bool(right.strip())
            for left,right in zip(row['cells'],english)),'Different translated cell ownership')
    return row

def provisional(response,pages,bindings):
    require(response['reason'].strip(),'Missing reading coverage')
    units,issues=[],[]
    for i,row in enumerate(response['units']):
        try:
            unit=reading(row,pages)
            if 'lines' in unit:
                unit['sequence']=i
            review.canonical(dict(units=[unit]),'translate',{h:h for h in bindings},bindings,{})
            units.append(unit)
        except (ValueError,KeyError,TypeError) as e:
            issues.append(dict(index=i,page=row.get('page'),lines=row.get('lines',[]),
                               table=bool(row.get('cells')),reason=str(e)))
    return review.canonical(dict(units=units),'translate',{h:h for h in bindings},bindings,{}),issues

def label(v):
    return v.strip().casefold()

def references(ids,bank):
    names=list(dict.fromkeys(label(h) for h in ids))
    require(names and set(names)<=bank.keys(),'Missing or foreign citation')
    return names

def table_rows(table,bank,requires=None):
    """Derive a separate, exact monetary record per reviewed numeric cell."""
    require(table['reason'].strip() and 0<table['scale']<=10**8 and table['currency'].strip(),'Incomplete financial scope')
    refs=[label(table[k]) for k in ('header','units','period')]
    require(set(refs)<=bank.keys(),'Unbound financial heading, scale or period')
    head,unit,period=(bank[h] for h in refs)
    roles=table['columns']
    require(len(head['cells'])==len(roles) and roles.count('owner')==1,'Ambiguous column ownership')
    stamp=dates(period['original'])
    require(len(stamp)==1,'Missing or ambiguous report date')
    for h in references(table['rows'],bank):
        row=bank[h]
        require(len(row['cells'])==len(roles) and all(x['sha']==row['sha'] for x in (head,unit,period))
                and row['id']!=head['id'],'Unbound financial row')
        if 'shared' in row:
            require(row['shared']['header'] and row['shared']['header']==head['shared']['passage'],
                    'Different independently checked table header')
        if requires is not None:
            context=set(requires[row['id']])
            headings={u['id'] for u in bank.values() if u['id'] in context and u['cells']}
            require(not headings or head['id'] in headings,'Heading belongs to another table')
            require(not any(u['cells'] and u['id'] in requires[head['id']] for u in bank.values()),
                    'Data row used as a financial heading')
        owner=row['cells'][roles.index('owner')].strip()
        require(owner,'Missing row owner')
        for j,stage in enumerate(roles):
            if stage in ('owner','label','other'):
                continue
            printed=row['cells'][j].strip()
            require(NUMBER.fullmatch(printed) and head['cells'][j].strip(),'Missing printed amount or heading')
            yield dict(subject=owner,stage=stage,cites=sorted(set(refs+[h])),reason=table['reason'],
                       money=dict(printed=printed,amount=format(Decimal(printed.replace(',',''))*table['scale'],'f'),
                                  column=j+1,account=owner,label=head['cells'][j],period=stamp[0],
                                  currency=table['currency'].strip().upper(),scale=str(table['scale']),basis=table['basis'],
                                  row=row['id'],header=head['id'],units=unit['id'],report=period['id']))

def verdicts(out,expected):
    values=defaultdict(list)
    for v in out['verdicts']:
        key=label(v['id'])
        if key in expected:
            values[key].append(v)
    return {k:vs[0] for k,vs in values.items() if len(vs)==1 and vs[0]['reason'].strip()}

def admissible(x,comparison,v):
    """An adjudicator may align meaning across grouping, never invent the second reading."""
    require(v and v['decision']=='confirm','No supported resolution')
    keys=references(v['corroboration'],comparison)
    other=[comparison[k] for k in keys]
    cite='claims' if 'claims' in x else 'cites'
    require(any(set(x[cite]) & set(y[cite]) for y in other),'Unrelated counterpart')
    if x.get('coverage_through'):
        require(any(y.get('coverage_through')==x['coverage_through'] and set(y[cite]) & set(x[cite])
                    for y in other),'Uncorroborated coverage boundary')
    if cite=='cites':
        if x['kind'] in LINKS+('resolution','contradiction','referral'):
            require(any(y['kind']==x['kind'] and set(x[cite]) & set(y[cite]) for y in other),
                    'Missing independent relationship or finding')
        if x.get('target_unit'):
            require(any(y.get('target_unit')==x['target_unit'] for y in other),'Uncorroborated endpoint')
        if x.get('dates'):
            matching={(v['date'],label(v['role'])) for y in other for v in y.get('dates',[])}
            require(all((v['date'],label(v['role'])) in matching for v in x['dates']),'Conflicting date roles')
        if x['kind'] in ('fact','action','report','condition'):
            require(any(y['kind'] in ('fact','action','report','condition') and set(y[cite]) & set(x[cite])
                        for y in other),'Interpretation lacks independent direct evidence')
        require(not (x['kind']=='gap' and not any(y['kind']=='gap' for y in other)), 'Unverified uncertainty')
    return other

LINKS=('connection','distinct','conflict','dependency','decision_link')
EVENTS=('action','inspection','operation','completion','authorization','installation','purchase','delivery')

def time_roles(x,refs,bank,limit):
    expected=set(dates(x['statement']))-{limit}
    values=[]
    for item in x.get('dates',[]):
        cite=label(item['cite'])
        stamp=dates(item['date'])
        role=item['role'].strip()
        require(len(stamp)==1 and stamp[0] in expected and role and cite in refs and
                stamp[0] in dates(bank[cite]['original']),'Date role outside cited evidence')
        values.append(dict(date=stamp[0],role=role,cite=cite))
    require(not values and len(expected)<=1 or {v['date'] for v in values}==expected,
            'Missing or contradictory date roles')
    return sorted(values,key=encode)

class Investigation(Case):
    # Replay of pre-notebook packets supplies only the historical fields.
    # Every initialized application job owns a fresh, private notebook.
    notebook=None
    deferred=frozenset()

    def __init__(self,root,job,simulation,grant,preflight):
        super().__init__(root,job,simulation,grant)
        if preflight is not None:
            preflight.bind(root,job,self.scope)
            require(digest(self.snapshot)==preflight.inventory_digest,'Unapproved snapshot')
            self.preflight=preflight
            self.provider='signed-in Codex on synthetic originals'
        if self.parent:
            with ledger.db(root) as db:
                ledger.validate_revision(db,self.scope['parent'],c.CONTRACT)
            self.prune()
            self.initial=dict(self.graph)
        self.decision_keys={'a'+digest([self.job,k,v])[:14]:k for k,v in self.scope['decisions'].items()}
        self.size=min(self.limits['group_pages'],self.limits['images'])
        self.groups=[]
        self.presented=0
        self.joins=0
        self.queue=[]
        self.bank={}
        self.money=[]
        self.validated={}
        self.aliases={}
        self.requires=dict(self.parent.get('requires',{}))
        self.previous_sources=ledger.source_slice(self.prior_snapshot) if self.parent else {}
        self.notebook=lead.Notebook()
        self.deferred=set()
        self.pending_editions=None
        self.pending_reading=None
        self.shared_pages=defaultdict(set)
        self.studied={}
        with ledger.db(root) as db:
            self.returned=db.execute("select count(*) from turns where job=? and state='returned'",(job,)).fetchone()[0]

    def record(self,phase,key,initial,independent,final,reason,adjudication=None,*,pending=False):
        result='unable_to_judge' if final is None else ('confirmed' if final==initial else 'corrected')
        if pending:
            require(final is None,'Pending review cannot authorize evidence')
            result='validation_incomplete'
        item=dict(phase=phase,initial=initial,independent=independent,adjudication=adjudication,final=final,
                  result=result,reason=reason,method=self.provider,human=False,tasks=self.seq,
                  uncertainty=reason if final is None or final.get('kind')=='gap' else '')
        field=phase+'/'+str(getattr(self,'round',0))+'/'+key
        with ledger.db(self.root,True) as conn:
            conn.execute('insert or ignore into findings values(?,?,?,?)',(self.job,field,digest(item),encode(item)))
            require(conn.execute('select revision from findings where job=? and field=?',
                (self.job,field)).fetchone()[0]==digest(item),'Review drift')
        self.reviews[field]=digest(item)
        if final is None:
            self.holds.append(dict(phase=phase,key=key,result=result,reason=reason))

    def prepare(self,task,role,context):
        rules,schema=a.TASKS[task]
        if task in ('research','editorial') and context.get('restrictions'):
            rules+='\n'+a.RESTRICTED
            schema=c.obj(**schema['properties'],unaffected=c.array(c.STR))
        if role=='author' and task=='research' and self.notebook:
            rules+='\nYour private notebook is provisional. Use it to direct attention only. Reassess it against verified passages.'
            context=dict(context,notebook=self.notebook.summary())
        token=digest([self.job,task,role,self.seq+1])
        packet=dict(version=c.VERSION,task=task,role=role,assignment=token,authority=4100,
                    through=self.scope['horizon'],objective=self.scope['objective'],**context)
        return packet,a.BASE+'\n'+rules,schema

    def ask(self,task,role,context,images=None):
        packet,rules,schema=self.prepare(task,role,context)
        self.seq+=1
        out=self.dispatch(packet,images or {},rules,schema)
        if role=='author' and task in ('discover','research','pursue','inspect_hits','outcome') and self.notebook:
            self.notebook.remember(self.seq,task,out['reason'])
        return out

    def future_cost(self,task,role,context,images):
        """Use the same assignment estimator as dispatch. Reserve actual checked support
        for every remaining editorial batch, plus a potential comparison per batch."""
        turns=tokens=views=required=0
        def include(task,role,context,images):
            nonlocal turns,tokens,views,required
            packet,rules,schema=self.prepare(task,role,context)
            turns+=1
            required+=int(role!='adjudicator')
            tokens+=worker.reserve(packet,images,rules,schema)
            views+=len(images)

        if role=='author' and task in ('reading','research','editorial'):
            include(task,'blind',context,images)
        if role in ('author','blind') and task in ('reading','research','editorial'):
            # The possible alternatives are unknown until both receipts arrive.
            # Reprice actual disputes with all their evidence before adjudication.
            if task=='reading':
                include('reading_review','adjudicator',dict(context,disputes={}),images)
            else:
                include('comparison','adjudicator',dict(context,stage=task,candidates={},comparison={}),images)
        if task=='repair_context' and self.pending_reading:
            include('reading_review','adjudicator',*self.pending_reading)
        if task in ('reading','repair_context') and getattr(self,'immediate_study',False):
            study=dict(passages={},joint_review=False,partial_pages=[])
            for who in ('author','blind'):
                include('research',who,study,{})
            include('comparison','adjudicator',dict(study,stage='research',candidates={},comparison={}),{})

        batches=self.pending_editions
        if batches is None:
            batches=self.editions() or [[]]
        for keys in batches:
            rows={u['id']:u for k in keys for u in self.graph[k]['evidence']}
            bank=self.ordered_bank(rows.values())
            packet=self.editorial_material(keys,bank)
            warnings=lead.restrictions(self,bank.values())
            if warnings:
                packet.update(restrictions=warnings)
            for who in ('author','blind'):
                include('editorial',who,packet,{})
            include('comparison','adjudicator',dict(packet,stage='editorial',candidates={},comparison={}),{})
        return turns,tokens,views,required

    def capacity(self,packet,images,rules,schema,context,spent):
        task,role=packet['task'],packet['role']
        turns,tokens,views,required=self.future_cost(task,role,context,images)
        need=worker.reserve(packet,images,rules,schema)+tokens
        left=self.limits['tokens']-self.tokens
        if spent+1+turns>self.limits['turns']:
            return f'Need {turns+1} turns including review and composition reserve'
        if self.views+len(images)+views>self.limits['image_views']:
            return 'Insufficient image views for independent review reserve'
        if need>left:
            return f'Need reserve {need} including {tokens} for review and composition with {left} tokens remaining'
        # Elapsed time can change on resume. Never drop an already returned turn.
        if spent>=self.returned:
            left=self.start+self.limits['seconds']-time.time()
            # Reserve full timeouts for mandatory roles. A possible disagreement
            # only needs its own timeout once it exists.
            if left<self.limits['turn_seconds']*(required+1):
                return f'Insufficient time reserve for {required+1} required turns'
        return ''

    def dispatch(self,packet,images,rules,schema):
        if packet['task'] in ('discover','pursue','inspect_hits','outcome','screen'):
            issue=self.capacity(packet,images,rules,schema,{},self.seq-1)
            if issue:
                self.seq-=1
                raise FinishDiscovery(issue)
        return super().dispatch(packet,images,rules,schema)

    def problem(self,task,role,context,images=None):
        packet,rules,schema=self.prepare(task,role,context)
        images=images or {}
        issue=packet_problem(packet,images,rules,self.limits)
        if issue:
            return issue
        if self.seq>=self.limits['turns']:
            return 'Assignment budget exhausted'
        if self.views+len(images)>self.limits['image_views']:
            return 'Insufficient image views for this assignment'
        if hasattr(self,'pending_editions'):
            return self.capacity(packet,images,rules,schema,context,self.seq)
        reserve=worker.reserve(packet,images,rules,schema)
        if self.tokens+reserve>self.limits['tokens']:
            return f'Need reserve {reserve} with {self.limits["tokens"]-self.tokens} tokens remaining'
        return ''

    def review_plan(self,task,groups,build,images):
        """Pack indivisible groups. Recalculate with the actual next assignment,
        remaining resources and all supporting evidence after every dispatch."""
        def problem(ids):
            if len(ids)>160:
                return 'Too many decisions for a single response'
            return self.problem(task,'adjudicator',build(ids),images)

        batch=[]
        for group in groups:
            if batch and problem(batch+group):
                yield batch,''
                batch=[]
            issue=problem(group)
            if issue:
                yield group,issue
            else:
                batch.extend(group)
        if batch:
            yield batch,''

    def adjudicate(self,task,groups,build,images):
        for ids,issue in self.review_plan(task,groups,build,images):
            votes={}
            if not issue:
                try:
                    reply=self.ask(task,'adjudicator',build(ids),images)
                    votes=verdicts(reply,ids)
                    issue='Absent, duplicate or unexplained adjudication'
                except InvalidReturn as exc:
                    issue='Malformed completed adjudication: '+str(exc)
            yield ids,votes,issue

    def dependencies(self,out,role,pages,images):
        """One mechanical correction, visible only to the originating reader role."""
        if 'context' not in out:
            rows=out['units']
            groups,errors=passages.references(out,pages)
            out=dict(out,context=groups)
            if errors:
                documents={pages[rows[int(k[1:])-1]['page']]['document'] for k in errors}
                scope={h:p for h,p in pages.items() if p['document'] in documents}
                images={h:images[h] for h in scope}
                manifest={}
                for i,row in enumerate(rows,1):
                    if row['page'] in scope:
                        key='u'+str(i)
                        manifest[key]={k:row[k] for k in ('page','lines','original')}
                        if key in errors:
                            manifest[key]['requires']=row['requires']
                context=dict(pages=scope,submitted=manifest,errors=errors)
                self.log('context feedback',dict(role=role,errors=errors))
                issue=self.problem('repair_context',role,context,images)
                if not issue:
                    try:
                        reply=self.ask('repair_context',role,context,images)
                        passages.correct(groups,errors,reply,rows,pages)
                    except InvalidReturn as exc:
                        issue='Malformed correction: '+str(exc)
                self.log('context correction',dict(role=role,unresolved=errors,reason=issue,groups=groups))
                if errors:
                    self.holds.append(dict(phase='context',role=role,issues=errors,
                        reason=issue or 'No valid correction for the listed required readings'))
        for issue in passages.context_issues(out,pages):
            self.holds.append(dict(phase='context',role=role,**issue))
            self.log('context hold',self.holds[-1])
        return out

    def reserve(self,cost):
        # Completed groups already paid for their reviews. Keep room for final composition.
        if self.seq+cost+3>self.limits['turns']:
            raise FinishDiscovery('Review capacity reserved')

    def location(self,u):
        return self.inv.handles[u['sha']],u['physical']

    def menu(self,keys):
        return {'f'+k[:16]:dict(subject=x['subject'],kind=x['stage'],text=x['value'][:350],
                pages=sorted({d+':'+str(n) for d,n in map(self.location,x['evidence'])}))
                for k in sorted(keys) for x in [self.graph[k]] if x['kind']!='referral'}

    def discovery_context(self,offset):
        context=super().discovery_context(offset)
        if self.notebook:
            context.update(self.notebook.context(self))
        if self.scope['mode']!='A':
            # Reclassification and curated locator terms are leads only. Never send
            # opaque catalogue metadata, resident copy or unregistered Desk exports.
            context['leads']=[dict(doc=self.inv.handles[x['sha']],terms=x.get('terms',[])[:10],
                              classification=x.get('classification',x.get('role','')))
                for k in sorted(self.scope['bindings']) for x in [self.snapshot['objects'].get(k,{})]
                if x.get('kind')=='source' and x.get('sha') in self.inv.handles and not self.scope['catalogue']][:20]
        for entry in context['inventory']:
            entry['publication']=self.inv.docs[entry['doc']].get('publisher_date')
        # Keep the complete record in the ledger. Older pages remain addressable by label.
        context.update(checked=context['checked'][-12:],
            dated_documents=dict(publication=sum(bool(x.get('publisher_date')) for x in self.inv.docs.values()),
                                 listing=sum(bool(v.get('dates')) for v in self.inv.listings.values())),
            continuations={k:dict(kind=v[0],query=v[1],offset=v[2]) for k,v in self.cursors.items()},
            findings=self.menu([k for k in self.graph if k not in self.initial][-20:]),
            groups=self.groups,remaining=dict(turns=self.limits['turns']-self.seq-1,
            followups=self.limits['depth']-self.depth,pages=self.limits['pages']-len(self.pages),
            joins=self.limits['joins']-self.joins,searches=self.limits['searches']-self.searches))
        if self.notebook:
            pending=Counter(x['phase'] for x in self.holds if x.get('result')=='validation_incomplete')
            if pending:
                context['pending_verification']=dict(pending)
            context['remaining'].update(tokens=self.limits['tokens']-self.tokens,
                documents=self.limits['documents']-len(self.opened),image_views=self.limits['image_views']-self.views)
            if hasattr(self,'pending_editions'):
                turns,tokens,_,_=self.future_cost('discover','author',{}, {})
                context['remaining'].update(reserved_turns=turns,reserved_tokens=tokens)
                if self.depth>=self.limits['depth']:
                    context['request_limit']=0
                changed=[dict(pages=sorted(f'{d}:{n}' for d,n in pages),joint=joint)
                         for (pages,joint),stamp in self.studied.items() if stamp!=self.study_basis(pages)]
                if changed:
                    context['changed_evidence']=changed
                required={f'{d}:{n}':v['required_pages'] for d,state in self.inv.state.items()
                          for n,v in state.get('passages',{}).items() if v.get('required_pages')}
                if required:
                    context['required_pages']=required
                gaps={f'{d}:{n}':len(v['review_regions']) for d,state in self.inv.state.items()
                      for n,v in state.get('passages',{}).items() if v.get('review_regions')}
                if gaps:
                    context['unresolved_regions']=gaps
        # Deliver every new search page intact, even after nested requests. Older
        # summaries can be dropped. Unused cursors remain visible until consumed.
        previous=context['previous']=[]
        protected=[]
        for i,r in enumerate(self.receipts):
            fresh=i>=self.presented and any(k in r for k in ('matches','unverified','provisional','listing','diagnostic'))
            if not fresh and i<len(self.receipts)-6:
                continue
            x=dict(r)
            if 'matches' in x:
                # The same request is recorded in full in the ledger.
                x.pop('request',None)
                if x.get('next') not in self.cursors:
                    x.pop('next',None)
            if 'inventory' in x:
                x.pop('inventory')  # the active inventory is already in this packet
            if len(x.get('checked',[]))>10:
                x['checked']=x['checked'][:10]
                x['truncated']=True
            previous.append(x)
            protected.append(fresh)
        # Prefer fresh hits and research context to a repeated directory. A requested
        # inventory page still takes precedence over stale results.
        priority=('inventory','previous','checked','affected','findings')
        if any(x.get('request',{}).get('kind')=='inventory' for x in self.receipts[self.presented:]):
            priority=('previous','inventory','checked','affected','findings')
        if self.notebook:
            priority+=('unverified','groups','diagnostics')
        while len(encode(context))>self.limits['characters']-(4400 if self.notebook else 3500):
            for key in priority:
                contents=context.get(key)
                if key=='previous':
                    if False not in protected:
                        continue
                    i=protected.index(False)
                    protected.pop(i)
                    contents.pop(i)
                elif contents and (key!='inventory' or len(contents)>1):
                    if isinstance(contents,dict):
                        contents.pop(next(iter(contents)))
                    else:
                        contents.pop(-1 if key=='inventory' else 0)
                else:
                    continue
                context['abbreviated']=True
                break
            else:
                raise FinishDiscovery('Discovery packet exceeds limit')
        stop=offset+len(context['inventory'])
        if stop<len(self.inv.docs):
            context['next_inventory_offset']=stop
        self.presented=len(self.receipts)
        return context

    @staticmethod
    def actions(out):
        requests=[]
        for x in out['requests']:
            doc=x['kind'] in ('read','open','screen','recall')
            value=x['source_or_query'].strip()
            requests.append(dict(kind=x['kind'],pages=x['pages'],reason=x['reason'],
                                 doc=value if doc else '',query='' if doc else value))
        return requests

    def assignment(self,phase,*args,**kw):
        if phase=='discover':
            book=self.notebook
            out=self.ask('discover','author',kw['context'],book.images if book else None)
            if book:
                book.images,book.views={},{}
            return dict(out,requests=self.actions(out)),{},{}
        return super().assignment(phase,*args,**kw)

    def available(self,pages):
        selected=set(pages)
        return [u for u in self.units.values() if self.location(u) in selected and
                all(k in self.units and self.location(self.units[k]) in selected for k in self.requires[u['id']])]

    def study_basis(self,pages):
        rows=self.available(pages)
        return digest([sorted(x['id'] for x in rows),ledger.restriction_bindings(rows,lead.limitations(self))])

    def recall(self,doc,numbers):
        state=self.inv.state[doc]
        require(set(numbers)<=set(state['translated'])|set(state.get('incomplete',[])),'Unreviewed recall')
        return [dict(document=doc,page=u['physical'],english=u['english'],
                     partial=u['physical'] not in state['translated'])
                for u in self.available((doc,n) for n in numbers)]

    def expand(self,kind,q,receipt):
        self.finish_requests()
        if kind in ('view','zoom','metadata','limitations','notes'):
            self.notebook.request(self,kind,q,receipt)
            return
        if kind=='decision':
            item=next((v for v in self.incremental()['reviewed_decisions'] if v['handle']==q),None)
            require(item,'Unbound decision')
            receipt.update(item,outcome='inspection needed')
            return
        if kind in ('join','study'):
            pairs=[]
            for ref in q.split():
                doc,_,n=ref.rpartition(':')
                if not n.isdecimal() or len(n)>9 or not doc:
                    receipt.update(diagnostic='Use space-separated document:page references')
                    return
                require(doc in self.inv.docs and int(n) in self.inv.state[doc]['allowed'],'Invalid join page')
                pairs.append((doc,int(n)))
            selected=sorted(set(pairs))
            basis=(frozenset(selected),kind=='join')
            if basis in self.studied and self.studied[basis]==self.study_basis(selected):
                receipt.update(diagnostic='Group already studied. Seek new evidence or recall verified passages')
                return
            if kind=='study':
                refs={d+':'+str(n) for d,n in selected}
                if not any(refs<=set(group) for group in self.notebook.batches):
                    receipt.update(diagnostic='Use join to compare across groups, or open the missing evidence')
                    return
                if any(pair not in self.read_order for pair in selected):
                    receipt.update(diagnostic='No verified passage on one or more requested pages')
                    return
                self.reserve(3)
                ok=self.study(selected,False)
                receipt.update(pages=selected,outcome='review completed' if ok else 'insufficient context')
                return
            if not 1<len(selected)<=self.size:
                receipt.update(diagnostic=f'Choose a new comparison of 2 to {self.size} pages')
                return
            if self.joins>=self.limits['joins']:
                raise FinishDiscovery('Cross-group request limit')
            for d,n in selected:
                if (d,n) not in self.read_order:
                    if n not in self.inv.state[d].get('incomplete',[]) and not self.reuse(d,n):
                        receipt.update(diagnostic=f'Join needs verified English. Open {d}:{n} first.')
                        return
                    if (d,n) not in self.read_order:
                        receipt.update(outcome='no verified passage for join',pages=selected)
                        return
            self.joins+=1
            completed=self.study(selected,True)
            receipt.update(pages=selected,outcome='joint review completed' if completed else 'insufficient context')
            return
        require(kind=='follow' and q,'Invalid follow-up')
        start=len(self.receipts)
        prior=set(self.graph)
        receipt.update(question=q,discovery_only=True)
        try:
            plan=self.ask('pursue','author',dict(self.discovery_context(self.offset),question=q))
            actions=self.actions(plan)
            receipt['strategy']=plan['reason']
            self.process_requests(actions)
            records=self.receipts[start:]
            left=self.limits['requests']-len(actions)
            if left and any(r.get('matches') or r.get('documents') for r in records) and not any(
                    r['kind'] in ('read','screen','join','recall') for r in actions):
                next_step=self.ask('inspect_hits','author',dict(self.discovery_context(self.offset),
                                                              question=q,request_limit=left))
                more=self.actions(next_step)
                require(len(more)<=left,'Follow-up request limit')
                if more:
                    self.process_requests(more)
                records=self.receipts[start:]
            receipt['results']=list(range(start,len(self.receipts)))
            receipt['coverage']=self.coverage_counts()
            hits=[v for rec in records for v in rec.get('matches',[])]
            pending=any(not v['pages'] or not set(v['pages'])<=set(self.inv.state[v['doc']]['translated'])
                        or v.get('truncated') for v in hits)
            pending|=any(rec.get('suggested') or rec.get('documents') or rec.get('truncated') or rec.get('undated_documents') for rec in records)
            new=self.menu(self.graph.keys()-prior)
            if new:
                outcome=self.ask('outcome','author',dict(question=q,findings=new,coverage=receipt['coverage']))
                if outcome['outcome'] in ('supporting','contradictory'):
                    references(outcome['findings'],new)
                receipt.update(outcome=outcome['outcome'],assessment=outcome)
            elif pending:
                receipt['outcome']='inspection needed'
            elif receipt['coverage']['restricted']:
                receipt['outcome']='restricted evidence'
            elif receipt['coverage']['unindexed'] or receipt['coverage']['unverified']:
                receipt['outcome']='insufficient coverage'
            else:
                receipt['outcome']='no relevant evidence in inspected scope'
        except Exception as exc:
            receipt.update(reason=str(exc),outcome='resource limit' if isinstance(exc,Stop) and
                           any(token in str(exc).lower() for token in ('limit','reserve','capacity','deadline','budget'))
                           else 'restricted evidence' if isinstance(exc,PermissionError) or 'scope' in str(exc)
                           or 'permission' in str(exc) else 'unavailable evidence')
            self.receipts.append(receipt)
            self.checkpoint()
            raise
        finally:
            self.log('follow-up outcome',receipt)

    def coverage_counts(self):
        return dict(permitted=sum(len(x['allowed']) for x in self.inv.state.values()),
            restricted=sum(x['total']-len(x['allowed']) for x in self.inv.state.values()),
            unindexed=sum(len(set(x['allowed'])-set(x['searchable'])-set(x['translated'])) for x in self.inv.state.values()),
            uninspected=sum(len(set(x['allowed'])-set(x['inspected'])) for x in self.inv.state.values()),
            unverified=sum(len(set(x['allowed'])-set(x['translated'])) for x in self.inv.state.values()))

    def live(self):
        super().live()
        if self.shared_pages:
            with ledger.db(self.root) as db:
                snap=ledger.current(db)
            for h in self.shared_pages:
                shared.live(self.root,snap,self.scope,h)

    def reuse_checked(self,doc,numbers):
        item=self.inv.docs[doc]
        h=item['sha']
        require(set(numbers)<=set(self.inv.state[doc]['allowed']),'Denied page')
        if len(set(self.pages)|{(doc,n) for n in numbers})>self.limits['pages'] or len(self.opened|{doc})>self.limits['documents']:
            raise FinishDiscovery('Reopen limit')
        with ledger.db(self.root) as db:
            snap=ledger.current(db)
        reading=shared.live(self.root,snap,self.scope,h)
        self.opened.add(doc)
        self.shared_pages[h].update(numbers)
        state=self.inv.state[doc]
        # Adding a requested prerequisite can make an earlier passage usable.
        # Never disclose an unrequested page or a dependent fragment in isolation.
        for page,(units,needs,detail) in shared.project(reading,item['grant'],self.shared_pages[h]).items():
            self.pages[doc,page]=reading['pages'][page-1]['research']
            self.units.update(units)
            self.requires.update(needs)
            state.setdefault('passages',{})[str(page)]=detail
            if units and (doc,page) not in self.read_order:
                self.read_order.append((doc,page))
            self.inv.mark(doc,[page],'inspected')
            state.setdefault('incomplete',[])
            if detail['complete']:
                if page in state['incomplete']:
                    state['incomplete'].remove(page)
                self.inv.mark(doc,[page],'translated')
            else:
                self.inv.mark(doc,[page],'incomplete')
        self.log('checked source reuse',dict(doc=doc,pages=numbers,proof=self.scope['checked_sources'][h]['proof'],
                 eligible={str(n):state['passages'][str(n)]['eligible'] for n in numbers}))
        self.checkpoint()
        return True

    def reuse(self,doc,n):
        source=self.inv.docs[doc]
        h=source['sha']
        if h in self.scope.get('checked_sources',{}):
            return self.reuse_checked(doc,[n])
        prior=self.parent.get('coverage',{}).get(h,{}).get('passages',{}).get(str(n))
        if h in self.stale or not prior or self.previous_sources[h]['grant']!=source['grant']:
            return False
        rows=[u for u in self.parent['units'].values() if (u['sha'],u['physical'])==(h,n)]
        if any(u['grant']!=source['grant'] for u in rows):
            return False
        require(set(prior['eligible'])=={u['id'] for u in rows},'Changed passage membership')
        if len(set(self.pages)|{(doc,n)})>self.limits['pages'] or len(self.opened|{doc})>self.limits['documents']:
            raise FinishDiscovery('Reopen limit')
        for u in rows:
            evidence.verify(self.root,source,u,*evidence.PROCESS)
            self.units[u['id']]=u
        self.opened.add(doc)
        self.pages[doc,n]=rows[0] if rows else evidence.render(self.root,source,n,*evidence.PROCESS)[1]
        state=self.inv.state[doc]
        state.setdefault('passages',{})[str(n)]=prior
        if prior['complete']:
            self.inv.mark(doc,[n],'translated')
        else:
            state.setdefault('incomplete',[])
            self.inv.mark(doc,[n],'incomplete')
        self.inv.mark(doc,[n],'inspected')
        if rows:
            self.read_order.append((doc,n))
        self.log('verified reuse',dict(doc=doc,page=n,units=[u['id'] for u in rows]))
        return True

    def inspect(self,doc,numbers,screen=False):
        if screen:
            return super().inspect(doc,numbers,True)
        require(doc in self.inv.docs and numbers and set(numbers)<=set(self.inv.state[doc]['allowed']),
                'Outside permitted inventory')
        self.queue.extend((doc,n) for n in numbers)

    def finish_requests(self):
        if not self.queue:
            return
        chosen,self.queue=self.queue,[]
        if len(set(self.pages)|set(chosen))>self.limits['pages']:
            raise FinishDiscovery('Page limit')
        self.opened.update(d for d,n in chosen)
        if len(self.opened)>self.limits['documents']:
            raise FinishDiscovery('Document limit')
        for start in range(0,len(chosen),self.size):
            batch=chosen[start:start+self.size]
            reused=defaultdict(list)
            fresh=[]
            for d,n in batch:
                if (d,n) in self.read_order:
                    continue
                if self.inv.docs[d]['sha'] in self.scope.get('checked_sources',{}):
                    reused[d].append(n)
                elif not self.reuse(d,n):
                    fresh.append((d,n))
            for doc,numbers in reused.items():
                self.reuse_checked(doc,numbers)
            if fresh:
                self.reserve(3 if set(batch)<=self.deferred else 5)
                self.immediate_study=not set(batch)<=self.deferred
                self.read_batch(fresh)
            if self.notebook:
                self.notebook.batches.append([d+':'+str(n) for d,n in batch])
            usable=[pair for pair in batch if pair in self.read_order and pair not in self.deferred]
            if usable:
                self.study(usable,False)

    def read_batch(self,chosen):
        images,pages,bound={},{},{}
        for i,(doc,n) in enumerate(chosen,1):
            raw,b=evidence.render(self.root,self.inv.docs[doc],n,*evidence.PROCESS)
            h='p'+str(i)
            bound[h]=b
            images[h]=raw
            pages[h]=dict(document=doc,physical=n,image=b['image'],lines=regions.lines(raw))
        issue=self.problem('reading','author',dict(pages=pages),images)
        if issue and hasattr(self,'pending_editions'):
            raise FinishDiscovery(issue)
        for h,(doc,n) in zip(pages,chosen):
            self.pages[doc,n]=bound[h]
            self.inv.mark(doc,[n],'inspected')
        self.checkpoint()
        readings=[]
        submissions=[]
        reports=[]
        warnings=defaultdict(list)
        links=[]
        problems=defaultdict(list)
        for role in ('author','blind'):
            issue=self.problem('reading',role,dict(pages=pages),images)
            if not issue:
                try:
                    out=self.ask('reading',role,dict(pages=pages),images)
                except InvalidReturn as exc:
                    issue='Malformed completed reading: '+str(exc)
            if issue:
                self.holds.append(dict(phase='reading',role=role,reason=issue,
                                       pages=chosen,result='validation_incomplete'))
                # Without both readings there is no safe subset of this batch.
                for h in pages:
                    problems[h].append(dict(page=h,reason=issue,lines=[],table=False))
                    warnings[h].append(dict(lines=[],scope='document',aspect='unknown',reason=issue))
                self.log('incomplete reading',dict(role=role,pages=pages,reason=issue))
                reports=[]
                break
            require(all(row['page'] in pages for row in out['units']),'Unknown original page')
            submissions.append(out['units'])
            reports.append(out)
            if 'limitations' not in out:
                require(not getattr(self,'grant',None) and not hasattr(self,'preflight') and
                        (self.notebook is None or self.scope['synthetic'] and self.simulator),
                        'Independent context assessment missing')
                links.extend(out['dependencies'])
            for flag in out.get('limitations',[]):
                h=flag['page']
                require(h in pages,'Unknown qualification source')
                if not flag['reason'].strip() or not all(1<=n<=len(pages[h]['lines']) for n in flag['lines']):
                    warnings[h].append(dict(lines=[],scope='document',aspect='unknown',
                        reason='Invalid qualification location or explanation',observed=flag))
                else:
                    warnings[h].append({k:v for k,v in flag.items() if k!='page'})
            units,issues=provisional(out,pages,bound)
            self.log('provisional reading',dict(seq=self.seq,coverage=out['reason'],units=units,issues=issues))
            for issue in issues:
                p=pages[issue['page']]
                hold=dict(phase='reading',role=role,document=p['document'],physical=p['physical'],**issue)
                self.holds.append(hold)
                problems[issue['page']].append(hold)
            readings.append(units)
        for h,page in pages.items():
            if not page['lines']:
                problems[h].append(dict(page=h,reason='No reliable page regions',lines=[],table=False))
        first,blind,conflicts=regions.reading_pairs(*readings) if reports else ({},{},set())
        keys=sorted(set(first)|set(blind))
        disputes={}
        sign_conflicts=set()
        for key in keys:
            x,y=first.get(key),blind.get(key)
            if x and y and (x.get('word_joins') or y.get('word_joins')) and (
                    x.get('word_joins')!=y.get('word_joins') or x['original']!=y['original']):
                sign_conflicts.add(key)
                continue
            if x and y and (key in conflicts or regions.text(x['english'])!=regions.text(y['english'])):
                h=next(h for h,b in bound.items() if b['image']==x['image'] and b['sha']==x['sha'] and b['physical']==x['physical'])
                disputes[key]=dict(page=h,box=x['box'],original=x['original'],cells=x['cells'],
                                   left=x['english'],right=y['english'])
                if key in conflicts:
                    disputes[key].update(right_original=y['original'],right_cells=y['cells'])
        tags={k:'r'+str(i) for i,k in enumerate(disputes,1)}
        reviewed=defaultdict(dict)
        def record(key,v=None,reason=''):
            x,y=first.get(key),blind.get(key)
            row=None
            why=reason or 'Unpaired or conflicting original'
            if key in sign_conflicts:
                why='Different independent readings of punctuation or sign'
            elif x and y:
                if key not in disputes:
                    row=x
                    why='Independent original and English agree'
                elif v:
                    why=v['reason']
                    if key in conflicts and v['decision']=='equivalent':
                        why='Conflicting originals require an explicit choice'
                    elif v['decision']!='hold':
                        row=y if v['decision']=='right' else x
            ident=digest([chosen,key])
            self.record('reading',ident,x,y,row,why,v,pending=key in disputes and not v)
            u=None
            if row:
                u=dict(row,grant=self.inv.docs[self.inv.handles[row['sha']]]['grant'])
                u['id']=digest(u)
            reviewed[self.location(x or y)][ident]=(x,y,u)

        # This is a reading decision, never a semantic grant. Save these before
        # ANY correction or adjudication can consume another turn or fail.
        for key in keys:
            if key not in disputes:
                record(key)
        pending={tag:key for key,tag in tags.items()}
        if pending:
            self.log('pending adjudication',dict(phase='reading',items={
                tag:dict(id=digest([chosen,k]),evidence=disputes[k]) for tag,k in pending.items()}))
        assessed=all('limitations' in out for out in reports)
        if assessed:
            # Mechanical feedback must not spend the reserve for actual reading disputes.
            self.pending_reading=(dict(pages=pages,disputes={tag:disputes[k] for tag,k in pending.items()}),
                                  images) if pending else None
            reports=[self.dependencies(out,role,pages,images)
                     for out,role in zip(reports,('author','blind'))]
            self.pending_reading=None
        if disputes:
            groups=[[tags[k] for k in group] for group in
                    passages.review_groups(disputes,(first,blind),reports)]
            def build(ids):
                return dict(pages=pages,disputes={tag:disputes[pending[tag]] for tag in ids})
            for ids,votes,issue in self.adjudicate('reading_review',groups,build,images):
                for tag in ids:
                    record(pending.pop(tag),votes.get(tag),issue)
            require(not pending,'Missing review group')
        batch={}
        require(assessed or all('limitations' not in out for out in reports),'Mismatched context contracts')
        for h,p in pages.items():
            doc,n=p['document'],p['physical']
            rows=reviewed[doc,n]
            if assessed:
                batch[h]=passages.assessed(p,rows,problems[h])
            else:
                raw=[{i:r for i,r in enumerate(side) if r['page']==h} for side in submissions]
                batch[h]=passages.project(p,rows,problems[h],raw)
            detail=batch[h][2]
            detail['limitations']=passages.cautions(rows,problems[h],warnings[h])
            if detail['limitations']:
                detail['complete']=False
        if assessed:
            passages.bind_context(batch,pages,reviewed,reports)
        else:
            passages.connect(batch,links,pages)
        for h,(units,needs,detail) in batch.items():
            doc,n=pages[h]['document'],pages[h]['physical']
            for u in sorted(units.values(),key=lambda x:(x['box'][1],x['sequence'])):
                self.units[u['id']]=u
            self.requires.update(needs)
            state=self.inv.state[doc]
            state.setdefault('passages',{})[str(n)]=detail
            if units:
                self.read_order.append((doc,n))
            if detail['complete']:
                self.inv.mark(doc,[n],'translated')
            else:
                state.setdefault('incomplete',[])
                self.inv.mark(doc,[n],'incomplete')
                self.holds.append(dict(phase='reading',page=[doc,n],reason='Incomplete passage coverage',
                                       withheld=detail['withheld'],uncovered=detail['uncovered']))
        self.checkpoint()

        # A later document qualification can affect previously studied pages.
        # Withdraw their dependent claims until assessed against the new evidence.
        if self.graph:
            for key,item in list(self.graph.items()):
                if ledger.restriction_bindings(item['evidence'],lead.limitations(self))!=item.get('restrictions',{}):
                    del self.graph[key]
                    self.deltas.append(dict(id=key,previous=item['revision'],effect='withdrawal',
                                            reason='Changed source qualification'))
            self.prune()

    def with_context(self,cited):
        return cited|{r for k in cited for r in getattr(self,'requires',{}).get(k,())}

    def knowledge(self,kind,subject,value,cites,reason,*,stage='',money=None,target='',title='',claims=(),basis='direct',coverage_through='',roles=(),replaces=None,target_unit=None):
        cited={self.bank[h]['id'] for h in cites}
        evidence_ids=sorted(self.with_context(cited))
        proof=[self.units[k] for k in evidence_ids]
        if target_unit:
            require(target_unit in evidence_ids,'Foreign endpoint')
            matches=[j for j,v in self.graph.items() if v['kind']=='event' and v['support']==[target_unit]]
            target=matches[0] if len(matches)==1 else target_unit
        slot=digest([kind,stage,sorted(cited),sorted(claims),target,money and money['column']])
        stamps=[d for d in dates(value) if d!=coverage_through]
        item=dict(kind=kind,key=slot,subject=subject,value=value,title=title,reason=reason,status='supported',
                  target=target,stage=stage,actor='',date=stamps[0] if len(set(stamps))==1 else '',
                  date_role=('report cutoff' if money else stage) if len(set(stamps))==1 else '',limits=value if kind=='gap' else '',
                  basis=basis,support=evidence_ids,evidence=proof,money=[money] if money else [],
                  claims={k:self.graph[k]['revision'] for k in claims},review=digest([self.job,self.reviews]))
        if self.notebook:
            restrictions=ledger.restriction_bindings(proof,lead.limitations(self))
            if restrictions:
                require(restrictions.keys()<=self.cleared.keys(),'Missing independent qualification review')
                item['restrictions']=restrictions
                item['qualification_reviews']={k:self.cleared[k] for k in sorted(restrictions)}
        item['dates']=[dict(date=t['date'],role=t['role'],unit=self.bank[t['cite']]['id']) for t in roles]
        if not item['dates'] and item['date']:
            item['dates']=[dict(date=item['date'],role=item['date_role'],unit=u['id']) for u in proof
                           if item['date'] in dates(u['original'])]
        if roles:
            item['date_role']=roles[0]['role'] if len(roles)==1 else ''
        if hasattr(self,'snapshot') and 'objects' in self.snapshot:
            item['decisions']={d:v for k in claims for d,v in self.graph[k].get('decisions',{}).items()}
            if stage=='decision_link':
                item['decisions'][target]=self.scope['decisions'][target]
            item['review_job']=self.job
            item['entity']=digest([self.snapshot['city'],'subject',subject])
            if stage in LINKS:
                item['target_entity']=digest([self.snapshot['city'],
                                              'decision' if stage=='decision_link' else 'subject',target])
                item['endpoint_revisions']={j:v['revision'] for j,v in self.graph.items()
                    if v['kind'] not in ('answer','relation','referral') and v['subject'] in (subject,target)
                    and set(v['support'])<=set(evidence_ids)}
                item['target_kind']='decision' if stage=='decision_link' else 'subject'
                if target_unit:
                    item.update(target_unit=target_unit,target_entity=target,
                                target_kind='event' if target in self.graph else 'passage')
                    if target in self.graph:
                        item['endpoint_revisions'][target]=self.graph[target]['revision']
                elif stage!='decision_link' and not any(v['subject']==target for v in self.graph.values()):
                    # A free description is local to this evidence. It cannot merge projects.
                    item.update(target_kind='description',target_entity=digest(['description',target,evidence_ids]))
                item['claims'].update(item['endpoint_revisions'])
        if kind=='gap' or coverage_through:
            item.update(coverage_through=coverage_through,coverage_snapshot=digest(self.snapshot),
                        coverage_scope='inventory' if coverage_through else 'cited evidence')
        key=review.identity(item)
        previous=None
        if replaces:
            previous=self.initial[replaces]
            require(previous['subject']==subject and previous['kind']==kind=='answer','Invalid editorial revision')
            key=replaces
            item['key']=previous['key']
            if item['value']==previous['value'] and item['claims']==previous['claims'] and title==previous['title']:
                return key
            item['previous']=previous['revision']
        if not previous and key in self.graph:
            if self.graph[key]['value']!=value:
                self.holds.append(dict(phase=kind,key=key,reason='Ambiguous assertion identity'))
            return key
        item['id']=key
        item['revision']=digest(item)
        self.graph[key]=item
        self.deltas.append(dict(id=key,kind=kind,subject=subject,effect='revision' if previous else 'addition',
                                previous=item.get('previous'),reason=reason))
        return key

    def finance(self,outputs):
        groups=[]
        for role,out in zip(('author','blind'),outputs):
            parsed={}
            for i,t in enumerate(out['tables']):
                if not t['rows']:
                    self.holds.append(dict(phase='finance',role=role,index=i,reason='Missing financial rows'))
                    continue
                for h in t['rows']:
                    try:
                        cells=list(table_rows(dict(t,rows=[h]),self.bank,self.requires))
                        for row in cells:
                            parsed[digest(review.material(row))]=row
                    except (ValueError,KeyError) as e:
                        self.holds.append(dict(phase='finance',role=role,index=i,row=h,reason=str(e)))
            groups.append(parsed)
        first,blind=groups
        for key in sorted(first.keys()|blind.keys()):
            x,y=first.get(key),blind.get(key)
            ok=x and y
            self.record('finance',key,x,y,x if ok else None,
                        'Independent ownership, date, scale and column agreement' if ok else 'Conflicting table interpretation')
            if not ok:
                continue
            self.money.append(x)
            m=x['money']
            value=f"{m['label']} {m['amount']} {m['currency']} ({m['period']})"
            self.knowledge('money',x['subject'],value,x['cites'],x['reason'],stage=x['stage'],money=m)

    def allowed_amounts(self,refs):
        return {m['money']['amount'] for m in self.money if self.aliases.get(m['money']['row']) in refs}

    def candidates(self,out,stage,role):
        editor=stage=='editorial'
        rows=out['answers'] if editor else out['findings']+out['links']
        seen=set()
        result=[]
        for i,x in enumerate(rows):
            try:
                require(x['reason'].strip(),'Missing judgment reason')
                claims=[]
                if editor:
                    keys=references(x['claims'],self.validated)
                    require(all(re.search('[א-ת]',x[k]) for k in ('question','answer')),'Missing Hebrew copy')
                    refs=self.claim_refs(keys)
                    claims=[self.graph[self.validated[k]] for k in keys]
                    labels,text=x['question'],x['answer']
                    row=dict(x,claims=sorted(keys))
                else:
                    refs=references(x['cites'],self.bank)
                    require(x['statement'].strip() and x['subject'].strip(),'Missing subject or statement')
                    if 'target' in x:
                        require(x['target'].strip() and len(refs)>=2,'Relationship without endpoints')
                    if x['kind']=='decision_link':
                        handle=label(x['target'])
                        require(handle in self.decision_keys,'Unknown decision')
                        decision=self.snapshot['objects'][self.decision_keys[handle]]
                        originals={self.snapshot['objects'].get(j,{}).get('sha') for j in decision.get('uses',[])}
                        require(any(self.bank[h]['sha'] in originals and
                                    self.bank[h]['physical'] in decision.get('pages',[self.bank[h]['physical']])
                                    for h in refs),'Missing registered decision evidence')
                    row=dict(x,cites=sorted(refs))
                    if x.get('target') and label(x['target']) in self.bank:
                        require(label(x['target']) in refs,'Uncited relationship endpoint')
                        row['target_unit']=self.bank[label(x['target'])]['id']
                    labels=x['subject']+' '+('' if x['kind']=='decision_link' or 'target_unit' in row else x.get('target',''))
                    text=x['statement']
                proof=[self.bank[h] for h in refs]
                amounts=self.allowed_amounts(refs)
                if editor:
                    amounts={m['amount'] for g in claims for m in g.get('money',[])}|set(
                        v for g in claims for v in numbers(g.get('value','')))
                elif x['kind'] not in LINKS:
                    amounts={m['money']['amount'] for m in self.money if self.aliases.get(m['money']['row']) in refs
                             and label(m['money']['account'])==label(x['subject'])}
                check_values(labels,proof,amounts)
                limit=scope_limit(row,self.scope['horizon'],claims)
                if limit:
                    row['coverage_through']=limit
                check_values(text,proof,amounts|({limit} if limit else set()))
                if editor:
                    # A cited page can contain several projects. The answer's
                    # numeric authority comes only from its actual reviewed claims.
                    allowed={n for g in claims for f in ('value','subject','target') for n in numbers(g.get(f,''))}
                    require(set(numbers(text)+numbers(labels))<=allowed,'Number or date outside verified claims')
                if not editor:
                    row['dates']=time_roles(x,refs,self.bank,limit)
                    if x['kind'] in LINKS:
                        require(label(x['subject'])!=label(x['target']) and len(set(row['cites']))>=2,
                                'Missing distinct relationship endpoints')
                k=digest(review.material(row))
                if k not in seen:
                    result.append(row)
                    seen.add(k)
            except (ValueError,KeyError) as exc:
                self.holds.append(dict(phase=stage,index=i,role=role,reason=str(exc)))
        return result

    def claim_refs(self,keys):
        return sorted({self.aliases[u] for k in keys for u in self.graph[self.validated[k]]['support']})

    def compare(self,stage,context,images=None):
        self.round=getattr(self,'round',0)+1
        self.checkpoint()
        if self.seq+2>self.limits['turns']:
            raise Stop('Insufficient independent verification capacity')
        restrictions=lead.restrictions(self,self.bank.values())
        if restrictions:
            context=dict(context,restrictions=restrictions)
        outputs=[]
        for role in ['author','blind']:
            issue=self.problem(stage,role,context,images)
            if not issue:
                try:
                    out=self.ask(stage,role,context,images)
                except InvalidReturn as exc:
                    issue='Malformed completed submission: '+str(exc)
            if issue:
                hold=dict(phase=stage,role=role,reason=issue,round=self.round,
                          result='validation_incomplete',passages=self.aliases)
                self.holds.append(hold)
                self.log('incomplete review',hold)
                return []
            self.log(stage+' reconstruction',dict(seq=self.seq,role=role,coverage=out['reason']))
            outputs.append(out)
        self.cleared={}
        if restrictions:
            warnings=lead.limitations(self)
            bindings=ledger.restriction_bindings(self.bank.values(),warnings)
            for tag in restrictions:
                judgments=[dict(unaffected=tag in out['unaffected'],binding=bindings[tag],reason=out['reason'])
                           for out in outputs]
                safe=all(v['unaffected'] for v in judgments)
                self.record('qualification',tag,*judgments,judgments[0] if safe else None,
                            'Both independent uses unaffected' if safe else 'Unresolved source qualification')
                if safe:
                    field=f'qualification/{self.round}/{tag}'
                    self.cleared[tag]=dict(field=field,revision=self.reviews[field])
            def allowed(u):
                proof=[u]+[self.units[k] for k in self.requires[u['id']]]
                return ledger.restriction_bindings(proof,warnings).keys()<=self.cleared.keys()
            self.bank={k:u for k,u in self.bank.items() if allowed(u)}
            if stage=='editorial':
                retained={x['id'] for x in self.bank.values()}
                self.validated={k:v for k,v in self.validated.items()
                                if set(self.graph[v]['support'])<=retained}
        if stage=='research':
            self.finance(outputs)
        left,right=[self.candidates(out,stage,role) for out,role in zip(outputs,('author','blind'))]
        other={'b'+str(i):row for i,row in enumerate(right,1)}
        # Even identical cutoff statements require review of the date's role.
        exact={digest(review.material(row)):row for row in right if not row.get('coverage_through')
               and row.get('kind')!='resolution'}
        candidates={'a'+str(i):row for i,row in enumerate(left,1)}
        disputes={k:x for k,x in candidates.items() if digest(review.material(x)) not in exact}
        accepted={}
        votes={}
        for key,x in candidates.items():
            same=exact.get(digest(review.material(x)))
            if same:
                self.record(stage,key,x,[same],x,'Independent statements and evidence agree')
                accepted[key]=x
        if disputes:
            self.log('pending adjudication',dict(phase=stage,round=self.round,items=disputes))
            def build(ids):
                subset={k:disputes[k] for k in ids}
                packet=dict(context,stage=stage,candidates=subset,comparison=other)
                if stage=='research':
                    packet['earlier_gaps']={h:[self.graph[j]['value'] for j in self.prior_gaps(x)]
                                            for h,x in subset.items() if x['kind']=='resolution'}
                return packet
            # Each claim keeps all independent alternatives, passages, conditions
            # and citations. Never allow a verdict for another assignment's ID.
            batches=(self.adjudicate('comparison',[[k] for k in disputes],build,images)
                     if other else [(list(disputes),{},'No independent counterpart')])
            for ids,decisions,issue in batches:
                votes.update(decisions)
                for key in ids:
                    x=disputes[key]
                    decision=decisions.get(key)
                    matched=[]
                    reason=issue
                    if decision:
                        try:
                            matched=admissible(x,other,decision)
                            reason=decision['reason']
                        except ValueError as exc:
                            reason=str(exc)+'. '+decision['reason']
                    self.record(stage,key,x,matched,x if matched else None,reason,decision,
                                pending=bool(other) and not decision)
                    if matched:
                        accepted[key]=x
        self.log(stage+' comparison',dict(other=other,unpaired=[k for k in other
                 if not any(review.material(x)==review.material(other[k]) for x in left)
                 and not any(k in [label(q) for q in v['corroboration']] for v in votes.values())]))
        return [accepted[k] for k in candidates if k in accepted]

    def prune(self):
        while True:
            obsolete=[k for k,x in self.graph.items() if any(
                self.graph.get(a,{}).get('revision')!=v for a,v in x.get('claims',{}).items())]
            if not obsolete:
                return
            for k in obsolete:
                old=self.graph.pop(k)
                self.deltas.append(dict(id=k,effect='withdrawal',previous=old['revision'],
                                        reason='Dependent claim changed'))

    @staticmethod
    def ordered_bank(rows):
        ordered=sorted(rows,key=lambda x:(x['sha'],x['physical'],x['box'][1],x.get('sequence',0),x['box'][0]))
        return {'u'+str(i):row for i,row in enumerate(ordered,1)}

    def english(self,bank):
        aliases={x['id']:k for k,x in bank.items()}
        locations={(x['sha'],x['shared']['passage']):k for k,x in bank.items() if 'shared' in x}
        result={}
        for k,x in bank.items():
            row=result[k]=dict(document=self.inv.handles[x['sha']],physical=x['physical'],english=x['english'],
                               cells=x['english'].split('|') if x['cells'] else [])
            if self.requires.get(x['id']):
                row['requires']=sorted(aliases[r] for r in self.requires[x['id']])
            if 'shared' in x:
                reading=x['shared']
                if reading.get('source_dates'):
                    row['source_dates']=reading['source_dates']
                row.update({field:reading[field] for field in ('choice','state','date_role','iso','finance')
                            if reading[field] not in (None,'none','readable')})
                if reading['header']:
                    row['header']=locations[x['sha'],reading['header']]
        return result

    def passages(self,rows):
        self.bank=self.ordered_bank(rows)
        self.aliases={x['id']:k for k,x in self.bank.items()}
        self.log('passage bindings',self.aliases)
        return self.english(self.bank)

    def prior_gaps(self,x):
        support={self.bank[h]['id'] for h in x['cites']}
        # A gap newly found in the arriving document cannot be the earlier question it resolves.
        return [j for j,y in self.graph.items() if y['kind']=='gap' and y['subject']==x['subject']
                and (not self.parent or j in self.initial) and set(y['support'])<support]

    def study(self,pages,joint):
        # All semantic contexts are reconstructed from verified readings. No lead,
        # prior answer, suggested link, screen conclusion or researcher note is copied.
        selected=set(pages)
        require(selected<=set(self.read_order),'No verified passage in research group')
        rows=self.available(selected)
        if not rows or joint and len({self.location(u) for u in rows})<2:
            self.holds.append(dict(phase='research',pages=pages,reason='Required context outside group'))
            return False
        passages=self.passages(rows)
        images={}
        partial=[d+':'+str(n) for d,n in pages if n not in self.inv.state[d]['translated']]
        context=dict(passages=passages,joint_review=joint,partial_pages=partial)
        if self.decision_keys:
            context['reviewed_decisions']=[v for v in self.incremental()['reviewed_decisions']
                if set(v['documents']) & {d for d,n in pages}]
        if joint:
            context['pages']={}
            for i,(doc,n) in enumerate(pages):
                if n not in self.inv.state[doc]['translated'] or any(
                        self.location(u)==(doc,n) and u['id'] not in self.aliases for u in self.units.values()):
                    continue  # the original would disclose held text to the semantic reviewers
                raw,b=evidence.render(self.root,self.inv.docs[doc],n,*evidence.PROCESS)
                require(self.pages[doc,n]['image']==b['image'],'Changed evidence at join')
                h='p'+str(i+1)
                images[h]=raw
                context['pages'][h]=dict(document=doc,physical=n,image=b['image'])
        if self.notebook:
            # Return the exact constraint to the lead before any semantic turn.
            # Never truncate citations, silently split a dependency or rerun a review.
            limits=lead.restrictions(self,rows)
            issue=self.problem('research','author',dict(context,restrictions=limits) if limits else context,images)
            if issue:
                self.holds.append(dict(phase='research',pages=pages,
                    reason=issue+'. Select a smaller set with study or join.'))
                return False
        self.groups.append(dict(pages=[d+':'+str(n) for d,n in pages],joint=joint))
        if hasattr(self,'studied'):
            self.studied[frozenset(pages),joint]=self.study_basis(pages)
        before=set(self.graph)
        self.money=[dict(money=x['money'][0]) for x in self.graph.values() if x['kind']=='money']
        accepted=self.compare('research',context,images)
        for x in accepted:
            kind=x['kind']
            relation=kind in LINKS
            category='relation' if relation else 'event' if kind in EVENTS else (
                kind if kind in ('gap','condition','entity','identifier','referral','alias','issue',
                                 'project','chronology','contradiction') else 'fact')
            support={self.bank[h]['id'] for h in x['cites']}
            # A table row can require its preceding page. Shared context is
            # never a second endpoint for a link or a competing assertion.
            anchors=support if relation or kind in ('resolution','contradiction') else self.with_context(support)
            if joint and len({self.location(self.units[u]) for u in anchors})<2:
                self.holds.append(dict(phase='joint',reason='Missing cross-page support',candidate=x))
                continue
            key=self.knowledge(category,x['subject'],x['statement'],x['cites'],x['reason'],stage=kind,
                target=self.decision_keys[label(x['target'])] if kind=='decision_link' else x.get('target',''),coverage_through=x.get('coverage_through',''),roles=x['dates'],target_unit=x.get('target_unit'),
                basis='uncertainty' if kind=='gap' else
                'inference' if relation or kind in ('inference','resolution','contradiction') else 'direct')
            if kind in ('resolution','contradiction','conflict'):
                previous=self.prior_gaps(x) if kind=='resolution' else [
                    j for j,y in self.graph.items() if y['subject']==x['subject'] and j!=key
                    and y['kind']=='answer' and set(y['support']) & support and support-set(y['support'])]
                if kind=='resolution' and len(previous)!=1:
                    if key not in before:
                        self.graph.pop(key,None)
                        self.deltas=[v for v in self.deltas if v['id']!=key]
                    self.holds.append(dict(phase='resolution',reason='Unbound or ambiguous earlier gap',candidate=x))
                    continue
                for j in previous:
                    was=self.graph.pop(j)
                    self.deltas.append(dict(id=j,previous=was['revision'],effect='superseded',by=key,reason=x['reason']))
        self.prune()
        self.log('reviewed group',dict(group=self.groups[-1],added=sorted(self.graph.keys()-before)))
        return True

    def editorial_material(self,keys,bank):
        aliases={u['id']:k for k,u in bank.items()}
        knowledge={'k'+str(i):dict(subject=x['subject'],kind=x['stage'],text=x['value'],
                   cites=sorted(aliases[u] for u in x['support']))
                   for i,key in enumerate(sorted(keys),1) for x in [self.graph[key]]}
        subjects={x['subject'] for x in knowledge.values()}
        titles=[x['title'] for x in self.initial.values() if x['subject'] in subjects and x['kind']=='answer']
        return dict(knowledge=knowledge,passages=self.english(bank),previous_titles=titles)

    def compose(self,keys):
        # Never offer an author a historical answer as evidence. Verified current
        # claims are common input. Only intent titles may be reused for routing.
        self.validated={'k'+str(i):k for i,k in enumerate(sorted(keys),1)}
        units={u['id']:u for k in keys for u in self.graph[k]['evidence']}
        for u in units.values():
            d,n=self.location(u)
            if (d,n) not in self.read_order:
                require(self.reuse(d,n),'Unavailable editorial evidence')
        self.passages(units.values())
        self.log('claim bindings',self.validated)
        answers=self.compare('editorial',self.editorial_material(keys,self.bank))
        for x in answers:
            claims=sorted(self.validated[k] for k in x['claims'])
            scope=Counter(self.graph[k]['subject'] for k in claims).most_common(1)[0][0]
            matches=[k for k,v in self.initial.items() if v['kind']=='answer' and v['subject']==scope
                     and label(v['title'])==label(x['question'])]
            if len(matches)>1 or set(matches)&self.seen:
                self.holds.append(dict(phase='editorial',reason='Ambiguous question revision',candidate=x))
                continue
            if matches:
                self.seen.update(matches)
            self.knowledge('answer',scope,x['answer'],self.claim_refs(x['claims']),x['reason'],
                           title=x['question'],claims=claims,stage='editorial',replaces=next(iter(matches),None),
                           coverage_through=x.get('coverage_through',''))

    def editions(self):
        changed={x['subject'] for k,x in self.graph.items() if k not in self.initial and x['kind'] not in ('referral','answer')}
        # Retain unrelated drafts and their revisions. Pack affected subjects together
        # where the supporting evidence still fits a bounded context.
        batches,batch=[],[]
        size=0
        for subject in sorted(changed):
            keys=[k for k,v in self.graph.items() if v['subject']==subject and v['kind'] not in ('answer','referral')]
            cost=sum(len(self.graph[k]['value'])+sum(len(u['english'])+120 for u in self.graph[k]['evidence'])+180 for k in keys)
            if batch and size+cost>self.limits['characters']-3500:
                batches.append(batch)
                batch=[]
                size=0
            batch.extend(keys)
            size+=cost
        if batch:
            batches.append(batch)
        return batches

    def execute(self):
        if self.grant and self.scope['mode']=='B':
            h=self.snapshot['objects'][self.scope['changes'][0]['id']]['sha']
            d=self.inv.handles[h]
            self.inspect(d,self.inv.state[d]['allowed'],screen=True)
        try:
            self.discover()
        except FinishDiscovery as exc:
            self.stop_reason=str(exc)
            self.holds.append(dict(phase='discovery',reason=self.stop_reason,result='validation_incomplete'))
            self.log('discovery stopped',dict(reason=self.stop_reason,turns=self.seq,tokens=self.tokens))
            if not self.graph:
                raise
        if self.grant and self.scope['mode']=='B':
            require(len(self.inv.state[d]['screened'])==self.inv.state[d]['total'],'Incomplete arrival screening')
        if not self.parent and not self.graph:
            raise Stop('No independently verified research')
        self.pending_editions=self.editions()
        changed={self.graph[k]['subject'] for batch in self.pending_editions for k in batch}
        while self.pending_editions:
            self.compose(self.pending_editions.pop(0))
        self.prune()
        self.checkpoint()
        if changed and not any(x['kind']=='answer' and x['subject'] in changed for x in self.graph.values()):
            self.holds.append(dict(phase='editorial',reason='No independently verified Hebrew answer'))
        reusable={k:u for k,u in self.parent.get('units',{}).items() if u['sha'] in self.inv.handles
                  and u['sha'] not in self.stale and self.inv.docs[self.inv.handles[u['sha']]]['grant']==u['grant']}
        coverage=self.inv.coverage()
        for h,state in coverage.items():
            if h in self.shared_pages and state.get('incomplete'):
                self.holds.append(dict(phase='reading',document=h,pages=state['incomplete'],
                                       reason='Withheld checked passages or unmet prerequisites'))
            if (h not in self.stale and h in self.parent.get('coverage',{})
                    and self.previous_sources[h]['grant']==self.inv.docs[self.inv.handles[h]]['grant']):
                old=self.parent['coverage'][h]
                for field in ('translated','inspected','screened','incomplete'):
                    state[field]=sorted(set(state.get(field,[]))|set(old.get(field,[])))
                state['passages']={**old.get('passages',{}),**state.get('passages',{})}
                state['uninspected']=sorted(set(range(1,state['total']+1))-set(state['inspected']))
                state['document_coverage']='partial' if state['uninspected'] or state['unreadable'] or state['incomplete'] else 'all pages viewed'
                if state['incomplete']:
                    self.holds.append(dict(phase='reading',document=h,pages=state['incomplete'],reason='Inherited incomplete coverage'))
            state['screened_only']=sorted(set(state['screened'])-set(state['translated'])-set(state.get('incomplete',[])))
            state['unverified']=sorted(set(state['allowed'])-set(state['translated']))
        result=dict(job=self.job,contract=c.CONTRACT,objective=self.scope['objective'],parent=self.scope['parent'],
             snapshot=digest(self.snapshot),synthetic=self.scope['synthetic'],provider=self.provider,
             units={**reusable,**self.units},requires={k:r for k,r in self.requires.items() if k in reusable or k in self.units},
             objects=self.graph,changes=self.deltas,holds=self.holds,requests=self.receipts,
             coverage=coverage,reviews=self.reviews,stop=self.stop_reason,exhaustive=False,groups=self.groups,
             disposition='change' if self.deltas else 'no supported change',workflow='investigation',
             verification='partial' if self.holds else 'verified',publication_eligible=False)
        if self.scope.get('checked_sources'):
            result['checked_sources']={h:sorted(pages) for h,pages in self.shared_pages.items()}
        return result
