/* Resident questions select the right-panel card and open its answer in this
   dialog. Questions inside the reading pane also use this answer renderer. */
(() => {
  'use strict';
  const root=document.getElementById('rag-dashboard');if(!root)return;
  const node=(tag,text,cls)=>{const n=document.createElement(tag);if(text)n.textContent=text;if(cls)n.className=cls;return n;};
  const sourceLabels={official_protocol:'פרוטוקול רשמי',official_other:'פרסום רשמי נוסף',nonofficial:'מקור לא רשמי'};
  const confidences={high:'גבוה',medium:'בינוני',low:'נמוך',unassessed:'לא ניתן להעריך'};
  const priorityLabels={1:'המסמך הנבחר',2:'מסמכים נוספים של אותה רשות',3:'מקורות ברשת',4:'פרשנות והבנה'};
  let data=null,failed=false,scheduled=false,returnTo=null,activeCity='',collection=null;
  let questionIndex=new Map(),recordIndex=new Map(),supportIndex=new Map();
  const modal=node('dialog',null,'qaDialog');modal.id='question-answer-dialog';modal.dir='rtl';
  modal.setAttribute('aria-labelledby','qa-title');document.body.append(modal);
  const close=node('button','סגירה','qaClose');close.type='button';close.setAttribute('aria-label','סגירת התשובה');
  const content=node('div',null,'qaContent');modal.append(close,content);
  const alternateClick=event=>event.button!==0||event.metaKey||event.ctrlKey||event.shiftKey||event.altKey;
  close.addEventListener('click',()=>modal.close());
  modal.addEventListener('click',event=>{
    const decision=event.target.closest('a[data-record-id]');
    if(decision&&returnTo?.closest('.layoutQuestions')&&!alternateClick(event)&&
       root.selectQuestionDecision?.(decision.dataset.recordId)){
      event.preventDefault();
      modal.close();
    }else if(event.target===modal){
      const r=modal.getBoundingClientRect();
      if(event.clientX<r.left||event.clientX>r.right||event.clientY<r.top||event.clientY>r.bottom)modal.close();
    }
  });
  modal.addEventListener('keydown',event=>{if(event.key==='Escape')event.stopPropagation();});
  modal.addEventListener('close',()=>{
    if(modal.open)return;
    window.dispatchEvent(new CustomEvent('research-guidance-map',{detail:null}));
    if(returnTo?.isConnected){
      const residentMenu=returnTo.closest('.layoutQuestions');
      if(residentMenu){
        const target=returnTo.dataset.recordId?document.getElementById('narrative-reading'):residentMenu.querySelector('summary');
        target?.focus({preventScroll:true});
      }else{
        const menu=returnTo.closest('details');if(menu)menu.open=true;returnTo.focus();
      }
    }
    returnTo=null;
  });
  function link(label,href,cls){
    const a=node('a',label,cls);a.href=href;a.target='_blank';a.rel='noopener noreferrer';return a;
  }
  function entryFor(button){
    const owner=button.closest('[data-guidance-id]');
    const q=button.dataset.answerQuestion||button.textContent.trim();
    const city=document.getElementById('narrative-municipality').value;
    const entry=questionIndex.get((owner?.dataset.guidanceId||'')+'\u0000'+q);
    return boundEntry(entry,city,button.closest('[data-resident-anchor]')?.dataset.residentAnchor);
  }
  function loadRecords(){
    if(!collection){
      const loaded=JSON.parse(document.getElementById('decision-collection').textContent);
      if(!loaded?.episodes)return false;
      collection=loaded;recordIndex=new Map(collection.episodes.map(x=>[x.id,x]));
      supportIndex=new Map((collection.research_context_records||[])
        .filter(x=>x.decision_eligibility==='supporting_context').map(x=>[x.id,x]));
    }
    return true;
  }
  function boundEntry(entry,city,anchor){
    if(!entry||entry.municipality_id!==city||!loadRecords())return null;
    // Existing guidance performs its own exact source admission. Also prevent
    // a stale answer from being attached after any bound decision changes.
    for(const [rid,b] of Object.entries(entry.bindings||{})){
      // A historical answer can cite a reviewed supporting document as well as
      // a decision. Validate both passages; only active cards are link targets.
      const record=recordIndex.get(rid)||(collection.resident_question_research?.cities?.includes(city)&&supportIndex.get(rid));
      if(!record)return null;
      const text=collection.item_source_passages?.presentation_corrections?.['record:'+rid]?.final_text_he||collection.item_source_passages?.views?.['record:'+rid]?.text_he||collection.hebrew_presentation?.records?.[rid]?.summary;
      if(record.municipality_id!==b.municipality_id||record.date!==b.date||text!==b.text_he||JSON.stringify(record.evidence_ids)!==JSON.stringify(b.evidence_ids))return null;
    }
    return anchor?{...entry,resident_anchor:anchor}:entry;
  }
  function answerFor(entry){
    const answer=data?.answers?.[entry?.answer_id];
    return answer?.validation_status==='independently_reviewed'?answer:null;
  }
  function presentation(answer){
    if(!answer)return {kind:'pending',label:failed?'התשובות אינן זמינות':'טרם הושלם בירור',rank:6};
    if(data?.source_priority&&answer.answerability==='unknown')return {kind:'open',label:'התשובה אינה ידועה מהמקורות שנבדקו',rank:5};
    if(answer.answerability==='search_incomplete')return {kind:'open',label:'המידע שנבדק אינו מספיק',rank:5};
    if(answer.answerability==='not_found')return {kind:'open',label:'לא נמצאה תשובה בחיפוש',rank:5};
    if(answer.basis==='nonofficial')return {kind:'nonofficial',label:(answer.answerability==='full'?'יש תשובה':'תשובה חלקית')+' · מקור לא רשמי',rank:3};
    if(answer.basis==='inference')return {kind:'inference',label:'הסקה · אינה עובדה מאומתת',rank:4};
    if(answer.basis==='mixed')return {kind:'nonofficial',label:(answer.answerability==='full'?'תשובה':'תשובה חלקית')+' · מקורות מסוגים שונים',rank:3};
    return answer.answerability==='full'?{kind:'official',label:'יש תשובה · מקור רשמי',rank:0}:{kind:'partial',label:'תשובה חלקית · מקור רשמי',rank:1};
  }
  function currentDocuments(entry){
    const identities=data?.document_identities||{};
    let ids=entry?.record_ids||[];
    if(entry?.resident_anchor)ids=[entry.resident_anchor];
    else if(entry?.kind==='records')ids=[entry.guidance_id.slice('record:'.length)];
    else {
      const selected=document.querySelector('#narrative-timeline-detail:not([hidden])')?.dataset.episodeId;
      // A story can span several protocols. Use its visibly selected record,
      // otherwise its latest bound record; never call every document current.
      if(selected&&ids.includes(selected))ids=[selected];
      else ids=[...ids].sort((a,b)=>(identities[b]?.date||'').localeCompare(identities[a]?.date||'')).slice(0,1);
    }
    return new Set(ids.flatMap(id=>identities[id]?.sha256||[]));
  }
  function sourceTier(ref,entry){
    const source=data?.sources?.[ref.source_id];if(!source)return 3;
    if(currentDocuments(entry).has(source.sha256))return 1;
    if(entry?.civic_research?.cite_parts && source.municipality_id===entry.municipality_id && source.publisher_scope==='municipal')return 2;
    const hosts=new Set(Object.values(data?.document_identities||{}).filter(x=>x.municipality_id===entry?.municipality_id).flatMap(x=>x.hosts));
    if(source.municipality_id===entry?.municipality_id&&source.authority!=='nonofficial'&&hosts.has(source.publisher_host))return 2;
    return 3;
  }
  function answerParts(answer,entry){
    const hasReviewedExplanation=data?.source_priority&&answer?.answerability==='unknown';
    if(!answer?.answer_he||(!['full','partial'].includes(answer.answerability)&&!hasReviewedExplanation))return [];
    const parts=answer.parts?.length?answer.parts:[{text_he:answer.answer_he,sources:answer.sources||[],basis:answer.basis}];
    return parts.map(part=>({...part,tier:part.basis==='interpretation'||part.basis==='inference'||answer.basis==='inference'?4:
      Math.max(...(part.sources||[]).map(ref=>sourceTier(ref,entry)),3*(part.sources?.length?0:1))})).sort((a,b)=>a.tier-b.tier);
  }
  function priorityRank(answer,entry){
    if(!answer||!['full','partial'].includes(answer.answerability)||!answer.answer_he)return 90;
    const tier=Math.max(...answerParts(answer,entry).map(p=>p.tier));
    if(tier===4)return 24;
    return (answer.answerability==='full'?0:10)+tier;
  }
  function showSearch(entry,answer){
    const details=node('details',null,'qaSearch');details.append(node('summary','מה נבדק ומה עדיין חסר'));
    if(entry?.local_search){
      details.append(node('p','בוצע חיפוש במאגר המקומי של הרשות. נמצאו '+entry.local_search.candidate_pages+' עמודים מועמדים; התאמה בחיפוש אינה הוכחה לתשובה.'));
      if(entry.local_search.candidate_pages>=entry.local_search.hit_limit)details.append(node('p','הוצגו '+entry.local_search.hit_limit+' ההתאמות המובילות. אין זה עיון ממצה בכל עמודי המאגר.'));
      const coverage=entry.local_search.coverage||data?.archive_coverage?.[entry.municipality_id];
      if(coverage?.documents)details.append(node('p','כיסוי האוסף המקומי לרשות: '+coverage.documents+' מסמכים, '+coverage.indexed_pages+' עמודים עם טקסט לחיפוש מתוך '+coverage.pages+'.'));
    }else details.append(node('p',entry?.evidence_selection==='question_created_from_reviewed_source'?'השאלה נוסחה מתוך קטעי מקור שנבדקו. אין בכך טענה לחיפוש ממצה בכל המאגר.':'אין לשאלה זו רישום של חיפוש שהושלם.'));
    if(data?.source_priority&&entry?.research_search){
      const search=entry.research_search;
      details.append(node('p','בוצע חיפוש Brave ב־'+search.as_of+': '+search.successful_queries+' שאילתות הושלמו, '+search.result_count+' תוצאות חיפוש נשמרו. תוצאת חיפוש אינה מקור מאומת לתשובה.'));
      if(search.failed_queries)details.append(node('p',search.failed_queries+' שאילתות לא הושלמו; אין להסיק מכך שאין מידע.'));
      const list=node('ul');for(const q of search.queries||[])list.append(node('li',q));
      details.append(list);
      if(search.answer_review==='no_additional_answer_admitted')details.append(node('p','לא נוספה תשובה מאומתת בסבב זה. תוצאות שלא נבדקו מול המקור אינן מוצגות כעובדות.'));
    }else if(answer?.web_search_queries?.length){
      const list=node('ul');for(const q of answer.web_search_queries)list.append(node('li',q));
      details.append(node('p','שאילתות שנבדקו בחיפוש הרשת הזמין:'),list);
    }else details.append(node('p',entry?.evidence_selection==='question_created_from_reviewed_source'?'התשובה מבוססת על המסמכים המצוינים; לא נדרש מקור רשת נוסף כדי לענות על הנוסח המצומצם הזה.':'בדיקת מקורות הרשת לשאלה זו טרם הושלמה.'));
    if(data?.source_priority)details.append(node('p','מוצגות תשובות ובדיקות מקורות שמורות; פתיחת השאלה אינה מפעילה חיפוש רשת חדש.'));
    else if(data?.search_status?.google==='blocked')details.append(node('p','Google חסם את החיפוש האוטומטי. אין להסיק מכך שלא קיים מקור נוסף.'));
    details.append(node('p','החיפוש מוגבל למסמכים נגישים ולתוכן שניתן לאנדקס. רמת הביטחון היא הערכת תמיכת המקורות, ולא הסתברות סטטיסטית.'));
    return details;
  }
  function reviewDate(entry){
    // Research batches carry their own evidence-check date. The ordinary
    // website keeps its existing date; newer research must not inherit it.
    return entry?.evidence_checked_on||(data?.source_priority&&entry?.research_search?.as_of)||data.as_of;
  }
  function decisionItemMode(){
    return collection?.resident_question_research?.cities?.includes(activeCity)===true;
  }
  function availableDecisions(entry,button){
    if(entry?.civic_routing?.kind==='source_only')return new Set();
    // A menu publishes its own reviewed routes. In a guidance modal, a
    // record must have survived the individual source-binding check.
    const choices=button?.dataset.recordChoices;
    const ids=choices!==undefined?JSON.parse(choices):(entry?.record_ids||[]).filter(id=>entry.bindings?.[id]);
    return new Set(ids.filter(id=>recordIndex.get(id)?.municipality_id===activeCity));
  }
  function appendDecisionLinks(container,remaining,ids,available=remaining){
    if(!remaining)return;
    const choices=[...new Set(ids??remaining)].filter(id=>available.has(id));
    if(!choices.length)return;
    const section=node('section',null,'qaDecisionChoices');
    section.append(node('h3',choices.length===1?'החלטה לעיון':'החלטות לעיון בנושא'));
    for(const id of choices){
      const record=recordIndex.get(id);
      const title=collection.hebrew_presentation?.records?.[id]?.subject||record.subject;
      const a=node('a',[title,record.date].filter(Boolean).join(' · '));
      a.dataset.recordId=id;
      a.href='/?'+new URLSearchParams({research:'1',municipality:record.municipality_id,view:'records',record:id});
      a.target='_top';
      const line=node('p');line.append(a);section.append(line);
      remaining.delete(id);
    }
    container.append(section);
  }
  function sourceCitation(ref){
    const source=data.sources[ref.source_id];
    if(!source)return '';
    const pages=ref.pages?.length?(source.page_label_he||'עמ׳')+' '+ref.pages.join(', '):'';
    return [source.title_he,pages].filter(Boolean).join(' · ');
  }
  function sourceSection(refs,title,entry){
    const section=node('section',null,'qaSources');section.append(node('h3',title));
    for(const ref of refs||[]){
      const source=data.sources[ref.source_id];if(!source)continue;
      const row=node('article',null,'qaSource');row.dataset.authority=source.authority;
      const local=source.local_href||'/question-answer-source/'+encodeURIComponent(source.id);
      if(ref.pages?.length)row.dataset.questionPreview=JSON.stringify({
        title:source.title_he,sha:source.sha256,pages:ref.pages,localHref:local,
      });
      const meta=node('p',null,'qaSourceMeta');meta.append(node('span',sourceLabels[source.authority]||'מקור','qaSourceAuthority'));
      if(data?.source_priority&&entry)meta.append(node('span','מקור התשובה: '+priorityLabels[sourceTier(ref,entry)],'qaSourcePriority'));
      if(source.date)meta.append(node('span',(source.date_label_he||'תאריך המקור')+': '+source.date));
      else meta.append(node('span','תאריך המקור לא אומת · נבדק ב־'+reviewDate(entry)));
      if(source.issued_date&&source.issued_date!==source.date)meta.append(node('span','תאריך המסמך: '+source.issued_date));
      if(decisionItemMode()){
        row.append(meta,node('p',sourceCitation(ref)));
      }else{
        row.append(meta,link(source.title_he,source.url||local));
        const pages=node('div',null,'qaPages');
        pages.append(link('עותק המקור שנבדק',local));
        for(const p of ref.pages||[])pages.append(link((source.page_label_he||'עמוד')+' '+p,local+'?page='+p));
        row.append(pages);
      }
      if(ref.note_he)row.append(node('p',ref.note_he));section.append(row);
    }
    return section;
  }
  function prioritizedAnswer(answer,entry,decisions,inlineLinks){
    const box=node('section',null,'qaPriorityAnswer');
    // A decision can support more than one independently published answer item.
    const available=inlineLinks&&decisions?new Set(decisions):decisions;
    const questionLinks=document.createDocumentFragment();
    if(entry?.civic_research){
      const parts=entry.civic_routing&&answer.parts?.length?answer.parts:[{text_he:answer.answer_he}];
      for(const part of parts){
        box.append(node('p',part.text_he,'qaAnswer'));
        if(decisions){
          appendDecisionLinks(box,decisions,part.records||[],available);
          if(entry.civic_research.cite_parts){
            const citations=(part.sources||[]).map(sourceCitation).filter(Boolean);
            if(citations.length){
              const names=node('p',citations.join(' / '),'qaReviewNote');
              names.setAttribute('aria-label','מקורות לפסקה');box.append(names);
            }
          }
        }else if(entry.civic_research.cite_parts){
          const references=node('div',null,'qaPages');
          references.setAttribute('aria-label','מקורות לפסקה');
          for(const ref of part.sources||[]){
            const source=data.sources[ref.source_id];
            if(!source)continue;
            const pages=ref.pages||[];
            references.append(link(source.title_he,source.url||source.local_href));
            for(const page of pages){
              references.append(link('עמ׳ '+page,source.local_href+'?page='+page));
            }
          }
          if(references.childElementCount)box.append(references);
        }
      }
      appendDecisionLinks(inlineLinks&&parts.length>1?questionLinks:box,decisions);
      box.prepend(questionLinks);
      if(answer.hypothesis_he){
        const hypothesis=node('section',null,'qaPrioritySection');
        hypothesis.dataset.answerRole='hypothesis';
        hypothesis.append(node('h3','השערה לבדיקה'),node('p',answer.hypothesis_he,'qaAnswer'));
        if(answer.hypothesis_test_he)
          hypothesis.append(node('h4','איך אפשר לבדוק?'),node('p',answer.hypothesis_test_he));
        box.append(hypothesis);
      }
      for(const tier of [1,2,3,4]){
        const refs=answer.sources.filter(ref=>sourceTier(ref,entry)===tier);
        if(!refs.length)continue;
        const group=node('section',null,'qaPrioritySection');group.dataset.sourceTier=tier;
        group.append(sourceSection(refs,priorityLabels[tier],entry));box.append(group);
      }
      return box;
    }
    if(!inlineLinks)appendDecisionLinks(box,decisions);
    if(answer.answerability==='unknown')box.append(node('p','התשובה המבוקשת עדיין אינה ידועה. המידע להלן מסביר מה נמצא במקורות ומה אינו מוכרע בהם.','qaNoAnswer'));
    box.append(node('p','סדר המקורות: המסמך הנבחר ← מסמכי אותה רשות ← רשת ← פרשנות.','qaReviewNote'));
    if(entry?.kind==='stories'&&!document.querySelector('#narrative-timeline-detail:not([hidden])')?.dataset.episodeId)
      box.append(node('p','ללא בחירת רשומה מסוימת, העדיפות הראשונה היא למסמך המאוחר בסיפור.','qaReviewNote'));
    const parts=answerParts(answer,entry);
    for(const tier of [1,2,3,4]){
      const selected=parts.filter(p=>p.tier===tier);
      // Only display levels actually used. Missing levels are not evidence
      // that no answer exists elsewhere, or that a web search was performed.
      if(!selected.length)continue;
      const section=node('section',null,'qaPrioritySection');section.dataset.sourceTier=tier;
      section.append(node('h3',tier+'. '+priorityLabels[tier]));
      if(tier===4)section.append(node('p','פרשנות בלבד — אינה עובדה שנקבעה במסמכים.','qaState qaState-inference'));
      for(const part of selected){
        if(part.prompt_he)section.append(node('h4',part.prompt_he));
        section.append(node('p',part.text_he,'qaAnswer'));
        if(inlineLinks)appendDecisionLinks(section,decisions,part.records??(parts.length===1?decisions:[]),available);
        const levels=new Set((part.sources||[]).map(ref=>sourceTier(ref,entry)));
        if(levels.size>1)section.append(node('p','הקטע משלב מקורות מכמה רמות; אין לייחס את כולו למסמך הנבחר בלבד.','qaReviewNote'));
        if(part.sources?.length)section.append(sourceSection([...part.sources].sort((a,b)=>sourceTier(a,entry)-sourceTier(b,entry)),tier===4?'מסמכי רקע לפרשנות — אינם מוכיחים אותה':'המקורות לקטע זה',entry));
      }
      box.append(section);
    }
    if(!parts.length){
      box.append(node('p','טרם נמצאה כאן תשובה בדוקה לשאלה. אין להסיק מכך שאין תשובה במסמכים אחרים.','qaNoAnswer'));
      if(answer.sources?.length)box.append(sourceSection(answer.sources,'מקורות שנבדקו — אינם מכריעים בשאלה',entry));
    }
    if(inlineLinks){appendDecisionLinks(questionLinks,decisions);box.prepend(questionLinks);}
    return box;
  }
  function openAnswer(button,linkedEntry){
    const focusedControl=modal.open&&returnTo===button&&modal.contains(document.activeElement)&&!content.contains(document.activeElement);
    const entry=linkedEntry||entryFor(button),answer=answerFor(entry),status=presentation(answer);
    const residentMenu=button?.closest('.layoutQuestions');
    returnTo=button||(entry?.civic_research&&root.querySelector('.layoutQuestions > summary'))||document.getElementById('ask-question');
    activeCity=document.getElementById('narrative-municipality').value;
    const decisions=loadRecords()&&decisionItemMode()?availableDecisions(entry,button):null;
    const hasDecision=Boolean(decisions?.size);
    const loading=!data&&!failed;
    content.replaceChildren();modal.dataset.answerState=loading?'loading':status.kind;
    const title=node('h2',linkedEntry?.question_he||button.dataset.answerQuestion||button.textContent.trim());title.id='qa-title';
    if(residentMenu)root.layoutSearch.selectResidentQuestion(title.textContent);
    else root.layoutSearch?.selectMatch?.(title.textContent);
    content.append(title);
    if(decisions&&!hasDecision&&!loading)content.append(node('p','לשאלה זו עדיין אין פריט החלטה מקושר באתר.','qaReviewNote'));
    if(loading){
      const message=node('p','טוען את התשובה…','qaAnswer');message.setAttribute('role','status');content.append(message);
    }else if(answer){
      if(data?.source_priority)content.append(prioritizedAnswer(answer,entry,decisions,Boolean(residentMenu)));
      else if(answer.answer_he)content.append(node('p',answer.answer_he,'qaAnswer'));
      else content.append(node('p','המקורות שנבדקו עדיין אינם מספקים תשובה לשאלה זו.','qaNoAnswer'));
      // Keep the answer and its evidence ahead of review details. The page
      // itself contains only question links; metadata belongs in this dialog.
      if(!data?.source_priority&&answer.sources?.length)content.append(sourceSection(answer.sources,answer.answerability==='search_incomplete'?'מקורות שנבדקו — אינם מכריעים בשאלה':answer.basis==='inference'?'מקורות הרקע להצעה':'המקורות לתשובה'));
      const metadata=node('section',null,'qaMetadata');
      metadata.append(node('h3','שלמות התשובה ורמת הביטחון'),node('p',status.label,'qaState qaState-'+status.kind));
      if(answer.missing_he){const box=node('section',null,'qaLimits');box.append(node('h3',answer.answerability==='full'?'גבולות התשובה':'מה עדיין לא ידוע'),node('p',answer.missing_he));metadata.append(box);}
      const confidence=node('div',null,'qaConfidence');
      confidence.append(node('strong','ביטחון בתשובה: '+(confidences[answer.confidence]||confidences.unassessed)),node('p',answer.confidence_reason_he));metadata.append(confidence);content.append(metadata);
      // Background never promotes an insufficient answer to an official one.
      if(answer.context_he){
        const context=node('details',null,'qaSearch');context.append(node('summary','רקע קשור — אינו תשובה לשאלה'),node('p',answer.context_he));
        if(answer.context_sources?.length)context.append(sourceSection(answer.context_sources,'מקורות הרקע',entry));
        content.append(context);
      }
      content.append(node('p','נבדק ב־'+reviewDate(entry)+' · בדיקת מקורות עצמאית באמצעות בינה מלאכותית, ללא אימות אנושי.','qaReviewNote'));
    }else{
      content.append(node('p',failed?'קובץ התשובות לא נטען. אפשר לסגור ולרענן את העמוד.':'טרם הושלמה בדיקת מקורות לשאלה זו. היא אינה מסומנת כבלתי ניתנת למענה, ולא תוצג תשובה משוערת כאילו הייתה עובדה.','qaAnswer'));
      content.append(node('p',status.label,'qaState qaState-'+status.kind));
      content.append(node('p','ביטחון בתשובה: לא ניתן להעריך.','qaConfidence'));
    }
    if(!loading)appendDecisionLinks(content,decisions);
    if(entry?.civic_research){
      const research=node('section',null,'qaMetadata'),ctx=entry.civic_research;
      research.append(node('h3','למה השאלה נבחרה למחקר התושבים'),node('p',ctx.why_he));
      for(const source of ctx.demand_sources)research.append(decisions?node('p',source.label_he):link(source.label_he,source.url));
      const hasRoutes=decisions||button?.dataset.recordChoices!==undefined||entry.civic_routing;
      const ids=hasRoutes?[]:entry.record_ids.includes(entry.resident_anchor)?[entry.resident_anchor]:entry.record_ids;
      for(const id of ids){
        const record=recordIndex.get(id);
        if(record?.municipality_id!==entry.municipality_id)continue;
        const title=collection.hebrew_presentation?.records?.[id]?.subject||record.subject;
        const decision=node('a',ids.length===1?'לעיון בהחלטה, במפה ובציר הזמן':title);
        decision.dataset.recordId=id;
        decision.href='/municipalities/ask?'+new URLSearchParams({research:'1',municipality:entry.municipality_id,view:'records',record:id,search_label:entry.question_he});
        const routeLine=node('p');routeLine.append(decision);research.append(routeLine);
      }
      content.append(research);
    }
    // The initially opened card is a starting point for a comparison. Keep
    // each published same-city choice reachable from this question's answer.
    const choiceIds=button?.dataset.recordChoices!==undefined?JSON.parse(button.dataset.recordChoices):entry?.civic_routing?entry.record_ids:null;
    if(!decisions&&choiceIds?.length&&loadRecords()){
      const routes=node('section',null,'qaMetadata qaDecisionChoices');
      routes.append(node('h3',choiceIds.length===1?'החלטה לעיון':'החלטות לעיון בנושא'));
      for(const id of choiceIds){
        const record=recordIndex.get(id);
        if(record?.municipality_id!==activeCity)continue;
        const title=collection.hebrew_presentation?.records?.[id]?.subject||record.subject;
        const target=node('a',choiceIds.length===1?'לעיון בהחלטה, במפה ובציר הזמן':title+(record.date?' · '+record.date:''));
        target.href='/municipalities/ask?'+new URLSearchParams({research:'1',municipality:activeCity,view:'records',record:id});
        target.dataset.recordId=id;
        const line=node('p');line.append(target);routes.append(line);
      }
      content.append(routes);
    }
    if(!decisions&&entry?.civic_routing?.kind==='source_only'){
      const note=node('section',null,'qaMetadata');
      note.append(node('h3','מקור השאלה'),node('p',entry.civic_routing.reason_he));
      if(button?.dataset.sourceHref)note.append(link('לעיון בנתוני המקור בגרף',button.dataset.sourceHref));
      content.append(note);
    }else if(!decisions&&residentMenu&&!button.dataset.recordId){
      content.append(node('p','טרם קושרה החלטה לשאלה זו.'));
      if(button.dataset.sourceHref)content.append(link('המקורות שנבדקו לשאלה',button.dataset.sourceHref));
    }
    if(!loading)content.append(showSearch(entry,answer));
    const interestQuestion=Boolean(button?.closest('.layoutGuidanceQuestions'));
    if(root.showResearchAnswer && (interestQuestion || residentMenu || linkedEntry || modal.open && modal.classList.contains('pt-docked-answer'))){
      root.showResearchAnswer(modal,button,interestQuestion);
    }else if(!modal.open){
      modal.classList.remove('pt-docked-answer');
      document.body.append(modal);
      modal.showModal();
    }
    if(root.residentGeographyMap){
      const entries=interestQuestion?[...availableDecisions(entry,button)].map(id=>({record:id,
        title:collection.hebrew_presentation?.records?.[id]?.subject||recordIndex.get(id).subject,date:recordIndex.get(id).date})):[];
      window.dispatchEvent(new CustomEvent('research-guidance-map',{detail:{city:activeCity,id:entry?.id||title.textContent,
        title:title.textContent,entries,broad:false,guiding:interestQuestion}}));
    }
    // A previously scrolled answer must not reopen below its answer text.
    modal.scrollTop=0;
    if(!focusedControl)close.focus({preventScroll:true});
  }
  // The timeline writes a default record into the address while it loads.
  // Preserve the record (if any) that the resident actually requested.
  let arrival=new URL(performance.getEntriesByType('navigation')[0]?.name||location.href).searchParams;
  let linkedAnswer=arrival.get('answer');
  window.addEventListener('municipal-search-route', ({detail:{query}})=>{
    if(modal.open){returnTo=null;modal.close();}
    arrival=query;
    linkedAnswer=query.get('answer');
    decorate();
  });
  root.addEventListener('click',event=>{
    const question = event.target.closest('.layoutQuestions [data-question-id]');
    if (question) {
      if (question.dataset.municipalityId !== document.getElementById('narrative-municipality').value) return;
      const recordId = question.dataset.recordId;
      if (recordId && (alternateClick(event) || !root.selectQuestionDecision?.(recordId))) return;
      event.preventDefault();
      linkedAnswer = null;
      question.closest('.layoutQuestions').open = false;
      openAnswer(question);
    } else {
      const button = event.target.closest('.layoutGuidanceQuestion');
      if (button) {
        event.preventDefault();
        linkedAnswer = null;
        openAnswer(button);
      }
    }
  });
  function decorate(){
    scheduled=false;observer.disconnect();
    const city=document.getElementById('narrative-municipality').value;
    const menu=root.querySelector('.layoutQuestions');
    if(linkedAnswer&&root.dataset.loaded==='true'&&(!menu||menu.dataset.municipalityId===city)){
      const record=arrival.get('record');
      const resident=menu?.querySelector('[data-question-id="'+CSS.escape(linkedAnswer)+'"]');
      const choices=resident?.dataset.recordChoices?JSON.parse(resident.dataset.recordChoices):[];
      // A link to a featured city question still works after its first decision
      // has been published. The question itself already binds every destination.
      const questionOnly=!record&&arrival.get('research')==='1'&&data?.questions.find(
        q=>q.id===linkedAnswer&&q.municipality_id===city&&q.civic_research?.cite_parts);
      if(resident&&(questionOnly||!resident.dataset.recordId||resident.dataset.recordId===record||choices.includes(record))){
        linkedAnswer=null;
        const entry=record&&choices.includes(record)?entryFor(resident):null;
        openAnswer(resident,entry?{...entry,resident_anchor:record}:null);
      }else if(data||failed){
        const entry=questionOnly||data?.questions.find(q=>q.id===linkedAnswer&&q.record_ids.includes(record));
        linkedAnswer=null;
        const bound=boundEntry(entry,city,record);
        if(bound)openAnswer(null,bound);
      }
    }
    if(modal.open&&modal.dataset.answerState==='loading'&&(data||failed)&&activeCity===city&&returnTo?.isConnected){
      openAnswer(returnTo);
    }
    for(const button of root.querySelectorAll('.layoutGuidanceQuestion')){
      if(!button.dataset.answerQuestion)button.dataset.answerQuestion=button.textContent.trim();
      const entry=entryFor(button),answer=answerFor(entry),status=presentation(answer);
      if(data?.source_priority)status.rank=priorityRank(answer,entry);
      const signature=[data?.version||'loading',status.kind,status.label,status.rank].join('|');
      if(button.dataset.answerSignature===signature)continue;
      button.dataset.answerSignature=signature;button.dataset.answerState=status.kind;button.dataset.answerRank=status.rank;
      button.setAttribute('aria-haspopup','dialog');button.setAttribute('aria-label',button.dataset.answerQuestion+' — '+status.label);
      button.replaceChildren(node('span',button.dataset.answerQuestion,'qaQuestionText'));
    }
    for(const list of root.querySelectorAll('.layoutGuidanceQuestions .layoutQuestionList')){
      if(list.dataset.residentPriority==='true')continue;
      const rows=[...list.children];const sorted=[...rows].sort((a,b)=>Number(a.querySelector('button')?.dataset.answerRank??6)-Number(b.querySelector('button')?.dataset.answerRank??6));
      if(rows.some((row,i)=>row!==sorted[i]))list.append(...sorted);
    }
    if(modal.open&&activeCity!==document.getElementById('narrative-municipality').value){returnTo=null;modal.close();}
    observe();
  }
  const observer=new MutationObserver(()=>{if(!scheduled){scheduled=true;requestAnimationFrame(decorate);}});
  function observe(){observer.observe(root,{childList:true,subtree:true});}
  observe();
  fetch('/question-answers.json',{cache:'no-store'}).then(r=>{if(!r.ok)throw Error('answers');return r.json();}).then(value=>{
    if(value.schema_version!==1)throw Error('answer schema');data=value;
    questionIndex=new Map(data.questions.map(q=>[q.guidance_id+'\u0000'+q.question_he,q]));
    root.dataset.questionAnswers='ready';decorate();
  }).catch(()=>{failed=true;root.dataset.questionAnswers='unavailable';decorate();});
})();
