import {evidenceMaps} from "/progress-timeline/evidence-map.js";
import {$,esc,button,ic,json,reader} from "./catalog.js";
import {external,dataFormat} from "./sources.js";

export async function geography(c) {
  c.setGeography(await json("/context-api/resident-geography?"+new URLSearchParams({
    municipality:c.city,research:1,progress_preview:1
  })));
}

// Use the edition's own reviewed geometry. A planning reference is not a site.
function placesFor(c,info,zone) {
  const g=c.geo, atlas=g.decision_places;
  if(info.mapped?.features?.length) return info.mapped.features.map(k=>g.features[k]).filter(Boolean)
    .map(f=>({...f,map_symbol:g.local_map.display_symbols?.[f.id]||window.MunicipalMapFocus.placeSymbol(f.kind,f.map_symbol),
      source_url:f.source_url||g.sources[f.source]?.url}));
  let rows;
  if(zone) rows=[...zone.records.values()].slice(0,1);
  else {
    const groups=(info.ids||[]).map(id=>(atlas.records[id]||[]).filter(p=>
      p.object && !p.fallback && !p.context_for && atlas.objects[p.object]?.geometry?.crs===2039));
    // A question spanning several decisions has no single implied site. Show only shared locations.
    rows=(groups[0]||[]).filter(p=>groups.every(group=>group.some(other=>other.object===p.object)));
    // Show linked sites only for a review about those sites, never for citywide statistics.
    if(info.insight) {
      const linked=info.row.card?.showSite?groups.flat().filter(p=>!p.orientation_only):[];
      rows=[...new Map(linked.map(p=>[p.object,p])).values()];
    }
    if(rows.some(p=>!p.orientation_only)) rows=rows.filter(p=>!p.orientation_only);
  }
  return rows.map(p=>({...p,id:p.site_id||p.object,name_he:p.name,limit_he:p.limit,map_symbol:window.MunicipalMapFocus.placeSymbol(p.kind),
    geometry:atlas.objects[p.object].geometry}));
}

