import {normalize,citySearch} from './menu-search.js?v=5';

// Two perspectives for the same reader. Bookmarks retain their original keys.
export const audienceLabels={resident:'שאלות לתושב',decision:'שאלות על החלטות'};
export function questionHeader(doc,nav,resident,cityPicker) {
  const group=doc.createElement('div');
  group.className='pt-question-header';
  resident.before(group);
  resident.id='pt-resident-questions';
  const nativeList=resident.querySelector('.layoutQuestionList');
  const council=doc.createElement('details');
  council.id='pt-council-questions';
  council.className='layoutQuestions';
  const heading=doc.createElement('summary');
  const panel=doc.createElement('div');
  panel.className='layoutQuestionMenu';
  council.append(heading,panel);
  group.append(resident,council);
  const toggle = doc.createElement('button');
  toggle.type='button'; toggle.className='r-questions'; toggle.textContent='שאלות';
  toggle.setAttribute('aria-expanded','false');
  toggle.setAttribute('aria-controls','pt-resident-questions pt-council-questions');
  group.prepend(toggle);
  const panels={};
  for(const [audience,menu] of [['resident',resident],['decision',council]]){
    menu.querySelector('summary').textContent=audienceLabels[audience];
    const box=menu.querySelector('.layoutQuestionMenu');
    const container=doc.createElement('div');
    container.id=audience==='resident'?'pt-city-questions':'pt-decision-questions';
    box.prepend(container);
    const tabs = doc.createElement('div');
    tabs.className='r-audience';
    for(const [item,scope] of [[resident,'resident'],[council,'decision']]) {
      const tab=doc.createElement('button');
      tab.type='button'; tab.textContent=audienceLabels[scope];
      tab.setAttribute('aria-pressed',String(item===menu));
      tab.onclick=()=>{ if(item!==menu) item.querySelector('summary').click(); };
      tabs.append(tab);
    }
    box.prepend(tabs);
    panels[audience]={container,menu,tabs,city:'',subject:null};
  }
  // Keep the native buttons with their original handlers for existing answers.
  // The visible menus use their ranks, including when a native answer belongs
  // under decisions. The search results dispatch to the same buttons.
  nativeList.hidden=true;
  council.hidden=true;
  const menus=new Map([['resident-questions',resident],['council-questions',council]]);
  const win=doc.defaultView;
  const compact=win.matchMedia('(max-width:900px), (max-width:1000px) and (max-height:500px) and (pointer:coarse)');
  function fitMenu() {
    const expanded=Boolean(currentMenu() || doc.querySelector('.layoutEmptyQuestions[open]'));
    toggle.setAttribute('aria-expanded',String(expanded));
    doc.querySelector('.r-mobile-questions')?.setAttribute('aria-expanded',String(expanded));
  }
  function toggleQuestions() {
    if(currentMenu())closeMenu();
    else ([resident,council].find(m=>!m.hidden)||doc.querySelector('.layoutEmptyQuestions'))?.querySelector('summary').click();
  }
  toggle.onclick=toggleQuestions;
  doc.querySelector('.layoutEmptyQuestions')?.addEventListener('toggle',fitMenu);
  doc.addEventListener('click',event=>{
    if(event.target.closest('.r-mobile-questions')) toggleQuestions();
  });
  const readingAnswer=()=>doc.querySelector('dialog.pt-docked-answer[open]');
  const currentMenu=()=>[...menus.values()].find(menu=>menu.open);
  function showMenu(selected) {
    for(const menu of menus.values())menu.open=menu===selected && !menu.hidden;
    if(selected?.open) {
      const box=selected.querySelector('.layoutQuestionMenu');
      box.scrollTop=0;
      box.querySelector('.r-audience:not([hidden]) [aria-pressed="true"], .pt-subject-choice')?.focus({preventScroll:true});
    }
    fitMenu();
  }
  function closeMenu() {
    if(currentMenu())showMenu(null);
    if([...menus.keys()].some(kind=>nav.detail().has(kind)))nav.open('','',true);
  }
  for(const [kind,menu] of menus){
    menu.querySelector('summary').addEventListener('click',event=>{
      event.preventDefault();
      if(menu.open)closeMenu();
      // A menu can be used while the selected answer is still on screen.
      else if(readingAnswer())showMenu(menu);
      else nav.open(kind,cityPicker.value);
    });
  }
  doc.addEventListener('pointerdown',event=>{
    if(!group.contains(event.target) && !event.target.closest('.r-mobile-questions'))closeMenu();
  });
  cityPicker.addEventListener('change',closeMenu);
  doc.addEventListener('keydown',event=>{
    if(event.key!=='Escape')return;
    const menu=currentMenu() || [...menus].find(([kind])=>nav.detail().has(kind))?.[1];
    if(!menu)return;
    closeMenu();
    (compact.matches?doc.querySelector('.r-mobile-questions'):toggle)?.focus({preventScroll:true});
  });
  function node(tag, className, text) {
    const item = doc.createElement(tag);
    if (className) item.className = className;
    if (text != null) item.textContent = text;
    return item;
  }

  function questionList(questions, audience, byImpact, makeLink) {
    const list = node('ul', 'layoutQuestionList');
    list.classList.toggle('pt-impact-order', audience === 'decision' && byImpact);
    for (const q of questions) {
      const row = node('li');
      const link = makeLink(q);
      const year = q.relevance_year ?? null;
      if (q.year_basis) link.title = [q.year_basis.role, q.year_basis.date].join(' · ');
      if (audience === 'decision') {
        row.dataset.relevanceYear = year ?? '';
        if (!byImpact) {
          const heading = node('span', 'pt-question-year', year ?? 'ללא שנה מתועדת');
          heading.setAttribute('role','heading');
          heading.setAttribute('aria-level','4');
          row.append(heading);
        }
      }
      row.append(link);
      if (q.related?.length) row.append(node('small','rq-via','לפי החלטה קשורה'));
      else if(q.context)row.append(node('small','rq-via',q.context));
      if (audience === 'decision' && byImpact && year !== null) {
        const date = node('small', 'pt-item-year', year);
        if (link.title) date.title = link.title;
        row.append(date);
      }
      list.append(row);
    }
    const rows = [...list.children].map((row, i) => ({
      row, title: normalize(questions[i].title), year: questions[i].relevance_year ?? null,
      heading: row.querySelector('.pt-question-year'),
    }));
    function filter(query) {
      const words = normalize(query).split(' ').filter(Boolean);
      let count = 0, previousYear;
      for (const {row, title, year, heading} of rows) {
        row.hidden = !words.every(word => title.includes(word));
        if (row.hidden) continue;
        if (heading) heading.hidden = year === previousYear;
        previousYear = year;
        count++;
      }
      return count;
    }
    filter('');
    return {list, filter};
  }

  // Topic and decision menus use the same Hebrew matching and filtering.
  function addFilter(tools, {list,filter}, count, placeholder, label) {
    if (count <= 10) return;
    const input = node('input','pt-subject-filter');
    input.type = 'search';
    input.placeholder = placeholder;
    input.setAttribute('aria-label', label);
    const status = node('p','pt-subject-status');
    status.setAttribute('role','status');
    status.hidden = true;
    tools.append(input, status);
    function applyFilter() {
      const found = filter(input.value);
      list.scrollTop = 0;
      status.hidden = !input.value.trim();
      status.textContent = found ? found + ' מתוך ' + count : 'לא נמצאו שאלות מתאימות';
    }
    input.addEventListener('input', applyFilter);
    return () => {
      if (!input.value) return;
      input.value = '';
      applyFilter();
    };
  }

  function fillPanel(audience, questions, makeLink, labels) {
    const panel = panels[audience];
    const {container, menu} = panel;
    if (panel.city !== cityPicker.value) panel.subject = null;
    panel.city = cityPicker.value;
    menu.hidden = !questions.length;
    const byImpact = questions.some(q => q.priority_order === 'impact');
    if (audience === 'decision' && !byImpact)
      questions.sort((a,b) => (b.relevance_year ?? -1) - (a.relevance_year ?? -1));

    const index = node('ul', 'pt-subject-index');
    index.setAttribute('aria-label','נושאים');
    const sections = new Map(), controls = new Map(), resetFilters = [];
    function selectSubject(subject, focus) {
      panel.subject = sections.has(subject) ? subject : null;
      for (const reset of resetFilters) reset();
      index.hidden = panel.subject !== null;
      for (const [key, section] of sections) section.hidden = key !== panel.subject;
      container.parentElement.scrollTop = 0;
      focus?.focus({preventScroll:true});
    }

    for (const [subject, label] of labels) {
      const members = questions.filter(q => q.subject === subject || q.related?.includes(subject));
      if (!members.length) continue;
      const section = node('section','pt-subject-section');
      const sectionId = container.id + '-' + subject;
      section.id = sectionId;
      section.dataset.subject = subject;
      section.hidden = true;
      const heading = node('h3', 'pt-subject-title', label);
      heading.id = sectionId + '-title';
      section.setAttribute('aria-labelledby', heading.id);
      const back = node('button','pt-subject-back','כל הנושאים');
      back.type = 'button';
      const top = node('div','pt-subject-top');
      top.append(back, heading);
      const group = questionList(members, audience, byImpact, makeLink);
      const siblings = node('div','pt-subject-tools');
      siblings.append(top);
      section.append(siblings, group.list);
      const reset = addFilter(siblings,group,members.length,'סינון שאלות בנושא','סינון שאלות בנושא '+label);
      if(reset)resetFilters.push(reset);

      const button = node('button','pt-subject-choice');
      button.type = 'button';
      button.dataset.subject = subject;
      button.setAttribute('aria-controls', sectionId);
      const count = node('span','pt-subject-count',members.length);
      button.setAttribute('aria-label', label + ', ' + (members.length === 1 ? 'שאלה אחת' : members.length + ' שאלות'));
      button.append(node('span','',label), count);
      const item = node('li');
      item.append(button);
      index.append(item);
      sections.set(subject, section);
      controls.set(subject, button);
      button.addEventListener('click', () => selectSubject(subject, back));
      back.addEventListener('click', () => selectSubject(null, button));
    }
    // A late native menu refresh can replace the controls while one has focus.
    const active = doc.activeElement;
    const activeSubject = active?.closest('[data-subject]')?.dataset.subject;
    const restoreFocus = container.contains(active);
    const filterAll = node('input','pt-subject-filter rq-all');
    filterAll.type='search';
    filterAll.placeholder='חיפוש בכל השאלות ('+questions.length+')';
    filterAll.setAttribute('aria-label',filterAll.placeholder);
    const matches = node('div','rq-matches');
    filterAll.oninput=()=>{
      const query=normalize(filterAll.value);
      index.hidden=Boolean(query);
      matches.replaceChildren();
      if (!query) return;
      const words=query.split(' ');
      const hits=questions.filter(q=>words.every(w=>normalize(q.title).includes(w)));
      matches.append(node('p','',hits.length ? hits.length+' שאלות' : 'לא נמצאו שאלות מתאימות'));
      if(hits.length)matches.append(questionList(hits,audience,byImpact,makeLink).list);
    };
    resetFilters.push(()=>{filterAll.value='';matches.replaceChildren();filterAll.hidden=panel.subject!==null;});
    container.replaceChildren(filterAll,matches,index, ...sections.values());
    selectSubject(panel.subject, restoreFocus && (panel.subject
      ? sections.get(panel.subject)?.querySelector('button')
      : controls.get(activeSubject)) || null);
  }
  return {
    close: closeMenu,
    recordList(container,questions,makeLink) {
      const group=questionList(questions,'resident',false,makeLink);
      const label='חיפוש בשאלות על ההחלטה';
      const reset=addFilter(container,group,questions.length,label,label);
      container.append(group.list);
      return reset;
    },
    fill(rows, makeLink, labels) {
      for (const audience of Object.keys(panels))
        fillPanel(audience, rows.filter(q => q.audience === audience), makeLink, labels);
      for(const panel of Object.values(panels)) panel.tabs.hidden=resident.hidden||council.hidden;
    },
    restore(kind,id,city) {
      const requested=menus.get(kind);
      if(requested && city===id && requested!==currentMenu())showMenu(requested);
      else if(!requested && !readingAnswer() && currentMenu())showMenu(null);
      fitMenu();
    }
  };
}

