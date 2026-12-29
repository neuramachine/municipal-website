import {$,esc,button,ic,keyOf} from "./catalog.js";
import {explorationLayers,storyPlaces,financePlaces,datedStage,stageDate} from "./map.js";
import {external,dataFormat,documentId} from "./sources.js";

const distance=hit=>({area:"בשטח או בגבול שלו",route:"נוגע בקו",polygon:"בתוך השטח או נוגע בו",boundary:"גבול משותף"}[hit.relation]||
  (hit.inside?"הסיכה בשטח":(hit.relation==="intersects"?"נוגע ברדיוס · ":"")+"כ־"+Math.round(hit.distance)+" מ׳"));
const presets=[100,125,250,500,1000,2000];
const action=(name,title,id="")=>`<button type="button" data-near="${name}" data-id="${esc(id)}">${title}</button>`;


const visits={
  changes:["מה משתנה כאן?","השלבים מתייחסים רק למקומות שסומנו במקור. מועד המסמך או הדיון אינו בהכרח מועד הביצוע."],
  district:["תכנון ושירותים בשכונה","ייעוד קרקע אינו היתר בנייה. סימון בתכנית אינו מעיד שהשירות או הדרך כבר קיימים."],
  environment:["סביבה וניקוז","המפה מציגה רשומות וגבולות מתוך מקורות שונים. קרבה אינה מעידה על זיהום, הצפה או סיכון. הכיסוי חלקי."],
  money:["תקציבים והשקעות","הסכום שייך למקרה כולו. המקום קשור לשאלה שנבדקה. אישור, חשבונית ותשלום בפועל הם שלבים שונים."],
  access:["תחבורה וגישה לשירותים","המרחקים בקו אווירי. יש לבדוק מעברים, מדרכות, כניסה נגישה ונסיעות בפועל. אין כאן מסלול הליכה מאומת."]
};
const contextLayers={
  district:["plans","govmap_land_use","govmap_plan_areas","govmap_plan_lines","govmap_marketing","schools",
    "preschools","facilities","health_sites","sport_sites","industry"],
  environment:["govmap_soil","govmap_streams","govmap_nature","govmap_corridor","govmap_trees","industry","govmap_motor_lot"],
  access:["transport","govmap_paths","govmap_crashes","health_sites","schools","preschools","facilities","sport_sites"]
};
const studyColors=["#277284","#a45122","#645089","#4c6952","#8c464d","#46699a"];
const option=(id,label,selected)=>`<option value="${esc(id)}"${id===selected?" selected":""}>${esc(label)}</option>`;

// Aggregate by project, retaining a separate place list and citation for
// every stage. An unlocated project update never takes a sibling's parcel.
export function mappedEvents(c){
  const rows=[];
  for(const project of c.projects){
    const budget=new Set(c.evidence.get(project.id)?.filter(x=>x.sections.includes("budget")).map(x=>x.event.id));
    const topics=c.describe(project).subjects;
    for(const [moment,event] of c.stages.get(project.id).entries()){
      if(!c.data.source_copies[event.source?.sha])continue;
      const places=storyPlaces(c,"stage:"+event.id);
      if(!places.length)continue;
      const year=datedStage(event)?event.observed.slice(0,4):"other";
      const kind=event.record?"record":event.date_role==="permit_date"?"permit":"document";
      rows.push({project,topics,event,moment,kind,places,year,budget:budget.has(event.id),
        date:year==="other"?"":event.observed});
    }
  }
  return rows.sort((a,b)=>b.date.localeCompare(a.date)||b.event.seq-a.event.seq);
}

function areaStudy(c,events,state,measure,town){
  const {view,filter,year,topic}=state;
  const hits=new Map(),groups=new Map(),options=new Map();
  const hit=place=>{
    if(!hits.has(place.geometry))hits.set(place.geometry,measure(place));
    const result=hits.get(place.geometry);
    if(result)return {...place,hit:result};
  };
  const match=places=>places.map(hit).filter(Boolean).sort((a,b)=>a.hit.distance-b.hit.distance);
  const add=(type,label,group)=>{
    options.set(type,label);
    if(!filter||filter===type)groups.set(group.key,group);
  };
  const stageView=view==="changes"||view==="money";
  if(view==="money"){
    options.set("case","מקרים שנבדקו");
    options.set("budget","החלטות תקציביות");
    for(const row of c.finance){
      const sites=financePlaces(c,row.fund),places=match(sites);
      if(places.length||town)add("case","מקרים שנבדקו",{key:keyOf(row),row,places});
    }
  }
  if(stageView){
    const dest=new Map(),years=new Set(year?[year]:[]),topics=new Set(topic?[topic]:[]);
    for(const item of events){
      if(view==="money"&&!item.budget)continue;
      const places=match(item.places);
      if(!places.length)continue;
      const {project,kind}=item;
      if(view==="changes"){
        years.add(item.year);
        item.topics.forEach(id=>topics.add(id));
        if(year&&item.year!==year||topic&&!item.topics.includes(topic))continue;
        if(filter&&kind!==filter)continue;
      }
      const key=keyOf(project);
      if(!dest.has(key))dest.set(key,{key,row:project,places:[],events:[]});
      const group=dest.get(key);
      group.events.push({...item,places});
      for(const place of places)if(!group.places.some(p=>p.id===place.id))group.places.push(place);
      if(view==="changes")groups.set(key,group);
      else add("budget","החלטות תקציביות",group);
    }
    if(view==="changes")for(const [k,v] of [["record","החלטות"],["permit","מועד מתן היתר"],["document","מסמכים ועדכונים אחרים"]])options.set(k,v);
    return {rows:[...groups.values()],options,topics,years};
  }
  const atlas=c.geo.local_map,layers=contextLayers[view];
  const stops=new Map(window.MunicipalMapFocus.busStops(atlas).map(b=>[b.id,b]));
  const objects={...atlas.directory_points,...atlas.objects};
  const feature=f=>{
    const source=c.geo.sources[f.source];
    return {...f,name:f.name_he,url:f.source_url||source?.url,source:source?.title||"מיקום ב־GovMap",
      date:source?.as_of,note_he:f.limit_he};
  };
  for(const layer of layers)options.set(layer,atlas.labels[layer]);
  for(const [key,item] of Object.entries(objects)){
    if(!layers.includes(item.layer)||key===state.area?.id||!item.geometry?.wkts?.length)continue;
    const place=hit({...item,id:key});
    if(place)add(item.layer,atlas.labels[item.layer],{key,layer:item.layer,places:[place],bus:stops.get(key)});
  }
  if(view==="access"){
    const layer="addresses",label="כתובות שירותים שפורסמו";
    options.set(layer,label);
    const service=(f,note,question)=>{
      const place=hit({...feature(f),note_he:note});
      if(place)add(layer,label,{key:f.id,layer,places:[place],question});
    };
    for(const [key,story] of Object.entries(c.geo.map_stories)){
      if(!story.address_sites||!c.items.has(key)||story.sources.some(s=>!c.data.source_copies[s.sha]))continue;
      for(const site of Object.values(story.address_sites))service(site,story.note,c.items.get(key));
    }
    for(const f of Object.values(c.geo.features)){
      if(f.map_symbol==="health"&&f.kind==="poi"&&f.geometry?.type==="point"&&f.limit_he)
        service(f,f.limit_he);
    }
  }
  // Include published planning cells as such, without guessing their use
  // from a name. Each retains its exact source and related map questions.
  if(view==="district"){
    const seen=new Set(Object.values(objects).map(p=>JSON.stringify(p.geometry?.wkts)));
    options.set("cells","תאי תכנון ומגרשים");
    for(const f of Object.values(c.geo.features)){
      if(!["plan","lots"].includes(f.kind)||f.geometry?.type!=="polygon"||!f.geometry.wkts?.length)continue;
      const signature=JSON.stringify(f.geometry.wkts);
      if(seen.has(signature))continue;
      const place=hit(feature(f));
      if(!place)continue;
      seen.add(signature);
      add("cells",options.get("cells"),{key:f.id,layer:"cells",places:[place]});
    }
  }
  const rows=[...groups.values()].sort((a,b)=>a.places[0].hit.distance-b.places[0].hit.distance||
    layers.indexOf(a.layer)-layers.indexOf(b.layer)||a.places[0].name.localeCompare(b.places[0].name,"he",{numeric:true}));
  return {rows,options};
}

