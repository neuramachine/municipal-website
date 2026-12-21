import {normalize,citySearch} from './menu-search.js?v=5';

export const reviewedLabel='שאלות עם תשובה ומקור';
// The gateway supplies coarse levels for this city's published IDs only.
// The archive and offline previews work unchanged without a reader counter.
const interest=typeof document==='undefined'?null:
  JSON.parse(document.querySelector('meta[name="reader-question-interest"]')?.content||'null');
export function questionInterest(row,city=row.city){
  if(!interest||interest.city!==city||row.detail?.awaiting_source_review)return 0;
  return interest.levels[row.kind+':'+row.id]||0;
}
export function trackQuestionChoice(link,row){
  if(!interest||row.city!==interest.city||!row.audience||row.detail?.awaiting_source_review)return;
  link.addEventListener('click',event=>{
    if(!event.isTrusted||event.button)return;
    fetch('/_account/activity',{method:'POST',headers:{'Content-Type':'application/json'},
      body:JSON.stringify({event:'question',item:row.kind+':'+row.id}),keepalive:true,
      referrerPolicy:'no-referrer'}).catch(()=>{});
  });
}

// Reorder only contiguous, equally relevant question rows, after matching
// and cutoffs. Never move an exact hit, a decision, a number or a map.
function orderQuestions(result,raw){
  const {hits}=result;
  if(!interest||result.decisionOnly||/\d/.test(raw)||hits[0]?.exact)return result;
  for(let start=0;start<hits.length;){
    const a=hits[start];
    if(!a.row.audience||a.exact){start++;continue;}
    let end=start+1;
    while(end<hits.length){
      const b=hits[end];
      if(b.exact||b.row.audience!==a.row.audience||b.similar!==a.similar||
         b.coverage!==a.coverage||b.score!==a.score)break;
      end++;
    }
    if(end>start+1)hits.splice(start,end-start,...hits.slice(start,end)
      .sort((x,y)=>questionInterest(y.row)-questionInterest(x.row)));
    start=end;
  }
  return result;
}

export function reviewedMenu(doc){
  const menu=JSON.parse(doc.querySelector('meta[name="reviewed-questions"]')?.content || 'null');
  const rows=menu?.rows.map(row=>({...row,version:menu.version})) || [];
  return city=>menu?.city===city ? rows : [];
}

// Apply the existing menu filter to each wording separately. One row per answer.
export function reviewedTitle(row,query){
  const text=normalize(query);
  if(!text)return query ? null : row.questions[0];
  const words=text.split(' '), numbers=text.match(/\d+/g)||[];
  const matches=q=>hasNumbers(q,numbers)&&words.every(w=>normalize(q).includes(w));
  return row.questions.find(q=>normalize(q)===text) || row.questions.find(matches) ||
    (matches(row.reviewedSubject||row.subject) ? row.questions[0] : null);
}

