import {activity, names, institutions, team, roleSources, roster} from './duty-records.js?v=2';
import {normalize} from './menu-search.js?v=5';

// Join only reviewed facts to the exact published decision and source copy.
// Background events have their own sources. Never infer a vote from event.kind.
export function dutyIndex(data, collection, city) {
  const byRecord = new Map(), byActor = new Map();
  const episodes = new Map(collection.episodes.filter(row=>row.municipality_id===city).map(row=>[row.id,row]));
  const published = new Map(data.records.filter(r=>r.original_live && r.is_decision).map(r=>[r.id,data.events[r.milestone]]));
  const available = sha => data.source_copies?.[sha] === 'doc-'+sha.slice(0,20);
  for (const item of activity) {
    const event = published.get(item.record), episode = episodes.get(item.record);
    if (!episode || event?.record !== item.record || !available(item.sha)) continue;
    if (item.primary && event.source?.sha === item.sha &&
        episode.document_id === 'citizen-document:'+item.sha && episode.date === item.date) {
      byRecord.set(item.record, {title:event.heading, primary:item});
    }
  }
  const rows = activity.filter(item=>byRecord.has(item.record) && available(item.sha));
  for (const row of rows) {
    for (const actor of new Set([row.body,...row.actions.map(([key])=>key)])) {
      if (!byActor.has(actor)) byActor.set(actor,[]);
      byActor.get(actor).push(row);
    }
  }
  // A roster entry documents an office even when no reviewed activity is linked.
  const roles = new Map();
  for (const person of team) {
    if (roster.city!==city || !person.refs.every(ref=>available(roleSources[ref].sha))) continue;
    roles.set(person.id,person);
    if (!byActor.has(person.id)) byActor.set(person.id,[]);
  }
  const dated=city===roster.city && available(roleSources.R1.sha) && available(roleSources.R2.sha);
  return {rows,byRecord,byActor,roles,dated,comparison:dated && available(roleSources.R3.sha)};
}

export function renderDirectory(index,term,results,el,actorLink) {
  const words=normalize(term).split(' ');
  const {roles,byActor}=index;
  results.replaceChildren();
  const groups=[
    ['council','חברי המועצה'],['staff','הנהלה ושירות לתושב'],
    ['body','ועדות, גופים ושירותים'],['past','תפקידים שתועדו בעבר'],['other','פעילות שתועדה במסמכים']
  ];
  const keys=new Set([...roles.keys(),...byActor.keys()]);
  for(const [group,title] of groups){
    const grid=el('div','','rd-grid');
    grid.dataset.group=group;
    for(const key of keys){
      const role=roles.get(key);
      if((role?.group||(institutions.has(key)?'body':'other'))!==group)continue;
      const events=[...byActor.get(key)].sort((a,b)=>b.date.localeCompare(a.date));
      const identity=normalize([names[key],role?.title,role?.alias,role?.note].join(' '));
      const remaining=words.filter(word=>!identity.includes(word));
      const newest=events.find(row=>{
        const topic=normalize([row.topic,row.questions?.[key]||row.title].join(' '));
        return remaining.every(word=>topic.includes(word));
      });
      if(remaining.length&&!newest)continue;
      const link=actorLink(key);
      if(role)link.append(el('span',role.title));
      if(newest)link.append(el('small',newest.questions?.[key]||newest.title));
      grid.append(link);
    }
    if(!grid.childElementCount)continue;
    results.append(el('h3',title,'rd-heading'));
    if(group==='council'&&index.dated)results.append(el('p',roster.dates,'rd-note'));
    if(group==='staff')results.append(el('p','מבחר תפקידים לפי דפי המחלקות ומסמכי המליאה. התאריך והמקור מופיעים בלחיצה על השם.','rd-note'));
    results.append(grid);
    if(group==='council'&&index.comparison){
      const info=el('details','','rd-note');
      const link=el('a','לדף חברי המועצה ↗');
      link.href=roleSources.R3.publicUrl;
      link.target='_blank';
      link.rel='noopener noreferrer';
      info.append(el('summary','למה הרשימה שונה מדף חברי המועצה?'),el('p',roster.comparison),link);
      results.append(info);
    }
  }
  if(!results.childElementCount){
    const empty=el('p','לא נמצאה התאמה ברשימה שנבדקה.','rd-note');
    empty.setAttribute('role','status');
    results.append(empty);
  }
}

