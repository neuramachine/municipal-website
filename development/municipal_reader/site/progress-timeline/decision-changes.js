import {changeCases} from './change-cases.js?v=1';

// This is a display layer. Neither a common topic, applicant, location nor
// meeting is enough to link decisions, and a comparison never extends a chain.
export function indexChanges(collection, data) {
  const episodes = new Map(collection.episodes.map(row=>[row.id,row]));
  const records = new Map(data?.records.map(row=>[row.id,row]));
  const cities = new Map(data?.issues.map(row=>[row.id,row.city]));
  const available = sha => data?.source_copies?.[sha] === 'doc-'+sha.slice(0,20);
  const result = new Map();
  for (const item of changeCases) {
    const stages = item.chains.flat();
    for (const step of stages) {
      const episode = episodes.get(step.id);
      if (episode?.document_id !== 'citizen-document:'+step.sha ||
          episode.date !== step.date || episode.municipality_id !== item.city) continue;
      // The opening feed can render before the timeline has arrived.
      if (!data) {
        result.set(step.id,{step});
        continue;
      }
      const row = records.get(step.id), event = data.events[row?.milestone];
      if (!row?.is_decision || !row.original_live || event?.record !== step.id || event.id !== row.milestone ||
          event.issue !== row.issue || cities.get(row.issue) !== item.city ||
          event.observed !== step.date || event.source?.sha !== step.sha ||
          !event.pages?.includes(step.page) || !available(step.sha)) continue;
      const register=step.register && available(step.register);
      const display=step.register && !register ? {...step,status:'נדרש בירור'} : step;
      result.set(step.id,{step:display,event,register});
    }
    if (!data) continue;
    // A missing comparison document must not suppress the original decision
    // or a warning backed by its own two sources.
    for (const chain of item.chains) {
      if (!chain.every(s=>result.has(s.id))) continue;
      for (const step of chain) result.get(step.id).chain = chain;
    }
    if (stages.every(s=>result.has(s.id) && (!s.register || result.get(s.id).register)) &&
        item.sources.every(([,sha])=>available(sha))) {
      for (const step of stages) result.get(step.id).comparison = item;
    }
  }
  return result;
}

export function changeViews({changes, el, recordLink, copyLink, sourceLink}) {
  function warning(id) {
    const entry = changes.get(id);
    if (!entry?.step.warning) return;
    const {step,register} = entry;
    const box = el('aside','','rc-conflict');
    box.append(el('strong','מה כתוב בכל מקור?'),el('p',register ? step.warning :
      'עותק המרשם אינו זמין להשוואה. יש לבדוק את ההחלטה שנמסרה למבקש.'));
    const links = el('div','','rc-links');
    links.append(copyLink('פרוטוקול · עמ׳ '+step.page,step.sha,step.page));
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
    if (related?.steps.some(s=>s.id===id) && related.steps.every(s=>changes.get(s.id)?.register)) {
      const peers=el('div','','rc-links');
      for (const step of related.steps) if (step.id!==id) peers.append(recordLink(step.id));
      fold.append(el('h4',related.heading),el('p',related.text,'rc-note'),peers);
    }
    box.append(fold);
    return box;
  }
  return {warning,comparison};
}