// Two perspectives for the same reader. Bookmarks retain their original keys.
export const audienceLabels={resident:'שאלות לתושב',decision:'שאלות על החלטות'};
export function questionHeader(doc,nav,resident,cityPicker) {
  const reviewed=reviewedMenu(doc);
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
  toggle.type='button'; toggle.className='r-questions'; toggle.textContent='כל השאלות';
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
      const panel = Object.values(panels).find(p=>p.menu===selected);
      panel?.prepare?.();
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

  function questionList(questions, audience, byImpact, makeLink, mapGroup) {
    const list = node('ul', 'layoutQuestionList');
    list.classList.toggle('pt-impact-order', audience === 'decision' && byImpact);
    for (const q of questions) {
      const row = node('li');
      let link;
      if(q.kind==='reviewed-question'){
        link=node('button','layoutQuestion',q.title);
        link.type='button';
        link.dataset.reviewedId=q.id;
        link.onclick=()=>{
          if(q.city!==cityPicker.value)return;
          closeMenu();
          doc.getElementById('rag-dashboard').layoutSearch.selectReviewed({id:q.id,question:link.textContent,version:q.version});
        };
      }else link=makeLink(q);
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
      if(q.mapAction){
        const map=makeLink(q.mapAction);
        map.className='rq-map-action';
        map.setAttribute('aria-label','מפה · '+q.title);
        row.append(map);
      }
      if (q.related?.length) row.append(node('small','rq-via','לפי החלטה קשורה'));
      else if(q.context)row.append(node('small','rq-via',q.context));
      if (audience === 'decision' && byImpact && year !== null) {
        const date = node('small', 'pt-item-year', year);
        if (link.title) date.title = link.title;
        row.append(date);
      }
      list.append(row);
    }
    const rows = [...list.children].map((row, i) => {
      const item=questions[i];
      const map=item.mapAction||(item.kind==='map-question'?item:null);
      return {row,item,title:normalize(item.title),year:item.relevance_year??null,
        heading:row.querySelector('.pt-question-year'),map,
        action:map&&(row.querySelector('.rq-map-action')||row.firstElementChild)};
    });
    function filter(query,subset) {
      const words = normalize(query).split(' ').filter(Boolean);
      let count = 0, previousYear;
      const numbers=query.match(/\d+/g)||[];
      const matches=text=>hasNumbers(text,numbers)&&words.every(word=>text.includes(word));
      if(mapGroup)list.classList.toggle('rq-maps-only',subset===mapGroup);
      for (const {row,item,title,year,heading,map,action} of rows) {
        const prompt=item.kind==='reviewed-question' && reviewedTitle(item,query);
        if(prompt)row.firstElementChild.textContent=prompt;
        const titleMatch=item.kind==='reviewed-question' ? Boolean(prompt) : matches(title);
        // Check each published name separately. Never join numbers from
        // two lots or pick an arbitrary site for an ambiguous search.
        const sites=words.length?map?.locations?.filter(site=>matches(site.text)):[];
        row.hidden = (subset && !subset.has(item)) || (!titleMatch&&!sites?.length);
        if (row.hidden) continue;
        if(action&&mapGroup){
          const site=sites?.length===1?sites[0].id:words.length?null:map.place;
          const params=new URLSearchParams(action.hash.slice(1));
          if(site)params.set('place',site);else params.delete('place');
          action.hash=params.toString();
          if(item.mapAction){
            const mapOnly=subset===mapGroup||!titleMatch;
            row.classList.toggle('rq-map-only',mapOnly);
            action.textContent=mapOnly?item.title:'מפה';
          }
        }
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
  function addFilter(tools, {list,filter}, count, placeholder, label, groups=[]) {
    if (count <= 10) return;
    const input = node('input','pt-subject-filter');
    input.type = 'search';
    input.placeholder = placeholder;
    input.setAttribute('aria-label', label);
    const status = node('p','pt-subject-status');
    status.setAttribute('role','status');
    status.hidden = true;
    // Keep one searchable list. A long mixed list can be narrowed to
    // questions that connect this decision with other topics.
    let selected;
    const toggles=new Map();
    if(groups.length){
      const row=node('div','rq-question-filters');
      input.placeholder='חיפוש בשאלות';
      row.append(input);
      for(const [subset,cls,text] of groups){
        const toggle=node('button',cls,text+' ('+subset.size+')');
        toggle.type='button';
        toggle.setAttribute('aria-pressed','false');
        toggle.onclick=()=>{selected=selected===subset?null:subset;applyFilter();};
        toggles.set(subset,toggle);
        row.append(toggle);
      }
      tools.append(row,status);
    }else tools.append(input,status);
    function applyFilter() {
      for(const [set,toggle] of toggles)toggle.setAttribute('aria-pressed',String(selected===set));
      const found = filter(input.value,selected);
      list.scrollTop = 0;
      status.hidden = !input.value.trim();
      status.textContent = found ? found + ' מתוך ' + (selected?.size||count) : 'לא נמצאו שאלות מתאימות';
    }
    input.addEventListener('input', applyFilter);
    return () => {
      if (!input.value && !selected) return;
      selected=null;
      input.value = '';
      applyFilter();
    };
  }

  function fillPanel(audience, questions, makeLink, labels, referenceResults) {
    const panel = panels[audience];
    const {container, menu} = panel;
    if (panel.city !== cityPicker.value) panel.subject = null;
    panel.city = cityPicker.value;
    const extra=audience==='resident'?reviewed(panel.city):[];
    if(extra.length){
      labels=new Map([['reviewed',reviewedLabel],...labels]);
      questions=[...extra.map(row=>({...row,city:panel.city,kind:'reviewed-question',subject:'reviewed',reviewedSubject:row.subject,
        title:row.questions[0],context:[row.subject,row.historical&&'מידע היסטורי',row.date||(row.historical&&'תאריך לא ידוע')].filter(Boolean).join(' · ')})),...questions];
    }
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
      const numbers=query.match(/\d+/g)||[];
      const hits=questions.filter(q=>q.kind==='reviewed-question' ? reviewedTitle(q,query) :
        hasNumbers(q.title,numbers)&&words.every(w=>normalize(q.title).includes(w)));
      const references=referenceResults?.(query);
      if(references)matches.append(references);
      if(hits.length||!references)matches.append(node('p','',hits.length ? hits.length+' שאלות' : 'לא נמצאו שאלות מתאימות'));
      if(hits.length){
        const group=questionList(hits,audience,byImpact,makeLink);
        if(extra.length)group.filter(query);
        matches.append(group.list);
      }
    };
    resetFilters.push(()=>{filterAll.value='';matches.replaceChildren();filterAll.hidden=panel.subject!==null;});
    container.replaceChildren(filterAll,matches,index, ...sections.values());
    selectSubject(panel.subject, restoreFocus && (panel.subject
      ? sections.get(panel.subject)?.querySelector('button')
      : controls.get(activeSubject)) || null);
  }
  return {
    close: closeMenu,
    recordList(container,questions,makeLink,broader) {
      const maps=new Set(questions.filter(q=>q.kind==='map-question'||q.mapAction));
      const group=questionList(questions,'resident',false,makeLink,maps);
      const label='חיפוש בשאלות על ההחלטה';
      const groups=[[broader,'rq-broader-questions','בהקשר רחב'],[maps,'rq-map-questions','מפות']]
        .filter(([set])=>set.size && set.size<questions.length);
      const reset=addFilter(container,group,questions.length,label,label,groups);
      container.append(group.list);
      return reset;
    },
    fill(rows, makeLink, labels, referenceResults) {
      // Most record visits never open these menus. Only build the links
      // for the requested audience, with the latest city and route.
      for (const [audience,panel] of Object.entries(panels)) {
        const questions = rows.filter(q => q.audience === audience);
        panel.menu.hidden = !questions.length && !(audience==='resident' && reviewed(cityPicker.value).length);
        panel.prepare = () => {
          panel.prepare = null;
          fillPanel(audience, questions, makeLink, labels, referenceResults);
        };
        if (panel.menu.open) panel.prepare();
      }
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
  const answers=(data?.questions||[]).filter(q=>q.city===city);
  const issueByQuestion=new Map(answers.map(q=>[q.id,q.issue]));
  // A map reached through an identically titled answer already has a
  // route in that answer. Never merge two unrelated titles or audiences.
  const mapIds=new Map(answers.map(q=>[q.id,(q.parts||[]).map(p=>p.map_question)
    .filter(m=>m?.id&&m.title===q.title).map(m=>m.id)]));
  function extraMaps(rows,hits){
    const direct=new Set(rows.filter(q=>q.kind==='map-question').map(q=>q.id));
    const linked=new Set(rows.filter(q=>q.kind==='question').flatMap(q=>mapIds.get(q.id)||[]));
    // A site-specific deep link is still useful beside a general answer.
    return hits.filter(({row,place})=>!direct.has(row.id)&&(place||!linked.has(row.id)));
  }
  function distinct(rows){
    const parents=new Map();
    for(const q of rows)if(q.kind==='question'&&!q.detail?.awaiting_source_review){
      for(const id of mapIds.get(q.id)||[])parents.set(id,q);
    }
    return rows.filter(q=>{
      const parent=q.kind==='map-question'&&parents.get(q.id);
      return !parent||q.title!==parent.title||q.audience!==parent.audience||
        subjects(q).join('|')!==subjects(parent).join('|');
    });
  }
  const related=q=>[...new Set((q.records||[]).flatMap(k=>byRecord.get(k)||[]))];
  function direct(q){
    const current=collection.question_subjects?.[city]?.[q.kind]?.[q.id];
    if(current?.[0]===q.title&&labels.has(current[1]))return current[1];
  }
  function subjects(q){
    const subject=direct(q);
    if(subject)return [subject];
    const ids=related(q);
    return ids.length?ids:['independent'];
  }
  const titles=new Map((data?.issues||[]).filter(i=>i.city===city).map(i=>[i.id,i.title]));
  const context=q=>titles.get(issueByQuestion.get(q.id))||(q.kind==='map-question'?'שאלה על המפה':'');
  return {labels,byRecord,related,subjects,direct,issueByQuestion,context,distinct,extraMaps};
}

// Require complete numbers even when the shared search also matches prefixes.
export function hasNumbers(text,numbers){
  if(!numbers.length)return true;
  const found=text.match(/\d+/g)||[];
  return numbers.every(n=>found.includes(n));
}

// Keep the two published relationships separate. A map can compare many
// places and cite many votes. That does not tie each vote to every place.
export function readerMaps(pack,city){
  if(!pack || pack.city!==city)return null;
  const byRecord=new Map(), byFeature=new Map(), byObject=new Map(), byId=new Map(), names=[];
  const add=(index,key,row)=>{
    if(!index.has(key))index.set(key,[]);
    index.get(key).push(row);
  };
  const places=pack.decision_places, drawings=new Map(), recordsByFeature=new Map();
  const drawing=id=>pack.local_map?.drawing_groups?.[id]||id;
  for(const [id,f] of Object.entries(pack.features||{})){
    if(f.id===id&&f.geometry?.wkts?.length)add(drawings,drawing(id),id);
  }
  // The atlas groups co-located symbols, including different schools at
  // one point. Require identical geometry and an exact or unambiguous id.
  function matchingFeature(site,geometry){
    if(!site||!geometry?.wkts?.length)return;
    const matches=(drawings.get(drawing(site))||[]).filter(key=>{
      const g=pack.features[key].geometry;
      return g.type===geometry.type&&g.crs===geometry.crs&&g.wkts.length===geometry.wkts.length&&
        g.wkts.every((wkt,i)=>wkt===geometry.wkts[i]);
    });
    if(pack.features[site])return matches.includes(site)?site:undefined;
    if(matches.length===1)return matches[0];
  }
  for(const [id,list] of Object.entries(places?.records||[])){
    for(const p of list){
      const geometry=places.objects?.[p.object]?.geometry;
      if(!p.object||p.fallback||p.orientation_only||p.context_for||!geometry?.wkts?.length)continue;
      const feature=matchingFeature(p.site_id,geometry);
      add(byObject,p.object,{id,place:p,feature});
      if(feature)add(recordsByFeature,feature,id);
    }
  }
  for(const q of pack.questions||[]){
    if(!q.id||!q.title||q.awaiting_source_review||q.outside_local_map)continue;
    const records=[...new Set((q.decisions||[]).map(d=>typeof d==='string'?d:d.id))];
    for(const choice of q.choices?.length?q.choices:[null]){
      if(choice && (!choice.area||choice.outside_local_map))continue;
      const features=[...new Set(choice?.features||q.features||[])].filter(id=>{
        const f=pack.features?.[id];
        return f?.id===id && f.geometry?.wkts?.length;
      });
      if(!features.length)continue;
      // Restrict each marker to the decisions actually listed on THIS map.
      const markers=new Map();
      for(const key of features){
        const ids=records.filter(id=>recordsByFeature.get(key)?.includes(id));
        if(ids.length)markers.set(key,ids);
      }
      const row={kind:'map-question',city,id:choice?q.id+'~'+choice.area:q.id,
        title:choice?choice.name+' · '+q.title:q.title,records,features,markers,audience:'resident',mapId:q.id,
        sourceIds:choice?.sources||q.sources||[],
        locations:features.map(id=>({id,text:normalize(pack.features[id].name_he)}))};
      byId.set(row.id,row);
      if(choice===q.choices?.[0])byId.set(q.id,row);
      names.push({title:row.title,row});
      for(const id of records)add(byRecord,id,row);
      for(const id of features)add(byFeature,id,row);
    }
  }
  for(const [id,maps] of byFeature){
    const title=pack.features[id].name_he;
    if(title)names.push({title,maps,id});
    // Prefer maps specific to this site over broad area surveys.
    maps.sort((a,b)=>a.features.length-b.features.length);
  }
  // Search individual names. A block number from one parcel cannot complete
  // a query about a different parcel on the same map.
  let find;
  function search(query){
    find??=citySearch(names);
    const numbers=query.match(/\d+/g)||[], found=new Map();
    for(const {row:entry,exact} of find(query).hits){
      if(!hasNumbers(entry.title,numbers))continue;
      for(const row of entry.maps||[entry.row]){
        if(!found.has(row.id))found.set(row.id,{row,exact,numberRank:numbers.length});
        const hit=found.get(row.id);
        if(entry.id){
          if(hit.place===undefined){hit.place=entry.id;hit.feature=entry.title;}
          else if(hit.place!==entry.id){hit.place=null;hit.feature='';}
        }
      }
    }
    return [...found.values()].map(hit=>hit.place?{...hit,row:{...hit.row,place:hit.place}}:hit);
  }
  // Object ids in the decision catalogue and feature ids in the map
  // catalogue are different namespaces. Check the actual drawing as well
  // as the site id before following a marker into a question's map.
  function forShape(shape,current,includeCurrent=false){
    const maps=new Map(), records=new Set(), features=new Set();
    if(!shape.background)for(const id of shape.site_ids||[]){
      const key=matchingFeature(id,{...shape,crs:pack.geometry_crs});
      // Successive stages can repeat the exact same marker. Only distinct
      // features on a shared drawing make the destination ambiguous.
      if(!key||features.has(key))continue;
      features.add(key);
      for(const row of byFeature.get(key)||[])if(includeCurrent||row!==current)
        maps.set(row,maps.has(row)?null:key);
      for(const record of current?.markers.get(key)||[])records.add(record);
    }
    return {maps,records,features};
  }
  return {byRecord,byFeature,byObject,byId,search,forShape};
}

// A place can name many individual decisions. Offer the overview only
// when the catalogue has one project named for that place in this city.
export function namedProject(issues,raw,events,evidence){
  const query=normalize(raw);
  if(!query)return;
  const terms=query.split(' ');
  const matches=issues.filter(issue=>{
    const title=normalize(issue.title);
    if(title===query)return true;
    return (issue.place||'').split('·').some(place=>{
      const name=normalize(place), words=name.split(' ');
      if(words.length<2||!title.startsWith(name+' ')||!hasNumbers(title,query.match(/\d+/g)||[]))return false;
      const start=terms.findIndex((token,i)=>(token===words[0]||token.replace(/^[ובכלמ]/,'')===words[0])&&
        words.every((word,j)=>!j||terms[i+j]===word));
      if(start<0)return false;
      // A different, specific question about the same place should keep
      // its own results. Compare the words outside the name to the overview.
      const topic=terms.filter((word,i)=>word.length>=4&&(i<start||i>=start+words.length));
      if(!topic.length)return true;
      const latest=events[issue.latest];
      const update=laterDocument(evidence.get(issue.id)||[],latest)||latest;
      const tokens=normalize([title,issue.status,update?.heading,update?.body].join(' ')).split(' ');
      const forms=word=>[word,word.replace(/^[הבכלמוש]/,'')];
      const summary=new Set(tokens.flatMap(forms));
      return topic.some(word=>forms(word).some(form=>summary.has(form)));
    });
  });
  if(matches.length)return matches.length===1?matches[0]:undefined;
  // A named institution may appear at the start of its overview, while
  // the place field includes a longer formal name. Keep ambiguous matches
  // and numbered parcels in their existing search paths.
  if(terms.length<2||readerQuestion(raw)||/\d/.test(query))return;
  const starts=issues.filter(i=>normalize(i.title).startsWith(query+' '));
  if(starts.length===1)return starts[0];
}

export function readerQuestion(raw){
  return /[?？]|^(?:האם|מתי|מה|איך|כמה|איפה|למה|מדוע|היכן|מי|כיצד|איזה|אילו|באיזה|באיזו)\s/u.test(raw)||
    /^(?:who|what|when|where|why|how|which|does|is|are)\b/i.test(raw);
}

// Preserve exact matches, dates and house numbers. For longer questions,
// rank non-exact suggestions by rare words shared with reviewed titles.
// Loose matches are navigation suggestions only, never an answer.
export function readerSearch(rows){
  const exactSearch=citySearch(rows);
  const common=new Set(normalize('מה מי האם של את יש על או עם אני איך כמה אילו איזה איפה אפשר לי שלי את זה וגם כבר מתי למה').split(' '));
  const words=s=>new Set(normalize(s).split(' ').filter(w=>(w.length>=2||/^\d$/.test(w))&&!common.has(w)));
  const same=(w,t)=>w===t||[w,t].some((v,i)=>v.length>3&&/^[ובכלמהש]/.test(v)&&v.slice(1)===(i?w:t));
  const docs=rows.filter(r=>r.kind==='record'||r.audience).map(row=>({row,tokens:words(row.title)}));
  const freq=new Map();
  for(const {tokens} of docs) for(const t of tokens)freq.set(t,(freq.get(t)||0)+1);
  return raw=>{
    const result=exactSearch(raw);
    const query=[...words(raw)];
    const numbers=raw.match(/\d+/g)||[];
    if(numbers.length)result.hits=result.hits.filter(({row,exact})=>exact||hasNumbers(
      [row.title,...(row.aliases||[]),row.terms,row.summary].join(' '),numbers));
    const natural=readerQuestion(raw);
    if(result.decisionOnly||result.hits[0]?.exact||query.length<2)return orderQuestions(result,raw);
    if(!natural&&(numbers.length||result.hits.length))return orderQuestions(result,raw);
    const titleMatches=tokens=>query.filter(q=>[...tokens].some(t=>same(t,q)));
    const ranked=[];
    const seen=new Set(result.hits.map(h=>h.row));
    for(const {row,tokens} of docs){
      if(seen.has(row)||row.detail?.awaiting_source_review||!hasNumbers(row.title,numbers))continue;
      const matched=titleMatches(tokens);
      if(matched.length<Math.max(2,Math.ceil(query.length*.55))||!matched.some(t=>/\p{L}/u.test(t)))continue;
      const score=matched.reduce((n,t)=>n+Math.log((docs.length+1)/(1+(freq.get(t)||0))),0);
      ranked.push({row,score,similar:true});
    }
    ranked.sort((a,b)=>b.score-a.score||a.row.rank-b.row.rank);
    const all=[...result.hits,...ranked.slice(0,8)];
    if(natural){
      // A title about the question is more useful than an incidental match
      // deep in another answer. Keep the reviewed order for equal coverage.
      for(const hit of all)hit.coverage=titleMatches(words(hit.row.title)).length;
      all.sort((a,b)=>Number(!!b.row.audience)-Number(!!a.row.audience)||
        b.coverage-a.coverage||(a.row.audience&&b.row.audience?a.row.rank-b.row.rank:0));
    }
    return orderQuestions({...result,hits:all},raw);
  };
}

// Project and topic controls on the homepage follow the whole group.
export function followLabel(active,area=false){
  return active?'במעקב ✓':area?'+ מעקב אחר האזור':'+ מעקב אחר הנושא';
}
export function followNotice(active,area=false){
  const name=area?'האזור':'הנושא';
  return active?name+' נשמר בדפדפן הזה. עדכונים יופיעו בדף הבית תחת ״המעקב שלי״.':name+' הוסר מהמעקב.';
}

export function decisionZones(geo){
  const options=new Map();
  for(const [id,places] of Object.entries(geo?.decision_places?.records||{})){
    for(const place of places){
      if(!place.object||place.fallback||place.context_for||!['street','neighborhood','district','zone'].includes(place.kind))continue;
      // Use the atlas's explicit shared drawing id. Similar names alone
      // cannot establish that two map features represent the same place.
      const key=geo.local_map?.drawing_groups?.[place.site_id]||place.site_id||place.object;
      const type=geo.decision_places.objects?.[place.object]?.geometry?.type;
      if(!options.has(key))options.set(key,{label:place.name,type,records:new Map()});
      const zone=options.get(key);
      if(place.name.length<zone.label.length)zone.label=place.name;
      zone.records.set(id,place);
    }
  }
  return options;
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
// Preserve what the date refers to. In particular a registry check does
// not establish when the work happened.
const documentDates=new Map(Object.entries({
  document_date:'תאריך המסמך', publication_date:'מועד הפרסום', permit_date:'תאריך ההיתר',
  report_signed:'חתימת הדוח', reporting_date:'מועד הדיווח', recorded_event:'אירוע מתועד',
  registry_event:'אירוע במרשם', registry_event_date:'אירוע במרשם', decision_date:'מועד ההחלטה',
  signature_date:'מועד החתימה', approval_date:'מועד האישור'
}));
export function dateLabel(role){
  if(role==='retrieval_only')return 'מועד בדיקת המקור';
  if(role==='resource_modified')return 'עדכון הקובץ';
  if(role==='reporting_period_end')return 'סוף תקופת הדיווח';
  return documentDates.get(role)||(/[א-ת]/.test(role)?role:'');
}

// Only compare dated, published evidence. A file check, resource edit or
// undated entry cannot establish new progress on the project.
export function laterDocument(docs,featured){
  const fullDate=/^\d{4}-\d{2}-\d{2}$/;
  if(!fullDate.test(featured?.observed))return;
  let newer;
  for(const {event} of docs){
    if(event.record||!['document','report'].includes(event.kind)||!event.source?.sha||
      !fullDate.test(event.observed)||event.observed<=(newer||featured).observed)continue;
    if(!documentDates.has(event.date_role))continue;
    newer=event;
  }
  return newer;
}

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

// This is a browsing order, not a claim about real-world impact. Only use
// published event roles. A retrieval or a file edit is not a project step.
function isDatedStep(event,latest){
  if(!/^\d{4}-\d{2}-\d{2}$/.test(event.observed)||!event.heading)return false;
  if(['retrieval_only','retrieval_date','resource_modified','resource_updated'].includes(event.date_role))return false;
  if(event.record&&['vote','deferred','procedure'].includes(event.kind))return true;
  if(!event.source?.sha)return false;
  // Older editions supply a display label instead of a date code for
  // reports and the selected source. Preserve that exact label on the card.
  return documentDates.has(event.date_role) || (/[א-ת]/.test(event.date_role) &&
    (event.kind==='report'||(event===latest&&['document','tender','award'].includes(event.kind))));
}
export function projectMilestone(docs,latest){
  let newest;
  for(const {event} of docs){
    if(!isDatedStep(event,latest))continue;
    if(!newest || event.observed>newest.observed)newest=event;
  }
  return newest;
}

// Use existing project decisions and the breadth of linked resident
// questions. Don't count source files, expenses or page views as impact.
export function featuredProjects(issues,records,questions,index,evidence,events){
  const subject=new Map(records.map(r=>[r.id,r.decision_subject?.code]));
  const byIssue=new Map();
  for(const q of questions){
    if(q.audience!=='resident'||q.kind!=='question'||q.detail?.cross_topic_story)continue;
    const issue=index.issueByQuestion.get(q.id);
    if(!issue)continue;
    if(!byIssue.has(issue))byIssue.set(issue,[]);
    byIssue.get(issue).push(q);
  }
  const candidates=[];
  for(const issue of issues){
    const docs=evidence.get(issue.id)||[], residents=byIssue.get(issue.id)||[];
    const codes=docs.map(({event})=>subject.get(event.record)).filter(Boolean);
    // Use the published decision taxonomy. Individual permits and
    // appointments remain accessible in search and the complete catalogue.
    const investment=codes.some(code=>/^(capital_budget(?:_|$)|project_authorization$|planning_budget$)/.test(code));
    const plan=codes.some(code=>/^plan_(deposit|publication|recommendation)$/.test(code));
    if(!(investment||plan)||!residents.length||!issue.status)continue;
    const milestone=projectMilestone(docs,events[issue.latest]);
    if(!milestone)continue;
    const related=new Map(), topics=new Map();
    for(const q of residents){
      for(const id of new Set(q.records||[]))if(subject.has(id))related.set(id,(related.get(id)||0)+1);
      const topic=index.direct(q);
      if(topic)topics.set(topic,(topics.get(topic)||0)+1);
    }
    const topic=[...topics].sort((a,b)=>b[1]-a[1])[0]?.[0];
    const sourceTypes=new Set(docs.filter(({event})=>isDatedStep(event,events[issue.latest])).map(({event})=>event.kind));
    const breadth=Math.min(6,related.size);
    candidates.push({issue,topic,related,milestone,breadth,investment,continuity:sourceTypes.size>1});
  }
  // Prioritise multi-decision coverage, public investment, evidence of
  // different stages, and recent developments. Rotate topics before repeats.
  const year=Math.max(...candidates.map(c=>Number(c.milestone.observed.slice(0,4))));
  for(const c of candidates){
    const age=year-Number(c.milestone.observed.slice(0,4));
    c.score=c.breadth+Number(c.investment)+Number(c.continuity)+Math.max(0,2-age);
  }
  candidates.sort((a,b)=>b.score-a.score||b.milestone.observed.localeCompare(a.milestone.observed));
  const seen=new Set(),primary=[],rest=[];
  for(const c of candidates){
    if(c.topic&&!seen.has(c.topic)){primary.push(c);seen.add(c.topic);}
    else rest.push(c);
  }
  return [...primary,...rest].slice(0,6);
}

// Keep shared Reader evidence in the same module as the catalogue helpers.
// Running preview gateways admit only the asset paths known at startup.
// Bind editorial annotations to the exact published raster, never to wording
// in a generated summary. Pixel bands and readings: verification/reader-trust.
const reviewed = new Map([
  ['2edf7040aad8fbe457baaec9a77859dfa91c0140de84c5eb93c03f0d311ade2e', {
    request:[724,796,'תוספת אגף משתי קומות'], decision:[1015,1085,'לאשר את הבקשה'],
    conditions:[1085,1247,'אישור מורשה נגישות']
  }],
  ['2125f760875262b0043e61b655136f96382649dd924d8f5cab19a8e0c49ba479', {
    request:[772,839,'ותוספת ממ״מ למבנה הקיים'], decision:[1018,1085,'לאשר את הבקשה כפוף לדרישות הועדה'],
    conditions:[1085,1269,'קבלת אישור פיקוד העורף']
  }],
  ['7cae71a54634bec4f950b19937c84e79a980e17e94b9941083a3b022eeb35b64', {
    request:[747,817,'כיתות חוגים'], decision:[996,1063,'לאשר את הבקשה'],
    conditions:[1063,1288,'קבלת אישור משרד הבריאות']
  }]
]);
const labels={request:'תיאור הבקשה', decision:'ההחלטה', conditions:'תנאי ההיתר'};

// Use the same source and status checks on the feed and the full card.
export function decisionIndex(collection, eventFor=()=>null, verifiedCopy=()=>null, changes) {
  const views=collection.item_source_passages?.views||{};
  const evidence=new Map((collection.evidence||[]).map(row=>[row.id,row]));
  const byRecord=new Map();
  const owners=new Map();
  for(const view of Object.values(views)){
    if(view.kind!=='record')continue;
    for(const p of view.passages||[]){
      if(!reviewed.has(p.image_sha256))continue;
      const owner=owners.get(p.image_sha256);
      owners.set(p.image_sha256,owner===undefined||owner===view.episode_id?view.episode_id:null);
    }
  }
  for(const row of collection.episodes){
    const view=views['record:'+row.id];
    const step=changes?.get(row.id)?.step;
    const event=eventFor(row.id);
    const links=[];
    for(const p of view?.passages||[]){
      const source=evidence.get(p.evidence_id);
      if(step?.onlyPage && p.page!==step.page)continue;
      if(!source||source.document_id!==row.document_id||!row.evidence_ids?.includes(p.evidence_id)||
        !p.image_height||!p.image_width)continue;
      const same=event?.source?.sha&&event.source.sha===source.document_sha256;
      const title=same?event.source_title:row.subject;
      const date=same?event.display_date:row.date;
      const href=verifiedCopy(source.document_sha256,p.page);
      const info={p,href,title:[title,date,'עמוד '+p.page].filter(Boolean).join(' · ')};
      const sections=owners.get(p.image_sha256)===row.id && p.image_height===1390 && p.image_width===983 &&
        reviewed.get(p.image_sha256);
      if(sections){
        for(const [key,[top,bottom,quote]] of Object.entries(sections)){
          links.push({...info,key,label:labels[key],quote,regions:[[0,top/1390,1,bottom/1390]]});
        }
      }else{
        const regions=(p.regions||[]).filter(([x,y,r,b])=>x>=0&&y>=0&&r<=1&&b<=1&&x<r&&y<b&&(x||y||r<1||b<1));
        links.push({...info,label:(regions.length?'קטע במקור':'מקור')+' · עמ׳ '+p.page,
          regions,quote:p.quote_he||((p.page===source.primary_page&&view.coverage==='supported')?view.text_he:'')});
      }
    }
    // A documented qualification changes the display, never the stored action.
    const approved=row.decision_type?.code==='approved';
    const status=approved&&links.some(l=>l.key==='conditions')?'אישור בתנאים':
      approved&&row.decision_subject?.code==='building_permit_request'?'אישור בקשה':'';
    byRecord.set(row.id,{status:step?.status||status,links,page:step?.page,
      permit:!step?.warning&&approved&&row.decision_subject?.code==='building_permit_request'});
  }

  return byRecord;
}

export function decisionSources(doc, collection, eventFor, verifiedCopy, changes) {
  const root=doc.getElementById('rag-dashboard');
  const preview=doc.getElementById('source-snapshot-dialog');
  const byRecord=decisionIndex(collection,eventFor,verifiedCopy,changes);
  function open(trigger,link){
    const {p,href,title,quote,regions}=link;
    root.showSourceSnapshot(trigger,{label:title,sourceHref:href,width:p.image_width,height:p.image_height,
      imageHref:'/municipalities/api/ui/rag-dashboard/narratives/source/'+encodeURIComponent(p.evidence_id)+'?page='+p.page});
    const body=preview.querySelector('.layoutSourcePreviewBody');
    const image=body.querySelector('img');
    const page=doc.createElement('div');
    page.className='r-document-page';
    image.replaceWith(page);
    page.append(image);
    if(quote){
      const note=doc.createElement('p');
      note.className='r-excerpt';
      note.textContent=(link.key?link.label:'מתוך המקור')+' · '+quote;
      body.before(note);
      preview.addEventListener('close',()=>note.remove(),{once:true});
    }
    function show(){
      if(!image.isConnected||!preview.open||!regions.length)return;
      for(const [x,y,r,b] of regions){
        const mark=doc.createElement('span');
        Object.assign(mark.style,{left:x*100+'%',top:y*100+'%',width:(r-x)*100+'%',height:(b-y)*100+'%'});
        page.append(mark);
      }
      const first=page.querySelector('span');
      body.scrollTop=page.getBoundingClientRect().top-body.getBoundingClientRect().top+
        regions[0][1]*page.clientHeight-Math.max(12,(body.clientHeight-first.clientHeight)/2);
    }
    image.addEventListener('load',()=>doc.defaultView.requestAnimationFrame(show),{once:true});
  }
  // The same passage should open from a card and from its page thumbnail.
  doc.addEventListener('click',e=>{
    const button=e.target.closest('.layoutInlinePassage .layoutSnapshotZoom');
    if(!button)return;
    const section=button.closest('.layoutInlinePassage');
    const id=doc.getElementById('narrative-timeline-detail').dataset.episodeId;
    const links=byRecord.get(id)?.links.filter(l=>l.p.evidence_id===section.dataset.evidenceId&&
      l.p.page===Number(section.dataset.page))||[];
    if(!links.length)return;
    e.preventDefault();e.stopPropagation();
    const link=links.find(l=>l.key==='decision')||links[0];
    const rect=button.querySelector('svg rect');
    if(rect){
      const top=Number(rect.getAttribute('y'))/link.p.image_height;
      open(button,{...link,regions:[...link.regions].sort((a,b)=>Math.abs(a[1]-top)-Math.abs(b[1]-top))});
    }else open(button,link);
  },true);
  function attach(summary,id){
    const entry=byRecord.get(id);
    if(!entry)return;
    const bar=doc.createElement('div');
    bar.className='r-passage-links';
    if(entry.permit){
      const note=doc.createElement('small');
      note.textContent='אישור הבקשה לבדו אינו מעיד שהונפק היתר או שהעבודות בוצעו.';
      summary.append(note);
    }
    const specific=entry.links.filter(l=>l.key);
    const visible=specific.length?specific:[entry.links.find(l=>l.p.page===entry.page)||
      entry.links.find(l=>l.regions.length)||entry.links[0]].filter(Boolean);
    for(const link of visible){
      const button=doc.createElement('button');
      button.type='button';
      button.textContent=link.label;
      button.title=link.title;
      button.setAttribute('aria-haspopup','dialog');
      button.onclick=()=>open(button,link);
      bar.append(button);
    }
    if(bar.childElementCount)summary.append(bar);
  }
  function badge(id){
    return byRecord.get(id)?.status;
  }
  return {attach,badge};
}

// Older multi-city presentations omit is_protocol_decision. Require both
// a visible local episode and its published decision in the same city.
export function reviewedDecisions(collection,city,timeline){
  const issues=new Set(timeline?.issues.filter(i=>i.city===city).map(i=>i.id));
  const published=new Set(timeline?.records.filter(r=>r.original_live&&r.is_decision&&issues.has(r.issue)).map(r=>r.id));
  return collection.episodes.filter(r=>r.municipality_id===city&&(r.is_protocol_decision??published.has(r.id)));
}

// The archive total, indexed excerpts and published decisions refer to
// different things. Report only the counts available for the chosen city.
export function coverageDetails(doc, getCollection, getCity, getTimeline){
  const info=doc.createElement('details');
  info.className='r-coverage';
  const title=doc.createElement('summary');
  title.textContent='מיזם עצמאי · מקורות ועדכונים';
  const content=doc.createElement('section');
  info.append(title,content);
  let version=0;
  info.ontoggle=async()=>{
    if(!info.open)return;
    const collection=getCollection(),city=getCity(),ticket=++version;
    content.replaceChildren();
    if(!collection||!city)return;
    const timeline=await getTimeline();
    if(!info.open||ticket!==version||city!==getCity()||!info.isConnected)return;
    const rows=reviewedDecisions(collection,city,timeline);
    const files=new Set(rows.map(r=>r.document_id).filter(Boolean));
    const dates=rows.map(r=>r.date).filter(d=>/^\d{4}(-\d\d-\d\d)?$/.test(d)).sort();
    const date=d=>d.split('-').reverse().join('.');
    const line=text=>{
      const p=doc.createElement('p');
      p.textContent=text;content.append(p);return p;
    };
    line('הרשות שלי הוא מיזם עצמאי להנגשת מידע ציבורי ואינו מייצג רשות מקומית.');
    line('במאגר ההחלטות שנבדקו יש '+rows.length.toLocaleString('he-IL')+' החלטות מתוך '+files.size.toLocaleString('he-IL')+' מסמכי מקור.');
    if(dates.length)line('תאריכי ההחלטות המתועדות נעים בין '+date(dates[0])+' ל־'+date(dates.at(-1))+'. ייתכנו פערים בתקופה זו.');
    const archive=line('ספירת המסמכים בארכיון כוללת גם מסמכים שאין להם טקסט מלא לחיפוש או סיכום החלטה.');
    line('בדף הבית מופיעות החלטות נבחרות מהמאגר. ייתכן שהרשות פרסמה החלטות נוספות. מועד החלטה ומועד בדיקת המקור מוצגים בנפרד כשיש תיעוד.');
    // The development database can contain additional local files. Keep
    // them separate from the verified edition and its published counts.
    if(document.querySelector('meta[name="reader-archive"]')){
      const link=doc.createElement('a');
      link.href='http://127.0.0.1:31981/progress-timeline/?'+new URLSearchParams({municipality:city,view:'records',documents:'live'});
      link.target='_top';
      link.textContent='לעיון בארכיון המסמכים המקומי המעודכן';
      line('').append(link);
    }
    const checks=line('');
    const correction=doc.createElement('a');
    correction.href='mailto:municipalityguide@gmail.com';
    correction.textContent='דיווח על טעות';
    line('לתיקון, צרפו קישור לפריט ואת מספר העמוד במקור. ').append(correction);
    const params=new URLSearchParams({research:'1',municipality:city});
    const current=()=>ticket===version&&city===getCity()&&info.isConnected;
    doc.defaultView.fetch('/context-api/municipality-document-counts?'+params)
      .then(r=>r.ok?r.json():null).then(data=>{
        if(!current()||!Number.isSafeInteger(data?.total))return;
        archive.prepend('בארכיון רשומים '+data.total.toLocaleString('he-IL')+' מסמכים. ');
        if(Number.isSafeInteger(data.web_pages)&&data.web_pages>0)
          archive.append(' החיפוש כולל גם '+data.web_pages.toLocaleString('he-IL')+' דפי אינטרנט נוספים.');
      }).catch(()=>{});
    if(!current()||!timeline)return;
    const ids=new Set(timeline.issues.filter(i=>i.city===city).map(i=>i.id));
    const publishers=new Map();
    for(const w of timeline.web||[]){
      if(!ids.has(w.issue)||!w.publisher_he)continue;
      if(!publishers.has(w.publisher_he))publishers.set(w.publisher_he,new Set());
      if(w.checked_he)publishers.get(w.publisher_he).add(w.checked_he);
    }
    if(publishers.size){
      const list=doc.createElement('ul');
      const more=doc.createElement('details');
      const summary=doc.createElement('summary');
      summary.textContent='מפרסמים ומועדי בדיקת מקורות מקוונים ('+publishers.size+')';
      more.append(summary,list);
      for(const [publisher,checked] of publishers){
        const li=doc.createElement('li');
        li.textContent=[publisher,...checked].join(' · ');list.append(li);
      }
      checks.replaceWith(more);
    }else checks.textContent='מועדי בדיקת מקורות מקוונים אינם זמינים כאן.';
  };
  return info;
}
