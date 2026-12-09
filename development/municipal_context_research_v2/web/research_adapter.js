  // Content and retrieval hooks for the unchanged reference renderer.
  // No styles, layout controls, map provider or live model/search calls belong here.
  const savedResearch=data.context_research;
  const searchCache=new Map(),pendingSearches=new Set();
  let sourceRequest=0;
  const researchSearchKey=()=>JSON.stringify([state.city,state.q,state.topic,state.from,state.to]);
  const remoteRows=()=>searchCache.get(researchSearchKey())?.rows||[];
  function matchingEpisodes(){
    const rows=localMatchingEpisodes();
    if(!savedResearch||!state.q)return rows;
    const allowed=state.topic?topicEpisodes(state.topic):null;
    const found=new Map(rows.map(e=>[e.id,e]));
    for(const row of remoteRows()){
      const e=episodes.get(row.id);
      if(e&&inCity(e)&&inDates(e)&&(!allowed||allowed.has(e.id)))found.set(e.id,e);
    }
    return [...found.values()].sort((a,b)=>a.date.localeCompare(b.date)||a.id.localeCompare(b.id));
  }
  function matchingGlobalEpisodes(words){
    const found=new Map(data.episodes.filter(e=>words.every(w=>projection.get(e.id).includes(w))).map(e=>[e.id,e]));
    if(savedResearch)for(const row of remoteRows())if(episodes.has(row.id))found.set(row.id,episodes.get(row.id));
    return [...found.values()];
  }
  function queueResearchSearch(){
    if(!savedResearch||!state.q)return;
    const key=researchSearchKey(),cached=searchCache.get(key);
    if(cached){appendArchiveResults(cached);return;}
    if(pendingSearches.has(key))return;
    pendingSearches.add(key);$('rag-dashboard').dataset.researchSearch='loading';
    const q=new URLSearchParams({query:state.q,city:state.city,topic:state.topic,date_from:state.from,date_to:state.to,limit:'100'});
    fetch('/api/search?'+q).then(r=>{if(!r.ok)throw Error('search');return r.json();}).then(result=>{
      const rows=[...new Map([...(result.results||[]),...(result.place_results||[])].map(r=>[r.id,r])).values()];
      searchCache.set(key,{rows,total:result.count,placeRows:result.place_results||[],error:false});
    }).catch(()=>searchCache.set(key,{rows:[],error:true})).finally(()=>{
      pendingSearches.delete(key);
      // A late response must not reopen a different city, query or source item.
      if(key===researchSearchKey()){render(true);$('rag-dashboard').dataset.researchSearch='ready';}
    });
  }
  function appendArchiveResults(result){
    const root=$('narrative-search-results');root.querySelector('[data-archive-results]')?.remove();
    root.querySelector('[data-search-error]')?.remove();
    if(result.error){
      const note=el('p','החיפוש באוסף הנוסף לא הושלם. אפשר לנסות שוב.','nNotice');note.dataset.searchError='true';
      note.append(button('ניסיון נוסף',()=>{searchCache.delete(researchSearchKey());queueResearchSearch();}));root.append(note);return;
    }
    for(const row of result.placeRows){
      const link=root.querySelector('[data-result-id="'+CSS.escape(row.id)+'"]');
      if(link&&!link.dataset.placeMatch){link.dataset.placeMatch='true';link.append(el('small',row.match_reason_he));}
    }
    const rows=result.rows.filter(r=>r.origin==='legacy');if(!rows.length)return;
    const section=el('details',null,'nMore');section.dataset.archiveResults='true';section.open=true;
    section.append(el('summary',`${rows.length} קטעים נוספים מארכיון שטרם נבדק`),el('p','תוצאות לאיתור מידע בלבד. הן אינן מצורפות לסיפור או לציר הזמן.','nMuted'));
    const list=el('div',null,'nSearchLinks');
    for(const row of rows){
      const link=el('a',null,'nSearchResult');link.dataset.resultId=row.id;
      link.href='/ask?'+new URLSearchParams({municipality:row.municipality_id,view:'records',record:row.id,q:state.q});
      link.append(el('strong',row.title_he),el('small',(he.municipalities[row.municipality_id]||'')+' · ארכיון שטרם נבדק'));list.append(link);
    }
    section.append(list);if(result.total>100)section.append(el('p','מוצגות עד 100 תוצאות מהחיפוש בארכיון. אפשר לצמצם את השאילתה.','nMuted'));root.append(section);
  }
  async function showArchive(id){
    const root=$('narrative-account');root.dataset.episodeId=id;
    $('narrative-coverage').textContent=municipalities.get(state.city)?.name||'';
    renderContext(cityRows(),catalogue(cityRows()));renderTree();renderPicker([]);
    $('timeline-note').textContent='קטע ארכיון שטרם נבדק אינו מצורף לציר הזמן.';
    root.append(el('p','טוען קטע מהארכיון…','nMuted'));
    try{
      const response=await fetch('/api/item?'+new URLSearchParams({id}));if(!response.ok)throw Error('archive');
      const row=await response.json();
      if(state.selected.id!==id||row.municipality_id!==state.city)return;
      root.replaceChildren(el('span','ארכיון שטרם נבדק','nBadge'),el('h1',row.title_he),
        el('p',row.limit_he,'nNotice'),el('p',row.body_he,'nBrief'));
      if(row.date)root.append(el('p','תאריך במטא־נתונים שטרם נבדקו: '+row.date,'nMuted'));
      if(/^https?:\/\//.test(row.source_ref)){
        const a=el('a','פתיחת הקישור הרשום למקור','nSourceButton');a.href=row.source_ref;a.target='_blank';a.rel='noopener';root.append(a);
      }else root.append(el('p','לא נשמר לקטע זה קישור אינטרנט למקור שנבדק.','nMuted'));
    }catch(error){
      if(state.selected.id!==id)return;
      root.replaceChildren(el('p','הקטע לא נטען. אפשר לנסות שוב או לחזור לחיפוש.','nNotice'),button('ניסיון נוסף',()=>showArchive(id)));
    }
    $('rag-dashboard').dataset.loaded='true';
  }
  function appendResearchContext(caseId){
    const matter=savedResearch?.cases?.[caseId];if(!matter)return;
    const root=$('narrative-account'),more=el('details',null,'nMore');more.dataset.researchCase=caseId;
    more.append(el('summary','שאלת התושב וההקשר שנחקר'),el('p','מחקר שמור · השאלה נגזרה מהמקורות; לא נמדד ביקוש של תושבים.','nMuted'));
    const question=matter.question;
    if(question){
      more.append(el('h3',question.question_he),el('p',question.rationale_he));
      for(const need of question.evidence_needs)more.append(el('p',`${need.fact_he} · ${need.status_he}. ${need.source_type_he}`));
      more.append(el('p',question.unknown_he,'nNotice'));
    }
    for(const context of matter.contexts||[]){
      more.append(el('h3',context.title_he),el('p',context.body_he),el('p',context.limit_he,'nNotice'));
      const b=button('מקור להקשר',()=>openResearchContext(context),'nSourceButton');b.dataset.contextId=context.id;more.append(b);
    }
    if(matter.delta_he)more.append(el('p',matter.delta_he,'nMuted'));
    const searches=el('details',null,'nMore');searches.append(el('summary','החיפושים והמקורות שנשמרו'));
    for(const receipt of [...(matter.local_searches||[]),...(matter.web_search?[matter.web_search]:[]),...(matter.searches||[])]){
      searches.append(el('p',`${receipt.provider||'האוסף המקומי'} · ${receipt.query||receipt.topic_label_he||'סינון לפי נושא'} · ${receipt.searched_at||receipt.recorded_at||''}`,'nMuted'));
      if(receipt.disposition_he||receipt.note_he)searches.append(el('p',receipt.disposition_he||receipt.note_he));
    }
    more.append(searches);root.append(more);
  }
  function openResearchContext(context){
    const view=context.source_view;
    if(view?.passages.length){
      sourceRequest++;$('narrative-full-page').hidden=false;
      openItemSource({subject:context.title_he,municipality:he.municipalities[state.city],date:null},null,view);
      if(context.limit_he)$('narrative-source').append(el('p',context.limit_he,'nNotice'));
      for(const ref of view.web_refs||[])$('narrative-source').append(button('מקור נוסף ברשת',()=>openResearchWeb(context.title_he,context.body_he,[ref],context.limit_he),'nSourceButton'));
    }else openResearchWeb(context.title_he,context.body_he,context.source_refs,context.limit_he);
  }
  async function openResearchWeb(title,body,refs,limit){
    const request=++sourceRequest,target=$('narrative-source'),crops=$('narrative-evidence-crops');
    $('narrative-evidence-title').textContent=title;target.replaceChildren(el('h3','הטקסט והמקור שתומך בו'),el('p',body,'nSourceTarget'));
    if(limit)target.append(el('p',limit,'nNotice'));
    $('narrative-evidence-pages').replaceChildren();crops.replaceChildren();crops.removeAttribute('aria-busy');
    for(const key of ['viewId','page','pages','evidenceId'])delete crops.dataset[key];
    $('narrative-full-page').hidden=true;$('narrative-evidence-image').removeAttribute('src');
    const dialog=$('narrative-evidence-dialog');if(!dialog.open)dialog.showModal();
    for(const ref of refs){
      const source=savedResearch.sources[ref.source_id];if(!source)continue;
      const part=el('section',null,'nEvidencePassage');part.dataset.sourceId=ref.source_id;
      part.append(el('h3',source.title_he),el('p',[source.publisher_he,source.retrieved_at?'נשמר: '+source.retrieved_at:''].filter(Boolean).join(' · '),'nMuted'));
      if(source.date_limit_he)part.append(el('p',source.date_limit_he,'nNotice'));
      if(ref.quote_he)part.append(el('blockquote',ref.quote_he,'nSourceQuote'));
      const a=el('a','פתיחת המקור המקורי','nSourceButton');a.href=source.url;a.target='_blank';a.rel='noopener';part.append(a);
      const saved=el('details',null,'nMore');saved.append(el('summary','הטקסט השמור מהמקור'));const text=el('p','טוען…','nSourceQuote');saved.append(text);part.append(saved);crops.append(part);
      try{const r=await fetch('/api/source?'+new URLSearchParams({id:ref.source_id}));if(!r.ok)throw Error('source');const content=await r.text();if(request===sourceRequest)text.textContent=content;}
      catch(error){if(request===sourceRequest)text.replaceChildren(document.createTextNode('הטקסט השמור לא נטען. '),button('ניסיון נוסף',()=>openResearchWeb(title,body,refs,limit)));}
    }
  }