export function dutyViews({index, city, el, detailLink, recordLink, copyLink}) {
  const {rows,byRecord,byActor,roles} = index;
  const filters = new Map();
  const directory = () => detailLink('כל בעלי התפקידים והגופים','officials',city,'rd-all');
  const actorLink = key => detailLink(names[key],'official',key,'rd-name');
  const context = () => el('p','מבחר ממסמכי המועצה שנבדקו בעזרת בינה מלאכותית. התפקידים נכונים למועד התיעוד. היעדר תיעוד אינו מעיד על היעדר פעילות.','rd-note');

  function entry(record) {
    const selected = byRecord.get(record);
    if (!selected) return null;
    const box = el('section','','rd-entry');
    const open = detailLink('מי עשה מה?','duties',record,'rd-open');
    open.append(el('span','לפעולות ולמקורות ←'));
    const people = el('div','','rd-names');
    for (const key of new Set(selected.primary.actions.map(([key])=>key))) people.append(actorLink(key));
    box.append(open,people);
    return box;
  }

  function questionEntry(records) {
    const related = [...new Set(records)].filter(id=>byRecord.has(id));
    if (!related.length) return null;
    const box = el('section','','rd-entry');
    box.append(el('strong','מי עשה מה?'));
    for (const id of related) {
      box.append(detailLink(byRecord.get(id).title,'duties',id,'rd-open'));
    }
    return box;
  }

  function source(row) {
    const footer = el('div','','rd-source');
    footer.append(el('span',row.source));
    for (const page of row.pages.length ? row.pages : [null]) {
      const label = page ? 'עמ׳ '+page : row.publicUrl ? 'לדף השמור' : 'לקטע מהעותק השמור';
      const a = copyLink(label,row.sha,page);
      a.title = row.source;
      a.setAttribute('aria-label',row.source+' · '+label);
      if (page) a.type = 'application/pdf';
      if (page || row.publicUrl) a.dataset.corpusDocumentId = 'doc-'+row.sha.slice(0,20);
      footer.append(a);
    }
    if (row.publicUrl) {
      const a = el('a','לאתר הרשות ↗');
      a.href = row.publicUrl;
      a.target = '_blank';
      a.rel = 'noopener noreferrer';
      footer.append(a);
    }
    return footer;
  }

  function card(row, actions, profile) {
    const article = el('article','','rd-event');
    article.dataset.activity = row.id;
    const meta = el('div','','rd-meta');
    const date = row.date.split('-').reverse().join('.');
    meta.append(el('span',row.checked ? 'נבדק ב־'+date : date),el('span',row.topic));
    article.append(meta,el('h3',row.questions?.[profile]||row.title));
    for (const [actor,kind,text] of actions) {
      const action = el('div','','rd-action');
      const heading = el('div','','rd-line');
      if (profile!==actor) heading.append(actorLink(actor));
      heading.append(el('strong',kind));
      action.append(heading,el('p',text));
      article.append(action);
    }
    // Keep the outcome visible alongside personal questions or votes, without
    // attributing a collective decision to the person whose profile is open.
    if (profile && !institutions.has(profile)) {
      const outcome=row.actions.find(([actor])=>institutions.has(actor));
      if(outcome)article.append(el('p',names[outcome[0]]+' · '+outcome[2],'rd-result'));
    }
    article.append(source(row));
    const links = el('div','','rd-related');
    if(profile && !institutions.has(profile))links.append(detailLink('לכל הפעולות בנושא', 'duties',row.record,'rd-more'));
    if (row.body!==profile && !actions.some(([key])=>key===row.body)) links.append(actorLink(row.body));
    const decision = recordLink(row.record);
    decision.prepend(row.primary ? 'להחלטה · ' : 'להחלטה קשורה · ');
    links.append(decision);
    article.append(links);
    return article;
  }

  function decision(id) {
    const selected = byRecord.get(id);
    if (!selected) return null;
    const box = el('div','','rd-view');
    const main = selected.primary;
    box.append(context(),card(main,main.actions));
    const others = rows.filter(row=>row.series===main.series && row!==main);
    if (others.length) {
      box.append(el('h3','עוד תיעוד בנושא','rd-heading'));
      for (const row of others) box.append(card(row,row.actions));
    }
    box.append(directory());
    return {label:'מי עשה מה?',title:selected.title,body:[box]};
  }

  function list() {
    if (!byActor.size) return null;
    const box = el('div','','rd-view');
    const input = el('input');
    input.type = 'search';
    input.placeholder = 'חיפוש לפי שם, תפקיד או נושא';
    input.setAttribute('aria-label',input.placeholder);
    const results = el('div');
    function update() {
      renderDirectory(index,input.value,results,el,actorLink);
    }
    input.addEventListener('input',()=>{filters.set('directory',input.value);update();});
    input.value=filters.get('directory')||'';
    update();
    box.append(context(),input,results);
    return {label:'פעילות ציבורית מתועדת',title:'מי במועצה',body:[box]};
  }

  function position(role) {
    const panel=el('section','','rd-position');
    panel.append(el('strong',role.title));
    if(role.note)panel.append(el('p',role.note));
    for(const ref of role.refs)panel.append(source(roleSources[ref]));
    return panel;
  }

  function profile(id) {
    if (!byActor.has(id)) return null;
    const box = el('div','','rd-view');
    const events = byActor.get(id).map(row=>({
      row,actions:row.actions.filter(([actor])=>row.body===id || actor===id)
    })).sort((a,b)=>b.row.date.localeCompare(a.row.date));
    const controls = el('div','','rd-filters'), feed = el('div');
    const selected = filters.get(id)||{};
    filters.set(id,selected);
    function render() {
      feed.replaceChildren();
      for (const {row,actions} of events) {
        if (selected.year && !row.date.startsWith(selected.year)) continue;
        if (selected.topic && selected.topic!==row.topic) continue;
        const visible = actions.filter(([,kind])=>!selected.kind||selected.kind===kind);
        if (visible.length) feed.append(card(row,visible,id));
      }
      if (!feed.childElementCount) feed.append(el('p','לא נמצא תיעוד שמתאים לסינון הזה.'));
    }
    function select(key,label,values) {
      const choices = new Set(values);
      if (choices.size<2) return;
      const field = el('select');
      field.setAttribute('aria-label',label);
      for (const choice of ['',...choices]) {
        const option = el('option',choice||label);
        option.value = choice;
        field.append(option);
      }
      field.value=selected[key]||'';
      field.onchange=()=>{selected[key]=field.value;render();};
      controls.append(field);
    }
    select('topic','כל הנושאים',events.map(({row})=>row.topic));
    select('kind','כל הפעולות',events.flatMap(({actions})=>actions.map(([,kind])=>kind)));
    select('year','כל השנים',events.map(({row})=>row.date.slice(0,4)));
    const role=roles.get(id);
    if(role)box.append(position(role));
    box.append(directory(),context());
    if(events.length){
      box.append(controls,feed);
      render();
    }else{
      box.append(el('p','התפקיד מתועד במקור שלמעלה. עדיין אין כאן דיונים או החלטות שנבדקו ושויכו אישית לשם זה.','rd-note'));
    }
    return {label:institutions.has(id)?'פעילות והחלטות הקשורות לגוף או לתפקיד':'פעילות ציבורית מתועדת',title:names[id],body:[box]};
  }

  return {entry,questionEntry,detail(kind,id) {
    if (kind==='officials' && id===city) return list();
    if (kind==='official') return profile(id);
    if (kind==='duties') return decision(id);
    return null;
  }};
}
