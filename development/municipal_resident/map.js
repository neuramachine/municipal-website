import {evidenceMaps,recordPlaces} from "/progress-timeline/evidence-map.js";
import {$,esc,button,ic,json,reader} from "./catalog.js";
import {external,dataFormat} from "./sources.js";
import {dateLabel} from "/progress-timeline/question-header.js";

// Extra layers belong to the unified map. They are optional context and
// never candidates for automatic source attribution or a proximity result.
export function explorationLayers(M,center){
  const groups=[
    ['תכנון ובנייה',[
      [240870,'lyrplanroads','כבישים בתכנון'],[240871,'lyrplanaddr','כתובות בתכנון'],
      [248131,'layer_248131','תכניות · נקודות'],[248132,'layer_248132','תכניות · קווים'],
      [248133,'layer_248133','תכניות · שטחים'],[240040,'layer_240040','תהליכי קדסטר'],
      [263691,'cancel_parcel','חלקות מבוטלות · מידע חלקי'],[143,'economylots_v2','מגרשי תעשייה'],
      [200557,'matara_mitham','מתחמים במחיר מפוקח'],[200558,'matara_mig','מגרשים במחיר מפוקח'],
      [250253,'mapi_orto_2026','מפתח תאריכי צילום · 2026'],
      [357,'retzefgvulot','רצף גבולות תב״ע · רמ״י'],[350,'agriparcels','חלקות חקלאיות']]],
    ['גבולות ואוכלוסייה',[[121,'clusterregion','אשכולות רשויות מקומיות']]],
    ['תחבורה',[[245863,'ROUNDABOUT','מעגלי תנועה'],[245865,'TRAFFIC_LIGHT_JNCTN','צמתים מרומזרים'],
      [60,'shvilim_allr','שבילים'],[405,'ravkav','עמדות טעינה רב קו'],[228305,'gasstations','תחנות דלק']]],
    ['שירותי בריאות',[[253176,'clinics_and_medical_services','מרפאות לפי קופה'],[253177,'layer_253177','בתי מרקחת בהסדר'],
      [104,'pharmacies','בתי מרקחת'],[99,'yad_sarah','סניפי יד שרה']]],
    ['שירותים לציבור',[[443,'glass_recylce_stands','זכוכית · פח סגול'],[444,'kartoniot','קרטוניות'],
      [200718,'orange_trash','אריזות · פח כתום'],[229423,'taagidim_maim','תאגידי מים וביוב'],
      [200710,'post_israel','סניפי דואר ישראל'],[197,'govinfostand','עמדות לקבלת שירותי ממשלה'],
      [2,'banks','סניפי בנקים'],[148,'atm','כספומטים'],[435,'shil','תחנות שי״ל · שירות ייעוץ לאזרח']]],
    ['נחלים וניקוז',[[227366,'layer_227366','רשויות ניקוז ונחלים'],[227195,'hydrostations','תחנות הידרומטריות']]],
    ['טבע ומורשת',[[239769,'DIVUCHIM2025','מרשם פליטות לסביבה · 2025'],[251076,'cont_soils','רשומות קרקע · כולל חשד בבדיקה'],
      [223980,'layer_223980','אזורי בדיקות קרקע לתכנון ובנייה'],[275,'sviva_nitur_air','תחנות ניטור אוויר'],
      [226187,'layer_226187','שמורות יער'],[150,'atarei_ratag','אתרי רשות הטבע והגנים'],
      [19,'atractions','אטרקציות'],[457,'fieldschool','בתי ספר שדה']]]
  ];
  return [...M.nationalLayers,...groups.flatMap(([group,rows])=>rows.map(([id,alias,label_he])=>({
    group,label_he,id:'national-'+id,number:String(id),national:true,aliases:[alias],govmap_layers:[id]
  })))].map(row=>{
    const layer={...row};
    if(["253176","253177","227366"].includes(row.number)){
      // GovMap exposes these layers in its portal, but the embedded viewer
      // cannot confirm them. Keep them searchable without a false "on" state.
      layer.portal=center?M.pointURL(center,[row.number],8):"https://www.govmap.gov.il/?lay="+row.number;
    }
    return layer;
  });
}


// These relationships already belong to the published edition. Recheck
// every member before counting a place or showing a financial connection.
export function storyPlaces(c,key){
  const g=c.geo,story=g.map_stories?.[key],atlas=g.decision_places;
  if(!story||["needs_review","overview","orientation","interest"].includes(story.mode)||story.orientation||
     story.sources?.some(s=>!c.data.source_copies[s.sha]))return [];
  const map=story.mode==="map"?c.maps.get(story.id):null;
  if(story.mode==="map"&&(!map||map.choices?.length))return [];
  const links=map?.features?.map(id=>["",id])||story.places||[], places=new Map();
  for(const [record,id] of links){
    const mention=record&&atlas.records[record]?.find(p=>p.site_id===id);
    if(record&&(!mention||mention.orientation_only||mention.fallback||mention.context_for))return [];
    const item=record?atlas.objects[mention.object]:g.features[id];
    const geo=item?.geometry;
    if(!geo?.wkts?.length||geo.crs!==2039||geo.bounds?.length!==4||!geo.bounds.every(Number.isFinite))return [];
    const name=story.labels?.[id]||mention?.name||item.name_he;
    places.set(id,{...item,id,name,kind:mention?.kind||item.kind,
      url:mention?.source_url||item.source_url||g.sources[item.source]?.url,
      note:story.note||map?.limit||mention?.limit||item.limit_he});
  }
  return [...places.values()];
}

// A shared vote can cover unrelated projects. Only a reviewed question
// for this specific financial case can identify a place on its map.
export function financePlaces(c,fund){
  const sites=new Map();
  for(const id of fund.questions||[]){
    const key="question:"+id,row=c.items.get(key),story=c.geo.map_stories?.[key];
    if(!row||row.detail?.awaiting_source_review||!["reviewed","map","reference"].includes(story?.mode))continue;
    const places=storyPlaces(c,key);
    const belongs=story.places?.some(([record])=>fund.records.some(([id])=>id===record));
    const endpoint=fund.transfer?.some(([,question])=>question===id);
    if(story.mode==="reference"&&(places.length!==1||!(belongs||endpoint)))continue;
    for(const place of places){
      const signature=JSON.stringify(place.geometry.wkts);
      if(!sites.has(signature))sites.set(signature,{...place,question:key});
    }
  }
  return [...sites.values()];
}

