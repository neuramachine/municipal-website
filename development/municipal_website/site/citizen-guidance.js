/* Source-reviewed citizen guidance. The original renderer still owns selection,
   timeline events and source buttons; this adapter never creates connections. */
(() => {
  'use strict';
  const root=document.getElementById('rag-dashboard');if(!root)return;
  const account=document.getElementById('narrative-account');
  const detail=document.getElementById('narrative-timeline-detail');
  const timeline=document.getElementById('narrative-timeline');
  const timelinePanel=timeline.closest('.timelinePanel');
  const el=(tag,text,cls)=>{const n=document.createElement(tag);if(text)n.textContent=text;if(cls)n.className=cls;return n;};
  // Whole-story questions occupy the timeline's former details control.
  const storyQuestions=el('details',null,'layoutStoryQuestions layoutGuidanceQuestions');
  storyQuestions.id='timeline-story-questions';storyQuestions.hidden=true;
  storyQuestions.setAttribute('aria-labelledby','timeline-story-questions-title');
  timelinePanel.querySelector('.timelineHeader').append(storyQuestions);
  const sources=el('details',null,'layoutContextDocuments');
  const controls=el('div',null,'timelineResearchControls');
  storyQuestions.before(controls);controls.append(storyQuestions,sources);
  const sourceSummary=el('summary');
  sourceSummary.setAttribute('aria-label','הקשר בין ההחלטות ומסמכי מקור');
  const contextMenu=el('div',null,'layoutStoryQuestionMenu');
  sources.append(sourceSummary,contextMenu);

  function timelineContext(){
    const scope=timeline.dataset.scope||'';
    const cards=[...timeline.querySelectorAll('.nTimelineEvent')];
    const selected=timeline.querySelector('.nTimelineEvent[aria-pressed="true"],.nTimelineEvent[aria-current="true"]');
    const detailId=!detail.hidden&&detail.dataset.episodeId;
    const anchor=cards[0]&&(scope.startsWith('record:')?scope.slice(7):selected?.dataset.episodeId||
      (detailId&&cards.some(card=>card.dataset.episodeId===detailId)?detailId:cards[0].dataset.episodeId));
    return {scope,cards,anchor};
  }
  function savedLinkReasons(data,anchor,recordIds,singleDecision){
    const hebrew=data?.hebrew_presentation;
    const title=id=>hebrew?.records?.[id]?.subject||'החלטה קשורה';
    const reasons=[];
    const residentTargets=new Set();
    for(const link of data?.resident_decision_context?.[anchor]?.links||[]){
      if(!link.reason_he||(!singleDecision&&!recordIds.has(link.other)))continue;
      reasons.push({title:title(link.other),reason:link.reason_he,limit:link.limit_he});
      residentTargets.add(link.other);
    }
    // Older timelines use the saved connection collections. Match only links
    // between records on this timeline and keep group reasons together.
    const connections=[...(data?.decision_connections?.connections||[]),...(data?.additional_connections?.connections||[])];
    for(const connection of connections){
      const ids=connection.episode_ids;
      if(ids.length<2||!ids.includes(anchor)||!ids.every(id=>recordIds.has(id)))continue;
      const others=ids.filter(id=>id!==anchor);
      if(others.length===1&&residentTargets.has(others[0]))continue;
      for(const relation of connection.relations){
        const copy=hebrew?.relations?.[JSON.stringify([relation.reason,relation.limits])]||relation;
        if(!copy.reason||reasons.some(item=>item.reason===copy.reason))continue;
        reasons.push({title:others.map(title).join(' · '),reason:copy.reason,limit:copy.limits});
      }
    }
    return reasons;
  }
  function showDecisionContext(data,{scope,anchor,cards}){
    const recordIds=new Set(cards.map(card=>card.dataset.episodeId));
    // A right-panel card can request a single displayed decision. Its saved
    // resident connections remain available here.
    const singleDecision=new URL(location.href).searchParams.get('timeline')==='single';
    const key=JSON.stringify([scope,anchor,[...recordIds],singleDecision]);
    if(contextMenu.dataset.key===key)return;
    contextMenu.dataset.key=key;
    contextMenu.replaceChildren();
    const reasons=anchor?savedLinkReasons(data,anchor,recordIds,singleDecision):[];
    if(reasons.length){
      const connections=el('section');
      connections.append(el('h3','למה ההחלטות קשורות'));
      for(const item of reasons){
        const reason=el('article',null,'layoutContextReason');
        reason.append(el('h4',item.title),el('p',item.reason));
        if(item.limit)reason.append(el('p',item.limit,'layoutGuidanceNote'));
        connections.append(reason);
      }
      contextMenu.append(connections);
    }
    const items=data?.resident_decision_context?.[anchor]?.context_documents||[];
    for(const item of items){
      const section=el('section');section.append(el('h4',item.title_he),el('p',item.reason_he),el('p',item.limit_he,'layoutGuidanceNote'));
      for(const ref of item.references){
        const a=el('a',ref.label);a.href=ref.href;a.target='_blank';a.rel='noopener noreferrer';section.append(a);
        for(const page of ref.pages){
          const mark=el('a','עמ׳ '+page);mark.href=ref.href+'?page='+page;mark.target='_blank';mark.rel='noopener noreferrer';section.append(' · ',mark);
        }
      }
      contextMenu.append(section);
    }
    if(!contextMenu.childElementCount)contextMenu.append(el('p',anchor?
      'אין כרגע הסבר שמור לקשר בין ההחלטות המוצגות או מסמך נוסף להצגה.':
      'בחרו החלטה כדי לעיין בהקשר שלה.'));
  }
  document.addEventListener('pointerdown',event=>{if(!sources.contains(event.target))sources.open=false;});
  sources.addEventListener('toggle',()=>{
    if(!sources.open)return;
    storyQuestions.open=false;
    const data=JSON.parse(document.getElementById('decision-collection').textContent||'null');
    showDecisionContext(data,timelineContext());
  });
  sources.addEventListener('keydown',event=>{if(event.key==='Escape'){sources.open=false;sources.querySelector('summary')?.focus();}});
  function closeOtherQuestions(target){
    for(const menu of root.querySelectorAll('.layoutGuidanceQuestions[open]'))if(!menu.contains(target))menu.open=false;
  }
  let pressedQuestionMenu=null;
  document.addEventListener('pointerdown',event=>{
    pressedQuestionMenu=event.target.closest('.layoutGuidanceQuestions');
    closeOtherQuestions(event.target);
  });
  for(const type of ['click','pointercancel'])document.addEventListener(type,()=>{pressedQuestionMenu=null;});
  // Safari focuses the containing panel instead of a mouse-clicked button.
  // Keep the menu visible through activation (touch synthesizes mouse focus
  // after pointerup). Only ignore focus falling back to a containing panel;
  // focus entering the answer dialog must still close the question menu.
  document.addEventListener('focusin',event=>closeOtherQuestions(
    pressedQuestionMenu&&event.target.contains(pressedQuestionMenu)?pressedQuestionMenu:event.target));
  document.addEventListener('keydown',event=>{
    pressedQuestionMenu=null;
    if(event.key==='Escape')for(const menu of root.querySelectorAll('.layoutGuidanceQuestions[open]')){
      menu.open=false;menu.querySelector('summary').focus();
    }
  });
  // Map clicks happen inside a different document, so watch focus entering it.
  window.addEventListener('blur',()=>requestAnimationFrame(()=>{
    if(document.activeElement===document.getElementById('layout-govmap'))closeOtherQuestions(document.activeElement);
  }));
  let guidance,collection,collectionText,scheduled=false;
  function bindingMatches(id){
    const b=guidance?.bindings[id],e=collection.episodes.find(x=>x.id===id);
    if(!b||!e||b.municipality_id!==e.municipality_id||b.date!==e.date)return false;
    const text=collection.item_source_passages?.presentation_corrections?.['record:'+id]?.final_text_he||
      collection.item_source_passages?.views?.['record:'+id]?.text_he||collection.hebrew_presentation?.records?.[id]?.summary;
    return b.text_he===text&&JSON.stringify(b.evidence_ids)===JSON.stringify(e.evidence_ids);
  }
  function admitted(item){
    const city=document.getElementById('narrative-municipality').value;
    return item&&item.municipality_id===city&&item.validation_status==='source_reviewed'&&item.record_ids.every(bindingMatches);
  }
  function questionsBlock(item){
    const block=el('details',null,'layoutGuidanceQuestions');block.dataset.guidanceId=item.id;
    const summary=el('summary'),icon=el('span','⌕','layoutQuestionIcon');icon.setAttribute('aria-hidden','true');
    const count=el('span',String(item.questions_he.length),'layoutQuestionCount');count.setAttribute('aria-hidden','true');
    summary.append(icon,el('span','שאלות עניין','layoutGuidanceTitle'),count);block.append(summary);
    const menu=el('div',null,'layoutGuidanceQuestionMenu');
    const list=el('ul',null,'layoutQuestionList');
    list.setAttribute('role','list');
    for(const q of item.questions_he){
      const option=el('button',q,'layoutQuestion layoutGuidanceQuestion');option.type='button';
      if(item.question_ids?.[q])option.dataset.guidanceId=item.question_ids[q];
      // The answer adapter attaches reviewed evidence without changing the
      // original question wording, timeline selection, or source handlers.
      const row=el('li');row.append(option);list.append(row);
    }
    menu.append(list);
    block.append(menu);
    return block;
  }
  function reviewedStory(id){
    // An empty search can leave the renderer's previous scope ID in place.
    // Questions require an actual displayed timeline, not that stale ID.
    if(!timeline.querySelector('.nTimelineEvent'))return null;
    const item=guidance.stories[id];if(!admitted(item))return null;
    const story=collection.topic_graph.scenarios.find(s=>s.id===id);
    if(!story||JSON.stringify(item.event_ids)!==JSON.stringify(story.events.map(e=>e.id)))return null;
    return {item,story};
  }
  function showStoryQuestions(item){
    delete storyQuestions.dataset.residentAnchor;
    const hasQuestions=Boolean(item?.questions_he?.length);
    storyQuestions.hidden=!hasQuestions;
    if(!hasQuestions){storyQuestions.open=false;storyQuestions.replaceChildren();delete storyQuestions.dataset.guidanceId;return;}
    if(storyQuestions.dataset.guidanceId===item.id)return;
    const block=questionsBlock(item);
    block.querySelector('.layoutGuidanceTitle').id='timeline-story-questions-title';
    block.querySelector('.layoutGuidanceQuestionMenu').classList.add('layoutStoryQuestionMenu');
    storyQuestions.open=false;storyQuestions.replaceChildren(...block.childNodes);storyQuestions.dataset.guidanceId=item.id;
  }
  function showResidentQuestions(id,profile){
    const key='resident-guide:'+id;
    if(storyQuestions.dataset.guidanceId===key)return;
    const groups=new Map([['על ההחלטה שנבחרה',profile.direct]]);
    for(const edge of profile.links){
      const label='הקשר בין ההחלטות · '+edge.theme_he;
      const questions=groups.get(label)||[];
      for(const question of edge.questions){
        if(!questions.some(q=>q.question_he===question.question_he))questions.push(question);
      }
      if(questions.length)groups.set(label,questions);
    }
    for(const source of profile.related_documents||[]){
      groups.set('הקשר לפרוטוקול קודם · '+source.theme_he,source.questions);
    }
    for(const source of profile.context_questions||[]){
      groups.set('מסמך נוסף · '+source.theme_he,source.questions);
    }
    const count=[...groups.values()].reduce((sum,items)=>sum+items.length,0);
    if(!count){showStoryQuestions(null);return;}
    const block=questionsBlock({id:key,questions_he:[]});
    block.querySelector('.layoutGuidanceTitle').id='timeline-story-questions-title';
    block.querySelector('.layoutQuestionCount').textContent=count;
    const menu=block.querySelector('.layoutGuidanceQuestionMenu');
    menu.replaceChildren();menu.classList.add('layoutStoryQuestionMenu');
    for(const [label,items] of groups){
      if(!items.length)continue;
      const list=el('ul',null,'layoutQuestionList');
      list.dataset.residentPriority='true';list.setAttribute('aria-label',label);
      for(const q of items){
        const row=el('li'),option=el('button',q.question_he,'layoutQuestion layoutGuidanceQuestion');
        option.type='button';option.dataset.guidanceId=q.guidance_id;
        row.append(option);list.append(row);
      }
      menu.append(list);
    }
    storyQuestions.open=false;storyQuestions.replaceChildren(...block.childNodes);
    storyQuestions.dataset.guidanceId=key;storyQuestions.dataset.residentAnchor=id;storyQuestions.hidden=false;
  }
  function storyOverview({item,story}){
    account.classList.add('layoutStoryOnly');account.classList.remove('layoutEvidenceOnly');
    if(account.querySelector('.layoutStoryGuidance'))return;
    const passages=[...account.querySelectorAll(':scope > .nPassage')];
    const heading=passages[0]?.previousElementSibling;
    for(const passage of passages){
      if(passage.previousElementSibling?.tagName==='H3')passage.previousElementSibling.classList.add('layoutRepeatedChronology');
    }
    const block=el('section',null,'layoutStoryGuidance');block.dataset.guidanceId=item.id;
    block.append(el('h2','מה ניתן ללמוד מההחלטה'),el('p',item.takeaway_he,'layoutStoryTakeaway'));
    const sources=el('details',null,'layoutStorySources');sources.append(el('summary','מקורות הסיפור'));
    // Keep the original source button and its exact event-specific handler.
    for(const passage of passages){
      const source=passage.querySelector('.nSourceButton');if(!source)continue;
      const row=el('div',null,'layoutStorySourceRow');
      const event=story.events.find(e=>e.id===passage.dataset.eventId);
      const record=collection.hebrew_presentation.records[event?.source_episode_id];
      const date=passage.querySelector('.nDate')?.textContent;
      const label=event?.record_kind==='reported_prior_event'?date||'שלב קודם המדווח בפרוטוקול מאוחר':[date,record?.subject||'רישום מקור'].filter(Boolean).join(' · ');
      row.append(el('span',label));row.append(source);sources.append(row);
    }
    block.append(sources);
    (heading||passages[0])?.before(block);
    if(!block.isConnected)account.append(block);
  }
  function sourceURL(id,page){return '/municipalities/api/ui/rag-dashboard/narratives/source/'+encodeURIComponent(id)+'?page='+page;}
  const pagePreview=el('dialog',null,'layoutSourcePreview');pagePreview.id='source-snapshot-dialog';
  const pageTitle=el('h2');pageTitle.id='source-snapshot-title';
  pagePreview.setAttribute('aria-labelledby',pageTitle.id);
  const pageHeader=el('header');
  const pageSource=el('a','למסמך המקור');
  pageSource.target='_blank';pageSource.rel='noopener noreferrer';pageSource.hidden=true;
  const pageClose=el('button','סגירה');pageClose.type='button';pageClose.autofocus=true;
  pageClose.addEventListener('click',()=>pagePreview.close());
  pageHeader.append(pageTitle,pageSource,pageClose);
  const pageBody=el('div',null,'layoutSourcePreviewBody');
  pagePreview.append(pageHeader,pageBody);document.body.append(pagePreview);
  const enlargeIcon='<svg viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="1.7" stroke-linecap="round" stroke-linejoin="round" aria-hidden="true"><path d="M14 3h7v7M21 3l-8 8M10 21H3v-7m0 7 8-8"/></svg>';
  function showSourceSnapshot(snapshot,{label,imageHref,width,height,sourceHref}){
    pageTitle.textContent=label;
    pagePreview.toggleAttribute('data-question-source',Boolean(sourceHref));
    pageSource.hidden=!sourceHref;
    if(sourceHref)pageSource.href=sourceHref;
    else pageSource.removeAttribute('href');
    const status=el('p','טוען את עמוד המקור…');status.setAttribute('role','status');
    const image=el('img');image.alt=pageTitle.textContent;
    if(width && height){image.width=width;image.height=height;}
    image.hidden=true;
    image.addEventListener('load',()=>{image.hidden=false;status.hidden=true;});
    image.addEventListener('error',()=>{status.textContent='עמוד המקור לא נטען. אפשר לפתוח את המסמך בכפתור מקור.';});
    image.src=imageHref;
    pageBody.replaceChildren(status,image);
    snapshot.focus({preventScroll:true});
    pagePreview.showModal();pageBody.scrollTop=0;
  }
  root.showSourceSnapshot=showSourceSnapshot;
  function openSourcePage(snapshot,passage){
    showSourceSnapshot(snapshot,{
      label:snapshot.dataset.previewLabel||'עמוד '+passage.page+' ממסמך המקור',
      imageHref:sourceURL(passage.evidence_id,passage.page),
      width:passage.image_width,height:passage.image_height,sourceHref:snapshot.dataset.originalDocument,
    });
  }
  const isExcerptRegion = region => region.some((value,index) => value !== [0,0,1,1][index]);
  const isExcerpt = p => p.regions?.some(isExcerptRegion);
  // The same decision is rendered in several panels, including collapsed
  // drawers. Only request its PDF pages as their controls approach the
  // viewport. Explicit question previews and the zoom action stay immediate.
  const pendingImages=new Map();
  const nearPage=typeof IntersectionObserver==='function'&&new IntersectionObserver(entries=>{
    for(const {target,isIntersecting} of entries){
      if(!isIntersecting||!target.isConnected)continue;
      nearPage.unobserve(target);
      pendingImages.get(target)?.();
      pendingImages.delete(target);
    }
  },{rootMargin:'240px'});
  function evidenceBlock(view,defer=false,summary=''){
    function load(button,request){
      if(!defer||!nearPage)return request();
      pendingImages.set(button,request);
      nearPage.observe(button);
    }
    const box=el('section',null,'layoutInlineEvidence');box.dataset.viewId=view.id;
    box.append(el('h3','הקטעים התומכים במקור'));
    if(view.uncertainty_he&&!collection.item_source_passages?.presentation_corrections?.[view.id]){
      box.append(el('p',view.uncertainty_he,'layoutGuidanceNote'));
    }
    if(view.missing_fragments_he?.length){
      box.append(el('p','המקור תומך רק בחלק מהניסוח: '+view.missing_fragments_he.join(' '),'layoutGuidanceNote'));
    }
    const passages=view.passages.filter(p=>p.image_width&&p.image_height&&p.regions?.length)
      .sort((a,b)=>Number(isExcerpt(b))-Number(isExcerpt(a)));
    // A highlight locates an image. The excerpt can belong to the whole
    // decision or to individual passages, even when the view repeats its summary.
    if(view.id&&!passages.some(p=>p.quote_he?.trim())){
      const text=view.text_he?.trim();
      if(view.coverage==='supported'&&text&&text!==summary.trim()){
        box.append(el('blockquote',text,'layoutSourceQuote'));
      }else{
        box.append(el('p','אין ציטוט זמין. אפשר להגדיל את עמודי המקור לקריאה.','nMuted'));
      }
    }
    for(const passage of passages){
      const fullPage=passage.regions.length===1&&passage.regions[0].every((value,i)=>value===[0,0,1,1][i]);
      const section=el('section',null,'layoutInlinePassage');section.dataset.evidenceId=passage.evidence_id;section.dataset.page=passage.page;
      section.append(el('small','עמוד '+passage.page+(fullPage?' · עמוד מקור תומך':' · סימון הקטע התומך')));
      if(passage.quote_he?.trim())section.append(el('blockquote',passage.quote_he,'layoutSourceQuote'));
      if (fullPage) {
        const snapshot=el('button',null,'layoutSnapshotZoom');
        snapshot.type='button';
        snapshot.setAttribute('aria-label','הגדלת עמוד '+passage.page+' ממסמך המקור');
        snapshot.setAttribute('aria-haspopup','dialog');
        snapshot.addEventListener('click',()=>openSourcePage(snapshot,passage));
        const image=el('img');image.className='nEvidenceCrop';
        image.alt='עמוד '+passage.page+' במסמך המקור';
        image.width=passage.image_width;image.height=passage.image_height;
        const status=el('span','טוען את עמוד המקור…','layoutGuidanceNote');
        image.addEventListener('load',()=>{status.hidden=true;});
        image.addEventListener('error',()=>{image.hidden=true;status.textContent='פתיחת עמוד המקור';});
        snapshot.append(status,image);
        load(snapshot,()=>{image.src=sourceURL(passage.evidence_id,passage.page);});
        section.append(snapshot);box.append(section);continue;
      }
      const groups=[];
      for(const rect of [...passage.regions].sort((a,b)=>a[1]-b[1])){
        const previous=groups.at(-1);
        if(previous&&rect[1]-Math.max(...previous.map(r=>r[3]))<.035)previous.push(rect);else groups.push([rect]);
      }
      for(const rectangles of groups){
        // Reuse the reviewed rectangles over the unchanged source raster.
        const ns='http://www.w3.org/2000/svg',width=passage.image_width,height=passage.image_height;
        const left=Math.max(0,Math.min(...rectangles.map(r=>r[0]))-.025),top=Math.max(0,Math.min(...rectangles.map(r=>r[1]))-.018);
        const right=Math.min(1,Math.max(...rectangles.map(r=>r[2]))+.025),bottom=Math.min(1,Math.max(...rectangles.map(r=>r[3]))+.018);
        const svg=document.createElementNS(ns,'svg');svg.classList.add('nEvidenceCrop');svg.dataset.loaded='false';
        svg.setAttribute('viewBox',`${left*width} ${top*height} ${(right-left)*width} ${(bottom-top)*height}`);
        svg.setAttribute('aria-hidden','true');
        const snapshot=el('button',null,'layoutSnapshotZoom');snapshot.type='button';snapshot.disabled=true;
        snapshot.setAttribute('aria-label','הגדלת עמוד '+passage.page+' ממסמך המקור');
        snapshot.setAttribute('aria-haspopup','dialog');snapshot.setAttribute('aria-controls',pagePreview.id);
        const icon=el('span',null,'layoutSnapshotIcon');icon.innerHTML=enlargeIcon;
        snapshot.append(svg,icon);
        snapshot.addEventListener('click',()=>openSourcePage(snapshot,passage));
        const raster=document.createElementNS(ns,'image');
        raster.addEventListener('load',()=>{svg.dataset.loaded='true';snapshot.disabled=false;});
        raster.addEventListener('error',()=>{snapshot.hidden=true;section.append(el('p','קטע המקור לא נטען. אפשר לפתוח אותו בכפתור מקור.','layoutGuidanceNote'));});
        load(snapshot,()=>raster.setAttribute('href',sourceURL(passage.evidence_id,passage.page)));
        raster.setAttribute('width',width);raster.setAttribute('height',height);svg.append(raster);
        for(const [x0,y0,x1,y1]of fullPage?[]:rectangles){
          const mark=document.createElementNS(ns,'rect');
          for(const [key,value]of Object.entries({x:x0*width,y:y0*height,width:(x1-x0)*width,height:(y1-y0)*height}))mark.setAttribute(key,value);
          mark.setAttribute('fill','#ffd84d');mark.setAttribute('fill-opacity','.26');mark.setAttribute('stroke','#b38300');mark.setAttribute('stroke-width','1.1');svg.append(mark);
        }
        section.append(snapshot);
      }
      box.append(section);
    }
    return box.querySelector('.layoutInlinePassage')?box:null;
  }
  root.questionEvidenceSnapshot=(record,sha,pages,source)=>{
    const view=collection?.item_source_passages?.views?.['record:'+record];
    if(view?.episode_id!==record)return null;
    const sourceIds=new Set(collection.evidence.filter(item=>item.document_sha256===sha).map(item=>item.id));
    const matches=view.passages.filter(p=>sourceIds.has(p.evidence_id) && pages.includes(p.page));
    const passage=matches.find(isExcerpt)||matches.find(p=>p.page===pages[0]);
    if(!passage)return null;
    const cropped=isExcerpt(passage);
    const preview=cropped?{...passage,regions:[passage.regions.find(isExcerptRegion)]}:passage;
    const button=evidenceBlock({passages:[preview]})?.querySelector('.layoutSnapshotZoom');
    if(!button)return null;
    const label=source.title+' · עמ׳ '+passage.page;
    button.dataset.previewLabel=label;
    button.dataset.originalDocument=source.pageHref(passage.page);
    button.setAttribute('aria-label','הגדלת מקור · '+label);
    return {button,page:passage.page};
  };
  function recordEvidence(panel,id){
    const passage=panel.querySelector('.nPassage');
    const sourceButton=passage?.querySelector('.nDecisionRow .nSourceButton');
    const city=document.getElementById('narrative-municipality').value;
    if(!sourceButton||sourceButton.dataset.episodeId!==id||passage.dataset.municipalityId!==city)return;
    // The source button identifies the exact reviewed record or historical event.
    // Its pages can be displayed independently of reviewed question guidance.
    const viewId=sourceButton.dataset.sourceViewId;
    const prior=viewId?.startsWith('event:');
    const view=collection.item_source_passages?.views?.[viewId];
    let source=passage.querySelector('.layoutInlineEvidence');
    if(source && source.dataset.viewId!==viewId){source.remove();source=null;}
    if(!source&&view?.episode_id===id&&view.passages?.length){
      const row=sourceButton.closest('.nDecisionRow');
      source=evidenceBlock(view,true,row.querySelector('p')?.textContent);
      if(source){
        if(prior)source.prepend(el('p','השלב המוקדם מדווח בפרוטוקול מאוחר; המקור המוקדם אינו מוצג כאן.','layoutGuidanceNote'));
        row.before(source);
        const heading=panel.querySelector(':scope > h1');if(heading)heading.textContent='תימוכין במקור להחלטה';
        const oldHeading=passage.previousElementSibling;
        if(oldHeading?.tagName==='H3')oldHeading.classList.add('layoutRepeatedChronology');
      }
    }
    if(source)panel.classList.add('layoutEvidenceOnly');
  }
  function render(){
    scheduled=false;if(root.dataset.loaded!=='true')return;
    // Timeline mutations need the current collection, not another parse
    // of the whole municipality on every render.
    const text=document.getElementById('decision-collection').textContent;
    if(text!==collectionText){collection=JSON.parse(text);collectionText=text;}
    if(!collection)return;
    observer.disconnect();
    // The original renderer reuses these containers for records, connections
    // and profiles. Styling from a previous story must not hide those views.
    account.classList.remove('layoutStoryOnly','layoutEvidenceOnly');
    detail.classList.remove('layoutEvidenceOnly');
    const context=timelineContext();
    const {scope,cards,anchor}=context;
    const story=guidance&&scope.startsWith('history:')?reviewedStory(scope.slice(8)):null;
    if(guidance){
      const profile=collection.resident_decision_context?.[anchor];
      if(story)showStoryQuestions(story.item);
      else if(profile&&admitted(guidance.records[anchor]))showResidentQuestions(anchor,profile);
      else if(cards.length&&admitted(guidance.records[anchor]))showStoryQuestions(guidance.records[anchor]);
      else showStoryQuestions(null);
    }
    if(sources.open)showDecisionContext(collection,context);
    if(story)storyOverview(story);
    else if(scope.startsWith('record:'))recordEvidence(account,scope.slice(7));
    if(!detail.hidden&&detail.dataset.episodeId)recordEvidence(detail,detail.dataset.episodeId);
    for(const button of pendingImages.keys()){
      if(button.isConnected)continue;
      nearPage.unobserve(button);
      pendingImages.delete(button);
    }
    observe();
  }
  function schedule(){if(!scheduled){scheduled=true;requestAnimationFrame(render);}}
  const observer=new MutationObserver(schedule);
  function observe(){
    for(const node of [account,detail,timeline])observer.observe(node,{childList:true,subtree:true});
    observer.observe(root,{attributes:true,attributeFilter:['data-loaded']});
  }
  observe();schedule();
  fetch('/citizen-guidance.json',{cache:'no-store'}).then(r=>{if(!r.ok)throw Error('guidance');return r.json();}).then(value=>{
    if(value.status!=='source_reviewed')return;guidance=value;root.dataset.citizenGuidance='ready';schedule();
  }).catch(()=>{root.dataset.citizenGuidance='unavailable';});
})();
