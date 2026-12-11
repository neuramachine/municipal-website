/* Present reviewed facts and connection judgments. This UI neither invents
   relations from the topic tree nor joins context edges into a project chain. */
(() => {
  'use strict';
  const $ = id => document.getElementById(id);
  const el = (tag, text, cls) => {const n=document.createElement(tag);if(text!=null)n.textContent=text;if(cls)n.className=cls;return n;};
  const button = (text, action, cls='nTextButton') => {const n=el('button',text,cls);n.type='button';n.addEventListener('click',action);return n;};
  const data=JSON.parse($('decision-collection').textContent);
  if(!data?.hebrew_presentation){
    $('narrative-intro').append(el('h1','האוסף אינו זמין כרגע'),el('p','לא ניתן לפתוח את האוסף שנבדק מול המקורות. אפשר לטעון את העמוד מחדש.'));
    $('rag-dashboard').dataset.loaded='unavailable';return;
  }
  // The Hebrew sidecar is source-reviewed and hash-bound on the server. This
  // changes display copy only; IDs, memberships, dates and source links survive.
  const he=data.hebrew_presentation;
  data.municipalities=data.municipalities.filter(m=>data.episodes.some(e=>e.municipality_id===m.id));
  for(const m of data.municipalities)m.name=he.municipalities[m.id];
  for(const e of data.episodes){Object.assign(e,he.records[e.id]);e.municipality=he.municipalities[e.municipality_id];e.procedural_label=he.statuses[e.procedural_status];}
  for(const n of data.topic_graph.nodes)n.label=n.label_he;
  for(const c of data.claims)c.qualifications=c.qualifications.map(q=>he.qualifiers[q]);
  for(const u of data.uncertainties){for(const k of ['description','reason','detail','uncertainty'])if(u[k])u[k]=he.qualifiers[u[k]];}
  for(const story of data.topic_graph.scenarios){Object.assign(story,he.stories[story.id]);for(const event of story.events)if(he.prior_events[event.id])Object.assign(event,he.prior_events[event.id]);}
  for(const group of data.decision_connections?.groups||[])Object.assign(group,he.groups[group.id]);
  for(const link of data.decision_connections?.connections||[])for(const r of link.relations)Object.assign(r,he.relations[JSON.stringify([r.reason,r.limits])]);
  for(const profile of data.cross_document_entities?.profiles||[]){
    Object.assign(profile,he.profiles[profile.id]);profile.label=profile.label||profile.label_he;
    for(const o of profile.occurrences){const e=data.episodes.find(e=>e.id===o.episode_id);o.role=he.roles[o.role];o.description=he.occurrence_copy[profile.id+'|'+e.initial_record_id]||e.summary;}
  }
  // A later source adjudication may narrowly correct displayed wording. Keep
  // the old reviewed export intact and apply only the bound correction sidecar.
  for(const [key,correction]of Object.entries(data.item_source_passages?.presentation_corrections||{})){
    const split=key.indexOf(':'),kind=key.slice(0,split),id=key.slice(split+1);
    if(kind==='record')data.episodes.find(e=>e.id===id).summary=correction.final_text_he;
    else if(kind==='event')for(const story of data.topic_graph.scenarios){const event=story.events.find(e=>e.id===id);if(event)event.text=correction.final_text_he;}
    else if(kind==='story'){const story=data.topic_graph.scenarios.find(s=>s.id===id);story.description=correction.final_text_he;if(correction.source_limitation_he)story.limitation+=' '+correction.source_limitation_he;}
  }
  const narrow=matchMedia('(max-width:1250px)');
  const panelState={reading:true,discovery:!narrow.matches||matchMedia('(max-width:900px)').matches};
  function setPanel(name,open){
    panelState[name]=open;
    $('rag-dashboard').classList.toggle(name==='reading'?'isReadingCollapsed':'isDiscoveryCollapsed',!open);
    const b=$('narrative-toggle-'+name),label=name==='reading'?'הסיפור':'לוח העיון';
    b.setAttribute('aria-expanded',String(open));b.setAttribute('aria-label',(open?'הסתרת ':'פתיחת ')+label);b.title=(open?'הסתרת ':'פתיחת ')+label;
  }
  for(const name of ['reading','discovery']){$('narrative-toggle-'+name).addEventListener('click',()=>setPanel(name,!panelState[name]));setPanel(name,panelState[name]);}
  const index=rows=>new Map(rows.map(r=>[r.id,r]));
  const graph=data.topic_graph, episodes=index(data.episodes), claims=index(data.claims), evidence=index(data.evidence), municipalities=index(data.municipalities), nodes=index(graph.nodes);
  const sourceOrder=new Map(data.episodes.map((e,i)=>[e.id,i]));
  const connections=[...(data.decision_connections?.connections||[]),...(data.additional_connections?.connections||[])], groups=data.decision_connections?.groups||[];
  const profiles=data.cross_document_entities?.profiles||[], profileIndex=index(profiles);
  const profileKinds={person:"אנשים",place:"מקומות",organization:"ארגונים",funding_body:"גופים מממנים",project:"פרויקטים",programme:"תכניות",theme:"תחומי עניין"};
  const connectionIndex=index(connections), groupIndex=index(groups), storyIndex=index(graph.scenarios);
  const assignments=new Map(graph.assignments.map(a=>[a.episode_id,a]));
  const normalize=s=>String(s||'').normalize('NFKC').toLocaleLowerCase().replace(/[\"'׳״“”‘’]/g,'').replace(/(\d),(?=\d)/g,'$1');
  const formatDate=date=>date?new Date(`${date}T12:00:00Z`).toLocaleDateString('he-IL',{day:'numeric',month:'short',year:'numeric',timeZone:'UTC'}):"התאריך לא צוין";
  const bodyText=(text,e)=>{const prefix=`${e.municipality}, ${e.date} — ${e.subject}: `;return text.startsWith(prefix)?text.slice(prefix.length):text;};
  const relationNames={same_body:"אותו גוף",same_facility:"אותו מקום או מתקן",same_budget:"אותו תקציב",same_application:"אותה בקשה",explicit_follow_up:"המשך טיפול",conditions_for:"החלטה ודרישות",agenda_to_decision:"סדר יום והחלטה",budget_update_to_closure:"הגדלת תקציב וסגירתו",responsibility_assignment:"תפקידים וסמכויות",related_service:"שירות עירוני קשור",parallel_service:"שירות עירוני קשור",service_governance:"שירות ואחריות",same_body_series:"רישומי אותו גוף",shared_funder:"גוף מממן משותף",same_named_program:"אותה תכנית נקובה",same_officeholder:"תפקידיו הרשמיים של אותו אדם",same_governance_change:"שינויים בהנהגת הרשות",same_decision_bundle:"אישור משותף",same_agenda_addition_bundle:"נוספו יחד לסדר היום",same_committee_record:"חלקים ברישום ועדה"};
  const levelNames={identity:"זהות מבוססת במקורות",dependency:"החלטות ושלבי המשך",context:"החלטות קשורות",bundle:"אישור משותף"};
  const levelOrder={dependency:0,identity:1,context:2,bundle:3};
  relationNames.same_meaningful_participant='השתתפות אותו דובר';
  const relationName=r=>relationNames[r]||'קשר שנבדק במקורות';
  const primary=link=>[...link.relations].sort((a,b)=>levelOrder[a.level]-levelOrder[b.level])[0];
  const children=new Map();for(const n of nodes.values()){const parent=n.parent_id||'';if(!children.has(parent))children.set(parent,[]);children.get(parent).push(n);}
  const ancestry=id=>{const out=[];let n=nodes.get(id);while(n){out.unshift(n);n=nodes.get(n.parent_id);}return out;};
  const descendants=id=>{const out=new Set([id]);for(const n of children.get(id)||[])for(const k of descendants(n.id))out.add(k);return out;};
  const topicCache=new Map();
  function topicEpisodes(id){if(topicCache.has(id))return topicCache.get(id);const sub=descendants(id);const ids=new Set(graph.assignments.filter(a=>id==='__unresolved__'?!a.topic_ids.length:a.topic_ids.some(t=>sub.has(t))).map(a=>a.episode_id));topicCache.set(id,ids);return ids;}
  const projection=new Map(data.episodes.map(e=>[e.id,normalize([e.subject,e.summary,e.date,e.procedural_label,...e.claim_ids.map(id=>claims.get(id).statement),...e.evidence_ids.map(id=>evidence.get(id).hebrew_text),...(assignments.get(e.id)?.topic_ids||[]).flatMap(id=>ancestry(id).flatMap(n=>[n.label,n.label_he,...n.aliases]))].join(' '))]));
  // Index separately reviewed names and roles without inferring new entities from text.
  for(const profile of profiles)for(const occurrence of profile.occurrences){const id=occurrence.episode_id;projection.set(id,projection.get(id)+' '+normalize([profile.label,profile.label_he,...(profile.aliases||[]),occurrence.role,occurrence.description].join(' ')));}
  const params=new URLSearchParams(location.search);
  const validDate=s=>/^\d{4}-\d{2}-\d{2}$/.test(s||'')?s:'';
  const itemFor=(kind,id)=>({history:storyIndex,group:groupIndex,connection:connectionIndex,record:episodes,profile:profileIndex}[kind]?.get(id));
  const itemIds=(kind,item)=>kind==='history'?[...new Set(item.events.map(e=>e.source_episode_id))]:kind==='record'?[item.id]:item.episode_ids;
  function stateFromRoute(query) {
    const selected = ['history','group','connection','record','profile']
      .map(kind => ({kind,id:query.get(kind)})).find(item => item.id) || {kind:'',id:''};
    const city = query.get('municipality'), topic = query.get('topic'), view = query.get('view');
    const selectedView = {profile:'profiles', record:'records', group:'connections', connection:'connections'};
    return {
      city: municipalities.has(city) ? city : itemFor(selected.kind,selected.id)?.municipality_id || '',
      topic: nodes.has(topic) || topic === '__unresolved__' ? topic : '',
      q: query.get('q') || '',
      view: selectedView[selected.kind] || (query.get('mode') === 'chronicle' ? 'records' :
        ['stories','connections','records','profiles'].includes(view) ? view : 'stories'),
      selected,
      profileKind: profileKinds[query.get('kind')] ? query.get('kind') : '',
      from: validDate(query.get('from')),
      to: validDate(query.get('to')),
      scope: query.get('scope') || '',
      focus: query.get('event') || '',
      limit: 18
    };
  }
  const state = stateFromRoute(params);
  const routePrefix=location.pathname.replace(/\/(?:ui\/)?ask\/?$/,'');
  const sourceUrl=(id,page)=>`${routePrefix}/api/ui/rag-dashboard/narratives/source/${encodeURIComponent(id)}${page==null?'':`?page=${page}`}`;
  const inCity=e=>e&&e.municipality_id===state.city;
  const cityRows=()=>data.episodes.filter(inCity);
  const inDates=e=>(!state.from||e.date>=state.from)&&(!state.to||e.date<=state.to);
  function matchingEpisodes(){if(!state.city)return [];const allowed=state.topic?topicEpisodes(state.topic):null,words=normalize(state.q).split(/\s+/).filter(Boolean);return cityRows().filter(e=>inDates(e)&&(!allowed||allowed.has(e.id))&&words.every(t=>projection.get(e.id).includes(t))).sort((a,b)=>a.date.localeCompare(b.date)||a.id.localeCompare(b.id));}
  function saveState(){
    const url=new URL(location.href);
    for(const k of ['municipality','topic','q','history','group','connection','record','profile','kind','mode','view','from','to','timeline','connectionKind','scope','event'])url.searchParams.delete(k);
    const fields={municipality:state.city,topic:state.topic,q:state.q,view:state.view,kind:state.view==='profiles'?state.profileKind:'',from:state.from,to:state.to,scope:state.scope,event:state.focus};
    if(state.selected.id)fields[state.selected.kind]=state.selected.id;
    for(const [k,v]of Object.entries(fields))if(v)url.searchParams.set(k,v);
    history.replaceState(null,'',url);
  }
  function focusAnswer(){setPanel('reading',true);const n=$('narrative-reading');n.focus({preventScroll:true});if(matchMedia('(max-width:900px)').matches)n.scrollIntoView({block:'start'});else n.scrollTop=0;}
  function choose(kind,id){const item=itemFor(kind,id);if(!item||item.municipality_id!==state.city)return;state.selected={kind,id};state.scope='';state.focus='';state.view=kind==='history'?'stories':kind==='record'?'records':kind==='profile'?'profiles':'connections';if(kind==='profile')state.profileKind='';render();focusAnswer();if(state.q){$('narrative-account').scrollIntoView({block:'nearest'});}}
  function selectCity(id){state.city=id;state.profileKind='';state.topic='';state.from='';state.to='';state.selected={kind:'',id:''};state.scope='';state.focus='';state.limit=18;state.view=state.q?'records':'stories';$('narrative-topic-search').value='';$('narrative-municipality').value=id;render();focusAnswer();}
  function selectTopic(id){if(!state.city)return;const n=nodes.get(id);if(n?.municipality_id&&n.municipality_id!==state.city)return;state.topic=id;$('narrative-topics-panel').open=true;state.selected={kind:'',id:''};state.scope='';state.focus='';state.q='';state.limit=18;$('ask-question').value='';render();focusAnswer();}
  function topicChip(id){const n=nodes.get(id);return button(n.label,()=>selectTopic(id),'nTopicChip'+(state.topic===id?' active':''));}
  function renderTree(){
    const root=$('narrative-tree');root.replaceChildren();const query=normalize($('narrative-topic-search').value),rows=cityRows().filter(inDates);
    const counts=new Map(graph.nodes.map(n=>[n.id,rows.filter(e=>topicEpisodes(n.id).has(e.id)).length]));
    const visible=new Set();for(const n of nodes.values())if(counts.get(n.id)&&(!query||normalize(ancestry(n.id).flatMap(t=>[t.label,t.label_he,...t.aliases]).join(' ')).includes(query)))for(const p of ancestry(n.id))visible.add(p.id);
    const branch=n=>{const b=button('',()=>selectTopic(n.id),'nTreeButton'+(state.topic===n.id?' active':''));b.dataset.topicId=n.id;b.title=ancestry(n.id).map(t=>t.label).join(' / ');b.setAttribute('aria-pressed',String(state.topic===n.id));const name=el('span',n.label);b.append(name,el('small',counts.get(n.id)));const nested=(children.get(n.id)||[]).filter(c=>visible.has(c.id));if(!nested.length)return b;const d=el('details',null,'nTreeBranch');d.open=Boolean(query||ancestry(state.topic).some(t=>t.id===n.id));const s=el('summary');s.append(b);b.addEventListener('click',e=>e.preventDefault());const c=el('div',null,'nTreeChildren');nested.forEach(x=>c.append(branch(x)));d.append(s,c);return d;};
    for(const n of children.get('')||[])if(visible.has(n.id))root.append(branch(n));
    if(!root.childElementCount)root.append(el('p',"לא נמצא נושא מתאים ברשות ובתקופה שנבחרו.",'nMuted'));
    const crumbs=$('narrative-breadcrumbs');crumbs.replaceChildren();ancestry(state.topic).forEach((n,i)=>{if(i)crumbs.append(document.createTextNode(' › '));crumbs.append(button(n.label,()=>selectTopic(n.id)));});
    const unresolved=rows.filter(e=>!assignments.get(e.id)?.topic_ids.length).length;$('narrative-unresolved').textContent=`הנושא לא נקבע · ${unresolved}`;$('narrative-unresolved').hidden=!unresolved;
  }
  function sourceButton(eid,event){const e=episodes.get(eid);const b=button("מקור",()=>openSource(e,event),'nSourceButton');b.dataset.episodeId=eid;b.setAttribute('aria-label',`המקור של ${e.subject}`);return b;}
  function openItemSource(e,event,view){
    const target=$('narrative-source'),tabs=$('narrative-evidence-pages'),root=$('narrative-evidence-crops');
    target.replaceChildren();tabs.replaceChildren();$('narrative-evidence-title').textContent=e.subject;
    target.append(el('p',`${e.municipality} · ${formatDate(e.date)} · פרוטוקול הרשות`,'nMuted'),el('h3','הטקסט והקטעים שתומכים בו'),el('p',view.text_he,'nSourceTarget'));
    if(event?.record_kind==='reported_prior_event')target.append(el('p','השלב הקודם מדווח בפרוטוקול המאוחר שמוצג כאן. המסמך המקורי מהשלב הקודם לא נבדק בנפרד.','nNotice'));
    const correction=data.item_source_passages.presentation_corrections?.[view.id];if(correction?.source_limitation_he)target.append(el('p',correction.source_limitation_he,'nNotice'));
    if(view.uncertainty_he&&!correction)target.append(el('p',view.uncertainty_he,'nNotice'));
    if(view.coverage!=='supported')target.append(el('p',`המקור תומך רק בחלק מהניסוח: ${(view.missing_fragments_he||[]).join(' ')}`,'nNotice'));
    const original=el('a','פתיחת הפרוטוקול המקורי','nSourceButton');original.href=sourceUrl(view.passages[0].evidence_id);original.target='_blank';original.rel='noopener';target.append(original);
    root.dataset.viewId=view.id;delete root.dataset.evidenceId;delete root.dataset.page;
    const show=selectedPage=>{
      root.replaceChildren();root.setAttribute('aria-busy','true');
      const passages=view.passages.filter(p=>selectedPage==null||p.page===selectedPage);
      root.dataset.pages=[...new Set(passages.map(p=>p.page))].join(' ');
      tabs.querySelectorAll('button').forEach(b=>b.setAttribute('aria-pressed',String(b.dataset.page===(selectedPage==null?'all':String(selectedPage)))));
      const first=passages[0],full=$('narrative-full-page'),image=$('narrative-evidence-image');full.open=false;image.src=sourceUrl(first.evidence_id,first.page);image.alt=`${e.municipality}, עמוד מקור ${first.page}`;
      const caption=el('p','טוען את כל הקטעים התומכים…','nMuted');root.append(caption);
      const loaded=()=>{if([...root.querySelectorAll('svg')].every(n=>n.dataset.loaded==='true')){root.setAttribute('aria-busy','false');caption.textContent='הקטעים התומכים בניסוח שנבחר מסומנים בצהוב, לפי סדר עמודי המקור.';}};
      for(const passage of passages){
        const section=el('section',null,'nEvidencePassage');section.dataset.page=passage.page;section.dataset.evidenceId=passage.evidence_id;
        const heading=el('div',null,'nEvidenceHeading');heading.append(el('strong',`עמוד ${passage.page}`),button('העמוד המלא',()=>{image.src=sourceUrl(passage.evidence_id,passage.page);image.alt=`${e.municipality}, עמוד מקור ${passage.page}`;full.open=true;full.scrollIntoView({block:'start'});}));section.append(heading);
        // Keep distinct passages separated, retaining the full Hebrew raster.
        // Every rectangle belongs to this exact summary and reviewed image.
        const clusters=[];
        for(const rect of [...passage.regions].sort((a,b)=>a[1]-b[1])){const group=clusters.at(-1);if(group&&rect[1]-Math.max(...group.map(r=>r[3]))<.035)group.push(rect);else clusters.push([rect]);}
        for(const rectangles of clusters){
          const width=passage.image_width,height=passage.image_height,ns='http://www.w3.org/2000/svg';
          const left=Math.max(0,Math.min(...rectangles.map(r=>r[0]))-.025),top=Math.max(0,Math.min(...rectangles.map(r=>r[1]))-.018),right=Math.min(1,Math.max(...rectangles.map(r=>r[2]))+.025),bottom=Math.min(1,Math.max(...rectangles.map(r=>r[3]))+.018);
          const svg=document.createElementNS(ns,'svg');svg.classList.add('nEvidenceCrop');svg.setAttribute('viewBox',`${left*width} ${top*height} ${(right-left)*width} ${(bottom-top)*height}`);svg.setAttribute('role','img');svg.setAttribute('aria-label',`קטע התומך בניסוח הנבחר, עמוד ${passage.page}`);svg.dataset.highlightCount=rectangles.length;svg.dataset.loaded='false';svg.style.visibility='hidden';svg.style.maxWidth=Math.round((right-left)*width)+'px';
          const raster=document.createElementNS(ns,'image');raster.addEventListener('load',()=>{svg.style.visibility='visible';svg.dataset.loaded='true';loaded();});raster.addEventListener('error',()=>{root.setAttribute('aria-busy','false');caption.textContent='לא ניתן לטעון את תמונת המקור. אפשר לפתוח את הפרוטוקול המקורי.';});raster.setAttribute('href',sourceUrl(passage.evidence_id,passage.page));raster.setAttribute('width',width);raster.setAttribute('height',height);svg.append(raster);
          for(const [x0,y0,x1,y1]of rectangles){const mark=document.createElementNS(ns,'rect');for(const [key,value]of Object.entries({x:x0*width,y:y0*height,width:(x1-x0)*width,height:(y1-y0)*height}))mark.setAttribute(key,value);mark.setAttribute('fill','#ffd84d');mark.setAttribute('fill-opacity','.26');mark.setAttribute('stroke','#b38300');mark.setAttribute('stroke-width','1.1');svg.append(mark);}section.append(svg);
        }
        if(passage.quote_he){const quote=el('details',null,'nMore');quote.append(el('summary','ציטוט מתוך הקטע המסומן'),el('blockquote',passage.quote_he,'nSourceQuote'));section.append(quote);}root.append(section);
      }
    };
    for(const page of [null,...new Set(view.passages.map(p=>p.page))]){const b=button(page==null?'כל הקטעים':`עמוד ${page}`,()=>show(page),'nTopicChip');b.dataset.page=page==null?'all':String(page);tabs.append(b);}
    show(null);const dialog=$('narrative-evidence-dialog');if(!dialog.open)dialog.showModal();
  }
  function openSource(e,event){
    const viewId=event?.record_kind==='reported_prior_event'?'event:'+event.id:'record:'+e.id;
    const view=data.item_source_passages?.views?.[viewId];
    if(inCity(e)&&view&&!event?.context_only){openItemSource(e,event,view);return;}
    if(!inCity(e))return;const refs=event?.evidence_ids||e.evidence_ids,target=$('narrative-source');target.replaceChildren();$('narrative-evidence-title').textContent=e.subject;
    // Source pages below provide the location. Internal episode-section keys
    // may be synthetic, so do not present them as printed protocol headings.
    target.append(el('p',`${e.municipality} · ${formatDate(e.date)} · פרוטוקול הרשות`,'nMuted'));
    if(event?.record_kind==='reported_prior_event')target.append(el('p',"השלב הקודם מדווח בפרוטוקול המאוחר שמוצג כאן. המסמך המקורי מהשלב הקודם לא נבדק בנפרד.",'nNotice'));
    const tabs=$('narrative-evidence-pages');tabs.replaceChildren();
    const show=(ev,page)=>{
      const image=$('narrative-evidence-image');image.src=sourceUrl(ev.id,page);image.alt=`${e.municipality}, ${e.subject}, עמוד מקור ${page}`;
      const region=data.source_highlights?.items?.[ev.id]?.[String(page)],root=$('narrative-evidence-crops');root.replaceChildren();root.dataset.evidenceId=ev.id;root.dataset.page=page;
      tabs.querySelectorAll('button').forEach(b=>b.setAttribute('aria-pressed',String(b.dataset.evidenceId===ev.id&&Number(b.dataset.page)===page)));
      const full=$('narrative-full-page');full.open=false;
      if(!region?.regions?.length){root.append(el('p','בעמוד זה אין קטע מסומן; אפשר לעיין בעמוד המלא להקשר.','nMuted'));full.open=true;return;}
      const caption=el('p','טוען את קטע המקור…','nMuted');root.append(caption);root.setAttribute('aria-busy','true');
      // The source raster remains unchanged. Reviewed page coordinates control
      // a viewport and transparent rectangles above the original Hebrew image.
      const ordered=[...region.regions].sort((a,b)=>a[1]-b[1]),groups=[];
      for(const rect of ordered){const group=groups.at(-1);if(group&&rect[1]-Math.max(...group.map(r=>r[3]))<.045)group.push(rect);else groups.push([rect]);}
      const ns='http://www.w3.org/2000/svg';
      for(const rectangles of groups){const width=region.image_width,height=region.image_height;const left=Math.max(0,Math.min(...rectangles.map(r=>r[0]))-.025),top=Math.max(0,Math.min(...rectangles.map(r=>r[1]))-.018),right=Math.min(1,Math.max(...rectangles.map(r=>r[2]))+.025),bottom=Math.min(1,Math.max(...rectangles.map(r=>r[3]))+.018);
        const svg=document.createElementNS(ns,'svg');svg.classList.add('nEvidenceCrop');svg.setAttribute('viewBox',`${left*width} ${top*height} ${(right-left)*width} ${(bottom-top)*height}`);svg.setAttribute('role','img');svg.setAttribute('aria-label',`קטע מקור מסומן, עמוד ${page}`);svg.dataset.highlightCount=rectangles.length;svg.dataset.loaded='false';svg.style.visibility='hidden';svg.style.maxWidth=Math.round((right-left)*width)+'px';
        const raster=document.createElementNS(ns,'image');raster.addEventListener('load',()=>{svg.style.visibility='visible';svg.dataset.loaded='true';if([...root.querySelectorAll('svg')].every(n=>n.dataset.loaded==='true')){root.setAttribute('aria-busy','false');caption.textContent=`קטע מעמוד ${page} · הטקסט התומך מסומן בצהוב`;}});raster.addEventListener('error',()=>{root.setAttribute('aria-busy','false');caption.textContent='לא ניתן לטעון את תמונת המקור. אפשר לפתוח את הפרוטוקול המקורי.';});raster.setAttribute('href',sourceUrl(ev.id,page));raster.setAttribute('width',width);raster.setAttribute('height',height);svg.append(raster);
        for(const [x0,y0,x1,y1]of rectangles){const mark=document.createElementNS(ns,'rect');for(const [key,value]of Object.entries({x:x0*width,y:y0*height,width:(x1-x0)*width,height:(y1-y0)*height}))mark.setAttribute(key,value);mark.setAttribute('fill','#ffd84d');mark.setAttribute('fill-opacity','.26');mark.setAttribute('stroke','#b38300');mark.setAttribute('stroke-width','1.1');svg.append(mark);}root.append(svg);
      }
    };
    for(const id of refs){const ev=evidence.get(id);if(!ev)continue;const row=el('p',`עמודי המקור: ${ev.physical_pages.join(', ')}. `,'nMuted');const a=el('a',"פתיחת הפרוטוקול המקורי",'nSourceButton');a.href=sourceUrl(id);a.target='_blank';a.rel='noopener';row.append(a);target.append(row);
      if(ev.hebrew_text){const quote=el('blockquote',ev.hebrew_text,'nSourceQuote');quote.lang='he';const details=el('details',null,'nMore');details.append(el('summary',"קריאת קטע המקור"),quote);target.append(details);}
      ev.physical_pages.forEach(page=>{const b=button(`עמוד ${page}`,()=>show(ev,page),'nTopicChip');b.dataset.evidenceId=ev.id;b.dataset.page=page;tabs.append(b);});
    }
    const first=evidence.get(refs[0]);if(first){const pages=data.source_highlights?.items?.[first.id]||{},preferred=pages[String(first.primary_page)]?.regions?.length?first.primary_page:first.physical_pages.find(p=>pages[String(p)]?.regions?.length);show(first,preferred||first.primary_page||first.physical_pages[0]);}const dialog=$('narrative-evidence-dialog');if(!dialog.open)dialog.showModal();
  }
  function eventFor(e){return {id:'record-'+e.id,source_episode_id:e.id,date:e.date,date_kind:'meeting_date',record_kind:'reviewed_episode',claim_ids:e.claim_ids,evidence_ids:e.evidence_ids,text:e.summary};}
  function selectEvent(event,move=true){if(!inCity(episodes.get(event.source_episode_id)))return;document.querySelectorAll('[data-event-id]').forEach(n=>n.classList.toggle('active',n.dataset.eventId===event.id));if(move){setPanel('reading',true);const passage=document.querySelector(`.nPassage[data-event-id="${CSS.escape(event.id)}"]`);passage?.scrollIntoView({block:'nearest'});passage?.focus({preventScroll:true});}}
  function passage(event,showTitle=false){
    const e=episodes.get(event.source_episode_id);if(!inCity(e))return el('div');const box=el('section',null,'nPassage');box.dataset.eventId=event.id;box.dataset.municipalityId=e.municipality_id;box.tabIndex=-1;
    const prior=event.record_kind==='reported_prior_event';box.append(el('p',`${formatDate(event.date)} · ${prior?'שלב קודם המדווח בפרוטוקול מאוחר':e.procedural_label}`,'nDate'));
    if(showTitle)box.append(el('h3',e.subject));const row=el('div',null,'nDecisionRow');row.append(el('p',prior?event.text:e.summary),sourceButton(e.id,event));box.append(row);
    const correction=data.item_source_passages?.presentation_corrections?.[prior?'event:'+event.id:'record:'+e.id];if(correction?.source_limitation_he)box.append(el('p',correction.source_limitation_he,'nNotice'));
    if(!prior){const qualifiers=[...new Set(event.claim_ids.flatMap(id=>claims.get(id)?.qualifications||[]))];if(qualifiers.length){const more=el('details',null,'nMore');more.append(el('summary','הסתייגויות ופרטים שחסרים במקור'));for(const q of qualifiers)more.append(el('p',q));box.append(more);}}
    return box;
  }
  const relationKinds={same_body:'organization',same_facility:'place',related_service:'topic',parallel_service:'topic',service_governance:'topic',same_body_series:'organization',shared_funder:'funding_body',same_named_program:'programme',same_officeholder:'person',same_meaningful_participant:'person'};
  let timelineEntries=[],timelinePosition=0,activeTimelineScope=null;
  const overviewSections=['narrative-answer-question','narrative-intro','narrative-search-results','narrative-account','narrative-related'];
  function readingMode(focused){
    $('rag-dashboard').classList.toggle('isItemFocused',focused);
    for(const id of overviewSections)$(id).hidden=focused||(id==='narrative-search-results'&&!state.q);
    $('narrative-timeline-detail').hidden=!focused;
  }
  function updateTimelineButtons(){
    $('timeline-earlier').disabled=!timelineEntries.length||timelinePosition<=0;
    $('timeline-later').disabled=!timelineEntries.length||timelinePosition>=timelineEntries.length-1;
    $('timeline-position').textContent=timelineEntries.length?`${timelinePosition+1} מתוך ${timelineEntries.length}`:'אין פריטים';
  }
  function activateTimeline(position,move=true){
    if(!timelineEntries.length)return;
    timelinePosition=Math.max(0,Math.min(position,timelineEntries.length-1));
    const {event,node}=timelineEntries[timelinePosition];
    state.focus=event.id;
    // Focusing is exclusive: old story text and other sources must not remain
    // visible beside the selected item's evidence.
    const e=episodes.get(event.source_episode_id),root=$('narrative-timeline-detail');
    root.replaceChildren();root.dataset.episodeId=e.id;root.dataset.eventId=event.id;root.dataset.municipalityId=e.municipality_id;
    root.append(button('חזרה לתמונה המלאה',()=>showScopeOverview(),'nTextButton'),el('p',activeTimelineScope.title,'nEyebrow'),el('h1',e.subject),passage(event));
    if(event.record_kind!=='reported_prior_event'){
      const texts=data.uncertainties.filter(u=>e.uncertainty_ids.includes(u.id)).map(u=>u.description||u.reason||u.detail||u.uncertainty).filter(Boolean);
      if(texts.length){const more=el('details',null,'nMore');more.append(el('summary','מה נותר לא ברור'));texts.forEach(t=>more.append(el('p',t)));root.append(more);}
    }
    readingMode(true);selectEvent(event,false);setPanel('reading',true);
    if(move){$('narrative-reading').scrollTop=0;root.focus({preventScroll:true});if(matchMedia('(max-width:900px)').matches)root.scrollIntoView({block:'start'});}
    // Move only the horizontal strip. scrollIntoView on the card would pull a
    // phone back away from the selected item's reading panel.
    const frame=$('narrative-timeline'),cardBounds=node.getBoundingClientRect(),frameBounds=frame.getBoundingClientRect();
    frame.scrollBy({left:(cardBounds.left+cardBounds.right-frameBounds.left-frameBounds.right)/2,behavior:'instant'});
    updateTimelineButtons();saveState();
  }
  // Scope membership and wording come only from already reviewed histories,
  // groups and profiles. Shared ancestors and one-hop edges never form a new
  // story by themselves. The ordering below is a presentation preference.
  function makeScope(kind,item){
    const ids=itemIds(kind,item),key=kind+':'+item.id;
    if(kind==='history')return {key,kind,item,ids,title:item.label,description:item.description,limits:item.limitation,label:'סיפור מתמשך',rank:0,events:item.events};
    if(kind==='group'){
      const rank={same_facility:10,same_body_series:14,parallel_service:15,related_service:15,same_governance_change:18,shared_funder:40,same_decision_bundle:50,same_agenda_addition_bundle:50,same_officeholder:60}[item.relation]??25;
      return {key,kind,item,ids,title:item.label,description:item.reason,limits:item.limits,label:relationName(item.relation),rank,category:relationKinds[item.relation]||'decision'};
    }
    if(kind==='profile')return {key,kind,item,ids,title:item.label,description:item.description,limits:item.limits,label:profileKinds[item.kind],rank:{place:12,project:12,programme:14,theme:16,organization:20,funding_body:45,person:60}[item.kind]??30,category:item.kind==='theme'?'topic':item.kind};
    const r=kind==='connection'?primary(item):null;
    return {key,kind,item,ids,title:r?relationName(r.relation):item.subject,description:r?r.reason:item.summary,limits:r?r.limits:'לא נמצא באוסף רצף מבוסס נוסף לאותו עניין.',label:r?relationName(r.relation):'רישום יחיד באוסף',rank:100};
  }
  function scopeChoices(ids){
    const contains=new Set(ids),out=[];
    for(const [kind,items]of [['history',graph.scenarios],['group',groups],['profile',profiles]])for(const item of items){
      if(item.municipality_id!==state.city)continue;
      const scope=makeScope(kind,item);if(scope.ids.some(id=>contains.has(id)))out.push(scope);
    }
    out.sort((a,b)=>a.rank-b.rank||b.ids.length-a.ids.length||a.key.localeCompare(b.key));
    // The same reviewed set is sometimes exposed as both a group and a profile.
    // Keep one choice per kind of connection; never merge different memberships.
    const seen=new Set();return out.filter(s=>{const signature=s.kind==='history'?s.key:s.category+'|'+[...s.ids].sort().join('|');if(seen.has(signature))return false;seen.add(signature);return true;});
  }
  function showScopeOverview(move=true){
    const s=activeTimelineScope;if(!s)return;state.focus='';readingMode(false);
    const root=$('narrative-account');root.replaceChildren();root.dataset.scope=s.key;
    root.append(el('span',s.label,'nBadge'),el('h1',s.title),el('p',s.description,'nBrief'),el('p',scopeNote(s.ids),'nMuted'));
    if(s.limits)root.append(el('p',s.limits,'nNotice'));
    let lastDate=null;
    for(const {event}of timelineEntries){const key=event.date||'prior';if(key!==lastDate){root.append(el('h3',event.date?formatDate(event.date):'שלבים קודמים · התאריכים לא צוינו'));lastDate=key;}root.append(passage(event,true));}
    related(s.ids);setPanel('reading',true);$('narrative-reading').scrollTop=0;if(move&&matchMedia('(max-width:900px)').matches)root.scrollIntoView({block:'start'});saveState();
  }
  function timeline(events,type){
    const area=$('narrative-timeline'),controls=$('narrative-timeline-modes'),summary=$('timeline-story-summary');area.replaceChildren();controls.replaceChildren();summary.replaceChildren();timelineEntries=[];
    const core=events.filter(event=>inCity(episodes.get(event.source_episode_id))),ids=[...new Set(core.map(e=>e.source_episode_id))];
    if(!ids.length){activeTimelineScope=null;updateTimelineButtons();return;}
    const selectedItem=itemFor(state.selected.kind,state.selected.id),own=makeScope(state.selected.kind,selectedItem);
    let choices=scopeChoices(ids);if(!choices.some(s=>s.key===own.key))choices.push(own);
    const full=choices.filter(s=>ids.every(id=>s.ids.includes(id)));
    const preferred=['history','group','profile'].includes(own.kind)?own:(full.find(s=>s.key!==own.key)||own);
    const scope=choices.find(s=>s.key===state.scope)||preferred;state.scope=scope.key;activeTimelineScope=scope;
    const label=el('label','הסיפור בציר');label.htmlFor='timeline-story-select';const select=el('select');select.id='timeline-story-select';select.setAttribute('aria-label','הסיפור המוצג בציר הזמן');
    // Preserve an explicitly selected profile even when its set duplicates a group.
    for(const s of choices){const option=el('option',`${s.title} · ${s.ids.length} רישומים · ${s.label}`);option.value=s.key;select.append(option);}select.value=scope.key;
    select.addEventListener('change',()=>{state.scope=select.value;state.focus='';timeline(core,type);showScopeOverview();});controls.append(label,select);
    summary.append(el('strong',scope.title),el('p',scope.description,'nStoryBrief'));if(scope.limits){const details=el('details',null,'nStoryExplanation');details.append(el('summary','מה עדיין לא ידוע מהמקורות?'),el('p',scope.limits,'nMuted'));summary.append(details);}
    let shown=scope.events||scope.ids.map(id=>eventFor(episodes.get(id)));
    // Undated reported prior stages precede the later meeting and retain their
    // source order; no calendar date is fabricated for them.
    shown=[...shown].sort((a,b)=>(a.date||'0000').localeCompare(b.date||'0000')||(scope.kind==='history'?0:sourceOrder.get(a.source_episode_id)-sourceOrder.get(b.source_episode_id)));
    const dates=new Set(shown.map(e=>e.date).filter(Boolean)),docs=new Set(scope.ids.map(id=>episodes.get(id).document_id));
    $('timeline-note').textContent=`${scope.ids.length} רישומים · ${dates.size} מועדים מתועדים · ${docs.size} מסמכי מקור. לחיצה על פריט מציגה רק אותו ואת המקור שלו.`;
    area.dataset.scope=scope.key;area.dataset.municipalityId=state.city;
    let chapter=null,lastDate=null;
    shown.forEach((event,position)=>{
      const e=episodes.get(event.source_episode_id),dateKey=event.date||'prior';
      if(dateKey!==lastDate){const section=el('section',null,'nTimelineChapter');section.dataset.date=event.date||'undated-prior';section.append(el('h3',event.date?formatDate(event.date):'שלבים קודמים · ללא תאריך מדויק'));chapter=el('div',null,'nChapterItems');section.append(chapter);area.append(section);lastDate=dateKey;}
      const b=button('',()=>activateTimeline(position),'nTimelineEvent');b.dataset.eventId=event.id;b.dataset.episodeId=e.id;b.dataset.municipalityId=e.municipality_id;b.dataset.timelineScope=scope.kind;
      b.setAttribute('aria-label',`${formatDate(event.date)} · ${e.subject} · ${event.record_kind==='reported_prior_event'?'שלב קודם מדווח':e.procedural_label}`);
      b.append(el('span',event.record_kind==='reported_prior_event'?event.meeting_reference||e.subject:e.subject),el('small',event.record_kind==='reported_prior_event'?'שלב קודם המדווח בפרוטוקול מאוחר':e.procedural_label),el('p',event.record_kind==='reported_prior_event'?event.text:e.summary,'nTimelineExcerpt'));
      b.title=event.record_kind==='reported_prior_event'?event.text:e.summary;chapter.append(b);timelineEntries.push({event,node:b});
    });
    const focused=timelineEntries.findIndex(x=>x.event.id===state.focus);timelinePosition=focused>=0?focused:0;
    if(focused<0)state.focus='';selectEvent(shown[timelinePosition],false);area.scrollLeft=0;updateTimelineButtons();
  }
  function scopeNote(ids){const dates=ids.map(id=>episodes.get(id).date).sort(),docs=new Set(ids.map(id=>episodes.get(id).document_id));return `${docs.size} מסמכי מקור · הרישום האחרון באוסף: ${formatDate(dates.at(-1))}`;}
  function related(ids){
    const root=$('narrative-related');root.replaceChildren();const selectedIds=new Set(ids);
    // Only reviewed edges can recommend another record. Shared ancestry is used
    // by the tree for browsing, never as a substitute for a connection judgment.
    const adjacent=connections.filter(c=>c.municipality_id===state.city&&c.episode_ids.some(id=>selectedIds.has(id))&&c.episode_ids.some(id=>!selectedIds.has(id))).sort((a,b)=>levelOrder[primary(a).level]-levelOrder[primary(b).level]);
    const dedup=new Map();for(const c of adjacent){const other=c.episode_ids.find(id=>!selectedIds.has(id));if(!dedup.has(other))dedup.set(other,c);}
    const topics=new Set();for(const id of ids)for(const topic of assignments.get(id)?.topic_ids||[])topics.add(topic);
    if(topics.size){root.append(el('h3',"נושאים קשורים"));const chips=el('div',null,'nChips');for(const topic of topics)chips.append(topicChip(topic));root.append(chips);}
    const relatedProfiles=profiles.filter(p=>p.municipality_id===state.city&&p.id!==state.selected.id&&p.episode_ids.some(id=>selectedIds.has(id)));
    if(relatedProfiles.length){root.append(el('h3',"אנשים, מקומות והקשרים נוספים"));const chips=el('div',null,'nChips');for(const p of relatedProfiles)chips.append(button(p.label,()=>choose('profile',p.id),'nTopicChip'));root.append(chips);}
    if(dedup.size){root.append(el('h3',"החלטות נוספות עם קשר מבוסס"));const add=(target,entries)=>{for(const [other,c]of entries){const r=primary(c),row=el('div',null,'nConnectionRow');row.dataset.connectionId=c.id;row.append(button(episodes.get(other).subject,()=>choose('connection',c.id)),el('p',relationName(r.relation)));target.append(row);}};const entries=[...dedup];add(root,entries.slice(0,6));if(entries.length>6){const more=el('details',null,'nMore');more.append(el('summary',`עוד ${entries.length-6} החלטות קשורות`));add(more,entries.slice(6));root.append(more);}}
    else if(!relatedProfiles.length)root.append(el('p',"לא נמצא באוסף קשר מבוסס נוסף. אפשר לעיין ברישומים אחרים דרך עץ הנושאים.",'nMuted'));
  }
  function renderHistory(story){
    const root=$('narrative-account');root.replaceChildren();root.dataset.historyId=story.id;const ids=itemIds('history',story);
    const kind={entity_history:"אותו גוף בישיבות שונות",explicit_follow_up:"המשך טיפול מדווח",same_meeting:"פעולות קשורות באותה ישיבה"}[story.kind];
    root.append(el('span',kind,'nBadge'),el('h1',story.label),el('p',story.description,'nBrief'),el('p',scopeNote(ids),'nMuted'),el('h3',"איך התפתח הסיפור המתועד"));
    story.events.forEach(event=>root.append(passage(event)));
    root.append(el('h3',"מה אי אפשר להסיק מכאן"),el('p',story.limitation,'nNotice'));
    if(story.events.some(e=>e.record_kind==='reported_prior_event'))root.append(el('p',"שלבים קודמים מוזכרים בפרוטוקולים מאוחרים. פרוטוקולי המקור המוקדמים לא נבדקו בנפרד.",'nMuted'));
    timeline(story.events,'history');related(ids);
  }
  function renderConnection(item,isGroup){
    const root=$('narrative-account');root.replaceChildren();root.dataset.connectionId=item.id;const ids=item.episode_ids,rs=isGroup?[{relation:item.relation,level:item.level,reason:item.reason,limits:item.limits}]:[...item.relations].sort((a,b)=>levelOrder[a.level]-levelOrder[b.level]),r=rs[0];
    root.append(el('span',levelNames[r.level],'nBadge'),el('h1',isGroup?item.label:relationName(r.relation)),el('p',scopeNote(ids),'nMuted'));
    root.append(el('h3',"למה הרישומים קשורים"));
    for(const rel of rs){const why=el('div',null,'nConnectionWhy');why.append(el('p',rel.reason));if(rel.limits)why.append(el('p',rel.limits,'nMuted'));for(const id of ids)why.append(sourceButton(id));root.append(why);}
    for(const eid of item.context_evidence_ids||[]){const ev=evidence.get(eid),owner=ids.map(id=>episodes.get(id)).find(e=>e.document_id===ev?.document_id);if(owner)root.append(button("מקור להקשר",()=>openSource(owner,{evidence_ids:[eid],context_only:true}),'nSourceButton'));}
    if(r.level==='context')root.append(el('p',"הרישומים מוסיפים הקשר זה לזה. הקשר אינו מוכיח פרויקט אחד, רצף סיבתי או עבודה שהושלמה.",'nNotice'));
    if(r.level==='bundle')root.append(el('p',"הסעיפים נכללים באישור משותף שמתועד במקור. הפרויקטים והסכומים נפרדים; אין להוסיף את הסכום הכולל פעם נוספת לשורות המרכיבות אותו.",'nNotice'));
    root.append(el('h3',r.level==='dependency'?"ההחלטה והדרישות או הסמכויות הקשורות אליה":"מה נאמר בכל רישום"));
    const events=ids.map(id=>episodes.get(id)).sort((a,b)=>a.date.localeCompare(b.date)||a.id.localeCompare(b.id)).map(eventFor);events.forEach(event=>root.append(passage(event,true)));
    timeline(events,r.level==='context'||r.level==='bundle'?'context':'records');related(ids);
  }
  function renderProfile(profile){
    const root=$('narrative-account');root.replaceChildren();root.dataset.profileId=profile.id;
    root.append(el('span',profileKinds[profile.kind]+" · בין מסמכים",'nBadge'),el('h1',profile.label));
    root.append(el('p',profile.description,'nBrief'),el('p',scopeNote(profile.episode_ids),'nMuted'),el('p',profile.limits,'nNotice'),el('h3',"איך הקשר מופיע בכל רישום"));
    const occurrences=[...profile.occurrences].sort((a,b)=>episodes.get(a.episode_id).date.localeCompare(episodes.get(b.episode_id).date)||a.episode_id.localeCompare(b.episode_id));
    for(const occurrence of occurrences){const e=episodes.get(occurrence.episode_id),event=eventFor(e),box=el('section',null,'nPassage');box.dataset.eventId=event.id;box.dataset.municipalityId=e.municipality_id;box.dataset.episodeId=e.id;box.tabIndex=-1;
      box.append(el('p',formatDate(e.date)+' · '+e.procedural_label,'nDate'),el('h3',e.subject),el('p',occurrence.role,'nRole'));
      const row=el('div',null,'nDecisionRow');row.append(el('p',occurrence.description),sourceButton(e.id,occurrence));box.append(row);
      box.append(button("קריאת ההחלטה ותוצאתה",()=>choose('record',e.id),'nTextButton'));root.append(box);
    }
    timeline(occurrences.map(o=>eventFor(episodes.get(o.episode_id))),'context');
    related(profile.episode_ids);
  }
  function renderRecord(e){const root=$('narrative-account');root.replaceChildren();root.dataset.episodeId=e.id;root.append(el('span',"עניין עירוני שתועד",'nBadge'),el('h1',e.subject),el('p',scopeNote([e.id]),'nMuted'),el('h3',"מה נרשם"));const event=eventFor(e);root.append(passage(event));const uncertainties=data.uncertainties.filter(u=>e.uncertainty_ids.includes(u.id));if(uncertainties.length){const texts=uncertainties.map(u=>u.description||u.reason||u.detail||u.uncertainty).filter(Boolean);if(texts.length){root.append(el('h3',"מה נותר לא ברור"));texts.forEach(t=>root.append(el('p',t,'nNotice')));}}
    const histories=graph.scenarios.filter(s=>s.municipality_id===state.city&&s.events.some(x=>x.source_episode_id===e.id));for(const story of histories)root.append(button("לסיפור המתמשך · "+story.label,()=>choose('history',story.id),'nStoryChoice'));
    timeline([event],'records');related([e.id]);
  }
  function catalogue(rows){const ids=new Set(rows.map(e=>e.id));const histories=graph.scenarios.filter(s=>s.municipality_id===state.city&&s.events.some(e=>ids.has(e.source_episode_id))).map(item=>({kind:'history',item}));
    const groupRows=groups.filter(g=>g.municipality_id===state.city&&g.episode_ids.some(id=>ids.has(id)));
    const pairRows=connections.filter(c=>c.municipality_id===state.city&&c.episode_ids.some(id=>ids.has(id))&&!groupRows.some(g=>g.relation===primary(c).relation&&c.episode_ids.every(id=>g.episode_ids.includes(id))));
    const connected=[...groupRows.map(item=>({kind:'group',item})),...pairRows.map(item=>({kind:'connection',item}))].sort((a,b)=>levelOrder[a.kind==='group'?a.item.level:primary(a.item).level]-levelOrder[b.kind==='group'?b.item.level:primary(b.item).level]);
    return {stories:histories,connections:connected,profiles:profiles.filter(p=>p.municipality_id===state.city&&(!state.profileKind||p.kind===state.profileKind)&&p.episode_ids.some(id=>ids.has(id))).map(item=>({kind:'profile',item})),records:rows.map(item=>({kind:'record',item}))};
  }
  function renderContext(rows,sets){
    const city=municipalities.get(state.city),all=cityRows(),dates=all.map(e=>e.date).sort(),docs=new Set(all.map(e=>e.document_id));$('narrative-map-city').textContent=city.name;const root=$('narrative-context');root.replaceChildren(el('h2',city.name),el('p',`${formatDate(dates[0])} – ${formatDate(dates.at(-1))}`,'nMuted'));
    const counts=el('div',null,'nCounts');for(const [value,label]of [[all.length,'רישומים'],[docs.size,'מסמכים'],[new Set([...connections,...profiles].filter(c=>c.municipality_id===state.city).flatMap(c=>c.episode_ids)).size,"רישומים עם קשרים"]]){const c=el('div');c.append(el('strong',value),el('span',label));counts.append(c);}root.append(counts);
    root.append(el('p',"אפשר לעיין בסיפור, בקשרים או ברישום בודד.",'nMuted'));
    const filters=el('details',null,'nMore');filters.open=Boolean(state.from||state.to);filters.append(el('summary',"סינון לפי מועד הישיבה"));for(const [field,label]of [['from',"מתאריך"],['to',"עד תאריך"]]){const l=el('label',label),input=el('input');input.type='date';input.id='narrative-'+field;input.value=state[field];input.addEventListener('change',()=>{state[field]=input.value;state.selected={kind:'',id:''};state.scope='';state.focus='';state.limit=18;render();});l.htmlFor=input.id;filters.append(l,input);}root.append(filters);
    const modes=$('narrative-modes');modes.replaceChildren();for(const [key,label]of [['stories',"סיפורים"],['connections',"קשרים"],['profiles',"אנשים ומקומות"],['records',"רישומים"]]){const b=button(`${label} · ${sets[key].length}`,()=>{state.view=key;state.selected={kind:'',id:''};state.scope='';state.focus='';state.limit=18;render();},'nTopicChip'+(state.view===key?' active':''));b.dataset.view=key;b.setAttribute('aria-pressed',String(state.view===key));modes.append(b);}
    const filtersRoot=$('narrative-profile-filters');filtersRoot.replaceChildren();filtersRoot.hidden=state.view!=='profiles';
    if(state.view==='profiles'){const allProfiles=profiles.filter(p=>p.municipality_id===state.city&&p.episode_ids.some(id=>rows.some(e=>e.id===id)));for(const [key,label] of [['',"כל סוגי הקשרים"],...Object.entries(profileKinds).filter(([k])=>allProfiles.some(p=>p.kind===k))]){const b=button(label,()=>{state.profileKind=key;state.selected={kind:'',id:''};state.scope='';state.focus='';state.limit=18;render();},'nTopicChip'+(state.profileKind===key?' active':''));b.dataset.profileKind=key;b.setAttribute('aria-pressed',String(state.profileKind===key));filtersRoot.append(b);}}
    $('narrative-collection-note').textContent=`ברשות זו: ${all.length} רישומים שנבדקו מתוך ${docs.size} מסמכים. זהו אוסף מוגבל לצורך הדגמה, ולא ארכיון מלא. הסיכומים בעברית מקושרים לעמודי המקור בעברית.`;
  }
  function renderPicker(items){const root=$('narrative-story-picker');root.replaceChildren();for(const {kind,item}of items.slice(0,state.limit)){const ids=itemIds(kind,item),selected=state.selected.kind===kind&&state.selected.id===item.id;let title,subtitle,badge;if(kind==='history'){title=item.label;subtitle=item.description;badge="סיפור מתמשך";}else if(kind==='profile'){title=item.label;subtitle=item.description;badge=profileKinds[item.kind]+' · '+item.occurrences.length+" רישומים";}else if(kind==='record'){title=item.subject;subtitle=`${formatDate(item.date)} · ${item.procedural_label}`;badge="רישום";}else{const r=kind==='group'?item:primary(item);title=kind==='group'?item.label:ids.map(id=>episodes.get(id).subject).join(' + ');subtitle=relationName(r.relation);badge=levelNames[r.level];}const b=button('',()=>choose(kind,item.id),'nStoryChoice');b.dataset.itemKind=kind;b.dataset.itemId=item.id;b.setAttribute('aria-pressed',String(selected));b.append(el('span',badge,'nBadge'),el('strong',title),el('small',subtitle));root.append(b);}
    if(items.length>state.limit)root.append(button(`הצגת פריטים נוספים (${state.limit} מתוך ${items.length})`,()=>{state.limit+=18;renderPicker(items);},'headerButton'));
    if(!items.length)root.append(el('p',state.view==='profiles'?"לא נמצא קשר בין מסמכים בסינון זה. נדרשים לפחות שני מסמכים שנבדקו מאותה רשות. אפשר לעבור לרישומים או לנקות את הסינון.":"אין פריטים בתצוגה זו לפי הסינון. אפשר לעבור לרישומים או לנקות את הסינון.",'nMuted'));
  }
  function renderSearchResults(rows){
    const root=$('narrative-search-results');root.replaceChildren();root.hidden=!state.q;
    if(!state.q)return;
    root.append(el('h2',`${rows.length} תוצאות לחיפוש ״${state.q}״`));
    if(!rows.length){root.append(el('p','לא נמצאו רישומים מתאימים. אפשר לשנות את החיפוש או לנקות סינון.','nMuted'));return;}
    const list=el('div',null,'nSearchLinks');
    const direct=e=>normalize(e.subject+' '+e.summary).includes(normalize(state.q));
    const ranked=[...rows].sort((a,b)=>Number(direct(b))-Number(direct(a)));
    for(const e of ranked){const link=el('a',null,'nSearchResult');const query=new URLSearchParams({municipality:e.municipality_id,record:e.id,q:state.q,view:'records'});link.href=location.pathname+'?'+query.toString();link.dataset.resultId=e.id;link.append(el('strong',e.subject),el('small',e.municipality+' · '+formatDate(e.date)+(direct(e)?'':' · אזכור בקטע המקור או בהקשר')));
      link.addEventListener('click',event=>{if(event.metaKey||event.ctrlKey||event.shiftKey||event.altKey)return;event.preventDefault();state.city=e.municipality_id;choose('record',e.id);$('narrative-account').scrollIntoView({block:'start'});});list.append(link);}
    root.append(list);
  }
  function clearAccount(){timelineEntries=[];activeTimelineScope=null;readingMode(false);updateTimelineButtons();$('timeline-story-summary').replaceChildren();for(const id of ['narrative-account','narrative-related','narrative-timeline','narrative-timeline-modes','narrative-timeline-detail'])$(id).replaceChildren();const detail=$('narrative-timeline-detail');detail.hidden=true;delete detail.dataset.municipalityId;delete detail.dataset.episodeId;for(const key of ['historyId','connectionId','episodeId','profileId','topicId','scope'])delete $('narrative-account').dataset[key];}
  function render(){
    if(nodes.get(state.topic)?.municipality_id&&nodes.get(state.topic).municipality_id!==state.city)state.topic='';
    $('rag-dashboard').dataset.hasCity=String(Boolean(state.city));$('rag-dashboard').dataset.municipalityId=state.city;$('narrative-municipality').value=state.city;clearAccount();
    const intro=$('narrative-intro');intro.replaceChildren();$('narrative-search-results').replaceChildren();$('narrative-search-results').hidden=true;$('narrative-answer-question').replaceChildren();
    if(!state.city){if(state.q){const words=normalize(state.q).split(/\s+/).filter(Boolean);renderSearchResults(data.episodes.filter(e=>words.every(word=>projection.get(e.id).includes(word))));}state.selected={kind:'',id:''};state.scope='';state.focus='';intro.append(el('h1',"מה קורה ברשות שלי?"),el('p',"עוקבים אחרי החלטות, מבינים מה מחבר ביניהן ורואים מה עדיין לא ידוע. מתחילים בבחירת הרשות המקומית.",'nBrief'));const choices=el('div',null,'nCityChoices');for(const m of data.municipalities){const rs=data.episodes.filter(e=>e.municipality_id===m.id);if(!rs.length)continue;const b=button('',()=>selectCity(m.id),'nStoryChoice');b.dataset.cityId=m.id;b.append(el('strong',m.name),el('small',`${rs.length} רישומים · ${new Set(rs.map(e=>e.document_id)).size} מסמכים`));choices.append(b);}intro.append(choices);$('narrative-coverage').textContent="בחירת רשות אחת";$('timeline-note').textContent='';saveState();$('rag-dashboard').dataset.loaded='true';return;}
    const hadSelected=Boolean(state.selected.id),rows=matchingEpisodes(),sets=catalogue(rows);renderSearchResults(rows);
    if(!state.selected.id&&state.view==='stories'&&!sets.stories.length)state.view=sets.connections.length?'connections':'records';
    const selectedItem=itemFor(state.selected.kind,state.selected.id);const selectedValid=selectedItem&&selectedItem.municipality_id===state.city&&!(state.selected.kind==='profile'&&state.profileKind&&selectedItem.kind!==state.profileKind)&&itemIds(state.selected.kind,selectedItem).some(id=>rows.some(e=>e.id===id));
    if(!selectedValid){const first=sets[state.view][0];state.selected=first?{kind:first.kind,id:first.item.id}:{kind:'',id:''};}
    // A deep-linked pair may be represented by a larger group in the catalogue.
    // Keep that selected pair, but only if it belongs to this city and matches scope.
    const item=itemFor(state.selected.kind,state.selected.id);
    $('narrative-coverage').textContent=municipalities.get(state.city).name;
    if(state.q)$('narrative-answer-question').append(el('p',`החיפוש שלך: ${state.q}`,'nQuestion'));
    if(state.topic)intro.append(el('p',`נושא: ${nodes.get(state.topic)?.label||"הנושא לא נקבע"} · ${rows.length} רישומים מתאימים`,'nMuted'));
    if(state.from||state.to)intro.append(el('p',`תקופת הישיבות: ${state.from?formatDate(state.from):'תחילת התקופה'} – ${state.to?formatDate(state.to):"סוף התקופה"}`,'nMuted'));
    if(item){const expanded=itemIds(state.selected.kind,item).filter(id=>!rows.some(e=>e.id===id));if(expanded.length)intro.append(el('p',`הסיפור כולל ${expanded.length} רישומים קשורים מחוץ לסינון הנוכחי, כולם מאותה רשות. אפשר לנקות את הסינון כדי לראות את ההקשר המלא.`,'nNotice'));if(state.selected.kind==='history')renderHistory(item);else if(state.selected.kind==='record')renderRecord(item);else if(state.selected.kind==='profile')renderProfile(item);else renderConnection(item,state.selected.kind==='group');}
    else{intro.append(el('h1',"לא נמצאו רישומים מתאימים"),el('p',"אפשר לחפש נושא, פרויקט, מקום, אדם או סכום, לעבור לרישומים או לנקות את הסינון. היעדר תוצאה אינו מוכיח שהרשות לא פעלה.",'nNotice'));$('timeline-note').textContent="לא נבחר רצף להצגה.";}
    renderContext(rows,sets);renderPicker(sets[state.view]);renderTree();if(state.focus)activateTimeline(timelinePosition,false);else if(hadSelected&&state.selected.kind==='record'&&timelineEntries.length){const own=timelineEntries.findIndex(x=>x.event.source_episode_id===state.selected.id&&x.event.record_kind!=='reported_prior_event');if(own>=0)activateTimeline(own,false);}else if(activeTimelineScope&&(activeTimelineScope.kind==='group'||state.scope!==state.selected.kind+':'+state.selected.id))showScopeOverview(false);saveState();$('rag-dashboard').dataset.loaded='true';
  }
  for(const m of data.municipalities.filter(m=>data.episodes.some(e=>e.municipality_id===m.id))){const o=el('option',m.name);o.value=m.id;$('narrative-municipality').append(o);}
  $('ask-question').value=state.q;
  $('narrative-municipality').addEventListener('change',e=>selectCity(e.target.value));
  $('narrative-topic-search').addEventListener('input',()=>{if(state.city)renderTree();});
  $('ask-playground-form').addEventListener('submit',e=>{e.preventDefault();state.q=$('ask-question').value.trim();state.view='records';state.profileKind='';state.selected={kind:'',id:''};state.scope='';state.focus='';state.limit=18;render();focusAnswer();});
  $('narrative-all-topics').addEventListener('click',()=>selectTopic(''));
  $('narrative-unresolved').addEventListener('click',()=>selectTopic('__unresolved__'));
  $('narrative-reset').addEventListener('click',()=>{Object.assign(state,{topic:'',q:'',from:'',to:'',profileKind:'',selected:{kind:'',id:''},view:'stories',scope:'',focus:'',limit:18});$('ask-question').value='';$('narrative-topic-search').value='';render();focusAnswer();});
  $('narrative-evidence-close').addEventListener('click',()=>$('narrative-evidence-dialog').close());
  for(const [id,direction]of [['timeline-earlier',-1],['timeline-later',1]])$(id).addEventListener('click',()=>activateTimeline(timelinePosition+direction));
  $('narrative-evidence-image').addEventListener('error',()=>{$('narrative-evidence-title').textContent="עמוד המקור אינו זמין או השתנה מאז הבדיקה";});
  document.querySelector('.narrativeSkip').addEventListener('click',event=>{event.preventDefault();focusAnswer();});
  render();
})();
