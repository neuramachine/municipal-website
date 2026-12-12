import {evidenceMaps} from './evidence-map.js?v=13';
import {decisionMap} from './decision-map.js?v=3';

// Research questions have their own route. A council decision is an optional source.
export function neighborhoods(doc, nav, ui) {
  const {el, link, detailLink, recordLink, section} = ui;
  const win=doc.defaultView, root=doc.getElementById('rag-dashboard');
  const evidence=evidenceMaps(doc,nav,ui);
  const decisions=decisionMap(doc,ui,evidence,sync);
  let dismissedDecision='',answerVisible=false;
  let city='', pending=null, pack=null, failed=false, lastState, lastMode, catalogueCity='';
  let activeStory=null, activeQuestion=null, activeMapRoute='', activeMapKind='';
  const cache=new Map();
  const mapButtons=el('div','','pt-map-questions');
  mapButtons.hidden=true;
  function attachButtons() {
    const toolbar=doc.querySelector('.protocolMapPrimary');
    if(toolbar && mapButtons.parentNode!==toolbar.parentNode)toolbar.after(mapButtons);
  }
  function controls() {
    attachButtons();
    mapButtons.hidden=!activeMapRoute;
    const key=[city,win.location.search,activeMapKind,activeMapRoute].join('|');
    if(key===catalogueCity)return;
    catalogueCity=key;mapButtons.replaceChildren();
    if(!activeMapRoute)return;
    if(activeMapKind==='renter-map'||activeMapKind==='neighborhood-map'){
      const returnKind=activeMapKind==='renter-map'?'renter-question':'map-question';
      mapButtons.append(detailLink('התשובה והמקורות',returnKind,activeMapRoute,'pt-map-link'));
    }
    const legend=el('details','','pt-map-legend');
    legend.append(el('summary','מה מסומן?'));
    const list=el('ul');
    for(const style of activeQuestion.focus.styles){
      const item=el('li');const swatch=el('span','','pt-map-swatch');
      swatch.style.backgroundColor=style.color;item.append(swatch,doc.createTextNode(style.label));list.append(item);
    }
    legend.append(list);
    const close=el('button','סיום תצוגת השאלה','pt-map-link');
    close.type='button';close.addEventListener('click',()=>nav.open('','',true));
    mapButtons.append(legend,close);
  }
  function load(next) {
    if(next===city)return;
    city=next;pack=null;failed=false;activeMapRoute='';activeMapKind='';activeQuestion=null;activeStory=null;
    evidence.setPack(null);root.residentGeographyMap?.update(null,null);controls();
    pending=cache.get(city);
    if(!pending){
      const query=new URLSearchParams({municipality:city,research:'1',progress_preview:'1'});
      pending=win.fetch('/context-api/resident-geography?'+query).then(r=>{
        if(!r.ok)throw Error('geographic questions unavailable');return r.json();
      });
      cache.set(city,pending);
    }
    pending.then(value=>{
      if(city!==next)return;
      pack=value;evidence.setPack(value);controls();ui.refresh();
    }).catch(()=>{cache.delete(next);if(city===next){failed=true;ui.refresh();}});
  }
  let storyId='', mapStoryId='', dismissStoryMap=false, nativeScope=null;
  function state(s,mode,story='') {
    storyId=story;
    if(lastState?.current && s.current && (s.current!==lastState.current || s.city!==lastState.city) &&
        ['stage','evidence-map','evidence-key'].some(k=>nav.detail().has(k)))nav.open('','',true);
    lastState=s;lastMode=mode;load(s.city);sync();
  }
  function selected(token) {
    const [key,area]=String(token||'').split('~');
    const q=pack?.questions.find(item=>item.id===key);
    const choice=q?.choices?.find(c=>c.area===area)||q?.choices?.[0];
    return {q,choice};
  }
  function mapFor(q,choice) {
    const ids=choice?.features||q.features;
    if(!ids?.length||!win.MunicipalMapFocus)return null;
    const features=ids.map(id=>pack.features[id]).filter(Boolean).map(f=>{
      if(!pack.local_map)return f;
      const icon=pack.local_map.display_symbols?.[f.id];
      return {...f,map_symbol:icon||win.MunicipalMapFocus.placeSymbol(f.kind,f.map_symbol),
        source_url:f.source_url||pack.sources[f.source]?.url};
    });
    if(!features.length)return null;
    const label=choice ? choice.name+' · '+q.title : q.title;
    const p={id:q.id,name_he:label,limit_he:q.limit,features};
    const focus=win.MunicipalMapFocus.reviewed([p],{places:[p]});
    const styles = {
      lots:['#167969','המגרשים המשויכים לתכנית'],plan:['#9a511d','גבול תכנית'],
      anchor:['#382a42','נקודת ההשוואה בשכונה'],stops:['#14767e','תחנת אוטובוס'],
      education:['#3c569c','מוסד חינוך'],site:['#547237','אתר או שירות ציבורי']
    };
    // A comparison may include several neighboring boundaries. Name and color
    // each boundary separately so the selected neighborhood and destination are identifiable.
    const areaColors=['#645089','#a45122','#277284','#8c464d','#4c6952','#46699a'];
    const areas=features.filter(f=>q.label_each_feature || f.kind==='zone' || (q.separate_plan_boundaries && f.kind==='plan'));
    const areaIds=new Set(areas.map(f=>f.id));
    areas.forEach((f,index)=>{styles[f.id]=[areaColors[index%areaColors.length],f.name_he];});
    const group=f=>areaIds.has(f.id)?f.id:['plan','lots','anchor','stops'].includes(f.kind)?f.kind:
      ['schools','preschools','school_buildings'].includes(f.kind)?'education':'site';
    const byGeometry=new Map(features.flatMap(f=>f.geometry.wkts.map(w=>[w,group(f)])));
    const used=new Set();
    for(const shape of focus.shapes){
      const k=byGeometry.get(shape.wkts[0]);used.add(k);
      shape.style_key=k;shape.color=styles[k][0];
    }
    focus.styles=[...used].map(k=>({color:styles[k][0],label:styles[k][1]}));
    if(pack.local_map){
      const legend=new Map();
      for(const s of focus.shapes){
        if(s.type==='polygon' && areas.length>1)s.comparison_color=s.color;
        const style=win.MunicipalMapFocus.mapSymbol(s.symbol);
        if(s.reference&&s.site_ids.some(id=>pack.local_map.display_symbols?.[id]))s.reference.context=style.label;
        const name=s.comparison_color?s.label_he:style.label;
        legend.set(name,{color:s.comparison_color||style.color,label:name});
      }
      focus.styles=[...legend.values()];
    }
    Object.assign(focus,{kind:'resident-question',question_layer_mode:'curated',label_he:choice?.name||q.title,
      note_he:choice?.text||q.limit,multi_location:true});
    if(pack.local_map){
      const notes=features.map(f=>pack.local_map.site_notices?.[f.id]);
      focus.map_notices=[...new Set([q.limit,...notes].filter(Boolean))];
    }
    return {city,key:city+'/'+q.id+'/'+(choice?.area||''),layers:q.layers,focus,local_map:pack.local_map,record_ids:[]};
  }
  // A vote can bundle unrelated projects. Prefer a map already linked to
  // this answer. A sibling map may orient a question only if the answer
  // cites its evidence and the publication for every displayed feature.
  function answerMap(id){
    const answer=ui.questionFor(id);
    if(!pack?.local_map||answer?.city!==city||pack.decision_places?.interest?.[id]?.places?.length)return null;
    const maps=pack.questions.filter(m=>m.story_question&&m.features?.length&&!m.choices?.length);
    let matches=maps.filter(m=>m.story_question===id);
    if(!matches.length){
      const refs=new Set(answer.citations),urls=new Set(answer.parts.flatMap(p=>p.sources||[]).map(s=>s.url).filter(Boolean));
      matches=maps.filter(m=>{
        const peer=ui.questionFor(m.story_question);
        return peer?.issue===answer.issue&&peer.citations?.length>=2&&peer.citations.every(k=>refs.has(k))&&
          m.features.every(k=>urls.has(pack.sources[pack.features[k]?.source]?.url));
      });
    }
    if(matches.length!==1)return null;
    const view=mapFor(matches[0],null);
    if(!view)return null;
    view.key+='/answer/'+id;
    view.focus.label_he=answer.title;
    view.focus.camera_key=view.key;
    view.focus.question_layer_mode='evidence';
    // The related map supplies context, never a new claim about the outcome.
    if(matches[0].story_question!==id)view.focus.map_notices.unshift('רקע ממקורות התשובה · '+matches[0].title);
    return view;
  }
  function sync(){
    const [kind,token]=[...nav.detail()][0]||[];
    const timeline=lastMode==='progress'&&root.entityPlaces?.();
    const [route,id,record]=kind==='stage'?['stage',token]:
      ['evidence-map','evidence-key'].includes(kind)?token.split('~'):[];
    const stage=timeline&&(route==='stage'?timeline.timeline.find(r=>r.source.stage===id)?.record_id:
      route==='timeline'&&id===lastState.current&&(!record||timeline.timeline.some(r=>r.record_id===record))?
        record||'*':'');
    const comparison=evidence.sync(stage&&route==='timeline'?'':kind,token);
    const renter=kind==='renter-question'||kind==='renter-map';
    const mapQuestion=kind==='map-question'||kind==='neighborhood-map';
    const questionId=renter?pack?.renters.find(row=>row.id===token)?.related?.[0]:token;
    const {q,choice}=selected(questionId);
    // Answer routes and older map-only links use the same reviewed geometry.
    activeQuestion=(mapQuestion||renter)&&q ? mapFor(q,choice) : null;
    activeMapRoute=activeQuestion?token:'';
    activeMapKind=activeQuestion?kind:'';
    const issue=lastMode==='progress'&&lastState?.issue?.id;
    const policy=issue&&pack?.stories[issue];
    activeStory=policy?{city,key:city+'/'+issue,layers:policy.layers,
      note:'השכבות נבחרו לפי ההחלטות המרכיבות את הציר ״'+lastState.issue.title+'״. הסימון המדויק מתייחס להחלטה שנבחרה.'}:null;
    const native=nativeScope?.city===city && doc.getElementById('question-answer-dialog')?.open ? nativeScope:null;
    const isInterest=['question','council-question','comparison-question','service-question'].includes(kind);
    const questionRoute=native?'native:'+native.id:(isInterest||mapQuestion||renter)?kind+'~'+token:'';
    const nextStory=questionRoute||storyId;
    if(nextStory!==mapStoryId)dismissStoryMap=false;
    mapStoryId=nextStory;
    let automatic=null;
    if(!dismissStoryMap){
      if(native)automatic=native.guiding?evidence.interestView('native',native.id,lastState?.current,native):null;
      else if(isInterest)automatic=(kind==='question'&&answerMap(token))||
        evidence.interestView(kind,token,lastState?.current)||evidence.storyView(token);
      else if(storyId)automatic=answerMap(storyId)||evidence.storyView(storyId);
    }
    const decisionKey=[city,lastState?.current,lastMode].join('|');
    if(dismissedDecision!==decisionKey)dismissedDecision='';
    let view=comparison||activeQuestion||automatic;
    const canShowDecision=!view&&!questionRoute&&!storyId&&!dismissedDecision&&
      lastState?.current&&!lastState.p.has('search_place')&&!lastState.p.has('citizen_question');
    if(stage)view=decisions.update(pack,lastMode,timeline,lastState,stage);
    else if(canShowDecision)view=decisions.update(pack,lastMode,timeline||root.entityPlaces?.(),lastState);
    else decisions.clear();
    // Questions without their own map may leave the linked decision in view.
    // Its background layers should not become recommendations for the answer.
    const unmapped=!view&&!dismissStoryMap&&questionRoute?{city,key:questionRoute}:null;
    answerVisible=Boolean(questionRoute&&view);
    root.residentGeographyMap?.update(activeStory,view,unmapped);
    controls();
  }
  win.addEventListener('research-guidance-map',event=>{nativeScope=event.detail;sync();});
  win.addEventListener('resident-geography-map-ready',sync);
  win.addEventListener('resident-geography-map-exit',()=>{
    if(doc.querySelector('.pt-decision-map:not([hidden])')){
      dismissedDecision=[city,lastState?.current,lastMode].join('|');
    }
    dismissStoryMap=true;
    const route=nav.detail();
    const stage=route.get('stage');
    if(stage)evidence.dismissStageMap(stage);
    else if(activeMapRoute||route.has('evidence-map')||route.has('evidence-key'))nav.open('','',true);
    sync();
  });
  function sourceList(keys) {
    const sources=el('div','','pt-source-list');
    for(const k of keys){
      const s=pack.sources[k];if(!s)continue;
      const row=el('div','','pt-source');
      row.append(link(s.title,s.url,'',true));
      const citation=[s.origin,s.as_of,s.locator].filter(Boolean).join(' · ');
      if(citation)row.append(el('p',citation,'pt-metadata'));
      if(s.excerpt){
        const excerpt=el('details');excerpt.append(el('summary','מה תועד במקור'),el('p',s.excerpt));row.append(excerpt);
      }
      if(s.copy&&s.copy!==s.url)row.append(link(s.copy_label||'הגרסה ששימשה לבדיקה',s.copy,'',true));
      sources.append(row);
    }
    return sources;
  }
  function table(value) {
    const fold=el('details'),t=el('table');
    const head=t.createTHead().insertRow();
    for(const name of value.columns){const h=el('th',name);h.scope='col';head.append(h);}
    const b=t.createTBody();
    for(const row of value.rows){const tr=b.insertRow();for(const cell of row)tr.insertCell().textContent=cell;}
    fold.append(el('summary','נתוני ההשוואה'),t);return fold;
  }
  function detail(kind,id) {
    if(kind==='evidence-key')return evidence.detail(kind,id);
    if(kind!=='map-question'&&kind!=='renter-question')return null;
    if(!pack){
      if(failed)return {title:'שאלות על מעבר דירה',body:[el('p','נתוני המחקר לא נטענו. אפשר לטעון את העמוד מחדש.')]};
      return null;
    }
    const {q:mapQ,choice}=selected(id);
    const q=kind==='renter-question'?pack.renters.find(row=>row.id===id):mapQ;
    if(!q)return null;
    const body=[el('p',q.answer,'pt-main-answer')];
    if(q.choices){
      const label=el('label','בחירת שכונה להשוואה ','pt-area-choice');
      const sel=el('select');sel.setAttribute('aria-label','בחירת שכונה להשוואה');
      for(const entry of q.choices){
        const opt=el('option',entry.name);opt.value=entry.area;opt.selected=entry.area===choice.area;sel.append(opt);
      }
      sel.addEventListener('change',()=>{nav.open('map-question',q.id+'~'+sel.value,true);
        doc.querySelector('#pt-dialog .pt-area-choice select')?.focus({preventScroll:true});});
      label.append(sel);body.push(label,el('p',choice.text,'pt-comparison-result'));
    }
    if((choice||q).outside_local_map)body.push(el('p','יעד מחוץ לקצרין ולסביבתה הקרובה מופיע בתשובה בלבד.','pt-metadata'));
    if(q.table)body.push(table(q.table));
    if(q.limit)body.push(section('מה עוד צריך לבדוק',el('p',q.limit)));
    if(q.next_step)body.push(el('p',q.next_step));
    for(const id of q.related||[]){
      const other=pack.questions.find(item=>item.id===id);
      if(other)body.push(detailLink(other.title,'map-question',id,'pt-question'));
    }
    if(q.decisions?.length)body.push(section('החלטות מועצה שנוגעות לשאלה',...q.decisions.map(d=>{
      const row=el('div','','pt-source');
      row.append(recordLink(typeof d==='string'?d:d.id));
      if(d.why)row.append(el('p',d.why));
      return row;
    })));
    if(q.group){
      const poll=el('p',q.criterion+' · '+q.percent+'% ממשתתפי סקר מחפשי השכירות הארצי ציינו שיקול זה. ','pt-metadata');
      poll.append(link('סקר יד2, עמ׳ 33',pack.sources.survey.url,'',true));body.push(poll);
    }
    const sources=section('מקורות התשובה',sourceList(q.sources));
    sources.dataset.questionSources='';
    body.push(sources);
    if(q.story_question){
      body.push(detailLink('חזרה לתשובת התושב','question',q.story_question,'pt-question'));
    }
    return {title:q.title,body};
  }
  return {state,sync,detail,hasAnswerMap:()=>answerVisible,stageButton:decisions.stageButton,placePack:()=>pack,entryLink:evidence.entryLink,stageMapToken:evidence.stageMapToken,ready:evidence.ready};
}
