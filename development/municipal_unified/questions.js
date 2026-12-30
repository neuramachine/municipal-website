import {atPlace} from "./directory.js";
import {questionBriefs} from "./studies.js";
import {refresh} from "./account.js";
import {esc,button,ic,keyOf,panelFields} from "./catalog.js";
import {localSearch} from "/local-geography.js";
import {normalize,citySearch} from "/progress-timeline/menu-search.js?v=5";
import {readerQuestion} from "/progress-timeline/question-header.js";
import {cite,external,resultSource,sources} from "./sources.js";
import {decisionBrief} from "./context.js";

// Opt-in only on the managed local development page. Never store a mode,
// selection or prior question in a cross-tab browser preference.
const requested=new URLSearchParams(location.search).get("rag");
export const ragMode=location.origin==="http://127.0.0.1:31990"&&location.pathname==="/_account/reader/"&&
  ["selector","context"].includes(requested)?requested:"";
const fixedScope=s=>s&&(s.references||s.contact||s.directoryUrl||s.investigation||s.pages);
function preference(s,fields){
  if(s.doc)return {records:[],doc:s.doc,page:s.page};
  if(s.entity)return s.entity;
  if(s.site||s.zone)return "place:"+(s.site||s.zone);
  if(s.card)return s.card;
  if(fields.record)return "decision:"+fields.record;
  return fields.context;
}

// Reuse only cited public references, never generated prose or a previous query.
export function answerSelection(ask,c){
  const current=ask.selection;
  if(ask.state!=="answered"||current?.doc||current?.pages||current?.mapPanel||current?.entries!==undefined)return current;
  if(ask.data.catalog){
    // A named municipal answer can replace the soft preference. Do not
    // carry an unrelated project into a follow-up on that answer.
    if(current&&(!ask.prefer||ask.data.catalog.some(item=>item.relation!=="municipal")))return current;
    const keys=[...new Set(ask.data.catalog.map(item=>item.key))];
    const row=keys.length===1&&c.items.get(keys[0]);
    if(row?.kind==="project")return {records:row.records||[],entity:"issue:"+row.id,label:row.title,kind:"הנושא הזה"};
    if(row)return {records:row.kind==="record"?[row.id]:row.records||[],card:row.kind==="record"?undefined:keys[0],
      label:row.title,kind:"התשובה הזו"};
    const pages=new Map();
    for(const item of ask.data.catalog){
      if(!item.links.length)return;
      for(const link of item.links)pages.set(link.ident+":"+link.page,[link.ident,link.page]);
    }
    if(pages.size)return {records:[],pages:[...pages.values()],label:"המקורות שצוטטו",kind:"מקורות התשובה"};
    return;
  }
  const topic=ask.data.observation?.topic;
  if(topic&&c.geo?.observation_topics?.includes(topic)&&!current)
    return {records:[],topic,label:c.maps.get(topic)?.title,kind:"הבדיקה הזו"};
  // A primary document in a comparison cannot speak for the saved sample.
  if(ask.data.extracts?.length)return current;
  const rows=(ask.data.statements||[]).map(s=>ask.data.results[s.reference-1]).filter(Boolean);
  if(!rows.length)return current;
  const records=[...new Set(rows.map(row=>row.record))];
  if(current){
    const focus=records.length===1&&records[0];
    return focus&&current.records.includes(focus)&&current.records.length>1?
      {...current,focus,label:[c.event(focus)?.heading,c.event(focus)?.display_date].filter(Boolean).join(" · ")}:current;
  }
  if(records.every(id=>c.records.has(id)))
    return {records,label:rows.length===1?c.event(records[0])?.heading:"ההחלטות בתשובה",kind:"התשובה הזו"};
  const first=rows[0],scope={records:[],label:"המקורות שצוטטו בתשובה",kind:"מקורות התשובה"};
  // Bind a follow-up to every cited page. Never infer a range between
  // citations or send text from the previous answer as evidence.
  const pages=new Map();
  for(const row of rows){
    const source=resultSource(row);
    // An empty local selection asks the reader to narrow the search.
    // A contact is only scoped to its own entry, never its entire directory.
    if(!source?.doc||row.source_only||row.contact&&(rows.length>1||row.sources?.length))return scope;
    for(const ref of [row,...(row.sources||[])]){
      const link=resultSource(ref),number=link?.page||ref.page||1;
      if(link?.doc!==source.doc||!Number.isInteger(number)||number<1||number>100000||
          ref.page!==undefined&&ref.page!==number)return scope;
      pages.set(source.doc+":"+number,[source.doc,number]);
    }
  }
  if(pages.size===1&&!rows.some(r=>r.sources?.length)){
    const [doc,page]=pages.values().next().value;
    return {records:[],doc,page,contact:first.contact,label:first.title,kind:"מקור התשובה"};
  }
  return {...scope,records:records.filter(id=>c.records.has(id)),pages:[...pages.values()]};
}
function includesRow(selection,row){
  return !selection||selection.records.some(id=>row.id===id||row.records?.includes(id));
}
function inScope(selection,row){
  if(!selection)return true;
  if(selection.doc&&row.page_evidence)return !selection.contact&&row.ident===selection.doc&&
    row.page===selection.page&&!row.sources;
  if(selection.parent&&row.record===selection.parent&&row.ident===selection.doc)return true;
  if(row.contact&&(selection.directory||selection.directoryUrl))return true;
  if(!row.record&&selection.links?.some(([doc,p])=>doc===row.ident&&p===row.page))
    return !row.sources||row.sources.every(s=>selection.links.some(([d,p])=>d===row.ident&&p===s.page));
  if(selection.pages)return (!row.record||selection.records.includes(row.record))&&selection.pages.some(
    ([doc,page])=>row.ident===doc&&row.page===page)&&(!row.sources||row.sources.every(s=>
      selection.pages.some(([doc,page])=>row.ident===doc&&s.page===page)));
  if(selection.doc&&(row.ident!==selection.doc||
    row.page!==selection.page&&!row.sources?.some(s=>s.page===selection.page)))return false;
  return selection.records.length?selection.records.includes(row.record):!!selection.doc;
}
function scopeFields(selection,c){
  if(!selection)return {record:"",scope:"city"};
  const {records,doc,page,focus,contact,pages,parent,links,directory,topic,card,references}=selection;
  if(selection.mapPanel)return {record:"",scope:"context",context:{records,map_panel:selection.mapPanel}};
  if(pages)return {record:"",scope:"context",context:{records,pages}};
  if(card){
    // A long reference list can repeat all pages of the selected records.
    // Represent those pages once only when every one is already present.
    // The full selection stays local for checking each returned citation.
    if(links?.length>96&&records.length){
      const rest=new Map(links.map(pair=>[JSON.stringify(pair),pair]));
      const pages=new Set();
      const complete=records.every(id=>{
        const event=c.event(id),doc=c.data.source_copies[event?.source?.sha];
        if(!doc||!event?.pages?.length)return false;
        for(const page of event.pages)pages.add(JSON.stringify([doc,page]));
        return pages.size<=96;
      });
      if(complete&&[...pages].every(key=>rest.delete(key))&&rest.size+records.length<=96)
        return {record:"",scope:"context",context:{records,card,references,topic,record_pages:true,
          links:rest.size?[...rest.values()]:undefined}};
    }
    return {record:"",scope:"context",context:{records,card,references,links,topic}};
  }
  // Larger circles can exceed the request size with full IDs. Keep every
  // record for citation checks and send only verified catalogue positions.
  if(directory==="map"&&records.length>96&&records.length<=512&&!links&&!doc){
    const indices=records.map(id=>c.mapRecordIndex.get(id));
    if(indices.every(Number.isInteger))return {record:"",scope:"context",context:{map_indices:indices}};
  }
  if(records.length===1&&!doc&&!links&&!directory&&!selection.directoryUrl)return {record:records[0],scope:"decision"};
  return {record:"",scope:"context",context:{records,doc,page,focus,contact,parent,links,directory,topic}};
}

const queryLimit=250;
const chatIcon=`<svg viewBox="0 0 38 38" aria-hidden="true">
     <path fill="#dcd7ff" d="M26 12c5 0 9 4 9 10 0 3-1 5-3 7l1 6-7-3h-4c-4 0-8-3-9-7Z"/>
     <path fill="#6551bb" d="M13 6h5c7 0 12 5 12 11 0 7-5 12-12 12h-5l-8 4 1.5-7.4C4 24 2 21 2 17.3 2 11 6.5 6 13 6Z"/>
     <path fill="#9775e0" stroke="white" stroke-width="1.8" d="M29-.3C30.1 5 30.8 6 36.4 7.2 31 8.7 30.3 9 29 15c-1.5-5.4-2-6.2-7.5-7.8C27 6 27.5 5 29-.3Z"/>
     <g fill="white"><circle cx="10" cy="17.7" r="1.55"/><circle cx="16" cy="17.7" r="1.55"/><circle cx="22" cy="17.7" r="1.55"/></g>
    </svg>`;
const sendIcon='<svg viewBox="0 0 24 24" aria-hidden="true" fill="none" stroke="currentColor" stroke-width="2.2" stroke-linecap="round" stroke-linejoin="round"><path d="M12 20V4M4.8 11.4 12 4l7.2 7.4"/></svg>';

export function controls(t,selection,modal,start) {
  const field=modal?(t.doc?"sourceDraft":"infoDraft"):"draft";
  const wide=selection&&!start&&!modal&&t.wide;
  return `<form class="search" role="search" autocomplete="off" data-field="${field}"
    ${selection?`data-decision="${esc(selection.label)}"`:""}>
    <div class="search-field"${wide?' data-search-scope="wide"':""}>${start?`<button type="button" data-starters aria-label="דוגמאות לשאלות" title="דוגמאות לשאלות" aria-expanded="false" aria-controls="${field}-suggestions">${chatIcon}</button>`:chatIcon}
      ${start?'<button class="tiny soft" type="button" data-clear-area hidden><span></span> ×</button>':""}
      <button type="button" class="tiny soft" data-scope-note ${wide?"":"hidden"} aria-label="חזרה לחיפוש בבחירה הנוכחית">כל היישוב ×</button>
      ${start?'<span class="home-query">':""}
      <textarea dir="auto" rows="1" aria-label="שאלה או חיפוש" aria-controls="${field}-suggestions" ${start?'aria-describedby="query-hint"':""}
        enterkeyhint="send" placeholder="מה תרצו לדעת?">${esc(t[field]||"")}</textarea>
      ${start?'<small id="query-hint">שאלו שאלה, הקלידו כתובת או בחרו מקום במפה</small></span>':""}
      <button type="submit" class="solid" aria-label="חיפוש ושליחת שאלה" title="שליחת שאלה">${sendIcon}</button>
    </div>
    <span class="sr-only" role="status" aria-atomic="true"></span>
    <section id="${field}-suggestions" class="suggestions" aria-label="הצעות לחיפוש" hidden></section></form>`;
}