// Existing topic assignments are evidence about the decision, not new
// classifications of the question. Keep the reason for each match visible.
export function questionTopics(collection,city,data) {
  const graph=collection.topic_graph;
  const nodes=new Map(graph.nodes.map(n=>[n.id,n]));
  const labels=new Map(graph.nodes.filter(n=>n.kind==='category'&&(!n.municipality_id||n.municipality_id===city))
    .map(n=>[n.id,n.label_he||n.label]));
  labels.set('safety','ביטחון וחירום');
  labels.set('religion','דת ושירותי דת');
  labels.set('overview','תמונה כללית');
  labels.set('independent','מחקרים ושאלות ללא שיוך נושאי');
  const byRecord=new Map();
  for(const a of graph.assignments){
    const ids=new Set();
    for(const id of a.topic_ids) {
      const seen=new Set();
      for(let n=nodes.get(id);n&&!seen.has(n.id);n=nodes.get(n.parent_id)){
        if(n.municipality_id&&n.municipality_id!==city)break;
        seen.add(n.id);
        if(n.kind==='category'&&labels.has(n.id))ids.add(n.id);
      }
    }
    byRecord.set(a.episode_id,[...ids]);
  }
  const issueByQuestion=new Map((data?.questions||[]).filter(q=>q.city===city).map(q=>[q.id,q.issue]));
  const related=q=>[...new Set((q.records||[]).flatMap(k=>byRecord.get(k)||[]))];
  function subjects(q){
    const current=collection.question_subjects?.[city]?.[q.kind]?.[q.id];
    if(current?.[0]===q.title&&labels.has(current[1]))return [current[1]];
    const ids=related(q);
    return ids.length?ids:['independent'];
  }
  const titles=new Map((data?.issues||[]).filter(i=>i.city===city).map(i=>[i.id,i.title]));
  const context=q=>titles.get(issueByQuestion.get(q.id))||(q.kind==='map-question'?'שאלה על המפה':'');
  return {labels,byRecord,related,subjects,issueByQuestion,context};
}

