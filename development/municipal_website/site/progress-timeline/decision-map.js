// Only the decisions in the current card strip or chronology can supply sites.
// A map preview changes the geographic focus without replacing the reader's list.
function townFocus(pack, maps) {
  const {geometry,url,date}=pack.local_map.municipality_area;
  const name='תחום שיפוט · '+pack.name;
  const area={id:pack.city,name_he:name,kind:'area',geometry};
  const place={...area,features:[area]};
  const focus=maps.reviewed([place],{places:[place]});
  focus.shapes=[{type:'polygon',symbol:'area',label_he:name,wkts:geometry.wkts,site_ids:[],
    reference:{name,kind:'polygon',evidence:true,context:'תחום הרשות להתמצאות בלבד',
      note:'גבול הרשות אינו מציין את שטח הביצוע. מועד בדיקת המפה: '+date,
      links:[{label:'גבולות רשויות · GovMap',href:url}]}}];
  return focus;
}

function entryFor(item,ui) {
  const event=ui.stageFor(item.source);
  return {...item,record:item.record_id,date:event.display_date,year:Number(event.observed?.slice(0,4)),
    summary:event.body,sites:item.places.filter(p=>p.object),names:item.places.filter(p=>!p.fallback)};
}

// Precision belongs to this mention. A park, road or institution can also
// occur as the primary subject in a different decision.
function precisionText(place) {
  if(!place.orientation_only)return '';
  if(place.use==='optional')return 'הקשר בלבד';
  if(place.kind==='street')return 'רחוב או צומת להתמצאות';
  if(place.kind==='plan')return 'תחום תוכנית להתמצאות';
  if(['neighborhood','zone','area'].includes(place.kind))return 'אזור בלבד';
  return 'נקודת ייחוס בלבד';
}

function locationText(item) {
  if(item.unlocated_subject)return item.unlocated_subject+' · המיקום לא אומת';
  if(!item.names.length)return 'תחום הרשות להתמצאות בלבד · לא זוהה אתר מסוים';
  const first=item.names[0];
  if(!item.sites.length&&item.context_layer){
    return item.context_layer.title+' · '+item.context_layer.places.length+' סימונים בשכבה נפרדת';
  }
  if(first.use==='off_map')return first.name+' · כיוון בלבד, מחוץ למפה';
  if(first.role==='external_destination')return first.name+' · ללא סימון מקומי';
  const extra=item.names.length>1?' ועוד '+(item.names.length-1):'';
  if(!item.sites.length)return first.name+extra+' · אזכור במקור ללא מיקום מאומת';
  const approximate=item.sites.every(p=>p.orientation_only);
  const label=item.sites.length===1?precisionText(item.sites[0]):'להתמצאות בלבד';
  return (approximate?label+' · ':'')+first.name+extra;
}

// Choose subjects before measuring the map. Only a vote's own places may
// appear on it. Another vote can help rank those places, never supply a pin.
function timelineScope(pack,rows,hint) {
  if(rows.length<2)return null;
  const identity=p=>p.entity_id||p.site_id;
  const independent=row=>row.places.filter(p=>p.object&&!p.context_for);
  const votes=rows.map(independent).filter(sites=>sites.length);
  if(!votes.length)return null;
  const solo=votes.filter(sites=>sites.length===1).map(sites=>identity(sites[0]));
  const common=solo.find(id=>votes.every(sites=>sites.some(p=>identity(p)===id)));
  const strong=common&&solo.length>=2;
  const repeated=p=>votes.filter(sites=>sites.some(s=>identity(s)===identity(p))).length>1;
  // A published story may name several streets or districts. Use complete
  // name tokens only to rank already located subjects in a bundled decision.
  const words=text=>String(text||'').match(/[\p{L}\p{N}]+/gu)||[];
  const cityWords=new Set(words(pack.name));
  const names=new Set(words(hint).filter(word=>word.length>=3&&!cityWords.has(word)&&/\p{L}/u.test(word)));
  const byRecord=new Map(),boxes=[];
  for(const row of rows){
    const main=independent(row);
    let keep=main;
    if(main.length>1&&solo.length){
      const matches=main.filter(p=>common?identity(p)===common:solo.includes(identity(p))||
        words(p.name.split('·')[0]).some(word=>names.has(word)));
      // A source point inside a retained plan can describe the same location
      // under an older designation. Keep both references and their caveats.
      if(matches.length){
        const objects=pack.decision_places.objects;
        const areas=matches.map(p=>objects[p.object].rings).filter(Boolean);
        keep=main.filter(p=>{
          const {type,bounds}=objects[p.object].geometry;
          return matches.includes(p)||!common&&repeated(p)||type==='point'&&areas.some(rings=>
            globalThis.MunicipalMapFocus.insideRings(bounds[0],bounds[1],rings));
        });
      }
    }
    const parents=new Set(keep.map(p=>p.site_id));
    const sites=row.places.filter(p=>p.object&&(main.length===keep.length||
      parents.has(p.site_id)||parents.has(p.context_for)));
    byRecord.set(row.record_id,sites);
    for(const p of sites)boxes.push(pack.decision_places.objects[p.object].geometry.bounds);
  }
  if(!boxes.length)return null;
  const bounds=[0,1,2,3].map(i=>(i<2?Math.min:Math.max)(...boxes.map(b=>b[i])));
  for(const i of [0,1]){
    const pad=Math.max(0,140-(bounds[i+2]-bounds[i]))/2;
    bounds[i]-=pad;bounds[i+2]+=pad;
  }
  const key=[pack.city,'timeline',...rows.map(r=>r.record_id),...bounds].join('|');
  return {byRecord,bounds,key,strong};
}