function selection(c,info,zone,evidence) {
  const features=placesFor(c,info,zone).filter(f=>f.geometry?.crs===2039 && f.geometry.wkts?.length);
  const M=window.MunicipalMapFocus;
  if(!features.length) {
    const geometry=c.geo.local_map.municipality_area.geometry;
    features.push({id:c.city,name_he:c.name,kind:"municipality",geometry});
  }
  const places=features.map(f=>({...f,features:[f]}));
  const overview=features[0].id===c.city;
  const records=zone||info.mapped||overview?[]:info.ids||[];
  const atlas=c.geo.local_map;
  const key=JSON.stringify(features.map(f=>f.id));
  let focus=M.reviewed(places,{places,municipality_overview:{name_he:c.name}});
  if(info.record&&!overview) {
    // Reuse the regular Reader's grouping, links, source symbols and parcel references.
    const item={record:info.row.id,date:info.entry.display_date,title:info.entry.heading,places:features};
    evidence.setPack(c.geo);
    focus=evidence.decisionView([item],info.row.id,item.title)?.focus||focus;
    Object.assign(focus,{decision_mode:"selected",kind:"decision-view"});
  } else if(!overview) {
    Object.assign(focus,{kind:"resident-question",question_layer_mode:"curated",multi_location:true});
    const colors=["#645089","#a45122","#277284","#8c464d","#4c6952","#46699a"];
    const separate=features.filter(f=>info.mapped?.label_each_feature||f.kind==="zone"||
      (info.mapped?.separate_plan_boundaries&&f.kind==="plan"));
    if(separate.length>1)for(const s of focus.shapes){
      const i=separate.findIndex(f=>s.site_ids?.includes(f.id));
      if(i>=0&&s.type==="polygon")s.comparison_color=colors[i%colors.length];
    }
  } else focus.town_only=true;
  focus.camera_key=key;
  if(info.insight&&!overview&&focus.bounds) {
    const [a,b,x,y]=focus.bounds;
    const padding=Math.max(0,(720-Math.max(x-a,y-b))/2);
    focus.bounds=[a-padding,b-padding,x+padding,y+padding];
    focus.camera_key="review:"+key;
  }
  const approximate=features.some(p=>p.orientation_only);
  const title=overview?"מפת "+c.name:features.length>1?features.length+" מקומות במפה":features[0].name_he;
  const limits=[...new Set(features.map(p=>p.limit_he).filter(Boolean))];
  // For a multi-place decision keep any shared qualification visible and
  // group the full location-specific wording under the corresponding names.
  const grouped=new Map();
  if(!overview&&!zone&&features.length>1)for(const f of features) {
    const limit=f.limit_he||"";
    if(!grouped.has(limit))grouped.set(limit,[]);
    grouped.get(limit).push(f.name_he);
  }
  let note=overview?(info.row?"מפת היישוב להתמצאות. לא סומן מיקום מסוים לנושא הזה.":""):
    zone?"הסימון מציג את האזור. מיקום העבודות בכל החלטה יכול להיות שונה.":
    [approximate?"להתמצאות בלבד. זה אינו מיקום מדויק.":"",...limits].filter(Boolean).join(" ");
  if(grouped.size>1) {
    const paragraphs=[...grouped.keys()].map(s=>s.split(/(?<=[.!?])\s+/u));
    const common=[];
    while(paragraphs[0].at(-1)&&paragraphs.every(p=>p.at(-1)===paragraphs[0].at(-1))) {
      common.unshift(paragraphs[0].at(-1));
      paragraphs.forEach(p=>p.pop());
    }
    note=[approximate?"להתמצאות בלבד.":"",common.join(" ")||
      "הסימונים מציגים את ההקשר של כל מקום. לכל סימון יש הסבר משלו."].filter(Boolean).join(" ");
  }
  if(info.insight)note=overview?"הנתונים מתייחסים ליישוב. המפה להתמצאות בלבד.":
    info.row.card?.siteNote||"מתוך החלטה בסקירה. "+note;
  const notices=[...(info.record?records.map(id=>atlas.decisions[id]?.note):[info.mapped?.limit]),
    ...features.map(f=>atlas.site_notices?.[f.id])].filter(Boolean);
  focus.map_notices=[...new Set(notices.length?notices:note?[note]:[])];
  // Use the same site classification as the Reader. Never suggest layers for
  // an overview, a fallback marker or an orientation-only location.
  const sites=overview?[]:features.filter(f=>!f.orientation_only).map(f=>{
    const shape=focus.shapes.find(s=>s.site_ids?.includes(f.id));
    return {kind:f.kind,symbol:shape?.symbol,parcel:shape?.reference?.parcelOutline,
      urls:[f.source_url,...(f.role_links||[]).map(l=>l.href)],
      comparisons:(info.mapped?.sources||[]).map(id=>M.sourceLayer(c.geo.sources[id]?.url)),shape};
  });
  const guidance=M.suggestNationalLayers(sites);
  guidance.city=c.city;
  guidance.defaults=new Set(guidance.suggestions.slice(0,2));
  guidance.anchors=sites.filter(s=>s.shape?.type==="point"&&M.suggestNationalLayers([s]).profile===guidance.profile)
    .flatMap(s=>s.shape.wkts);
  const options=M.localLayers(atlas,records,focus,info.mapped?.layers);
  return {focus,title,note,records,guidance,options,overview,approximate};
}

