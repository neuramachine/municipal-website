import {backgroundPairs} from './timeline-background.js?v=1';

// A topic can collect multiple projects. Trace only documented history edges
// from the selected action. Another decision can be shown as a neighbor, but
// cannot bridge two actions merely because they were voted on together.
export function indexDecisionHistory({links, events, records}) {
  const decisions = new Set(records.filter(r => r.is_decision).map(r => r.milestone));
  const neighbors = new Map();
  const pairKey = (a,b) => JSON.stringify([a,b].sort());
  const background = new Set(backgroundPairs.map(([a,b]) => pairKey(a,b)));
  function add(from,to) {
    if (!neighbors.has(from)) neighbors.set(from,new Set());
    neighbors.get(from).add(to);
  }
  for (const {src,dst,relation} of links) {
    if (relation !== 'history' || !events[src] || !events[dst] ||
        events[src].issue !== events[dst].issue || background.has(pairKey(src,dst))) continue;
    add(src,dst);
    add(dst,src);
  }
  return function connectedStages(selected) {
    const seen = new Set([selected]), queue = [selected];
    for (const current of queue) {
      for (const next of neighbors.get(current) || []) {
        if (seen.has(next)) continue;
        seen.add(next);
        if (!decisions.has(next)) queue.push(next);
      }
    }
    return seen;
  };
}

// Display-only context. Never put a document date into observed, day or sort keys.
export function withDateContext(data) {
  const events={...data.events};
  const cities=new Map(data.issues.map(i=>[i.id,i.city]));
  const records=new Map(data.records.map(r=>[r.milestone,r]));
  const valid=value=>/^\d{4}-\d{2}-\d{2}$/.test(value) && Number.isFinite(Date.parse(value)) &&
    new Date(value).toISOString().slice(0,10)===value;
  for(const event of Object.values(events)){
    const row=records.get(event.id);
    if(!row?.is_decision || row.id!==event.record || event.observed || row.day || row.action_date)continue;
    const signature=['signature','undated_signature'].includes(row.date_role||event.date_role);
    const unknown=signature?'מועד החתימה לא ידוע':event.display_date||'מועד ההחלטה לא ידוע';
    const dates=new Map();
    const context=row.meeting?.date_context||event.meeting?.date_context;
    if(context && valid(context.value) && Number.isInteger(context.page) && context.page>0 &&
       typeof context.quote==='string' && context.quote.trim()){
      if(context.role==='document')dates.set(context.value,'תאריך המסמך');
      if(context.role==='meeting')dates.set(context.value,'מועד הישיבה');
    }
    // Older exports have direct reviewed links, sometimes across projects.
    // Neither a common project nor sharing a PDF alone identifies the action.
    const sha=event.source?.sha, city=cities.get(event.issue);
    if(city && /^[a-f0-9]{64}$/.test(sha))for(const edge of data.links){
      if(edge.relation!=='history'||(edge.src!==event.id && edge.dst!==event.id))continue;
      const peer=events[edge.src===event.id?edge.dst:edge.src];
      if(!peer || peer===event || peer.source?.sha!==sha || cities.get(peer.issue)!==city || !valid(peer.observed))continue;
      const other=records.get(peer.id);
      if(peer.date_role==='committee_meeting_date' && other?.id===peer.record &&
         other?.decision_type?.code==='recommended' && other.decision_subject?.code==='tender_selection'){
        dates.set(peer.observed,'המלצת ועדת המכרזים מיום');
      }else if(['meeting_date','committee_meeting_date','document_date'].includes(peer.date_role) && !dates.has(peer.observed)){
        dates.set(peer.observed,peer.date_role==='document_date'?'תאריך המסמך':'מועד הישיבה');
      }
    }
    const [[day,label]=[]]=dates;
    const display_date=dates.size===1?unknown+' · '+label+' '+day.split('-').reverse().join('.'):unknown;
    events[event.id]={...event,display_date,undatedLabel:display_date};
  }
  return {...data,events};
}

// The dashboard rebuilds its list on search and topic changes.
export function bindDecisionDates(root,events){
  const labels=new Map(Object.values(events).filter(e=>e.undatedLabel).map(e=>[e.record,e.undatedLabel]));
  const picker=root.querySelector('#narrative-story-picker');
  function refresh(){
    for(const [id,label] of labels){
      const date=picker.querySelector('[data-item-id="'+CSS.escape(id)+'"] small');
      if(date && date.textContent!==label){
        date.textContent=label;
        date.classList.add('pt-undated');
      }
    }
  }
  if(picker && labels.size){
    refresh();
    new MutationObserver(refresh).observe(picker,{childList:true});
  }
  return id=>{
    const item=root.timelineDecisionPreview?.(id);
    const label=item && id==='record-'+item.recordId && labels.get(item.recordId);
    return label?{...item,date:label}:item;
  };
}
