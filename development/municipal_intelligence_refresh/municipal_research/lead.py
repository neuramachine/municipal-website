"""Private planning context rebuilt from the job's authenticated turn log on resume."""
from . import evidence
from .contracts import encode,require
from .coordinator import FinishDiscovery


class Notebook:
    def __init__(self):
        self.notes={}
        self.plan=None
        self.study=None
        self.images={}
        self.views={}
        self.batches=[]

    def remember(self,seq,task,reason):
        self.notes[seq]=reason
        if task=='discover':
            self.plan=seq
        elif task=='research':
            self.study=seq

    def summary(self):
        return {str(n):dict(provisional=self.notes[n][:1600],more=len(self.notes[n])>1600)
                for n in (self.plan,self.study) if n}

    def context(self,case):
        """Never prune the notebook, open qualification index or requested images."""
        inspected={d:v['inspected'] for d,v in case.inv.state.items() if v['inspected']}
        warnings=limitations(case)
        # Summaries can be abbreviated. The index and full source observations
        # remain addressable, independently of the lead's latest theory.
        index={d:len(items) for d,items in warnings.items()}
        recent=[dict(document=d,**x) for d,items in warnings.items() for x in items]
        brief=[]
        for x in reversed(recent):
            if len(encode(brief+[x]))>2400:
                break
            brief.append(x)
        feedback=[{k:(x[k][:350] if isinstance(x[k],str) else x[k])
                   for k in ('phase','reason','index','physical','lines','row') if k in x}
                  for x in case.holds if x.get('reason') and x.get('role')!='blind']
        return dict(notebook=self.summary(),note_turns=sorted(self.notes),inspected=inspected,
                    reading_groups=self.batches,unverified=brief,limitation_counts=index,
                    diagnostics=feedback[-4:],requested_views=self.views)

    def request(self,case,kind,q,receipt):
        if kind=='notes':
            n,_,start=q.partition(':')
            if not (len(q)<32 and n.isdecimal() and int(n) in self.notes and (not start or start.isdecimal())):
                receipt.update(diagnostic='Select a supplied note turn and optional character offset')
                return
            text=self.notes[int(n)]
            offset=int(start or 0)
            receipt.update(provisional=text[offset:offset+2500])
            if len(text)>offset+2500:
                receipt.update(next=n+':'+str(offset+2500))
            return
        if kind=='limitations':
            doc,_,start=q.partition(':')
            require(doc in case.inv.docs,'Outside permitted inventory')
            if start and (not start.isdecimal() or len(start)>10):
                receipt.update(diagnostic='Use a supplied limitation cursor or document handle')
                return
            records=limitations(case).get(doc,[])
            if not records:
                receipt.update(unverified=[])
                return
            # Page through even a single exceptionally long observation.
            text=encode(records)
            offset=int(start or 0)
            receipt.update(unverified=text[offset:offset+2600])
            if len(text)>offset+2600:
                receipt.update(next=doc+':'+str(offset+2600))
            return
        if kind=='metadata':
            require(q in case.inv.docs,'Outside permitted inventory')
            state=case.inv.state[q]
            receipt.update(doc=q,physical=state['total'],allowed=state['allowed'],
                           publication=case.inv.docs[q].get('publisher_date'),listing=case.inv.listings.get(q))
            return
        ref,*coordinates=q.split()
        d,_,page=ref.partition(':')
        require(d in case.inv.docs,'Outside permitted inventory')
        try:
            n=int(page)
            box=list(map(int,coordinates))
            if kind=='view' and box or kind=='zoom' and (len(box)!=4 or not
                    (0<=box[0]<box[2]<=1000 and 0<=box[1]<box[3]<=1000)):
                raise ValueError
        except ValueError:
            receipt.update(diagnostic='Use document:page for view. For zoom append left top right bottom, 0..1000')
            return
        require(n in case.inv.state[d]['allowed'],'Outside permitted page scope')
        if len(case.opened|{d})>case.limits['documents'] or len(set(case.pages)|{(d,n)})>case.limits['pages']:
            raise FinishDiscovery('Inspection limit')
        if len(self.images)>=case.limits['images'] or case.views+len(self.images)>=case.limits['image_views']:
            raise FinishDiscovery('Inspection image limit')
        image,binding=evidence.inspect_region(case.root,case.inv.docs[d],n,box)
        if (d,n) in case.pages:
            require(case.pages[d,n]['image']==binding['image'],'Changed original')
        else:
            case.pages[d,n]={k:binding[k] for k in ('sha','physical','image','renderer')}
        case.opened.add(d)
        case.inv.mark(d,[n],'inspected')
        h='view'+str(len(self.images)+1)
        self.images[h]=image
        self.views[h]=dict(document=d,**binding)
        receipt.update(view=self.views[h],discovery_only=True)


def limitations(case):
    result={}
    for d,state in case.inv.state.items():
        sha=case.inv.docs[d]['sha']
        prior=case.parent.get('coverage',{}).get(sha,{}) if sha not in case.stale else {}
        if prior and case.previous_sources[sha]['grant']!=case.inv.docs[d]['grant']:
            prior={}
        for n,p in {**prior.get('passages',{}),**state.get('passages',{})}.items():
            for x in p.get('limitations',[]):
                result.setdefault(d,[]).append(dict(physical=int(n),**x))
    return result


def restrictions(case,units):
    """Only neutral restrictions cross into semantic work. No disputed text or reader theories."""
    warnings=limitations(case)
    result={}
    for u in units:
        d,n=case.location(u)
        for w in warnings.get(d,[]):
            if w['scope']=='document' or w['physical']==n:
                tag=d+':'+str(n)
                result.setdefault(tag,set()).add(w['aspect'])
    return {k:sorted(v) for k,v in sorted(result.items())}
