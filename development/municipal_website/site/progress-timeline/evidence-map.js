// Use only the decisions already linked to this question or shown on this timeline.
// A locator belongs to one decision; a neighborhood overlay only describes where it lies.
export function evidenceMaps(doc, nav, ui) {
  const win=doc.defaultView;
  const {el, detailLink, link, recordLink, verifiedCopy}=ui;
  const bar=el('div','','pt-evidence-map-tools');
  bar.hidden=true;
  const colors=['#653983','#00746d','#a64622','#315a97','#826017','#596831'];
  const layers={zones:{label:'גבולות שכונות',color:'#5c7084'},plans:{label:'תחומי תכניות',color:'#9a6437'},
    transit:{label:'תחנות עד 300 מ׳',color:'#176577'}};
  let pack=null, current=null, currentToken='', dismissedStage='';

  function book(kind,id) {
    return makeBook(kind,id,ui.scope(kind,id));
  }
  function makeBook(kind,id,scope){
    if (!scope || !pack?.decision_places?.records || scope.city!==pack.city) return null;
    const entries=scope.entries.map(entry=>({...entry,places:pack.decision_places.records[entry.record] || []}));
    return {...scope,kind,id,entries,located:entries.filter(entry=>entry.places.length)};
  }
  function mapLink(title,kind,id,css='pt-show-map') {
    const a=detailLink(title,kind,id,css);
    a.removeAttribute('aria-haspopup');a.removeAttribute('aria-controls');
    a.addEventListener('click',event=>{
      if (!event.button && !event.metaKey && !event.ctrlKey && !event.shiftKey && !event.altKey)
        win.requestAnimationFrame(()=>doc.getElementById('narrative-map')?.scrollIntoView({block:'nearest'}));
    });
    return a;
  }
  function entryLink(kind,id) {
    if(kind==='stage')return null;
    const b=book(kind,id);
    if (!b) return null;
    if (!b.located.length) return b.broad
      ? el('p','להחלטות המקושרות לסיפור אין מקום מסוים שאפשר לסמן על סמך המקורות.','pt-metadata') : null;
    if(b.broad)return null;
    const title=kind==='timeline'?'מפת ההחלטות בציר':'מקומות בהחלטות המקושרות לשאלה';
    return mapLink(title,'evidence-map',kind+'~'+id);
  }
  function collect(entries) {
    const result=new Map();
    for (const entry of entries) for (const place of entry.places) {
      if (!result.has(place.object)) result.set(place.object,[]);
      result.get(place.object).push({entry,place});
    }
    return result;
  }
  function selection(token, suppliedBook) {
    const [kind,id,rid='',flags='']=token.split('~');
    const b=suppliedBook||book(kind,id);
    if (!b?.located.length || (rid && !b.located.some(e=>e.record===rid))) return null;
    const entries=rid?b.located.filter(e=>e.record===rid):b.located;
    const objects=collect(entries), allObjects=collect(b.located);
    const areas=[...new Set([...objects.keys()].flatMap(k=>pack.decision_places.objects[k].areas))];
    const stops=new Map(),borderNotes=[],coverageNotes=[];
    for(const [key,mentions] of objects){
      const obj=pack.decision_places.objects[key],name=mentions[0].place.name;
      for(const [area,metres] of Object.entries(obj.near_boundary_m||{})){
        const f=pack.decision_places.context[area];
        borderNotes.push({source:f.source,text:name+' · כ־'+metres+' מ׳ מגבול '+f.name_he+'. השיוך מתייחס לנקודה בלבד.'});
      }
      if(obj.transit_coverage==='outside')coverageNotes.push(name+' נמצא מחוץ לתחום נתוני התחבורה שנבדקו. אין כאן מידע על התחנות בסביבתו.');
      if(obj.transit_coverage==='edge')coverageNotes.push(name+' סמוך לקצה נתוני התחבורה שנבדקו. ייתכנו תחנות נוספות מעבר לתחום הבדיקה.');
      for(const stop of obj.stops||[]){
        if(!stops.has(stop.id))stops.set(stop.id,[]);
        stops.get(stop.id).push(mentions[0].place.name+' · '+stop.metres+' מ׳ בקו אווירי');
      }
    }
    const options=pack.local_map?[]:Object.keys(layers).filter(source=>source==='transit'?stops.size>0:
      areas.some(k=>pack.decision_places.context[k]?.source===source));
    const enabled=options.filter(k=>flags.split(',').includes(k));
    return {b,rid,objects,allObjects,areas,stops,options,enabled,borderNotes,coverageNotes};
  }
  function focusFor(s) {
    const {b,objects,allObjects,enabled,rid,areas,stops}=s;
    const allKeys=[...allObjects.keys()];
    const places=[], shapes=[], styles=[];
    for (const [key,mentions] of objects) {
      const obj=pack.decision_places.objects[key], symbol=obj.symbol||'landmark';
      const color=pack.local_map?win.MunicipalMapFocus.mapSymbol(symbol).color:colors[allKeys.indexOf(key)%colors.length];
      const name=[...new Set(mentions.map(m=>m.place.name))].join(' / ');
      const note=[...new Set(mentions.map(m=>m.place.limit))].join(' ');
      const links=mentions.filter(({entry})=>entry.record)
        .map(({entry})=>({label:entry.date+' · '+entry.title,href:recordLink(entry.record,true).href}));
      const references=[...new Map(mentions.map(({place})=>[place.sha,place])).values()];
      for(const p of references){
        links.push(...(p.role_links||[]));
        links.push({label:'מקור המיקום · '+p.provider,href:verifiedCopy(p.sha)});
        if(p.map_url)links.push({label:'המקום במפת המקור',href:p.map_url});
        else if(p.source_url)links.push({label:'פרסום המקור',href:p.source_url});
      }
      places.push({id:key,name_he:name,kind:mentions[0].place.kind,geometry:obj.geometry});
      shapes.push({type:obj.geometry.type,wkts:obj.geometry.wkts,label_he:name,color,style_key:key,
        symbol:pack.local_map?symbol:undefined,place_kind:mentions[0].place.kind,site_ids:mentions.map(m=>m.place.site_id),rings:obj.rings,
        reference:{name,note,links,evidence:true,kind:obj.geometry.type==='point'?mentions[0].place.kind:obj.geometry.type}});
      styles.push({label:name,color,type:obj.geometry.type,symbol:pack.local_map?symbol:null});
    }
    const p={id:b.id,name_he:b.title,features:places};
    const focus=win.MunicipalMapFocus.reviewed([p],{places:[p]});
    const background=[];
    for (const key of areas) {
      const f=pack.decision_places.context[key],layer=layers[f.source];
      if (enabled.includes(f.source)) background.push({type:'polygon',wkts:f.wkts,color:layer.color,
        label_he:f.name_he,style_key:'context-'+f.source,background:true});
    }
    // Fit nearby stops from the outset, so switching the layer preserves a
    // resident's pan/zoom. No routes or walking-distance circles are drawn.
    if(stops.size&&!pack.local_map){
      let [x0,y0,x1,y1]=focus.bounds;
      for(const [key,distances] of stops){
        const f=pack.decision_places.context[key], [x,y]=f.xy;
        x0=Math.min(x0,x);y0=Math.min(y0,y);x1=Math.max(x1,x);y1=Math.max(y1,y);
        if(enabled.includes('transit')){
          const source=pack.sources.transit, name=f.name_he+' · תחנה '+f.code;
          background.push({type:'point',wkts:f.wkts,color:layers.transit.color,label_he:name,
            style_key:'context-transit',background:true,reference:{name,kind:'stop',evidence:true,
              note:distances.join(' / ')+'. המרחק אינו מסלול הליכה. לוח מתוכנן ל־'+source.as_of+'.',
              links:[{label:source.title,href:source.url}]}});
        }
      }
      focus.bounds=[x0,y0,x1,y1];focus.center={x:(x0+x1)/2,y:(y0+y1)/2,crs:2039};
      focus.fit_radius_m=Math.max(focus.fit_radius_m, (x1-x0)/2,(y1-y0)/2);
      focus.map_url='https://www.govmap.gov.il/?c='+focus.center.x+','+focus.center.y+'&z='+focus.level;
    }
    const note=b.located.length===b.entries.length?'לכל ההחלטות המוצגות יש מקום מתועד.':
      'מקום מתועד ב־'+b.located.length+' מתוך '+b.entries.length+' החלטות.';
    const camera=[pack.city,b.kind,b.id,rid].join('~');
    Object.assign(focus,{kind:'resident-question',label_he:b.title,note_he:note+' אפשר לבחור החלטה כדי להתמקד במקום שלה.',
      shapes:[...background,...shapes],styles,camera_key:camera,multi_location:true});
    if(b.broad&&!rid&&objects.size>1&&pack.local_map){
      // Start a place-led story at its first cited site's documented footprint.
      // A comparative story without a named footprint keeps the shared overview.
      const lead=b.located[0],site=lead.places[0],atlas=pack.local_map;
      const nearby=new Set(Object.values(atlas.near[site.site_id]||{}).flat());
      const rule=atlas.decisions[lead.record];
      const areas=(rule?.fit_context===false
        ? lead.places.map(p=>pack.decision_places.objects[p.object])
        : Object.values(rule?.specific||{}).flat().filter(id=>nearby.has(id)).map(id=>atlas.objects[id])
      ).filter(f=>f?.geometry.type==='polygon');
      if(areas.length===1)focus.story_lead={name:site.name,bounds:areas[0].geometry.bounds};
    }
    const record_ids=(rid?[rid]:b.located.map(e=>e.record).filter(Boolean));
    const selectedLayers=pack.local_map?[...new Set(record_ids.flatMap(id=>pack.local_map.decisions[id]?.layers||[]))]:[];
    return {city:pack.city,key:camera+'~'+enabled.join(','),layers:selectedLayers,focus,local_map:pack.local_map,record_ids};
  }
  function change(rid,enabled) {
    const {b}=current;
    const parts=[b.kind,b.id,rid,enabled.join(',')];
    while (!parts.at(-1)) parts.pop();
    nav.open('evidence-map',parts.join('~'),true);
  }
  function controls(s,token) {
    bar.replaceChildren();bar.hidden=!s;
    if (!s) return;
    const toolbar=doc.querySelector('.protocolMapPrimary');
    if (toolbar && toolbar.nextElementSibling!==bar) toolbar.after(bar);
    const {b,rid,options,enabled}=s;
    if (b.located.length>1) {
      const select=el('select');select.setAttribute('aria-label','התמקדות בהחלטה במפה');
      select.append(new win.Option('כל המקומות יחד',''));
      for(const e of b.located) select.append(new win.Option(e.date+' · '+e.title,e.record));
      select.value=rid;select.addEventListener('change',()=>{change(select.value,enabled);bar.querySelector('select')?.focus({preventScroll:true});});
      bar.append(select);
    }
    for(const k of options){
      const label=el('label'),check=el('input');check.type='checkbox';check.checked=enabled.includes(k);check.dataset.context=k;
      check.addEventListener('change',()=>{
        change(rid,check.checked?[...enabled,k]:enabled.filter(v=>v!==k));
        bar.querySelector('input[data-context="'+k+'"]')?.focus({preventScroll:true});
      });
      label.append(check,doc.createTextNode(layers[k].label));bar.append(label);
    }
    bar.append(detailLink('מה מסומן ומדוע?','evidence-key',token,'pt-map-link'));
    if(b.kind!=='timeline')bar.append(detailLink(b.broad?'חזרה לסיפור':b.kind==='stage'?'חזרה להחלטה':'חזרה לשאלה',b.kind,b.id,'pt-map-link'));
    const end=el('button','סיום תצוגת המפה','pt-map-link');end.type='button';
    end.addEventListener('click',()=>{
      if(nav.detail().has('stage'))win.dispatchEvent(new win.Event('resident-geography-map-exit'));
      else nav.open('','',true);
    });
    bar.append(end);
    const legend=el('ul','','pt-evidence-legend');legend.setAttribute('aria-label','המקומות המסומנים');
    for(const style of s.view.focus.styles.slice(0,4)){
      const item=el('li'),swatch=el('span','','pt-evidence-symbol');
      swatch.dataset.type=style.type;swatch.style.color=style.color;
      if(style.type==='point'&&style.symbol){swatch.dataset.type='icon';swatch.style.cssText='width:18px;height:18px;border:0;background:center/contain no-repeat url("'+win.MunicipalMapFocus.mapSymbol(style.symbol).url+'")';}
      const role={polygon:'תחום',point:'נקודת ייחוס',line:'תוואי'}[style.type];
      swatch.setAttribute('role','img');swatch.setAttribute('aria-label',role);swatch.title=role;
      item.append(swatch,doc.createTextNode(style.label));legend.append(item);
    }
    if(s.view.focus.styles.length>4){
      const more=el('li');more.append(detailLink('כל '+s.view.focus.styles.length+' המקומות','evidence-key',token,'pt-map-link'));
      legend.append(more);
    }
    bar.append(legend);
    if(enabled.includes('transit'))bar.append(el('small','עד שתי תחנות לכל נקודת ייחוס, לפי מרחק בקו אווירי.','pt-map-measure'));
    if(enabled.some(k=>k==='zones'||k==='plans'))bar.append(el('small','גבולות רקע שמכילים נקודת ייחוס.','pt-map-measure'));
    for(const n of s.borderNotes.filter(n=>enabled.includes(n.source)))bar.append(el('small',n.text,'pt-map-measure'));
    if(rid || enabled.includes('transit') || s.objects.size===1){
      for(const note of s.coverageNotes)bar.append(el('small',note,'pt-map-measure'));
    }
  }
  function sync(kind,token) {
    if(kind!=='stage' || token!==dismissedStage)dismissedStage='';
    // A stage dialog also activates the same selection as its map bookmark.
    if(kind==='stage' && !dismissedStage){
      token='stage~'+token;
      kind='evidence-map';
    }
    if (!['evidence-map','evidence-key'].includes(kind)) {
      if(currentToken){current=null;currentToken='';controls(null);}
      return null;
    }
    if (!pack || !win.MunicipalMapFocus) return null;
    // The visible timeline can change while the same fragment is bookmarked.
    const s=selection(token);
    if(!s){current=null;currentToken='';controls(null);return null;}
    const sig=JSON.stringify([pack.city,token,s.b.entries.map(e=>e.record)]);
    if(currentToken!==sig){currentToken=sig;current=s;current.view=focusFor(s);controls(s,token);}
    return current.view;
  }
  function stageMapToken(id) {
    return current?.b.kind==='stage' && current.b.id===id ? 'stage~'+id : '';
  }
  function dismissStageMap(id) { dismissedStage=id; }
  function detail(kind,token) {
    if(kind!=='evidence-key'||!current) return null;
    const {b,allObjects,objects,areas,stops,enabled,rid}=current;
    const body=[], colorsByKey=[...allObjects.keys()];
    for(const [key,mentions] of objects){
      const group=el('section','','pt-map-evidence'), h=el('h3'),swatch=el('span','','pt-map-swatch');
      swatch.style.backgroundColor=pack.local_map?win.MunicipalMapFocus.mapSymbol(pack.decision_places.objects[key].symbol).color:colors[colorsByKey.indexOf(key)%colors.length];
      const name=[...new Set(mentions.map(m=>m.place.name))].join(' / ');
      h.append(swatch,doc.createTextNode(name));group.append(h);
      for(const {place,entry} of mentions){
        group.append(el('p',place.limit));
        const row=el('div','','pt-links');
        row.append(recordLink(entry.record,true),link('מקור המיקום · '+place.provider,verifiedCopy(place.sha),'',true));
        if(place.map_url)row.append(link('המקום במפת המקור',place.map_url,'',true));
        else if(place.source_url)row.append(link('פרסום המקור',place.source_url,'',true));
        group.append(row);
      }
      body.push(group);
    }
    const contextAreas=areas.map(k=>pack.decision_places.context[k]).filter(f=>enabled.includes(f.source));
    if(contextAreas.length){
      const group=el('section');group.append(el('h3','שכבות רקע בנקודות שסומנו'));
      for(const source of enabled.filter(k=>k!=='transit')){
        const names=contextAreas.filter(f=>f.source===source).map(f=>f.name_he);
        const s=pack.sources[source];const row=el('p',names.join(' · ')+' — ');
        row.append(link(s.title+' · '+s.as_of,s.url,'',true));group.append(row);
      }
      group.append(el('p','הגבולות כוללים נקודת ייחוס שסומנה. החפיפה הגאוגרפית כשלעצמה אינה מעידה שההחלטה חלה בכל השטח.'));
      for(const n of current.borderNotes.filter(n=>enabled.includes(n.source)))group.append(el('p',n.text));
      body.push(group);
    }
    for(const note of current.coverageNotes)body.push(el('p',note,'pt-metadata'));
    if(enabled.includes('transit')){
      const group=el('section');group.append(el('h3','תחנות בקרבת המקומות המסומנים'));
      for(const [key,distances] of stops){
        const f=pack.decision_places.context[key];
        group.append(el('p',f.name_he+' ('+f.code+') — '+distances.join(' / ')));
      }
      group.append(el('p','נבחרו עד שתי התחנות הקרובות לכל נקודת ייחוס מתוך הנסיעות המתוכננות שנבדקו. מרחק בקו אווירי אינו זמן הליכה או אישור להסעת תלמידים.'));
      const s=pack.sources.transit;group.append(link(s.title+' · '+s.as_of,s.url,'',true));body.push(group);
    }
    const unlocated=b.entries.filter(e=>!e.places.length);
    if(!rid && unlocated.length){
      const group=el('section');group.append(el('h3','החלטות ללא מקום מסומן'));
      for(const e of unlocated)group.append(recordLink(e.record,true));
      body.push(group);
    }
    body.push(mapLink('חזרה למפה','evidence-map',token));
    return {title:'מה מסומן במפה · '+b.title,body};
  }
  let implicitStory;
  function storyView(id){
    if(!id||!pack?.decision_places)return null;
    if(implicitStory?.id!==id||implicitStory.pack!==pack){
      const s=selection('question~'+id);
      implicitStory={pack,id,view:s?.b.broad?focusFor(s):null};
    }
    return implicitStory.view;
  }
  // Exact names can narrow a bundled vote. Otherwise retain the reviewed
  // places of the answer's linked decisions and explain that scope.
  let lastInterest;
  function interestView(kind,id,record,nativeScope) {
    if(!pack?.local_map || !win.MunicipalMapFocus)return null;
    const key=JSON.stringify([kind,id,record,nativeScope]);
    if(lastInterest?.key===key && lastInterest.pack===pack)return lastInterest.view;
    const b=nativeScope ? makeBook(kind,id,nativeScope) : book(kind,id);
    // An answer may cite a different place from its linked vote, such as the
    // current operator's clinic in a question linked to a historic lease.
    const question=kind==='question' && pack.decision_places?.interest?.[id];
    if(b && question?.places.length){
      const context={places:question.places};
      const selected=selection(kind+'~'+id,{...b,located:[context]});
      const view=focusFor(selected);
      view.key+='~interest~'+record;
      Object.assign(view.focus,{camera_key:view.key,interest_question:true,note_he:question.note});
      view.layers=question.layers;
      lastInterest={key,pack,view};
      return view;
    }
    if(!b?.located.length)return null;
    if(b.broad)return storyView(id);
    const normalize=s=>s.normalize('NFKC').replace(/[״׳"']/gu,'').replace(/[^\p{L}\d]+/gu,' ').trim();
    const title=' '+normalize(b.title)+' ';
    const named=b.located.map(entry=>{
      const matched=new Set(entry.places.filter(place=>{
        const name=normalize(place.name.split(' · ')[0]);
        return name.length>=3 && title.includes(' '+name+' ');
      }).map(place=>place.site_id));
      return {...entry,places:entry.places.filter(place=>matched.has(place.site_id) || matched.has(place.context_for))};
    }).filter(e=>e.places.length);
    const located=named.length?named:b.located;
    const s=selection(kind+'~'+id,{...b,located});
    const view=focusFor(s);
    view.key+='~interest~'+record;
    view.focus.camera_key=view.key;
    view.focus.interest_question=true;
    const hasPairedContext=named.some(e=>e.places.some(p=>p.context_for));
    view.focus.note_he=hasPairedContext
      ? 'מוצגים המקום שנזכר בשאלה וההקשר התכנוני שנבדק עבורו.'
      : named.length?'מקומות שנזכרו בשאלה ונקשרו להחלטות במקור.':
        'מקומות בהחלטות המקושרות לשאלה. שכבות הרקע מתארות את סביבתם.';
    // Use the documented type of facility and the decision's reviewed layer
    // order. The renderer enables at most two layers with local matches.
    const bySymbol={health:['health_sites','neighborhoods'],sport:['sport_sites','neighborhoods'],
      school:['schools','preschools','neighborhoods'],park:['plans','cadaster'],industry:['industry','plans'],
      area:['neighborhoods','plans','statistics'],plan:['plans','cadaster'],commerce:['neighborhoods','cadaster'],
      street:['neighborhoods','transport'],building:['cadaster','neighborhoods']};
    // A reviewed area next to an approximate pin already supplies geographic
    // context. Use its decision's layer choices without inferring a parcel.
    const contextual=hasPairedContext?[]:[...s.objects.keys()].flatMap(k=>bySymbol[pack.decision_places.objects[k].symbol]||[]);
    const explicit=view.record_ids.flatMap(r=>Object.keys(pack.local_map.decisions[r]?.specific||{}));
    view.layers=[...new Set([...explicit,...(named.length?contextual:[]),...view.layers,...contextual,'neighborhoods',...(view.layers.includes('cadaster')?['blocks']:[])])];
    // The facility and sport directories can both list the same pool.
    // Prefer the specialist directory when all the selected sites are sports sites.
    if([...s.objects.keys()].every(k=>pack.decision_places.objects[k].symbol==='sport') &&
       located.some(e=>e.places.some(p=>pack.local_map.near[p.site_id]?.sport_sites?.length))){
      view.layers=view.layers.filter(k=>k!=='facilities');
    }
    // A neighborhood locator is often its published midpoint. General plans
    // and the parcel beneath that point do not identify the streets in a vote.
    const onlyAreaPoints=located.every(e=>e.places.every(p=>
      ['neighborhood','area','street'].includes(p.kind) && pack.decision_places.objects[p.object].geometry.type==='point'));
    if(onlyAreaPoints && view.layers.includes('neighborhoods')){
      view.layers=view.layers.filter(k=>!['plans','cadaster','blocks'].includes(k)||explicit.includes(k));
    }
    if(located.every(e=>e.places.every(p=>p.orientation_only))){
      view.layers=view.layers.filter(k=>!['plans','cadaster','blocks'].includes(k)||explicit.includes(k));
      const hasNeighborhood=located.some(e=>e.places.some(p=>pack.local_map.near[p.site_id]?.neighborhoods?.length));
      if(!hasNeighborhood && !explicit.length)view.layers.push('statistics');
      view.focus.note_he=located[0].places[0].limit;
    }
    lastInterest={key,pack,view};return view;
  }
  function setPack(value){if(pack!==value){pack=value;currentToken='';current=null;controls(null);}}
  return {setPack,storyView,interestView,entryLink,sync,stageMapToken,dismissStageMap,detail,ready:()=>Boolean(pack?.decision_places?.records)};
}