export function connectQuestions({c,choice,visit,openDoc,managedReader,guide,findZone,reviewed,context,scopeOwner,current,home,local,selectPlace,source,command,openDirectory,submit,update}) {
  // Both home pages use the same place and question suggestions. Keep the
  // standalone catalogue search unchanged inside an open document or answer.
  const residentSearch=()=>managedReader||home();
  let open, selected, timer, lookup, exactPlace, pending;
  function highlight(button){
    selected?.classList.remove("focused");
    selected=button;
    if(!open)return;
    const status=open.closest("form").querySelector("[role=status]");
    status.textContent=button?.innerText||"";
    if(button){
      button.classList.add("focused");
      button.scrollIntoView({block:"nearest"});
    }
  }
  function syncScope(form){
    const badge=form?.querySelector("[data-scope-note]");
    if(!badge)return;
    badge.hidden=!scopeOwner().wide||!context();
    syncSearchField(form);
  }
  function syncSearchField(form){
    const field=form.querySelector(".search-field");
    if(form.querySelector("[data-scope-note]:not([hidden])"))field.dataset.searchScope="wide";
    else if(form.querySelector("[data-clear-area]:not([hidden])"))field.dataset.searchScope="place";
    else delete field.dataset.searchScope;
  }
  function syncPlace(){
    const chip=document.querySelector("#top [data-clear-area]");
    if(!chip)return;
    const {near,wide,ask}=current(),selected=near?.pin&&!wide;
    chip.form.querySelector("[data-scope-note]").hidden=!wide||!near?.pin;
    chip.hidden=!selected;
    syncSearchField(chip.form);
    const label=(ask?.onMap&&ask.selection.label)||current().mapView?.study?.scope?.label||near?.label||"האזור שנבחר";
    chip.querySelector("span").textContent=label;
    chip.title=label;
    chip.setAttribute("aria-label","הסרת "+label+" וחזרה לחיפוש בכל היישוב");
    chip.form.querySelector("textarea").placeholder=selected?"מה תרצו לדעת כאן?":"מה תרצו לדעת?";
  }
  function dismiss() {
    clearTimeout(timer);
    lookup?.abort();exactPlace=null;
    pending=null;
    highlight(null);
    if(open) {
      open.closest("form")?.querySelector("[data-starters]")?.setAttribute("aria-expanded","false");
      open.hidden=true;
      delete open.dataset.limit;
      open.replaceChildren();
      open=null;
    }
  }
  const here=()=>scopeOwner().wide===true?undefined:context();
  const restrictKey=s=>JSON.stringify([s?.entity,s?.card,s?.doc,s?.page,s?.site,s?.zone,s?.focus,s?.records,s?.links]);
  const automatic=s=>ragMode==="context"&&s&&!fixedScope(s)&&scopeOwner().only!==restrictKey(s);
  // Keep explicit typed shortcuts. Search suggestions are actual results only.
  function typedAction(form,query) {
    const t=current();
    if(home()||t.browse==="saved")return;
    const text=normalize(query);
    if(!t.ask&&!t.big&&text===normalize("הראו לי במפה"))return "map";
    if(!t.key)return;
    if(t.layer!==2&&text===normalize("התמונה הרחבה"))return "wider";
    if(t.layer>1&&text===normalize("בקצרה"))return "summary";
    if(form.dataset.field!=="sourceDraft"&&text===normalize("פתחו את המקור")&&source()?.doc)return "source";
  }
  function matches(query) {
    if(!normalize(query))return [];
    // The catalogue remains available for navigation independently of the question context.
    return c.search(query).hits.map(h=>h.row).filter(row=>!row.detail?.awaiting_source_review);
  }
  // Surface a published service alongside related topics, including
  // when the same complete terms also occur in a longer place name.
  function serviceMatch(query,rows){
    if(readerQuestion(query))return;
    const words=normalize(query).split(" ");
    return rows.find(row=>{
      if(row.kind!=="service-question"||!row.terms)return false;
      const terms=normalize(row.terms).split(" ");
      return words.every(word=>terms.includes(word));
    });
  }
  // Navigation uses the visible catalogue labels, without guessing a resident's intent.
  function directory(query) {
    const text=normalize(query);
    if(here()||text.length<2)return [];
    return [...[...c.zones].map(([id,z])=>["zone",id,z.label]),
      ...[...c.categories].map(([id,label])=>["topic",id,label])]
      .filter(([, ,name])=>normalize(name).includes(text))
      .sort((a,b)=>a[2].length-b[2].length);
  }
  // Match the complete published aliases. Prefer an available polygon over
  // a duplicate representative point, never infer a boundary from a name.
  const names=label=>label.split(/\s+[–—-]\s+|[()]/).map(normalize).filter(Boolean).sort();
  function shortcutsFor(query){
    const result=new Map();
    for(const item of directory(query)){
      const [kind,id,label]=item,key=kind==="zone"?names(label).join("|"):kind+id;
      const prior=result.get(key);
      if(!prior||kind==="zone"&&!c.geo?.local_map.objects[prior[1]]&&c.geo?.local_map.objects[id])result.set(key,item);
    }
    return [...result.values()];
  }
  // Match a complete place label, including the optional definite article.
  // Only a unique published site may bypass the address chooser.
  const placeName=value=>normalize(value).replace(/(^| )ה(?=[א-ת]{3,}(?: |$))/gu,"$1");
  const matchesZone=(label,query)=>normalize(label)===normalize(query)||names(label).some(alias=>
    placeName(alias)===placeName(query)||placeName(alias).split(" ").at(-1)===placeName(query));
  function namedSites(query){
    if(!residentSearch()||here()||readerQuestion(query)||query.length<2)return [];
    const text=placeName(query);
    return [...local.sites().values()].filter(site=>!c.zones.has(site.id)&&placeName(site.name.split(" · ")[0])===text);
  }
  function inSelection(scope,row){
    if(scope?.site||scope?.zone)return atPlace(c,row,scope);
    return includesRow(scope,row);
  }
  // Alternate titles, like editorial answers, expire when their sources change.
  const published=questionBriefs.map(copy=>c.items.get("question:"+copy.id))
    .filter(row=>row&&!row.detail?.awaiting_source_review&&c.describe(row).card?.discovery);
  function directions(query,scope){
    if(!residentSearch()||!normalize(query)||scope?.investigation||scope?.pages||scope?.doc)return [];
    const text=normalize(query);
    const shortcut=!scope&&shortcutsFor(query).find(([kind,,label])=>kind==="zone"&&matchesZone(label,query));
    const sites=namedSites(query),site=sites.length===1&&sites[0].id;
    const zone=shortcut?.[1],selection=zone?{zone,records:[...c.zones.get(zone).records.keys()]}:site?{site}:scope;
    const leads=new Map();
    const relevant=row=>{
      const entry=guide?.entries?.get(row.id);
      if(selection?.zone&&entry?.locations.size)return entry.locations.has(selection.zone);
      return inSelection(selection,row);
    };
    function add(row){
      if(!row||row.kind!=="question"||row.detail?.awaiting_source_review||!relevant(row))return;
      leads.set(row.id,{row,q:guide?.entries?.get(row.id)?.q});
    }
    const topic=card=>card.subjects?.some(s=>normalize(s).startsWith(text));
    for(const row of published){
      const card=c.describe(row).card;
      if(card.aliases?.some(q=>normalize(q)===text)||normalize(row.title)===text)add(row);
    }
    if(zone)for(const {q,locations} of guide?.entries?.values()||[]){
      if(locations.has(zone))leads.set(q.id,{q});
    }
    for(const row of published){
      const card=c.describe(row).card;
      if(zone&&card.sourceFeatures?.some(f=>f.zone===zone))leads.set(row.id,{row});
      else if(zone||site||topic(card))add(row);
    }
    if(site||zone){
      if(site&&leads.size){
        const issues=new Set([...leads.values()].map(({row})=>c.describe(row).issue?.id).filter(Boolean));
        for(const row of c.questions)if(issues.has(c.describe(row).issue?.id))add(row);
      }
      if(site&&!leads.size)for(const id of local.sites().get(site).records){
        const row=c.items.get("record:"+id);
        if(row)leads.set(id,{row});
      }
      for(const row of c.questions){
        if(leads.size>=3)break;
        add(row);
      }
    }
    return [...leads.values()];
  }
  // Match a complete reviewed claim using the same city search as the
  // catalogue. Partial, competing and numerical mismatches remain suggestions.
  const claims=citySearch([...guide?.entries?.values()||[]].filter(e=>e.check?.claim)
    .map(entry=>({title:entry.check.claim,entry})));
  function claimMatches(query,scope){
    if(scope||!readerQuestion(query))return [];
    const words=normalize(query).split(" ");
    return claims(query).hits.filter(({row})=>{
      const title=normalize(row.title).split(" ");
      return new Set(words.filter(word=>word.length>=3&&title.includes(word))).size>=3;
    }).map(({row})=>row.entry);
  }
  function reviewedMatches(query,scope){
    if(!guide?.entries||normalize(query).length<2||scope?.doc||scope?.pages)return [];
    const words=normalize(query).split(/\s+/);
    const found=claimMatches(query,scope);
    return [...guide.entries.values()].filter(entry=>{
      const {q,p,keys,locations}=entry;
      if(found.includes(entry))return true;
      if(scope?.site&&!atPlace(c,c.items.get("question:"+q.id),scope))return false;
      if(scope&&!scope.site&&!locations.has(scope.zone)&&!scope.records.some(id=>keys.has("decision:"+id)))return false;
      const label=normalize(q.title+" "+p.label);
      return words.every(word=>label.includes(word));
    });
  }
  const numbered=value=>!readerQuestion(value)&&/^(?:[\p{L}״"'׳’.\-־–]+\s+){1,6}\d{1,4}[\p{L}]?$/u.test(value);
  function setPlace(input,place) {
    current()[input.form.dataset.field]=input.value="";
    input.blur();dismiss();
    selectPlace(place);
  }
  async function verifiedAddress(query,signal) {
    // Keep an explicit request pending through SDK retries. Dismissing
    // the suggestions, changing the text or choosing the local map cancels it.
    let viewer;
    const deadline=performance.now()+10000;
    while(!signal.aborted&&performance.now()<deadline&&!window.MunicipalMapFocus.activeLocalMap()){
      viewer=["near-map","map"].map(id=>document.getElementById(id)?.contentWindow)
        .find(w=>w?.municipalMapState?.provider==="govmap"&&w.municipalMapState.status==="rendered"&&w.govmap);
      if(viewer)break;
      if(!document.querySelector("#near-map[src],#map[src],#near-map[data-provider],#map[data-provider]"))throw Error();
      await new Promise(done=>setTimeout(done,350));
    }
    if(!viewer||signal.aborted)throw Error();
    const g=viewer.govmap;
    let timer;
    try{
      const result=await Promise.race([g.geocode({keyword:query+" "+c.name,type:g.geocodeType.AccuracyOnly},"map"),
        new Promise((_,fail)=>{timer=setTimeout(fail,10000);})]);
      const hit=result?.data??result;
      if(Array.isArray(hit))return hit.length===1?hit[0]:null;
      return hit;
    }finally{clearTimeout(timer);}
  }
  // Typing stays local. Only an explicit address lookup contacts GovMap.
  async function locations(input,query,box,online=false,streetOnly=false) {
    lookup?.abort();
    const request=lookup=new AbortController();
    const currentBox=()=>!request.signal.aborted&&box.isConnected&&!here()&&input.value.trim()===query;
    const inside=(x,y,rings)=>rings&&window.MunicipalMapFocus.insideRings(x,y,rings);
    const atlas=c.geo?.local_map;
    if(!atlas)return;
    const offer=(label,click)=>{
      if(!box.children.length)box.insertAdjacentHTML("beforeend",'<p class="note">מקומות במפה</p>');
      const el=document.createElement("button");
      el.type="button";el.className="place-hit";el.innerHTML=ic("pin")+esc(label);
      // Replacing the results detaches the button during this click. Do
      // not let the document's outside-click handler cancel its own lookup.
      el.onclick=event=>{event.stopPropagation();click();};box.append(el);
    };
    try{
      let message="";
      if(online) {
        highlight(null);
        box.textContent="מחכים לבדיקת הכתובת ב־GovMap…";
        try{
          const hit=await verifiedAddress(query,request.signal);
          if(!currentBox())return;
          const x=Number(hit?.X),y=Number(hit?.Y);
          if(Number(hit?.ResultCode)===1&&Number.isFinite(x)&&Number.isFinite(y)&&
              (inside(x,y,atlas.itm_bounds)||inside(x,y,atlas.national_bounds))){
            box.textContent="";
            const label=query+" · "+c.name;
            offer(label,()=>setPlace(input,{label,pin:{x,y}}));
            return;
          }
          message="לא אומת מספר הבית. אפשר לסמן נקודה במפה.";
        }catch(error){
          if(!currentBox())return;
          message=error?.status===401||error?.response?.status===401?
            "אין הרשאה לאימות מספר הבית ב־GovMap. אפשר לסמן נקודה במפה.":
            "בדיקת הכתובת לא זמינה כרגע. אפשר לסמן נקודה במפה.";
        }
      }
      const provider=document.querySelector("#near-provider");
      const offerLocal=online&&home()&&provider?.dataset.provider==="govmap";
      const found=await localSearch(query,c.city,c.geo,{includeStreets:streetOnly});
      if(!currentBox())return;
      if(streetOnly){
        found.suggestions=found.suggestions.filter(hit=>hit.type==="street");
        message=found.suggestions.length?"מספר הבית לא אומת.":"הרחוב לא נמצא במפה המקומית. אפשר לסמן נקודה במפה.";
      }
      box.textContent=message;
      const short=residentSearch()&&box.parentElement.dataset.limit==="3"&&!numbered(query);
      for(const match of found.suggestions.slice(0,short?1:3)){
        const label=match.label+(match.type==="street"?" · רחוב בלבד":match.type==="facility"?" · כתובת שפורסמה":"");
        const switchMap=offerLocal&&match.type==="street";
        offer(switchMap?label+" · במפה המקומית":label,()=>{
          if(!currentBox())return;
          if(switchMap&&provider.dataset.provider==="govmap")provider.dispatchEvent(new MouseEvent("click"));
          setPlace(input,{...match,label});
        });
      }
      if(message){
        if(offerLocal&&found.missingStreets&&!found.suggestions.some(hit=>hit.type==="street")){
          offer("מעבר למפה המקומית וחיפוש הרחוב בלבד",()=>{
            if(!currentBox())return;
            // Invoke the provider control without bubbling an outside click
            // that would dismiss this search before the street list arrives.
            if(provider.dataset.provider==="govmap")provider.dispatchEvent(new MouseEvent("click"));
            locations(input,query,box,false,true);
          });
        }
        box.insertAdjacentHTML("beforeend",external("https://www.govmap.gov.il/","חיפוש במפת GovMap"));
      }
      const exact=found.suggestions.filter(hit=>normalize(hit.label)===normalize(query));
      if(exact.length===1&&!numbered(query)){
        const hit=exact[0];
        exactPlace={query,...hit,label:hit.label+(hit.type==="street"?" · רחוב בלבד":"")};
      }
      if(!online&&!streetOnly&&numbered(query)&&!window.MunicipalMapFocus.activeLocalMap())
        offer("בדיקת כתובת ב־GovMap",()=>locations(input,query,box,true));
      noMatches(box.parentElement);
    }catch{
      if(!currentBox())return;
      if(online)box.textContent="בדיקת הכתובת לא הצליחה. אפשר לסמן נקודה במפה.";
    }
  }
  function noMatches(box){
    const note=box.querySelector(".no-suggestions");
    if(note)note.hidden=!!box.querySelector(".line,.place-hit,[data-do=find-zone],[data-do=find-site],[data-do=topic]");
  }
  // The submit button doubles as a starting point for people who don't yet
  // have a question. Examples are links to the same published catalogue.
  function prompt(input,message,examples=false){
    const form=input.form;
    input.focus();
    dismiss();
    open=form.querySelector(".suggestions");
    const rows=examples?published.filter(row=>inSelection(here(),row)).slice(0,3):[];
    if(examples&&!here()){
      const service=c.questions.filter(row=>row.kind==="service-question"&&!row.detail?.awaiting_source_review);
      if(service.length)rows.splice(1,Math.min(2,service.length),...service.slice(0,2));
      if(rows.length)message+=" פתיחת תשובה קיימת לא משתמשת במכסת החיפוש.";
      form.querySelector("[data-starters]")?.setAttribute("aria-expanded","true");
    }
    open.innerHTML=`<p role="status" class="note">${esc(message)}</p>`+
      rows.map(row=>`<div class="line">${choice(row,"","talk")}</div>`).join("");
    open.hidden=false;
  }
  function suggestions(input,limit) {
    const resident=residentSearch();
    limit??=resident?3:5;
    const form=input.form;
    if(!form)return;
    dismiss();
    const selection=context();
    if(selection)form.dataset.decision=selection.label;
    else delete form.dataset.decision;
    const query=input.value.trim();
    syncScope(form);
    input.removeAttribute("aria-invalid");
    if(!query)return;
    if(query.length>queryLimit){
      input.setAttribute("aria-invalid","true");
      return prompt(input,`השאלה כוללת ${query.length} תווים. קצרו אותה ל־${queryLimit} תווים כדי לשלוח אותה במלואה.`);
    }
    if(!normalize(query))return prompt(input,"כתבו שאלה, שם של מקום או מספר מסמך.");
    open=form.querySelector(".suggestions");
    open.dataset.limit=String(limit);
    const compact=resident&&limit===3,scope=here();
    // A place can change the whole shortlist. Keep the first tap target
    // stable until the local place index is ready or has failed.
    if(compact&&!scope&&!c.geo&&c.sourcesReady&&!c.mapFailed&&query.length>=2&&query.length<55&&!readerQuestion(query)){
      open.innerHTML='<p role="status" class="note" data-waiting-places>טוענים מקומות והצעות לחיפוש…</p>';
      open.hidden=false;
      return;
    }
    const sites=namedSites(query);
    const options=resident?shortcutsFor(query):directory(query);
    const shortcuts=options.slice(0,compact?Number(!sites.length):resident?options.length:2);
    const named=sites.length||shortcuts.some(([kind,,label])=>kind==="zone"&&matchesZone(label,query));
    const leads=directions(query,scope);
    const entries=reviewedMatches(query,scope);
    if(!compact||!named)for(const entry of entries)if(!leads.some(x=>x.q?.id===entry.q.id))leads.push(entry);
    const prefer=automatic(scope);
    const choices=matches(query).filter(row=>!resident||
      (prefer||inSelection(scope,row))&&!leads.some(x=>row===x.row||row.kind==="question"&&row.id===x.q?.id));
    const service=resident&&!scope&&serviceMatch(query,choices);
    if(resident){
      const weight=row=>row.audience==="resident"&&row.kind==="question"?0:row.kind==="record"?2:1;
      choices.sort((a,b)=>prefer?
        Number(normalize(b.title)===normalize(query))-Number(normalize(a.title)===normalize(query))||
        Number(inSelection(scope,b))-Number(inSelection(scope,a))||weight(a)-weight(b):weight(a)-weight(b));
      if(service){
        const index=choices.indexOf(service);
        if(index>0&&!choices.slice(0,index).some(row=>normalize(row.title)===normalize(query)))
          choices.unshift(...choices.splice(index,1));
      }
    }
    const reserve=compact&&!scope&&!named&&!shortcuts.length&&query.length>=2&&query.length<55&&!readerQuestion(query);
    const shownSites=sites.slice(0,compact?1:limit);
    const slots=compact?limit-shortcuts.length-shownSites.length-Number(reserve):limit;
    const reserveService=compact&&!!service&&choices[0]===service&&slots>1;
    const featured=leads.slice(0,slots-Number(reserveService));
    const rows=compact&&named&&leads.length?(reserveService?[service]:[]):choices.slice(0,Math.max(0,slots-featured.length));
    const moreAvailable=choices.length>rows.length||leads.length>featured.length||sites.length>shownSites.length||
      resident&&options.length>shortcuts.length;
    const category=row=>row.kind==="insight"?row.card?.who||row.entry.topic:
      row.kind==="record"?["החלטה",c.event(row.id)?.display_date].filter(Boolean).join(" · "):
      ({project:"סקירת נושא",official:"מי במועצה",finance:"כסף ומימון","map-question":"במפה","service-question":"שירות לתושב"})[row.kind]||"שאלה";
    const symbol=row=>({record:"doc",project:"path",insight:"bulb",official:"person",finance:"wallet","map-question":"pin"})[row.kind]||"talk";
    open.innerHTML=`${query.length>=queryLimit-20?`<p class="note" role="status">${query.length} מתוך ${queryLimit} תווים</p>`:""}
      ${resident&&selection?button("scope",ic("search")+esc(prefer?"עדיפות לבחירה · מעבר לכל היישוב":scope?"חיפוש בתוך "+selection.label+" · מעבר לכל היישוב":"חיפוש בכל היישוב · חזרה לבחירה"),"tiny outline"):""}
      ${ragMode==="context"&&scope&&!fixedScope(scope)&&!scope.entity?.startsWith("topic:")?
        button("restrict",esc(prefer?"חיפוש רק בבחירה":"חזרה לעדיפות לבחירה"),"tiny outline"):""}
      <div class="place-hits"></div>
      ${shownSites.map(site=>button("find-site",ic("pin")+esc(site.name),"tiny outline",`data-key="${esc(site.id)}"`)).join("")}
      ${shortcuts.map(([kind,id,name])=>button(resident&&kind==="zone"?"find-zone":kind,ic(kind==="zone"?"pin":"list")+
        esc(name),"tiny outline",`data-key="${esc(id)}"`)).join("")}
      <p class="note no-suggestions" role="status" hidden>לא נמצאו הצעות מתאימות. אפשר לשנות את הניסוח או לחפש במקורות.</p>
      ${compact&&(featured.length||rows.length)?'<p class="note">הצעות מהמאגר לפי המילים שהקלדתם</p>':""}
      ${featured.map(({q,row})=>`<div class="line">${q?guide.pick(q,ic("talk")+esc(q.title)):choice(row,"","talk")}</div>`).join("")}
      ${choices.length&&!compact?`<div class="counter" aria-live="polite" aria-busy="${!c.geo&&!c.mapFailed}">${choices.length} תוצאות במאגר${!c.geo&&!c.mapFailed?" · טוענים גם את המפה…":""}</div>`:""}
      ${rows.map(row=>`<div class="line">${choice(row,prefer&&!inSelection(scope,row)?"בכל היישוב · "+category(row):category(row),symbol(row))}</div>`).join("")}
      ${moreAvailable?button("more-hits",resident?"עוד תוצאות":`עוד תוצאות · ${rows.length} מתוך ${choices.length}`,"tiny outline"):""}
      ${home()&&!selection&&readerQuestion(query)?button("choose-map",ic("pin")+"בחירת מקום במפה","tiny outline"):""}
      ${resident||choices.length||shortcuts.length||numbered(query)||typedAction(form,query)?button("submit",ic("search")+(resident?"שליחת השאלה לחיפוש במקורות":"חיפוש במקורות"),"tiny","data-submit"):""}`;
    open.hidden=false;
    open.scrollTop=0;
    noMatches(open);
    for(const site of open.querySelectorAll("[data-do=find-site]"))site.onclick=e=>{
      e.stopPropagation();
      setPlace(input,{site:site.dataset.key});
    };
    const map=open.querySelector("[data-do=choose-map]");
    if(map)map.onclick=e=>{
      e.stopPropagation();input.blur();dismiss();document.querySelector("#near-map").focus();
    };
    const more=open.querySelector("[data-do=more-hits]");
    if(more)more.onclick=e=>{
      e.stopPropagation();
      const y=open.scrollTop;
      const last=open.querySelectorAll(".line").length;
      suggestions(input,limit+20);
      open.scrollTop=y;
      if(!e.detail)(open.querySelectorAll(".line button")[last]||open.querySelector("[data-submit]"))?.focus();
    };
    const restrict=open.querySelector("[data-do=restrict]");
    if(restrict)restrict.onclick=e=>{
      e.stopPropagation();
      scopeOwner().only=prefer?restrictKey(scope):undefined;
      input.focus();suggestions(input);
    };
    const toggle=open.querySelector("[data-do=scope]");
    if(toggle)toggle.onclick=e=>{
      e.stopPropagation();
      scopeOwner().wide=!!scope;
      syncPlace();
      input.focus();suggestions(input);
    };
    if(!here()&&!sites.length&&!(compact&&named)&&query.length>=2&&query.length<55&&!readerQuestion(query)){
      const box=open.querySelector(".place-hits");
      timer=setTimeout(()=>locations(input,query,box),190);
    }
  }
  function send(form,askOnly=false) {
    const input=form.querySelector("textarea"), query=input.value.trim();
    if(input.disabled)return;
    if(here()?.unavailable)return prompt(input,"כדי לשאול על המסמך, יש לוודא שהמקור נטען ולבחור עמוד זמין.");
    if(!query)return prompt(input,here()?"כתבו שאלה על הבחירה שלכם, למשל מה הוחלט ומתי.":"כתבו שאלה במילים שלכם או בחרו שאלה מהמאגר. אל תכללו פרטים אישיים.",true);
    if(query.length>queryLimit||!normalize(query))return suggestions(input);
    // Only selecting a suggestion should open a saved answer to a question.
    const resident=residentSearch();
    if(resident&&readerQuestion(query))askOnly=true;
    if(!askOnly&&home()&&/^\d+$/.test(query)&&local.stop(query)){input.value=current().draft="";dismiss();return;}
    if(residentSearch()&&!askOnly&&!here()&&!readerQuestion(query)&&!c.geo&&c.sourcesReady&&!c.mapFailed){
      const owner=current();
      prompt(input,"בודקים אם זה מקום במפה… אפשר לבטל באמצעות Esc.");
      const token=pending={};
      return c.sourcesReady.then(()=>{
        if(pending!==token||!input.isConnected||current()!==owner||input.value.trim()!==query)return;
        if(c.geo)send(form);
        else suggestions(input);
      });
    }
    if(residentSearch()&&!askOnly&&!here()){
      const zones=shortcutsFor(query).filter(([kind,,label])=>kind==="zone"&&matchesZone(label,query));
      const sites=namedSites(query);
      if(sites.length===1&&!zones.length)return setPlace(input,{site:sites[0].id});
      if(sites.length)return suggestions(input);
      if(zones.length===1){
        const full=names(zones[0][2]).some(name=>placeName(name)===placeName(query));
        if(!full&&serviceMatch(query,matches(query))){
          suggestions(input);
          open.insertAdjacentHTML("afterbegin",'<p class="note" role="status">נמצאו גם מקום וגם שירות. בחרו מה רציתם למצוא.</p>');
          return;
        }
        current()[form.dataset.field]=input.value="";
        input.blur();dismiss();
        return findZone(zones[0][1]);
      }
    }
    if(!askOnly&&!here()&&numbered(query)&&!matches(query).some(r=>normalize(r.title)===normalize(query))){
      // A number may be a year, file number or house number. Let the
      // resident choose instead of interpreting it as a failed address.
      suggestions(input);
      const box=open.querySelector(".place-hits");
      box.insertAdjacentHTML("afterend",'<p class="note" role="status">לחיפוש לפי שנה או מספר מסמך בחרו בחיפוש במקורות. לכתובת בחרו מקום במפה.</p>');
      return;
    }
    const direct=!askOnly&&typedAction(form,query);
    const exact=askOnly?[]:matches(query).filter(r=>[r.title,...(r.aliases||[])].some(label=>normalize(label)===normalize(query)));
    const selection=here(),wide=scopeOwner().wide;
    if(!askOnly&&!exact.length&&!here()&&exactPlace?.query===query)return setPlace(input,exactPlace);
    current()[form.dataset.field]="";
    input.value="";
    dismiss();
    if(direct)return direct==="source"?openDoc(source()):command(direct);
    if(!askOnly&&!resident&&reviewed?.(query))return;
    if(!askOnly&&exact.length===1&&!selection?.investigation&&
        (!resident||exact[0].kind!=="question"&&inSelection(selection,exact[0])))return visit(keyOf(exact[0]));
    const options=askOnly?[]:directory(query).filter(([, ,name])=>normalize(name)===normalize(query));
    if(!askOnly&&!exact.length&&options.length===1)return openDirectory(options[0][0],options[0][1]);
    submitQuery(query,selection,wide);
  }
  // The map finder also filters layers and places while typing. Only an
  // explicit submission searches the selected sources. Keep the top draft.
  function askMap(query){
    if(!normalize(query))return "כתבו שאלה במילים שלכם.";
    if(query.length>queryLimit)return `קצרו את השאלה ל־${queryLimit} תווים כדי לשלוח אותה במלואה.`;
    dismiss();
    if(ragMode==="context")submitQuery(query,here(),scopeOwner().wide);
    else submitQuery(query,context(),false);
  }
  function submitQuery(query,selection,wide){
    const fields=scopeFields(selection,c);
    const prefer=automatic(selection);
    const ask={query,selection,wide,record:fields.record,id:crypto.randomUUID(),state:"loading",prefer:!!prefer};
    if(ragMode&&selection&&!prefer&&!fixedScope(selection))ask.only=restrictKey(selection);
    // Do not truncate a large selection or silently broaden an empty one.
    if(selection&&!(prefer&&selection.entity)&&(selection.investigation&&!selection.pages.length||!selection.doc&&!selection.pages&&!selection.links&&!selection.records.length&&!selection.topic&&!selection.card&&!selection.mapPanel&&!selection.entity||
        selection.pages?.length>12||fields.context?.links?.length>96||selection.records.length>96&&!fields.context?.map_indices||
        new TextEncoder().encode(JSON.stringify(fields)).length>6800))ask.state="narrow";
    submit(ask);
    if(ask.state==="loading")request(current());
  }

  async function request(t) {
    const ask=t.ask;
    if(ask.controller||ask.retryAt>Date.now())return;
    delete ask.data;
    delete ask.retryAt;
    ask.controller=new AbortController();
    ask.state="loading";update(t);
    const timer=setTimeout(()=>ask.controller?.abort(),24000);
    try {
      await refresh();
      if((!ask.selection&&guide?.entries)||ask.selection?.investigation){
        // Related links are optional. Their lookup must never block the source search.
        Promise.resolve().then(()=>window.localKatzrin.matches(ask.query)).then(rows=>{
          if(t.ask!==ask)return;
          ask.related=rows.map(q=>q.id);
          if(ask.related.length&&ask.state!=="loading")update(t);
        },()=>{});
      }
      // Match the department's published page locally. Do not send a URL,
      // phone number or free-form label from the screen to retrieval.
      if(ask.selection?.directoryUrl&&!ask.selection.directory){
        const url=new URL(ask.selection.directoryUrl,location.href);
        if(url.protocol==="https:"){
          const bytes=await crypto.subtle.digest("SHA-256",new TextEncoder().encode(url.href));
          ask.selection.directory=Array.from(new Uint8Array(bytes),x=>x.toString(16).padStart(2,"0")).join("");
        }
      }
      const fields=scopeFields(ask.selection,c);
      if(fields.context?.map_indices){
        const bytes=await crypto.subtle.digest("SHA-256",new TextEncoder().encode(JSON.stringify(ask.selection.records)));
        fields.context.digest=Array.from(new Uint8Array(bytes),x=>x.toString(16).padStart(2,"0")).join("");
      }
      ask.controller.signal.throwIfAborted();
      // Freeze the original intent even if the resident has switched tabs.
      const requestFields=ask.prefer?{scope:"city",record:"",prefer:preference(ask.selection,fields)}:fields;
      const res=await fetch("/context-api/ask",{
        method:"POST",headers:{"Content-Type":"application/json","X-Reader-Search":ask.id},
        body:JSON.stringify({query:ask.query,municipality:c.city,...requestFields,...(ragMode?{rag:ragMode}:{})}),
        signal:ask.controller.signal
      });
      const data=await res.json().catch(()=>({}));
      if(res.ok&&data.status==="answered"&&!c.geo&&
          (data.extracts?.length||data.observation||data.map_reading)){
        await c.sourcesReady;
        ask.controller.signal.throwIfAborted();
        // A failed directory load does not mean there is no evidence.
        if(!c.geo)throw Error("Source directory unavailable");
      }
      const delay=Number(res.headers.get("Retry-After"));
      if([429,503].includes(res.status)&&delay>0&&delay<=86400&&!data.access){
        ask.retryAt=Date.now()+delay*1000;
        const until=ask.retryAt;
        setTimeout(()=>{
          const note=document.querySelector(`[data-retry-at="${until}"]`);
          if(!note||t.ask!==ask)return;
          note.hidden=true;
          note.closest(".ask-state").querySelector("[data-do=retry-ask]").disabled=false;
        },delay*1000);
      }
      if(data.access)ask.state="access";
      else if([401,403].includes(res.status))ask.state="permission";
      else if([400,413].includes(res.status))ask.state="narrow";
      else if(res.status===429)ask.state="rate_limited";
      else if(res.status===503&&ask.retryAt)ask.state="busy";
      else if([408,504].includes(res.status))ask.state="timed_out";
      else if(!res.ok)ask.state="unavailable";
      else if(data.map_lookup)ask.state="map";
      else ask.state=typeof data.status==="string"?data.status:"unavailable";
      if(res.ok||data.access)ask.data=data;
    } catch(error) {
      ask.state=error.name==="AbortError"?"timed_out":"unavailable";
    } finally {
      clearTimeout(timer);delete ask.controller;
      if(t.ask===ask)update(t);
    }
  }

  document.addEventListener("focusin",e=>{
    if(e.target.matches(".search textarea"))suggestions(e.target);
    else if(!e.target.closest(".search")&&e.target.matches(":focus-visible"))dismiss();
  });
  window.addEventListener("blur",dismiss);
  document.addEventListener("input",e=>{
    if(!e.target.matches(".search textarea"))return;
    current()[e.target.form.dataset.field]=e.target.value;
    suggestions(e.target);
  });
  document.addEventListener("submit",e=>{
    if(!e.target.matches(".search"))return;
    e.preventDefault(); send(e.target);
  });
  document.addEventListener("click",e=>{if(!e.target.closest(".search"))dismiss();});
  document.addEventListener("click",e=>{
    const b=e.target.closest("button");
    if(b?.hasAttribute("data-starters")){
      const input=b.form.querySelector("textarea");
      if(b.getAttribute("aria-expanded")==="true")return dismiss();
      if(!input.value.trim())return send(b.form);
      input.focus();return suggestions(input);
    }
    if(b?.hasAttribute("data-clear-area")){
      const input=b.form.querySelector("textarea");
      scopeOwner().wide=false;
      local.clear();syncPlace();input.focus();
      return;
    }
    if(b?.hasAttribute("data-scope-note")){
      scopeOwner().wide=false;
      syncPlace();
      const input=b.form.querySelector("textarea");
      input.focus();suggestions(input);return;
    }
    if(b?.matches("[data-edit-search],[data-edit-query]")){
      const input=document.querySelector("#top .search textarea");
      if(input&&current().ask){
        const hasDraft=!!input.value.trim();
        if(!hasDraft){
          scopeOwner().wide=b.hasAttribute("data-edit-search")||!!current().ask.wide;
          if(ragMode)scopeOwner().only=current().ask.only;
          input.value=current().ask.query;
          current()[input.form.dataset.field]=input.value;
        }
        syncPlace();input.focus();suggestions(input);
        if(!hasDraft)input.select();
        else open?.insertAdjacentHTML("afterbegin",'<p role="status" class="note">הטיוטה נשמרה. נקו את השדה כדי לערוך את השאלה הקודמת.</p>');
      }
      return;
    }
    // send clears the suggestions. Dismissing first detaches the button from its form.
    if(b?.hasAttribute("data-submit"))return send(b.form,true);
    if(residentSearch()&&b?.closest(".suggestions")&&b.form){
      const input=b.form.querySelector("textarea");
      current()[b.form.dataset.field]=input.value="";
      input.blur();
    }
    if(b?.hasAttribute("data-do"))dismiss();
    else if(e.target.closest(".search-field")&&!b){
      const input=e.target.closest(".search-field").querySelector("textarea");
      input.focus();
      if(!open) suggestions(input);
      else if(selected)highlight(null);
    }
  });
  document.addEventListener("keydown",e=>{
    if(e.isComposing)return;
    if(e.key==="Escape"&&open) {
      e.preventDefault();
      const input=open.closest("form").querySelector("textarea");
      input.focus({preventScroll:true});dismiss();return;
    }
    if(!e.target.matches(".search textarea"))return;
    if(["ArrowLeft","ArrowRight","Home","End","Tab"].includes(e.key))highlight(null);
    if(["ArrowDown","ArrowUp"].includes(e.key)){
      if(e.shiftKey||e.ctrlKey||e.metaKey||e.target.value.includes("\n"))return;
      if(!open)suggestions(e.target);
      if(!open)return;
      const buttons=[...open.querySelectorAll("button")];
      if(!buttons.length)return;
      e.preventDefault();
      const index=buttons.indexOf(selected),down=e.key==="ArrowDown";
      highlight(buttons[index<0?(down?0:buttons.length-1):(index+(down?1:-1)+buttons.length)%buttons.length]);
    }
    if(e.key==="Enter"&&!e.shiftKey){
      e.preventDefault();
      if(selected&&open?.contains(selected))selected.click();
      else e.target.form.requestSubmit();
    }
  });
  function mapReady(){
    if(!open?.isConnected||selected||pending||!open.dataset.limit)return;
    const input=open.closest("form")?.querySelector("textarea");
    if(!input?.value.trim()||document.activeElement!==input&&!open.querySelector("[data-waiting-places]"))return;
    const y=open.scrollTop;
    suggestions(input,Number(open.dataset.limit));
    open.scrollTop=y;
  }
  // Discovery is local. Use the submitted query and cited public IDs, never
  // the draft, generated prose or a previous tab's search.
  function discovery(ask,shown){
    const {selection,query}=ask;
    const allowed=row=>inSelection(selection,row);
    const empty={picks:[],seeds:[]};
    if(selection?.investigation){
      const entry=guide?.entries?.get(selection.investigation);
      if(!entry||entry.v.revision!==selection.revision)return empty;
      const picks=entry.p.questions.filter(q=>q.id!==selection.investigation&&ask.related?.includes(q.id))
        .map(q=>({row:c.items.get("question:"+q.id)}));
      return {picks,seeds:[]};
    }
    // The already displayed citation cannot be offered again. A broader
    // document or directory match would leave the selected page or contact.
    if(selection?.doc||selection?.pages||selection?.contact)return empty;
    if(!selection){
      const topic=[...c.categories].find(([,label])=>normalize(label)===normalize(query));
      if(topic)return {subject:topic[0],topic:topic[1],seeds:[]};
      const areas=[...c.zones].filter(([,zone])=>matchesZone(zone.label,query)&&!zone.directoryId);
      if(areas.length===1)return {seeds:[],zone:areas[0][0],topic:areas[0][1].label};
    }
    const hits=c.search(query).hits.filter(({row})=>!row.detail?.awaiting_source_review&&allowed(row));
    const seeds=new Set();
    if(selection?.card)shown.push(c.items.get(selection.card));
    // The best matching question is the starting point even when the
    // answer service could only suggest a similar wording.
    const best=hits[0]?.row;
    if(best){
      seeds.add(best);
      shown.push(best);
    }
    // The map answer also lists every decision in the selected area.
    // Only an actual match or citation is a lead for the submitted query.
    if(selection?.entries===undefined){
      for(const row of shown)if(row&&allowed(row))seeds.add(row);
    }else if(ask.state==="answered")for(const claim of ask.data.statements||[]){
      const hit=ask.data.results?.[claim.reference-1];
      if(!hit?.record||!inScope(selection,hit)||!matchedDecision(c,hit))continue;
      const row=c.items.get("record:"+hit.record);
      if(row&&allowed(row))seeds.add(row);
    }
    const picks=hits.filter(h=>!h.exact&&!h.similar).map(({row})=>({row}));
    const topics=new Set([...seeds].map(row=>c.describe(row).subject));
    return {picks,seeds:[...seeds].slice(0,6),allowed,topic:topics.size===1&&c.describe(best).subject};
  }
  return {dismiss,retry:request,mapReady,syncPlace,askMap,discovery};
}

// Keep arbitrary prose URLs apart from the surrounding RTL text. Only the
// gateway's validated actions become clickable links.
function passage(value) {
  return String(value||"").split(/(https?:\/\/[^\s]+)/g).map((part,i)=>
    i%2?"<bdi dir='ltr'>"+esc(part)+"</bdi>":esc(part)).join("");
}
function actions(links) {
  return (links||[]).filter(a=>a.label&&/^(?:https:\/\/|mailto:|tel:)/i.test(a.href))
    .map(a=>`<a href="${esc(a.href)}" target="_blank" rel="noopener noreferrer" aria-description="נפתח בלשונית חדשה">${esc(a.label)}</a>`).join(" ");
}
function cited(row,selection) {
  const entries=row.sources?.length?[...row.sources]:[row];
  if(selection?.doc&&resultSource(row)?.doc===selection.doc)
    entries.sort((a,b)=>Number(b.page===selection.page)-Number(a.page===selection.page));
  return entries.map(link=>{
    const source=resultSource({...row,...link});
    if(source?.doc&&row.record)source.record=row.record;
    return cite(source,"outline tiny");
  }).join("");
}
// Separate the dated search hit from a later decision explicitly linked
// by the published timeline. Never expand a scoped search to other records.
function laterDecision(c,event,ask){
  if(ask.selection||ask.data.statements.length!==1||ask.data.results.length!==1)return "";
  if(!event?.observed||event.undatedLabel)return "";
  const links=c.data.links.filter(l=>l.src===event.id&&l.relation==="history"&&l.reason);
  const next=c.stages.get(event.issue)?.findLast(e=>e.record&&e.display_date&&!e.undatedLabel&&
    e.observed>event.observed&&links.some(l=>l.dst===e.id));
  if(!next||c.event(next.record)?.id!==next.id||c.changes.get(next.record)?.step.warning)return "";
  const refs=sources(c).forEvent(next).filter(s=>s.doc&&s.page);
  if(!refs.length)return "";
  const reason=links.find(l=>l.dst===next.id).reason;
  const card=button("go",ic("path")+"להחלטה המאוחרת","outline tiny",`data-key="record:${esc(next.record)}"`);
  return `<div class="answer-finding"><strong>החלטה מאוחרת יותר · <bdi>${esc(next.display_date)}</bdi></strong>
    <p dir="auto">${passage(reason)}</p><div class="row">${card}${refs.map(s=>cite(s,"outline tiny")).join("")}</div></div>`;
}
// A published follow-up can explain a discrepancy missing from a short
// decision summary. Do not borrow context from another vote on the page.
function matchedDecision(c,row) {
  const event=row.record&&c.event(row.record);
  const doc=resultSource(row)?.doc;
  if(!event||!doc||event.record!==row.record||c.data.source_copies[event.source?.sha]!==doc)return null;
  const pages=(row.sources?.length?row.sources:[row]).map(s=>s.page);
  const samePages=pp=>pp?.length===pages.length&&pages.every(p=>pp.includes(p));
  return samePages(event.pages)?event:null;
}
function decisionContext(c,row,text,ask,event){
  if(!event)return "";
  const samePages=pp=>pp?.length===event.pages.length&&event.pages.every(p=>pp.includes(p));
  // The card may explain what was still unknown at the time of a
  // decision. Show the same qualification, with its own attribution,
  // only for a question about that record in the original screen.
  let note="";
  const card=c.items.get("record:"+row.record);
  if(card&&ask?.record===row.record&&ask.selection?.records?.length===1){
    const b=decisionBrief(c,sources(c),c.describe(card));
    const limit=b.evidence?.find(n=>n.tone==="sand"&&n.text===b.why);
    if(limit?.text&&!text?.includes(limit.text)){
      const words=normalize(ask.query).split(" ").filter(w=>w.length>2);
      const tokens=normalize(limit.text).split(" ");
      if(new Set(words.filter(w=>tokens.includes(w))).size>=2){
        const link=button("go",ic("doc")+"לכרטיס ההחלטה","outline tiny",'data-key="'+esc(keyOf(card))+'"');
        note='<div class="decision-context"><strong>לפי ההסבר בכרטיס ההחלטה</strong>'+
          '<p dir="auto">'+passage(limit.text)+'</p>'+link+'</div>';
      }
    }
  }
  const matches=c.questions.filter(q=>q.kind==="question"&&q.audience==="decision"&&
    !q.detail?.awaiting_source_review&&q.records?.length===1&&q.records[0]===row.record)
    .map(q=>c.answers.get(q.id)).filter(a=>a?.records?.length===1&&a.records[0]===row.record&&
      a.parts.length>1&&a.parts.every(p=>p.kind==="source_update"&&p.review?.length&&
        p.refs?.length===1&&p.refs[0]===event.id&&p.sources?.length===1&&
        p.sources[0].sha===event.source.sha&&samePages(p.sources[0].pages)));
  if(matches.length!==1)return note;
  return note+matches[0].parts.slice(1).filter(part=>!text?.includes(part.text)).map(part=>
    `<details open class="decision-context"><summary>${esc(part.basis)}</summary><p dir="auto">${passage(part.text)}</p></details>`
  ).join("");
}
// When the original isn't indexed, distinguish a dated quotation on
// the open research card from a verified answer in the source archive.
function cardQuote(ask,c){
  // Keep an unavailable original distinct from the wording already
  // published on the selected decision. This excerpt has no PDF
  // citation and cannot become a source for a follow-up answer.
  if(ask.state==="insufficient_evidence"&&ask.data?.reason==="source_verification"&&ask.record&&
      ask.selection?.records?.length===1&&ask.selection.records[0]===ask.record&&!ask.selection.doc&&!ask.selection.pages){
    const card=c.items.get("record:"+ask.record);
    if(!card)return "";
    const info=c.describe(card);
    if(info.entry?.record!==ask.record||info.step?.step?.warning)return "";
    const b=decisionBrief(c,sources(c),info);
    if(!b.what)return "";
    const content=normalize([b.headline||info.entry.heading,b.what].join(" ")).split(" ");
    const hits=normalize(ask.query).split(" ").filter(w=>w.length>=4&&content.includes(w));
    if(new Set(hits).size<2)return "";
    return '<section class="answer-part card-quote"><h2>נוסח הכרטיס הפתוח באתר</h2>'+
      '<p class="note">זהו תקציר שפורסם באתר. הוא לא אומת כאן מול הפרוטוקול המקורי.</p>'+
      '<blockquote dir="auto">'+passage(b.what)+'</blockquote><div class="row">'+
      button("go",ic("doc")+"לכרטיס ההחלטה","outline",'data-key="'+esc(keyOf(card))+'"')+'</div></section>';
  }
  if(!ask.card||ask.state!=="insufficient_evidence"||ask.data?.reason||c.geo?.observation_topics?.includes(ask.card))return "";
  const card=c.maps.get(ask.card);
  if(!card?.answer||!card.limit)return "";
  const origins=(card.sources||[]).map(k=>c.geo.sources[k]).filter(s=>s?.as_of&&s.url);
  const tokens=normalize(ask.query).split(" ");
  if(!origins.some(s=>{
    const name=normalize(s.origin?.split("·")[0]);
    return name.length>=3&&tokens.some(w=>w===name||/^[ובכלמשה]/.test(w)&&w.slice(1)===name);
  }))return "";
  const links=origins.map(s=>external(s.url,s.title+" · "+s.as_of)).join(" ");
  return `<section class="answer-part card-quote"><h2>מתוך הכרטיס הפתוח</h2>
    <p class="note">זהו ציטוט מהבדיקה במועד שצוין. הקישורים מובילים לאתרים שעשויים להשתנות.</p>
    <blockquote dir="auto">${passage(card.answer)}</blockquote>
    <p dir="auto">${passage(card.limit)}</p><div class="row">${links}</div></section>`;
}
function arithmetic(rows){
  const labels={gap:"הפרש",sum:"סכום",share_percent:"חלק מהסך הכולל",change_percent:"שיעור השינוי",
    annual:"שטח במ״ר כפול תעריף שנתי למ״ר",hourly:"שעות כפול תעריף בסיס לשעה",balance:"בדיקת החישוב",
    product:"סך הכול",end_time:"שעת הסיום לפי משך הטיפול בשעות ובדקות",annual_split:"בחלוקה שווה בין השנים",
    dates:"מספר התאריכים בלוח",last_date:"התאריך האחרון בלוח",remaining:"נותרו",
    votes:"בעד ונגד יחד",vote_ratio:"יחס התומכים למתנגדים",voted_for:"הצביעו בעד",not_voting:"לא השתתפו בהצבעה",
    oral_abstentions:"מספר הנמנעים לפי הסיכום בעל פה",
    clock_gap:"הפרש בין שעות ההתחלה בלבד, בשעות ובדקות",ratio:"יחס בין הערכים",
    hypothetical_month:"בהנחה של דייר משלם אחד בכל מיטה במשך חודש אחד, לפי התעריף המצוטט. אין כאן נתוני תפוסה או הכנסה בפועל",
    application_area:"שטח עיקרי ושירות לפי הבקשה. להשוואה מול השטח הכולל בהיתר המצוטט",
    shared_funding:"סך חלקו של המשרד בשני הסעיפים",
    local_share:"חלק המימון המקומי מתוך התקציב שאושר",
    straight_line:"הפרש המרחקים בקו אווירי מאותה נקודה",
    population_gap:"הפרש מקורב בין נתון המפקד לאומדן. הנתונים אינם מסבירים את הסיבה לפער",
    estimate_gap:"הפרש מעוגל בין אומדן לבין ספירה ממקור אחר. אי אפשר להסיק ממנו כמה תושבים נוספו ביום אחד",
    period_change:"השינוי במספר התושבים לפי שתי הטבלאות",
    rent_share:"מחיר מבוקש ביחס לשכר ממוצע של שכיר. המחיר והשכר נמדדו בנפרד ואין כאן נתוני שכר דירה ששולם והכנסה של אותו משק בית",
    rent_gap:"הפרש חודשי בין מחיר מבוקש לנכס לתעריף לדייר. התעריף לבדו אינו קובע זכאות",
    rent_split:"חלוקה שווה של המחיר המבוקש, לפני הוצאות נוספות",
    unit_before:"תקציב ליחידה לפני השינוי",unit_after:"תקציב ליחידה אחרי השינוי"};
  return (rows||[]).map(({operation,formula,unit})=>Object.hasOwn(labels,operation)?
    '<p>'+labels[operation]+' · <bdi dir="ltr">'+esc(formula)+'</bdi>'+(unit?" "+esc(unit):"")+'</p>':"").join("");
}
// Only quote text that belongs to the actual open card. Even the links
// are resolved here, from its own sources in this edition.
function editInCity(c){
  return '<button type="button" class="outline" data-edit-search>עריכת השאלה לחיפוש בכל '+esc(c.name)+'</button>';
}
function publishedAnswer(c,selection,reading,query){
  if(reading.timeline?.length){
    if(!selection||selection.doc||selection.pages||selection.links||selection.card||selection.mapPanel||
      selection.directory||selection.records?.length<2||new Set(reading.timeline.map(e=>e.issue)).size!==1)return "";
    const parts=[];
    for(const row of reading.timeline){
      const event=c.event(row.record),card=c.items.get("record:"+row.record);
      if(!card||!event||!selection.records?.includes(row.record)||!row.body||
        ["body","heading","issue","observed"].some(k=>(row[k]||"")!==(event[k]||"")))return "";
      const link=button("go",ic("doc")+"לכרטיס ההחלטה","outline tiny",'data-key="'+esc(keyOf(card))+'"');
      // The browser adds reviewed context to an undated event. Compare the
      // source date above and display the exact label on this timeline.
      parts.push('<div class="answer-finding"><strong>'+esc([event.display_date,row.heading].filter(Boolean).join(" · "))+
        '</strong><p dir="auto">'+passage(row.body)+'</p><div class="row">'+link+'</div></div>');
    }
    return '<section class="answer-part"><h2>לפי ציר הזמן באתר</h2>'+
      '<p class="note">אלה תקצירי השלבים שפורסמו באתר. אימות הנוסח המקורי דורש עיון במסמכים המצורפים להחלטות.</p>'+
      parts.join("")+'</section>';
  }
  if(!selection?.card||selection.card!==reading.card||!!selection.references!==reading.references||
     !reading.fields?.length)return "";
  if(reading.card.startsWith("event:")){
    const id=reading.card.slice(6),event=c.data.events[id];
    if(!event||event.id!==id||event.record||event.awaiting_source_review||!c.issues.has(event.issue)||
       selection.records.length||reading.references)return "";
    const links=sources(c).forEvent(event);
    if(!links.length||links.some(l=>!l.doc)||
       JSON.stringify(links.map(l=>[l.doc,l.page||1]))!==JSON.stringify(selection.links))return "";
    for(const {name,text} of reading.fields){
      if(!["heading","display_date","body"].includes(name)||!text||text!==event[name]||
         name==="display_date"&&!event.observed)return "";
    }
    const body=reading.fields.some(f=>f.name==="body")?'<p dir="auto">'+passage(event.body)+'</p>':"";
    const note=reading.partial?'<p class="note">ייתכן שהמענה חלקי. אפשר לבדוק פרטים נוספים במקור המצורף.</p>':"";
    const title=[event.display_date,event.heading].filter(Boolean).join(" · ");
    const heading=links.length>1&&links[0].title?'<p class="note">'+esc(links[0].title)+'</p>':"";
    return '<section class="answer-part"><h2>לפי ציר הזמן באתר</h2><div class="answer-finding"><strong>'+
      esc(title)+'</strong>'+body+note+arithmetic(reading.derived)+heading+'<div class="row">'+
      links.map(l=>cite(l,"outline",heading?"":l.title||"מקור")).join("")+'</div></div></section>';
  }
  const row=c.items.get(selection.card);
  if(!row)return "";
  const info=c.describe(row),refs=sources(c),mapped=info.mapped;
  const origin=mapped?mapped.sources.map(id=>c.geo.sources[id]):row.detail?.sources||[];
  const groups=new Map(),links=new Map(),headings=new Map();
  const panel=panelFields(c,row);
  for(const {name,text,heading} of reading.fields){
    const [field,n]=name.split(":");
    const part=field==="part"&&info.answer?.parts[n];
    let original,at=[];
    if(field==="source"){
      const s=origin[n];
      if(!s||!reading.references)return "";
      original=[...new Set([s.title,s.publisher||s.origin,s.date||s.as_of].filter(Boolean))].join(" · ");
      at=refs.fromSource(s);
    }else if(reading.references)return "";
    else if(field==="panel"){
      const item=panel[n];
      if(!item)return "";
      original=item.text;
      at=item.sources.flatMap(s=>s.href?[resultSource(s)].filter(Boolean):refs.fromSource(s));
    }else if(part){
      original=part.text;
      if(heading&&heading===part.basis)headings.set(name,heading);
      at=refs.part(part);
    }else if(field==="open"||field==="request")original=info.request?.[field==="open"?"title":"request"];
    else if(field==="row"){
      const table=mapped?.table,values=table?.rows[n];
      if(!values)return "";
      original=table.columns.map((k,i)=>k+" "+values[i]).join(" · ");
    }else original=(mapped||row.detail)?.[field];
    if(typeof original!=="string"||!text||!original.includes(text))return "";
    if(!groups.has(name))groups.set(name,[]);
    groups.get(name).push(text);
    if(!at.length&&!part&&!info.request)at=refs.all(info);
    for(const l of at)links.set((l.doc||l.url)+":"+(l.page||0),l);
  }
  const terms=new Set(normalize(query).split(" "));
  const open=info.request?"השאלה עדיין פתוחה. אין בכרטיס תשובה מאומתת."+
    (terms.has("בפועל")&&/מתי|מועד|תאריך/.test(info.request.title)?
      " כדי לקבוע מתי הדבר קרה בפועל דרוש דיווח מתוארך על הביצוע. גם אישור בתנאים לבדו לא קובע את יום הביצוע.":""):"";
  const panelDate=reading.fields.every(f=>f.name.startsWith("panel:"))&&
    /(?:באיזה|מהו|מה) ה?תאריך/.test(query)&&/מרשם|היתר|בקשה/.test(query)&&!reading.fields.some(f=>/\d{1,2}[./-]\d{1,2}[./-]\d{2}|\d{4}-\d\d-\d\d|\d\d? [בל]?[א-ת]+ \d{4}/.test(f.text));
  const label=reading.references?"לפי רשימת המקורות":"לפי הכרטיס באתר";
  const note=open||panelDate&&"בקטעים האלה לא מופיע יום מדויק. אפשר לחפש את תאריך ההפקה ואת שלב הביצוע במרשם לפי מספר הבקשה."||
    reading.partial&&"ייתכן שהמענה חלקי. אפשר לבדוק פרטים נוספים במקורות הכרטיס.";
  const lines=[...groups].map(([name,parts])=>
    (headings.has(name)?'<strong dir="auto">'+esc(headings.get(name))+"</strong>":"")+
    '<p dir="auto">'+(name==="request"?"מה כדאי לבקש? ":"")+passage(parts.join(" "))+"</p>").join("");
  const back=button("go",ic("talk")+"לכרטיס","outline",'data-key="'+esc(selection.card)+'"');
  return '<section class="answer-part"><span class="kicker">'+label+'</span><div class="answer-finding">'+
    (note?'<p class="note">'+note+'</p>':"")+lines+arithmetic(reading.derived)+'<div class="row">'+back+
    (panelDate||open&&terms.has("בפועל")?editInCity(c):"")+
    [...links.values()].map(l=>cite(l,"outline",l.title||"מקור")).join("")+'</div></div></section>';
}
function sampleAnswer(c,selection,observation){
  const o=observation;
  if(!o||!c.geo?.observation_topics?.includes(o.topic)||!o.sources?.length||
     selection&&(selection.topic!==o.topic||selection.records.length||selection.doc||selection.pages||selection.links))return "";
  const card=c.maps.get(o.topic);
  const rows=[];
  for(const item of o.sources){
    const source=c.geo.sources[item.source];
    if(!source||!card?.sources.includes(item.source)||source.as_of!==o.date)return "";
    const values=item.amounts, count=values.length;
    if(count&&count!==item.count)return "";
    const money=n=>Number(n).toLocaleString("he-IL");
    const mid=Math.floor(count/2),start=Math.floor((count-1)/2);
    const list=values.map((n,i)=>i>=start&&i<=mid?"<strong>"+money(n)+"</strong>":money(n)).join(" · ");
    const why=mid===start?"המחיר האמצעי הוא המחיר במקום "+(mid+1):
      "החציון הוא הממוצע של המחירים במקומות "+(start+1)+" ו־"+(mid+1);
    rows.push(`<details><summary>${esc(item.publisher)} · ${count?"איך חושב החציון?":"מה פורסם?"}</summary>
      ${count?`<p>סידרנו ${count} מחירים מהנמוך לגבוה. מודעות שונות יכולות להציג מחיר זהה.</p>
        <p dir="ltr">${list}</p><p>${why}. החציון הוא ${money(item.median)} ש״ח לחודש.</p>`:
        `<p>האתר דיווח על ${item.count} הצעות ועל חציון של ${money(item.median)} ש״ח לחודש. מחירי המודעות הבודדות אינם בתמצית הזו.</p>`}
      <p>הקישור פותח את הלוח כפי שהוא כעת.</p>
      <div class="row">${external(source.url,source.title)}</div></details>`);
  }
  return `<section class="answer-part sample-answer"><span class="kicker">לפי תמצית המודעות · ${esc(c.name)}</span>
    <div class="answer-finding"><p>${esc(o.text)}</p><p class="note">התמצית נשמרה. עמוד הלוח המקורי מאותו יום אינו זמין.</p>${rows.join("")}</div></section>`;
}

function savedFields(c,selection,items){
  if(!items?.length)return [];
  if(selection&&(!c.geo?.observation_topics?.includes(selection.topic)||selection.records.length||
     selection.doc||selection.pages||selection.links||selection.references||
     (selection.card&&selection.card!=="renter-question:"+selection.topic)||
     !items.some(i=>c.maps.get(selection.topic)?.sources?.includes(i.source))))return null;
  const groups=new Map();
  for(const field of items){
    const entry=c.geo?.sources[field.source];
    if(!entry?.url||!entry.as_of||entry.as_of!==field.as_of||!field.text)return null;
    if(!groups.has(entry))groups.set(entry,[]);
    groups.get(entry).push(field.text);
  }
  return [...groups].map(([s,fields])=>`<div class="answer-finding">
    <strong>לפי תמצית שמורה · ${esc(s.origin)} · <bdi>${esc(s.as_of)}</bdi></strong>
    ${fields.map(t=>`<p dir="auto">${passage(t)}</p>`).join("")}
    <div class="row">${external(s.url,s.title)}</div></div>`);
}

function mapAnswer(c,selection,reading){
  if(!selection?.mapPanel||reading.panel!==selection.mapPanel)return "";
  const nearby=selection.nearby,marker=selection.marker;
  let lines=[],links=[];
  if(reading.part==="about"&&selection.description)lines.push(selection.description);
  if(reading.part==="count"&&nearby)lines.push((nearby.rows.length===1?"החלטה אחת":nearby.rows.length+" החלטות")+
    (nearby.places===1?" במקום אחד":" ב־"+nearby.places+" מקומות")+" במפה. כל החלטה נספרת פעם אחת בכל מקום שקשור אליה.");
  if(reading.part==="place"&&selection.records.includes(reading.record)){
    const event=c.event(reading.record);
    if(marker){
      lines=[marker.name,marker.note,...marker.labels];
    }else if(nearby){
      for(const p of nearby.rows.filter(r=>r.record===reading.record)){
        lines.push(p.name+" · "+p.distance,p.note);
      }
    }
    if(event)links=sources(c).forEvent(event).slice(0,1);
  }
  if(!lines.length)return "";
  return '<section class="answer-part"><span class="kicker">לפי המפה המוצגת</span><div class="answer-finding">'+
    [...new Set(lines.filter(Boolean))].map(t=>'<p>'+esc(t)+'</p>').join("")+
    links.map(l=>cite(l,"outline","מקור ההחלטה")).join("")+'</div></section>';
}

function evidenceHelp(data,selection){
  const day=/^\d{4}-\d{2}-\d{2}$/.test(data?.observed)?data.observed.split("-").reverse().join("."):"";
  const reasons={
    external_frame:"בעותק השמור מופיעה הפניה לתוכן שמוצג מדף אחר. התוכן עצמו לא נשמר כאן. כדאי לפתוח את האתר של הגוף שפרסם את הדף ולבדוק שם.",
    empty_collection:"קובץ המפה השמור אינו מכיל פריטים. כדי לבדוק אם המקום מופיע במפה, כדאי לפתוח שכבה אחרת או לבדוק במפה העדכנית של המפרסם.",
    blank_page:"העמוד שנבחר נראה ריק. כדאי לעבור לעמוד הסמוך שבו מופיע הטקסט ולשאול עליו.",
    navigation_only:"אפשר למצוא את המקור בחיפוש, אבל אין בעמוד שנבחר קטע שאפשר לצטט בביטחון. כדאי לפתוח את הפרסום המלא או לבחור עמוד אחר.",
    page_unreadable:"אי אפשר לקרוא בביטחון את הפרט המבוקש בעמוד הזה. כדאי להגדיל את המקור ולבדוק את השורה עצמה, או לפתוח עמוד קריא יותר ולשאול עליו.",
    page_verification:"לא ניתן לאמת אילו פרטים גלויים בעמוד הזה. אפשר לעיין במקור המצורף או לבחור עמוד אחר שבו מופיע המידע.",
    which_item:"לאיזה פריט התכוונתם? ציינו את השם או את המספר שמופיע לידו כדי להבחין בינו לבין פריטים אחרים.",
    which_period:"לאיזו תקופה התכוונתם? ציינו את השנה או את תאריך הפרסום הרצוי.",
    missing_date:"לא מצאתי תאריך שמאמת את המועד המבוקש. כדאי לבדוק מסמך מתוארך שמתייחס לאותו שלב.",
    missing_value:"לא מצאתי ערך מאומת לנתון המבוקש. כדי לאמת אותו דרושים הערך, יחידת המידה והתקופה שאליה הוא מתייחס.",
    missing_place:"לא מצאתי מיקום מאומת לפריט הזה. כדאי לבדוק כתובת או סימון במפה שמקושרים אליו ישירות.",
    missing_party:"לא הצלחתי לאמת מי הגורם שאליו מתייחסת השאלה. חפשו מסמך שמציין את שמו ואת תפקידו במפורש.",
    missing_outcome:"לא מצאתי תיעוד שמאמת את התוצאה בפועל. כדי לברר מה קרה דרוש דיווח על הביצוע או על התוצאה הסופית.",
    missing_terms:"לא הצלחתי לאמת את התנאים המבוקשים. כדאי לעיין בסעיף המלא ובנספחים של אותה גרסה.",
    unrelated_sources:"לא הצלחתי לקשור את הפרטים שנמצאו לאותו נושא בביטחון. ציינו שם מלא ומספר מסמך או תאריך כדי לבדוק אם הם שייכים לאותו מקרה.",
    missing_subject:"לא ברור לאיזה מקום, שירות או בקשה הכוונה. כתבו את השם והוסיפו תאריך אם השאלה נוגעת למועד מסוים.",
    response_period:"לא נמצא במקורות שנבדקו מספר ימים מחייב למענה. כדאי לברר עם המחלקה המטפלת מה זמן הטיפול בסוג הפנייה שלכם ומאיזה יום סופרים אותו.",
    source_verification:"לא ניתן לאמת את התשובה מול כל עמודי המקור של ההחלטה. אפשר לעיין בתקציר המוצג ובמסמך המצורף או לחפש מקור נוסף לפי התאריך והנושא.",
    application_limit:"מאישור הבקשה לבדו אי אפשר להסיק שהעבודות בוצעו או לקבוע מועד מסירה. חפשו עדכון ביצוע מתוארך או לוח מסירה עדכני של הפרויקט.",
    date_range:"הטבלה מתארת רק את התקופה הרשומה בה. אי אפשר להסיק ממנה נתון לשנה אחרת. לשנה עתידית דרושה תחזית נפרדת, ולהשוואה בין שנים דרוש נתון מקביל לכל שנה.",
    period_scope:"הקטע בעמוד שנבחר לא מתעד את שני המועדים. להשוואה כדאי לחפש בכל היישוב לפי מספר הבקשה, שם הפרויקט ושני המועדים.",
    role_spelling:"אחד התפקידים זוהה לפי כתיב קרוב בלבד. בדקו את שם התפקיד במדריך לפני שתתקשרו.",
    conflict:"המקורות אינם מסכימים על הפרט הזה. כדאי לציין איזו גרסה או תקופה לבדוק, או לפנות למחלקה שפרסמה את המידע.",
    private:"המקורות הציבוריים אינם כוללים את מצב הפנייה האישית שלכם. לבירור פנו למחלקה המטפלת עם מספר הפנייה, בלי לפרסם כאן פרטים אישיים.",
    observation_paid:"התמצית כוללת מחירים מבוקשים במודעות בלבד. לחישוב שכר דירה ששולם בפועל דרושים נתוני חוזים חתומים או תשלומים.",
    observation_live:`המחירים נבדקו ב־${day}. כדי לברר את המחיר כיום, פתחו את הלוח ובדקו את המודעות הפעילות.`,
    observation_date:`תמצית המחירים שבידינו היא מ־${day} בלבד. לחישוב לתאריך אחר דרוש תיעוד של המודעות מאותו יום.`,
    observation_scope:"הנתונים מתארים מחירים מבוקשים בכל היישוב ביום הבדיקה. אפשר לשאול מה היה החציון בכל לוח או כמה מודעות נכללו בו.",
    card:"לא נמצא תיעוד שאפשר לאמת בכרטיס הזה. פתחו את מקורות הכרטיס או חפשו בכל היישוב לפי נושא ותאריך.",
    spending:"החלטת תקציב מתעדת מה אושר. היא לא מאמתת למי שולם, מתי או כמה. בדקו את דוח הביצוע ואת אישורי התשלום של הפרויקט.",
    fee:"הסעיף מציין מי יקבע את סכום האגרה. לתעריף המדויק בדקו את לוח האגרות התקף למועד הבקשה.",
    ballot:"לזיהוי המצביעים הסתמכו על רשימת השמות. הספירה בעל פה מובאת בנפרד כדי לא לערבב בין מי שנמנעו למי שלא השתתפו.",
    public_form:"זהו טופס ציבורי למילוי. הוא לא מציג את הפניות הקודמות שלכם או את המספר שלהן. כדי לאתר פנייה קודמת בדקו את אישור השליחה או פנו למוקד.",
    separate_forms:"שליחת פנייה למוקד אינה אישור שהונפקה תעודה. ההנפקה נעשית בשירות הנפרד שמופיע כאן. הטופס הציבורי לא מראה מה מצב הפנייה האישית שלכם.",
    aggregate:"טבלה של נתונים מסכמים אינה מראה אם אדם מסוים קיבל קצבה. לבירור אישי בדקו את הודעת הזכאות או את האזור האישי אצל הגוף המשלם.",
    registration:"דף רישום ציבורי אינו מציג אישור קבלה או שיבוץ אישי. בדקו את ההודעה שנשלחה אליכם או פנו למדור הרישום.",
    area_field:"בטקסט הקריא בעמוד הזה לא נמצאה מידת שטח. בדקו את תיאור הבקשה או את טבלת השטחים בעמודים האחרים.",
    parcel_field:"בטקסט הקריא בעמוד הזה לא נמצא מספר מגרש. מספר הישיבה אינו מספר מגרש. חפשו את פרטי המקרקעין בעמוד הבקשה.",
    measure_field:"ברשימה נמצאו שמות אתרים, ללא מידות בסנטימטרים. לבירור המידה המדויקת דרוש מפרט נגישות או אישור של מפעיל האתר.",
    funding_source:"השתתפות בקבלת ההחלטות על השימוש בכסף אינה מעידה על מקור המימון. בקטע הזה לא מצוין מי מממן. בדקו את הסעיף התקציבי בפרוטוקול.",
    budget_label:"החישוב תקף אם הכוונה לשני הסעיפים בשמות המודפסים כאן. חלקי המימון כלולים בסעיף הראשון. אם שם ההגדלה שונה בשאלה, יש לבדוק את ייעודה בנספח התקציב.",
    occupancy:"היעד והתעריף אינם מוכיחים כמה מיטות היו מאוישות. לכך דרוש דוח תפוסה לתקופה המבוקשת.",
    budget_missing:"לא ניתן לאמת סך משותף. באחת ההחלטות אושר תקציב בלי שננקב סכום. צריך לבדוק את הפירוט בנספח התקציבי.",
    office_conflict:"שני המקורות מציינים אותו מספר עבור השירות, אך מציגים שמות שונים. כדי לברר מי מטפל בפנייה כיום, התקשרו למספר המשותף.",
    application_status:"אישור בקשה בתנאים אינו מעיד שכבר הונפק היתר. כדי לברר מה התנאים במקרה הזה, פתחו את עמוד ההחלטה או ציינו את מספר הבקשה.",
    handover:"אישור תכנוני או היתר אינם מעידים שהעבודות התחילו או שהמבנה נפתח לשימוש. כדי לוודא מסירה או פתיחה צריך מסמך מתוארך שמתעד אותה.",
    lot_choice:"התיאור מתאים לכמה מגרשים. מספר המגרש או מספר הבקשה יאפשרו לזהות את התיק הנכון ולהשוות את הגושים.",
    denominator:"נתוני האוכלוסייה הם מתקופה מאוחרת יותר. כדי לשחזר את הנתון לנפש צריך את מספר התושבים ששימש בחישוב לשנת הדיווח ואת שיטת החישוב.",
    membership:"הטבלה סופרת תושבים המבוטחים בקופה. היא לא מונה ביקורים במרפאה.",
    access_route:"הרשימה מתייחסת למבנה עצמו. כדי לדעת אם דרך הגישה הפרטית מתאימה לכיסא גלגלים צריך לבדוק את המסלול עצמו, כולל מדרגות, שיפוע ורוחב המעבר.",
    identifiers:"מספר תכנית מזהה הליך תכנוני. מספר תב״ר מזהה תקציב בלתי רגיל של הרשות. אלה שני סוגים של מזהים.",
    common_label:"הדמיון בשמות אינו מוכיח שהתקציב והבקשה מתייחסים לאותם מבנים. כדי לקשור ביניהם צריך הזמנה או מסמך שמזהה את המבנים בשני ההליכים.",
    participation:"נמנע השתתף בהצבעה ובחר להימנע. מי שסומן שלא השתתף נספר בנפרד. כשיש פער בין הסיכום בעל פה לרשימה, שמות המצביעים מוצגים לפי הרשימה הכתובה.",
    measurement:"המודעה מפרטת מה כלול במחיר. היא אינה דו״ח מדידה ולא מוכיחה שבוצעה בדיקה או שהעסק עומד בדרישות. לשם כך נחוצות תוצאות המדידה עצמה.",
    branch:"ההסכם מתייחס למבנה. הרישום במדריך השירות אינו מוכיח שזה אותו סניף.",
    street_number:"הרחוב זהה. במדריך המרפאה לא מופיע מספר בית, ולכן אי אפשר לייחס לה את מספר הבית של השירות האחר.",
    postal:"כתובת הסניף מיועדת לביקור. למשלוח מכתב יש להשתמש בכתובת שסומנה למשלוח דואר, שיכולה להיות בעיר אחרת.",
    completion:"המסמכים שנבדקו אינם מאשרים שהעבודות הסתיימו. חפשו תעודת גמר או עדכון ביצוע מתוארך של הפרויקט.",
    permit:"ההחלטה לבדה אינה מוכיחה שהונפק היתר בהמשך. אפשר לבדוק בתיק הבנייה אם נוסף היתר חתום ומה תאריך ההנפקה.",
    delivery:"לא נמצא מועד מסירה. תוקף היתר אינו תאריך מסירה. למועד מסירה חפשו הודעת מסירה או לוח זמנים מעודכן של הפרויקט.",
    date:"לא נמצא מועד מאומת לשלב המבוקש. תאריך ההחלטה ותוקף ההיתר אינם מעידים על מועד המסירה. חפשו לוח זמנים עדכני של הפרויקט.",
    live:"המקור מתאר את המצב בזמן שנכתב. כדי לברר מה קורה כיום דרוש עדכון מתוארך מהגורם המפעיל.",
    amount:"לא הצלחתי לאמת את הסכום בקטעים שנבחרו. בדקו את נוסח ההחלטה ואת נספח התקציב לפי שם הפרויקט והשנה.",
    execution:"מההחלטה לבדה אי אפשר לאמת ביצוע בשטח. חפשו דוח ביצוע או עדכון מתוארך של הפרויקט."
  };
  if(data?.reason==="card"&&selection?.card?.startsWith("council-question:"))
    return "השאלה למועצה עדיין פתוחה. בכרטיס לא פורסמה תשובה מאומתת. אפשר לעיין בשאלה ולבדוק אילו מסמכים כדאי לבקש.";
  if(Object.hasOwn(reasons,data?.reason))return reasons[data.reason];
  if(ragMode)return "לא הצלחתי לאמת תשובה לשאלה. אפשר לעיין במקור או להוסיף שם, תאריך או מספר מסמך כדי למקד את החיפוש.";
  if(selection?.doc)return `לא נמצא בעמוד ${selection.page} תיעוד שמאמת את הפרט המבוקש. אפשר לעבור לעמוד שבו מופיעים הנתונים ולשאול שם, או לחפש בכל היישוב עם שם הנושא ומספר המסמך.`;
  if(selection?.pages)return "לא נמצא בעמודים שנבדקו מענה שאפשר לאמת. פתחו עמוד רלוונטי ושאלו עליו, או חפשו בכל היישוב לפי שם הנושא ותאריך.";
  if(selection?.records?.length===1)return "לא נמצא בהחלטה שנבחרה תיעוד לפרט המבוקש. אפשר לפתוח את המקור או לחפש בכל היישוב עם שם הפרויקט ושנת ההחלטה.";
  if(selection)return "לא נמצא מענה מבוסס במקורות שנבחרו. בחרו החלטה אחת או חפשו בכל היישוב לפי שם הפרויקט ותאריך.";
  return "לא נמצא מקור שמאמת את הפרט המבוקש. נסו לציין שם של פרויקט או שירות, תאריך או מספר מסמך. אפשר גם לפתוח מסמך ולשאול על עמוד מסוים.";
}
function catalogAnswer(ask,c){
  const {data,selection,prefer}=ask;
  if(!ragMode||!data.catalog.length)return "";
  const parts=[];
  for(const item of data.catalog){
    if(!item.text||!Array.isArray(item.links))return "";
    if(selection&&!prefer){
      if(item.links.length&&item.links.some(link=>!inScope(selection,{...link,page_evidence:true})))return "";
      if(!item.links.length&&item.relation!=="selected")return "";
    }
    const links=new Map();
    for(const row of item.links){
      const source=resultSource(row);
      if(!source?.doc||source.doc!==row.ident||source.page!==row.page)return "";
      links.set(source.doc+":"+source.page,cite(source,"outline tiny",item.links.length>1?row.title:"מקור"));
    }
    if(item.key&&c.items.has(item.key))
      links.set(item.key,button("go",ic("doc")+"לכרטיס באתר","outline tiny",'data-key="'+esc(item.key)+'"'));
    const origin=item.basis==="website"?"לפי התוכן שפורסם באתר":item.basis==="research"?"לפי ממצא שנבדק בסיוע בינה מלאכותית":"מתוך המסמך";
    const relation=!prefer?"":item.relation==="municipal"?"מידע מכלל היישוב · השיוך לבחירה לא אומת":
      item.relation==="related"?"מקור קשור לבחירה":"מתוך הבחירה";
    parts.push(`<div class="answer-finding"><strong>${esc([relation,origin].filter(Boolean).join(" · "))}</strong>
      ${item.text.split("\n").filter(Boolean).map(line=>`<p dir="auto">${passage(line)}</p>`).join("")}
      <small>${esc(item.title)}</small><div class="row">${[...links.values()].join("")}</div></div>`);
  }
  const warnings=[...data.warnings];
  if(data.partial&&!warnings.length)warnings.push("ייתכן שהמענה חלקי.");
  return `<section class="answer-part"><span class="kicker">מה עולה מהמקורות?</span>${parts.join("")}
    ${warnings.map(note=>`<p class="note">${passage(note)}</p>`).join("")}</section>`;
}

export function reply(t,c,tile,reviewed="") {
  const {query,state,data,selection}=t.ask;
  const managed=location.pathname==="/_account/reader/";
  const scope=t.ask.prefer?"עדיפות לבחירה · "+selection.label:selection?.label||"כל "+c.name;
  const start=`<article class="details">${button("previous",ic("back")+(t.ask.onMap?"חזרה לממצאים":"חזרה למקום הקודם"),"return")}
    <p class="search-info">חיפוש במקורות · ${esc(scope)}</p><h1 class="headline" id="heading" dir="auto">${esc(query)}</h1>`;
  const access={
    sign_in:"מכסת החיפושים לאורחים הסתיימה או שפג תוקף הכניסה. להמשך חיפוש בחרו בסמל החשבון בראש העמוד והיכנסו. עדיין אפשר לעיין בשאלות ובמסמכים.",
    upgrade:"מכסת החיפושים היומית של החשבון הסתיימה. היא מתחדשת בחצות לפי שעון ישראל. אפשר להמשיך לקרוא שאלות ומסמכים.",
    daily_limit:"מכסת החיפושים היומית הסתיימה. היא מתחדשת בחצות לפי שעון ישראל. השאלות והמסמכים נשארים פתוחים לקריאה."
  };
  const messages={
    loading:"מחפשים במקורות…",access:access[data?.access]||"בדקו את מצב החשבון כדי להמשיך בחיפוש.",
    permission:"לא ניתן לאשר גישה לחיפוש. בדקו את הכניסה לחשבון ונסו שוב.",
    rate_limited:"בוצעו חיפושים רבים בזמן קצר.",
    busy:"החיפוש עמוס כרגע.",timed_out:"החיפוש ארך יותר מדי זמן.",
    unavailable:"לא ניתן להשלים את החיפוש כרגע.",map:"אפשר לבחור אזור כדי לראות את ההחלטות הקשורות אליו.",
    narrow:!selection?"קצרו את השאלה או ציינו נושא אחד ונסו שוב.":selection?.investigation?"אי אפשר לחפש בכל המקורות בשאלה הזו יחד. פתחו עמוד מסוים או בחרו חיפוש בכל היישוב.":"צמצמו את הבחירה להחלטה אחת או לעמוד מקור, או חפשו בכל היישוב.",
    needs_context:"לאיזה נושא או לאיזו החלטה התכוונתם? אפשר להוסיף שם, תאריך או מספר מזהה.",
    insufficient_evidence:esc(evidenceHelp(data,selection))
  };
  if(selection?.description||selection?.entries!==undefined){
    if(selection.entries===0&&!selection.links?.length)messages.narrow="לא נמצאו במפה מסמכים לחיפוש בנקודה הזו. אפשר להזיז את הסיכה, להגדיל את הרדיוס או לחפש בכל היישוב.";
    messages.needs_context="כדי לבדוק גם את מסמכי המועצה, אפשר לבחור החלטה או לציין נושא. לשאלה כללית אפשר לחפש בכל היישוב.";
    messages.insufficient_evidence="במסמכים שנבחרו לא נמצא מידע נוסף שאפשר לאמת מעבר לפרטי המפה.";
  }else if(selection?.investigation){
    messages.insufficient_evidence="בחיפוש הנוסף בעמודים שנבחרו לא נמצא מענה שאפשר לאמת. ייתכן שיש מידע נוסף במקורות אחרים.";
  }
  let body="";
  const rows=Array.isArray(data?.results)?data.results:[], used=new Set();
  if(data?.catalog&&["answered","insufficient_evidence"].includes(state))body=catalogAnswer(t.ask,c);
  else if(state==="answered"&&data.map_reading)body=mapAnswer(c,selection,data.map_reading);
  else if(state==="answered"&&data.observation)body=sampleAnswer(c,selection,data.observation);
  else if(state==="answered"&&data.reading)body=publishedAnswer(c,selection,data.reading,query);
  else if(state==="answered") {
    const saved=savedFields(c,selection,data.extracts);
    const parts=saved?.slice()||[];
    // A comparison can include the separately requested public document only
    // when it also includes a dated field from the selected sample.
    const context=saved?.length?null:selection;
    for(const claim of saved?data.statements||[]:[]) {
      if(!Number.isInteger(claim.reference)||claim.reference<1)continue;
      const row=rows[claim.reference-1];
      const links=row&&cited(row,context);
      if(!links||!(claim.text||claim.quote)||!inScope(context,row))continue;
      used.add(row);
      // A source line can also be returned with its field label. Show it once,
      // preserving distinct pages, actions and independently cited decisions.
      if(!row.record&&claim.text&&!claim.actions?.length&&data.statements.some(other=>
        other.text?.length>claim.text.length&&other.text.includes(claim.text)&&
        rows[other.reference-1]?.ident===row.ident&&rows[other.reference-1]?.page===row.page&&
        inScope(context,rows[other.reference-1])))continue;
      const quote=claim.text&&claim.quote&&claim.quote!==claim.text;
      const lines=row.record&&claim.text?claim.text.split("\n"):[claim.text||claim.quote];
      const heading=claim.basis==="image"?"<strong>לפי התמונה שנשמרה</strong>":
        claim.basis==="scan"?"<strong>לפי תעתיק מהעמוד</strong>":
        claim.basis==="decision"?"<strong>לפי תמצית ההחלטה</strong>":
        claim.basis==="summary"?"<strong>לפי תמצית המפרסם שנשמרה</strong>":
        lines.length>1?`<strong>${passage(lines.shift())}</strong>`:
        row.contact&&selection?.directory?"<strong>לפי מדריך המועצה</strong>":"";
      const event=matchedDecision(c,row);
      const later=claim.basis==="decision"&&laterDecision(c,event,t.ask);
      if(later)parts.push(later);
      parts.push(`<div class="answer-finding">${heading}${lines.map(s=>`<p dir="auto">${passage(s)}</p>`).join("")}
        ${row.record&&claim.background?`<details class="finding-conditions"><summary>ההחלטה והסייגים</summary>${claim.background.split("\n").map(s=>`<p dir="auto">${passage(s)}</p>`).join("")}</details>`:""}
        ${decisionContext(c,row,claim.background||claim.text,t.ask,event)}
        ${quote?`<details><summary>${esc(row.title)} · פרטים מהמקור</summary><blockquote dir="auto">${passage(claim.quote)}</blockquote></details>`:
          `<small>${esc(row.title)}</small>`}
        <div class="row">${links}${actions(claim.actions)}</div></div>`);
    }
    if(parts.length){
      const all=used.size===data.statements.length;
      const derived=all&&data.derived?.length?'<div class="answer-finding">'+arithmetic(data.derived)+'</div>':"";
      const notice=data.partial?'<p class="note">'+(["live","spending","execution","completion","permit","area_field","parcel_field",
        "aggregate","measure_field","fee","ballot","funding_source","budget_label","office_conflict","handover","lot_choice","denominator","membership",
        "branch","street_number","postal","access_route","identifiers","common_label","participation","public_form","measurement",
        "separate_forms","registration","occupancy","budget_missing","period_scope","role_spelling",
        "which_item","which_period","missing_date","missing_value","missing_place","missing_party","missing_outcome",
        "missing_terms","unrelated_sources"].includes(data.reason)?esc(evidenceHelp(data)):
        "ייתכן שהמענה חלקי. אפשר לבדוק פרטים נוספים במקורות המצורפים.")+'</p>':"";
      const dated=saved.length?'<p class="note">התמצית מתייחסת למועד שצוין. תוכן הקישור היום עשוי להיות שונה.</p>':"";
      body=`<section class="answer-part"><span class="kicker">${parts.length>1?"מה עולה מהמקורות?":"מה עולה מהמקור?"}</span>${parts.join("")}${derived}${notice}${dated}</section>`;
    }
  }
  if(body&&data.public_only)body+='<p class="note">'+esc(evidenceHelp({reason:"private"}))+'</p>';
  else if(body&&selection&&data.reason==="period_scope")body+=editInCity(c);
  if(!body) {
    const message=state==="answered"?messages.insufficient_evidence:Object.hasOwn(messages,state)?messages[state]:messages.unavailable;
    const seconds=Math.ceil((t.ask.retryAt-Date.now())/1000);
    const time=seconds>0?new Date(t.ask.retryAt).toLocaleTimeString("he-IL"):"";
    const wait=seconds>0?`<span data-retry-at="${t.ask.retryAt}"> אפשר לנסות שוב בשעה <bdi>${time}</bdi> (המתנה של ${seconds===1?"שנייה":seconds+" שניות"}).</span>`:"";
    const edit=["answered","insufficient_evidence","narrow","needs_context","map"].includes(state);
    body=`<section class="ask-state" role="status"><p>${message}${wait}</p><div class="row answer-actions">
      ${state==="access"&&t.layer>1?button("account","החשבון שלי","outline"):""}
      ${edit?`<button type="button" class="outline" data-edit-query>${selection?"עריכת השאלה בבחירה הזו":"עריכת השאלה"}</button>`:""}
      ${managed&&!selection&&edit?button("ask-map",ic("pin")+"בחירת מקום במפה","outline"):
        state==="map"?button("areas",ic("pin")+"חיפוש לפי אזור","outline"):""}
      ${selection&&["narrow","needs_context","insufficient_evidence"].includes(state)&&!data?.observed&&!["private","registration","public_form","aggregate","measure_field"].includes(data?.reason)?
        editInCity(c):""}
      ${data?.reason==="observation_live"&&selection?.topic?(c.maps.get(selection.topic)?.sources||[]).map(key=>c.geo.sources[key])
        .filter(s=>s?.url&&s.as_of===data.observed).map(s=>external(s.url,s.title)).join(""):""}
      ${edit||state==="loading"||state==="access"?"":button("retry-ask","ניסיון נוסף","outline",wait?"disabled":"")}</div></section>`;
  }
  body+=cardQuote(t.ask,c);
  // Use the shared card grid for each run of decisions, preserving source order.
  let decisions="";
  function appendDecisions(){
    if(decisions)body+='<div class="tiles">'+decisions+'</div>';
    decisions="";
  }
  for(const row of rows.filter(r=>!used.has(r))) {
    if(row.kind==="decision") {
      const id=new URL(row.href,location.href).searchParams.get("record");
      if(selection&&!selection.records.includes(id))continue;
      decisions+=tile(c.items.get("record:"+id));
    } else if(inScope(selection,row)&&cited(row)) {
      appendDecisions();
      const excerpt=["catalog","graph_field"].includes(row.status)?"":row.body||row.matched;
      body+=`<section class="answer-part"><strong>${esc(row.title)}</strong>
        ${excerpt?`<details><summary>קטע מהמסמך</summary><blockquote dir="auto">${passage(excerpt)}</blockquote></details>`:""}<div class="row">${cited(row)}</div></section>`;
    }
  }
  appendDecisions();
  if(selection?.description&&!data?.map_reading)body='<section class="answer-part map-summary"><h2>המפה המוצגת</h2><p>'+esc(selection.description)+'</p></section>'+body;
  if(selection?.entries!==undefined&&!data?.map_reading){
    const {records,entries}=selection;
    const summary=records.length===1?"החלטה אחת":records.length+" החלטות שונות";
    const count=summary+(entries!==records.length?" מתוך "+entries+" סימונים":"");
    const tiles=records.map(id=>tile(c.items.get("record:"+id))).join("");
    const group='<section class="map-summary"><h2>'+count+'</h2><p class="note">לפי ההחלטות במפה המקומית. הכיסוי חלקי.</p>'+
      '<div class="tiles">'+tiles+'</div></section>';
    body=managed&&entries?body+`<details class="chapter-row"><summary>${count} באזור שנבחר${ic("down")}</summary>${group}</details>`:
      used.size?body+group:group+body;
  }
  const local=selection?.entries!==undefined?[]:c.search(query).hits.filter(({row,similar})=>
    includesRow(selection,row)&&(!managed||state==="answered"||!similar)).slice(0,3);
  if(state!=="loading"&&local.length&&!(managed&&reviewed)){
    const links='<div class="tiles">'+local.map(h=>tile(h.row)).join("")+"</div>";
    body+=managed&&state==="answered"?`<details class="chapter-row"><summary>עוד בנושא${ic("down")}</summary>${links}</details>`:'<h2>עוד בנושא</h2>'+links;
  }
  if(reviewed&&selection?.investigation&&state==="answered"&&body){
    // An additional search hit is not another reviewed finding. Keep its
    // original text and citations together, separate from the maintained answer.
    body=`<details class="chapter-row"><summary>קטעים מהחיפוש הנוסף בעמודים שנבחרו${ic("down")}</summary>
      <p class="note">אלה התאמות בחיפוש. ייתכן שהקטעים אינם עונים על שאלת ההמשך.</p>${body}</details>`;
  }
  return start+(selection?.investigation?reviewed+body:body+reviewed)+"</article>";
}