function setTimelineCamera(focus,scope){
  const [x,y,u,v]=scope.bounds;
  Object.assign(focus,{bounds:scope.bounds,timeline_bounds:scope.bounds,camera_key:scope.key,
    center:{x:(x+u)/2,y:(y+v)/2,crs:2039},fit_radius_m:Math.max(u-x,v-y)/2});
}

export function decisionMap(doc,ui,evidence,sync) {
  const {el,link,verifiedCopy}=ui,win=doc.defaultView;
  const strip=el('section','','pt-decision-map');
  strip.hidden=true;
  strip.setAttribute('aria-label','החלטות ומקומות במפה');
  const dialog=el('dialog','','pt-map-sources');
  dialog.setAttribute('aria-label','מה מסומן במפה ומדוע');
  doc.body.append(dialog);
  let selectionKey='',preview='',view=null,renderKey='',site='',expanded=false;
  let contextOwner='',contextObject='';
  function showContext(owner='',object=''){
    if(dialog.open)dialog.close();
    contextOwner=owner;contextObject=object;
    sync();
    strip.querySelector('[data-map-context],.pt-map-why')?.focus({preventScroll:true});
  }
  function button(text,action){
    const node=el('button',text);
    node.type='button';
    node.addEventListener('click',action);
    return node;
  }
  function choose(value,focusControl){
    preview=value;site=contextOwner=contextObject='';expanded=false;
    sync();
    if(focusControl)strip.querySelector(focusControl)?.focus({preventScroll:true});
  }
  function stageButton(record){
    if(view?.focus.decision_mode!=='progress'||!strip.querySelector('select')||
       ![...strip.querySelector('select').options].some(o=>o.value===record))return null;
    const show=button('במפה',()=>{
      choose(record);
      // The mobile timeline scrolls below the map. Bring the result back
      // into view when a resident selects a stage near the end of the list.
      strip.closest('#narrative-map')?.scrollIntoView({block:'center'});
    });
    show.dataset.mapStage=record;
    show.setAttribute('aria-pressed',String(preview===record));
    return show;
  }
  function sources(entries,reason,focus){
    const close=button('סגירה',()=>dialog.close());
    const head=el('header');
    head.append(el('h2','מה מסומן במפה ומדוע'),close);
    dialog.replaceChildren(head);
    if(reason)dialog.append(el('p',reason));
    for(const message of focus.map_notices||[])dialog.append(el('p',message,'pt-map-warning'));
    for(const row of entries){
      const article=el('article');
      article.append(el('h3',row.date+' · '+row.title),el('p',row.summary));
      const note=view.local_map.decisions[row.record]?.note;
      if(note&&!focus.map_notices.includes(note))article.append(el('p',note,'pt-map-warning'));
      const pages=el('div','','pt-map-pages');
      for(const page of row.source.pages)pages.append(link('עמ׳ '+page,verifiedCopy(row.source.sha,page),'',true));
      pages.append(link('מסמך ההחלטה',row.source.url,'',true));
      article.append(pages);
      if(row.unlocated_subject)article.append(el('p','מיקום שטרם אומת: '+row.unlocated_subject,'pt-map-warning'));
      for(const mention of row.uncertain_mentions||[]){
        article.append(el('p','שם לא ברור במקור · עמ׳ '+mention.page+' שורה '+mention.row+' · ללא סימון','pt-map-warning'));
      }
      if(row.non_site_context?.length)article.append(el('p','נושאים נוספים ללא סימון במפה · '+row.non_site_context.join(' · ')));
      const layer=row.context_layer;
      const linked=new Set();
      if(layer){
        article.append(el('h4',layer.title),button('הצגת השכבה במפה',()=>showContext(row.record)));
        for(const place of layer.places){
          const group=el('div','','pt-context-reference');
          group.append(el('strong',place.name+' · להתמצאות בלבד'),el('p',place.limit));
          for(const id of place.mention_ids||[]){
            const mention=row.places.find(p=>p.site_id===id);
            if(!mention)continue;
            linked.add(id);
            const pages=mention.evidence?.pages||[];
            const label=mention.name+(pages.length?' · עמ׳ '+pages.join(', '):'');
            group.append(link(label,mention.source_url,'',true));
          }
          group.append(link('המקום במפת המקור',place.map_url,'',true));
          for(const item of place.role_links||[])group.append(link(item.label,item.href,'',true));
          group.append(button('התמקדות במקום',()=>showContext(row.record,place.object)));
          article.append(group);
        }
        if(row.places.some(p=>!linked.has(p.site_id)))article.append(el('h4','מקומות ואזכורים נוספים בהחלטה'));
      }
      for(const place of row.places){
        if(linked.has(place.site_id))continue;
        const group=el('div','','pt-map-reference');
        const label=place.fallback?'תחום הרשות בלבד':!place.object?'אזכור ללא סימון':
          precisionText(place)||'מקום מתועד';
        group.append(el('strong',place.name+' · '+label),el('p',place.limit));
        if(place.aliases?.length)group.append(el('p','שמות נוספים · '+place.aliases.join(' · ')));
        for(const item of place.connections||[]){
          group.append(el('p',item.limit),link(item.name,item.source_url,'',true));
        }
        const url=place.map_url||place.source_url;
        if(url){
          const pages=place.evidence?.pages||[];
          group.append(link('מקור המיקום'+(!place.map_url&&pages.length?' · עמ׳ '+pages.join(', '):''),url,'',true));
        }
        for(const item of place.role_links||[])group.append(link(item.label,item.href,'',true));
        if(place.object && row.sites.length>1){
          group.append(button('התמקדות במקום',()=>{
            dialog.close();preview=row.record;site=place.object;contextOwner=contextObject='';sync();
          }));
        }
        article.append(group);
      }
      dialog.append(article);
    }
    dialog.showModal();
    dialog.scrollTop=0;
  }
  function clear(){
    if(dialog.open)dialog.close();
    strip.hidden=true;
    selectionKey=renderKey=preview=site=contextOwner=contextObject='';
    view=null;
  }
  function update(pack,mode,group,state,stage=''){
    if(!group?.selected.length || !pack?.local_map?.municipality_area?.geometry || !win.MunicipalMapFocus){
      clear();return null;
    }
    const primary=group.selected[0];
    const progress=mode==='progress',related=mode==='native';
    const rows=progress && group.timeline.length?group.timeline:related?[primary,...group.related]:[primary];
    const key=[pack.city,mode,stage,group.anchor,primary.record_id,state.issue?.place,...rows.map(r=>r.record_id)].join('|');
    if(selectionKey!==key){
      selectionKey=key;site=contextOwner=contextObject='';expanded=false;
      preview=stage||(related && group.related.length?(state.paired?group.anchor:group.related[0].record_id):primary.record_id);
    }
    const nextKey=[key,preview,site,expanded,contextOwner,contextObject].join('|');
    if(renderKey===nextKey)return view;
    if(dialog.open)dialog.close();
    const entries=rows.map(row=>entryFor(row,ui));
    const current=entries.find(row=>row.record===primary.record_id)||entries[0];
    const target=entries.find(row=>row.record===preview)||current;
    // Context is an explicit, reversible view of one decision. Do not let it
    // supply a comparison match, a project location or a timeline extent.
    const context=entries.find(row=>row.record===contextOwner&&row.context_layer);
    const all=!context&&progress&&preview==='*';
    const compare=!context&&related&&target!==current&&!site;
    const active=context||(compare?current:target);
    const visible=context?[context]:all?entries:compare?[current,target]:[target];
    // A single budget vote may contain unrelated projects. Start with the
    // directly shared places, retaining the full vote in the sources dialog.
    const common=new Set(compare?target.sites.filter(p=>current.sites.some(s=>s.object===p.object)).map(p=>p.object):[]);
    const scope=!context&&!related&&!site?timelineScope(pack,group.timeline,state.issue?.place):null;
    const scoped=scope&&(progress||scope.strong&&!expanded&&target.sites.length>0);
    const narrow=compare&&common.size>0&&!expanded;
    const shown=visible.map(row=>{
      if(context){
        const sites=row.context_layer.places.filter(p=>!contextObject||p.object===contextObject);
        return {...row,places:sites,sites,names:sites};
      }
      const selected=site?row.sites.filter(p=>p.object===site):
        narrow?row.sites.filter(p=>common.has(p.object)):
        scoped?scope.byRecord.get(row.record):null;
      if(!selected||selected.length===row.sites.length)return row;
      return {...row,places:selected,sites:selected,names:selected};
    });
    const deferred=context?[]:visible.filter((row,i)=>row!==shown[i]);
    const extraSites=compare&&common.size?visible.flatMap(row=>row.sites.filter(p=>!common.has(p.object))):
      !progress&&scope?.strong?target.sites.filter(p=>!scope.byRecord.get(target.record)?.includes(p)):[];
    const extras=new Set(extraSites.map(p=>p.object)).size;
    const atlas=pack.local_map;
    const title=context?context.context_layer.title:all?'כל השלבים בציר':active.date+' · '+active.title;
    const mapped=evidence.decisionView(shown,nextKey,title);
    const focus=mapped?.focus||townFocus(pack,win.MunicipalMapFocus);
    const ownerIds=shown.map(row=>row.record);
    const emptyStage=progress&&scope&&!mapped;
    const location=emptyStage&&active.context_layer?active.context_layer.title+' · שכבת הקשר נפרדת':
      emptyStage?'אין מיקום מאומת לשלב הזה · מוצג אזור הציר בלבד':
      locationText(shown[visible.indexOf(active)]);
    const direct=compare && (current.record===group.anchor||target.record===group.anchor);
    const relation=direct?ui.relationFor(group.anchor,target.record===group.anchor?current.record:target.record):null;
    const reason=compare&&!direct?'שתי ההחלטות מקושרות להחלטה שממנה נפתחה הרשימה. ההשוואה אינה קובעת קשר ישיר ביניהן.':
      [relation?.reason_he,relation?.limit_he].filter(Boolean).join(' ');
    const shared=common.size>0;
    const mappedCount=shown.filter(row=>row.sites.length).length;
    const distinct=new Set(shown.flatMap(row=>row.sites.map(p=>p.object)));
    const index=entries.indexOf(active);
    const sharedSites=shared?[...current.sites,...target.sites].filter(s=>common.has(s.object)):[];
    const comparison=shared?(sharedSites.every(p=>p.orientation_only)?'סימון משותף להתמצאות · ':'סימון משותף · ')+sharedSites[0].name:
      !current.sites.length&&!target.sites.length?'לשתי ההחלטות אין אתר מאומת · תחום הרשות בלבד':
      !current.sites.length?'סימון רק בהחלטה להשוואה · '+locationText(target):
      !target.sites.length?'סימון רק בהחלטה הנבחרת · '+location:
      location+' ↔ '+locationText(target);
    const details=context?(contextObject?location:active.date+' · '+active.title):all?mappedCount+' מתוך '+entries.length+' שלבים עם סימון · מקומות שונים: '+distinct.size:
      compare?comparison:
      location;
    const notices=new Map();
    if(context){
      focus.layer_record_ids=[];
      focus.context_owner=context.record;
      notices.set('context',context.context_layer.note);
      if(contextObject)notices.set('reference',shown[0].sites[0].limit);
    }
    for(const shape of focus.shapes){
      const owners=shown.filter(row=>row.places.some(p=>p.object===shape.style_key));
      if(!owners.length)continue;
      const secondary=!owners.some(row=>row.record===active.record);
      if(secondary || compare || all){
        shape.comparison_color=secondary?'#ad521e':'#58368c';
        shape.secondary=secondary;
        const role=all?owners.map(r=>entries.findIndex(e=>e.record===r.record)+1).join(', ') :
          owners.length>1?'משותף':secondary?'להשוואה':'נבחרה';
        shape.label_he=role+' · '+shape.label_he;
      }
      const claims=owners.flatMap(row=>row.sites.filter(p=>p.object===shape.style_key));
      if(claims.length&&claims.every(p=>p.orientation_only)){
        const label=precisionText(claims[0]);
        shape.reference.note=label+' · '+shape.reference.note;
        shape.label_he=label+' · '+shape.label_he;
      }
      const dates=owners.map(row=>row.date+' · '+row.title);
      if(new Set(shape.site_ids).size>1){
        // Several facilities can share a registered coordinate. Preserve
        // each facility's name and do not manufacture separate entrances.
        notices.set(shape.style_key,'סימון משותף במפה · '+shape.reference.name+' · '+shape.reference.note);
      }
      shape.reference.note=dates.join(' / ')+' — '+shape.reference.note;
      for(const id of shape.site_ids){
        const note=atlas.site_notices?.[id];
        if(!note)continue;
        const from=atlas.site_context_from?.[id];
        const later=owners.some(row=>row.year<from);
        notices.set(id,later?'מידע מאוחר יותר ('+from+'): '+note:note);
        if(later)shape.later_context=true;
      }
    }
    // Omitted components stay discoverable in the source list. Their layers
    // must not reintroduce other sites or overwrite the active site's note.
    if(deferred.length)focus.layer_record_ids=visible.filter(row=>!deferred.includes(row)).map(row=>row.record);
    if(emptyStage){
      focus.shapes=[];
      focus.layer_record_ids=[];
      notices.set('unlocated',active.context_layer?.note||
        (active.unlocated_subject&&atlas.decisions[active.record]?.note)||
        'ההחלטה אינה מזהה אתר שניתן לסמן. המפה נשארת באזור הציר ללא סימון לשלב זה.');
    }
    const rules=(focus.layer_record_ids||ownerIds).map(id=>atlas.decisions[id]).filter(Boolean);
    if(!notices.size){
      for(const rule of rules)if(rule.note)notices.set(rule.note,rule.note);
    }
    const unresolved=shown.flatMap(row=>row.places.filter(p=>!p.fallback&&!p.object));
    // Inventory citations can identify a provider layer even without geometry.
    // Offer that layer without asserting that its current objects existed then.
    const inventory=new Set(unresolved.map(p=>/^govmap:(\d+):/.exec(p.site_id)?.[1]).filter(Boolean));
    const cited=Object.keys(atlas.event_layers||{}).filter(id=>
      atlas.event_layers[id].govmap_layers?.some(n=>inventory.has(String(n))));
    const layers=[...new Set([...cited,...rules.flatMap(rule=>rule.layers)])];
    if(!mapped && cited.length)notices.set('inventory',unresolved.find(p=>p.site_id.startsWith('govmap:')).limit);
    if(!mapped && !notices.size && unresolved.length)notices.set('mention',unresolved[0].limit);
    const lead=shown[visible.indexOf(active)]?.sites[0];
    if(mapped && !notices.size && lead?.orientation_only)notices.set('orientation',lead.limit);
    if(progress&&deferred.length)notices.set('extras','מקומות נוספים בהחלטה זמינים דרך ״מקומות ומקורות״.');
    if(!mapped&&!emptyStage)focus.search_names=[...new Set(unresolved.filter(p=>!p.use&&p.kind!=='city'&&p.kind!=='schedule').map(p=>p.name))];
    // Keep the camera still between votes sharing the same documented geometry.
    const ids=shown.flatMap(row=>row.places.filter(p=>p.object).map(p=>p.object));
    Object.assign(focus,{kind:'decision-view',decision_mode:mode,label_he:title,note_he:details,
      map_notices:[...notices.values()],town_only:!mapped&&!emptyStage,camera_key:pack.city+'/sites/'+[...new Set(ids)].sort().join(',')});
    // A shared marker should also stay clear of automatically drawn nearby
    // stops in a two-vote comparison. Both votes still own their citations.
    const frame=scoped?scope:narrow&&common.size===1?timelineScope(pack,shown):null;
    if(frame)setTimelineCamera(focus,frame);
    else if(!context&&progress&&!scope&&!site&&entries.length>1){
      // Only an entirely unlocated chronology uses jurisdiction-scale context.
      setTimelineCamera(focus,{bounds:atlas.municipality_area.geometry.bounds,key:pack.city+'/jurisdiction'});
    }
    view={city:pack.city,key:nextKey,record_ids:ownerIds,focus,local_map:atlas,layers};
    renderKey=nextKey;
    strip.hidden=false;strip.dataset.mode=mode;
    for(const b of doc.querySelectorAll('[data-map-stage]')){
      b.setAttribute('aria-pressed',String(progress && preview===b.dataset.mapStage));
    }
    const caption=el('div','','pt-map-caption');
    caption.setAttribute('aria-live','polite');
    const prefix=!context&&progress&&!all?'שלב '+(index+1)+' מתוך '+entries.length+' · ':'';
    const headline=el('strong',prefix+(compare?'נבחרה · ':'')+title);
    headline.title=headline.textContent;
    const sub=el('span',details);sub.title=details;
    caption.append(headline,sub);
    const actions=el('div','','pt-map-actions');
    if(!context&&(related||progress)&&entries.length>1){
      const menu=el('select');
      menu.setAttribute('aria-label',progress?'שלב במפה':'השוואת החלטות במפה');
      if(progress)menu.add(new win.Option('כל השלבים יחד','*'));
      for(const row of entries){
        const label=related&&row===current?'ללא השוואה':(related?'מול ':'')+row.date+' · '+row.title;
        menu.add(new win.Option(label,row.record));
      }
      menu.value=all?'*':target.record;
      menu.addEventListener('change',()=>choose(menu.value,'select'));
      actions.append(menu);
      if(progress){
        const step=offset=>{
          const dest=entries[index+offset];
          const b=button(offset<0?'הקודם':'הבא',()=>choose(dest.record,'select'));
          b.disabled=all||!dest;return b;
        };
        actions.append(step(-1),step(1));
      }
    }
    if(extras){
      const toggle=button(expanded?(compare?'צמצום ההשוואה':'חזרה למוקד הציר'):'עוד '+extras+' מקומות',()=>{
        expanded=!expanded;sync();
        strip.querySelector('[data-expand-peer]')?.focus({preventScroll:true});
      });
      toggle.dataset.expandPeer=target.record;
      toggle.setAttribute('aria-expanded',String(expanded));
      toggle.title=compare?'כל המקומות בשתי ההחלטות':'כל המקומות בהחלטה';
      actions.append(toggle);
    }
    const layersHere=visible.filter(row=>row.context_layer);
    if(context||layersHere.length===1){
      const owner=layersHere[0];
      const toggle=button(context?(progress?'חזרה לציר':related?'חזרה להשוואה':'חזרה להחלטה'):owner.context_layer.button,
        ()=>showContext(context?'':owner.record));
      toggle.dataset.mapContext=owner.record;
      toggle.title=owner.context_layer.title;
      toggle.setAttribute('aria-pressed',String(Boolean(context)));
      actions.append(toggle);
    }
    if(!context&&site)actions.append(button(progress?'חזרה לציר':'חזרה להחלטה',()=>choose(preview,'.pt-map-why')));
    // The map host replays its last selection and layers when its iframe
    // signals readiness. Recover the provider without navigating the page.
    const retry=button('טעינה חוזרת של המפה',()=>{
      const frame=doc.getElementById('layout-govmap');
      if(!frame)return;
      panel.dataset.mapRender='loading';
      panel.setAttribute('aria-busy','true');
      frame.contentWindow.location.reload();
    });
    retry.className='pt-map-retry';
    actions.append(retry);
    const why=button(!context&&layersHere.length>1?'שכבות ומקורות':'מקומות ומקורות',()=>sources(visible,reason,focus));
    why.className='pt-map-why';why.setAttribute('aria-haspopup','dialog');
    actions.append(why);
    strip.replaceChildren(caption,actions);
    const panel=doc.getElementById('narrative-map');
    if(strip.parentNode!==panel)panel.append(strip);
    return view;
  }
  return {update,clear,stageButton};
}
