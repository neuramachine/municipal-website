// The catalogue and the dashboard use one edition. Keep unresolved decisions
// qualified even if a separate content request is interrupted during a reload.
export function identity(response) {
  return {edition:response.headers.get("X-Municipal-Edition"),
    digest:response.headers.get("X-Municipal-Content"),
    conflicts:(response.headers.get("X-Municipal-Conflicts")||"").split(",").filter(Boolean)};
}

export async function residentContent(){
  try {
    const response=await fetch('/api/resident-content',{signal:AbortSignal.timeout(4000)});
    if(!response.ok)return null;
    const bytes=await response.arrayBuffer();
    const hash=await crypto.subtle.digest('SHA-256',bytes);
    const digest=Array.from(new Uint8Array(hash),n=>n.toString(16).padStart(2,'0')).join('');
    return {...identity(response),digest,data:JSON.parse(new TextDecoder().decode(bytes))};
  } catch { return null; }
}

export function bindContent(data, content, ...inputs){
  const same=inputs.every(i=>i.edition && i.edition===content?.edition && i.digest===content.digest);
  const book=same && [1,2].includes(content.data?.format) && content.data.municipality===data.cities[0]?.id ? content.data : null;
  data.editorial={book,identity:inputs.at(-1),conflicts:[...new Set(inputs.flatMap(i=>i.conflicts))]};
  return book?.decision_briefs;
}

// Assemble view references only from the prepared relationships. A detached
// timeline or a mismatched iframe may lose a comparison, never its warning.
export function indexChanges(collection, data) {
  const result=new Map(), content=data?.editorial?.book?.format===2?data.editorial.book.comparisons:null;
  const episodes=new Map(collection.episodes.map(r=>[r.id,r]));
  if(!data)return result;
  const records=new Map(data.records.map(r=>[r.id,r]));
  const cities=new Map(data.issues.map(i=>[i.id,i.city]));
  const available=sha=>sha && data.source_copies?.[sha]==='doc-'+sha.slice(0,20);
  const disputed=new Set([...(data?.editorial?.conflicts||[]),...Object.keys(content?.conflicts||{})]);
  for(const id of new Set([...disputed,...Object.keys(content?.steps||{})])){
    const row=records.get(id),event=data.events[row?.milestone],episode=episodes.get(id);
    if(!row?.is_decision || !episode || event?.record!==id || event.id!==row.milestone ||
       event.issue!==row.issue || cities.get(row.issue)!==episode.municipality_id ||
       episode.municipality_id!==data.cities[0]?.id)continue;
    const item=content?.steps[id];
    const matched=item && row.original_live && episode.document_id==='citizen-document:'+item.sha &&
      episode.date===item.date && episode.date_role===item.date_role &&
      event.observed===item.date && event.date_role===item.event_role && event.source?.sha===item.sha &&
      event.pages?.includes(item.page) && available(item.sha);
    const register=content?.conflicts[id];
    const verified=matched && !!item.warning && !!available(register);
    if(disputed.has(id) && !verified){
      const step={id,status:'נדרש בירור',warning:matched && (!available(register)||item.warning)?
        'עותק המרשם אינו זמין להשוואה. יש לבדוק את ההחלטה שנמסרה למבקש.':
        'יש לבדוק את המקורות ואת ההחלטה שנמסרה למבקש.'};
      if(matched) Object.assign(step,{title:item.title||step.status,page:item.page,sha:item.sha});
      else step.title=step.status;
      result.set(id,{step,event,register:false});
    }else if(matched)result.set(id,{step:{...item,id,register},event,register:verified});
  }
  if(!content)return result;
  const chainViews=new Map();
  for(const [key,chain] of Object.entries(content.chains)){
    const stages=chain.members.map(id=>result.get(id)?.step);
    if(!stages.every(s=>s?.sha))continue;
    chainViews.set(key,stages);
    for(const step of stages)result.get(step.id).chain=stages;
  }
  for(const group of Object.values(content.groups)){
    const chains=group.chains.map(key=>chainViews.get(key));
    if(chains.some(c=>!c)||group.sources.some(([,sha])=>!available(sha)))continue;
    const stages=chains.flat();
    if(stages.some(s=>s.warning&&!result.get(s.id).register))continue;
    const related=content.related[group.related];
    const comparison={...group,chains,related};
    for(const step of stages)result.get(step.id).comparison=comparison;
  }
  return result;
}

export function changeViews({changes, el, recordLink, copyLink, sourceLink}) {
  function warning(id) {
    const entry = changes.get(id);
    if (!entry?.step.warning) return;
    const {step,register} = entry;
    const box = el('aside','','rc-conflict');
    box.append(el('strong','מה כתוב בכל מקור?'),el('p',step.warning));
    const links = el('div','','rc-links');
    if(step.sha)links.append(copyLink('פרוטוקול · עמ׳ '+step.page,step.sha,step.page));
    if (register) links.append(copyLink('מרשם הבקשות',step.register));
    box.append(links);
    return box;
  }
  function comparison(id) {
    const item = changes.get(id)?.comparison;
    if (!item) return;
    const box = el('section','','rc-change');
    box.append(el('h3','מה השתנה?'),el('p',item.lead));
    const fold = el('details');
    fold.append(el('summary',item.toggle || 'השוואה ומקורות'));
    const table = el('table');
    table.setAttribute('aria-label',item.columns.join(' לעומת '));
    const head = table.createTHead().insertRow();
    for (const label of ['נושא',...item.columns]) {
      const th = el('th',label);
      th.scope = 'col';
      head.append(th);
    }
    const body = table.createTBody();
    for (const [label,...values] of item.rows) {
      const row = body.insertRow(), th = el('th',label);
      th.scope = 'row';
      row.append(th);
      for (const value of values) row.insertCell().append(el('bdi',value));
    }
    fold.append(table,el('p',item.note,'rc-note'),el('h4','החלטות ומקורות'));
    for (const chain of item.chains) {
      const list = el('ol');
      for (const step of chain) {
        const li = el('li'), date = el('time',step.date.split('-').reverse().join('.'));
        date.dateTime = step.date;
        const label = step.id === id ? el('strong') : recordLink(step.id);
        label.textContent = step.label;
        if (step.id === id) li.setAttribute('aria-current','step');
        const pages = el('div','','rc-links');
        pages.append(copyLink('עמ׳ '+step.page,step.sha,step.page));
        if (step.register) pages.append(copyLink('מרשם',step.register));
        for (const a of pages.children) a.setAttribute('aria-label',step.label+' · '+a.textContent);
        li.append(date,label,pages);
        list.append(li);
      }
      fold.append(list);
    }
    const extra = el('div','','rc-links rc-more');
    for (const [title,sha,...pages] of item.sources) {
      if (!pages.length) extra.append(copyLink(title,sha));
      for (const page of pages) extra.append(copyLink(title+' · עמ׳ '+page,sha,page));
    }
    if (item.external) extra.append(sourceLink(...item.external));
    if (extra.childElementCount) fold.append(extra);
    const related=item.related;
    if (related?.members.includes(id) && related.members.every(key=>changes.get(key)?.register)) {
      const peers=el('div','','rc-links');
      for (const key of related.members) if (key!==id) peers.append(recordLink(key));
      fold.append(el('h4',related.heading),el('p',related.text,'rc-note'),peers);
    }
    box.append(fold);
    return box;
  }
  return {warning,comparison};
}