// Preserve exact matches, dates and house numbers. For longer questions,
// rank non-exact suggestions by rare words shared with reviewed titles.
// Loose matches are navigation suggestions only, never an answer.
export function readerSearch(rows){
  const exactSearch=citySearch(rows);
  const common=new Set(normalize('מה מי האם של את יש על או עם אני איך כמה אילו איזה איפה אפשר לי שלי את זה וגם כבר מתי למה').split(' '));
  const words=s=>new Set(normalize(s).split(' ').filter(w=>w.length>=2&&!common.has(w)));
  const same=(w,t)=>w===t||[w,t].some((v,i)=>v.length>3&&/^[ובכלמהש]/.test(v)&&v.slice(1)===(i?w:t));
  const docs=rows.filter(r=>r.kind==='record'||r.audience).map(row=>({row,tokens:words(row.title)}));
  const freq=new Map();
  for(const {tokens} of docs) for(const t of tokens)freq.set(t,(freq.get(t)||0)+1);
  return raw=>{
    const result=exactSearch(raw);
    const query=[...words(raw)];
    const natural=/[?？]|^(?:האם|מתי|מה|איך|כמה|איפה|למה|מדוע|היכן|מי)\s/.test(raw);
    if(result.decisionOnly||result.hits[0]?.exact||query.length<2||query.some(w=>/\d/.test(w)))return result;
    if(!natural&&result.hits.length)return result;
    const ranked=[];
    const seen=new Set(result.hits.map(h=>h.row));
    for(const {row,tokens} of docs){
      if(seen.has(row)||row.detail?.awaiting_source_review)continue;
      const matched=query.filter(q=>[...tokens].some(t=>same(t,q)));
      if(matched.length<Math.max(2,Math.ceil(query.length*.55)))continue;
      const score=matched.reduce((n,t)=>n+Math.log((docs.length+1)/(1+(freq.get(t)||0))),0);
      ranked.push({row,score,similar:true});
    }
    ranked.sort((a,b)=>b.score-a.score||a.row.rank-b.row.rank);
    const all=[...result.hits,...ranked.slice(0,8)];
    if(natural)all.sort((a,b)=>Number(!!b.row.audience)-Number(!!a.row.audience));
    return {...result,hits:all};
  };
}

