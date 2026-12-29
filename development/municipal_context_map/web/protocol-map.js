/* Source-backed map context. The official GovMap frame draws its own features;
   no dashboard SVG, guessed coordinates, or map-derived timeline links. */
(() => {
  'use strict';
  const root=document.getElementById('rag-dashboard');
  const panel=document.getElementById('narrative-map');
  const frame=document.getElementById('layout-govmap');
  if(!root||!panel||!frame)return;
  const sharedSearch=root.layoutSearch;
  const initialRoute=new URLSearchParams(location.search);
  const inPreview=initialRoute.get('progress_preview')==='1'&&initialRoute.get('research')==='1';
  const prefix=location.pathname.split('/')[1];
  const section=prefix==='municipalities'?'municipalities':'contextual-research';
  function el(tag,text,cls){const x=document.createElement(tag);if(text)x.textContent=text;if(cls)x.className=cls;return x;}
  function button(text,action){const x=el('button',text);x.type='button';x.addEventListener('click',action);return x;}
  function mapIcon(control,paths,label){
    control.innerHTML='<svg viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="1.7" stroke-linecap="round" stroke-linejoin="round" aria-hidden="true">'+paths+'</svg>';
    control.classList.add('protocolMapIcon');control.setAttribute('aria-label',label);control.title=label;
  }
  function objectSwatch(type,symbol,color){
    const style=MunicipalMapFocus.mapSymbol(symbol,18,false,color);
    const mark=el(type==='point'?'img':'i',null,'protocolObjectSwatch');
    mark.setAttribute('aria-hidden','true');
    if(type==='point'){
      mark.src=style.url;mark.alt='';mark.width=18;mark.height=18;
    }else{
      mark.dataset.geometry=type;
      mark.style.color=color||style.color;
    }
    return mark;
  }
  async function get(path,params={},signal){
    const query=new URLSearchParams(params);
    if(['context','places','place'].includes(path)&&new URL(location.href).searchParams.get('research')==='1')query.set('research','1');
    const r=await fetch('/context-api/'+path+'?'+query,{signal});if(!r.ok)throw Error('המידע אינו זמין כרגע');return r.json();
  }
  const toolbar=el('div',null,'protocolMapTools');
  toolbar.dir='rtl';
  const searchBox=el('div',null,'protocolMapSearchBox');
  const label=el('label','מקום מהפרוטוקולים');label.htmlFor='protocol-place-search';
  const input=el('input');input.id='protocol-place-search';input.type='search';input.placeholder='חיפוש כתובת או מקום';input.autocomplete='off';
  input.setAttribute('role','combobox');input.setAttribute('aria-controls','protocol-place-options');input.setAttribute('aria-expanded','false');
  const options=el('div',null,'protocolPlaceOptions');options.id='protocol-place-options';options.setAttribute('role','listbox');options.hidden=true;
  searchBox.append(label,input,options);
  const contextTitle=el('div',null,'protocolMapContextTitle');
  const places=el('div',null,'protocolMapPlaces');
  const layerBox=el('details',null,'protocolMapLayers protocolLayerMenu');
  const layerTitle=el('summary','שכבות מפה');const layerBody=el('div',null,'protocolMapPopover');layerBox.append(layerTitle,layerBody);
  const caption=el('div','פרטי המיקום נטענים…','protocolMapCaption');caption.setAttribute('aria-live','polite');
  const layerStatus=el('span','מידע השכבות נטען…','protocolLayerStatus');layerStatus.setAttribute('role','status');
  const statusLine=el('div',null,'protocolMapStatusLine');statusLine.append(layerStatus,caption);
  const mapLookup=el('div',null,'protocolMapLookup');mapLookup.hidden=true;
  mapLookup.setAttribute('aria-label','תוצאות חיפוש GovMap לניווט');
  const fullCaption=el('p',null,'protocolFullCaption');
  const details=el('details',null,'protocolMapEvidence');details.hidden=true;
  const detailTitle=el('summary','האזכורים והמקורות למקום');const detailBody=el('div');details.append(detailTitle,detailBody);
  const info=el('dialog',null,'protocolMapInfo');info.id='protocol-map-info';
  const infoTitle=el('h2','על המפה והשכבות');infoTitle.id='protocol-map-info-title';info.setAttribute('aria-labelledby',infoTitle.id);
  const infoClose=button('',()=>info.close());mapIcon(infoClose,'<path d="m6 6 12 12M6 18 18 6"/>','סגירת מידע על המפה');
  const infoHeader=el('div',null,'protocolMapInfoHeader');infoHeader.append(infoTitle,infoClose);
  const infoBody=el('div',null,'protocolMapInfoBody');
  const source=el('p','המפה מוצגת באמצעות GovMap, אתר המפות הממשלתי של המרכז למיפוי ישראל. ');
  const sourceLink=el('a','לאתר GovMap');sourceLink.href='https://www.govmap.gov.il/';sourceLink.target='_blank';sourceLink.rel='noopener noreferrer';source.append(sourceLink);
  // Move the live status and source limitations into the modal. Keep their
  // original update paths so the explanation always follows the displayed map.
  statusLine.replaceChildren(el('h3','שכבות גאוגרפיות'),layerStatus,
    el('p','השכבות מוסיפות מידע גאוגרפי למפת הבסיס. אפשר לבחור אותן באמצעות סמל השכבות. GovMap קובע אילו פרטים מוצגים בקנה המידה הנוכחי; אישור הפעלה אינו מבטיח שקיימים פרטים באזור.'),
    el('h3','המיקום המוצג ומשמעות הסימון'),caption);
  const officeSource=el('a','מקור לכתובת משרדי הרשות');
  officeSource.hidden=true;officeSource.target='_blank';officeSource.rel='noopener';statusLine.append(officeSource);
  const localSource=el('p','מפה מקומית · OpenLayers. רחובות ומבנים לפי OpenStreetMap. השכבות הן מבחר ממקורות הרשות שנבדקו. ייתכנו פרטים חסרים או לא מעודכנים.');
  localSource.hidden=true;
  infoBody.append(source,localSource,statusLine,details,contextTitle,places,fullCaption);
  contextTitle.hidden=true;places.hidden=true;fullCaption.hidden=true;
  info.append(infoHeader,infoBody);root.append(info);
  const infoButton=button('',()=>{layerBox.open=false;info.showModal();});
  infoButton.setAttribute('aria-haspopup','dialog');infoButton.setAttribute('aria-controls',info.id);
  mapIcon(infoButton,'<circle cx="12" cy="12" r="9"/><path d="M12 11v6m0-10v.5"/>','מידע על המפה והשכבות');
  mapIcon(layerTitle,'<path d="m12 3 9 5-9 5-9-5 9-5Zm-9 9 9 5 9-5M3 16l9 5 9-5"/>','שכבות גאוגרפיות');
  const layerCount=el('span',null,'protocolLayerCount');
  layerCount.hidden=true;layerCount.setAttribute('aria-hidden','true');layerTitle.append(layerCount);
  info.addEventListener('click',event=>{
    const box=info.getBoundingClientRect();
    if(event.target===info&&(event.clientX<box.left||event.clientX>box.right||event.clientY<box.top||event.clientY>box.bottom))info.close();
  });
  const objectDialog=el('dialog',null,'protocolMapInfo protocolMapObject');
  objectDialog.id='protocol-map-object';
  const objectTitle=el('h2','פרטי המקום במפה');
  objectTitle.id='protocol-map-object-title';
  objectDialog.setAttribute('aria-labelledby',objectTitle.id);
  const objectClose=button('',()=>objectDialog.close());
  mapIcon(objectClose,'<path d="m6 6 12 12M6 18 18 6"/>','סגירת פרטי המקום');
  const objectHeader=el('div',null,'protocolMapInfoHeader');
  objectHeader.append(objectTitle,objectClose);
  const objectBody=el('div',null,'protocolMapObjectBody');
  const objectSource=el('a','פתיחה באתר GovMap');
  objectSource.target='_blank';objectSource.rel='noopener noreferrer';
  objectDialog.append(objectHeader,objectBody,objectSource);
  root.append(objectDialog);
  let objectLookup;
  function objectLink(label,href){
    const link=el('a',label);link.href=href;link.target='_blank';link.rel='noopener noreferrer';return link;
  }
  function objectCard(item){
    const card=el('article');
    const name=el('h3',item.name);
    card.append(name);
    if(item.layer!==item.name)card.append(el('p',item.layer,'protocolMapObjectLayer'));
    const fields=el('dl');
    const addressLabels=['כתובת','רחוב','מספר בית','שם ישוב','ישוב'];
    const ordered=[
      ...item.fields.filter(field=>addressLabels.includes(field.label)),
      ...item.fields.filter(field=>!addressLabels.includes(field.label)),
    ];
    for(const field of ordered){
      if(field.value===item.name)continue;
      const value=el('dd');
      if(/^https:\/\//i.test(field.value))value.append(objectLink('פתיחה',field.value));
      else value.textContent=field.value;
      fields.append(el('dt',field.label),value);
    }
    card.append(fields);
    if(item.health_layer){
      card.append(el('p','המיקום לפי הארכיון. יש לוודא כתובת ופעילות מול נותן השירות.'),
        MunicipalMapFocus.healthSource(item.health_layer),el('br'));
    }
    if(item.source_url)card.append(objectLink('נתוני השכבה ב־GovMap',item.source_url));
    else if(item.archive_url)card.append(objectLink('מקור בארכיון',item.archive_url));
    return card;
  }
  function openMapObject(url,...contents){
    objectBody.replaceChildren(...contents);
    objectBody.scrollTop=0;
    objectSource.href=url;
    if(!objectDialog.open)objectDialog.showModal();
  }
  function parcelOutline(query,signal){
    const card=el('div',null,'parcelOutline');
    const result=el('div','בדיקת גבולות החלקות שבמקור…');
    result.setAttribute('aria-live','polite');
    card.append(result,MunicipalMapFocus.lotComparison(query.point));
    // The archive explains the reviewed shape. Keep the current pin lookup
    // independent, since today's cadastral boundaries may have changed.
    get('map-object',{x:query.point.x,y:query.point.y,layer:'parcel_all',shape:query.reference.parcelOutline},signal)
      .then(data=>{
        if(signal.aborted)return;
        if(data.status!=='matched'||!data.parcels.length){
          result.textContent='לא ניתן לאמת את מלוא גבולות החלקות לפי עותק המקור.';
          return;
        }
        const heading=el('b','חלקות המרכיבות את הסימון לפי עותק המקור');
        result.replaceChildren(heading);
        for(const part of data.parcels){
          const name='גוש '+part.block+' · חלקה '+part.parcel;
          const row=el('div',null,'parcelPart');
          row.dataset.atPoint=String(part.at_point);
          row.append(el('span',name));
          if(part.at_point)row.append(el('b','בנקודה שבחרתם'));
          if(part.sample){
            const link=objectLink('נקודת דוגמה',MunicipalMapFocus.pointURL(part.sample,MunicipalMapFocus.lotLayers));
            link.setAttribute('aria-label',name+' · בדיקת נקודת דוגמה בתוך החלקה ב־GovMap');
            row.append(link);
          }
          result.append(row);
        }
        result.append(el('small','הסימון מבוסס על גבולות חלקות. כל נקודת דוגמה נמצאת בתוך חלקה ואינה מסמנת מבנה או כניסה.'));
      }).catch(()=>{if(!signal.aborted)result.textContent='נתוני החלקות מעותק המקור אינם זמינים כעת.';});
    return card;
  }
  function referenceCard(reference){
    const marker=el('article');
    const role=reference.match_he||(reference.context?'הקשר גאוגרפי · '+reference.context:
      reference.evidence && reference.kind==='stop'?'תחנת אוטובוס · שכבת רקע':
      reference.evidence && reference.kind==='polygon'?'תחום מסומן במקור המיקום':
      reference.evidence && reference.kind==='line'?'תוואי מסומן במקור המיקום':
      reference.kind==='address'?'כתובת במפה':
      reference.kind==='street'?'נקודת ייחוס ברחוב':'נקודת הייחוס במפה');
    marker.append(el('h3',reference.name),el('p',role,'protocolMapObjectLayer'));
    if(reference.note)marker.append(el('p',reference.note));
    if(reference.bus)marker.append(MunicipalMapFocus.stopDetails(reference.bus));
    if(reference.comparisons?.length)marker.append(MunicipalMapFocus.comparisonDetails(reference.comparisons));
    if(inPreview && reference.evidence){
      for(const item of reference.links||[]){
        let href;
        try{href=new URL(item.href,location.origin);}catch(_){continue;}
        const local=href.hostname===location.hostname && ['http:','https:'].includes(href.protocol) &&
          ['/progress-timeline/','/source'].includes(href.pathname);
        // Reviewed map references also cite council sites and service operators.
        const publication=href.protocol==='https:' && !href.username && !href.password;
        if(!local && !publication)continue;
        const row=el('p');row.append(objectLink(item.label,href.href));marker.append(row);
      }
    }
    return marker;
  }
  async function showMapObject(query){
    objectLookup?.abort();
    const request=objectLookup=new AbortController();
    const reference=query.reference;
    if(root.pickResidentPoint&&query.point&&frame.getClientRects().length){
      const pick=()=>root.pickResidentPoint(query.point,query.level);
      if(!reference&&!query.layerIds.length)return pick();
      // Keep the evidence and layer details first when a marker was hit.
      objectDialog.querySelector('[data-pick-point]')?.remove();
      const action=button('סימון נקודה כאן',pick);
      action.dataset.pickPoint='';
      action.prepend(root.readerIcon('pin'));
      objectHeader.after(action);
    }
    if(query.local){
      const refs=reference?.members||[reference];
      if(reference)openMapObject(mapMessage.public_url,...refs.map(referenceCard));
      return;
    }
    // A tap with cadastral or blue-line layers enabled refers to the exact
    // clicked coordinates, even inside a previously reviewed decision outline.
    const ids=[...new Set(query.layerIds.map(String))];
    const checks=[];
    const lots=Boolean(reference?.parcelOutline);
    const options={expand:true,signal:request.signal,compare:!lots,govmapRequests:{}};
    const tenders=MunicipalMapFocus.tenderLayers;
    const tender=ids.some(id=>tenders.includes(id));
    if(tender)checks.push(MunicipalMapFocus.pointCheck(query.point,{...options,kind:'tender'}));
    if(ids.some(id=>['15','21','203'].includes(id))){
      checks.push(MunicipalMapFocus.pointCheck(query.point,options));
    }else if(tender||lots||ids.some(id=>['11','14'].includes(id))){
      if(!lots)checks.push(MunicipalMapFocus.lotComparison(query.point));
      checks.push(MunicipalMapFocus.pointCheck(query.point,{...options,expand:false,compare:false}));
    }
    const borders=MunicipalMapFocus.jurisdictionLayers;
    if(ids.some(id=>borders.includes(id)))checks.push(MunicipalMapFocus.pointCheck(query.point,{...options,kind:'authority'}));
    if(ids.includes('13'))checks.push(MunicipalMapFocus.pointCheck(query.point,{...options,kind:'census'}));
    const water=MunicipalMapFocus.drainageLayers;
    if(ids.some(id=>water.includes(id))){
      checks.push(MunicipalMapFocus.pointCheck(query.point,{...options,kind:'drainage'}));
    }
    const nature=MunicipalMapFocus.natureLayers.filter(id=>ids.includes(id));
    if(nature.length)checks.push(MunicipalMapFocus.pointCheck(query.point,{...options,kind:'nature',nature}));
    const transport=MunicipalMapFocus.transportLayers.filter(id=>ids.includes(id));
    if(transport.length)checks.push(MunicipalMapFocus.pointCheck(query.point,{...options,kind:'transport',transport}));
    // Offer the same checks on any map object, always at the click.
    // Unselected sources load only when their own panel is opened.
    const canopy=()=>MunicipalMapFocus.pointCheck(query.point,{kind:'canopy',signal:request.signal});
    const nearbyTransport=()=>MunicipalMapFocus.pointCheck(query.point,{kind:'transport',signal:request.signal});
    if(reference?.name||reference?.members?.length||checks.length){
      if(!transport.length)checks.push(nearbyTransport());
      checks.push(canopy());
    }
    // A nearby archive feature cannot establish which area contains the click.
    const rest=ids.filter(id=>!water.includes(id)&&!tenders.includes(id)&&!nature.includes(id)&&!transport.includes(id)&&
      !borders.includes(id)&&!['11','14','15','21','203','13'].includes(id));
    if(inPreview&&reference?.members?.length){
      const hint=el('p','המספר מציין מקומות סמוכים. אפשר להגדיל את המפה כדי לראות את הסימונים בנפרד.');
      openMapObject(mapMessage.public_url,hint,...reference.members.map(referenceCard),...checks);
      return;
    }
    const marker=reference?.name?referenceCard(reference):null;
    if(marker&&lots)marker.querySelector('.protocolMapObjectLayer').after(parcelOutline(query,request.signal));
    if(marker||checks.length||rest.length>10){
      const url=new URL(mapMessage.public_url);
      url.searchParams.set('c',query.point.x+','+query.point.y);
      url.searchParams.set('z',String(query.level));
      url.searchParams.delete('bs');
      if(query.layerIds.length)url.searchParams.set('lay',query.layerIds.join(','));
      const many=rest.length>10?el('p','נבחרו יותר מעשר שכבות נוספות. אפשר לבדוק את כולן ב־GovMap או לצמצם את הבחירה לפרטים כאן.'):null;
      openMapObject(url.href,...[marker,...checks,many].filter(Boolean));
      if(many)return;
      if(!rest.length)return;
    }
    try{
      const data=await get('map-object',{
        x:query.point.x,y:query.point.y,level:query.level,resolution:query.resolution,layers:rest.join(','),
      },request.signal);
      if(request.signal.aborted || query.requestId!==mapMessage?.requestId || ((marker||checks.length)&&!objectDialog.open))return;
      if(data.archive_capture){
        const date=new Date(data.archive_capture.captured*1000).toLocaleString('he-IL');
        for(const item of data.matches)item.fields.push({label:'הארכיון אינו זמין כעת. פרטים שמורים מתאריך',value:date});
      }
      if(checks.length){
        if(data.matches.length){
          objectBody.append(el('p','פריטים נוספים בסביבה מתוך ארכיון שכבות GovMap.','protocolMapObjectLayer'),
            ...data.matches.map(objectCard));
        }
        if(data.limited)objectBody.append(el('p','ייתכנו פרטים נוספים באתר GovMap.'));
        return;
      }
      if(!data.matches.length && (!data.limited || !query.layerIds.length))return;
      const hasReference=marker && !data.matches.some(item=>item.name===reference.name);
      const contents=hasReference?[marker]:[];
      if(!marker&&!checks.length)contents.push(nearbyTransport(),canopy());
      if(!data.matches.length)contents.push(el('p','פרטי השכבה אינם זמינים כאן. אפשר לבדוק את הנקודה באתר GovMap.','protocolMapObjectLayer'));
      else if(data.matches.every(item=>item.archive_url))contents.push(el('p','פריטים סמוכים לנקודה שנבחרה, מתוך ארכיון שכבות GovMap.','protocolMapObjectLayer'));
      contents.push(...data.matches.map(objectCard));
      if(data.limited && data.matches.length)contents.push(el('p','פרטים נוספים עשויים להופיע באתר GovMap.'));
      openMapObject(data.govmap_url,...contents);
    }catch(error){
      if(error.name!=='AbortError' && !request.signal.aborted && query.requestId===mapMessage?.requestId){
        if(!marker && !checks.length && query.layerIds.length)openMapObject(mapMessage.public_url,el('p','לא ניתן לטעון כעת את פרטי המקום.'));
      }
    }
  }
  objectDialog.addEventListener('close',()=>{
    if(!objectDialog.open)objectLookup?.abort();
  });
  const aerial=button('תצלום אוויר',()=>{
    const layer=currentLayers.find(l=>l.background);
    if(layer)layerBody.querySelector('input[data-layer-id="'+layer.id+'"]')?.click();
  });
  aerial.className='protocolAerial';aerial.hidden=true;
  const providerButton=el('button',null,'protocolProvider');
  providerButton.type='button';
  const provider=MunicipalMapFocus.mapProvider(frame,providerButton,
    ()=>document.getElementById('narrative-municipality').value,()=>{
      objectLookup?.abort();lookupController?.abort();lookupPending=null;lookupQuery='';
      panel.dataset.mapRender='starting';
      panel.toggleAttribute('data-map-positioning',true);
    });
  // The fallback must be reachable even with a blank but responsive SDK.
  const switchMap=button('',()=>providerButton.click());
  switchMap.className='protocolSwitch';
  const actions=el('div',null,'protocolMapActions');actions.append(layerBox,switchMap,aerial,infoButton);
  const density=inPreview?MunicipalMapFocus.densityControl('החלטה בלבד',()=>draw()):null;
  if(density)actions.insertBefore(density,aerial);
  const primary=el('div',null,'protocolMapPrimary');primary.append(searchBox,actions);
  const placeStatus=el('span',null,'protocolPlaceStatus');placeStatus.hidden=true;
  const placeLabel=el('span');placeLabel.setAttribute('role','status');
  const placePicker=el('select');placePicker.hidden=true;placePicker.setAttribute('aria-label','בחירת מקום להצגה במפה');
  const placePosition=el('small',null,'protocolPlacePosition');placePosition.hidden=true;placePosition.dir='ltr';
  placeStatus.append(placeLabel,placePosition,placePicker);primary.append(placeStatus);
  const localLegend=el('div',null,'protocolLocalLegend');
  localLegend.hidden=true;
  localLegend.setAttribute('role','group');
  localLegend.setAttribute('aria-label','מקרא המפה המקומית');
  toolbar.append(primary);
  if(inPreview){
    localLegend.tabIndex=0;
    actions.after(localLegend);
  }else toolbar.append(localLegend);
  const discrepancies=el('div',null,'protocolMapDiscrepancies');
  discrepancies.hidden=true;discrepancies.setAttribute('role','status');
  toolbar.append(discrepancies,mapLookup);
  frame.before(toolbar);panel.classList.add('hasProtocolMap');
  panel.querySelector('.nMapHeading').firstElementChild.textContent='מקומות מהפרוטוקולים · GovMap';
  const fullMap=panel.querySelector('.nMapHeading a');
  // Keep the map actions, without a second title row above the map.
  panel.querySelector('.nMapHeading').hidden=true;
  if(fullMap){
    fullMap.classList.add('protocolFullMapLink');
    mapIcon(fullMap,'<path d="M14 3h7v7M21 3l-8 8M10 21H3v-7m0 7 8-8"/>','פתיחת מפה מלאה בחלון חדש');
    actions.insertBefore(fullMap,infoButton);
  }
  const citizenBanner=el('aside',null,'protocolCitizenQuestion');citizenBanner.hidden=true;
  citizenBanner.setAttribute('aria-label','השאלה שנבחרה');
  document.getElementById('narrative-account').before(citizenBanner);
  let currentCity='',contextKey='',contextRequest=0,searchRequest=0,placeRequest=0,activeIndex=-1,searchButtons=[];
  let linkedPlace=initialRoute.get('search_place'), revealLinkedPlace=false;
  let selectedPlace=null,selectedFeature=null,currentLayers=[],contextData=null,searchTimer,refreshTimer;
  let navigationTarget=null,navigationRequest=0,reviewedFocus=null;
  let lookupQuery='',lookupPending=null,lookupController=null;
  let contextPending=Promise.resolve();
  let matterKey='',layerIntent='question',backgroundChoice=null,pickedPoint=null;
  let sourceCaption='',mapFocus=null,mapMessage=null,mapSequence=0,collectionData=null,collectionPending=null,mapSelection='',renderProvider='govmap';
  let layerReport=[],nationalMenu;
  // Only the research preview supplies a neighborhood question or a reviewed topic.
  let geographyQuestion=null, unmappedQuestion=null, storyPolicy=null, overviewSelection='';
  function localSelection(data,focus){
    if(!data)return null;
    const question=geographyQuestion?.city===data.municipality_id?geographyQuestion:null;
    const atlas=question?.local_map||data.local_map;
    if(!atlas)return null;
    const records=question?.record_ids||data.local_record_ids||[];
    const options=MunicipalMapFocus.localLayers(atlas,records,focus||question?.focus,question?.layers);
    return {atlas,records,options};
  }
  function proposedLayers(data) {
    const own=geographyQuestion?.city===data.municipality_id ? geographyQuestion :
      storyPolicy?.city===data.municipality_id ? storyPolicy : null;
    return own ? own.layers : data.layers.map(x=>x.id);
  }
  const sourceOnly=layer=>Boolean(layer.url&&!layer.objects?.length&&!layer.aliases.length&&!layer.background);
  function installLayers(data,focus=reviewedFocus) {
    pickedPoint=null;
    const local=localSelection(data,geographyQuestion?.focus||focus);
    // Older saved questions suggest whole GovMap layers without identifying
    // which objects belong to the answer.
    const answerWithoutMap=unmappedQuestion?.city===data.municipality_id||
      Boolean(data.citizen_question&&!geographyQuestion);
    const recommended=new Set(answerWithoutMap?[]:
      local?[...local.options.values()].filter(l=>l.recommended).map(l=>l.id):proposedLayers(data));
    const previous=new Map(currentLayers.map(x=>[x.id,x.checked]));
    const catalogue=new Map();
    for(const x of (local?[...local.options.values()]:[...data.layers,...(data.available_map_layers||[])])){
      if(!catalogue.has(x.id))catalogue.set(x.id,x);
    }
    const group=layer=>layer.background?-1:recommended.has(layer.id)&&!layer.contextOnly?0:sourceOnly(layer)?3:layer.otherSites?2:1;
    const sorted=[...catalogue.values()].sort((a,b)=>group(a)-group(b)||
      Number(!!b.contextOnly)-Number(!!a.contextOnly)||(b.priority||0)-(a.priority||0)||
      Number(!!b.suggested)-Number(!!a.suggested));
    // A small plan is easiest to locate against actual buildings. Keep
    // street names for navigation and one backdrop throughout a chronology.
    const selected=geographyQuestion?.focus;
    const box=selected?.bounds;
    const compactPlan=selected?.decision_mode==='selected'&&!selected.town_only&&box&&
      Math.max(box[2]-box[0],box[3]-box[1])<=600&&selected.shapes.some(s=>s.type==='polygon');
    currentLayers=sorted.map(x=>({...x,checked:x.background?(backgroundChoice??Boolean(compactPlan)):
      layerIntent==='question'?recommended.has(x.id):layerIntent==='custom'&&Boolean(previous.get(x.id))}));
    // A cleared set is a manual choice too. Only an untouched view follows
    // automatic defaults. Local layers always follow their own source records.
    const guidance=geographyQuestion?.city===data.municipality_id?geographyQuestion.national:null;
    const national=MunicipalMapFocus.nationalLayers.map(layer=>({...layer,
      checked:!guidance&&layerIntent==='custom'&&Boolean(previous.get(layer.id))}));
    currentLayers.push(...national);
    layerBody.replaceChildren();
    nationalMenu=MunicipalMapFocus.nationalMenu(national,action=>{
      if(action==='saved'){syncLayers();return;}
      if(!guidance)layerIntent='custom';
      draw();
    },guidance,providerButton);
    layerBody.append(providerButton,nationalMenu);
    const directory=MunicipalMapFocus.placeDirectory(local?.atlas,entry=>{
      pickedPoint=entry;
      layerBox.open=false;
      layerTitle.focus({preventScroll:true});
      draw(true);
    },()=>{
      if(!pickedPoint)return;
      const [x,y]=pickedPoint.place.geometry.bounds;
      return {x,y};
    });
    if(directory)layerBody.append(directory);
    if(data.decision_map||geographyQuestion)layerBody.append(placesOnlyButton);
    if(local&&!local.options.size)layerBody.append(el('p',data.decision_map?.local_scope_note||'למקומות המוצגים אין שכבת רקע מקומית מתאימה במקורות שנבדקו.'));
    const groups=[geographyQuestion||data.citizen_question||data.question?'שכבות לפי השאלה':local?'שכבות מקומיות לפי הנושא':data.decision_map?'שכבות רלוונטיות לכל המפה':'שכבות לפי העניין',
      local?'שכבות נוספות ליד המקומות המוצגים':data.decision_map?'שכבות נוספות לכל המפה':'שכבות נוספות',
      'שכבות נוספות במרחב הרשות','מקורות לבדיקה ב-GovMap'];
    const decision=geographyQuestion?.focus.decision_mode;
    if(decision)groups[0]=geographyQuestion.focus.town_only?'אזור רקע מהמקור בלבד':'התאמה למקור ההחלטה';
    if(geographyQuestion?.focus.town_only)groups[2]='דוגמאות במרחב הרשות · רקע בלבד';
    if(currentLayers.some(layer=>group(layer)===2)&&currentLayers.some(layer=>group(layer)<2)){
      const jump=button('דילוג לשאר השכבות ברשות ↓',()=>{
        const heading=layerBody.querySelector('#protocol-map-other-layers');
        layerBody.scrollTop+=heading.getBoundingClientRect().top-layerBody.getBoundingClientRect().top-9;
        heading.focus({preventScroll:true});
      });
      jump.className='protocolLayerJump';
      layerBody.append(jump);
    }
    let lastGroup=-2;
    for(const layer of currentLayers){
      if(layer.national)continue;
      const section=group(layer);
      if(section!==lastGroup){
        const heading=el('strong',layer.background?'מפת רקע':groups[section]);
        layerBody.append(heading);
        if(section===2){
          heading.id='protocol-map-other-layers';heading.tabIndex=-1;
          layerBody.append(el('small','אפשר להתרחק במפה כדי לראות פריטים מחוץ לתצוגה הנוכחית.'));
        }
        lastGroup=section;
      }
      if(sourceOnly(layer)){
        const source=objectLink(layer.label_he,layer.url);
        source.dataset.layerSource=layer.id;
        const row=el('p');row.append(source);
        if(layer.limit_he)row.append(document.createTextNode(' · '+layer.limit_he));
        layerBody.append(row);
        continue;
      }
      const row=el('label');const check=el('input');check.type='checkbox';check.dataset.layerId=layer.id;
      check.addEventListener('change',()=>{
        if(layer.background)backgroundChoice=check.checked;
        else layerIntent='custom';
        layer.checked=check.checked;syncLayers();draw();
      });
      const swatch=MunicipalMapFocus.layerSwatch(layer,local?.atlas);
      row.append(check);
      if(swatch)row.append(objectSwatch(swatch.type,swatch.symbol));
      const count=decision&&layer.objects?.length?' ('+layer.objects.length+')':'';
      row.append(document.createTextNode(layer.label_he+count));layerBody.append(row);
      if(layer.background&&layer.limit_he)layerBody.append(el('small',layer.limit_he));
    }
    syncLayers();
  }
  function defaultLayerIntent(data) {
    return data.decision_map && !Array.isArray(data.preview_auto_layers) &&
      !geographyQuestion && !storyPolicy?.layers?.length ? 'focus' : 'question';
  }
  if(inPreview){
    root.residentGeographyMap={
      update(story,question,unmapped=null){
        if(story?.key===storyPolicy?.key && question?.key===geographyQuestion?.key &&
          unmapped?.key===unmappedQuestion?.key && unmapped?.city===unmappedQuestion?.city)return;
        const priorQuestion=geographyQuestion;
        const priorUnmapped=unmappedQuestion;
        if(priorQuestion?.national?.manual&&question?.national?.continues(priorQuestion.national)){
          question.national.manual=new Set(priorQuestion.national.manual);
        }
        storyPolicy=story;geographyQuestion=question;unmappedQuestion=unmapped;
        if(!contextData)return;
        if(question||unmapped||priorQuestion||priorUnmapped||!['custom','search','focus'].includes(layerIntent)){
          layerIntent=defaultLayerIntent(contextData);
        }
        installLayers(contextData);draw(Boolean(question||priorQuestion));
      }
    };
    window.dispatchEvent(new Event('resident-geography-map-ready'));
  }
  function usePlaceBackground(){
    if(geographyQuestion?.national)geographyQuestion.national.manual=new Set();
    layerIntent='focus';currentLayers.forEach(layer=>layer.checked=false);syncLayers();
  }
  const placesOnlyButton=button('חזרה למפת הבסיס',()=>{backgroundChoice=false;usePlaceBackground();draw();});
  function renderCaption(){
    // Put a missing-location explanation first so it remains visible in the
    // compact toolbar even when several selected layer names occupy the row.
    const parts=geographyQuestion?[mapFocus?.note_he||geographyQuestion.focus.note_he]:mapFocus?.kind==='default'?[mapFocus.note_he,sourceCaption]:[sourceCaption,mapFocus?.note_he];
    info.toggleAttribute('data-resident-question',Boolean(geographyQuestion&&!geographyQuestion.focus.decision_mode));
    if(geographyQuestion&&panel.dataset.mapRender==='fallback')parts.push('מוצגת מפת התמצאות. הסימונים שנבחרו לשאלה אינם זמינים כרגע.');
    else if(panel.dataset.mapRender==='fallback'&&contextData?.decision_map)parts.push(mapFocus?.kind==='municipal-office'?
      'מוצג אזור משרדי הרשות. סמל המבנה אינו זמין כרגע.':'מוצגת מפת GovMap להתמצאות. סימוני המקור אינם זמינים כרגע.');
    const text=[...new Set(parts.filter(Boolean))].join(' ');
    caption.textContent=text;caption.title=text;fullCaption.textContent=text;
    const officeURL=mapFocus?.kind==='municipal-office'&&contextData?.decision_map?.municipal_office?.source_url;
    officeSource.hidden=!officeURL;
    if(officeURL)officeSource.href=officeURL;else officeSource.removeAttribute('href');
    if(geographyQuestion){
      placeStatus.hidden=false;placePicker.hidden=true;placePosition.hidden=true;placeLabel.hidden=false;
      placeLabel.textContent=geographyQuestion.focus.label_he+(panel.dataset.mapRender==='fallback'?' · הסימונים אינם זמינים':'');
      placeStatus.title=text;return;
    }
    const reasons=storyPolicy && contextData && storyPolicy.city===contextData.municipality_id
      ? [storyPolicy.note] : Object.values(contextData?.preview_layer_reasons||{});
    if(reasons.length){caption.textContent=[text,...new Set(reasons)].filter(Boolean).join(' ');caption.title=caption.textContent;}
    placeStatus.hidden=!contextData?.decision_map;
    if(!placeStatus.hidden){
      let label=navigationTarget?.label||reviewedFocus?.label_he||selectedFeature?.name_he||'';
      if(!navigationTarget&&mapFocus?.kind==='context-area')label=mapFocus.label_he;
      else if(!navigationTarget&&['overview','municipal-office'].includes(reviewedFocus?.kind)){
        const subject=contextData.decision_map.record_title_he;
        label=[reviewedFocus.label_he,reviewedFocus.status_he,subject].filter(Boolean).join(' · ');
      }
      const unavailable=panel.dataset.mapRender==='fallback'&&(mapFocus?.shapes?.length||mapFocus?.point_only);
      if(unavailable)label+=' · סימון אינו זמין';
      const choice=selectedPlace?.id || 'all';
      placePicker.hidden=Boolean(navigationTarget)||placePicker.options.length<2||
        !Array.from(placePicker.options).some(option=>option.value===choice);
      if(!placePicker.hidden)placePicker.value=choice;
      const ids=contextData.decision_map.default_places;
      const position=ids.indexOf(choice)+1;
      placePosition.hidden=placePicker.hidden||ids.length<2||!position;
      if(!placePosition.hidden){
        placePosition.textContent=position+'/'+ids.length;
        placePosition.setAttribute('aria-label','מקום '+position+' מתוך '+ids.length+' מקומות מסומנים');
      }
      placeLabel.hidden=!placePicker.hidden&&!unavailable;
      placeLabel.textContent=placePicker.hidden?label:unavailable?'סימון אינו זמין':'';
      placeStatus.title=[label,text].filter(Boolean).join(' · ');
    }
  }
  function setCaption(text){sourceCaption=text;renderCaption();}
  async function collection(){
    if(collectionData)return collectionData;
    if(!collectionPending)collectionPending=(async()=>{
      const embedded=JSON.parse(document.getElementById('decision-collection')?.textContent||'null');
      return embedded||await (await fetch('/municipalities/api/presentation')).json();
    })();
    try{return collectionData=await collectionPending;}catch(_){collectionPending=null;return null;}
  }
  function sendMap(){
    if(mapMessage)mapMessage.pick_location=!!root.pickResidentPoint;
    provider.send(mapMessage);
  }
  frame.addEventListener('load',sendMap);
  window.addEventListener('message',event=>{
    if(event.origin!==location.origin)return;
    if(event.source!==frame.contentWindow||!event.data||!provider.accept(event.data))return;
    if(event.data?.type==='municipal-map-object'){
      if(event.data.requestId===mapMessage?.requestId)showMapObject(event.data);
      return;
    }
    if(event.data?.type!=='municipal-map-status')return;
    if(event.data.status==='ready'){sendMap();return;}
    if(event.data.requestId!==mapMessage?.requestId)return;
    panel.dataset.mapRender=event.data.status;
    if(['rendered','unavailable','fallback','directory_failed'].includes(event.data.status)){
      panel.removeAttribute('data-map-positioning');
    }
    panel.setAttribute('aria-busy',String(event.data.status==='layers_loading'));
    if(Array.isArray(event.data.layer_statuses))layerReport=event.data.layer_statuses;
    if(event.data.provider){
      renderProvider=event.data.provider;
      panel.dataset.mapProvider=renderProvider;
      frame.title=provider.local?'מפה מקומית':'GovMap — סביבת המקום';
      syncLayers();renderCaption();
    }
    if(event.data.public_url&&fullMap)fullMap.href=event.data.public_url;
    if(event.data.status==='fallback'&&!contextData?.decision_map){
      const text=sourceCaption+' המעגל אינו זמין כרגע; מוצגת מפת התמצאות ללא מעגל.';
      caption.textContent=text;caption.title=text;fullCaption.textContent=text;
    }
    if(event.data.status==='unavailable')setCaption('המפה אינה זמינה כרגע. המיקום שנבדק נשמר לשימוש חוזר.');
  });
  function syncLayers(){
    switchMap.textContent=provider.local?'חזרה ל־GovMap':'מפה מקומית';
    switchMap.title=providerButton.title;
    source.hidden=provider.local;
    localSource.hidden=!provider.local;
    statusLine.querySelector('p:not([class])').hidden=provider.local;
    nationalMenu?.sync(layerReport);
    for(const check of layerBody.querySelectorAll('input[data-layer-id]')){
      const layer=currentLayers.find(x=>x.id===check.dataset.layerId);
      check.checked=layer?.checked||false;check.disabled=provider.local&&!!layer?.background;
      const statuses=(layer?.aliases||[]).map(alias=>layerReport.find(x=>x.alias===alias)?.status||'loading');
      const message=provider.local&&layer?.background?'לא זמינה במפה המקומית':!check.checked?'':density?.dataset.mode==='focus'?'שכבת רקע מוסתרת':layer?.objects?.length?(panel.dataset.mapRender==='rendered'?'עצמים מקומיים מוצגים במפה':panel.dataset.mapRender==='fallback'?'הסימונים לא נטענו':'ממתין להצגה במפה'):provider.local?(statuses.includes('unavailable')?'ללא כיסוי מקומי':'כיסוי מקומי חלקי'):statuses.every(x=>x==='enabled')?'הופעלה ב-GovMap':
        statuses.some(x=>x==='unavailable')?'חלק מהשכבה אינו זמין ב-GovMap':
        statuses.some(x=>x==='unconfirmed')?'הפעלת השכבה לא אושרה':'ממתין ל-GovMap…';
      const row=check.closest('label');
      if(row){
        row.dataset.layerStatus=message;
        const names=geographyQuestion?.focus.decision_mode && layer.objects?.map(id=>geographyQuestion.local_map.objects[id].name);
        row.title=[message,layer?.reason_he,layer?.limit_he,names&&names.join(' · ')].filter(Boolean).join(' · ');
      }
    }
    const imagery=currentLayers.find(l=>l.background);
    aerial.hidden=!imagery;
    aerial.disabled=provider.local;
    aerial.setAttribute('aria-pressed',String(!!imagery?.checked));
    aerial.textContent=provider.local?'ללא תצלום':imagery?.checked?'מפה רגילה':'תצלום אוויר';
    aerial.setAttribute('aria-label',aerial.textContent);
    aerial.title=[aerial.textContent,imagery?.limit_he].filter(Boolean).join(' · ');
    const active=currentLayers.filter(x=>x.checked),count=active.length;
    const available=currentLayers.filter(x=>!sourceOnly(x)).length;
    const hasCatalogue=currentLayers.some(x=>x.govmap_layers);
    layerCount.hidden=!hasCatalogue||!available||Boolean(density&&!count);
    layerCount.textContent=String(density?count:available);
    placesOnlyButton.hidden=(!contextData?.decision_map&&!geographyQuestion)||!count;
    const layerLabel='שכבות גאוגרפיות'+(contextData?.local_map?' מקומיות וארציות':contextData?.decision_map?' לכל המפה':'')+
      (hasCatalogue?' · '+available+' זמינות':'')+(count?' · '+count+' נבחרו':'');
    layerTitle.setAttribute('aria-label',layerLabel);layerTitle.title=layerLabel;layerBox.dataset.selectionSource=layerIntent;
    const nationalMode=nationalMenu?.dataset.selection;
    const origin=active.some(x=>x.national)?(nationalMode==='auto'?'שכבות במפה (הארציות נבחרו אוטומטית)':
      nationalMode==='saved'?'שכבות במפה (הארציות לפי העדפה שמורה)':'שכבות במפה (הארציות נבחרו ידנית)'):
      layerIntent==='custom'?'נבחרו ידנית':geographyQuestion?.focus.decision_mode?'לפי ההחלטות במפה':geographyQuestion?'לפי השאלה':storyPolicy?'לפי ציר ההתקדמות':contextData?.citizen_question||contextData?.question?'לפי השאלה':'לפי העניין';
    const failed=active.filter(layer=>layer.objects&&['unavailable','fallback'].includes(panel.dataset.mapRender)||layer.aliases.some(alias=>['unavailable','unconfirmed'].includes(layerReport.find(x=>x.alias===alias)?.status)));
    const pending=active.some(layer=>layer.objects&&panel.dataset.mapRender!=='rendered'||layer.aliases.some(alias=>!layerReport.find(x=>x.alias===alias)||layerReport.find(x=>x.alias===alias).status==='loading'));
    layerStatus.textContent=count?(failed.length?'לא אושרה הפעלה: '+failed.map(x=>x.label_he).join(' · '):pending?'מפעיל שכבות ב-GovMap…':
      (density?.dataset.mode==='focus'?'שכבות שנבחרו ומוסתרות':origin)+': '+active.map(x=>x.label_he).join(' · ')):
      layerIntent==='focus'?'מפת בסיס. אפשר להוסיף שכבות לכל המפה בתפריט השכבות.':
      layerIntent==='search'?'מפת בסיס — חיפוש כתובת או מקום':layerIntent==='custom'?'מפת בסיס — השכבות כובו':'מפת בסיס — ללא שכבות שנקבעו לעניין זה';
    layerStatus.title=provider.local?'מפה מקומית · כיסוי חלקי':layerStatus.textContent+(count&&contextData?.local_map&&!active.some(x=>x.national)?' · מוצגים עצמים מקומיים ליד המקום שנבחר.':count?' · GovMap קובע אילו פרטים מוצגים בקנה המידה הנוכחי. אישור הפעלה אינו מבטיח שקיימים פרטים באזור.':'');
    layerStatus.dataset.active=String(count>0&&!pending&&!failed.length);

  }
  function useDefaultMap(redraw=true){
    if(geographyQuestion?.national)geographyQuestion.national.manual=new Set();
    if(geographyQuestion)window.dispatchEvent(new Event('resident-geography-map-exit'));
    layerIntent='search';currentLayers.forEach(x=>x.checked=false);syncLayers();if(redraw)draw();
  }
  function hideOptions(){if(sharedSearch)return;options.hidden=true;input.setAttribute('aria-expanded','false');activeIndex=-1;input.removeAttribute('aria-activedescendant');}
  function mapURL(){
    const national=currentLayers.filter(layer=>layer.checked&&layer.national).map(layer=>layer.number);
    if(pickedPoint){
      const url=new URL(pickedPoint.place.url);
      if(national.length){
        const existing=(url.searchParams.get('lay')||'').split(',').filter(Boolean);
        url.searchParams.set('lay',[...new Set([...existing,...national])].join(','));
      }
      return url.href;
    }
    // A general settlement view restores map navigation without inventing a
    // decision location. Only a reviewed place feature receives a source marker.
    const url=new URL(geographyQuestion?.focus.map_url||navigationTarget?.url||reviewedFocus?.map_url||selectedFeature?.map_url||contextData?.municipality_overview?.map_url||'https://www.govmap.gov.il/');
    if(mapFocus?.local_only && mapFocus.center?.crs===2039)url.searchParams.set('c',mapFocus.center.x+','+mapFocus.center.y);
    if(mapFocus)url.searchParams.set('z',String((contextData?.decision_map||geographyQuestion)&&frame.clientWidth&&frame.clientHeight ?
      MunicipalMapFocus.fittedLevel(mapFocus,frame.clientWidth,frame.clientHeight) : mapFocus.level));
    for(const [key,value] of Object.entries({et:'1',bb:'1',zb:'1',rb:'1',in:'1'}))url.searchParams.set(key,value);
    const aliases=[...new Set(currentLayers.filter(x=>x.checked).flatMap(x=>x.national?[x.number]:x.aliases))];
    if(aliases.length)url.searchParams.set('lay',aliases.join(','));else url.searchParams.delete('lay');
    if(currentLayers.some(x=>x.checked&&x.background))url.searchParams.set('b','1');
    return url.href;
  }
  function draw(recenter=false){
    // Keep one provider map alive: changing layers must not undo manual zoom.
    const aliases=currentLayers.filter(x=>x.checked).flatMap(x=>x.aliases);
    if(!pickedPoint&&!contextData?.local_map&&density?.dataset.mode===mapMessage?.density?.mode&&geographyQuestion?.key===mapMessage?.selection_key&&geographyQuestion&&
      Number(currentLayers.some(x=>x.checked&&x.background))===mapMessage.background&&
      JSON.stringify(aliases)===JSON.stringify(mapMessage.layers)){
      syncLayers();renderCaption();return;
    }
    mapFocus=geographyQuestion?.focus||(!navigationTarget&&reviewedFocus)||MunicipalMapFocus.choose({place:selectedPlace,feature:selectedFeature,navigation:navigationTarget,data:contextData,collection:collectionData,params:new URL(location.href).searchParams});
    const selection=geographyQuestion?geographyQuestion.key:navigationTarget?'navigation:'+navigationTarget.url:contextKey+'|'+(selectedPlace?.id||'');
    if(selection!==mapSelection)overviewSelection='';
    const local=localSelection(contextData,mapFocus);
    if(local && navigationTarget && !geographyQuestion){mapFocus={...mapFocus,local_only:true,local_scope:local.atlas.itm_bounds,point_only:true,radius_m:0};}
    else if(local){
      mapFocus=MunicipalMapFocus.localFocus(mapFocus,local.atlas,local.options,currentLayers.filter(l=>l.checked&&!l.national).map(l=>l.id),local.records,selection,overviewSelection===selection);
    }
    if(pickedPoint&&local){
      // Only change the camera and add a contextual marker. Leave the source
      // shapes, selected layers and decision unchanged for the return trip.
      const {id,place,stop,notice,routes}=pickedPoint;
      const [x,y]=place.geometry.bounds;
      const {layer,symbol,name,geometry}=place, layerName=local.atlas.labels[layer];
      const marker={type:'point',symbol,style_key:stop?'selected-stop':'selected-place',background:true,layerObjectId:id,
        layer,layer_label_he:layerName,color:MunicipalMapFocus.mapSymbol(symbol).color,label_he:name,wkts:geometry.wkts,
        reference:{name,kind:stop?'stop':'point',context:layerName,evidence:true,
          comparisons:MunicipalMapFocus.comparisonLinks(local.atlas,place),
          ...(stop?{bus:{routes,notice}}:{}),note:[place.source,place.date].filter(Boolean).join(' · ')}};
      mapFocus={...mapFocus,center:{x,y,crs:2039},level:10,bounds:null,fit_radius_m:0,orientation_ring:null,
        circle_radius_m:0,radius_m:0,camera_key:selection+'~'+id,point_only:false,
        shapes:[...mapFocus.shapes.filter(s=>s.layerObjectId!==id),marker]};
    }
    if(mapFocus.local_only && contextData?.decision_map?.local_scope_note && !geographyQuestion)mapFocus.note_he=contextData.decision_map.local_scope_note+' '+(mapFocus.kind==='municipal-office'?'בניין המועצה מסומן להתמצאות.':mapFocus.note_he);
    if(density){
      const label=mapFocus.decision_mode?'החלטה בלבד':'מקומות בלבד';
      if(density.firstChild.textContent!==label)density.firstChild.textContent=label;
      // Keep the original fit and all primary locations. Source matches
      // and a deliberately inspected marker remain available in every view.
      if(density.dataset.mode==='focus'&&mapFocus.shapes?.some(s=>!s.background)){
        mapFocus={...mapFocus,shapes:mapFocus.shapes.filter(s=>!s.background||s.reference?.match_he||
          (pickedPoint&&s.layerObjectId===pickedPoint.id))};
      }
    }
    const notices=mapFocus.map_notices||[];
    discrepancies.hidden=!notices.length;
    discrepancies.replaceChildren(...notices.map(notice=>el('p',notice)));
    localLegend.hidden=!mapFocus.local_only||!mapFocus.shapes?.length;
    localLegend.replaceChildren();
    if(!localLegend.hidden){
      const shown=new Set(), primary=mapFocus.shapes.filter(s=>!s.background);
      for(const s of [...primary,...mapFocus.shapes.filter(s=>s.background)]){
        const style=MunicipalMapFocus.mapSymbol(s.symbol), item=el('span');
        const name=mapFocus.decision_mode && s.background?
          (local.options.get(s.layer)?.recommended&&!local.options.get(s.layer).contextOnly?'מקור · ':'רקע · ')+(s.layer_label_he||local.options.get(s.layer)?.label_he||style.label):
          s.layer_label_he||(!s.background&&(primary.length<=3||s.comparison_color||mapFocus.decision_mode)?s.label_he:style.label);
        if(inPreview && name===style.label && ['plan','area'].includes(s.symbol))continue;
        if(shown.has(name))continue;shown.add(name);
        const mark=objectSwatch(s.type,s.symbol,s.color);
        item.append(mark,document.createTextNode(name));localLegend.append(item);
      }
    }
    if(mapFocus.orientation_ring)localLegend.append(el('span','רדיוס התמצאות · '+mapFocus.orientation_ring.radius_m+' מ׳'));
    if(pickedPoint){
      const back=button('חזרה למפה הקודמת',()=>{
        pickedPoint=null;draw(true);layerTitle.focus({preventScroll:true});
      });
      const info=button(pickedPoint.stop?'תחנה '+pickedPoint.stop.stop_code:'פרטי המקום',()=>{
        const ref=mapFocus.shapes.find(s=>s.layerObjectId===pickedPoint.id).reference;
        openMapObject(pickedPoint.place.url,referenceCard(ref));
      });
      back.dataset.pointAction='back';
      info.dataset.pointAction='info';
      info.dataset.contextLayer=pickedPoint.place.layer;
      info.title=pickedPoint.place.name;
      localLegend.append(back,info);
      localLegend.hidden=false;
    }else if(local&&(mapFocus.decision_mode||mapFocus.question_layer_mode)){
      // Shortcuts and the full drawer share a single layer selection state.
      const candidates=currentLayers.filter(l=>(l.objects?.length||l.suggested&&l.aliases.length)&&(!l.otherSites||mapFocus.town_only)&&(!l.recommended||l.contextOnly));
      const score=l=>l.contextOnly?20:l.priority?5+l.priority:l.nameSearch?4:l.suggested?3:mapFocus.town_only?Number(['neighborhoods','transport'].includes(l.id)):Number(!!l.govmap_layers);
      for(const layer of candidates.sort((a,b)=>score(b)-score(a)).slice(0,2)){
        const count=layer.objects?.length?' ('+layer.objects.length+')':'';
        const toggle=button((layer.checked?'− ':'+ ')+layer.label_he+count,()=>{
          layer.checked=!layer.checked;layerIntent='custom';draw();
          localLegend.querySelector('[data-context-layer="'+layer.id+'"]')?.focus({preventScroll:true});
        });
        toggle.dataset.contextLayer=layer.id;
        toggle.setAttribute('aria-pressed',String(layer.checked));
        toggle.title=(layer.otherSites?'דוגמאות ברשות בלבד':'רקע ליד המקום')+' · '+(layer.objects||[]).map(id=>local.atlas.objects[id].name).join(' · ');
        localLegend.append(toggle);
      }
      localLegend.hidden=!localLegend.childElementCount;
    }
    if(typeof mapFocus.story_overview==='boolean'){
      const toggle=button(mapFocus.story_overview?'התמקדות ב'+mapFocus.story_lead.name:'הצגת כל המקומות',()=>{
        overviewSelection=overviewSelection===selection?'':selection;draw(true);
      });
      localLegend.append(toggle);
    }
    if(!localLegend.childElementCount)localLegend.hidden=true;
    if(local&&mapFocus.question_layer_mode&&!mapFocus.timeline_bounds){
      // The compact answer legend and mismatch notice float above GovMap.
      // Fit the answer into the remaining map without moving its coordinates.
      const bottom=(discrepancies.hidden?primary:discrepancies).getBoundingClientRect().bottom;
      mapFocus.toolbar_height=Math.max(0,Math.ceil(bottom-frame.getBoundingClientRect().top));
    }
    if(selection!==mapSelection){
      objectLookup?.abort();
      if(objectDialog.open)objectDialog.close();
    }
    recenter=mapFocus.camera_key && mapFocus.camera_key===mapMessage?.focus?.camera_key ? false :
      recenter||selection!==mapSelection;
    // Keep the previous place and the SDK's initial zoom out of sight when
    // the reader opens Map before the new selection is drawn.
    if(!mapMessage||recenter||mapFocus.camera_key!==mapMessage.focus.camera_key){
      panel.toggleAttribute('data-map-positioning',true);
    }
    mapSelection=selection;
    layerReport=currentLayers.filter(x=>x.checked).flatMap(x=>x.aliases).map(alias=>({alias,status:'loading'}));
    if(contextData?.decision_map)panel.dataset.mapRender='loading';
    renderProvider=mapFocus.provider;syncLayers();renderCaption();
    const url=mapURL();panel.setAttribute('aria-busy','true');
    mapMessage={type:'municipal-map-focus',requestId:++mapSequence,focus:mapFocus,decision_places:Boolean(contextData?.decision_map||geographyQuestion),
      density:density&&MunicipalMapFocus.densityPlan(density,currentLayers,nationalMenu,local?.atlas,
        pickedPoint?pickedPoint.place.geometry.wkts:geographyQuestion?.national?.anchors),
      background:currentLayers.some(x=>x.checked&&x.background)?1:0,
      layers:aliases,public_url:url,recenter,selection_key:selection};
    panel.dataset.mapFocus=mapFocus.kind;panel.dataset.mapRadius=String(mapFocus.radius_m);sendMap();
    if(fullMap){
      fullMap.href=url;
      fullMap.title=mapFocus.kind==='municipal-office'?'פתיחת אזור משרדי הרשות ב-GovMap':
        mapFocus.shapes?.length||mapFocus.point_only?'פתיחת האזור ב-GovMap. סימוני ההחלטה מוצגים במפה שבאתר.':fullMap.getAttribute('aria-label');
    }
    panel.dataset.mapScope=mapFocus.decision_mode?'decision':geographyQuestion?'resident-question':navigationTarget?'govmap-search':mapFocus.kind==='municipal-office'?'municipal-office':
      selectedFeature||reviewedFocus?.shapes?.length?'source-place':'municipality-overview';
    const city=contextData?.municipality_overview?.name_he;
    panel.setAttribute('aria-label',geographyQuestion?geographyQuestion.focus.label_he:navigationTarget?'חיפוש מקום: '+navigationTarget.label:reviewedFocus?reviewedFocus.label_he:selectedFeature?'מפה והקשר: '+selectedPlace.name_he:'מפת התמצאות'+(city?' — '+city:''));
    panel.querySelector('.nMapHeading').firstElementChild.textContent=selectedFeature?'מקומות מהפרוטוקולים':'מפת התמצאות'+(city?' — '+city:'');
  }
  function overviewCaption(){return (contextData?.municipality_overview?.name_he?'מוצגת מפת '+contextData.municipality_overview.name_he+' להתמצאות בלבד. ':'מוצגת מפה כללית להתמצאות בלבד. ')+'לא נקבע מיקום מדויק לעניין זה במקורות שנבדקו.';}
  function focusMap(){
    panel.scrollIntoView({block:'nearest',inline:'nearest'});
    frame.focus({preventScroll:true});
  }
  function navigationURL(candidate){
    if(candidate.local)return MunicipalMapFocus.pointURL(candidate.pin,[],9);
    // GovMap's public search returns Web Mercator points. Convert only the
    // viewport center to WGS84, which its share URLs accept; never save a match.
    const point=/^POINT\s*\(\s*([-+\d.e]+)\s+([-+\d.e]+)\s*\)$/i.exec(candidate.shape||'');
    if(!point)return null;
    const lon=Number(point[1])/6378137*180/Math.PI;
    const lat=Math.atan(Math.sinh(Number(point[2])/6378137))*180/Math.PI;
    if(!Number.isFinite(lon)||!Number.isFinite(lat)||Math.abs(lon)>180||Math.abs(lat)>90)return null;
    const url=new URL('https://www.govmap.gov.il/');
    url.searchParams.set('c',lon.toFixed(7)+','+lat.toFixed(7));
    url.searchParams.set('z',candidate.type==='street'?'9':'10');
    return url.href;
  }
  function withinLocalSearch(candidate){
    if(candidate.local)return true; // Checked in ITM against this edition's boundary.
    const rings=contextData?.local_map?.search_bounds;
    if(!rings)return true;
    const xy=/^POINT\s*\(\s*([-+\d.e]+)\s+([-+\d.e]+)\s*\)$/i.exec(candidate.shape||'');
    return Boolean(xy && MunicipalMapFocus.insideRings(Number(xy[1]),Number(xy[2]),rings));
  }
  function useNavigation(candidate,url){
    if(!withinLocalSearch(candidate)){setCaption('המקום מחוץ לתחום המפה המקומית.');return;}
    const extent=candidate.type==='street'?' · הרחוב בלבד; מספר הבית לא אומת. ':'. ';
    navigationTarget={url,label:candidate.text,kind:candidate.type,provider:candidate.local?'local':'govmap',caption:(candidate.local?'חיפוש מקומי · ':'GovMap: ')+candidate.text+extent+'תוצאת חיפוש לניווט, ללא אימות מול מקור ההחלטה.'};
    mapLookup.hidden=true;
    useDefaultMap(false);
    setCaption(navigationTarget.caption);
    draw(true);focusMap();
  }
  function govmapLookup(query){
    // Persistent lookup results are separate from reviewed decision bindings.
    const city=document.getElementById('narrative-municipality').value;
    const offline=async()=> (await import('/local-geography.js')).localSearch(query,city);
    if(provider.local)return offline();
    const lookupKey=city+'|'+query;
    if(lookupKey===lookupQuery&&lookupPending)return lookupPending;
    lookupController?.abort();
    const controller=new AbortController(),timeout=setTimeout(()=>controller.abort(),2800);
    lookupController=controller;lookupQuery=lookupKey;
    lookupPending=(async()=>{
      try{
        async function cachedPlan(text){
          try{return await get('geo-search',{q:text,municipality:city},controller.signal);}
          catch(error){if(controller.signal.aborted)throw error;return {};}
        }
        const saved=await cachedPlan(query);
        async function lookup(text,savedResult){
          if(savedResult&&savedResult.status!=='provider_error')return savedResult.data;
          let data;
          try{
            const response=await fetch('https://www.govmap.gov.il/api/search-service/autocomplete',{
              method:'POST',headers:{'Content-Type':'application/json'},signal:controller.signal,
              body:JSON.stringify({searchText:text,language:'he',isAccurate:false,maxResults:10})
            });
            if(!response.ok)throw Error('Provider unavailable');
            data=await response.json();
          }catch(error){if(controller.signal.aborted)throw error;data={results:[],suggestions:[],provider_error:true};}
          // A Reader navigation query stays in this view. Never persist it.
          return data;
        }
        let data=await lookup(query,saved.govmap);
        // Address leads are saved after source review. The alternate lookup
        // returns GovMap's own candidate and geometry, never Google coordinates.
        for(const alternative of saved.queries||[]){
          const plan=await cachedPlan(alternative);
          const extra=await lookup(alternative,plan.govmap);
          if(extra.results?.length){data=extra;break;}
        }
        if(data.provider_error||provider.local)return offline();
        return data;
      }catch(error){
        if(lookupController!==controller)throw error;
        return offline();
      }finally{clearTimeout(timeout);}
    })();
    return lookupPending;
  }
  function candidates(data){
    return (data.results?.length?data.results:data.suggestions||[])
      .map(candidate=>({candidate,url:navigationURL(candidate)})).filter(item=>item.url);
  }
  function searchStillCurrent(query,city){
    return query===(sharedSearch?sharedSearch.getQuery():input.value.trim())&&
      city===document.getElementById('narrative-municipality').value;
  }
  async function beginNavigation(query,city){
    const request=++navigationRequest;
    // The existing decision search may first change the displayed matter.
    // Settle that refresh before a live search takes ownership of the viewport.
    await refresh();
    const context=contextRequest;
    return ()=>request===navigationRequest&&context===contextRequest&&searchStillCurrent(query,city);
  }
  function resultGroup(label){
    const group=el('div',null,'protocolPlaceGroup');group.setAttribute('role','group');group.setAttribute('aria-label',label);
    group.append(el('div',label,'protocolPlaceGroupTitle'));options.append(group);return group;
  }
  function appendLiveResults(data,query,city,message){
    const group=resultGroup(data.local?'חיפוש מקומי · רחובות ומקומות':'כתובות ומקומות ב-GovMap');
    if(message)group.append(el('p',message,'protocolLookupMessage'));
    const matches=candidates(data);
    for(const {candidate,url} of matches){
      const choice=button('',async()=>{
        const valid=await beginNavigation(query,city);
        if(valid()){
          sharedSearch?.showMatch?.(candidate.text);
          useNavigation(candidate,url);
        }
      });
      choice.dataset.govmapId=candidate.id;
      choice.append(el('strong',candidate.text),el('small',candidate.type==='street'?'רחוב בלבד · ללא מיקום של מספר בית':candidate.type==='address'?'כתובת · הצגה במפה':candidate.type==='facility'?'מיקום המוסד · הכניסה לא אומתה':'מקום · הצגה במפה'));
      choice.setAttribute('role','option');group.append(choice);
    }
    if(!matches.length&&!message)group.append(el('p','לא נמצא מיקום. אפשר להוסיף שם יישוב או לשנות את הכתובת.'));
  }
  function offerLocations(data,query,city,message){
    options.replaceChildren();appendLiveResults(data,query,city,message);
    searchButtons=[...options.querySelectorAll('button')];options.hidden=false;activeIndex=-1;
    if(sharedSearch)sharedSearch.showPlaces();
    else {input.setAttribute('aria-expanded','true');input.focus({preventScroll:true});}
  }
  function addressWords(text) {
    return String(text||'').normalize('NFKC').toLocaleLowerCase()
      .replace(/["'״׳’]/g,'').replace(/[-־–,]/g,' ').trim().replace(/\s+/g,' ');
  }
  function exactAddress(matches,query) {
    const wanted=addressWords(query);
    const exact=matches.filter(({candidate:c})=>c.type==='address'&&!c.partial_match&&
      [c.text,c.originalText].some(name=>addressWords(name)===wanted||addressWords(name).startsWith(wanted+' ')));
    // The same house number may exist in several towns.
    return exact.length===1 ? exact[0] : null;
  }
  async function locate(query,city,lookupText=query,valid=null,addressOnly=false){
    const ready=valid||beginNavigation(query,city);
    setCaption('מחפש כתובת או מקום…');
    try{
      const [response,guard]=await Promise.all([govmapLookup(lookupText),ready]);valid=guard;if(!valid())return;
      let data=response;
      if(contextData?.local_map?.search_bounds){
        const allowed=(response.results||[]).filter(withinLocalSearch);
        data={...response,results:allowed,resultsCount:allowed.length,suggestions:(response.suggestions||[]).filter(withinLocalSearch)};
      }
      if(!data.local && addressOnly && lookupText.startsWith(query+' ')){
        const locality=addressWords(lookupText.slice(query.length));
        const local=c=>[c.text,c.originalText].some(name=>addressWords(name).endsWith(' '+locality));
        data={...data,results:data.results?.filter(local),suggestions:data.suggestions?.filter(local)};
      }
      if(data.provider_error)throw Error('GovMap unavailable');
      const matches=candidates(data);
      const choice=addressOnly ? (data.results?.length && exactAddress(matches,lookupText)) :
        data.results?.length===1&&matches.length===1&&!matches[0].candidate.partial_match&&matches[0];
      if(choice){
        useNavigation(choice.candidate,choice.url);return choice.candidate.text;
      }
      // A street suggestion is not an exact house location. Show ambiguous
      // matches in the header dropdown instead of silently leaving the map.
      const message=!matches.length?'לא נמצא מיקום לכתובת. אפשר לסמן נקודה ב״בסביבה שלי״.':
        !data.results?.length&&matches.some(x=>x.candidate.type==='street')?'יש לבחור מיקום מהרשימה. אם מופיע רחוב בלבד, לא נמצא מיקום מדויק למספר הבית.':
        'נמצאו כמה מקומות. יש לבחור את המקום המתאים מהרשימה.';
      setCaption(message);offerLocations(data,query,city,message);
    }catch(error){
      valid=await ready;
      if(valid()){
        setCaption('חיפוש GovMap אינו זמין כרגע. אפשר לנסות שוב.');
        lookupQuery='';lookupPending=null;
        offerLocations({results:[]},query,city,'חיפוש GovMap אינו זמין כרגע. אפשר לנסות שוב.');
      }
    }
  }
  async function selectPlace(place,fromSearch=false){
    const query=sharedSearch?sharedSearch.getQuery():input.value.trim();
    const city=document.getElementById('narrative-municipality').value;
    const valid=fromSearch?await beginNavigation(query,city):()=>true;
    if(!valid())return;
    const key=++placeRequest;hideOptions();
    try{
      const detail=place.id.startsWith('decision-map:')&&place.mentions?place:await get('place',{id:place.id,section});if(key!==placeRequest||!valid()||(city&&detail.municipality_id!==city))return;
      if(fromSearch && contextData?.local_map && !(detail.features?.length && detail.features.every(f=>f.map_symbol || (f.center?.crs===2039 && MunicipalMapFocus.insideRings(f.center.x,f.center.y,contextData.local_map.itm_bounds))))){
        setCaption('המקום אינו בין המקומות שנבדקו במפה המקומית.');return;
      }
      if(fromSearch||selectedPlace?.id!==detail.id){navigationTarget=null;mapLookup.hidden=true;mapLookup.replaceChildren();}
      selectedPlace=detail;selectedFeature=detail.features[0]||null;
      reviewedFocus=contextData?.decision_map && (!selectedFeature||selectedFeature.geometry)
        ? MunicipalMapFocus.reviewed([detail],contextData) : null;
      if(contextData?.local_map)installLayers(contextData);
      if(fromSearch){input.value=detail.name_he;sharedSearch?.showMatch?.(detail.name_he);useDefaultMap(false);}
      setCaption(selectedFeature?selectedFeature.limit_he:reviewedFocus?'':overviewCaption()+' '+(detail.limit_he||''));
      detailTitle.textContent=detail.name_he+' · '+(contextData?.decision_map&&detail.record_count===1?'אזכור במקור':detail.record_count+' אזכורים במקורות');
      detailBody.replaceChildren();
      for(const mention of detail.mentions){
        const item=el('div',null,'protocolPlaceMention');const a=el('a',(mention.date||'')+' · '+mention.title_he);a.href=mention.href;
        item.append(a,el('small',mention.role_he));
        if(contextData?.decision_map && mention.source_href){
          const original=el('a','עמוד '+mention.physical_page+' בפרוטוקול');original.href=mention.source_href;
          original.target='_blank';original.rel='noopener';item.append(original);
          if(mention.quote_he)item.append(el('q',mention.quote_he));
          if(mention.location_source_url){
            const source=el('a','המסמך שמזהה את מיקום האתר');
            source.href=mention.location_source_url;source.target='_blank';source.rel='noopener';item.append(source);
          }
        }
        detailBody.append(item);
      }
      if(contextData?.decision_map && selectedFeature?.source_url){
        const authority=el('a','המקור הגאוגרפי · '+selectedFeature.provider);authority.href=selectedFeature.source_url;
        authority.target='_blank';authority.rel='noopener';detailBody.append(authority);
      }
      details.hidden=false;
      // Keep the current map while resolving a missing location, rather than
      // loading the municipality overview immediately before the chosen place.
      if(selectedFeature||!fromSearch)draw(fromSearch);
      places.querySelectorAll('button').forEach(x=>x.setAttribute('aria-pressed',String(x.dataset.placeId===place.id)));
      if(fromSearch){
        focusMap();
        if(!selectedFeature && !detail.id.startsWith('decision-map:'))await locate(query,city,detail.name_he+' '+detail.municipality_he,()=>key===placeRequest&&valid());
        else if(!selectedFeature)draw(true);
      }
    }catch(error){setCaption(error.message);}
  }
  function showReviewedPlaces(defaults){
    placeRequest++;navigationTarget=null;selectedPlace=null;selectedFeature=null;
    reviewedFocus=MunicipalMapFocus.reviewed(defaults,contextData);
    if(contextData.local_map)installLayers(contextData);
    details.hidden=true;setCaption('');draw();
    places.querySelectorAll('button').forEach(b=>b.setAttribute('aria-pressed',String(b.dataset.placeId==='all')));
  }
  async function search(query=input.value,city=currentCity,govmapOnly=false){
    const id=++searchRequest;
    // Preserve the original saved-place search. Live address results are a
    // separate group and may include addresses absent from all decisions.
    const [saved,live]=await Promise.allSettled([
      govmapOnly?Promise.resolve({count:0,places:[]}):get('places',{q:query,municipality:city}),
      query.trim().length>=2?govmapLookup(query.trim()):Promise.resolve(null)
    ]);
    if(id!==searchRequest||!searchStillCurrent(query,city))return;
    options.replaceChildren();
    if(live.status==='fulfilled'&&live.value&&!live.value.provider_error)appendLiveResults(live.value,query,city);
    else if(live.status==='rejected'||live.value?.provider_error){
      resultGroup('כתובות ומקומות ב-GovMap').append(el('p','חיפוש GovMap אינו זמין כרגע. אפשר לנסות שוב.'));
      lookupQuery='';lookupPending=null;
    }
    if(saved.status==='fulfilled'){
      const data=saved.value;
      if(data.count||!query){
        const group=resultGroup('מקומות המוזכרים בהחלטות');
        if(!data.count)group.append(el('p','אין מקומות מתויגים ברשות זו.'));
        for(const place of data.places){
          const b=button('',()=>selectPlace(place,true));b.dataset.placeId=place.id;b.setAttribute('role','option');
          b.append(el('strong',place.name_he),el('small',place.municipality_he+' · '+place.record_count+' אזכורים · '+(place.features.length?'מיקום או אזור שנבדקו':'חיפוש מיקום ב-GovMap')));
          group.append(b);
        }
      }
    }else resultGroup('מקומות המוזכרים בהחלטות').append(el('p','רשימת המקומות אינה זמינה כרגע.'));
    searchButtons=[...options.querySelectorAll('button')];searchButtons.forEach((b,i)=>b.id='protocol-option-'+i);
    options.hidden=false;if(!sharedSearch)input.setAttribute('aria-expanded','true');activeIndex=-1;
    // Complete a single provider result or saved place. Partial matches
    // and suggestions keep the typed query until someone chooses one.
    if(query && searchButtons.length===1){
      const only=searchButtons[0];
      if(only.dataset.placeId)return saved.value.places[0].name_he;
      return live.value?.results?.find(c=>String(c.id)===only.dataset.govmapId && !c.partial_match)?.text;
    }
  }
  if(sharedSearch){
    input.disabled=true;
    searchBox.hidden=true;
    sharedSearch.registerPlaces({results:options,search,navigate:locate,warmAddress:q=>govmapLookup(q).catch(()=>{}),clear(){
      searchRequest++;navigationRequest++;lookupController?.abort();lookupQuery='';lookupPending=null;
      options.replaceChildren();searchButtons=[];
    }});
  }else{
    input.addEventListener('input',()=>{searchRequest++;hideOptions();options.replaceChildren();searchButtons=[];if(input.value.trim())useDefaultMap();clearTimeout(searchTimer);searchTimer=setTimeout(search,120);});
    input.addEventListener('focus',()=>search());
    input.addEventListener('keydown',event=>{
    if(event.key==='Escape'){hideOptions();return;}
    if(['ArrowDown','ArrowUp'].includes(event.key)&&searchButtons.length){
      event.preventDefault();activeIndex=(activeIndex+(event.key==='ArrowDown'?1:-1)+searchButtons.length)%searchButtons.length;
      searchButtons.forEach((b,i)=>b.setAttribute('aria-selected',String(i===activeIndex)));
      input.setAttribute('aria-activedescendant',searchButtons[activeIndex].id);searchButtons[activeIndex].scrollIntoView({block:'nearest'});
    }else if(event.key==='Enter'&&activeIndex>=0){event.preventDefault();searchButtons[activeIndex].click();}
    });
  }
  document.addEventListener('click',event=>{if(!searchBox.contains(event.target))hideOptions();if(!layerBox.contains(event.target))layerBox.open=false;});
  document.addEventListener('keydown',event=>{if(event.key==='Escape'&&layerBox.open){layerBox.open=false;layerTitle.focus();}});
  async function refresh(){
    if(root.dataset.loaded!=='true')return;
    const params=new URL(location.href).searchParams;
    const keyFields=['municipality','record','history','scope','event','citizen_question','connection','profile','search_place'];
    if(params.get('research')==='1')keyFields.push('research','view');
    const key=keyFields.map(x=>params.get(x)||'').join('|');
    if(key===contextKey)return contextPending;contextKey=key;
    // Use the actual scope, not a question ID left in the URL by navigation.
    // Focusing another event in the same matter preserves an address override;
    // selecting a different matter restores its own automatic layer choices.
    const selectedScope=params.get('scope')||(params.get('history')?'history:'+params.get('history'):params.get('record')?'record:'+params.get('record'):params.get('connection')?'connection:'+params.get('connection'):params.get('profile')?'profile:'+params.get('profile'):'');
    const nextMatter=[params.get('municipality'),selectedScope,params.get('citizen_question'),params.get('search_place')].join('|');
    let changed=nextMatter!==matterKey;matterKey=nextMatter;
    const request=++contextRequest;placeRequest++;
    panel.toggleAttribute('data-map-refreshing',true);
    if(!sharedSearch){searchRequest++;hideOptions();}
    function resetSelection(){if(!sharedSearch)input.value='';layerIntent='question';selectedPlace=null;selectedFeature=null;reviewedFocus=null;navigationTarget=null;mapLookup.hidden=true;mapLookup.replaceChildren();}
    if(changed)resetSelection();
    currentCity=params.get('municipality')||'';
    const task=(async()=>{
    try{
      const research=params.get('research')==='1';
      const contextParams={...Object.fromEntries(params),section};
      const focusedDecision=document.getElementById('narrative-timeline-detail');
      // A linked timeline keeps its scope while the evidence and map follow the focused record.
      if(research&&contextParams.scope?.startsWith('record:')&&focusedDecision&&!focusedDecision.hidden&&
        contextParams.event===focusedDecision.dataset.eventId&&focusedDecision.dataset.episodeId){
        contextParams.record=focusedDecision.dataset.episodeId;
        contextParams.scope='record:'+contextParams.record;
      }
      const [data]=await Promise.all([get('context',contextParams),research?null:collection()]);
      if(request!==contextRequest)return;
      // The research map already receives its place evidence and city overview.
      // Only the older map needs the full collection to recognize civic topics.
      if(research&&!data.decision_map){await collection();if(request!==contextRequest)return;}
      if(!changed&&data.decision_map&&JSON.stringify(data.record_ids)!==JSON.stringify(contextData?.record_ids)){
        changed=true;resetSelection();
      }
      if(contextData?.municipality_id!==data.municipality_id)backgroundChoice=null;
      contextData=data;details.hidden=true;details.open=false;
      if(geographyQuestion && geographyQuestion.city!==data.municipality_id)geographyQuestion=null;
      if(unmappedQuestion && unmappedQuestion.city!==data.municipality_id)unmappedQuestion=null;
      if(storyPolicy && storyPolicy.city!==data.municipality_id)storyPolicy=null;
      if(!data.decision_map)reviewedFocus=null;
      // Recommendations still appear first in the menu. Drawing the recorded
      // place itself does not require a whole-city thematic layer.
      if(layerIntent==='question')layerIntent=defaultLayerIntent(data);
      if(!data.decision_map&&layerIntent==='focus')layerIntent='question';
      contextTitle.textContent=data.citizen_question?.question_he||data.question?.question_he||'המקומות הקשורים לעניין המוצג';
      citizenBanner.replaceChildren();citizenBanner.hidden=!data.citizen_question;
      if(data.citizen_question)citizenBanner.append(el('small','שאלה לתושב · '+data.citizen_question.aspect_he),el('h3',data.citizen_question.question_he));
      places.replaceChildren();
      places.hidden=contextTitle.hidden=!(data.decision_map&&data.places.length>1);
      const defaultIds=new Set(data.decision_map?.default_places);
      const defaults=data.places.filter(p=>defaultIds.has(p.id));
      function pickPlace(id){
        if(data.decision_map)usePlaceBackground();
        const place=data.places.find(p=>p.id===id);
        if(place)selectPlace(place);else showReviewedPlaces(defaults);
      }
      placePicker.replaceChildren();
      if(data.decision_map&&data.places.length>1){
        if(defaults.length>1)placePicker.add(new Option('כל המקומות המסומנים ('+defaults.length+')','all'));
        for(const place of data.places){
          const title=MunicipalMapFocus.placeLabel(place,true);
          placePicker.add(new Option(title,place.id));
        }
        placePicker.onchange=()=>pickPlace(placePicker.value);
      }
      if(defaults.length>1){
        const all=button('כל המקומות',()=>pickPlace('all'));all.dataset.placeId='all';places.append(all);
      }
      for(const place of data.places){const b=button(place.name_he,()=>pickPlace(place.id));b.dataset.placeId=place.id;places.append(b);}
      const defaultFocus=data.local_map&&data.decision_map ? MunicipalMapFocus.reviewed(defaults,data) : null;
      installLayers(data,defaultFocus);
      setCaption(data.places.length?'בחירת מקום מציגה את מיקומו או את מגבלת הזיהוי שלו.':overviewCaption());
      updateCoverage(data);
      // Prefer the most precise reviewed reference. A parcel or city name
      // sorted earlier in Hebrew must not hide a separately reviewed address.
      const ranked=data.places.filter(p=>p.features.length).sort((a,b)=>{
        const ranks={address:0,facility:1,neighborhood:2,municipality:3,default:4};
        const rank=p=>ranks[MunicipalMapFocus.choose({place:p,feature:p.features[0],data}).kind];
        return rank(a)-rank(b);
      });
      if(linkedPlace){
        const id=linkedPlace, reveal=revealLinkedPlace;
        linkedPlace=null;
        revealLinkedPlace=false;
        useDefaultMap(false);
        await selectPlace(data.places.find(p=>p.id===id)||{id});
        if(reveal&&request===contextRequest)focusMap();
      }
      else if(!changed&&navigationTarget){setCaption(navigationTarget.caption);draw();}
      else if(!changed&&selectedPlace&&(layerIntent==='search'||data.decision_map&&data.places.some(p=>p.id===selectedPlace.id)))await selectPlace(selectedPlace);
      else if(defaults.length>1)showReviewedPlaces(defaults);
      else if(defaults.length===1)await selectPlace(defaults[0]);
      else if(data.places.length)await selectPlace(ranked[0]||data.places[0]);
      else if(data.decision_map)showReviewedPlaces([]);
      else {selectedPlace=null;selectedFeature=null;draw();}
    }catch(error){setCaption(error.message);contextKey='';}
    finally{if(request===contextRequest)panel.removeAttribute('data-map-refreshing');}
    })();
    contextPending=task;
    return task;
  }
  const coverage=el('details',null,'protocolArchive');coverage.append(el('summary','כיסוי המקורות וחיפוש בארכיון'));
  const coverageText=el('p');const archiveForm=el('form');const archiveInput=el('input');archiveInput.type='search';archiveInput.placeholder='מילים או מספר החלטה במסמכים';archiveInput.setAttribute('aria-label','חיפוש במסמכי הארכיון');archiveInput.required=true;
  const archiveAll=el('input');archiveAll.type='checkbox';archiveAll.id='protocol-search-all';const allLabel=el('label');allLabel.append(archiveAll,document.createTextNode('כל הרשויות בארכיון'));
  const submit=el('button','חיפוש במקורות');submit.type='submit';const archiveResults=el('div',null,'protocolArchiveResults');archiveResults.setAttribute('aria-live','polite');
  archiveForm.append(archiveInput,allLabel,submit);coverage.append(coverageText,archiveForm,archiveResults);document.getElementById('narrative-discovery').append(coverage);
  function updateCoverage(data){const c=data.coverage;coverageText.textContent=`${c.inventory.documents.toLocaleString('he-IL')} מסמכים בקטלוג · ${c.inventory.text_pages.toLocaleString('he-IL')} עמודים בחיפוש. באוסף העירוני המוצג: ${c.municipalities_items} פריטים ממקורות שנבדקו. חיפוש טקסט אינו בדיקה סמנטית מלאה. ${c.inventory.statuses.image_only_needs_text} מסמכים ללא טקסט לחיפוש; ${c.inventory.statuses.sealed_not_opened} מקורות סגורים.`;}
  let archiveOffset=0,archiveQuery='',archiveCity='';
  async function archiveSearch(append=false){
    if(!append){archiveOffset=0;archiveQuery=archiveInput.value;archiveCity=archiveAll.checked?'':currentCity;archiveResults.replaceChildren(el('p','מחפש במקורות…'));}
    try{
      const data=await get('archive',{q:archiveQuery,municipality:archiveCity,offset:archiveOffset});
      if(!append)archiveResults.replaceChildren(el('p',`${data.count} התאמות בעמודי מקור. הטקסט וההקשרים טרם נבדקו סמנטית.`));
      if(data.partial_query_match&&!append)archiveResults.append(el('small','נמצאו התאמות לחלק ממילות החיפוש.'));
      archiveResults.querySelector('button')?.remove();
      for(const result of data.results){const a=el('a',result.municipality_he+' · עמוד '+result.page);a.href=result.source_href;a.target='_blank';a.rel='noopener';archiveResults.append(a);}
      archiveOffset+=data.results.length;
      if(archiveOffset<data.count)archiveResults.append(button('הצגת תוצאות נוספות',()=>archiveSearch(true)));
    }catch(error){archiveResults.replaceChildren(el('p',error.message));}
  }
  archiveForm.addEventListener('submit',event=>{event.preventDefault();archiveSearch();});
  const observer=new MutationObserver(()=>{clearTimeout(refreshTimer);refreshTimer=setTimeout(refresh,60);});
  observer.observe(document.getElementById('narrative-account'),{childList:true,subtree:true,attributes:true});
  observer.observe(document.getElementById('narrative-timeline'),{childList:true,subtree:true,attributes:true});
  observer.observe(root,{attributes:true,attributeFilter:['data-loaded']});
  window.addEventListener('municipal-search-route',({detail:{query,fromSearch}})=>{
    linkedPlace=query.get('search_place');
    revealLinkedPlace=Boolean(fromSearch&&linkedPlace);
    if(linkedPlace)contextKey='';
    refresh();
  });
  window.addEventListener('popstate',refresh);refresh();
})();
