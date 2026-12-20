import {$,esc,button,ic,keyOf} from "./catalog.js";
import {external} from "./sources.js";

const distance=hit=>hit.inside?"בתוך השטח":"כ־"+Math.round(hit.distance)+" מ׳";
const presets=[100,125,250,500,1000,2000];
const action=(name,title,id="")=>`<button type="button" data-near="${name}" data-id="${esc(id)}">${title}</button>`;

// One persistent home frame. The standard Reader owns measurement, rendering,
// pin input, clustering, camera and switching between GovMap and the local map.
export function nearby(c,choice,dismiss,openInfo) {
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
  function layout() {
    const picked=!!selection.pin;
    clear.hidden=!picked;
    results.hidden=!picked||!settings.hidden;
    home.classList.toggle("split",picked||!settings.hidden);
    home.classList.toggle("picked",picked);
    hint.textContent=picked?selection.label||"לחצו במקום אחר להזזת הסיכה":"בחרו נקודה במפה כדי לגלות מה יש סביבה";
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
    tab.group="";
    tab.scroll=stack.scrollTop=0;
    setTools(false);
    results.replaceChildren();
    results.scrollTop=0;
    if(!home.hidden)window.scrollTo(0,0);
  }
  function placeAt({place}) {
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
      title:item.sites.length>1?item.sites.length+" מקומות במפה":item.place.name,body});
    if(item.view&&close) {
      body.insertAdjacentHTML("afterbegin",action("zoom","התקרבות למקומות האלה"));
      body.querySelector("button").onclick=()=>{close();draw.zoomGroup(item);};
    }
  }
  function mapSettings(){
    const atlas=c.geo.local_map;
    const national=M.nationalLayers.map(row=>({...row,checked:false}));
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
    if(!selection.pin)return;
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
    status.textContent=mapName+(markers.some(m=>m.number)?" · המספרים מציינים פריטים לפי מקום":"");
    retry.hidden=true;
    renderRadius();
    if(!zoomOnly)updateChecks();
    if(!selection.pin)return;
    groups=markers;focus=focused;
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
    const warning=coverage(),area=selection.pin.area;
    let body="";
    if(tab.group==="records"){
      const shown=new Set(groups.flatMap(m=>m.sites.flatMap(s=>s.items.map(d=>d.id))));
      body=(focus?action("overview",ic("back")+"לכל העיגול"):"")+groups.map(groupCard).join("");
      const rest=records.filter(hit=>!shown.has(hit.id));
      if(rest.length)body+="<h3>עוד בעיגול</h3>"+rest.map(hit=>choice(c.items.get("record:"+hit.id),
        hit.place.name+" · "+distance(hit),"doc")).join("");
    }else if(tab.group==="places")body=features.map(placeCard).join("");
    else if(tab.group==="questions")body=questions.map(q=>choice(q.row,q.where)).join("");
    else body="<p>לא מצאנו פריטים בטווח הזה. נסו להגדיל את הרדיוס או להזיז את הסיכה.</p>";
    results.innerHTML=`<h2>${esc(selection.label||"מה יש בסביבה?")}</h2>
      ${warning?`<p class="check">${esc(warning)}</p>`:""}
      ${area?`<details class="area-info"><summary>הסיכה היא נקודת דוגמה בשטח</summary>
        <p>${esc([area.role_he,area.limit_he].filter(Boolean).join(" "))}</p>
        ${(selection.pin.links||[]).map(l=>external(l.href,l.label||"מקור")).join(" ")}</details>`:""}
      <div class="result-types">${nav}${action("up","למפה ↑")}</div>
      ${available.length?`<p class="note">${tab.group==="questions"?"שאלות שקשורות למקום או להחלטה בעיגול. חלקן עוסקות ביישוב כולו.":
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
    const el=e.target.closest("[data-near]");
    if(!el)return;
    const {near,id}=el.dataset;
    if(near==="up"){stack.scrollTop=0;return;}
    if(near==="filter"){
      tab.group=id;
      tab.scroll=compact.matches?Math.min(stack.scrollTop,$("#near-figure").offsetHeight):0;
      showResults();
      results.querySelector('[aria-pressed="true"]').focus({preventScroll:true});
    }else if(near==="zoom")draw.zoomGroup(groups[id]);
    else if(near==="overview")draw.overview();
    else if(near==="place"){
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
        ...settings,providerButton:provider,loading,ready,failed,hover,inspect,
        onPick:resetResults,restarting:loading
      });
    }catch(error){console.error(error);failed();}
  }
  retry.onclick=()=>!c.geo?location.reload():draw?draw.retry():start();
  return {
    show(next){
      if(tab===next&&draw)return;
      tab=next;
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