// Store only selected public identifiers and the versions seen on this
// browser. Never persist a search, an address or an inferred personal profile.
export function subscriptions(city) {
  const key='reader.follows.v1.'+city;
  let state={};
  try{const saved=JSON.parse(localStorage.getItem(key));if(saved&&typeof saved==='object'&&!Array.isArray(saved))state=saved;}catch{}
  return {
    entries:()=>Object.entries(state),
    has:id=>Object.hasOwn(state,id),
    changed:(id,version)=>Object.hasOwn(state,id)&&state[id]!==version,
    save(id,version){
      const next={...state};
      if(version===null)delete next[id];else next[id]=version;
      try{localStorage.setItem(key,JSON.stringify(next));state=next;return true;}catch{return false;}
    }
  };
}
export function projectUpdates(data,issue){
  const events=Object.values(data.events).filter(e=>e.issue===issue.id);
  const parts=[issue.status,issue.gap,issue.affected,issue.latest,
    ...events.map(e=>JSON.stringify([e.id,e.observed,e.heading,e.body,e.source?.sha,e.pages])).sort(),
    ...data.questions.filter(q=>q.issue===issue.id).map(q=>JSON.stringify([q.id,q.title,q.answer,q.citations])).sort()];
  // A change marker for the UI only. Source identity always uses the published SHA.
  let n=2166136261;
  for(const s of parts)for(const c of s||'')n=Math.imul(n^c.charCodeAt(0),16777619);
  return String(n>>>0);
}

// These are filters on published decision codes and event kinds. Neither
// amounts nor payment status are inferred from a mention in the narrative.
export const projectFilters=new Map([
  ['budget','תקציב ומימון'],['procurement','מכרזים והתקשרויות'],['reports','דיווח וביקורת']
]);
export function projectEvidence(data){
  const subjects=new Map(data.records.map(row=>[row.id,row.decision_subject?.code||'']));
  const byIssue=new Map();
  for(const event of Object.values(data.events)){
    const code=subjects.get(event.record)||'';
    const sections=[];
    if(/(?:^|_)(?:budget|funding|accounts|tax|dividend)(?:_|$)/.test(code))sections.push('budget');
    if(['tender','award'].includes(event.kind)||/^(?:tender|procurement)_/.test(code))sections.push('procurement');
    if(event.kind==='report'||code.startsWith('audit_'))sections.push('reports');
    if(!byIssue.has(event.issue))byIssue.set(event.issue,[]);
    byIssue.get(event.issue).push({event,sections});
  }
  return byIssue;
}