function mapChoice(label,detail,action){
  const b=document.createElement('button');
  b.type='button';b.className='choice';
  b.innerHTML=ic('pin')+'<span>'+esc(label)+(detail?'<small>'+esc(detail)+'</small>':'')+'</span>'+ic('arrow');
  b.onclick=action;
  return b;
}


const referenceDates=new Map([
  ["retrieval_only","מועד בדיקת המקור"],["retrieval_date","מועד בדיקת המקור"],
  ["resource_modified","עדכון הקובץ"],["resource_updated","עדכון הקובץ"],
  ["data_version","גרסת הנתונים"],["layer_update","עדכון השכבה"],["undated_signature","ללא מועד חתימה"]
]);
export const stageDate=e=>[referenceDates.get(e.date_role)||dateLabel(e.date_role),e.undatedLabel||e.display_date]
  .filter(Boolean).join(" · ")||"ללא מועד";
function sourceLink(c,sha,page,label){
  const doc=c.data.source_copies[sha];
  if(!sha||!doc||doc!=="doc-"+sha.slice(0,20))return;
  return {label,href:new URL("/context-api/corpus-source/"+doc+(page?"#page="+page:""),reader).href};
}

function stageOptions(c,stages,stage,current,body,go){
  const issue=stages[0].issue;
  const panel=document.createElement("div");
  panel.className="stage-pair";
  const selects=["שלב א׳","שלב ב׳"].map((name,i)=>{
    const label=document.createElement("label"),s=document.createElement("select");
    s.id=i?"compare-to":"compare-from";
    for(const e of stages){
      const status=c.geo.map_stories["stage:"+e.id];
      const suffix=!status||["overview","needs_review"].includes(status.mode)?" · ללא סימון":"";
      s.add(new Option([stageDate(e),e.heading].join(" · ")+suffix,e.id));
    }
    // Native selects clip long stage names. Keep the native picker and wrap
    // its selected text in the same grid cell, out of the accessibility tree.
    const value=document.createElement("span");
    value.className="stage-value";value.setAttribute("aria-hidden","true");
    label.append(name,s,value);panel.append(label);
    return s;
  });
  const selected=stages.findIndex(e=>e.id===stage);
  const eligible=stages.filter(e=>datedStage(e)&&storyPlaces(c,"stage:"+e.id).length);
  const second=stages[selected]||eligible.at(-1)||stages.at(-1);
  const first=eligible.findLast(e=>e.observed<second.observed)||eligible.find(e=>e!==second)||
    stages.find(e=>e!==second);
  const pair=current.pair||[first,second].sort((a,b)=>stages.indexOf(a)-stages.indexOf(b));
  const feedback=document.createElement("p"),apply=document.createElement("button");
  apply.type="button";apply.id="compare-stages";apply.className="soft";apply.textContent="הצגת שני השלבים במפה";
  const preview=()=>{
    for(const s of selects)s.nextElementSibling.textContent=s.selectedOptions[0].textContent;
    const [a,b]=selects.map(s=>stages[s.selectedIndex]);
    const dates=a!==b&&datedStage(a)&&datedStage(b);
    apply.disabled=a===b;
    feedback.textContent=a===b?"בחרו שני שלבים שונים.":dates?
      "המועדים מתייחסים לשלבים המתועדים. הבדל בסימון אינו מעיד לבדו על שינוי בשטח.":
      "באחד השלבים אין מועד לאירוע עצמו. תאריך בדיקת מקור אינו תאריך ביצוע.";
  };
  selects.forEach((s,i)=>{s.value=pair[i].id;s.onchange=preview;});
  apply.onclick=()=>go({key:"project:"+issue,layer:2,big:true,moment:selects[1].selectedIndex,compare:selects[0].value});
  feedback.setAttribute("role","status");
  panel.append(feedback,apply);preview();
  body.append(panel);
  if(!current.pair)return;
  for(const [i,e] of current.pair.entries()){
    const title=(i?"ב׳":"א׳")+" · "+stageDate(e)+" · "+e.heading;
    const b=mapChoice(title,e.body,()=>go({key:"project:"+issue,layer:2,moment:stages.indexOf(e),big:true}));
    b.dataset.singleStage=e.id;body.append(b);
    const href=sourceLink(c,e.source?.sha,e.pages?.[0],e.source_title||"מסמך המקור");
    if(href)body.insertAdjacentHTML("beforeend",external(href.href,href.label));
  }
}

// Keep the dates as published. Do not turn a registry lookup into a
// construction milestone. Undated sources can still be inspected manually.
export const datedStage=e=>!e.undatedLabel&&/^\d{4}-\d{2}-\d{2}$/.test(e.observed)&&
  !referenceDates.has(e.date_role);