// One persistent home frame. The standard Reader owns measurement, rendering,
// pin input, clustering, camera and switching between GovMap and the local map.
export function nearby(c,choice,dismiss,openInfo,go,highlights,compactMap=!!highlights) {
  const home=$("#reader-home"),frame=$("#near-map"), results=$("#near-results"),settings=$("#near-settings");
  const status=$("#near-status"),retry=$("#near-retry"),provider=$("#near-provider");
  const radius=$("#radius"),clear=$("#near-clear"),options=$("#near-options"),hint=$("#near-hint");
  const selection={pin:null,radius:500,label:""};
  const aerial=$("#near-imagery");
  function syncImagery(){
    if(!aerial)return;
    aerial.innerHTML=ic(selection.aerial?"areas":"photo");
    aerial.title=selection.aerial?"מפה רגילה":"תצלום אוויר";
    aerial.setAttribute("aria-label",aerial.title);
    aerial.setAttribute("aria-pressed",String(!!selection.aerial));
  }
  if(aerial)aerial.onclick=()=>{
    selection.aerial=!selection.aerial;
    tab.near={...selection};
    syncImagery();
    draw?.layersChanged();
  };
  const stack=$("#near-layout");
  const compact=matchMedia("(max-width:800px)");
  const M=window.MunicipalMapFocus;
  let tab,draw,directory,controller,checks,groupNodes=new Map(),focusedNode;
  let features=[],groups=[],records=[],questions=[],focus="",nearSites=[];
  const renderRadius=()=>{
    const values=[...new Set([...presets,selection.radius])].sort((a,b)=>a-b);
    radius.replaceChildren(...values.map(n=>new Option(Number(n.toFixed(2))+" מ׳",n,false,n===selection.radius)));
  };
  renderRadius();
  const modes={within:"מקומות במלואם ברדיוס",intersects:"גם שטחים וקווים שנוגעים ברדיוס",
    contains:"שטחים שמכילים את הסיכה",area:"בתוך הגבול שנבחר או נוגע בו",boundary:"גבול משותף עם השטח שנבחר",route:"קו שאסמן במפה",polygon:"שטח שאסמן במפה"};
  const search=document.createElement("button");
  search.id="near-search";search.type="button";search.title="חיפוש לפי שטח, מסלול ושכבות";
  search.setAttribute("aria-label",search.title);search.innerHTML=ic("layers");
  $("#near-actions").insertBefore(search,$("#near-info"));
  const finish=document.createElement("button"),undo=document.createElement("button");
  finish.type=undo.type="button";finish.id="near-finish";undo.id="near-undo";
  finish.className=undo.className="tiny";finish.textContent="סיום";undo.textContent="ביטול נקודה";
  finish.hidden=undo.hidden=true;
  clear.before(finish,undo);
  const clearSketch=()=>{selection.vertices=null;selection.complete=false;selection.relation="within";};
  const chooseMode=mode=>{
    const drawShape=mode==="route"||mode==="polygon";
    if(drawShape||selection.vertices){selection.pin=null;selection.label="";selection.radius=selection.preset??500;}
    clearSketch();
    selection.relation=mode;
    if(drawShape)selection.vertices=[];
    resetResults();draw?.();
  };
  undo.onclick=()=>{
    const vertices=selection.vertices=selection.vertices.slice(0,-1);
    selection.pin=vertices.length?{x:vertices.at(-1)[0],y:vertices.at(-1)[1]}:null;
    resetResults();draw();
  };
  finish.onclick=()=>{
    if(!draw.validSketch()){hint.textContent="סמנו קו עם שתי נקודות לפחות, או שטח סגור ללא הצטלבות.";return;}
    selection.complete=true;
    const xs=selection.vertices.map(p=>p[0]),ys=selection.vertices.map(p=>p[1]);
    const x=(Math.min(...xs)+Math.max(...xs))/2,y=(Math.min(...ys)+Math.max(...ys))/2;
    selection.pin={x,y};
    selection.radius=Math.max(100,...selection.vertices.map(([a,b])=>Math.hypot(a-x,b-y)));
    selection.label=selection.relation==="route"?"לאורך הקו שסימנתם":"בשטח שסימנתם";
    resetResults();draw();
  };
  search.onclick=()=>{
    if(!draw)return;
    const body=document.createElement("div");
    body.className="place-notes";
    const close=openInfo({opener:search,mapTools:true,title:"מה לחפש במפה?",label:"בסביבה שלי",icon:"layers",body,
      onClose:()=>{settings.append(...tools.children);}});
    if(!close)return;
    if(tab.askSources){
      body.innerHTML='<input id="near-find" type="search" placeholder="חיפוש תשובה במקורות" aria-label="שאלה במילים שלכם"><p id="near-found" role="status" hidden></p>';
      const input=body.querySelector("#near-find"),found=body.querySelector("#near-found");
      const ask=document.createElement("button");
      input.enterKeyHint="search";
      ask.type="button";
      ask.className="tiny outline";
      ask.id="near-ask";
      ask.hidden=true;
      ask.innerHTML=ic("talk")+(selection.pin?"חיפוש תשובה במקורות באזור שנבחר":"חיפוש תשובה במקורות היישוב");
      ask.onclick=()=>{
        const error=tab.askSources(input.value.trim());
        if(error){found.hidden=false;found.textContent=error;input.focus();}
      };
      found.before(ask);
      input.oninput=()=>{ask.hidden=!input.value.trim();found.hidden=true;};
      input.onkeydown=e=>{if(e.key==="Enter"&&!e.isComposing){e.preventDefault();ask.click();}};
    }
    if(highlights){
      const menu=document.createElement("div");
      menu.className="geo-tools";
      const select=document.createElement("select");
      select.setAttribute("aria-label","בחירת שכונה במפה");
      select.add(new Option("בחירת שכונה במפה",""));
      for(const [id,z] of c.zones)if(areas.has(id))select.add(new Option(z.label,id));
      select.onchange=()=>{if(select.value){close();tab.study=null;chooseArea(select.value);}};
      if(select.length>1){menu.append(select);body.append(menu);}
    }
    for(const [mode,label] of Object.entries(modes)){
      if(["boundary","area"].includes(mode)&&!selection.pin?.area)continue;
      const b=document.createElement("button");
      b.type="button";b.className="choice";b.dataset.relation=mode;
      b.setAttribute("aria-pressed",String(mode===(selection.relation||"within")));
      b.innerHTML=ic("pin")+"<span>"+label+"</span>"+ic("arrow");
      b.onclick=()=>{close();chooseMode(mode);};
      body.append(b);
    }
    body.insertAdjacentHTML("beforeend","<p>הסימון נשאר בחלון הזה. חפיפה או קרבה אינן מעידות על השפעה בפועל. הקו אינו מסלול הליכה מאומת.</p>");
    const tools=document.createElement("div");
    tools.className="geo-tools";tools.append(...settings.children);
    body.append(tools);
  };


  // This state lives only on the private view. Search geometry is never
  // encoded in a URL, a stored tab or a question sent to the server.
  const stories=$("#near-stories"),refine=$('#near-tools [data-near="refine"]');
  let events,study,areas,pageRows,redrawFocus;
  const town=()=>selection.relation==="area"&&selection.pin?.area?.id===c.city;
  // The map and the search box must resolve the same published site.
  // Neither proximity nor equality of labels can extend its evidence set.
  let publishedSites;
  function sites(){
    if(publishedSites)return publishedSites;
    const result=new Map(),atlas=c.geo?.decision_places;
    if(!atlas)return result;
    for(const [record,places] of Object.entries(atlas.records)){
      const story=c.geo.map_stories["record:"+record];
      for(const p of places){
        if(story&&(story.mode!=="decision"||!story.places.some(([id,site])=>id===record&&site===p.site_id)))continue;
        if(!p.site_id||!p.name||p.context_for||p.fallback||p.orientation_only||!c.items.has("record:"+record))continue;
        const item=atlas.objects[p.object],g=item?.geometry;
        if(g?.crs!==2039||!g.wkts?.length||!g.bounds?.every(Number.isFinite)||!["point","polygon"].includes(g.type))continue;
        if(!result.has(p.site_id))result.set(p.site_id,{...item,id:p.site_id,name:p.name,name_he:p.name,
          limit:p.limit,records:new Set()});
        result.get(p.site_id).records.add(record);
      }
    }
    return publishedSites=result;
  }
  function chooseSite(id){
    const site=sites().get(id);
    if(!site||!draw)return;
    tab.study=null;
    if(site.geometry.type==="polygon")return chooseArea(id,site);
    placeAt({place:site,site:id});
  }
  function chooseArea(id,site){
    const area=site||areas.get(id);
    if(!area)return;
    const [w,s,e,n]=area.geometry.bounds;
    clearSketch();
    selection.pin={area,x:(w+e)/2,y:(s+n)/2,site:site?.id};
    selection.relation="area";
    selection.radius=Math.max(100,(e-w)/2,(n-s)/2);
    selection.label=highlights&&c.zones.get(id)?.label||area.name_he;
    refreshStudy("#area-region");
  }
  function refreshStudy(focusTo){
    resetResults();redrawFocus=focusTo;
    if(tab.study?.viewport)draw.keepView();
    else draw();
  }
  if(refine)refine.onclick=()=>startStudy(true);
  if(stories)stories.onclick=()=>{
    if(!draw||!c.geo)return;
    if(tab.study){
      tab.study=null;
      if(town())return clear.click();
      return refreshStudy();
    }
    startStudy(false);
  };
  function startStudy(filters){
    if(!draw||!c.geo)return;
    tab.study={view:"changes",filters};
    if(!filters){
      tab.study.viewport=frame.contentWindow.municipalMapState?.extent;
      if(compact.matches)tab.study.height=frame.getBoundingClientRect().height;
    }
    if(!selection.pin)return chooseArea(c.city);
    refreshStudy(filters?"#area-region":".study-filters summary");
  }
  // The same selection drives the list and the map. Repeated map hits
  // never deselect a finding or create a new search around the pointer.
  function studyScope(group){
    const records=new Set(),links=new Map(),included=new Set();
    for(const {event} of group.events||[]){
      const doc=c.data.source_copies[event.source?.sha];
      if(!documentId(doc))continue;
      if(event.record){
        if(c.items.has("record:"+event.record)&&c.event(event.record)?.id===event.id){
          records.add(event.record);included.add(event.id);
        }
      }else for(const p of event.pages||[]){
        if(Number.isInteger(p)&&p>0){links.set(doc+":"+p,[doc,p]);included.add(event.id);}
      }
    }
    // The question catalogue stays available for locations without
    // document pages. Do not substitute unrelated nearby records.
    return {label:group.row?.title||group.places[0].name,kind:"הממצא במפה",records:[...records],
      links:links.size?[...links.values()]:undefined,entries:records.size+links.size,included};
  }
  function focusStudy(index){
    const state=tab.study,row=pageRows[index];
    if(!state||!row?.places.length||state.only===row.key)return;
    state.only=row.key;
    state.scope=studyScope(row);
    state.filters=false;
    tab.scroll=stack.scrollTop=results.scrollTop=0;
    redrawFocus='[data-near="study-back"]';
    draw();
  }
  // Page the map and its list together, so every coloured pin has a visible row.
  function studyPageSize(state){
    if(!compactMap||compact.matches||!results.clientHeight)return studyColors.length;
    const controls=state.filters?(state.view==="changes"?135:98):0;
    const available=results.clientHeight-206-controls;
    return Math.max(1,Math.min(studyColors.length,Math.floor(available/(results.clientWidth<400?61:56))));
  }
  function resizeStudy(){
    const state=tab?.study;
    if(!state||state.only||!draw||home.hidden||results.hidden||results.hasAttribute("aria-busy"))return;
    if(state.perPage&&state.perPage!==studyPageSize(state)){
      redrawFocus=".study-filters summary";
      draw.keepView();
    }
  }
  function explore(measure){
    const state=tab.study;
    if(!state||selection.vertices&&!selection.complete)return;
    events??=mappedEvents(c);
    study=areaStudy(c,events,{...state,area:selection.pin.area},measure,town());
    // A question on the list uses all matching stages, including later
    // pages. A focused finding keeps its own narrower set of sources.
    if(state.view==="changes"||state.view==="money"){
      const scope=studyScope({row:{title:selection.label||"הממצאים באזור שנבחר"},
        events:study.rows.flatMap(row=>row.events||[])});
      scope.records.sort();
      if(scope.records.length>1&&!scope.links)scope.directory="map";
      state.areaScope=scope;
    }
    // Show places in the opening view first without dropping other findings
    // in the chosen area or changing their order as the resident pans.
    if(state.viewport){
      const visible=new Set(study.rows.filter(row=>row.places.some(p=>draw.visible(p,state.viewport))));
      study.rows.sort((a,b)=>Number(visible.has(b))-Number(visible.has(a)));
    }
    const previous=state.perPage||studyColors.length;
    const perPage=state.perPage=state.only?previous:studyPageSize(state);
    const first=(state.page||0)*previous;
    const page=state.page=Math.min(Math.floor(first/perPage),Math.max(0,Math.ceil(study.rows.length/perPage)-1));
    study.start=page*perPage;
    pageRows=study.rows.slice(study.start,study.start+perPage);
    if(state.only&&!pageRows.some(g=>g.key===state.only)){delete state.only;delete state.scope;}
    const shapes=new Map();
    study.drawn=[];
    pageRows.forEach((group,i)=>{
      if(state.only&&group.key!==state.only)return;
      for(const p of group.places){
        const {wkts,type}=p.geometry,signature=JSON.stringify(wkts);
        if(!shapes.has(signature)){
          study.drawn.push(p);
          const color=studyColors[i],symbol=M.placeSymbol(p.kind,p.symbol||p.map_symbol);
          shapes.set(signature,{type,wkts,symbol,color,comparison_color:color,
            label_he:p.name,site_ids:[p.id],style_key:"area-"+i});
        }
        if(!group.color)group.color=shapes.get(signature).color;
      }
    });
    const selected=state.only&&pageRows.find(group=>group.key===state.only);
    const bounds=selected?.places.map(p=>p.geometry.bounds);
    const box=bounds?.length?[0,1,2,3].map(i=>(i<2?Math.min:Math.max)(...bounds.map(b=>b[i]))):null;
    return {shapes:[...shapes.values()],box,places:study.drawn,
      select:place=>focusStudy(pageRows.findIndex(row=>row.places.includes(place)))};
  }
  // GovMap attribution stays with the map. Preserve other item sources.
  const itemSource=(url,label)=>/^https?:\/\/(?:[\w-]+\.)*govmap\.gov\.il(?:[/?#]|$)/i.test(url)?"":external(url,label);
  const sourceLink=(url,name)=>external(url,[name,dataFormat(url)].filter(Boolean).join(" · "));
  function studyRow(group,i){
    const {row,places,layer}=group,p=places[0],fund=row?.fund;
    const data=group.events,number=data?.length;
    const note=places.length?distance(p.hit):"ללא אתר מסוים במפה";
    const title=row?.title||p.name;
    const sub=fund?[fund.amount,fund.status,note].filter(Boolean).join(" · "):
      data?[number===1?"שלב אחד":number+" שלבים",stageDate(data[0].event),note].join(" · "):
      [study.options.get(layer),note].join(" · ");
    const only=tab.study.only===group.key;
    const marker=places.length?`<span class="study-pin" style="color:${group.color}">${ic("pin")}</span>`:ic("doc");
    if(places.length&&!only)return `<button type="button" class="choice" data-study-row="${i}" data-locate="${i}"
        title="${esc(title+" · "+sub)}">${marker}<span>${esc(title)}<small>${esc(sub)}</small></span>${ic("arrow")}</button>`;
    let contents="";
    if(data){
      contents=data.map(({event,moment,places})=>`<button type="button" class="choice" data-study-stage="${moment}"
        data-id="${esc(row.id)}">${ic(event.record?"doc":"calendar")}<span>${esc(event.heading)}
        <small>${esc([stageDate(event),places.map(x=>x.name).join(" · ")].join(" · "))}</small></span>${ic("arrow")}</button>`).join("");
      contents+=`<button type="button" class="choice" data-near="study-timeline" data-id="${esc(keyOf(row))}">
        ${ic("path")}<span>כל ציר הזמן והמקורות</span>${ic("arrow")}</button>`;
    }else if(fund){
      contents=`<p>${esc(fund.summary)}</p>`;
      if(fund.transfer)contents+=`<p>${esc(fund.transfer.map(([name])=>name).join(" ← "))}</p>`;
      for(const place of places)contents+=choice(c.items.get(place.question),place.name+" · "+distance(place.hit),"pin");
      contents+=`<p>${esc(fund.gap)}</p>`+choice(row,"מה אושר, מה דווח ומה חסר במקורות","wallet");
    }else{
      const note=[p.note_he,layer==="health_sites"?"נקודות ממאגר מוסדות בריאות לפי מועד הפרסום. יש לאמת את הכתובת והשירות מול המוסד.":"",p.clipped?"הסימון מציג רק חלק מהתוואי או השטח.":"",p.date].filter(Boolean);
      contents=`${note.length?"<p>"+esc(note.join(" · "))+"</p>":""}
        <div class="row">${itemSource(p.url,[p.source||"מקור המיקום",dataFormat(p.url)].filter(Boolean).join(" · "))}
        ${p.geometry.type==="point"?action("area-pin","בדיקה סביב המקום",i):""}</div>`;
      if(group.question)contents+=choice(group.question,"לשאלה ולמקורות הכתובת","pin");
      contents+=featureRows({feature:p.id}).map(q=>choice(q)).join("");
    }
    if(only)return `<article class="near-item study-detail" data-study-row="${i}">
      <h2 role="status">${marker}${esc(title)}</h2>
      ${data?"":`<div class="study-sub">${esc(sub)}</div>`}${contents}</article>`;
    return `<details class="near-item" data-study-row="${i}">
      <summary>${marker}<span>${esc(title)}<small>${esc(sub)}</small></span></summary>
      ${contents}</details>`;
  }
  function showStudy(){
    const {view,filter,topic,year,page}=tab.study;
    const {rows,options,topics,years,start}=study,area=selection.relation==="area"&&selection.pin.area;
    const control=(name,label,entries,value)=>`<select aria-label="${esc(label)}" id="area-${name}" data-area="${name}">
      ${entries.map(([id,s])=>option(id,s,value)).join("")}</select>`;
    const all=(label,entries)=>[["",label],...entries];
    const areaOptions=[...areas.values()];
    const section=(layer,label)=>`<optgroup label="${label}">${areaOptions.filter(a=>a.layer===layer)
      .map(a=>option(a.id,a.name_he,area?.id)).join("")}</optgroup>`;
    const counts=rows.reduce((n,g)=>n+(g.events?.length||0),0);
    const count=(n,one,many)=>n===1?one:n+" "+many;
    const summary=view==="changes"?count(rows.length,"נושא אחד","נושאים")+" · "+count(counts,"שלב אחד","שלבים")+" במפה":
      view==="money"?count(rows.filter(g=>g.row.fund).length,"מקרה אחד","מקרים")+" · "+count(counts,"החלטה תקציבית אחת","החלטות תקציביות"):
      count(rows.length,"מקום אחד","מקומות")+" במקורות שנבדקו";
    const span=rows.length>pageRows.length?`<div class="row study-pages">
      <button type="button" data-near="earlier" class="tiny"${page?"":" disabled"}>הקודם</button>
      <bdi>${start+1}–${start+pageRows.length} / ${rows.length}</bdi>
      <button type="button" data-near="later" class="tiny"${start+pageRows.length<rows.length?"":" disabled"}>הבא</button></div>`:"";
    const extra=view==="changes"?control("topic","תחום הפרויקט",all("כל התחומים",[...c.categories].filter(([id])=>topics.has(id))),topic)+
      control("year","שנת התיעוד",all("כל השנים",[...years].sort().reverse().map(y=>[y,y==="other"?"ללא מועד או בדיקת מקור":y])),year):"";
    const warn=area?.clipped?"הגבול חלקי. התוצאות מתייחסות רק לחלק שמוצג במפה.":area?"":coverage();
    const filters=tab.study.filters,focused=pageRows.some(row=>row.key===tab.study.only);
    const hint=focused||!pageRows.some(r=>r.places.length)?"":`<p class="study-hint">${ic("pin")}בחרו ממצא כדי לראות אותו במפה</p>`;
    results.innerHTML=`${compactMap?`<details class="area-info study-filters" ${filters?"open":""}><summary>בחירת אזור וסינון הממצאים</summary>`:""}<div class="study-controls">
      ${control("view","מה לבדוק?",Object.entries(visits).map(([id,[label]])=>[id,label]),view)}
      <select id="area-region" data-area="region" aria-label="בחירת שכונה או תחום תכנית">
        ${area?"":option("",selection.label||modes[selection.relation||"within"],"")}
        ${option(c.city,"כל היישוב",area?.id)}
        ${section("neighborhoods","שכונות ואזורים") }${section("plans","תחומי תכניות")}</select>
      ${control("filter","סוג התוצאה",all(view==="changes"?"כל השלבים":view==="money"?"כל המקרים וההחלטות":"כל סוגי המקומות",options),filter)}
      ${extra}
    </div>${compactMap?"</details>":""}
    ${warn?`<p class="check">${esc(warn)}</p>`:""}
    ${focused?action("study-back",ic("back")+"חזרה לרשימה"):`<h2 role="status">${summary}</h2>`}
    ${rows.length?hint:""}
    ${!focused?span:""}
    <div class="near-list">${rows.length?pageRows.map((row,i)=>!focused||row.key===tab.study.only?studyRow(row,i):"").join(""):"<p>לא נמצאה התאמה במקורות שמופו. אפשר לבחור אזור אחר או לשנות את הסינון.</p>"}</div>
    <p class="note study-context">${esc(visits[view][1])} ${area?sourceLink(area.url,"מקור הגבול"):esc(modes[selection.relation||"within"])}</p>`;
    if(focused){
      const detail=results.querySelector(".study-detail");
      const bus=pageRows[detail.dataset.studyRow].bus;
      if(bus)detail.append(M.stopDetails(bus));
    }
    const selector=results.querySelector(".study-filters");
    if(selector)selector.ontoggle=()=>{
      if(!selector.isConnected||!tab.study)return;
      tab.study.filters=selector.open;
      resizeStudy();
    };
    if(compactMap)fitPanel(results);
    if(redrawFocus)(results.querySelector(redrawFocus)||results.querySelector(".study-pages button:enabled"))?.focus({preventScroll:true});
    redrawFocus=null;
    (compact.matches?stack:results).scrollTop=tab.scroll||0;
  }
  results.onchange=e=>{
    if(!tab?.study||!e.target.matches("[data-area]"))return;
    const name=e.target.dataset.area,value=e.target.value;
    if(name==="region"){tab.study.filters=true;delete tab.study.viewport;delete tab.study.height;return chooseArea(value);}
    if(name==="view")tab.study={view:value,filters:true};
    else {tab.study.filters=true;tab.study[name]=value;}
    refreshStudy("#area-"+name);
  };

  function layout() {
    const picked=!!selection.pin;
    const drawing=selection.vertices&&!selection.complete;
    home.dataset.relation=selection.relation||"within";
    clear.hidden=!picked&&!drawing;
    finish.hidden=!drawing;undo.hidden=!drawing||!selection.vertices.length;
    finish.disabled=!!drawing&&selection.vertices.length<(selection.relation==="route"?2:3);
    const compactView=compactMap&&settings.hidden&&!tab.study&&!tab.expanded;
    radius.closest(".radius").hidden=!!compactView||!!selection.vertices||["contains","boundary","area"].includes(selection.relation);
    if(refine)refine.hidden=!compactMap||!!drawing||!!tab.study||!go||!c.geo;
    if(stories){
      const point=picked&&!selection.label&&!selection.vertices;
      stories.hidden=!!drawing||!go||!c.geo||compactView&&picked&&!point;
      stories.classList.toggle("suggested",point&&!tab.study);
      stories.setAttribute("aria-expanded",String(!!tab.study));
      stories.textContent=tab.study?"חזרה למפה":"מה משתנה כאן?";
    }
    results.hidden=!picked||!settings.hidden;
    home.classList.toggle("split",picked||!settings.hidden);
    home.classList.toggle("picked",picked);
    if(tab.study?.height&&!tab.study.only)stack.style.setProperty("--changes-height",tab.study.height+"px");
    else stack.style.removeProperty("--changes-height");
    hint.textContent=picked?selection.label||"לחצו במקום אחר להזזת הסיכה":"בחרו נקודה במפה כדי לגלות מה יש סביבה";
    if(highlights&&picked&&selection.label&&!tab.study&&!tab.expanded)hint.textContent="מה כדאי לדעת על המקום?";
    if(tab.study?.only)hint.textContent="המפה מציגה את הממצא שבחרתם";
    if(drawing)hint.textContent=modes[selection.relation]+" · "+selection.vertices.length+" נקודות";
    else if(!selection.label&&selection.relation&&selection.relation!=="within")
      hint.textContent=modes[selection.relation]+(picked?"":" · בחרו נקודה");
    options.setAttribute("aria-expanded",String(!settings.hidden));
    options.textContent=settings.hidden?"כלי מפה":"סגירת הכלים";
  }
  function setTools(open) {
    settings.hidden=!open;
    stack.scrollTop=0;
    home.classList.remove("scrolled");
    layout();
  }
  options.onclick=()=>setTools(settings.hidden);
  function resetResults() {
    cancelPreview();
    dismiss();
    if(tab.study){tab.study.page=0;delete tab.study.only;delete tab.study.scope;}
    tab.group="";
    tab.expanded=false;
    tab.scroll=stack.scrollTop=0;
    setTools(false);
    results.replaceChildren();
    results.scrollTop=0;
    if(!home.hidden)window.scrollTo(0,0);
  }
  function pointRadius(level,extent){
    const requested=selection.preset??500;
    if(selection.preset||!Number.isFinite(level))return requested;
    const span=Math.min(frame.clientWidth,frame.clientHeight);
    let diameter=span*M.metersPerPixel(level);
    // A pin can be anywhere in the view. Only narrow the automatic search
    // to fit the nearest edge, never a resident's explicitly chosen distance.
    if(extent){
      const {x,y}=selection.pin;
      const edge=Math.min(x-extent.xmin,extent.xmax-x,y-extent.ymin,extent.ymax-y);
      if(edge>0)diameter=Math.min(diameter,2*edge);
    }
    const maxRadius=diameter/M.fitMargin;
    return requested<=maxRadius?requested:
      [0.5,1,2,5,10,20,25,50,75,...presets].findLast(r=>r<=maxRadius)??maxRadius;
  }
  function fitPinView({level,center}){
    // A decision map can be wider than the map beside the results. Keep
    // its centre unless the smaller frame would hide the new pin. If we
    // have to pan, leave room for the automatic circle as well.
    const {x,y}=selection.pin,unit=M.metersPerPixel(level);
    const w=frame.clientWidth*unit/2,h=frame.clientHeight*unit/2;
    const pad=selection.preset?0:pointRadius(level)*M.fitMargin/2;
    const fit=(c,p,half,margin)=>Math.abs(c-p)<=half-margin?c:
      p+Math.sign(c-p)*Math.max(0,half-Math.max(margin,pad));
    const cx=fit(center?.x??x,x,w,20*unit),cy=fit(center?.y??y,y,h,40*unit);
    selection.radius=pointRadius(level,{xmin:cx-w,xmax:cx+w,ymin:cy-h,ymax:cy+h});
    return {level,center:{x:cx,y:cy}};
  }
  function placeAt({place,site,feature,id}) {
    // The directory and the nearby feature list may share an approved
    // drawing. Do not match different school sites by label or distance.
    if(highlights&&!site){
      feature??=c.geo.local_map.drawing_groups?.["layer/"+id];
      if(feature){
        const linked=[...sites().keys()].filter(k=>k===feature||c.geo.local_map.drawing_groups?.[k]===feature);
        if(linked.length===1)return chooseSite(linked[0]);
      }
    }
    clearSketch();
    const [x,y]=place.geometry.bounds;
    const area=place.area;
    const level=area?undefined:frame.contentWindow?.municipalMapState?.level;
    selection.pin=area?{x,y,area,links:place.links||[]}:
      {x,y,symbol:place.symbol,comparisons:M.comparisonLinks(c.geo.local_map,place)};
    if(site)selection.pin.site=site;
    if(feature)selection.pin.feature=feature;
    selection.label=place.name;
    const [a,b,d,e]=area?.geometry.bounds||[];
    const span=area?Math.max(x-a,y-b,d-x,e-y):0;
    resetResults();
    selection.radius=area?(selection.preset??(presets.find(r=>r>=span)||2000)):pointRadius(level);
    draw?.(level);
  }
  radius.onchange=()=>{
    selection.preset=selection.radius=Number(radius.value);
    if(selection.pin){const group=tab.group;resetResults();tab.group=group;draw?.();}
    else if(tab)tab.near={...selection};
  };
  clear.onclick=()=>{
    tab.study=null;
    clearSketch();
    selection.pin=null;selection.label="";selection.radius=selection.preset??500;
    resetResults();draw?.();
  };
  function coverage() {
    const pin=selection.pin,atlas=c.geo.local_map;
    const inside=rings=>rings&&M.insideRings(pin.x,pin.y,rings);
    if(inside(atlas.itm_bounds))return "";
    return inside(atlas.national_bounds)?"הכיסוי בנקודה הזאת חלקי.":"הנקודה מחוץ לתחום הבדיקה של המפה המקומית.";
  }
  function loading(zoomOnly=false){
    cancelPreview();
    tab.near={...selection};
    layout();
    renderRadius();
    // Zoom only regroups markers. The same area and sources remain valid.
    if(!zoomOnly)results.setAttribute("aria-busy","true");
    status.textContent="המפה מתעדכנת…";
    retry.hidden=true;
  }
  function failed(){
    status.textContent="לא ניתן להציג את המפה כרגע.";
    retry.hidden=false;
    results.removeAttribute("aria-busy");
  }
  // An explicit tap can discover a place even on the initial, quiet map.
  function targetAt(p){
    const extent=frame.contentWindow?.municipalMapState?.extent;
    const sx=p.sx||(extent?.xmax-extent?.xmin)/frame.clientWidth;
    const sy=p.sy||(extent?.ymax-extent?.ymin)/frame.clientHeight;
    let closest,outline,distance=10,size=Infinity;
    const consider=(place,target)=>{
      const g=place.geometry;
      if(g?.crs!==2039||!g.bounds)return;
      const [x,y,r,t]=g.bounds;
      if(g.type==="point"){
        // At town scale a few pixels can span several buildings. Keep
        // an unmarked point from taking over an entire neighbourhood.
        if(Math.hypot(p.x-x,p.y-y)>20)return;
        const pixels=Math.hypot((p.x-x)/sx,(p.y-y)/sy);
        if(pixels<distance){closest=target;distance=pixels;}
      }else if(g.type==="polygon"&&(r-x)*(t-y)<size&&draw.contains(p,place)){
        outline=target;size=(r-x)*(t-y);
      }
    };
    // The map also has neighbourhoods without linked council records.
    // Keep them selectable, with an explicit gap instead of town-wide news.
    for(const [id,area] of areas)if(area.layer==="neighborhoods")consider(area,{zone:id});
    const groups=c.geo.local_map.drawing_groups||{};
    for(const [id,site] of sites()){
      if(areas.get(id)?.layer==="neighborhoods"||c.zones.has(id)||
          areas.get(groups[id])?.layer==="neighborhoods")continue;
      consider(site,{site:id});
    }
    for(const [id,f] of Object.entries(c.geo.features))if(f.kind!=="anchor"&&f.geometry?.type==="point")consider(f,{feature:id});
    return closest||outline;
  }
  function preview(target,opener){
    const {zone,site,feature,object}=target;
    const named=zone&&areas.get(zone),place=site&&sites().get(site),item=feature&&c.geo.features[feature];
    const title=zone?c.zones.get(zone)?.label||named?.name_he:place?.name||item?.name_he||object?.name;
    if(!title)return;
    const context={zone,site,feature,records:[...place?.records||[]],
      questions:feature?featureRows({feature}).map(row=>({row,where:"שאלה על מקום זה"})):[],
      features:named?draw.featuresIn(named):feature?[feature]:[]};
    const summary=highlights(context);
    const body=document.createElement("div");
    body.className="place-preview";
    const limit=summary.limit||place?.limit||item?.limit_he||
      (zone?"הגבול במפה משמש להתמצאות. יש לבדוק בנפרד אם החלטה חלה על כתובת מסוימת.":"המיקום במפה אינו מאשר זמינות או זכאות לשירות.");
    body.innerHTML=`<div class="news nearby-picks">${summary.cards||'<p class="note">לא נמצאה תשובה מאומתת למקום הזה במקורות שנבדקו.</p>'}</div>
      ${context.comparisons?.size?"<h3>מה המשמעות למגרש שלי?</h3>":""}
      <p class="note">${esc(limit)}</p>
      <div class="row">${action("ask",ic("talk")+(zone?"שאלו על האזור הזה":"שאלו על המקום הזה"))}
      ${action("all","לכל הממצאים באזור"+ic("arrow"))}</div>`;
    if(!opener)return [summary.title||title,body.querySelector(".news-title strong")?.textContent].filter(Boolean).join(" · ");
    let restore;
    const close=openInfo({opener,title:summary.title||title,icon:"pin",label:zone?"מה כדאי לדעת על האזור?":"מה כדאי לדעת על המקום?",
      body,selection:context.records,preview:context,onClose:()=>restore?.()});
    if(!close)return;
    restore=draw.preview(place||named||item||object);
    if(compactMap)fitPanel($("#panel"));
    body.querySelector('[data-near="ask"]').onclick=()=>$("#modal-top textarea").focus();
    body.querySelector('[data-near="all"]').onclick=()=>{
      close();
      tab.study=null;
      if(zone)chooseArea(zone);
      else if(site)chooseSite(site);
      else if(object?.geometry.type==="polygon")chooseArea(object.id,{...object,name_he:title});
      else placeAt({feature,place:{...object,...item,name:summary.title||title}});
      tab.expanded=true;
      layout();
    };
  }
  // Hover only inspects rendered objects. Never search the underlying
  // catalogue, the radius ring or the municipal background on pointer move.
  function drawnPlace(point){
    const pin=selection.pin;
    if(!pin)return;
    const near=(x,y)=>Math.hypot((point.x-x)/point.sx,(point.y-y)/point.sy)<=11;
    let area;
    for(const place of tab.study&&study?.drawn||[]){
      const g=place.geometry;
      if(g.type==="point"&&near(...g.bounds))return place;
      if(g.type==="polygon"&&draw.contains(point,place))area=place;
    }
    if(area)return area;
    if(pin.area&&pin.area.id!==c.city&&draw.contains(point,pin.area))return pin.area;
    if((pin.site||pin.feature)&&near(pin.x,pin.y))return pin;
  }
  let previewTimer,hovered;
  function cancelPreview(){
    clearTimeout(previewTimer);
    delete hint.dataset.preview;
    hovered=null;
  }
  function hover(item,point){
    focusedNode?.classList.remove("highlight");
    focusedNode=groupNodes.get(item);
    focusedNode?.classList.add("highlight");
    if(!point||!compactMap||compact.matches||selection.vertices||!selection.pin||results.hasAttribute("aria-busy"))return cancelPreview();
    const object=item||drawnPlace(point);
    if(object===hovered)return;
    cancelPreview();
    if(!object)return;
    hovered=object;
    const owner=tab;
    previewTimer=setTimeout(()=>{
      if(owner!==tab||home.hidden||document.hidden||!frame.matches(":hover")||
          document.querySelector("dialog[open],.suggestions:not([hidden])")||
          document.activeElement?.matches("input,textarea")&&document.activeElement.value)return;
      // A pointer pause must never focus a dialog or change the pin.
      // Preview in the existing heading, outside the zoom and pan surface.
      const id=item?item.sites.length===1&&item.place.site_id:object.site||object.feature||object.id;
      const target=areas.has(id)?{zone:id}:sites().has(id)?{site:id}:c.geo.features[id]?{feature:id}:!item?{object}:null;
      const text=target&&preview(target);
      hint.dataset.preview=text||(item?.label||object.name);
    },160);
  }
  function inspect(group,member){
    if(home.hidden||!group||!groups.includes(group))return;
    const item=member?{sites:[member],place:member.items[0].place,
      entryLabel:member.items.length===1?"החלטה אחת":member.items.length+" החלטות"}:group;
    const site=!member&&item.sites.length===1&&item.sites[0].items[0]?.place.site_id;
    if(highlights&&site&&areas.has(site)&&c.zones.has(site))return preview({zone:site},frame);
    if(highlights&&site&&sites().has(site))return preview({site},frame);
    const body=document.createElement("div");
    body.className="place-notes";
    // A numbered cluster can contain many decisions about the same place.
    // Let residents select a place directly or see the whole group on the map.
    const members=highlights&&item.sites.length>1;
    body.innerHTML=members?item.sites.map(({items},index)=>{
      const hit=items[0],count=items.length===1?"החלטה אחת":items.length+" החלטות";
      return `<button type="button" class="choice" data-member="${index}">${ic("pin")}
        <span>${esc(hit.place.name)}<small>${esc(count+" · "+distance(hit))}</small></span>${ic("arrow")}</button>`;
    }).join(""):groupItems(item);
    let restore;
    const close=openInfo({opener:frame,icon:"pin",label:"בסביבה שלי · "+(members?item.placeLabel:item.entryLabel),
      title:members?"באיזה מקום להתמקד?":item.sites.length>1?item.sites.length+" מקומות במפה":item.place.name,
      body,onClose:()=>restore?.(),
      selection:item.sites.flatMap(site=>site.items.map(hit=>hit.id)),
      // Distances stay in this window. A search receives only public record IDs.
      nearby:{places:item.sites.length,rows:item.sites.flatMap(site=>site.items.map(hit=>({
        record:hit.id,name:hit.place.name,note:hit.place.limit,distance:distance(hit)})))}});
    if(!close)return;
    if(item.view){
      body.insertAdjacentHTML("afterbegin",zoomButton(item));
      body.querySelector('[data-near="zoom"]').onclick=()=>{close();draw.zoomGroup(item);};
    }
    if(member){
      const shape=c.geo.decision_places.objects[member.key];
      restore=draw.preview({...shape,name:item.place.name,id:item.place.site_id});
      body.insertAdjacentHTML("afterbegin",action("members",ic("back")+"חזרה לרשימת המקומות"));
      body.querySelector('[data-near="members"]').onclick=()=>{close();inspect(group);};
    }
    for(const row of body.querySelectorAll("[data-member]"))row.onclick=()=>{
      close();
      inspect(group,group.sites[row.dataset.member]);
    };
    if(compactMap)fitPanel($("#panel"));
  }
  function mapSettings(){
    const atlas=c.geo.local_map;
    areas=new Map([[c.city,{...atlas.municipality_area,id:c.city,name_he:c.name}]]);
    for(const [id,o] of Object.entries(atlas.objects))
      if(["plans","neighborhoods"].includes(o.layer)&&o.geometry?.crs===2039&&o.geometry.type==="polygon"&&
         o.geometry.wkts?.length&&o.geometry.bounds?.every(Number.isFinite))
        areas.set(id,{...o,id,name_he:o.name+(o.clipped?" · גבול חלקי":"")});
    const [w,s,e,n]=atlas.municipality_area.geometry.bounds;
    const national=explorationLayers(M,{x:(w+e)/2,y:(s+n)/2});
    const guidance={city:c.city,profile:"nearby",manualOnly:true,label:"בסביבה שלי",defaults:new Set(),manual:null};
    const change=event=>{
      if(event==="saved")return nationalMenu.sync(frame.contentWindow.municipalMapState?.layer_statuses||[]);
      draw?.layersChanged();
    };
    const nationalMenu=M.nationalMenu(national,change,guidance,provider);
    const density=M.densityControl("סימון בלבד",change);
    nationalMenu.querySelector("summary").after(density);
    directory=M.placeDirectory(atlas,placeAt,()=>selection.pin,c.geo);
    settings.replaceChildren();
    if(directory)settings.append(directory);
    settings.append(nationalMenu);
    settings.insertAdjacentHTML("beforeend",'<div id="point-extras"></div>');
    return {national,nationalMenu,density};
  }
  function updateChecks() {
    const extras=$("#point-extras");
    checks?.abort();
    extras.replaceChildren();
    if(!selection.pin||selection.vertices||["area","boundary"].includes(selection.relation))return;
    const pin=selection.pin;
    if(pin.comparisons?.length)extras.append(M.comparisonDetails(pin.comparisons));
    if(coverage()&&!M.insideRings(pin.x,pin.y,c.geo.local_map.national_bounds||[]))return;
    const group=document.createElement("details");
    group.innerHTML="<summary>בדיקות נוספות בנקודה</summary>";
    extras.append(group);
    checks=new AbortController();
    const signal=checks.signal;
    group.ontoggle=()=>{
      if(!group.open||group.children.length>1||signal.aborted)return;
      if(frame.dataset.provider==="local"){
        group.insertAdjacentHTML("beforeend","<p>הכיסוי המקומי חלקי. לבדיקות מקוונות אפשר לעבור ל־GovMap.</p>");
        for(const {item,label} of frame.contentWindow.localRenderer?.at(pin,selection.radius)||[]){
          group.insertAdjacentHTML("beforeend",`<p><b>${esc(item.name)}</b> · ${esc(label)} ${external(item.url,item.source||"מקור")}</p>`);
        }
      }
      for(const kind of ["planning","tender","authority","transport","drainage","nature","canopy","census"])
        group.append(M.pointCheck(pin,{kind,signal,radius:selection.radius,drawCanopy:draw.canopy}));
    };
  }
  const featureRows=hit=>(c.byFeature.get(hit.feature)||[]).map(q=>c.items.get(keyOf(q)))
    .filter(q=>q&&!q.detail.awaiting_source_review);
  function ready(decisions,places,markers=[],focused="",zoomOnly=false){
    results.removeAttribute("aria-busy");
    const mapName=frame.dataset.provider==="local"?"מפה מקומית":"GovMap · המרכז למיפוי ישראל";
    status.textContent=mapName+(markers.some(m=>m.number>1)?" · המספרים מציינים כמה מקומות יש בכל קבוצה":"");
    retry.hidden=true;
    renderRadius();
    if(!zoomOnly)updateChecks();
    if(!selection.pin)return;
    if(selection.vertices&&!selection.complete){
      results.textContent="בחרו נקודות נוספות במפה ולחצו על סיום.";
      return;
    }
    const groupChanged=(focus==="group")!==(focused==="group");
    groups=markers;focus=focused;
    if(tab.study&&study){
      if(!zoomOnly)showStudy();
      return;
    }
    if(!zoomOnly) {
      if(highlights)nearSites=[...new Set(decisions.filter(d=>!d.place.orientation_only).map(d=>d.place.site_id))];
      features=places;
      records=[];
      questions=[];
      const ids=new Set(),seen=new Set();
      for(const hit of decisions)if(!ids.has(hit.id)&&c.items.has("record:"+hit.id)){
        ids.add(hit.id);
        records.push(hit);
      }
      const include=(q,where)=>{
        if(!q||seen.has(keyOf(q))||q.detail?.awaiting_source_review)return;
        seen.add(keyOf(q));questions.push({row:q,where});
      };
      for(const place of places)for(const row of featureRows(place))include(row,place.title);
      for(const hit of records){
        const project=c.records.get(hit.id)?.issue;
        if(project)include(c.items.get("project:"+project),"ציר זמן · "+hit.place.name);
      }
      // A wider review is context for a decision in the circle. It is never
      // counted as a local site nor used to infer another site's location.
      for(const q of c.insights)if(q.records.some(id=>ids.has(id)))include(q,"לפי החלטה בסביבה");
      for(const q of c.questions)if(q.detail.cross_topic_story&&q.records?.some(id=>ids.has(id)))
        include(q,"לפי החלטה בסביבה");
    }
    if(!zoomOnly||groupChanged||tab.group==="records")showResults();
  }

  function groupItems(item){
    return item.sites.flatMap(site=>site.items).map(hit=>{
      const row=c.items.get("record:"+hit.id);
      const p=hit.place;
      return `<div class="site" data-place="${esc(p.object)}">${choice(row,p.name+" · "+distance(hit),"doc")}
        ${p.limit?`<p>${esc(p.limit)}</p>`:""}${itemSource(p.source_url,p.provider||"מקור המיקום")}</div>`;
    }).join("");
  }
  function zoomButton(item,i){
    return action("zoom",ic("open")+`הצגת ${item.sites.length} מקומות במפה`,i);
  }
  function groupCard(item,i){
    const label=item.sites.length>1?item.entryLabel+" ב־"+item.sites.length+" מקומות":item.label;
    return `<details class="near-item" data-marker="${i}"><summary>
      ${item.number>1?`<b class="number" aria-label="${esc(item.placeLabel)}">${item.number}</b>`:ic("pin")}<span>${esc(label)}
      <small>${esc(item.sites.length>1?item.place.name:item.title)}</small></span>${ic("arrow")}</summary>
      ${item.view?zoomButton(item,i):""}${groupItems(item)}</details>`;
  }
  function placeCard(hit,i){
    const source=hit.bus?.stop||hit.source;
    const f=c.geo.features[hit.feature],canPick=hit.bus||f?.geometry?.type==="point"||c.geo.area_pins?.[hit.feature];
    return `<details class="near-item" data-feature="${i}"><summary>${ic("pin")}
      <span>${esc(hit.title)}<small>${distance(hit)}${hit.bus?" · תחנת אוטובוס":""}</small></span>${ic("arrow")}</summary>
      ${hit.limit?`<p>${esc(hit.limit)}</p>`:""}
      <div class="row">${canPick?action("place","העברת הסיכה לכאן",i):""}
      ${f?.geometry?.type==="polygon"?action("boundary","מה גובל בשטח?",i):""}
      ${itemSource(source?.url,source?.title||"מקור המיקום")}</div>
      ${featureRows(hit).map(q=>choice(q)).join("")}</details>`;
  }
  function showResults(){
    const selectionTypes=[["places","מקומות",features.length],["questions","שאלות",questions.length],
      ["records","החלטות",records.length]];
    const available=selectionTypes.filter(t=>t[2]);
    if(!available.some(t=>t[0]===tab.group))tab.group=available[0]?.[0]||"";
    const nav=available.map(([id,label,n])=>`<button type="button" data-near="filter"
      data-id="${id}" aria-pressed="${tab.group===id}">${label} <b>${n}</b></button>`).join("");
    const named=selection.relation==="area";
    const warning=named?"":coverage(),area=named||selection.relation==="boundary"?null:selection.pin.area;
    const extended=selection.relation&&selection.relation!=="within";
    let body="";
    if(tab.group==="records"){
      const shown=new Set(groups.flatMap(m=>m.sites.flatMap(s=>s.items.map(d=>d.id))));
      body=(focus&&(!highlights||focus!=="group")?action("overview",ic("back")+"לכל העיגול"):"")+groups.map(groupCard).join("");
      const rest=records.filter(hit=>!shown.has(hit.id));
      if(rest.length)body+="<h3>עוד בעיגול</h3>"+rest.map(hit=>choice(c.items.get("record:"+hit.id),
        hit.place.name+" · "+distance(hit),"doc")).join("");
    }else if(tab.group==="places")body=features.map(placeCard).join("");
    else if(tab.group==="questions")body=questions.map(q=>choice(q.row,q.where)).join("");
    else body="<p>לא מצאנו תוצאות בטווח הזה. נסו להגדיל את הרדיוס או להזיז את הסיכה.</p>";
    if(extended)body=body.replace("עוד בעיגול","תוצאות נוספות").replace("לכל העיגול","לכל התוצאות");
    const zone=named&&selection.pin.area.id;
    const site=selection.pin.site&&sites().get(selection.pin.site);
    const feature=selection.pin.feature;
    const mapPin=compactMap&&!selection.label&&!extended&&!site&&!feature;
    const summary=highlights?.({mapPin,zone:site?undefined:zone,site:site?.id,feature,records:site?[...site.records]:records.map(hit=>hit.id),
      features:site?[]:feature?[feature]:features.map(hit=>hit.feature),questions});
    // A tap can be in a known neighbourhood and near a named site.
    // Offer both as explicit choices. Never turn a radius into a boundary.
    const target=site?{site:site.id}:zone&&areas.get(zone)?.layer==="neighborhoods"?{zone}:feature?{feature}:
      !extended&&targetAt(selection.pin);
    const narrow=[];
    if(compactMap&&!named&&!site&&!feature&&!extended){
      const groups=c.geo.local_map.drawing_groups||{};
      const district=features.filter(hit=>hit.inside).map(hit=>groups[hit.feature]||hit.feature)
        .find(id=>areas.has(id)&&c.zones.has(id));
      if(district&&district!==target?.zone)narrow.push(action("district",ic("pin")+esc(c.zones.get(district).label),district));
      const nearby=nearSites.map(id=>sites().get(id)).find(s=>s?.geometry.type==="point");
      if(nearby&&nearby.id!==target?.site)narrow.push(action("site",ic("pin")+esc(nearby.name),nearby.id));
    }
    const limit=site?.limit||summary?.limit;
    const compactList=summary&&!selection.vertices;
    // Keyboard and touch users can open the same place dialog after a tap
    // or a selection from the existing neighbourhood picker.
    if(compactMap&&target){
      const label=target.zone?c.zones.get(target.zone)?.label||areas.get(target.zone)?.name_he:sites().get(target.site)?.name||c.geo.features[target.feature]?.name_he;
      if(label)narrow.unshift(action("preview",ic("info")+"פרטים על "+esc(label)));
    }
    const list=`<div class="result-types">${nav}${action("up","למפה ↑")}</div>
      ${extended?`<p class="note">${esc(modes[selection.relation])} · קשר גאוגרפי בלבד. המידע עשוי להתייחס גם לסביבה.</p>`:
        available.length?`<p class="note">${tab.group==="questions"?"שאלות וצירי זמן שקשורים למקום או להחלטה בעיגול. חלקם עוסקים ביישוב כולו.":
        tab.group==="records"?(groups.some(g=>g.number>1)?"כל מספר מציין כמה מקומות יש בקבוצה. לחצו עליו כדי לראות את המקומות וההחלטות.":"אלו החלטות על מקומות שנמצאים בעיגול."):"המרחק בקו אווירי. מוצגים רק מקומות שנמצאים במלואם בעיגול."}</p>`:""}
      ${available.length?`<div class="near-list">${body}</div>`:summary?.cards?"":body}`;
    const range=mapPin?`<small class="pin-range">ברדיוס ${selection.radius} מ׳</small>`:"";
    results.innerHTML=`<h2>${esc(selection.label||(extended?modes[selection.relation]:"מה יש בסביבה?"))}${range}</h2>
      ${compactList&&focus==="group"?action("overview",ic("back")+"חזרה לכל הסימונים"):""}
      ${compactList?`<details class="area-info all-nearby" ${tab.expanded?"open":""}>
        <summary><span>לכל הממצאים באזור</span><span>חזרה לתקציר</span></summary>
        ${list}</details>`:""}
      <div class="near-overview">
      ${warning?`<p class="check">${esc(warning)}</p>`:""}
      ${area?`<details class="area-info"><summary>הסיכה היא נקודת דוגמה בשטח</summary>
        <p>${esc([area.role_he,area.limit_he].filter(Boolean).join(" "))}</p>
        ${(selection.pin.links||[]).map(l=>external(l.href,l.label||"מקור")).join(" ")}</details>`:""}
      ${narrow.length||summary?.watch?`<div class="row item-actions">${narrow.join("")}${summary?.watch||""}</div>`:""}
      ${summary&&limit?`<p class="note">${esc(limit)}</p>`:""}
      ${summary?.cards?`<div class="news nearby-picks">${summary.cards}</div>`:
        summary?'<p class="note">לא נמצאה תשובה ממוקדת בבחירה הזאת. אפשר לשאול שאלה או לבדוק את הסביבה.</p>':""}
      </div>${compactList?"":list}`;
    const open=results.querySelector('[data-near="preview"]');
    if(open)open.onclick=()=>preview(target,open);
    const all=results.querySelector(".all-nearby");
    if(all)all.ontoggle=()=>{
      if(!all.isConnected||!!tab.expanded===all.open)return;
      tab.expanded=all.open;
      tab.scroll=stack.scrollTop=results.scrollTop=0;
      layout();
    };
    groupNodes.clear();
    results.querySelectorAll("[data-marker]").forEach(node=>groupNodes.set(groups[node.dataset.marker],node));
    results.querySelectorAll("[data-feature]").forEach(node=>{
      const bus=features[node.dataset.feature].bus;
      if(bus)node.querySelector(".row").before(M.stopDetails(bus));
    });
    if(compactMap)fitPanel(results);
    (compact.matches?stack:results).scrollTop=tab.scroll||0;
  }
  // Fit complete rows into the remaining space below the map controls.
  // Keep native document flow on phones, where the panel is below the map.
  function fitRows(host,list,rows){
    if(compact.matches?rows.length<=3:rows.length<2||host.scrollHeight<=host.clientHeight+1)return;
    const pager=document.createElement("div");
    pager.className="row result-nav";
    pager.innerHTML=`<button type="button" class="tiny">הקודם</button><bdi role="status"></bdi>
      <button type="button" class="tiny">הבא</button>`;
    list.append(pager);
    const boxes=rows.map(r=>r.getBoundingClientRect());
    const space=boxes.at(-1).bottom-boxes[0].top-(host.scrollHeight-host.clientHeight)-4;
    const starts=[0];
    for(let i=1;i<rows.length;i++){
      if(compact.matches?i%3===0:boxes[i].bottom-boxes[starts.at(-1)].top>space)starts.push(i);
    }
    const [back,range,next]=pager.children;
    function show(page){
      const first=starts[page],end=starts[page+1]??rows.length;
      list.dataset.first=first;
      rows.forEach((r,i)=>{r.hidden=i<first||i>=end;});
      const more=list.querySelector(":scope>h3");
      if(more?.nextElementSibling)more.hidden=more.nextElementSibling.hidden;
      range.textContent=(first+1===end?end:`${first+1}–${end}`)+" / "+rows.length;
      back.disabled=!page;
      next.disabled=end===rows.length;
      back.onclick=()=>show(page-1);
      next.onclick=()=>show(page+1);
      host.scrollTop=0;
    }
    show(starts.findLastIndex(start=>start<=Number(list.dataset.first||0)));
  }
  function fitPanel(host){
    if(!host.clientHeight)return;
    host.querySelector(".result-nav")?.remove();
    host.querySelectorAll("[data-first]>[hidden]").forEach(node=>node.hidden=false);
    host.classList.remove("compact-picks","tight-study");
    const news=host.querySelector(".nearby-picks");
    if(compact.matches){
      if(news?.clientHeight&&host.querySelector(".pin-range"))
        fitRows(host,news,[...news.querySelectorAll(":scope>.choice")]);
      return;
    }
    if(host.scrollHeight<=host.clientHeight+1)return;
    if(news?.clientHeight){
      host.classList.add("compact-picks");
      fitRows(host,news,[...news.querySelectorAll(":scope>.choice")]);
      return;
    }
    const detail=host.querySelector(".study-detail,.place-notes");
    if(detail){
      const routes=detail.querySelector(".stopDirections[open]");
      if(routes)fitRows(host,routes,[...routes.querySelectorAll(":scope>div")]);
      else fitRows(host,detail,[...detail.querySelectorAll(":scope>.choice,:scope>.site")]);
      return;
    }
    const list=host.querySelector(".all-nearby[open] .near-list");
    if(list){
      const open=list.querySelector(".near-item[open]");
      if(open){
        const rows=[...list.children];
        list.dataset.first=rows.indexOf(open);
        for(const row of rows)row.hidden=row!==open;
        fitRows(host,open,[...open.querySelectorAll(":scope>.site,:scope>.choice")]);
      }else fitRows(host,list,[...list.children]);
    }else if(host.querySelector(".study-filters"))host.classList.add("tight-study");
  }
  if(compactMap){
    const panel=$("#panel");
    const fit=()=>{
      resizeStudy();
      fitPanel(results);
      if(panel?.classList.contains("map-detail"))fitPanel(panel);
    };
    const sizes=new ResizeObserver(fit);
    sizes.observe(results);
    if(panel)sizes.observe(panel);
    results.addEventListener("toggle",e=>{
      if(e.target.matches(".near-item[open]")){
        const other=results.querySelectorAll(".near-item[open]");
        if(!compact.matches)for(const row of other)if(row!==e.target)row.open=false;
      }
      fitPanel(results);
    },true);
    document.fonts.ready.then(fit);
  }
  for(const container of [results,stack])container.addEventListener("scroll",()=>{
    if(!tab||results.hidden||home.hidden||container!==(compact.matches?stack:results))return;
    tab.scroll=container.scrollTop;
    home.classList.toggle("scrolled",compact.matches&&tab.scroll>88);
  });
  results.onclick=e=>{
    const locate=e.target.closest("[data-locate]");
    if(locate||e.target.closest('[data-near="study-back"]')){
      e.preventDefault();
      if(!tab.study||results.hasAttribute("aria-busy"))return;
      if(locate)return focusStudy(Number(locate.dataset.locate));
      const index=pageRows.findIndex(row=>row.key===tab.study.only);
      delete tab.study.only;delete tab.study.scope;
      redrawFocus=`[data-locate="${index}"]`;
      tab.scroll=stack.scrollTop=results.scrollTop=0;
      draw();
      return;
    }
    const stage=e.target.closest("[data-study-stage]");
    if(stage){
      const moment=Number(stage.dataset.studyStage),key="project:"+stage.dataset.id;
      if(c.items.has(key)&&c.stages.get(stage.dataset.id)?.[moment])go({key,layer:2,moment,big:true});
      return;
    }
    const el=e.target.closest("[data-near]");
    if(!el)return;
    const {near,id}=el.dataset;
    if(near==="study-timeline")return go({key:id,layer:2});
    if(near==="district")return preview({zone:id},el);
    if(near==="site")return preview({site:id},el);
    if(near==="up"){stack.scrollTop=0;return;}
    // The inline GovMap waits for a visible host before drawing. On phones
    // the paging controls and result rows can be below the entire map.
    if(compact.matches&&["earlier","later","zoom","overview"].includes(near))stack.scrollTop=0;
    if(near==="earlier"||near==="later"){
      tab.study.page+=near==="later"?1:-1;
      delete tab.study.only;delete tab.study.scope;tab.scroll=0;
      redrawFocus='[data-near="'+near+'"]:enabled';
      draw.keepView();return;
    }
    if(near==="area-pin"){
      tab.study=null;
      return placeAt({place:pageRows[id].places[0]});
    }
    if(near==="filter"){
      tab.group=id;tab.expanded=true;
      tab.scroll=compact.matches?Math.min(stack.scrollTop,$("#near-figure").offsetHeight):0;
      showResults();
      results.querySelector('[aria-pressed="true"]').focus({preventScroll:true});
    }else if(near==="zoom")draw.zoomGroup(groups[id]);
    else if(near==="overview")draw.overview();
    else if(near==="boundary"){
      const area=c.geo.features[features[id].feature];
      const [a,b,d,e]=area.geometry.bounds;
      clearSketch();
      selection.pin={area,x:(a+d)/2,y:(b+e)/2};
      selection.label=area.name_he;
      selection.radius=Math.max(100,(d-a)/2,(e-b)/2);
      selection.relation="boundary";
      resetResults();draw();
    }else if(near==="place"){
      const hit=features[id],f=c.geo.features[hit.feature];
      if(highlights&&areas.has(hit.feature)&&c.zones.has(hit.feature))return chooseArea(hit.feature);
      if(hit.bus)return placeAt({place:hit.bus.stop});
      const area=f.geometry.type==="polygon"?f:null;
      placeAt({feature:highlights?f.id:null,place:{name:hit.title,geometry:area?{bounds:c.geo.area_pins[f.id]}:f.geometry,area,links:area?.role_links}});
    }
  };
  function start(pinView){
    if(!M||!home.openAreaMap||!c.geo){failed();return;}
    controller?.abort();
    controller=new AbortController();
    try {
      const settings=mapSettings();
      loading();
      draw=home.openAreaMap(frame,c.geo,selection,controller.signal,{
        ...settings,pinView,providerButton:provider,loading,ready,failed,hover,inspect,explore,
        restarting:loading,
        onPick(level){
          // A new pin starts in the normal map view. Changing filters or
          // the radius within a study still keeps that study open.
          tab.study=null;
          redrawFocus=null;
          resetResults();
          // A new point searches the actual circle that fits at this scale.
          // Zooming an existing search or choosing a radius keeps its scope.
          if(!selection.vertices&&!["contains","area","boundary"].includes(selection.relation)){
            selection.radius=pointRadius(level,frame.contentWindow.municipalMapState.extent);
          }
        }
      });
    }catch(error){console.error(error);failed();}
  }
  retry.onclick=()=>!c.geo?location.reload():draw?draw.retry():start();
  return {
    sites,
    finding(next){
      if(tab===next&&tab?.study?.only)return pageRows?.find(row=>row.key===tab.study.only);
    },
    features(next){return tab===next&&!tab.study&&!results.hasAttribute("aria-busy")?features.map(hit=>hit.feature):[];},
    clear(){clear.click();},
    zone(id){
      if(!draw||!areas?.has(id))return false;
      tab.study=null;
      chooseArea(id);
      return true;
    },
    selection(next){
      if(highlights&&tab===next&&selection.pin){
        if(tab.study||selection.vertices&&!selection.complete)return [];
        if(selection.pin.site)return [...(sites().get(selection.pin.site)?.records||[])];
        if(selection.relation==="area"&&!areas.has(selection.pin.area?.id))return [];
        if(selection.relation==="area"&&selection.pin.area?.layer==="neighborhoods"&&!c.zones.has(selection.pin.area.id))return [];
        if(results.hasAttribute("aria-busy")){
          const pending=draw?.decisions?.()||[];
          return [...new Set(pending.map(hit=>hit.id).filter(id=>c.items.has("record:"+id)))];
        }
        return results.childElementCount?records.map(hit=>hit.id):[];
      }
      if(tab===next&&tab?.study)return;
      if(tab===next&&selection.pin&&(!selection.vertices||selection.complete)&&results.childElementCount&&!results.hasAttribute("aria-busy"))
        return records.map(hit=>hit.id);
    },
    show(next,pinView){
      if(tab===next&&draw)return;
      tab=next;
      clearSketch();
      Object.assign(selection,{pin:null,label:"",radius:500,preset:null,aerial:false},tab.near);
      syncImagery();
      results.replaceChildren();
      setTools(false);
      if(selection.pin&&Number.isFinite(pinView?.level))pinView=fitPinView(pinView);
      if(!c.geo&&!c.mapFailed)return;
      if(!draw)start(pinView);
      else draw(pinView?.level,false,true,pinView?.center);
    },
    select(place) {
      if(place.site)return chooseSite(place.site);
      if(!place.pin)return;
      const {x,y}=place.pin;
      placeAt({id:place.id,place:{name:place.label,geometry:{bounds:[x,y]},area:place.area,links:place.area?.role_links}});
    },
    stop(code){return directory?.selectStop(code);}
  };
}