function referenceLinks(links) {
  return [...new Map((links||[]).map(l=>[l.href,l])).values()].map(link=>{
    const format=dataFormat(link.href);
    const record=link.href?.startsWith(reader);
    const icon=format?"layers":record?"list":/\.pdf(?:[#?]|$)/i.test(link.href)?"doc":"pin";
    const label=format?"נתוני מפה · "+format:link.label||"מקור למיקום";
    const anchor=external(link.href,label);
    return anchor?`<div class="place-link">${ic(icon)}${anchor}</div>`:"";
  }).join("");
}


// The current layer at the click and the archived outline are different evidence.
async function inspectLayer(container,params,signal) {
  const box=document.createElement("section");
  box.setAttribute("role","status");
  const parcel=!!params.shape;
  box.textContent=parcel?"בודקים את החלקות במקור…":"בודקים את השכבות בנקודה שבחרתם…";
  container.append(box);
  try {
    const response=await fetch("/context-api/map-object?"+new URLSearchParams(params),{signal});
    if(!response.ok)throw Error();
    const data=await response.json();
    if(signal.aborted)return;
    if(parcel) {
      if(data.status!=="matched"||!data.parcels?.length)throw Error();
      box.innerHTML=`<h3>החלקות בסימון לפי עותק המקור</h3>${data.parcels.map(part=>
        `<p>גוש ${esc(part.block)} · חלקה ${esc(part.parcel)} ${part.at_point?"<strong>בנקודה שבחרתם</strong>":""}</p>`).join("")}`;
      return;
    }
    const date=data.archive_capture?.captured;
    box.innerHTML=data.matches.map(item=>`<article><h3>${esc(item.name)}</h3>
      ${item.layer!==item.name?"<p>"+esc(item.layer)+"</p>":""}
      <dl>${item.fields.filter(f=>f.value!==item.name).map(f=>
        `<dt>${esc(f.label)}</dt><dd>${external(f.value,"לפרטים באתר המקור")||esc(f.value)}</dd>`).join("")}</dl>
      ${item.health_layer?"<p>המיקום לפי הארכיון. יש לוודא כתובת ופעילות מול נותן השירות.</p>":""}
      ${external(item.source_url||item.archive_url,item.source_url?"לשכבה ב־GovMap":"למקור בארכיון")}</article>`).join("");
    if(date)box.insertAdjacentHTML("afterbegin","<p>מידע שמור מהארכיון · "+new Date(date*1000).toLocaleDateString("he-IL")+"</p>");
    if(!data.matches.length)box.textContent="לא נמצאו פרטים נוספים בשכבות שנבחרו.";
    if(data.limited)box.insertAdjacentHTML("beforeend","<p>המידע חלקי. ייתכנו פרטים נוספים באתר GovMap.</p>");
  } catch {
    if(!signal.aborted)box.textContent=parcel?"לא ניתן לאמת את גבולות החלקות לפי עותק המקור.":"פרטי השכבה אינם זמינים כרגע. אפשר לבדוק את הנקודה ב־GovMap.";
  }
}

export function makeMap(c,openInfo) {
  const M=window.MunicipalMapFocus;
  const frame=$("#map"), status=$("#mapstatus"), toggle=$("#provider"), tools=$("#map-tools");
  const drawer=$("#layers"),panel=$("#layer-panel"),quick=$("#quick-layers"),aerial=$("#imagery");
  const canvas=$("#map-canvas"),infoButton=$("#map-info");
  const evidence=evidenceMaps(document,{},{
    el:tag=>document.createElement(tag),
    recordLink:id=>({href:c.extended(c.items.get("record:"+id))}),
    verifiedCopy:sha=>c.data.source_copies[sha]?new URL("/context-api/corpus-source/"+c.data.source_copies[sha],reader).href:""
  });
  let provider,requestId=0,ready=false,current,timer,restore,last,report=[];
  const title=drawer.querySelector("summary");
  title.insertAdjacentHTML("afterbegin",ic("layers"));
  title.insertAdjacentHTML("beforeend",ic("down"));
  infoButton.innerHTML=ic("info");
  infoButton.onclick=()=>{
    drawer.open=false;
    const body=document.createElement("div");
    body.className="place-notes";
    body.innerHTML=`<p>${provider.local?"מפה מקומית · OpenLayers ו־OpenStreetMap. הכיסוי המקומי חלקי.":"GovMap · המרכז למיפוי ישראל."}</p>
      <p>לחצו על סימון כדי לראות מה הוא מייצג ומאיפה הגיע המידע. שכבות הרקע מציגות את הסביבה ואינן מעידות על קשר להחלטה.</p>
      ${external(current.focus.map_url,"פתיחת האזור ב־GovMap")}`;
    openInfo({opener:infoButton,label:"מידע על המפה והשכבות",title:current.title,icon:"info",body});
  };
  document.addEventListener("pointerdown",e=>{if(!drawer.contains(e.target))drawer.open=false;});
  // An open drawer needs room on short screens. Bring the live map into
  // view too, so layer changes are drawn instead of queued off screen.
  drawer.ontoggle=()=>{
    if(drawer.open&&panel.getBoundingClientRect().bottom>innerHeight)
      tools.scrollIntoView({block:"start"});
  };
  drawer.onkeydown=e=>{if(e.key==="Escape"){drawer.open=false;title.focus();}};
  frame.onfocus=()=>{drawer.open=false;};

  function explain({reference,point,local,layerIds=[],level,resolution},opener=frame) {
    if(!reference&&!layerIds.length)return;
    const request=new AbortController(),signal=request.signal;
    const refs=reference?.members||(reference?[reference]:[]);
    const body=document.createElement("div");
    body.className="place-notes";
    const title=refs.length>1?refs.length+" מקומות סמוכים":reference?.name||"השכבות בנקודה שבחרתם";
    const label=refs.length===1&&(reference.match_he||reference.context)||"במפה של "+c.name;
    if(!openInfo({opener,title,label,icon:"pin",body,onClose:()=>request.abort()}))return;
    const lot=point&&!local&&reference?.parcelOutline;
    for(const item of refs) {
      const card=document.createElement("section");
      card.innerHTML=`${refs.length>1?"<h3>"+esc(item.name)+"</h3>":""}
        ${item.note?"<p>"+esc(item.note)+"</p>":""}`;
      if(item.bus)card.append(M.stopDetails(item.bus));
      if(item.comparisons?.length)card.append(M.comparisonDetails(item.comparisons));
      if(!lot)card.insertAdjacentHTML("beforeend",`<div class="row">${referenceLinks(item.links)}</div>`);
      body.append(card);
    }
    if(point&&!local) {
      const ids=[...new Set(layerIds.map(String))],rest=new Set(ids);
      const {x,y}=point;
      // Archived outlines cover a smaller area than the national point layers.
      const bounds=c.geo.local_map.itm_bounds;
      const outside=lot&&bounds?.length&&!M.insideRings(x,y,bounds);
      if(outside)body.insertAdjacentHTML("beforeend",
        '<p class="check">הנקודה מחוץ לתחום הבדיקה של החלקות בארכיון. אפשר לבדוק את החלקה בנקודה הזו לפי נתוני GovMap.</p>');
      else if(lot)inspectLayer(body,{x,y,layer:"parcel_all",shape:lot},signal);
      const options={signal,govmapRequests:{},compare:!lot};
      const lotLayer=ids.some(id=>["11","14"].includes(id));
      rest.delete("11");rest.delete("14");
      for(const [kind,group] of [["planning",["15","21","203"]],["authority",M.jurisdictionLayers],
        ["census",["13"]],["tender",M.tenderLayers],["nature",M.natureLayers],["drainage",M.drainageLayers],
        ["transport",M.transportLayers],["canopy",[]]]) {
        const selected=group.filter(id=>ids.includes(id));
        for(const id of selected)rest.delete(id);
        if(selected.length||kind==="transport"||kind==="canopy"||kind==="planning"&&(lot||lotLayer))
          body.append(M.pointCheck(point,{...options,kind,expand:!!selected.length,...(selected.length?{[kind]:selected}:{})}));
      }
      if(rest.size>10)body.insertAdjacentHTML("beforeend","<p>נבחרו יותר מעשר שכבות נוספות. אפשר לצמצם את הבחירה או לבדוק את כולן ב־GovMap.</p>");
      else if(rest.size)inspectLayer(body,{x,y,level,resolution,layers:[...rest].join(",")},signal);
      if(lot)body.insertAdjacentHTML("beforeend",
        `<section><h3>מקורות המיקום</h3><div class="row">${referenceLinks(reference.links)}</div></section>`);
      if(lot||lotLayer)body.append(M.lotComparison(point));
      body.insertAdjacentHTML("beforeend",external(M.pointURL(point,ids),"פתיחת הנקודה ב־GovMap"));
    } else if(!body.textContent.trim())body.innerHTML=`<p>${esc(current.note||"אין מידע נוסף על הסימון.")}</p>`;
  }
  function legend() {
    const {focus,title,note,overview,approximate,where}=current;
    const shapes=focus.shapes.filter(s=>!s.background);
    const label=overview||approximate?"להתמצאות בלבד":focus.decision_mode?"מיקום מתועד":"";
    const showKey=shapes.length>1&&shapes.some(s=>s.comparison_color);
    const colored=(s,text)=>`<span class="swatch" style="color:${esc(s.comparison_color||s.color||"#526a80")}"></span><strong>${esc(text)}</strong>`;
    const legend=showKey?shapes.map(s=>colored(s,s.label_he)).join(""):
      colored(shapes[0]||{},title)+(label?`<span class="precision">${label}</span>`:"");
    const all=shapes.flatMap(s=>s.reference?.links||[]);
    const details=shapes.map(s=>{
      const r=s.reference||{};
      const links=(r.links||[]).filter(l=>!dataFormat(l.href));
      const name=shapes.length>1||s.label_he!==title?colored(s,s.label_he):"";
      const noteText=r.note&&r.note!==note&&r.note!==where?r.note:"";
      return `${name||noteText?"<p>"+name+esc(noteText)+"</p>":""}
        ${links.length?`<div class="row">${referenceLinks(links)}</div>`:""}`;
    }).join("");
    $("#limits").innerHTML=`<div class="legend" title="${esc(title)}">${legend}</div>
      <button type="button" aria-haspopup="dialog" aria-controls="panel">מקומות ומקורות ${ic("arrow")}</button>`;
    const opener=$("#limits button");
    opener.onclick=()=>{
      const body=document.createElement("div");
      body.className="place-notes";
      const detailsUrl=all.some(link=>link.href===focus.map_url)?"":focus.map_url;
      body.innerHTML=`${where?"<p>"+esc(where)+"</p>":""}
        ${!note||where===note?"":"<p>"+esc(note)+"</p>"}
        ${details}<div class="row">${referenceLinks(all.filter(l=>dataFormat(l.href)))}
        ${external(detailsUrl,"פתיחת האזור ב־GovMap")}</div>`;
      openInfo({opener,icon:"areas",label:"מקומות ומקורות",title,body});
    };
    const warning=$("#map-warning");
    warning.hidden=!focus.map_notices.length;
    warning.textContent=focus.map_notices.join(" ");
  }

  function shortcuts() {
    const {options,focus,picked}=current;
    if(picked){
      quick.innerHTML='<button type="button">חזרה למפה הקודמת</button><button type="button">פרטי המקום</button>';
      quick.firstChild.onclick=()=>pick(null);
      quick.lastChild.onclick=()=>explain({reference:current.marker.reference,local:true},quick.lastChild);
      return;
    }
    const score=l=>l.contextOnly?20:l.priority?5+l.priority:l.suggested?3:focus.town_only?
      Number(["neighborhoods","transport"].includes(l.id)):Number(!!l.govmap_layers);
    const choices=[...options.values()].filter(l=>(l.objects?.length||l.suggested&&l.aliases.length)&&
      (!l.otherSites||focus.town_only)&&(!l.recommended||l.contextOnly));
    quick.innerHTML=choices.sort((a,b)=>score(b)-score(a)).slice(0,2).map(l=>
      `<button type="button" data-context-layer="${esc(l.id)}" title="${esc(l.label_he)}">
        ${ic("areas")}<span>${esc(l.label_he)}</span>${l.objects?.length?"<b>"+l.objects.length+"</b>":""}</button>`).join("");
    for(const btn of quick.children)btn.onclick=()=>{
      const layer=options.get(btn.dataset.contextLayer);
      layer.checked=!layer.checked;
      send();
    };
  }
  function pick(entry) {
    drawer.open=false;
    current.picked=entry;
    delete current.tab.camera;
    if(entry) {
      const {id,place,stop,notice,routes}=entry,{geometry,name,layer,symbol}=place;
      current.marker={type:"point",symbol,style_key:"selected-place",background:true,layerObjectId:id,
        layer,color:M.mapSymbol(symbol).color,label_he:name,wkts:geometry.wkts,
        reference:{name,kind:stop?"stop":"point",context:c.geo.local_map.labels[layer],evidence:true,
          ...(stop?{bus:{routes,notice}}:{}),note:[place.source,place.date].filter(Boolean).join(" · "),
          links:[{label:place.source,href:place.url}]}};
    }
    shortcuts();send();
  }
  function install() {
    const {options,focus,tab,guidance}=current;
    const atlas=c.geo.local_map,box=focus.bounds;
    const compact=focus.decision_mode&&box&&Math.max(box[2]-box[0],box[3]-box[1])<=600&&focus.shapes.some(s=>s.type==="polygon");
    const saved=tab.mapLayers;
    for(const l of options.values())l.checked=saved?saved.has(l.id):l.background?!!compact:!!l.recommended;
    const national=M.nationalLayers.map(l=>({...l}));
    if(tab.manualLayers)guidance.manual=tab.manualLayers;
    current.rows=[...options.values(),...national];
    current.imagery=current.rows.find(l=>l.background);
    const density=current.density=M.densityControl(focus.decision_mode?"החלטה בלבד":"מקומות בלבד",()=>send());
    if(tab.density){
      density.dataset.mode=tab.density;
      for(const b of density.children)b.setAttribute("aria-pressed",String(b.dataset.density===tab.density));
    }
    $("#map-modes").replaceChildren(density);
    const menu=current.menu=M.nationalMenu(national,action=>action==="saved"?sync():send(),guidance,toggle);
    const directory=M.placeDirectory(atlas,pick,()=>{
      const point=current.picked?.place.geometry.bounds;
      return point?{x:point[0],y:point[1]}:null;
    });
    panel.innerHTML=`<input type="search" placeholder="שכבה, שם מקום, תחנה או יעד" aria-label="חיפוש בשכבות ובמקומות">
      <p hidden role="status">לא נמצאו שכבות או מקומות</p>`;
    panel.append(menu);
    if(directory){directory.querySelector("input").hidden=true;panel.append(directory);}
    const local=document.createElement("section");
    const layers=[...options.values()].sort((a,b)=>Number(b.recommended)-Number(a.recommended)||
      Number(!!a.otherSites)-Number(!!b.otherSites)||(b.priority||0)-(a.priority||0));
    for(const l of layers) {
      if(!l.objects?.length&&!l.aliases.length&&!l.background){
        if(l.url)local.insertAdjacentHTML("beforeend",external(l.url,l.label_he));
        continue;
      }
      const label=document.createElement("label");
      const symbol=M.layerSwatch(l,atlas);
      label.innerHTML=`<input type="checkbox" data-layer-id="${esc(l.id)}">
        ${symbol?`<img alt="" src="${esc(M.mapSymbol(symbol.symbol).url)}">`:""}
        ${esc(l.label_he)}${l.objects?.length?"<b>"+l.objects.length+"</b>":""}`;
      label.title=[l.reason_he,l.limit_he,...(l.objects||[]).map(id=>atlas.objects[id].name)].filter(Boolean).join(" · ");
      label.firstChild.onchange=()=>{l.checked=label.firstChild.checked;send();};
      local.append(label);
    }
    const clear=document.createElement("button");
    clear.type="button";clear.textContent="חזרה למפת הבסיס";
    clear.onclick=()=>{for(const l of current.rows)l.checked=false;guidance.manual=new Set();send();};
    panel.append(clear,local);
    const filter=panel.firstChild;
    filter.oninput=()=>{
      const text=filter.value.trim();
      let hits=menu.filterLayers(text)+(directory?.filterPlaces(text,true)||0);
      for(const item of local.children){
        item.hidden=!!text&&!(item.textContent+" "+item.title).includes(text);
        if(!item.hidden)hits++;
      }
      clear.hidden=!!text;
      panel.querySelector('[role="status"]').hidden=!!hits;
    };
    aerial.onclick=()=>{current.imagery.checked=!current.imagery.checked;send();};
    shortcuts();legend();sync();
  }
  function sync() {
    const {options,rows,menu,imagery,focus}=current;
    menu.sync(report);
    for(const check of panel.querySelectorAll("[data-layer-id]")){
      const l=options.get(check.dataset.layerId);
      check.checked=l.checked;check.disabled=provider.local&&!!l.background;
    }
    for(const btn of quick.querySelectorAll("[data-context-layer]"))
      btn.setAttribute("aria-pressed",String(options.get(btn.dataset.contextLayer).checked));
    const count=rows.filter(l=>l.checked).length;
    $("#layer-count").textContent=count;
    $("#layer-count").hidden=!count;
    canvas.classList.toggle("local",provider.local);
    aerial.hidden=!imagery||provider.local;
    aerial.setAttribute("aria-pressed",String(!!imagery?.checked));
    const label=imagery?.checked?"מפה רגילה":"תצלום אוויר";
    aerial.innerHTML=ic(imagery?.checked?"areas":"photo");
    aerial.title=label;aerial.setAttribute("aria-label",label);
  }

  function pending() {
    status.textContent="טוענים את המפה…";
    frame.style.visibility="hidden";frame.parentElement.classList.add("loading");
    clearTimeout(timer);
    if(!ready)timer=setTimeout(failed,19000);
  }
  function failed() {
    clearTimeout(timer);
    frame.parentElement.classList.remove("loading");
    status.innerHTML='המפה אינה זמינה כרגע. '+button("retry-map","ניסיון נוסף","tiny");
  }
  function send(recenter=false) {
    if(!current)return;
    const {tab,rows,density,options,records,menu,guidance,imagery,marker,picked}=current;
    const enabled=rows.filter(l=>l.checked);
    tab.density=density.dataset.mode;
    tab.manualLayers=guidance.manual;
    tab.mapLayers=new Set(enabled.map(l=>l.id));
    sync();
    if(!ready)return;
    const atlas=c.geo.local_map;
    let focus=M.localFocus(current.focus,atlas,options,enabled.filter(l=>!l.national).map(l=>l.id),records,tab.uid);
    if(tab.density==="focus"&&focus.shapes.some(s=>!s.background))
      focus.shapes=focus.shapes.filter(s=>!s.background||s.reference?.match_he);
    if(picked){
      const [x,y]=picked.place.geometry.bounds;
      focus={...focus,center:{x,y,crs:2039},level:10,bounds:null,fit_radius_m:0,orientation_ring:null,
        circle_radius_m:0,radius_m:0,camera_key:focus.camera_key+"~"+picked.id,point_only:false,
        shapes:[...focus.shapes.filter(s=>s.layerObjectId!==picked.id),marker]};
    }
    restore=recenter?tab.camera:null;
    if(recenter)pending();
    provider.send({type:"municipal-map-focus",requestId:++requestId,focus,selection_key:last,recenter,
      decision_places:true,background:imagery?.checked?1:0,
      density:M.densityPlan(density,rows,menu,atlas,picked?.place.geometry.wkts||guidance.anchors),
      layers:enabled.flatMap(l=>l.aliases),public_url:focus.map_url});
  }
  function start() {
    frame.readerGeography=c.geo;
    provider=M.mapProvider(frame,toggle,()=>c.city,()=>{ready=false;pending();});
    window.addEventListener("message",event=>{
      const msg=event.data;
      if(event.origin!==location.origin||event.source!==frame.contentWindow)return;
      if(msg?.type==="municipal-map-object"&&msg.requestId===requestId&&provider.accept(msg))return explain(msg);
      if(msg?.type!=="municipal-map-status")return;
      if(msg.status==="camera"&&msg.requestId===requestId&&current&&!restore&&
        [msg.camera?.x,msg.camera?.y,msg.camera?.level].every(Number.isFinite))current.tab.camera=msg.camera;
      if(!provider.accept(msg))return;
      if(msg.status==="ready") { ready=true;send(true); }
      if(msg.status==="starting") {clearTimeout(timer);timer=setTimeout(failed,19000);}
      if(msg.status==="rendered"&&msg.requestId===requestId) {
        clearTimeout(timer);
        frame.style.visibility="visible";frame.parentElement.classList.remove("loading");
        status.textContent="";
        report=msg.layer_statuses||[];sync();
        if(restore){provider.move(restore);restore=null;}
      }
      if(msg.status==="unavailable")failed();
    });
    frame.contentWindow.location.replace("/govmap-focus.html?layout=inline");
    pending();
  }
  return {
    show(tab,info,zone) {
      if(!c.geo||!M) {
        canvas.hidden=tools.hidden=true;
        if(c.mapFailed||!M)failed();
        else status.textContent="טוענים את המפה…";
        return;
      }
      canvas.hidden=tools.hidden=false;
      drawer.open=false;
      const expand=$("#expand");
      expand.innerHTML=ic(tab.big?"back":"open");
      expand.title=tab.big?"חזרה":"הגדלת המפה";
      expand.setAttribute("aria-label",expand.title);
      const next=JSON.stringify([tab.uid,tab.key,tab.zone,tab.topic,tab.browse]);
      if(last===next&&current.tab===tab)return;
      last=next;
      // A linked question uses its own map only when the published relation is unique.
      const maps=info.answer&&!info.mapped&&!c.geo.decision_places.interest?.[info.answer.id]?.places?.length?
        c.geo.questions.filter(q=>c.answerMaps.get(q.id)===info.answer):[];
      if(maps.length===1)info={...info,mapped:maps[0]};
      current={...selection(c,info,zone,evidence),tab,where:info.record?info.issue.place:""};
      frame.title="מפה · "+current.title;
      report=[];
      if(!provider)start();
      install();send(true);
    },
    retry(){if(provider)provider.retry();else location.reload();}
  };
}