function stageComparison(c,info,first,second,evidence){
  const M=window.MunicipalMapFocus;
  if(!first||!second||first===second||first.issue!==second.issue||info.row.kind!=="project"||
     first.issue!==info.row.id)return;
  const pair=[first,second],sites=new Map(),copies=[],present=[];
  evidence.setPack(c.geo);
  for(const [i,e] of pair.entries()){
    const key="stage:"+e.id,story=c.geo.map_stories[key];
    const copy=sourceLink(c,e.source?.sha,e.pages?.[0],(i?"ב׳":"א׳")+" · "+stageDate(e)+" · "+e.heading);
    if(!copy)return;
    copies.push(copy);
    const view=evidence.composed(key);
    const features=story?.mode==="map"&&c.maps.has(story.id)?placesFor(c,{mapped:c.maps.get(story.id)},null):
      view&&!view.overview?view.features:[];
    present.push(features.length);
    for(const f of features){
      const signature=JSON.stringify(f.geometry.wkts);
      const entry=sites.get(signature)||{...f,bits:0,limits:new Set(),role_links:[]};
      entry.bits|=1<<i;
      if(f.limit_he)entry.limits.add(f.limit_he);
      if(f.orientation_only)entry.limits.add("סימון להתמצאות בלבד.");
      entry.role_links.push(copy,...(f.role_links||[]));
      sites.set(signature,entry);
    }
  }
  const shared=[...sites.values()].filter(s=>s.bits===3).length;
  const base=!sites.size?"אין סימון מאומת לאף אחד מהשלבים. מוצגת מפת היישוב בלבד.":
    !present[0]||!present[1]?"יש סימון רק לשלב "+(present[0]?"א׳":"ב׳")+". לשלב האחר אין מיקום מאומת.":
    shared===sites.size?"אותם סימונים בשני השלבים.":shared?(shared===1?"סימון אחד משותף. ":shared+" סימונים משותפים. ")+"השאר מתועדים בשלב אחד בלבד.":
    "הסימונים בשני השלבים שונים.";
  const note=[base,"הסימון מתאר את התיעוד בכל שלב. אין להסיק ממנו על ביצוע בשטח."].join(" ");
  const labels=["","א׳","ב׳","א׳ + ב׳"],colors=["","#277284","#a45122","#645089"];
  const features=[...sites.values()].map(f=>({...f,name_he:labels[f.bits]+" · "+f.name_he,
    limit_he:[...f.limits].join(" "),map_symbol:f.map_symbol||M.placeSymbol(f.kind)}));
  if(!features.length)features.push({id:c.city,kind:"municipality",name_he:c.name,geometry:c.geo.local_map.municipality_area.geometry});
  const places=features.map(f=>({...f,features:[f]}));
  const focus=M.reviewed(places,{places,municipality_overview:{name_he:c.name}});
  const title="א׳ · "+stageDate(first)+"   /   ב׳ · "+stageDate(second);
  for(const shape of focus.shapes){
    const item=sites.get(JSON.stringify(shape.wkts));
    if(item)shape.color=shape.comparison_color=colors[item.bits];
  }
  Object.assign(focus,{kind:"resident-question",story_comparison:true,town_only:!sites.size,question_layer_mode:"curated",
    note_he:note,map_notices:[title,base],story_sources:copies,camera_key:c.city+"/pair/"+first.id+"/"+second.id});
  return {...layerSelection(c,info,features,focus,[],[],title,note,!sites.size,false),pair};
}

