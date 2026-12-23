import {$,esc,button,ic,keyOf} from "./catalog.js";
import {explorationLayers,storyPlaces,financePlaces,datedStage,stageDate} from "./map.js";
import {external,dataFormat} from "./sources.js";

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
const suggested={
  changes:[15,203,14,22],district:[14,203,240870,17,18,330],environment:[251076,239769,53,142,227582,166,227366],
  access:[20,60,245863,245865,96,253176,253177],money:[22,330,17]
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
export function nearby(c,choice,dismiss,openInfo,go) {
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
  let features=[],groups=[],records=[],questions=[],focus="";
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
    const close=openInfo({opener:search,title:"מה לחפש במפה?",label:"בסביבה שלי",icon:"layers",body,
      onClose:()=>{settings.append(...tools.children);}});
    if(!close)return;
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
  const stories=$("#near-stories");
  let events,study,areas,pageRows,redrawFocus,layerObserver;
  const town=()=>selection.relation==="area"&&selection.pin?.area?.id===c.city;
  function chooseArea(id){
    const area=areas.get(id);
    if(!area)return;
    const [w,s,e,n]=area.geometry.bounds;
    clearSketch();
    selection.pin={area,x:(w+e)/2,y:(s+n)/2};
    selection.relation="area";
    selection.radius=Math.max(100,(e-w)/2,(n-s)/2);
    selection.label=area.name_he;
    refreshStudy("#area-region");
  }
  function refreshStudy(focusTo){
    resetResults();redrawFocus=focusTo;
    draw();
  }
  if(stories)stories.onclick=()=>{
    if(!draw||!c.geo)return;
    if(tab.study){
      tab.study=null;
      if(town())return clear.click();
      return refreshStudy();
    }
    tab.study={view:"changes"};
    if(!selection.pin)return chooseArea(c.city);
    refreshStudy("#area-view");
  };
  function explore(measure){
    const state=tab.study;
    if(!state||selection.vertices&&!selection.complete)return;
    events??=mappedEvents(c);
    study=areaStudy(c,events,{...state,area:selection.pin.area},measure,town());
    const perPage=studyColors.length;
    const page=state.page=Math.min(state.page||0,Math.max(0,Math.ceil(study.rows.length/perPage)-1));
    study.start=page*perPage;
    pageRows=study.rows.slice(study.start,study.start+perPage);
    const shapes=new Map();
    pageRows.forEach((group,i)=>{
      if(state.only&&group.key!==state.only)return;
      for(const p of group.places){
        const {wkts,type}=p.geometry,signature=JSON.stringify(wkts);
        if(!shapes.has(signature)){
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
    return {shapes:[...shapes.values()],box};
  }
  const sourceLink=(url,name)=>external(url,[name,dataFormat(url)].filter(Boolean).join(" · "));
  function studyRow(group,i){
    const {row,places,bus,layer}=group,p=places[0],fund=row?.fund;
    const data=group.events,number=data?.length;
    const note=places.length?distance(p.hit):"ללא אתר מסוים במפה";
    const title=row?.title||p.name;
    const sub=fund?[fund.amount,fund.status,note].filter(Boolean).join(" · "):
      data?[number===1?"שלב אחד":number+" שלבים",stageDate(data[0].event),note].join(" · "):
      [study.options.get(layer),note].join(" · ");
    const only=tab.study.only===group.key;
    let contents="";
    if(data){
      contents=data.map(({event,moment,places})=>`<button type="button" class="choice" data-study-stage="${moment}"
        data-id="${esc(row.id)}">${ic(event.record?"doc":"calendar")}<span>${esc(event.heading)}
        <small>${esc([stageDate(event),places.map(x=>x.name).join(" · ")].join(" · "))}</small></span>${ic("arrow")}</button>`).join("");
      contents+=choice(row,"כל ציר הזמן והמקורות","path");
    }else if(fund){
      contents=`<p>${esc(fund.summary)}</p>`;
      if(fund.transfer)contents+=`<p>${esc(fund.transfer.map(([name])=>name).join(" ← "))}</p>`;
      for(const place of places)contents+=choice(c.items.get(place.question),place.name+" · "+distance(place.hit),"pin");
      contents+=`<p>${esc(fund.gap)}</p>`+choice(row,"מה אושר, מה דווח ומה חסר במקורות","wallet");
    }else{
      const note=[p.note_he,layer==="health_sites"?"נקודות ממאגר מוסדות בריאות לפי מועד הפרסום. יש לאמת את הכתובת והשירות מול המוסד.":"",p.clipped?"הסימון מציג רק חלק מהתוואי או השטח.":"",p.date].filter(Boolean);
      contents=`${note.length?"<p>"+esc(note.join(" · "))+"</p>":""}
        <div class="row">${sourceLink(p.url,p.source||"מקור המיקום")}
        ${p.geometry.type==="point"?action("area-pin","בדיקה סביב המקום",i):""}</div>`;
      if(group.question)contents+=choice(group.question,"לשאלה ולמקורות הכתובת","pin");
      contents+=featureRows({feature:p.id}).map(q=>choice(q)).join("");
    }
    return `<details class="near-item" data-study-row="${i}"${only?" open":""}>
      <summary>${group.color?`<span class="swatch" style="color:${group.color}"></span>`:ic("doc")}
        <span>${esc(title)}<small>${esc(sub)}</small></span></summary>
        ${places.length?`<div class="row">${action("isolate",only?"כל הסימונים בעמוד":"רק המקום הזה במפה",i)}</div>`:""}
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
    results.innerHTML=`<div class="study-controls">
      ${control("view","מה לבדוק?",Object.entries(visits).map(([id,[label]])=>[id,label]),view)}
      <select id="area-region" data-area="region" aria-label="בחירת שכונה או תחום תכנית">
        ${area?"":option("",selection.label||modes[selection.relation||"within"],"")}
        ${option(c.city,"כל היישוב",area?.id)}
        ${section("neighborhoods","שכונות ואזורים") }${section("plans","תחומי תכניות")}</select>
      ${control("filter","סוג התוצאה",all(view==="changes"?"כל השלבים":view==="money"?"כל המקרים וההחלטות":"כל סוגי המקומות",options),filter)}
      ${extra}
    </div>
    ${warn?`<p class="check">${esc(warn)}</p>`:""}
    <h2 role="status">${summary}</h2>
    <p class="note">${esc(visits[view][1])} ${area?sourceLink(area.url,"מקור הגבול"):esc(modes[selection.relation||"within"])}</p>
    <details class="area-info study-layers"><summary>שכבות ובדיקות ב־GovMap</summary><div class="row"></div></details>
    ${span}
    <div class="near-list">${rows.length?pageRows.map(studyRow).join(""):"<p>לא נמצאה התאמה במקורות שמופו. אפשר לבחור אזור אחר או לשנות את הסינון.</p>"}</div>`;
    pageRows.forEach(({bus},i)=>{
      if(bus)results.querySelector(`[data-study-row="${i}"]`).append(M.stopDetails(bus));
    });
    const checksBox=results.querySelector(".study-layers");
    const buttons=checksBox.querySelector(".row");
    const sync=()=>{
      const selected=buttons.contains(document.activeElement)&&document.activeElement.dataset.layer;
      buttons.replaceChildren();
      for(const id of suggested[view]){
        const b=settings.querySelector(`[data-national="${id}"]`);
        if(!b)continue;
        if(b.matches("a")){
          const link=b.cloneNode(true);
          link.removeAttribute("data-national");
          if(!selection.vertices)link.href=M.pointURL(selection.pin,[id],9);
          link.hidden=false;
          buttons.append(link);
          continue;
        }
        if(b.disabled||["unavailable","unconfirmed"].includes(b.dataset.status)){
          if(!selection.vertices)buttons.insertAdjacentHTML("beforeend",external(M.pointURL(selection.pin,[id],9),b.firstChild.textContent+" · GovMap"));
          if(b.getAttribute("aria-pressed")!=="true")continue;
        }
        const copy=b.cloneNode(true);
        copy.removeAttribute("data-national");copy.dataset.layer=id;copy.className="tiny";copy.hidden=false;
        copy.onclick=()=>{
          if(compact.matches)stack.scrollTop=0;
          b.click();
        };
        buttons.append(copy);
        if(selected===copy.dataset.layer)copy.focus({preventScroll:true});
      }
    };
    if(!selection.vertices&&!area&&selection.relation!=="boundary"){
      const kinds={environment:["drainage","nature","canopy"],access:["transport","health"],district:["planning","tender"]};
      for(const kind of kinds[view]||[])checksBox.append(M.pointCheck(selection.pin,{
        kind,signal:checks?.signal,radius:selection.radius,drawCanopy:draw.canopy,services:["96","200555","100"]}));
    }
    layerObserver?.disconnect();
    layerObserver=new MutationObserver(()=>{if(checksBox.open)sync();});
    layerObserver.observe(settings,{attributes:true,attributeFilter:["aria-pressed","data-status"],subtree:true});
    checksBox.ontoggle=()=>{if(checksBox.open)sync();};
    if(redrawFocus)(results.querySelector(redrawFocus)||results.querySelector(".study-pages button:enabled"))?.focus({preventScroll:true});
    redrawFocus=null;
    (compact.matches?stack:results).scrollTop=tab.scroll||0;
  }
  results.onchange=e=>{
    if(!tab?.study||!e.target.matches("[data-area]"))return;
    const name=e.target.dataset.area,value=e.target.value;
    if(name==="region")return chooseArea(value);
    if(name==="view")tab.study={view:value};
    else tab.study[name]=value;
    refreshStudy("#area-"+name);
  };

  function layout() {
    const picked=!!selection.pin;
    const drawing=selection.vertices&&!selection.complete;
    home.dataset.relation=selection.relation||"within";
    clear.hidden=!picked&&!drawing;
    finish.hidden=!drawing;undo.hidden=!drawing||!selection.vertices.length;
    finish.disabled=!!drawing&&selection.vertices.length<(selection.relation==="route"?2:3);
    radius.closest(".radius").hidden=!!selection.vertices||["contains","boundary","area"].includes(selection.relation);
    if(stories){
      stories.hidden=!!drawing||!go||!c.geo;
      stories.setAttribute("aria-expanded",String(!!tab.study));
      stories.textContent=tab.study?"חזרה למפה":"מה משתנה כאן?";
    }
    results.hidden=!picked||!settings.hidden;
    home.classList.toggle("split",picked||!settings.hidden);
    home.classList.toggle("picked",picked);
    hint.textContent=picked?selection.label||"לחצו במקום אחר להזזת הסיכה":"בחרו נקודה במפה כדי לגלות מה יש סביבה";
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
    dismiss();
    if(tab.study){tab.study.page=0;delete tab.study.only;}
    layerObserver?.disconnect();
    tab.group="";
    tab.scroll=stack.scrollTop=0;
    setTools(false);
    results.replaceChildren();
    results.scrollTop=0;
    if(!home.hidden)window.scrollTo(0,0);
  }
  function placeAt({place}) {
    clearSketch();
    const [x,y]=place.geometry.bounds;
    const area=place.area;
    selection.pin=area?{x,y,area,links:place.links||[]}:
      {x,y,symbol:place.symbol,comparisons:M.comparisonLinks(c.geo.local_map,place)};
    selection.label=place.name;
    const [a,b,d,e]=area?.geometry.bounds||[];
    const span=area?Math.max(x-a,y-b,d-x,e-y):0;
    selection.radius=selection.preset??(area?presets.find(r=>r>=span)||2000:500);
    resetResults();
    draw?.();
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
  function loading(){
    tab.near={...selection};
    layout();
    renderRadius();
    results.setAttribute("aria-busy","true");
    status.textContent="המפה מתעדכנת…";
    retry.hidden=true;
  }
  function failed(){
    status.textContent="לא ניתן להציג את המפה כרגע.";
    retry.hidden=false;
    results.removeAttribute("aria-busy");
  }
  function hover(item){
    focusedNode?.classList.remove("highlight");
    focusedNode=groupNodes.get(item);
    focusedNode?.classList.add("highlight");
  }
  function inspect(item){
    if(home.hidden||!groups.includes(item))return;
    const body=document.createElement("div");
    body.className="place-notes";
    body.innerHTML=groupItems(item);
    const close=openInfo({opener:frame,icon:"pin",label:"בסביבה שלי · "+item.entryLabel,
      title:item.sites.length>1?item.sites.length+" מקומות במפה":item.place.name,body,
      selection:item.sites.flatMap(site=>site.items.map(hit=>hit.id)),
      // Distances stay in this window. A search receives only public record IDs.
      nearby:{places:item.sites.length,rows:item.sites.flatMap(site=>site.items.map(hit=>({
        record:hit.id,name:hit.place.name,note:hit.place.limit,distance:distance(hit)})))}});
    if(item.view&&close) {
      body.insertAdjacentHTML("afterbegin",action("zoom","התקרבות למקומות האלה"));
      body.querySelector("button").onclick=()=>{close();draw.zoomGroup(item);};
    }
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
    status.textContent=mapName+(markers.some(m=>m.number)?" · המספרים מציינים החלטות לפי מקום":"");
    retry.hidden=true;
    renderRadius();
    if(!zoomOnly)updateChecks();
    if(!selection.pin)return;
    if(selection.vertices&&!selection.complete){
      results.textContent="בחרו נקודות נוספות במפה ולחצו על סיום.";
      return;
    }
    groups=markers;focus=focused;
    if(tab.study&&study){
      if(!zoomOnly)showStudy();
      return;
    }
    if(!zoomOnly) {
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
    if(!zoomOnly||tab.group==="records")showResults();
  }

  function groupItems(item){
    return item.sites.flatMap(site=>site.items).map(hit=>{
      const row=c.items.get("record:"+hit.id);
      const p=hit.place;
      return `<div class="site">${choice(row,p.name+" · "+distance(hit),"doc")}
        ${p.limit?`<p>${esc(p.limit)}</p>`:""}${external(p.source_url,p.provider||"מקור המיקום")}</div>`;
    }).join("");
  }
  function groupCard(item,i){
    const label=item.sites.length>1?item.entryLabel+" ב־"+item.sites.length+" מקומות":item.label;
    return `<details class="near-item" data-marker="${i}"><summary>
      ${item.number?`<b class="number" aria-label="${esc(item.entryLabel)}">${item.number}</b>`:ic("pin")}<span>${esc(label)}
      <small>${esc(item.sites.length>1?item.place.name:item.title)}</small></span>${ic("arrow")}</summary>
      ${item.view?action("zoom","התקרבות למקומות האלה",i):""}${groupItems(item)}</details>`;
  }
  function placeCard(hit,i){
    const source=hit.bus?.stop||hit.source;
    const f=c.geo.features[hit.feature],canPick=hit.bus||f?.geometry?.type==="point"||c.geo.area_pins?.[hit.feature];
    return `<details class="near-item" data-feature="${i}"><summary>${ic("pin")}
      <span>${esc(hit.title)}<small>${distance(hit)}${hit.bus?" · תחנת אוטובוס":""}</small></span>${ic("arrow")}</summary>
      ${hit.limit?`<p>${esc(hit.limit)}</p>`:""}
      <div class="row">${canPick?action("place","העברת הסיכה לכאן",i):""}
      ${f?.geometry?.type==="polygon"?action("boundary","מה גובל בשטח?",i):""}
      ${external(source?.url,source?.title||"מקור המיקום")}</div>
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
      body=(focus?action("overview",ic("back")+"לכל העיגול"):"")+groups.map(groupCard).join("");
      const rest=records.filter(hit=>!shown.has(hit.id));
      if(rest.length)body+="<h3>עוד בעיגול</h3>"+rest.map(hit=>choice(c.items.get("record:"+hit.id),
        hit.place.name+" · "+distance(hit),"doc")).join("");
    }else if(tab.group==="places")body=features.map(placeCard).join("");
    else if(tab.group==="questions")body=questions.map(q=>choice(q.row,q.where)).join("");
    else body="<p>לא מצאנו תוצאות בטווח הזה. נסו להגדיל את הרדיוס או להזיז את הסיכה.</p>";
    if(extended)body=body.replace("עוד בעיגול","תוצאות נוספות").replace("לכל העיגול","לכל התוצאות");
    results.innerHTML=`<h2>${esc(selection.label||(extended?modes[selection.relation]:"מה יש בסביבה?"))}</h2>
      ${warning?`<p class="check">${esc(warning)}</p>`:""}
      ${area?`<details class="area-info"><summary>הסיכה היא נקודת דוגמה בשטח</summary>
        <p>${esc([area.role_he,area.limit_he].filter(Boolean).join(" "))}</p>
        ${(selection.pin.links||[]).map(l=>external(l.href,l.label||"מקור")).join(" ")}</details>`:""}
      <div class="result-types">${nav}${action("up","למפה ↑")}</div>
      ${extended?`<p class="note">${esc(modes[selection.relation])} · הקשר גאוגרפי בלבד. שאלות וצירי זמן עשויים לעסוק באזור רחב יותר.</p>`:
        available.length?`<p class="note">${tab.group==="questions"?"שאלות וצירי זמן שקשורים למקום או להחלטה בעיגול. חלקם עוסקים ביישוב כולו.":
        tab.group==="records"?(groups.some(g=>g.number)?"לחצו על מספר לפרטים. כל החלטה נספרת פעם אחת בכל מקום שקשור אליה.":"אלו החלטות על מקומות שנמצאים בעיגול."):"המרחק בקו אווירי. מוצגים רק מקומות שנמצאים במלואם בעיגול."}</p>`:""}
      <div class="near-list">${body}</div>`;
    groupNodes.clear();
    results.querySelectorAll("[data-marker]").forEach(node=>groupNodes.set(groups[node.dataset.marker],node));
    results.querySelectorAll("[data-feature]").forEach(node=>{
      const bus=features[node.dataset.feature].bus;
      if(bus)node.querySelector(".row").before(M.stopDetails(bus));
    });
    (compact.matches?stack:results).scrollTop=tab.scroll||0;
  }
  for(const container of [results,stack])container.addEventListener("scroll",()=>{
    if(!tab||results.hidden||home.hidden||container!==(compact.matches?stack:results))return;
    tab.scroll=container.scrollTop;
    home.classList.toggle("scrolled",compact.matches&&tab.scroll>88);
  });
  results.onclick=e=>{
    const stage=e.target.closest("[data-study-stage]");
    if(stage){
      const moment=Number(stage.dataset.studyStage),key="project:"+stage.dataset.id;
      if(c.items.has(key)&&c.stages.get(stage.dataset.id)?.[moment])go({key,layer:2,moment,big:true});
      return;
    }
    const el=e.target.closest("[data-near]");
    if(!el)return;
    const {near,id}=el.dataset;
    if(near==="up"){stack.scrollTop=0;return;}
    // The inline GovMap waits for a visible host before drawing. On phones
    // the paging controls and result rows can be below the entire map.
    if(compact.matches&&["earlier","later","isolate"].includes(near))stack.scrollTop=0;
    if(near==="earlier"||near==="later"){
      tab.study.page+=near==="later"?1:-1;
      delete tab.study.only;tab.scroll=0;
      redrawFocus='[data-near="'+near+'"]:enabled';
      draw();return;
    }
    if(near==="isolate"){
      const row=pageRows[id];
      tab.study.only=tab.study.only===row.key?null:row.key;
      tab.scroll=0;redrawFocus='[data-study-row="'+id+'"] summary';draw();return;
    }
    if(near==="area-pin"){
      tab.study=null;
      return placeAt({place:pageRows[id].places[0]});
    }
    if(near==="filter"){
      tab.group=id;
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
      if(hit.bus)return placeAt({place:hit.bus.stop});
      const area=f.geometry.type==="polygon"?f:null;
      placeAt({place:{name:hit.title,geometry:area?{bounds:c.geo.area_pins[f.id]}:f.geometry,area,links:area?.role_links}});
    }
  };
  function start(){
    if(!M||!home.openAreaMap||!c.geo){failed();return;}
    controller?.abort();
    controller=new AbortController();
    try {
      const settings=mapSettings();
      loading();
      draw=home.openAreaMap(frame,c.geo,selection,controller.signal,{
        ...settings,providerButton:provider,loading,ready,failed,hover,inspect,explore,
        onPick:resetResults,restarting:loading
      });
    }catch(error){console.error(error);failed();}
  }
  retry.onclick=()=>!c.geo?location.reload():draw?draw.retry():start();
  return {
    selection(next){
      if(tab===next&&tab?.study)return;
      if(tab===next&&selection.pin&&(!selection.vertices||selection.complete)&&results.childElementCount&&!results.hasAttribute("aria-busy"))
        return records.map(hit=>hit.id);
    },
    show(next){
      if(tab===next&&draw)return;
      tab=next;
      clearSketch();
      Object.assign(selection,{pin:null,label:"",radius:500,preset:null,aerial:false},tab.near);
      syncImagery();
      results.replaceChildren();
      setTools(false);
      if(!c.geo&&!c.mapFailed)return;
      if(!draw)start();
      else draw();
    },
    select(place) {
      if(!place.pin)return;
      const {x,y}=place.pin;
      placeAt({place:{name:place.label,geometry:{bounds:[x,y]},area:place.area,links:place.area?.role_links}});
    },
    stop(code){return directory?.selectStop(code);}
  };
}