// Switch documents through the Reader's actual navigation so browser
// history, sharing, citations and the selected date all change together.
function exploreMaps(c,info,stage,current,body,go,send,local){
  const {focus,rows,tab,imagery}=current;
  const {groups=[],overlaps={}}=c.geo.map_guides||{};
  const key=info.row?.kind+':'+info.row?.id;
  const event=c.data.events[stage];
  const issue=event?.issue||info.issue?.id;
  const mid=info.mapped?.id;
  const relevant=groups.filter(group=>group.items.includes(key)||group.maps.includes(mid)||
    issue&&group.items.includes('project:'+issue));
  const heading=t=>body.append(Object.assign(document.createElement('h3'),{textContent:t}));
  const note=t=>body.append(Object.assign(document.createElement('p'),{textContent:t}));
  const jump=(key,moment)=>go({key,layer:Number.isInteger(moment)?2:1,moment,big:true});
  const stages=c.stages.get(issue)||[];
  const title=e=>[e.display_date,e.heading].filter(Boolean).join(' · ');
  if(event&&!current.pair){
    heading(title(event));
    note(event.body);
  }
  if(info.row?.fund){
    const fund=info.row.fund;
    heading(fund.amount+" · "+fund.status);
    note(fund.summary);
    if(fund.transfer)note(fund.transfer.map(([name])=>name).join(" ← "));
    note(fund.gap);
    body.append(mapChoice("פירוט התקציב והמקורות",fund.title,()=>go({key,layer:2})));
    for(const id of fund.projects){
      const row=c.items.get("project:"+id);
      if(row)body.append(mapChoice(row.title,"ציר הזמן של הפרויקט",()=>jump("project:"+id)));
    }
  }
  if(info.answer&&!stage){
    const cited=new Set(info.answer.parts.filter(p=>p.kind!=="record_request").flatMap(p=>p.refs||[]));
    const documents=document.createElement("details");
    for(const id of cited){
      const e=c.data.events[id];
      if(!e||e.record||!c.data.source_copies[e.source?.sha]||!c.items.has("project:"+e.issue)||
         !storyPlaces(c,"stage:"+id).length)continue;
      const i=c.stages.get(e.issue).indexOf(e);
      if(i>=0)documents.append(mapChoice(e.heading,stageDate(e),()=>jump("project:"+e.issue,i)));
    }
    if(documents.children.length){
      documents.insertAdjacentHTML("afterbegin","<summary>מסמכים עם מיקום שנזכרו בתשובה · "+documents.children.length+"</summary>");
      body.append(documents);
    }
  }
  if(stages.length>1&&c.items.has('project:'+issue)){
    heading('השוואת שני שלבים בציר הזמן');
    stageOptions(c,stages,stage,current,body,go);
    heading('מקומות לאורך ציר הזמן');
    note('בחירת שלב פותחת את המפה והמקור שלו. מיקום משלב אחר אינו בהכרח מקום העבודות.');
    if(current.projectContext&&!current.pair){
      const b=mapChoice(current.showingContext?"חזרה למפת השלב":"הצגת מיקום הפרויקט ברקע",
        "המיקום משותף להחלטות בפרויקט. לשלב הנבחר אין מיקום מאומת משלו.",()=>{
          go({context:!current.showingContext});
        });
      b.dataset.projectMap=issue;
      body.append(b);
    }
    const details=document.createElement('details');
    details.innerHTML='<summary>כל השלבים · '+stages.length+'</summary>';
    details.open=stages.length<=6;
    stages.forEach((e,i)=>{
      const story=c.geo.map_stories['stage:'+e.id];
      const label=story?.mode==='overview'?'התמצאות ביישוב':!story||story.mode==='needs_review'?
        'אין מיקום מאומת':story.orientation||story.mode==='orientation'?'להתמצאות בלבד':'מפת השלב';
      const b=mapChoice(title(e),stage===e.id?'שלב נבחר · '+label:label,()=>jump('project:'+issue,i));
      b.disabled=stage===e.id;
      b.dataset.stage=e.id;
      details.append(b);
    });
    body.append(details);
  }
  const overlap=overlaps[mid];
  if(overlap){
    heading('החלק המשותף לשתי המפות');
    note('ביחד, המגרשים מכסים '+overlap.percent+'% משטח תא התכנון. שיעור החפיפה מתוך כל מגרש מופיע בנפרד.');
    for(const part of overlap.portions){
      const f=c.geo.features[part.site];
      const button=mapChoice(f.name_he,'חפיפה של '+part.percent+'% משטח המגרש',()=>{
        current.overlap=current.overlap===part?null:part;
        for(const row of body.querySelectorAll('[data-overlap]'))row.setAttribute('aria-pressed',String(current.overlap?.site===row.dataset.overlap));
        send();
      });
      button.dataset.overlap=part.site;
      button.setAttribute('aria-pressed',String(current.overlap===part));
      body.append(button);
    }
  }
  const mapIds=new Set();
  for(const map of c.geo.questions)if(map.story_question&&map.story_question===info.answer?.id)mapIds.add(map.id);
  const layers=new Set();
  for(const guide of relevant){
    heading(guide.title);
    for(const id of guide.maps)mapIds.add(id);
    for(const id of guide.layers)layers.add(id);
    const more=document.createElement("details");
    more.innerHTML="<summary>נושאים ומקורות קשורים</summary>";
    for(const item of guide.items){
      const row=c.items.get(item);
      if(item!==key&&row&&!row.detail?.awaiting_source_review)
        more.append(mapChoice(row.title,'פתיחת הנושא והמקורות',()=>jump(item)));
    }
    if(more.children.length>1)body.append(more);
  }
  if(mid&&info.mapped.answer)note(info.mapped.answer);
  for(const id of mapIds){
    const row=c.items.get('map-question:'+id);
    const m=c.maps.get(id);
    if(id===mid||!row||!m||row.detail?.awaiting_source_review||!m.features?.length||
      !m.features.every(k=>c.geo.features[k]?.geometry?.wkts?.length))continue;
    const b=mapChoice(m.title,m.answer,()=>jump('map-question:'+id));
    b.dataset.relatedMap=id;
    body.append(b);
  }
  if(!local&&imagery){
    heading('השוואת תצלומי אוויר');
    const years=document.createElement('div');
    years.className='row';
    for(const [id,label] of [[0,'רחובות'],[1,'סדרת הצילום האחרונה'],[42,'2023'],[43,'2022'],[41,'2021'],[39,'2019']]){
      const b=document.createElement('button');
      b.className='soft';b.type='button';b.textContent=label;b.dataset.year=id;
      b.setAttribute('aria-pressed',String((imagery.checked?tab.aerialYear||1:0)===id));
      b.onclick=()=>{tab.aerialYear=id;imagery.checked=!!id;send(true);};
      years.append(b);
    }
    body.append(years);
    note('השנה מציינת את סדרת הצילום. הכיסוי משתנה בין אזורים. התצלום לבדו אינו מעיד על היתר או על פתיחה לציבור.');
    const center=focus.center;
    if(Number.isFinite(center?.x)&&Number.isFinite(center.y)){
      const link=document.createElement('div');
      link.innerHTML=external(window.MunicipalMapFocus.pointURL(center,['250253'],10),'בדיקת תאריך הצילום במרכז המפה · מפתח 2026 ב־GovMap');
      body.append(link);
    }
  }
  if(local)note('תצלומים ושכבות מקוונות זמינים ב־GovMap בלבד.');
  else{
    heading('שכבות להשוואה');
    note('שכבות חיצוניות עשויות להשתנות. קרבה אינה מעידה על השפעה, סיכון, נגישות או זמינות בפועל.');
    const list=document.createElement('details');
    list.className='map-comparison';
    list.innerHTML='<summary>שכבות נוספות ב־GovMap</summary><input type="search" placeholder="שם שכבה או מספר" aria-label="חיפוש בשכבות הנוספות"><small role="status"></small>';
    const filter=list.querySelector("input"),count=list.querySelector("small"),entries=[];
    filter.oninput=()=>{
      let total=0;
      const M=window.MunicipalMapFocus;
      for(const {row,element} of entries){
        element.hidden=!M.mapMatches(filter.value,[row.group,row.label_he,row.number,...row.aliases]);
        if(!element.hidden)total++;
      }
      count.textContent=total?"שכבות נוספות · "+total:"אין התאמה. נסו שם קצר יותר או מספר שכבה.";
    };
    const suggested=document.createElement('div');suggested.className='row';
    for(const row of rows.filter(x=>x.national)){
      const b=document.createElement('button');
      b.type='button';b.className='soft';b.dataset.overlay=row.number;
      const status=current.menu.querySelector('[data-national="'+row.number+'"]')?.querySelector('span')?.textContent;
      b.textContent=row.label_he+(row.checked&&status?' · '+status:'');
      b.title=row.group+" · "+row.number;
      b.setAttribute('aria-pressed',String(!!row.checked));
      b.onclick=()=>{current.menu.querySelector('[data-national="'+row.number+'"]').click();send("close");};
      const parent=layers.has(row.number)?suggested:list;
      const unavailable=["unavailable","unconfirmed"].includes(
        current.menu.querySelector('[data-national="'+row.number+'"]')?.dataset.status);
      const point=focus.center;
      const element=document.createElement("span");
      if(row.portal||point&&unavailable)element.innerHTML=external(row.portal||window.MunicipalMapFocus.pointURL(point,[row.number],8),
        row.label_he+" · בדיקה ישירה ב־GovMap");
      if(!element.childElementCount||row.checked)element.append(b);
      parent.append(element);
      if(parent===list)entries.push({row,element});
    }
    filter.oninput();
    body.append(suggested,list);
  }
}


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
    const groups=(info.ids||[]).map(id=>recordPlaces(g,id).filter(p=>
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


// A case amount is presented once. Its associated questions are context,
// never a geographic allocation of the money or proof that it was paid.
function investment(c,info){
  const M=window.MunicipalMapFocus,fund=info.row.fund;
  const features=financePlaces(c,fund).map(p=>{
    const question=c.items.get(p.question);
    return {id:p.id,name_he:p.name,geometry:p.geometry,kind:p.kind,limit_he:p.note,source_url:p.url,
      map_symbol:M.placeSymbol(p.kind,p.map_symbol||p.symbol),
      role_links:[{label:question.title,href:c.extended(question)}]};
  });
  const overview=!features.length;
  if(overview)features.push({id:c.city,kind:"municipality",name_he:c.name,geometry:c.geo.local_map.municipality_area.geometry});
  const places=features.map(f=>({...f,features:[f]}));
  const focus=M.reviewed(places,{places,municipality_overview:{name_he:c.name}});
  const note=overview?"למקרה הזה אין אתר מאומת במפה. מוצג תחום היישוב להתמצאות.":
    "הסימונים קשורים לשאלות על התקציב. הסכום מתייחס למקרה כולו ואינו מעיד על תשלום בכל אתר.";
  const copies=fund.steps.flatMap(([title,,refs])=>refs.map(([name,sha,page])=>
    sourceLink(c,sha,page,title+" · "+name+(page?" · עמ׳ "+page:"")))).filter(Boolean);
  Object.assign(focus,{kind:"resident-question",question_layer_mode:"curated",town_only:overview,story_comparison:true,
    note_he:note,map_notices:[fund.amount+" · "+fund.status,note],story_sources:copies,camera_key:c.city+"/finance/"+fund.id});
  if(!overview)focus.shapes.forEach((s,i)=>s.color=s.comparison_color=["#277284","#a45122","#645089"][i%3]);
  return layerSelection(c,info,features,focus,[],[],fund.title,note,overview,false);
}

function selection(c,info,zone,evidence,stage) {
  if(info.row?.fund&&!stage&&!zone)return investment(c,info);
  const keyOfStory=stage?"stage:"+stage:info.row?.kind+":"+info.row?.id;
  const story=c.geo.map_stories?.[keyOfStory];
  if(story&&!zone&&(!info.mapped||story.mode!=="map")&&(!info.record||stage||story.mode==="needs_review")){
    evidence.setPack(c.geo);
    const view=evidence.composed(keyOfStory);
    if(view)return layerSelection(c,info,view.features,view.focus,view.record_ids,view.layers,
      view.title,view.focus.note_he,view.overview,view.approximate);
  }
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
  if(info.record&&!stage&&!overview) {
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
  focus.camera_key=stage?c.city+"/"+keyOfStory:key;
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
  const notices=[story?.date&&"מועד בתיעוד · "+story.date,
    story?.background_title&&"מפת רקע · "+story.background_title,
    ...(info.record&&!stage?records.map(id=>atlas.decisions[id]?.note):[info.mapped?.limit]),
    ...features.map(f=>atlas.site_notices?.[f.id])].filter(Boolean);
  focus.map_notices=[...new Set(notices.length?notices:note?[note]:[])];
  return layerSelection(c,info,features,focus,records,info.mapped?.layers,title,note,overview,approximate);
}

function layerSelection(c,info,features,focus,records,layers,title,note,overview,approximate) {
  const M=window.MunicipalMapFocus;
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
  // Do not cover a comparison or an explicitly selected background with
  // another planning overlay. Residents can still turn it on themselves.
  guidance.defaults=new Set(focus.story_context||focus.story_comparison?
    []:guidance.suggestions.slice(0,2));
  guidance.anchors=sites.filter(s=>s.shape?.type==="point"&&M.suggestNationalLayers([s]).profile===guidance.profile)
    .flatMap(s=>s.shape.wkts);
  const options=M.localLayers(c.geo.local_map,records,focus,layers);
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
    const response=await fetch("/context-api/map-object?"+new URLSearchParams(params),
      {signal:AbortSignal.any([signal,AbortSignal.timeout(18000)]),cache:"no-store"});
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
      ${item.archive_as_of?`<p>מועד המקור · <bdi>${esc(item.archive_as_of)}</bdi></p>`:""}
      ${Number.isFinite(item.distance_m)&&item.distance_m>0?`<p>כ־${Math.round(item.distance_m)} מ׳ בקו אווירי מהנקודה</p>`:""}
      <dl>${item.fields.filter(f=>f.value!==item.name).map(f=>
        `<dt>${esc(f.label)}</dt><dd>${external(f.value,"לפרטים באתר המקור")||esc(f.value)}</dd>`).join("")}</dl>
      ${item.health_layer?"<p>המיקום לפי הארכיון. יש לוודא כתובת ופעילות מול נותן השירות.</p>":""}
      ${external(item.source_url||item.archive_url,item.source_url?"לשכבה ב־GovMap":
        ["למקור בארכיון",dataFormat(item.archive_url)].filter(Boolean).join(" · "))}</article>`).join("");
    if(date)box.insertAdjacentHTML("afterbegin","<p>מידע שמור מהארכיון · "+new Date(date*1000).toLocaleDateString("he-IL")+"</p>");
    if(!data.matches.length)box.insertAdjacentHTML("beforeend","<p>לא נמצאו פרטים נוספים בבדיקה הזו. ייתכן שהכיסוי חלקי.</p>");
    if(data.limited)box.insertAdjacentHTML("beforeend","<p>המידע חלקי. ייתכנו פרטים נוספים באתר GovMap.</p>");
  } catch {
    if(signal.aborted)return;
    box.textContent=parcel?"לא ניתן לאמת את גבולות החלקות לפי עותק המקור.":"פרטי השכבה אינם זמינים כרגע. אפשר לבדוק את הנקודה ב־GovMap.";
    const retry=document.createElement("button");
    retry.type="button";retry.className="tiny outline";retry.textContent="ניסיון נוסף";
    retry.onclick=()=>{if(!signal.aborted){box.remove();inspectLayer(container,params,signal);}};
    box.append(retry);
  }
}

// Use the point service's specialised responses for planning, cadastre,
// drainage etc. Only the remaining point layers return a list of matches.
export function inspectLayers(body,point,ids,level,resolution,signal,lot=false,extras=false){
  const M=window.MunicipalMapFocus,{x,y}=point;
  const rest=new Set(ids),options={signal,govmapRequests:{},compare:!lot};
  const lotLayer=ids.some(id=>["11","14"].includes(id));
  rest.delete("11");rest.delete("14");
  for(const [kind,group] of [["planning",["15","21","203"]],["authority",M.jurisdictionLayers],
    ["census",["13"]],["tender",M.tenderLayers],["nature",M.natureLayers],["drainage",M.drainageLayers],
    ["transport",M.transportLayers],["canopy",[]]]) {
    const selected=group.filter(id=>ids.includes(id));
    for(const id of selected)rest.delete(id);
    if(selected.length||extras&&(kind==="transport"||kind==="canopy")||kind==="planning"&&(lot||lotLayer))
      body.append(M.pointCheck(point,{...options,kind,expand:!!selected.length,...(selected.length?{[kind]:selected}:{})}));
  }
  if(rest.size>10)body.insertAdjacentHTML("beforeend","<p>נבחרו יותר מעשר שכבות נוספות. אפשר לצמצם את הבחירה או לבדוק את כולן ב־GovMap.</p>");
  else if(rest.size)inspectLayer(body,{x,y,level,resolution,layers:[...rest].join(",")},signal);
  if(lot||lotLayer)body.append(M.lotComparison(point));
}

export function makeMap(c,openInfo,go,pickPoint) {
  const M=window.MunicipalMapFocus;
  const frame=$("#map"), status=$("#mapstatus"), toggle=$("#provider"), tools=$("#map-tools");
  const drawer=$("#layers"),panel=$("#layer-panel"),quick=$("#quick-layers"),aerial=$("#imagery");
  const canvas=$("#map-canvas"),infoButton=$("#map-info");
  const evidence=evidenceMaps(document,{},{
    el:tag=>document.createElement(tag),
    recordLink:id=>({href:c.extended(c.items.get("record:"+id))}),
    verifiedCopy:(sha,page)=>c.data.source_copies[sha]?new URL("/context-api/corpus-source/"+c.data.source_copies[sha]+(page?"#page="+page:""),reader).href:""
  });
  let provider,requestId=0,ready=false,current,timer,restore,last,report=[];
  const title=drawer.querySelector("summary");
  title.insertAdjacentHTML("afterbegin",ic("layers"));
  title.insertAdjacentHTML("beforeend",ic("down"));
  infoButton.innerHTML=ic("info");
  infoButton.title=infoButton.ariaLabel="מידע על המפה, שכבות והשוואה";
  function explore(opener){
    const body=document.createElement("div");
    body.className="place-notes";
    const snapshot=current;
    const close=openInfo({opener,title:current.title,icon:"layers",label:"השוואה במפה",body});
    if(!close)return;
    exploreMaps(c,current.info,current.stage,current,body,fields=>{
      close();
      if(current!==snapshot)return;
      if("context" in fields){
        const {tab,stage,info}=snapshot;
        tab.projectContext=fields.context?c.data.events[stage].issue:null;
        delete tab.camera;delete tab.mapLayers;delete tab.manualLayers;
        last=null;
        show(tab,info,null,stage);
      }else go(fields);
    },finish=>{
      if(current!==snapshot)return;
      if(finish)close();
      if(finish!=="close")send();
    },provider.local);
  }
  infoButton.onclick=()=>{
    drawer.open=false;
    const body=document.createElement("div");
    body.className="place-notes";
    body.innerHTML=`<p>${provider.local?"מפה מקומית · OpenLayers ו־OpenStreetMap. הכיסוי המקומי חלקי.":"GovMap · המרכז למיפוי ישראל."}</p>
      <p>${pickPoint?"לחצו במקום פנוי כדי לבחור נקודה חדשה ולראות מה יש בסביבה. ":""}לחצו על סימון כדי לראות מה הוא מייצג ומאיפה הגיע המידע. שכבות הרקע מציגות את הסביבה ואינן מעידות על קשר להחלטה.</p>
      ${current.extraLocations||external(current.focus.map_url,"פתיחת האזור ב־GovMap")}`;
    const more=mapChoice("השוואה במפה","שלבים, שכבות ותצלומי אוויר",()=>{close();explore(infoButton);});
    body.prepend(more);
    const close=openInfo({opener:infoButton,label:"מידע על המפה והשכבות",title:current.title,icon:"info",body,
      description:[...body.querySelectorAll("p")].map(p=>p.textContent).join(" ")});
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
    const tab=current?.tab;
    const canPick=pickPoint&&tab&&frame.getClientRects().length&&[point?.x,point?.y,level].every(Number.isFinite);
    const select=()=>pickPoint(tab,{x:point.x,y:point.y},level,frame);
    if(!reference&&!layerIds.length){
      if(canPick)select();
      return;
    }
    const request=new AbortController(),signal=request.signal;
    const refs=reference?.members||(reference?[reference]:[]);
    const body=document.createElement("div");
    body.className="place-notes";
    const title=refs.length>1?refs.length+" מקומות סמוכים":reference?.name||"השכבות בנקודה שבחרתם";
    const label=refs.length===1&&(reference.match_he||reference.context)||"במפה של "+c.name;
    const marker=refs.length===1&&reference.note?{name:title,note:reference.note,
      labels:(reference.links||[]).map(l=>l.label).filter(Boolean)}:undefined;
    if(!openInfo({opener,title,label,icon:"pin",body,marker,onClose:()=>request.abort()}))return;
    if(canPick)body.append(mapChoice("סימון נקודה כאן","מה יש בסביבה?",select));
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
      const ids=[...new Set(layerIds.map(String))];
      const {x,y}=point;
      // Archived outlines cover a smaller area than the national point layers.
      const bounds=c.geo.local_map.itm_bounds;
      const outside=lot&&bounds?.length&&!M.insideRings(x,y,bounds);
      if(outside)body.insertAdjacentHTML("beforeend",
        '<p class="check">הנקודה מחוץ לתחום הבדיקה של החלקות בארכיון. אפשר לבדוק את החלקה בנקודה הזו לפי נתוני GovMap.</p>');
      else if(lot)inspectLayer(body,{x,y,layer:"parcel_all",shape:lot},signal);
      inspectLayers(body,point,ids,level,resolution,signal,lot,true);
      if(lot)body.insertAdjacentHTML("beforeend",
        `<section><h3>מקורות המיקום</h3><div class="row">${referenceLinks(reference.links)}</div></section>`);
      body.insertAdjacentHTML("beforeend",external(M.pointURL(point,ids),"פתיחת הנקודה ב־GovMap"));
    } else if(!body.textContent.trim())body.innerHTML=`<p>${esc(current.note||"אין מידע נוסף על הסימון.")}</p>`;
  }
  function legend() {
    const {focus,title,note,overview,approximate,where}=current;
    const shapes=focus.shapes.filter(s=>!s.background);
    const label=overview||approximate?"להתמצאות בלבד":focus.decision_mode?"מיקום מתועד":"";
    const showKey=(current.pair||current.info.row?.fund||shapes.length>1)&&shapes.some(s=>s.comparison_color);
    const colored=(s,text)=>`<span class="swatch" style="color:${esc(s.comparison_color||s.color||"#526a80")}"></span><strong>${esc(text)}</strong>`;
    const legend=showKey?shapes.map(s=>`<span class="map-key">${colored(s,s.label_he)}</span>`).join(""):
      colored(shapes[0]||{},title)+(label?`<span class="precision">${label}</span>`:"");
    const all=shapes.flatMap(s=>s.reference?.links||[]);
    const details=shapes.map(s=>{
      const r=s.reference||{};
      const links=(r.links||[]).filter(l=>!dataFormat(l.href)&&!focus.story_sources?.some(x=>x.href===l.href));
      const name=shapes.length>1||s.label_he!==title?colored(s,s.label_he):"";
      const repeated=shapes.length===1&&r.note&&[note,where].some(text=>text?.includes(r.note));
      const noteText=r.note&&!repeated&&r.note!==note&&r.note!==where?r.note:"";
      return `${name||noteText?"<p>"+name+esc(noteText)+"</p>":""}
        ${links.length?`<div class="row">${referenceLinks(links)}</div>`:""}`;
    }).join("");
    const sources=focus.story_sources||[];
    $("#limits").hidden=!showKey&&!sources.length;
    const detailsUrl=all.some(link=>link.href===focus.map_url)?"":focus.map_url;
    const locationDetails=`${where?"<p>"+esc(where)+"</p>":""}
      ${!note||where===note?"":"<p>"+esc(note)+"</p>"}
      ${sources.length?`<section><h3>מקורות הנושא</h3><div class="row">${current.pair?sources.map(s=>referenceLinks([s])).join(""):referenceLinks(sources)}</div></section>`:""}
      ${details}<div class="row">${referenceLinks(all.filter(l=>dataFormat(l.href)))}
      ${external(detailsUrl,"פתיחת האזור ב־GovMap")}</div>`;
    // Keep single-place sources accessible without adding a footer that
    // would change the common map height between the home and Reader tabs.
    current.extraLocations=$("#limits").hidden?locationDetails:"";
    $("#limits").innerHTML=`<div class="legend" title="${esc(title)}">${legend}</div>
      <button type="button" aria-haspopup="dialog" aria-controls="panel">מקומות ומקורות ${ic("arrow")}</button>`;
    const opener=$("#limits button");
    opener.onclick=()=>{
      const body=document.createElement("div");
      body.className="place-notes";
      body.innerHTML=locationDetails;
      openInfo({opener,icon:"areas",label:"מקומות ומקורות",title,body});
    };
    const warning=$("#map-warning");
    warning.hidden=!focus.map_notices.length;
    warning.textContent=focus.map_notices.join(" ");
    const {info,stage}=current;
    const groups=c.geo.map_guides?.groups||[];
    const history=go&&info.issue&&c.stages.get(info.issue.id);
    if(go&&(stage||info.row?.fund||current.tab.big&&history?.length>1||groups.some(g=>g.items.includes(info.row?.kind+":"+info.row?.id)||
       g.items.includes("project:"+info.issue?.id)||g.maps.includes(info.mapped?.id)))){
      const compare=document.createElement("button");
      compare.id="map-compare";compare.type="button";compare.className="tiny";
      compare.textContent="השוואה במפה";
      compare.onclick=()=>explore(compare);
      warning.hidden=false;
      warning.prepend(compare," ");
      if(current.projectContext)compare.textContent=current.showingContext?"חזרה למפת השלב":"מפת הפרויקט והשוואה";
      if(current.showingContext)compare.onclick=()=>{
        delete current.tab.projectContext;
        delete current.tab.camera;
        last=null;
        show(current.tab,current.info,null,current.stage);
      };
    }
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
    const national=explorationLayers(M,focus.center);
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
      const text=M.mapText(filter.value);
      let hits=menu.filterLayers(text)+(directory?.filterPlaces(text,true)||0);
      for(const item of local.children){
        item.hidden=!!text&&!M.mapMatches(text,[item.textContent,item.title,item.querySelector("input")?.dataset.layerId]);
        if(!item.hidden)hits++;
      }
      clear.hidden=!!text;
      const result=panel.querySelector('[role="status"]');
      result.hidden=!text;
      result.textContent=hits?"התאמות בשכבות ובמקומות · "+hits:"אין התאמה. נסו שם קצר יותר או מספר שכבה.";
    };
    aerial.onclick=()=>{tab.aerialYear=1;current.imagery.checked=!current.imagery.checked;send();};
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
    const year=imagery?.checked&&!provider.local&&({39:2019,41:2021,43:2022,42:2023})[current.tab.aerialYear];
    const label=imagery?.checked?"מפה רגילה":"תצלום אוויר";
    let summary=$("#comparison-status");
    if(!summary){
      summary=document.createElement("div");summary.id="comparison-status";
      summary.className="row";summary.setAttribute("role","status");
      $("#map-tools").append(summary);
    }
    summary.replaceChildren();
    const reset=(text,action)=>{
      const b=document.createElement("button");
      b.type="button";b.className="tiny";b.textContent=text+" ×";b.onclick=action;
      summary.append(b);
    };
    if(current.pair)reset("סיום השוואת השלבים",()=>go({key:current.tab.key,layer:2,big:true,moment:current.tab.moment}));
    if(year)reset("סדרת צילום "+year,()=>aerial.click());
    if(current.overlap)reset("חפיפה · "+c.geo.features[current.overlap.site].name_he+" · "+current.overlap.percent+"%",
      ()=>{current.overlap=null;send();});
    summary.hidden=!summary.childElementCount;
    aerial.innerHTML=ic(imagery?.checked?"areas":"photo");
    aerial.title=label;aerial.setAttribute("aria-label",label);
  }

  function pending() {
    status.textContent="טוענים את המפה…";
    // A history change supersedes the old camera synchronously. The viewer
    // still reports its previous render until it receives the new request.
    frame.style.visibility="hidden";
    frame.inert=true;frame.parentElement.classList.add("loading");
    clearTimeout(timer);
    if(!ready)timer=setTimeout(waitForMap,19000);
  }
  function waitForMap(){
    if(provider.local)return failed();
    status.textContent="ממתינים ל־GovMap…";
  }
  function failed() {
    clearTimeout(timer);
    frame.style.visibility="hidden";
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
    if(current.overlap&&!picked){
      const part=current.overlap;
      focus={...focus,shapes:[...focus.shapes.map(s=>({...s,secondary:true})),
        {type:"polygon",wkts:[part.wkt],label_he:"שטח משותף · "+part.percent+"%",color:"#a45122",
          comparison_color:"#a45122",style_key:"intersection-"+part.site}]};
    }
    restore=recenter?tab.camera:null;
    if(recenter)pending();
    provider.send({type:"municipal-map-focus",requestId:++requestId,focus,selection_key:last,recenter,
      decision_places:true,pick_location:!!pickPoint,background:imagery?.checked?tab.aerialYear||1:0,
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
      if(msg.status==="background"&&current?.imagery){
        current.imagery.checked=msg.background===1;
        current.tab.aerialYear=1;
        current.tab.mapLayers=new Set(current.rows.filter(l=>l.checked).map(l=>l.id));
        sync();
      }
      if(msg.status==="ready") { ready=true;send(true); }
      if(msg.status==="starting"){
        // The viewer has retired the old render. Let Chrome paint the next
        // one behind the loading cover while input stays blocked.
        frame.style.visibility="";
        clearTimeout(timer);timer=setTimeout(waitForMap,19000);
      }
      if(msg.status==="rendered"&&msg.requestId===requestId) {
        clearTimeout(timer);
        frame.style.visibility="";
        frame.inert=false;frame.parentElement.classList.remove("loading");
        status.textContent="";
        report=msg.layer_statuses||[];sync();
        if(restore){provider.move(restore);restore=null;}
      }
      if(msg.status==="unavailable")failed();
    });
    frame.contentWindow.location.replace("/govmap-focus.html?layout=inline");
    pending();
  }
  function show(tab,info,zone,stage) {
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
      const next=JSON.stringify([tab.uid,tab.key,tab.zone,tab.topic,tab.browse,stage,tab.big&&tab.compare]);
      if(last===next&&current.tab===tab)return;
      last=next;
      // A stage must not inherit the previous stage's camera or suggested layers.
      if(tab.mapStage!==stage){
        delete tab.aerialYear;
        delete tab.camera;delete tab.mapLayers;delete tab.manualLayers;
        tab.mapStage=stage;
      }
      const story=c.geo.map_stories?.[stage?"stage:"+stage:info.row?.kind+":"+info.row?.id];
      const maps=info.answer&&!info.mapped&&!stage&&!story&&!c.geo.decision_places.interest?.[info.answer.id]?.places?.length?
        c.geo.questions.filter(q=>c.answerMaps.get(q.id)===info.answer):[];
      if(maps.length===1)info={...info,mapped:maps[0]};
      if(story?.mode==="map"){
        const mapped=c.maps.get(story.id);
        const choice=mapped?.choices?.[0];
        info={...info,mapped:choice?{...mapped,features:choice.features,limit:choice.text||mapped.limit}:mapped};
      }
      current={...selection(c,info,zone,evidence,stage),tab,info,stage,where:info.record&&!stage?info.issue.place:""};
      const event=c.data.events[stage];
      if(tab.big&&tab.compare&&stage){
        const other=c.data.events[tab.compare];
        const compared=stageComparison(c,info,other,event,evidence);
        if(compared)Object.assign(current,compared);
      }
      const context=event&&!current.pair&&story?.mode==="overview"&&!event.record&&
        c.geo.map_guides?.backgrounds?.[event.issue];
      if(context?.length&&context.every(id=>c.data.events[id]?.issue===event.issue&&
          c.data.source_copies[c.data.events[id].source?.sha]&&c.geo.map_stories["stage:"+id]?.mode==="decision")){
        current.projectContext=context;
        if(tab.projectContext===event.issue){
          const background=evidence.composed("stage:"+context[0]);
          if(background&&!background.overview){
            const title="רקע מהחלטות הפרויקט · "+background.title;
            const note="לשלב הזה אין מיקום מאומת משלו. מוצג מקום משותף להחלטות הפרויקט בלבד.";
            const focus={...background.focus,camera_key:c.city+"/context/"+event.issue,
              map_notices:[note,event.display_date].filter(Boolean),note_he:note,
              story_sources:context.map(id=>{
                const e=c.data.events[id];
                return {label:e.display_date+" · "+e.heading,href:location.origin+"/context-api/corpus-source/"+
                  c.data.source_copies[e.source.sha]+(e.pages?.length?"#page="+e.pages[0]:"")};
              })};
            Object.assign(current,layerSelection(c,info,background.features,focus,[],[],title,note,false,true),
              {showingContext:true});
          }
        }
      }
      frame.title="מפה · "+current.title;
      report=[];
      if(!provider)start();
      install();send(true);
    }
  return {show,
    retry(){if(provider)provider.retry();else location.reload();}
  };
}
