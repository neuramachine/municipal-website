import {areaPages,featureStory,atPlace,discovery,directoryContent,directoryLabel,navigation,town,listing,fitListing,highlights,topicEntries,topicPicks} from "./directory.js";
import {tracking} from "./tracking.js";
import {identityButton,syncIdentity,openAccount} from "./account.js";
import {investigation,bindMapSize} from "./desk.js";
import {openShare,trackMapMarkers} from "./share.js";
import {alreadyShown,serviceLinks,serviceValue,cardQuestion,chronology,comparison,decisionBrief,eventCitation,milestones,permitNotice} from "./context.js";
import {layers,viewer,mapFormat} from "./layers.js";
import {answerOverview} from "./question-views.js";
import {$,load,json,esc,displayValue,ic,mark,button,keyOf,one,watchSourceLinks} from "./catalog.js";
import {nearby} from "./nearby.js";
import {geography,makeMap,storyPlaces} from "./map.js";
import {sources,cite,external,documentId,zoomPage} from "./sources.js";
import {controls,connectQuestions,reply,answerSelection,ragMode} from "./questions.js";
import {dateLabel} from "/progress-timeline/question-header.js";

let c, refs, views, desk, map, local, tabs=[], active, returnFocus, requests;
const page=$("#page"), panel=$("#panel"), content=$("#panel-body"), story=$("#story");
const infoBody=$("#info-body");
const narrow=matchMedia("(max-width:800px)");
const resetNearbySize=bindMapSize($("#reader-home"),$("#near-expand"));
let popup, follows, guide;
const storageKey="unified.views.1";
const tabLimit=10;
// A history entry can return to a pin or a private answer in the current window.
// Only the opaque view identifier goes into browser history.
const privateViews=new Map();
const topicList=$("#open-topics");
const depth=$("#depth");
const layerOf=t=>t.layer===3?3:t.layer===2?2:1;
const managedReader=location.pathname==="/_account/reader/";
const privateReader=managedReader&&!!window.localKatzrin;
const originalURL=location.href;
const canIdentify=t=>managedReader||layerOf(t)>1||(!t.big&&!t.ask&&!!rowOf(t));
const defaultLevel=row=>["project","finance","official"].includes(row?.kind)?2:1;
const uid=()=>crypto.randomUUID();
const rowOf=t=>c?.items.get(t.key);
// Use the owning project's published chronology without replacing the
// question in history. Earlier answers must not inherit later decisions.
function linkedProject(t){
  if(t.browse!=="discover"||!t.investigation)return;
  if(answerOverview(c.city,"question:"+t.investigation))return;
  const entry=guide?.entries?.get(t.investigation);
  if(entry&&c.stages.get(entry.p.id)?.length)return c.items.get("project:"+entry.p.id);
}
function infoOf(t){
  if(!c)return {};
  const project=layerOf(t)===2&&linkedProject(t);
  return c.describe(project&&guide.reading(t).latest?project:rowOf(t));
}
const zoneOf=t=>c.zones.get(t.zone);
const isArticle=t=>!!rowOf(t)||!!t.ask&&!t.ask.onMap;
// Resolve the current selection at focus and submit, including navigation inside the Reader frame.
// Only public identifiers cross the API. Drafts, map coordinates and captions stay here.
// Two map layers can print the same full set of area names in reverse
// order. Use those aliases for text search only, never for map geometry.
function zoneRecords(zone) {
  if(zone.directoryRecords)return [...zone.directoryRecords.keys()];
  const ids=[...zone.records.keys()];
  const aliases=name=>name.split(/\s+[–—-]\s+|[()]/).map(s=>s.trim()).filter(Boolean).sort();
  const labels=aliases(zone.label);
  if(labels.length>1)for(const [id,places] of Object.entries(c.geo?.decision_places?.records||{})){
    if(places.some(p=>!p.context_for&&!p.fallback&&["neighborhood","district","zone"].includes(p.kind)&&
        p.name&&JSON.stringify(aliases(p.name))===JSON.stringify(labels)))ids.push(id);
  }
  return ids;
}
function reviewedFeature(id){
  return id&&[...guide?.entries?.values()||[]].filter(entry=>entry.locations.has(id));
}
function searchSelection(t,modal=false){
  if(modal&&popup?.tracking)return;
  if(modal&&popup?.mapTools)return searchSelection(t);
  // A camera move can redraw the markers while the resident asks again.
  // Keep the chosen sources until the selection itself changes.
  if(!modal&&t.ask?.onMap)return t.ask.selection;
  const study=!modal&&isHome(t)&&t.mapView?.study;
  if(study?.scope||study?.areaScope)return study.scope||study.areaScope;
  const info=infoOf(t), level=layerOf(t);
  const group=modal?popup?.selection:isHome(t)&&local.selection(t.mapView);
  if(group){
    const preview=modal&&popup?.preview;
    const selected=preview?.zone||(!modal&&t.near?.relation==="area"?t.near.pin?.area?.id:undefined);
    const zone=selected&&c.zones.get(selected);
    // A large planning polygon can touch many neighbourhoods. A named
    // neighbourhood question uses only its documented record associations.
    const feature=preview?.feature||(!modal&&t.near?.pin?.feature);
    const focused=reviewedFeature(feature);
    const selectedSite=preview?.site||(!modal&&t.near?.pin?.site);
    const story=featureStory(c,feature,selectedSite,refs);
    const records=[...new Set(focused?.length?focused.flatMap(e=>e.v.decisions.map(d=>d.id)):
      zone?zoneRecords(zone):story?.records||group)].sort();
    const site=story?.site||selectedSite;
    // Some published planning sources have no decision ID. Add the same
    // approved pages used by the place's maintained answers, never the pin.
    const pages=new Map();
    for(const r of story?.links||[])pages.set(r.doc+":"+r.page,[r.doc,r.page]);
    const comparisons=preview?.comparisons||(zone?areaPages(c,selected,local.features(t.mapView),refs):undefined);
    for(const links of comparisons?.values()||[])for(const r of links)pages.set(r.doc+":"+r.page,[r.doc,r.page]);
    if(site||selected||focused?.length)for(const {q,locations,v} of guide?.entries?.values()||[]){
      if(site?!atPlace(c,c.items.get("question:"+q.id),{site}):!locations.has(selected||feature))continue;
      for(const r of v.proof)if(documentId(r.doc)&&Number.isInteger(r.page)&&!r.section)pages.set(r.doc+":"+r.page,[r.doc,r.page]);
    }
    return {records,site,zone:selected||(focused?.length?feature:undefined),comparisons,links:pages.size?[...pages.values()]:undefined,
      directory:records.length>1&&!pages.size?"map":undefined,entries:records.length,
      ...(modal&&popup?.nearby?{mapPanel:"nearby",nearby:popup.nearby}:{}),
      label:(modal&&popup?.title)||t.near?.label||"הסביבה שנבחרה",kind:"הבחירה במפה"};
  }
  const check=info.row&&level===3&&views.currentCheck(info,t);
  const file=modal&&t.doc||level===3&&!t.big&&t.preview;
  if(file){
    const unpaged=file.meta?.kind==="text";
    const page=unpaged?1:file.page;
    const ids=info.row?views.documents(info,t.moment).filter(l=>l.doc===file.id&&(l.page||1)===page).map(l=>l.record):[];
    const records=[...new Set([file.record,...ids].filter(id=>{
      const e=id&&c.event(id);
      return e&&c.data.source_copies[e.source?.sha]===file.id&&e.pages?.includes(page);
    }))];
    const label=[file.title||check?.title||info.title,!unpaged&&"עמוד "+page].filter(Boolean).join(" · ");
    const cited=t.ask&&answerSelection(t.ask,c);
    const contact=cited?.doc===file.id&&cited.page===page?cited.contact:undefined;
    const parent=!records.length&&!contact&&[file.record,info.record?.id].find(id=>{
      const event=id&&c.event(id);
      return event&&c.data.source_copies[event.source?.sha]===file.id;
    })||undefined;
    return {doc:file.id,page,records,contact,parent,topic:info.mapped?.id,label,kind:"המקור הזה",
      unavailable:!file.meta||!unpaged&&page>file.meta.pages};
  }
  if(t.ask)return answerSelection(t.ask,c);
  const reviewed=!modal&&(!info.row||t.big)&&guide?.selection(t);
  if(reviewed)return reviewed;
  if(check){
    const links=check.docs.filter(l=>l.doc);
    const pages=links.map(l=>[l.doc,l.page||1]);
    const records=info.ids.filter(id=>{
      const e=c.event(id);
      return pages.some(([doc,p])=>c.data.source_copies[e?.source?.sha]===doc&&e?.pages?.includes(p));
    });
    if(pages.length)return {records,pages,label:check.title,kind:"הבדיקה הזו"};
  }
  if(ragMode==="context"&&!modal&&!info.row&&t.topic){
    const records=c.timeline.filter(r=>c.topics.byRecord.get(r.id)?.includes(t.topic)).map(r=>r.id);
    return {records,entity:"topic:"+t.topic,label:c.topics.labels.get(t.topic),kind:"התחום הזה"};
  }
  const stage=info.row&&(level===2||level===3&&!info.record)&&!t.embedded&&!t.big&&views.currentStage(info,t.moment);
  const zone=zoneOf(t);
  let records=zone?zoneRecords(zone):info.ids||[];
  const focus=stage?.record;
  if(focus&&c.records.has(focus))records=milestones(c,info).map(e=>e.record);
  records=[...new Set(records.filter(id=>c.records.has(id)))];
  // Keep a published question distinct from its underlying decisions. A
  // selected page, timeline event or map feature still has priority.
  // The full-text dialog also keeps references for the return from a file.
  // Only the bibliography itself should restrict a question to sources.
  const references=modal&&popup?.references&&!popup.brief||undefined;
  // On initial entry the whole project remains available for comparisons.
  // After a click even stop zero has its own source and displayed text.
  if(stage?.id&&!focus&&!references&&(!modal||popup?.brief)&&Number.isInteger(t.moment)){
    const pages=refs.forEvent(stage).filter(l=>documentId(l.doc)).map(l=>[l.doc,l.page||1]);
    if(pages.length)return {records:[],card:"event:"+stage.id,links:pages,label:stage.heading,kind:"השלב הזה"};
  }
  const panelText=info.insight||info.row?.fund||info.row?.actions;
  const selected=focus&&Number.isInteger(t.moment);
  const card=(!modal||references||popup?.brief)&&(!focus||info.mapped&&!selected)&&(panelText||info.row?.kind.endsWith("question"))&&
    !info.row.detail?.awaiting_source_review&&keyOf(info.row);
  const linked=card||info.insight||info.mapped&&!selected?refs.all(info).filter(l=>documentId(l.doc)):[];
  const links=[...new Map(linked.map(l=>[l.doc+":"+(l.page||1),[l.doc,l.page||1]])).values()];
  const description=modal&&popup?.description;
  if(description||modal&&popup?.marker&&records.length===1)
    return {records,mapPanel:description?"about":"marker",description,marker:popup.marker,
      label:popup.title,kind:"המפה הזו"};
  // A choice has its own published card. Its parent's observation belongs
  // to a different scope and cannot be sent with that choice.
  if(card)return {records,card,references,topic:info.mapped?.id===info.row.id?info.mapped.id:undefined,links:links.length?links:undefined,
    label:info.title,kind:references?"רשימת המקורות":"השאלה הזו"};
  if(!records.length&&!description&&!links.length){
    // A research card can point to a dated dataset without citing a PDF.
    // Send only the published identity. Other scopes still take precedence.
    if(info.mapped&&c.geo.observation_topics?.includes(info.mapped.id))
      return {records,topic:info.mapped.id,label:info.title,kind:"הבדיקה הזו"};
    return;
  }
  const entity=ragMode==="context"&&(zone?"place:"+t.zone:
    info.row?.kind==="project"&&!selected?"issue:"+info.row.id:undefined);
  const id=focus||one(records);
  return {records,entity,focus:records.includes(focus)?focus:undefined,description,topic:selected?undefined:info.mapped?.id,
    links:links.length?links:undefined,directoryUrl:info.insight?.contact?.[1],
    label:description?popup.title:id?contextName(id):zone?.label||info.title,
    kind:description?"המפה הזו":focus?"ציר הזמן":id?"ההחלטה הזו":"הנושא הזה"};
}
const context=t=>{const selection=searchSelection(t);return selection?.focus||one(selection?.records)||"";};
const contextName=id=>[c.issues.get(c.records.get(id)?.issue)?.title,c.event(id)?.display_date]
  .filter(Boolean).join(" · ");
const caption=t=>t.explore?"גילוי":guide?.caption(t)||t.ask?.query||infoOf(t).title||t.zone&&zoneOf(t)?.label||t.topic&&c.topics.labels.get(t.topic)||
  directoryLabel(t.browse)||(t.browse==="saved"?"המעקב שלי":"")||"בסביבה שלי";
function tabTitle(t) {
  if(isHome(t)){
    if(t.near?.label)return t.near.label;
    const index=tabs.filter(item=>isHome(item)&&!item.near?.label).indexOf(t);
    return index>0?caption(t)+" · "+(index+1):caption(t);
  }
  const {issue,insight,subject,row}=infoOf(t);
  const title=issue?.title||insight?.title||row?.fund?.transfer?.at(-1)?.[0]||caption(t);
  const parts=title.split(/\s+[·–—]\s+/);
  // Prefer a short, published subject. Keep identifying numbers on similarly named items.
  const numbered=parts.findLast(s=>s.length<=18&&/\d+$/.test(s)&&!s.includes("/"));
  if(numbered&&parts.length>1)return numbered.split(/\s+/).slice(-2).join(" ");
  const name=parts[0];
  if(name.length<=18&&!name.endsWith("?"))return name;
  if(insight?.topic)return insight.topic;
  if(name.endsWith("?")&&subject)return row?.fund?.keywords?.at(-1)||subject;
  return name.split(/\s+/).slice(0,2).join(" ");
}
// Use the published topic so the same subject keeps its symbol in every view.
const topicIcons={
  education:"school",transport:"bus",planning:"house",property:"key",environment:"leaf",
  culture:"music",community:"users",municipal_taxes:"receipt",finance:"wallet",
  administration:"council",employment:"job",business:"shop",safety:"shield",religion:"book"
};
function tabIcon(t) {
  const info=infoOf(t);
  const review=info.answer&&!info.topic?one(c.insights.filter(r=>r.entry.questions.includes(info.answer.id))):null;
  const topic=info.topic||t.topic||review?.entry?.browse?.[0];
  const fallback=({discover:"compass",projects:"path",finance:"wallet",officials:"users",saved:"bookmark",insights:"bulb",areas:"areas",topics:"layers",questions:"talk",records:"doc"})[t.browse];
  const icon=topicIcons[topic]||fallback||(isHome(t)?"pin":t.zone?"areas":info.record?"doc":
    info.insight?"bulb":info.mapped?"areas":t.topic?"layers":"talk");
  return `<i class="tab-icon" data-icon="${icon}" aria-hidden="true">${ic(icon)}</i>`;
}
const hint=text=>text?`<p class="note">${esc(text)}</p>`:"";
const badge=text=>text?`<span class="tag">${esc(text)}</span>`:"";
const back=(a,text)=>button(a,ic("back")+esc(text),"return");
const title=text=>`<h1 class="headline" id="heading">${displayValue(text)}</h1>`;
const questionById=(id,kind="question")=>c.items.get(kind+":"+id);
function choice(row,sub="",icon="talk") {
  if(!row)return "";
  const name=row.kind==="record"?recordName(row):row.title;
  return button("go",ic(icon)+`<span>${esc(name)}${sub?`<small>${esc(sub)}</small>`:""}</span>`+ic("arrow"),
    "choice",`data-key="${esc(keyOf(row))}"`);
}
function recordName(row) {
  return row.brief?.title||c.event(row.id).heading;
}
const keyButton=(action,id,html,cls="")=>button(action,html,cls,`data-key="${esc(id)}"`);
const bigQuestions=()=>c.insights.length?c.insights:c.questions.filter(q=>q.detail.cross_topic_story);
const isHome=t=>!isArticle(t)&&!t.browse&&!t.topic&&!t.zone;
const shareButton=button("share",ic("share")+"<span>שיתוף</span>","soft share",
  'aria-label="שיתוף" title="שיתוף תמונת מצב" aria-haspopup="dialog" aria-controls="share"');
function itemActions(info,level) {
  return `<div class="item-actions">
    ${level===3?button("all-questions",ic("talk")+"<span>כל השאלות</span>"+ic("down"),"tiny all-questions",
      'aria-label="כל השאלות" title="כל השאלות" aria-expanded="false" disabled'):
      button("map",ic("pin")+"<span>מפה</span>","tiny map-link",'aria-label="הצגה במפה" title="מפה"')}
    ${followButton(info.row)}</div>`;
}
function depthBar(t,info){
  const level=layerOf(t);
  const crumbs=["בקצרה","התמונה הרחבה","עיון מעמיק"].slice(0,level).map((label,i)=>
    level===i+1?`<strong aria-current="page">${label}</strong>`:
      button("depth",label,"",`data-depth="${i+1}"`)+ic("chevron")).join("");
  const reading=guide?.reading(t);
  if(reading)return `<div class="crumbs">${crumbs}</div>${reading.tools}${level===2?
    button("proof",ic("book")+"לעיון מעמיק","go-deep",'data-depth="3"'):""}`;
  let next="";
  if(level===2){
    // Decision timelines follow the highlighted vote. Questions and reviews
    // have their own evidence, even when they cite several decisions.
    const stage=info.record&&views.currentStage(info,t.moment);
    const target=c.items.get("record:"+stage?.record)||info.row;
    next=button("proof",ic("book")+(managedReader?"לעיון מעמיק":info.record?"לעיון בהחלטה":"לעיון במקורות"),"go-deep",
      `data-depth="3" data-key="${esc(keyOf(target))}"`);
  }
  return `<div class="crumbs">${crumbs}</div>${itemActions(info,level)}${next}`;
}
const formatDate=date=>/^\d{4}-\d{2}-\d{2}$/.test(date)?date.split("-").reverse().join("."):date;
// Label site checks and archived copies by publisher. Keep dated publications intact.
function pageSource(source){
  if(!/^(?:(?:הדף )?נבדק ב|עותק מ)[־-]/u.test(source?.date))return "";
  const name=source.publisher||source.origin||"";
  if(name.endsWith(" "+c.name)){
    if(/^ה?מועצה (?:ה?מקומית|ה?אזורית) /u.test(name))return "אתר המועצה";
    if(/^עיריית /u.test(name))return "אתר העירייה";
  }
  return name||source.title||"אתר המקור";
}
function dateContext(info,source,focus) {
  // The year used to sort a question may come from a different section.
  // Only date the excerpt from the documents cited in that section.
  const basis=info.row.year_basis;
  const cited=focus?.sources||[];
  const named=cited.find(s=>s.sha&&basis?.id&&
    (basis.id===c.data.source_copies[s.sha]||basis.id.split(":").at(-1)===s.sha.slice(0,20)));
  if(named&&basis.date)return {when:formatDate(basis.date),whenLabel:"תאריך המסמך"};
  const events=focus?.refs?.map(id=>c.data.events[id]).filter(e=>!cited.length||
    cited.some(s=>s.sha&&s.sha===e?.source?.sha))||[];
  if(events.length&&events.every(e=>e?.observed&&!e.undatedLabel&&e.display_date)){
    const dates=[...new Set(events.sort((a,b)=>a.observed.localeCompare(b.observed)).map(e=>e.display_date))];
    if(dates.length===1)return {when:dates[0],whenLabel:dateLabel(events[0].date_role)||"תאריך המקור"};
    const otherSources=cited.some(s=>!events.some(e=>e.source?.sha===s.sha));
    return {when:dates[0]+"–"+dates.at(-1),whenLabel:otherSources?"החלטות קשורות":"מקורות"};
  }
  if(!focus&&basis?.date)return {
    when:formatDate(basis.date),
    whenLabel:({decision:"מועד ההחלטה",document:"תאריך המסמך",stage:basis.role,source:"תאריך המקור"})[basis.kind]
  };
  if(source?.date){
    const sourceLabel=pageSource(source);
    return sourceLabel?{sourceLabel}:{when:formatDate(source.date),whenLabel:"תאריך המקור"};
  }
  if(info.mapped)return {when:formatDate(source?.as_of||c.geo.date),whenLabel:"מועד הבדיקה"};
  // The linked decisions can span several years. They do not date the answer.
  const dates=info.ids.map(id=>c.event(id));
  if(dates.length&&dates.every(e=>e?.observed&&!e.undatedLabel)) {
    const years=[...new Set(dates.map(e=>e.observed.slice(0,4)))].sort();
    return {when:years.length===1?years[0]:years[0]+"–"+years.at(-1),whenLabel:"החלטות קשורות"};
  }
  return {};
}
// Cards represent published facts, not two compulsory slots. Only explicit
// audience and open-issue fields receive those headings.
function brief(info){
  const b=summary(info);
  // An explicit timeline selection wins. Otherwise start on the same
  // event that supports the answer the resident has just read.
  b.anchor=info.entry||info.answer?.parts[b.part]?.refs?.map(id=>c.data.events[id])
    .find(e=>b.primary?.doc&&c.data.source_copies[e?.source?.sha]===b.primary.doc);
  b.whatLabel??="מה ידוע?";
  if(b.impact)b.impactLabel=info.row.fund?"באילו מסמכים זה מופיע?":b.actionable?"מה כדאי לעשות?":"למה זה חשוב?";
  const candidates=b.notes||[
    {label:b.whoLabel||"למי זה נוגע?",text:b.who,tone:"blue",icon:info.row.fund?"wallet":b.whoIcon||"users"},
    {label:b.hook||"מה חשוב לדעת?",text:b.why,tone:"sand",icon:b.whyIcon||"help"}
  ];
  const seen=[info.title,info.entry?.heading,b.what,b.impact].filter(Boolean);
  b.notes=candidates.filter(n=>{
    if(!n.text||!n.label||seen.some(value=>value.includes(n.text)))return false;
    if(n.source&&b.primary&&(n.source.doc||n.source.url)===(b.primary.doc||b.primary.url)&&
      (n.source.page||1)===(b.primary.page||1))delete n.source;
    seen.push(n.text);
    return true;
  });
  return b;
}

// Keep the published passage in order, including its final qualifications.
// Only split at sentence boundaries. Short replies such as a yes/no stay
// with their explanation. A separate section keeps its own citation.
function questionFacts(text,detail,limit){
  const sentences=(text||"").trim().split(/(?<=[.!?])\s+/u);
  let what=sentences.shift();
  while(sentences.length&&(what.length<22||sentences.length>2&&what.length+sentences[0].length<190))
    what+=" "+sentences.shift();
  const notes=[];
  // Preserve a short, separately sourced fact. Longer secondary passages
  // can be read with their own source in the wider view.
  if(detail&&(!sentences.length||!limit&&detail.text.length<=140)){
    notes.push(detail);
    detail=null;
    if(sentences.length)limit=sentences.join(" ");
  }else if(sentences.length){
    if(!limit&&sentences.length>1){
      limit=sentences.pop();
      while(sentences.length>1&&sentences.join(" ").length>limit.length+sentences.at(-1).length)
        limit=sentences.pop()+" "+limit;
    }
    notes.push({label:"מה הפרטים?",text:sentences.join(" "),icon:"doc",tone:"blue"});
  }
  if(limit)notes.push({label:"מה חשוב לדעת?",text:limit,icon:"bulb",tone:"sand"});
  return {what,notes,more:detail,passage:text};
}

function summary(info) {
  const {insight,row,record,entry,decision,issue,answer,mapped,request}=info;
  if(row.kind==="project")return {label:"סקירת נושא",what:issue.status,whatLabel:"איפה הדברים עומדים?",who:issue.affected,
    where:issue.place,when:c.data.events[issue.latest]?.display_date,why:issue.why,hook:"למה זה חשוב?",whyIcon:"bulb"};
  if(row.fund)return {label:"כסף ומימון",what:row.fund.summary,who:row.fund.amount,whoLabel:"על איזה סכום מדובר?",
    where:c.name,when:row.fund.status,whenLabel:"מצב",why:row.fund.gap,hook:"מה עדיין פתוח?",impact:row.fund.refs.join(" · ")};
  if(row.actions){
    const recent=[...row.actions].sort((a,b)=>b.date.localeCompare(a.date))[0];
    return {label:"מי במועצה",whatLabel:row.role?.title?"מה התפקיד?":"מה עלה לדיון?",
      what:row.role?.title||recent?.title,where:c.name,when:formatDate(recent?.date),whenLabel:"פעילות מתועדת",
      who:row.role?.note,whoLabel:"מה ידוע על המינוי?",
      why:recent?.questions?.[row.id]||recent?.title,hook:recent?.questions?.[row.id]?"מה שאלו בנושא?":"מה עלה לדיון?"};
  }
  if(info.card) {
    const {primary,...card}=info.card;
    const part=answer.parts[primary.part],url=part.sources[primary.source].url;
    const source=refs.part(part).find(s=>s.url===url&&s.page===primary.page);
    return {hook:"מה עדיין פתוח?",...card,part:primary.part,primary:source,
      moreFact:card.support&&source?{label:card.support,text:part.text,source}:undefined};
  }
  if(insight)return {
    label:insight.topic,what:insight.answer,where:c.name,whenLabel:row.card?"מתי?":"מועד הבדיקה",when:insight.reviewed,
    why:insight.next,hook:row.card?"מה עדיין פתוח?":cardQuestion(insight.nextTitle,"מה עוד כדאי לבדוק?"),contact:insight.contact,...row.card
  };
  if(record)return {
    label:decision?.status||record.decision_type?.label_he||record.role,
    where:issue.place,when:entry.undatedLabel||entry.display_date,
    whenLabel:entry.undatedLabel?"מתי?":dateLabel(entry.date_role),
    ...decisionBrief(c,refs,info)
  };
  if(row.detail.awaiting_source_review)return {label:"בבדיקה",what:"התשובה ממתינה לבדיקת המקורות."};
  const action=answer?.parts.find(part=>part.kind==="record_request");
  // Use a published service summary only when it links this question, the
  // same service notice and the same contact. Keep the question's own sources.
  if(action?.service_link) {
    const review=c.insights.find(r=>r.card&&r.entry.questions.includes(row.id)&&
      r.entry.contact?.[2]&&action.text.includes(r.entry.contact[2]));
    const notice=review&&answer.parts.find(part=>part.kind==="source_update"&&part.service_link&&
      review.blocks.some(block=>block.links.some(link=>link.href===part.service_link.url)));
    if(notice){
      return {label:review.entry.topic,where:review.card.where,when:review.card.when,whenLabel:review.card.whenLabel,
        what:review.card.what,whatLabel:"מה מציע השירות?",who:review.card.who,whoLabel:"למי מיועד השירות?",
        why:review.card.impact,hook:"מה אפשר לעשות עכשיו?",whyIcon:"bulb",
        contact:review.entry.contact,
        primary:refs.part(notice)[0],part:answer.parts.indexOf(notice)};
    }
  }
  const detail=row.detail;
  const label=request?"שאלה פתוחה למועצה":row.kind==="service-question"?"שירות לתושבים":
    detail.cross_topic_story?info.subject||"בין נושאים":mapped?"מידע מקומי":"שאלת תושב";
  const [focus,second]=answer&&!detail.summary?c.answerSections(answer):[];
  // A single-sentence answer can have supporting sections shared with
  // another question. Use only passages published in this very answer.
  const extra=second||(focus&&!/[.!?]\s+/u.test(focus.text)&&answer.parts.find(p=>
    p.text&&p.text!==focus.text&&p.kind!=="record_request"&&(answer.parts.length===2||cardQuestion(p.basis,""))));
  const source=focus?.sources?.[0]||focus?.map_sources?.[0]||detail.sources?.[0]||c.geo?.sources[mapped?.sources?.[0]];
  if(request){
    const context=questionById(request.context_question);
    const notes=[];
    if(context)notes.push({label:"מה הרקע לשאלה?",text:context.title,icon:"talk",tone:"blue",related:context});
    if(request.request)notes.push({label:"מה לבקש מהמועצה?",text:request.request,icon:"doc",tone:"sand"});
    return {label,where:issue?.place||c.name,...dateContext(info),notes,
      whatLabel:"האם התקבלה תשובה?",what:"השאלה עדיין פתוחה. טרם פורסמה במאגר תשובה מאומתת."};
  }
  const what=detail.summary||focus?.text||mapped?.answer||detail.answer||answer?.answer;
  const impact=detail.action||action?.text||mapped?.next_step;
  const caveat=mapped?.limit||detail.limitation||detail.record_note;
  // A publisher isn't the audience. Only a stated limitation gets a caveat.
  // Use the authored question where it fits, leaving document names in sources.
  const whatLabel=focus?.basis!==extra?.basis&&focus?.basis!==info.title?
    cardQuestion(focus?.basis,"מה ידוע?"):"מה ידוע?";
  const primary=focus&&refs.part(focus).find(s=>s.doc||!mapFormat(s));
  const mapSource=!primary&&focus?.map_question&&c.items.get("map-question:"+focus.map_question.id);
  const documents=extra?refs.part(extra).concat((extra.map_sources||[]).flatMap(s=>refs.fromSource(s))):[];
  let supporting=extra&&{label:cardQuestion(extra.basis,"מה עוד ידוע?"),text:extra.text,icon:"doc",tone:"blue",
    documents,source:documents.find(s=>s.doc||!mapFormat(s))};
  // The full investigation already spells out what is missing. Offer a
  // separate, directly cited fact only if it adds information to the excerpt.
  if(!supporting&&!caveat&&primary?.doc){
    const study=views.primaryStudy(info);
    const fact=study?.facts.find(([,text,id,page])=>id===primary.doc&&
      (page||1)===(primary.page||1)&&text.match(/\d+(?:[.,]\d+)*/g)?.some(n=>!what.includes(n)));
    if(fact)supporting={label:cardQuestion(fact[0],"מה מופיע במסמך?"),text:fact[1],icon:"doc",tone:"blue"};
  }
  // Aggregate questions may cite several publications and map layers.
  // Never use the first layer as a stand-in for the entire answer.
  const links=!focus?refs.all(info):[];
  const combined=detail.summary&&answer&&new Set(links.map(s=>s.doc||s.url)).size>1;
  const references=combined||!links.some(s=>s.doc)&&(links.length>1||links.some(mapFormat))?links:null;
  const facts=questionFacts(what,supporting,caveat);
  const moreFact=managedReader&&second&&supporting?.source&&!facts.notes.includes(supporting)?supporting:null;
  return {label,...facts,moreFact,references,partial:!!(focus&&answer.answer!==what),primary,mapSource,
    part:focus?answer.parts.indexOf(focus):undefined,
    whatLabel,
    where:issue?.place||c.name,...dateContext(info,source,focus),
    why:caveat,hook:"מה חשוב לדעת?",impact:impact&&impact!==what&&impact!==caveat?impact:null,actionable:!!impact};
}

// Preview only complete, short passages. A missing detail is never inferred from a nearby story.
function tile(row,changed=false) {
  const terms=row?.kind==="service-question"&&row.terms;
  return row?button("go",tileContent(row,changed),"tile",`data-key="${esc(keyOf(row))}"`+
    (terms?` data-terms="${esc(terms)}"`:"")):"";
}
function tileContent(row,changed) {
  const info=c.describe(row),b=brief(info);
  const heading=b.headline||info.entry?.heading||row.title;
  const meta=row.fund?esc(row.fund.amount):[info.insight?b.who:null,b.where,b.sourceLabel||b.when].filter(Boolean).map(displayValue).join(" · ");
  const short=b.what&&b.what!==heading&&!info.step?.step.warning;
  const preview=info.insight&&b.impact?b.impact:short?(b.what.length<=145?b.what:b.what.match(/^.{25,140}[.!?](?=\s)/u)?.[0]||b.what):
    row.detail?.summary;
  const qualifier=!info.insight&&short&&(b.partial||preview!==b.what)?"מתוך התשובה · ":"";
  return `<span class="tile-top"><span>${tabIcon({key:keyOf(row)})}${esc(b.label)}</span>
    ${changed?'<span class="new-info">מידע חדש</span>':ic("arrow")}</span>
    <strong>${displayValue(heading)}</strong>
    ${preview?`<span class="teaser">${qualifier}${displayValue(preview)}</span>`:""}
    ${meta?`<small>${meta}</small>`:""}`;
}

// Follow named public areas and topics. A pin is never a subscription.
function watched(key){
  // The existing catalogue saves published questions under a separate key.
  // Private revision bookmarks cannot become public questions on logout.
  if(managedReader&&key.startsWith("question:")&&!guide?.entries?.has(key.slice(9)))return;
  const maintained=key.startsWith("question:")&&guide?.entries?.get(key.slice(9));
  if(maintained)return {kind:"question",id:maintained.q.id,title:maintained.q.title,maintained};
  if(key.startsWith("published:")){
    const original=c.items.get("question:"+key.slice(10));
    if(original)return {...original,kind:"published",original};
  }
  const row=c.items.get(key);
  if(row)return row;
  // The public area ID can itself contain colons.
  const separator=key.indexOf(":"),kind=key.slice(0,separator),id=key.slice(separator+1);
  const zone=kind==="area"&&c.zones.get(id);
  const title=zone?.label||(kind==="topic"&&c.categories.get(id));
  if(!title)return;
  const records=c.timeline.filter(r=>zone?(zone.directoryRecords||zone.records).has(r.id):c.topics.byRecord.get(r.id)?.includes(id));
  return {kind,id,title,records,group:zone?"zone":"topic"};
}
function watchVersion(row){
  if(!row.group)return c.version(row.original||row);
  return JSON.stringify(row.records.map(item=>[item.id,c.version(item)]));
}
function watchTile(row,changed){
  if(row.maintained)return guide.pick(row.maintained.q,`<strong>${displayValue(row.title)}</strong><small>${displayValue(row.maintained.v.heading)}</small>`,"tile");
  if(row.original)return button("published",tileContent(row.original,changed),"tile",`data-key="${esc(keyOf(row.original))}"`);
  if(row.kind==="record"){
    const e=c.event(row.id);
    return button("go",`<span class="tile-top"><span>${tabIcon({key:keyOf(row)})}${esc(c.issues.get(e.issue)?.title)}</span>
      ${changed?'<span class="new-info">מידע חדש</span>':""}</span>
      <strong>${displayValue(e.heading)}</strong>`,"tile",`data-key="${esc(keyOf(row))}"`);
  }
  if(!row.group)return tile(row,changed);
  return keyButton(row.group,row.id,`<span class="tile-top"><span>${tabIcon({[row.group]:row.id})}
    ${row.group==="zone"?"אזור":"תחום"}</span>${changed?'<span class="new-info">מידע חדש</span>':ic("arrow")}</span>
    <strong>${esc(row.title)}</strong><small>${row.records.length} החלטות</small>`,"tile");
}
function followButton(row,remove=false) {
  const key=managedReader&&row.kind==="question"?"published:"+row.id:keyOf(row),saved=c.subscriptions.has(key);
  const label=saved?"הסרה מהמעקב":"הוספה למעקב";
  return button("save",ic("bookmark")+`<span>${remove?"הסרה":saved?"במעקב":"+ למעקב"}</span>`,"outline tiny save",
    `data-key="${esc(key)}" aria-pressed="${saved}" title="${label}" aria-label="${label} · ${esc(row.group?row.title:c.describe(row.original||row).title)}"`);
}

function primarySource(info,b) {
  if(!info.row||info.row.detail?.awaiting_source_review)return;
  b??=brief(info);
  return b.part!==undefined?b.primary:b.primary||views.firstSource(info);
}
const externalLabel=s=>/\.pdf(?:$|[?#])/i.test(s.url)?"למסמך PDF":"לעמוד המקור";
function overviewSources(info,chosen){
  // Stage-specific evidence stays with its stage. The sidebar is shared by all stops.
  story.querySelector(".moment-copy .read-note")?.classList.add("stage-note");
  const stage=views.currentStage(info,chosen);
  const row=stage?.record&&c.items.get("record:"+stage.record);
  const selected=row&&c.describe(row);
  const source=selected&&selected.entry?.id===stage.id?primarySource(selected):
    stage?refs.forEvent(stage)[0]:primarySource(info);
  story.querySelector(".overview-sources").innerHTML=!stage&&brief(info).references?
    button("references",ic("book")+"מקורות המידע","tiny"):eventCitation(c,stage,source,"tiny",stage?"למקור השלב":"למקור");
}

const factsFor=valueOf=>(kind,label,value,icon,source,related)=>value?`<div class="${kind}"><dt>${icon?ic(icon):""}${esc(label)}</dt>
    <dd>${valueOf(value)}${source?cite(source,"tiny fact-source","למקור"):""}${related?
      keyButton("related",keyOf(related),"לתשובה"+ic("arrow"),"tiny fact-source"):""}</dd></div>`:"";

function frontCard(info) {
  const {row,record,decision}=info,b=brief(info);
  const service=row.kind==="service-question"&&!row.detail.awaiting_source_review;
  const valueOf=service?serviceValue:displayValue;
  const fact=factsFor(valueOf);
  const permit=decision?.permit&&!b.headline?(b.evidence.some(n=>n.permit)?permitNotice:
    "אישור הבקשה לבדו אינו מעיד שהונפק היתר או שהעבודות בוצעו."):"";
  const impact=b.impact;
  const when=b.when&&b.whenLabel&&b.whenLabel!=="מתי?"&&b.whenLabel!=="תאריך המקור"?
    b.whenLabel+" · "+b.when:b.when;
  const source=primarySource(info,b);
  const update=active.update&&follows.notice(active.key,active.update);
  const repeated=update&&alreadyShown(b,update.text);
  return `<article class="brief">
    <div class="row eyebrow">${record?badge(b.label):`<span class="kicker">${managedReader?"בקצרה · ":""}${esc(b.label)}</span>`}${itemActions(info,1)}</div>
    <div class="brief-body" tabindex="0" role="region" aria-labelledby="heading">
    ${record&&!b.headline&&info.title!==info.entry.heading?`<p class="case-name">${displayValue(info.title)}</p>`:""}
    ${title(b.headline||info.entry?.heading||info.title)}
    ${update&&!repeated?`<aside class="notice-summary"><strong>${ic("bookmark")} מה השתנה?</strong><p>${esc(update.text)}</p></aside>`:""}
    ${warning(info)}
    <dl class="facts">
      ${fact("where","איפה?",b.where||c.name,"pin")}
      ${b.sourceLabel?fact("when","מקור",b.sourceLabel,"link"):fact("when","מתי?",when,row.fund?"wallet":"calendar")}
      ${fact("what",repeated&&b.what?.includes(update.text)?"מה השתנה?":b.whatLabel,b.what||"המידע אינו זמין כרגע.",
        !b.notes.length&&row.kind.endsWith("question")?"talk":"")}
      ${b.notes.map(n=>fact(n.tone==="blue"?"who":"gap",repeated&&n.text?.includes(update.text)?"מה השתנה?":n.label,n.text,n.icon,n.source,n.related)).join("")}
    </dl>
    ${b.moreFact?`<details class="chapter-row short-source"><summary>${esc(b.moreFact.label)}${ic("down")}</summary>
      <p>${displayValue(b.moreFact.text)}</p>${b.moreFact.documents?.length>1?
        button("references",ic("book")+"מקורות להסבר","tiny quick-source",'data-support="true" aria-haspopup="dialog"'):
        cite(b.moreFact.source,"tiny quick-source","למקור")}</details>`:""}
    ${permit?`<p class="permit-notice">${ic("info")}${permit}</p>`:""}
    ${impact?`<div class="meaning"><h2>${ic("bulb")}${esc(b.impactLabel)}</h2><p>${valueOf(impact)}</p></div>`:""}
    ${service?serviceLinks(row):""}
    ${b.contact?.[2]?`<a class="contact" href="tel:${esc(b.contact[2])}">${esc(b.contact[0])} · <bdi>${esc(b.contact[2])}</bdi></a>`:""}
    </div>
    <div class="row actions">
      ${b.mapSource?button("related",ic("areas")+"לנתוני המפה","tiny quick-source",
        `data-key="${esc(keyOf(b.mapSource))}"`):
        b.references?button("references",ic("book")+(b.references.every(mapFormat)?"נתוני המפה":"מקורות המידע"),
          "tiny quick-source",'aria-haspopup="dialog"'):
        source?cite(source,"tiny quick-source",source.doc?"למקור":externalLabel(source)):""}
      ${button("wider","לתמונה הרחבה"+ic("arrow"),"explain",'data-depth="2"')}
    </div>
  </article>`;
}

const services=()=>c.questions.filter(q=>q.kind==="service-question"&&!q.detail?.awaiting_source_review);
const serviceButton=()=>services().length?button("services",ic("list")+"שירותים לתושבים","tiny outline"):"";

function firstQuestions(rows) {
  // Give each subject a first turn before repeating one in the general list.
  const subjects=new Set(), featured=[], more=[], others=[];
  for(const q of c.topics.distinct(rows)) {
    if(!q.detail.cross_topic_story){others.push(q);continue;}
    const topic=c.topics.subjects(q)[0];
    (subjects.has(topic)?more:featured).push(q);
    subjects.add(topic);
  }
  return [...featured,...more,...others];
}
// Keep the other municipalities accessible without opening an older
// Katzrin home or merging answers from another town into this search.
async function archiveCities(){
  if(window.readerRelease)return {reviewed:{},documents:{}};
  const response=await fetch("/cities.json",{credentials:"omit",signal:AbortSignal.timeout(6000)});
  if(!response.ok)throw Error();
  return response.json();
}
function archiveLink(id,cities){
  const search=new URLSearchParams({municipality:id});
  if(Object.hasOwn(cities.documents,id))search.set("view","records");
  if(window.readerRelease)throw Error("Archive outside publication scope");
  return "http://127.0.0.1:31981/progress-timeline/?"+search;
}
async function chooseArchive(opener){
  opener.disabled=true;
  opener.textContent="טוענים את רשימת הרשויות…";
  try{
    const cities=await archiveCities(),select=document.createElement("select");
    select.setAttribute("aria-label","בחירת רשות במאגר");
    select.add(new Option("בחירת רשות במאגר",""));
    for(const [key,label] of [["reviewed","החלטות"],["documents","ארכיון"]]){
      const group=document.createElement("optgroup");
      group.label=label;
      for(const [id,name] of Object.entries(cities[key]).sort((a,b)=>a[1].localeCompare(b[1],"he"))){
        if(id!==c.city)group.append(new Option(name,id));
      }
      if(group.childElementCount)select.append(group);
    }
    if(select.length===1)throw Error();
    select.onchange=()=>{
      if(!select.value)return;
      const link=archiveLink(select.value,cities);
      select.value="";
      location.assign(link);
    };
    const note=document.createElement("small");
    note.id="archive-note";
    note.textContent="בחירת רשות אחרת תפתח מאגר נפרד. החיפוש כאן חל רק על "+c.name+".";
    select.setAttribute("aria-describedby",note.id);
    opener.replaceWith(select,note);
    select.focus();
  }catch{
    opener.disabled=false;
    opener.textContent="המאגר לא זמין · נסו שוב";
  }
}
function directory(t) {
  if(t.explore)return discoveryPage(t);
  if(guide&&t.browse==="discover"&&!t.classic)return guide.view(t);
  if(t.browse==="discover"){
    const links=serviceButton()+(managedReader?
      (guide?.entries?button("maintained",ic("talk")+"שאלות שנבדקו במקורות","tiny outline"):"")+
      (window.readerRelease?"":button("archive","למאגר הרשויות","tiny outline")):"");
    return discovery(c,t,brief,tabIcon,links);
  }
  const special=directoryContent(c,t,tile,topicIcons);
  const zone=zoneOf(t);
  const group=t.zone?watched("area:"+t.zone):t.topic?watched("topic:"+t.topic):null;
  const heading=group?`<div class="directory-group">
    <h1 class="headline" id="heading"><button type="button" popovertarget="directory-tools">
      <span>${displayValue(caption(t))}</span>${ic("down")}</button></h1>
    <div class="directory-tools item-actions" id="directory-tools" popover>
      ${t.zone?back("areas","כל האזורים"):back("topics","כל התחומים")}
      ${t.zone?button("map",ic("pin")+"הצגה במפה","tiny"):""}${followButton(group)}
    </div></div>`:title(caption(t));
  const start=filter=>navigation(t)+`<div class="directory-head">${heading}${filter}
    ${t.browse==="areas"&&!c.geo?"":`<div class="list-filter">${ic("filter")}
      <input type="search" autocomplete="off" aria-label="סינון ברשימה" placeholder="סינון ברשימה"
        maxlength="160" value="${esc(t.listQuery||"")}">
      <output aria-live="polite"></output>
      ${button("clear-filter",ic("close"),"tiny",'aria-label="ניקוי הסינון" title="ניקוי הסינון"')}
    </div>`}</div>`;
  if(special!==null)return start("")+special;
  let list, filter="", note="";
  if(t.topic) {
    const {decisions,insights,questions:entries}=topicEntries(c,t.topic);
    const questions=[...insights,...firstQuestions(entries)];
    list=t.records||!questions.length?decisions:questions;
    if(questions.length&&decisions.length)filter=`<div class="row filter">
      ${button("show-questions","שאלות","outline",`aria-pressed="${!t.records}"`)}
      ${button("show-records","החלטות","outline",`aria-pressed="${!!t.records}"`)}</div>`;
  } else if(t.zone) {
    const records=zone?.directoryRecords||zone?.records;
    const local=r=>records?.has(r.id);
    const stories=c.insights.filter(q=>q.records.some(id=>records?.has(id)));
    list=[...stories,...c.timeline.filter(local)];
    if(stories.length)note=hint("הסקירות כוללות החלטות מהאזור. הנתונים הכלליים מתייחסים ליישוב כולו.");
  } else if(t.browse==="insights")list=bigQuestions();
  else if(t.browse==="questions"||t.browse==="services"){
    const only=t.browse==="services",available=services();
    list=only?available:firstQuestions(c.questions);
    if(available.length)filter=`<div class="row filter">
      ${button("questions","כל השאלות","outline",`aria-pressed="${!only}"`)}
      ${button("services","שירותים לתושבים","outline",`aria-pressed="${only}"`)}</div>`;
    if(!list.length)filter=button("questions","לכל השאלות","tiny outline");
  }
  else list=c.timeline;
  return start(filter)+note+listing(list,row=>tile(row));
}

function warning(info) {
  if(!info.step?.step.warning)return "";
  const message=info.step.step.warning;
  return `<div class="check"><strong>יש לבדוק את המקורות</strong><p>${esc(message)}</p>${
    info.step.register?cite({doc:c.data.source_copies[info.step.step.register],title:"מרשם הבקשות"},"tiny","מרשם הבקשות"):""}</div>`;
}

function sourceList(list,standalone=false) {
  // Group the cited pages under their document without inventing a page range.
  const groups=new Map(),data=new Map();
  for(const link of list) {
    const format=mapFormat(link);
    if(format){data.set(link.url,{...link,format});continue;}
    const key=link.doc||link.url;
    if(!key)continue;
    if(!groups.has(key))groups.set(key,new Map());
    groups.get(key).set(link.page||0,link);
  }
  const reference=(first,pages,icon)=>{
    const label=pageSource(first);
    const meta=[label||first.publisher,!label&&formatDate(first.date)].filter(v=>v&&v!==first.title);
    const title=first.title||first.publisher||"מסמך המקור";
    return `<div class="reference"><div class="reference-title">${ic(icon)}<div><strong>${esc(title)}</strong>
      ${meta.length?`<small>${esc(meta.join(" · "))}</small>`:""}</div></div>
      <div class="pages" role="group" aria-label="${esc(title)}">${pages}</div></div>`;
  };
  const documents=[...groups.values()].map(group=>{
    const links=[...group.values()].sort((a,b)=>a.page-b.page);
    const first=links[0];
    const pageButton=link=>cite(link,"tiny",link.page?"":link.doc?"לעותק שנבדק":externalLabel(link));
    const pages=links.length>5?`${pageButton(first)}<details><summary>עוד ${links.length-1} עמודים</summary>
      <div>${links.slice(1).map(pageButton).join("")}</div></details>`:links.map(pageButton).join("");
    return reference(first,pages,"doc");
  });
  const rows=[...data.values()].map(s=>reference(s,s.doc?cite(s,"tiny","לעותק שנבדק"):
    external(s.url,s.format==="GovMap"?"במפת GovMap":s.format),"areas")).join("");
  const datasets=!rows?"":standalone&&!documents.length?`<div class="map-data">${rows}</div>`:
    `<details class="map-data" ${documents.length?"":"open"}><summary>נתוני המפה (${data.size})</summary>${rows}</details>`;
  const label=standalone?"":documents.length>1?"המקורות להסבר":documents.length?"המקור להסבר":"";
  return documents.length||datasets?`<div class="references">${label?`<h4>${label}</h4>`:""}${documents.join("")}${datasets}</div>`:"";
}
function detailStory(info,b) {
  const {row,answer,request,mapped}=info;
  let text="";
  if(row.detail.awaiting_source_review)text=hint("התשובה ממתינה לבדיקת המקורות.");
  else if(request) {
    text=hint("זו שאלה פתוחה למועצה. ההחלטות הקשורות מספקות רקע בלבד. עדיין אין במאגר תשובה מאומתת לשאלה.");
    if(request.request)text+=`<h3>מה לבקש?</h3><p>${esc(request.request)}</p>`;
    if(request.context_question)text+=`<h3>הרקע לבקשה</h3>`+choice(questionById(request.context_question));
  } else {
    const parts=answer?.parts||[];
    const used=new Set(),data=[];
    const partLinks=parts.map(p=>refs.part(p).concat((p.map_sources||[]).flatMap(s=>refs.fromSource(s))));
    const primary=b.primary;
    const selected=b.part??Math.max(0,partLinks.findIndex(list=>primary&&list.some(s=>s.doc===primary.doc&&s.page===primary.page)));
    const key=s=>[s.doc||s.url,s.page||1].join("/");
    text=parts.map((part,index)=>{
      const list=partLinks[index];
      for(const s of list)used.add(key(s));
      const section=b.sections?.[index];
      const label=section?.title||part.basis||"חלק "+(index+1);
      let body=section?.text||part.text?`<p>${displayValue(section?.text||part.text)}</p>`:"";
      const points=section?.points;
      if(points)body=points.map(point=>{
        const source=part.sources[point.source];
        const doc=list.find(l=>l.url===source.url&&l.page===point.page);
        return `<section class="finding"><div><strong>${esc(point.label)}</strong>${cite(doc,"tiny","למסמך")}</div>
          <p>${displayValue(point.text)}</p></section>`;
      }).join("");
      if(!body&&!list.length)return "";
      const docs=list.filter(s=>!mapFormat(s));
      data.push(...list.filter(mapFormat));
      const support=points&&docs.length?`<details class="support"><summary>כל העמודים שנבדקו</summary>${sourceList(docs)}</details>`:sourceList(docs);
      return `<details class="part" ${index===selected?"open":""}><summary>${esc(label)}</summary>
        ${body}${support}</details>`;
    }).join("");
    const full=mapped?.answer||row.detail.answer||answer?.answer||row.detail.summary;
    if(full&&!parts.some(p=>p.text===full)&&(!parts.length||mapped))
      text+=`<p class="lead">${displayValue(full)}</p>`;
    const limit=mapped?.limit||row.detail.limitation;
    if(limit&&limit!==full)text+=alreadyShown(b,limit)?
      `<details class="support"><summary>מגבלות המידע</summary><p>${displayValue(limit)}</p></details>`:
      `<aside class="check"><h3>מה חשוב לדעת?</h3><p>${displayValue(limit)}</p></aside>`;
    if(mapped?.table)text+=comparison(mapped.table,false);
    for(const item of mapped?.choices||[])text+=`<details><summary>${esc(item.name)}</summary><p>${esc(item.text)}</p></details>`;
    if(row.detail.record_note!==limit)text+=hint(row.detail.record_note);
    const extra=refs.all(info).filter(s=>!used.has(key(s)));
    data.push(...extra.filter(mapFormat));
    const more=extra.filter(s=>!mapFormat(s));
    if(more.length)text+=parts.length?`<details><summary>מקורות נוספים לשאלה</summary>${sourceList(more)}</details>`:sourceList(more);
    text+=sourceList(data);
    for(const [kind,id] of row.detail.parts||[])text+=choice(questionById(id,kind));
    if(mapped?.story_question&&!answer)text+=choice(questionById(mapped.story_question));
  }
  return text;
}

function toggleFollow(key){
  const row=watched(key),adding=!c.subscriptions.has(key);
  if(row?.maintained&&!adding){
    if(!guide.forget(row.id))return false;
    updateFollows();return true;
  }
  if(!row||!c.subscriptions.save(key,adding?watchVersion(row):null))return false;
  follows.baseline(key,adding);
  updateFollows();
  return true;
}

function updateFollows(){
  const changed=follows.updates().length>0||!!guide?.unread();
  for(const dot of document.querySelectorAll(".update-dot"))dot.hidden=!changed;
  for(const control of document.querySelectorAll("#page .save[data-key],#depth .save[data-key]")){
    const row=watched(control.dataset.key);
    if(row&&c.subscriptions.has(control.dataset.key)!==(control.getAttribute("aria-pressed")==="true"))
      control.outerHTML=followButton(row);
  }
  follows.sync();
  if(active&&isHome(active))showNearby(active);
}
function showTracking(token,removal){
  if(!token&&guide?.openTracking())return;
  if($("#route-notice").dataset.bookmark)$("#route-notice").hidden=true;
  const opener=$("#top .watches");
  openInfo({opener,title:"המעקב שלי",tracking:true,body:follows.open(token,removal),onClose:follows.close});
}

function toolbar(t,modal,city=c.name) {
  const search=controls(t,c&&searchSelection(t,modal),modal,isHome(t)&&!modal);
  if(modal) {
    const label="סגירה";
    return `${button("close",ic("close"),"close",`autofocus aria-label="${label}" title="${label}"`)}<div class="bar">${search}</div>`;
  }
  const brand=button("home",mark+"הרשות שלי","logo",'aria-label="לדף הבית"');
  const updates=follows?.updates().length>0||!!guide?.unread();
  const dot=`<span class="update-dot" role="img" aria-label="יש עדכונים" ${updates?"":"hidden"}></span>`;
  const tools=`<div class="tools">
    ${button("discover",ic("compass")+"<span>גילוי</span>","soft discover",
      'aria-label="גילוי"'+(t.browse==="discover"?' aria-current="page"':''))}
    ${shareButton}
    ${button("saved",ic("bookmark")+"<span>מעקב</span>"+dot,"soft watches",'aria-label="מעקב" title="מעקב" aria-haspopup="dialog" aria-controls="panel"')}
    ${canIdentify(t)?identityButton():""}</div>`;
  const strip=layerOf(t)===3?"":`<nav class="strip" aria-label="נושאים ושאלות פתוחים">
    ${tabs.map(item=>tabButton(item)).join("")}
    ${button("new",ic("plus"),"add-tab",'aria-label="פתיחת לשונית חדשה" title="לשונית חדשה"')}
    ${button("topics-list",ic("list")+tabs.length,"topics-list",`aria-label="כל הנושאים הפתוחים (${tabs.length})" aria-haspopup="dialog" aria-controls="open-topics"`)}
  </nav>`;
  return `<div class="bar"><div class="site-name">${brand}<span class="city">${esc(city)}</span></div>
    ${search}${tools}</div>${strip}`;
}
function tabButton(item,full=false){
  const title=esc(isHome(item)?tabTitle(item):rowOf(item)?.brief?.title||caption(item)),id=esc(item.uid),selected=item===active;
  const label=tabTitle(item);
  const peers=tabs.filter(other=>tabTitle(other)===label);
  // Retain the published topic, but distinguish open questions on the same subject.
  const subject=t=>rowOf(t)?.kind==="service-question"&&rowOf(t).terms?.trim().split(/\s+/)[0];
  const topic=subject(item);
  const unique=topic&&peers.every(other=>other===item||subject(other)!==topic);
  const name=full?title:peers.length===1?esc(label):
    esc(unique?topic:(peers.indexOf(item)+1)+" · "+label);
  return `<div class="tab${selected?" selected":""}">
    ${button("pick",tabIcon(item)+`<span>${name}</span>`,selected?"current":"",
      `data-key="${id}" title="${title}" aria-label="${title}"`+(selected?' aria-current="page"':""))}
    ${tabs.length===1?"":button("remove",ic("close"),"tab-close",`data-key="${id}" aria-label="סגירת ${title}" title="סגירת הלשונית"`)}
  </div>`;
}
function showTopics(full=false){
  topicList.innerHTML=`<header><h2 id="topics-title">נושאים פתוחים</h2>
    ${button("dismiss-topics",ic("close"),"close",'aria-label="סגירה"')}</header>
    ${full?`<p>כבר פתוחות ${tabLimit} לשוניות. כדי לפתוח לשונית חדשה, סגרו אחת מהן.</p>`:""}
    ${tabs.map(item=>tabButton(item,true)).join("")}`;
  topicList.showModal();
}
topicList.onclose=()=>topicList.replaceChildren();

// A focused map finding has a catalogue key of its own. Keep the map
// tab intact and resolve the current finding again after each selection.
function discoveryContext(t){
  if(t.ask)return;
  // Reviewed questions keep their identity in investigation, not in t.key.
  const reading=guide?.reading(t);
  if(reading)return {reading};
  const finding=local.finding(t.mapView);
  const row=rowOf(t)||finding?.row;
  if(row)return {row,finding};
}
function placePicks(area){
  const picks=[],comparisons=[];
  // A map question can offer a different answer for each area. Keep its
  // specific choice ahead of surveys that mention several neighbourhoods.
  const zone=!area.site&&area.zone;
  if(zone)for(const link of c.byFeature.get(zone)||[]){
    const row=c.items.get(keyOf(link));
    if(link.id===link.mapId+"~"+zone)picks.push({row});
    else if(link.id===link.mapId)comparisons.push({row,detail:"האזור מופיע במפה של השאלה"});
  }
  for(const {q,locations} of guide?.entries?.values()||[]){
    const row=c.items.get("question:"+q.id);
    if(area.site?atPlace(c,row,area):locations.has(area.zone))picks.push({row});
  }
  const localQuestions=c.questions.filter(row=>row.audience==="resident"&&!guide?.entries?.has(row.id)&&
    !row.detail?.awaiting_source_review&&atPlace(c,row,area));
  const breadth=row=>area.site?storyPlaces(c,keyOf(row)).length:0;
  localQuestions.sort((a,b)=>breadth(a)-breadth(b)||
    Number(!!c.describe(b).card?.discovery)-Number(!!c.describe(a).card?.discovery));
  for(const row of localQuestions)picks.push({row});
  picks.push(...comparisons);
  if(area.site)for(const row of c.projects){
    if(atPlace(c,row,area))picks.push({row});
  }
  const records=new Set(area.records);
  const drawing=id=>c.geo.local_map.drawing_groups?.[id]||id;
  for(const row of c.timeline){
    if(!records.has(row.id))continue;
    // A town-wide register may mention every district. Require an actual
    // published location for this decision, as on the nearby map.
    const places=storyPlaces(c,keyOf(row));
    if(places.some(p=>area.site?p.id===area.site:drawing(p.id)===drawing(zone)))picks.push({row});
    else if(area.directory){
      // Street guides are valid directory references, even when the line
      // is only for orientation. Never treat them as a hit inside a pin.
      const place=area.directory.get(row.id);
      if(place?.kind==="street"&&place.orientation_only&&c.geo.map_stories[keyOf(row)]?.mode==="orientation")
        picks.push({row,detail:"הרחוב מסומן להתמצאות בלבד"});
    }
  }
  return picks;
}
function zonePicks(id){
  const zone=c.zones.get(id);
  if(!zone)return [];
  const directory=zone.directoryRecords||zone.records;
  const picks=placePicks({zone:id,directory,records:directory.keys()});
  // The directory can have only one decision. Branch to questions
  // citing that decision and its project, preserving any street caveat.
  for(const {row,detail} of [...picks]){
    if(row?.kind!=="record")continue;
    const info=c.describe(row);
    const why=detail||"קשור להחלטה באזור";
    for(const q of c.related(info))if(c.describe(q).answer?.citations?.includes(info.entry.id))
      picks.push({row:q,detail:why});
    const project=c.items.get("project:"+info.issue.id);
    if(project)picks.push({row:project,detail:why});
  }
  return picks;
}
// Read the origin before navigation. Cards already in a filtered set or
// answer are context for Discovery, not suggestions to show a second time.
function displayedRows(root,visibleOnly=false){
  if(!root)return [];
  const {top,bottom}=root.getBoundingClientRect();
  const rows=new Set();
  for(const b of root.querySelectorAll("[data-key],[data-action=open][data-id]:not([data-step]),[data-record]")){
    if(b.hidden)continue;
    if(visibleOnly){
      const r=b.getBoundingClientRect();
      if(!r.height||r.bottom<=top||r.top>=bottom)continue;
    }
    const {key,record,id}=b.dataset;
    const row=c.items.get(key||(record?"record:"+record:"question:"+id));
    if(row&&!row.detail?.awaiting_source_review)rows.add(row);
  }
  return [...rows];
}
function topicSuggestions(id,records){
  const picks=topicPicks(c,id,records);
  if(picks.length===1){
    const info=c.describe(picks[0].row);
    if(info.mapped)picks.push(...views.similar(info));
  }
  return picks;
}
function listSuggestions(t){
  const list=story.querySelector(".listing,.discovery-body");
  const query=t.listQuery?.trim();
  const label=query?"לפי הסינון ברשימה":t.zone?"באזור שנבחר":t.topic?"בעקבות העיון בתחום":"בהמשך לפריטים שקראת";
  if(!list)return views.suggestions({label,picks:t.topic?topicSuggestions(t.topic,t.records):[]});
  if(list.classList.contains("pick-grid")){
    if(t.browse==="topics"&&!query&&!list.scrollTop)return;
    const {top,bottom}=list.getBoundingClientRect();
    const picks=[],more=[];
    for(const item of list.querySelectorAll(".dir-pick:not([hidden])")){
      const rect=item.getBoundingClientRect();
      if(!rect.height||rect.bottom<=top||rect.top>=bottom)continue;
      const id=item.dataset.key,detail=item.querySelector("span").textContent;
      const [first,...rest]=t.browse==="areas"?zonePicks(id):topicSuggestions(id);
      if(!first)continue;
      picks.push({...first,detail:first.detail||detail});
      for(const link of rest)more.push({...link,detail:link.detail||detail});
    }
    return views.suggestions({label,query,picks:picks.concat(more)});
  }
  const visible=displayedRows(list,true);
  const shown=query?displayedRows(list):visible;
  const scope=t.zone?zonePicks(t.zone):t.topic?topicSuggestions(t.topic,t.records):null;
  const allowed=scope&&new Map(scope.map(p=>[p.row,p]));
  // If the complete topic already fits on screen, follow its actual
  // links across categories instead of repeating the topic's entire list.
  const complete=t.topic&&!query&&visible.length===list.querySelectorAll(".tile").length&&scope.every(({row})=>shown.includes(row));
  // On a narrow phone the first matching card may have no companion.
  // Use the filter's leading matches as well, excluding the entire result set.
  const seeds=query?[...new Set([...visible,...shown.slice(0,6)])]:visible;
  const linked=views.companions(seeds,row=>complete||!allowed||allowed.has(row));
  const picks=allowed&&!complete?linked.map(p=>allowed.get(p.row)):linked;
  if(!query&&scope)picks.push(...scope);
  const heading=t.topic?"עוד על "+caption(t):undefined;
  return views.suggestions({heading,label,picks,shown,query});
}
function currentSuggestions(t){
  if(t.ask){
    let answer=t.ask.onMap?$("#near-answer"):story;
    if(t!==active){
      answer=document.createElement("div");
      answer.innerHTML=reply(t,c,tile,guide?.followUp(t.ask));
    }
    const shown=displayedRows(answer);
    const {picks,seeds,allowed,topic,subject,zone}=requests.discovery(t.ask,shown);
    const notice=t.ask.state==="loading"?"החיפוש עדיין מתבצע. התוצאות יתעדכנו כאן.":undefined;
    const related=views.companions(seeds,allowed);
    const info=c.describe(seeds[0]);
    if(!t.ask.selection&&(info.mapped||!related.length&&info.subjects?.length===1))related.push(...views.similar(info));
    return views.suggestions({heading:topic&&"עוד על "+topic,label:"בעקבות החיפוש שלך",
      picks:zone?zonePicks(zone):subject?topicSuggestions(subject):[...related,...picks],shown,query:t.ask.query,notice});
  }
  if(isHome(t)){
    const map=local.discovery(t.mapView);
    if(!map)return;
    const shown=displayedRows(t.near?.pin||t.mapView.study?$("#near-results"):latest,true);
    if(!map.notice&&!map.filtered&&!t.mapView.study&&t.near?.pin){
      const area=searchSelection(t);
      if(area?.site||area?.zone)map.picks.unshift(...placePicks(area));
    }else if(map.picks[0]?.site){
      const {site,detail}=map.picks[0];
      const [lead]=placePicks({site});
      if(lead)map.picks.unshift({...lead,detail});
    }
    const heading=t.mapView.study?"ממצאים נוספים באזור":t.near?.label?"עוד בסביבת "+t.near.label:"מה עוד יש באזור?";
    return views.suggestions({heading,label:"בעקבות הבחירה במפה",picks:map.picks,shown,notice:map.notice});
  }
  return listSuggestions(t);
}
function syncDiscovery(t){
  const control=$("#top .discover");
  control.title=t.explore?"חזרה לעמוד הקודם":t.ask?"עוד בנושא החיפוש":
    t.near?.pin?"מה קשור לבחירה במפה?":isHome(t)?"גילוי במפה וביישוב":"מה עוד אפשר לגלות?";
}
function openDiscovery(t){
  if(t.explore)return returnFromDiscovery(t);
  const selection=desk.inspected(t),level=layerOf(t);
  const {row,finding,reading}=discoveryContext(selection)||{};
  // A source button opens a document, not the decision it cites. Exclude
  // actual destinations already offered by the brief or wider view.
  const shown=new Set();
  if((row||reading)&&!story.hidden)for(const b of story.querySelectorAll('[data-do="related"],[data-do="go"],[data-action="open"]')){
    shown.add(b.dataset.key||"question:"+b.dataset.id);
  }
  const menu=reading?views.reviewedConnections(reading,infoOf(selection),level,selection.moment,shown):
    row?views.connections(c.describe(row),level,selection,finding,shown):currentSuggestions(t);
  if(!menu)return directoryTab({browse:"discover",classic:managedReader});
  // Keep the origin in this window. A shared URL or reload opens the public
  // overview, never the search text, selected point or private answer.
  const label=menu.label||["","בעקבות הקריאה","בהמשך לציר הזמן","בעקבות העיון במקורות"][level];
  const subject=row&&c.describe(row).subject;
  const heading=menu.heading||(subject?"עוד על "+subject:"מה עוד אפשר לגלות?");
  navigate({browse:"discover",classic:managedReader,layer:2,explore:{origin:t,menu,label,heading}});
}
function returnFromDiscovery(t){
  if(!t.explore)return;
  if(!history.state?.previousTab)return history.back();
  // The resident may have switched Reader tabs while exploring.
  tabs[tabs.indexOf(t)]=active=t.explore.origin;
  display(false);
}
function discoveryPage(t,control){
  const {menu,label,heading}=t.explore;
  const view=control?.dataset.view,list=menu.lists?.[view];
  let content=menu.html;
  if(list){
    const size=view==="steps"?list.items.length:narrow.matches?2:3;
    const pages=Math.ceil(list.items.length/size),index=Math.min(Number(control.dataset.page||0),pages-1);
    const turn=(page,text)=>button("connection-view",text,"tiny outline",
      `data-view="${view}" data-page="${page}"`+(page<0||page>=pages?" disabled":""));
    content=list.items.slice(index*size,(index+1)*size).join("");
    if(pages>1)content+=`<div class="row guide-pages">
      ${turn(index-1,"הקודם")}<span role="status">עמוד ${index+1} מתוך ${pages}</span>${turn(index+1,"הבא")}</div>`;
    content=`<section class="cluster">${content}</section>`;
  }
  const backLink=list?button("connection-view",ic("back")+"חזרה למדריך","local-link",`data-return="${view}"`):
    button("dismiss-connections",ic("back")+"חזרה","local-link");
  return navigation(t)+`<div class="discovery-body" role="region" aria-labelledby="heading" tabindex="0">
    <div id="connections">
      <header class="discover-head"><div><p>${esc(label)}</p>
        <h1 id="heading"><span id="connections-title">${esc(list?.title||heading)}</span></h1>${backLink}</div>${town}</header>
      ${menu.focus&&!list?`<p class="connection-focus">${esc(menu.focus)}</p>`:""}
      <div class="news-grid">${content}</div>
      ${list?"":button("directory",ic("layers")+"לכל הנושאים ב"+esc(c.name)+ic("arrow"),"all-topics")}
    </div></div>`;
}
document.addEventListener("keydown",e=>{
  if(e.key==="Escape"&&active?.explore&&!e.defaultPrevented&&!document.querySelector("dialog[open]")&&
      !e.target.closest("form")){
    e.preventDefault();
    returnFromDiscovery(active);
  }
});
function clearPopup() {
  popup?.onClose?.();
  popup=null;
}
// Object details use the same panel and question form as other dialogs.
// Keep the map usable alongside them and the underlying list in place.
function placePanel(){
  const near=!$("#reader-home").hidden;
  const anchor=near?$("#near-layout"):story;
  const box=anchor.getBoundingClientRect();
  // A brief shares the results column. The layout box includes the map.
  const side=near?(story.hidden?$("#near-results"):story).getBoundingClientRect():box;
  const map=near?$("#near-figure").getBoundingClientRect():$("#geo").getBoundingClientRect();
  const top=narrow.matches?map.bottom+5:box.top;
  const width=side.width||Math.min(box.width*.36,440);
  panel.style.setProperty("--place-right",(innerWidth-box.right)+"px");
  panel.style.setProperty("--place-top",top+"px");
  panel.style.setProperty("--place-width",width+"px");
  panel.style.setProperty("--place-height",Math.max(0,box.bottom-top-(near?14:0))+"px");
}
const placeSize=new ResizeObserver(placePanel);
function closePlace(){
  if(panel.open&&panel.classList.contains("map-detail"))closeModal();
}
document.addEventListener("pointerdown",e=>{
  if(!panel.contains(e.target)&&!e.target.closest("dialog"))closePlace();
},true);
document.addEventListener("keydown",e=>{
  if(e.key==="Escape"&&!e.defaultPrevented&&!document.querySelector("dialog:modal,.suggestions:not([hidden])"))closePlace();
});
function openInfo(options) {
  closePlace();
  if(panel.open||!options.opener?.getClientRects().length)return;
  requests.dismiss();
  const mapRoot=options.opener.id==="near-info"?"#near-figure":options.opener.id==="map-info"?"#map-canvas":null;
  const credit=mapRoot&&$(mapRoot+" .map-attribution");
  if(credit?.querySelector("a:not([hidden])"))options.body.append(credit.cloneNode(true));
  if(isHome(active)&&options.icon==="pin")resetNearbySize();
  popup=options;
  renderModal();
  return closeModal;
}
function renderModal(restore) {
  const {doc}=active;
  const showing=!!(doc||popup);
  const dock=!doc&&popup?.icon==="pin"&&(!$("#reader-home").hidden||
    page.classList.contains("reading")&&!narrow.matches&&!$("#geo").hidden);
  placeSize.disconnect();
  if(panel.open&&panel.classList.contains("map-detail")!==!!dock)panel.close();
  panel.classList.toggle("map-detail",!!dock);
  document.body.toggleAttribute("data-map-detail",showing&&!!dock);
  infoBody.replaceChildren();
  if(!doc)content.replaceChildren();
  if(!showing) {
    if(panel.open)panel.close();
    $("#modal-top").replaceChildren();
    return;
  }
  $("#modal-top").innerHTML=toolbar(active,true);
  content.hidden=!doc;
  infoBody.hidden=!!doc;
  panel.dataset.view=doc?"source":popup?.tracking?"following":"place";
  panel.setAttribute("aria-labelledby",doc?"panel-title":"info-title");
  if(doc){
    const field=$("#modal-top textarea");
    field.setAttribute("aria-label","שאלה על המקור · עמוד "+doc.page);
    field.disabled=true;
    field.form.querySelector("[type=submit]").disabled=true;
    viewer(content,doc,infoOf(active)).then(()=>{
      if(active.doc!==doc||!field.isConnected)return;
      const valid=doc.meta&&(doc.meta.kind==="text"||doc.page>=1&&doc.page<=doc.meta.pages);
      field.disabled=!valid;
      field.form.querySelector("[type=submit]").disabled=!valid;
      if(!valid){
        field.placeholder=doc.meta?"יש לבחור עמוד זמין":"המקור אינו זמין כרגע";
        return;
      }
      const showShare=()=>{
        if(active.doc===doc&&field.isConnected&&!content.querySelector(".share"))
          content.querySelector("#panel-title")?.insertAdjacentHTML("afterbegin",shareButton);
      };
      const image=content.querySelector(".page-image img");
      if(image&&!image.naturalWidth)image.addEventListener("load",showShare,{once:true});
      else if(image||content.querySelector(".direct-source a"))showShare();
      if(restore&&document.activeElement===panel.querySelector(".close"))
        (content.querySelector(restore)||content.querySelector("[data-pages]")||content.querySelector(".page-image"))?.focus({preventScroll:true});
    });
  }
  else if(popup.tracking){
    infoBody.innerHTML=`<h2 id="info-title">${ic("bookmark")}המעקב שלי</h2>`;
    if(guide&&!managedReader)infoBody.insertAdjacentHTML("beforeend",guide.saved());
    infoBody.append(popup.body);
  }else {
    if(popup.preview)$("#modal-top textarea").placeholder=popup.preview.zone?"שאלו על האזור הזה…":"שאלו על המקום הזה…";
    infoBody.innerHTML=`<div class="info-heading">${popup.preview||popup.mapTools?"":shareButton}
      <span class="info-kind">${ic(popup.icon||"pin")}${esc(popup.label||"מידע במפה")}</span>
      <h2 id="info-title">${esc(popup.title||caption(active))}</h2></div>`;
    infoBody.append(popup.body);
  }
  if(dock){
    if(!$("#reader-home").hidden)$("#near-layout").scrollTop=0;
    if(!panel.open)panel.show();
    placePanel();
    for(const node of !$("#reader-home").hidden?[$("#near-layout"),$("#near-figure")]:[story])placeSize.observe(node);
  }else if(!panel.open)panel.showModal();
  panel.scrollTop=doc?.y||0;
  panel.querySelector(".close").focus({preventScroll:true});
}
function fitStory(){
  if(!active||!story.clientWidth)return;
  if(page.classList.contains("background")&&(active.investigation||
    rowOf(active)?.kind==="project"&&Number.isInteger(active.moment))){
    page.classList.remove("compact-timeline");
    if(!narrow.matches&&story.scrollHeight>story.clientHeight)page.classList.add("compact-timeline");
  }
  const card=story.querySelector(".brief");
  if(card){
    const body=card.querySelector(".brief-body");
    // Try the wider text column before asking the labels to share a line.
    card.classList.remove("compact","inline-labels");
    if(!narrow.matches&&body.scrollHeight>body.clientHeight){
      card.classList.add("compact");
      if(body.scrollHeight>body.clientHeight)card.classList.add("inline-labels");
    }
  }
  const grid=story.querySelector(".listing");
  if(grid)fitListing(grid);
}
new ResizeObserver(fitStory).observe(story);
document.fonts.addEventListener("loadingdone",fitStory);

function updateShare(t){
  const share=$("#top .share");
  if(!share)return;
  share.disabled=t.ask?.state==="loading";
  share.title=share.disabled?"השיתוף יתאפשר בסיום החיפוש":"שיתוף תמונת מצב";
}
function showMapAnswer(t){
  updateShare(t);
  if(isHome(t))syncDiscovery(t);
  const pane=$("#near-answer");
  pane.hidden=!t.ask?.onMap;
  $("#reader-home").toggleAttribute("data-map-answer",!pane.hidden);
  pane.innerHTML=pane.hidden?"":reply(t,c,tile,guide?.followUp(t.ask));
}
function restoreNearbyChoice(){
  const saved=active.nearReturn;
  if(!saved||!isHome(active))return;
  delete active.nearReturn;
  const choice=[...$("#near-results").querySelectorAll(".nearby-picks .choice:not([hidden])")]
    .find(button=>button.dataset.key===saved.key);
  if(!choice)return;
  $("#near-layout").scrollTop=saved.top;
  $("#near-results").scrollTop=saved.results;
  choice.focus({preventScroll:true});
  return true;
}
function closeMapAnswer(){
  // A new pin or filter returns control to the existing nearby selection.
  if(active.mapOrigin&&story.parentElement===$("#near-layout")){
    tabs[tabs.indexOf(active)]=active.mapOrigin;
    active=active.mapOrigin;
    display(false);
    return;
  }
  if(!active.ask?.onMap)return;
  active.ask.controller?.abort();
  delete active.ask;
  showMapAnswer(active);
  requests.syncPlace();
}
const latest=$("#near-latest");
function fitHighlights(){
  latest.classList.remove("compact");
  if(!narrow.matches&&latest.clientHeight&&latest.scrollHeight>latest.clientHeight)
    latest.classList.add("compact");
}
// Padding changes the content box. Observe the space allocated beside the map.
new ResizeObserver(fitHighlights).observe(latest,{box:"border-box"});
document.fonts.addEventListener("loadingdone",fitHighlights);

// The shared map clears the filter on a new pin and saves the selection
// before loading its results. Keep manual filter changes when the radius changes.
function showNearby(t){
  const items=highlights(c,brief,guide);
  // If the private extension is being refreshed, identify the fallback
  // and let the reader retry the same link. Never reconstruct a revision.
  const notice=privateReader&&!guide?`<p class="note" role="status">התשובות במעקב אינן זמינות כרגע. מוצג המאגר הציבורי.
    <a href="${esc(originalURL)}">ניסיון נוסף</a></p>`:"";
  const heading=guide?.unread()?"מה השתנה במעקב שלך?":"מה כדאי לדעת ב"+c.name+"?";
  latest.setAttribute("aria-label",heading);
  const links=!guide?.unread()&&c.questions.length?`<div class="row starter-links">
    ${serviceButton()}${button("questions",ic("talk")+"כל השאלות","tiny outline")}</div>`:"";
  latest.innerHTML=notice+(items.length||links?`<h2>${ic("bulb")}${esc(heading)}</h2>${links}${items.join("")}`:"");
  showHomeMap(t);
}
function showHomeMap(t){
  t.mapView??={
    askSources:managedReader?query=>requests.askMap(query):undefined,
    focusQuestion(){
      t.wide=false;
      requests?.syncPlace();
      $("#top textarea")?.focus();
    },
    get near(){return t.near;},
    set near(selection){
      const label=t.near?.label||"";
      if(t.near?.pin!==selection.pin)t.wide=false;
      t.near=selection;
      if(t===active){
        syncDiscovery(t);
        requests?.syncPlace();
      }
      this.group||="records";
      if(t===active&&label!==selection.label){
        const tab=$("#top .strip .tab.selected");
        if(tab)tab.outerHTML=tabButton(t);
      }
    }
  };
  local.show(t.mapView,t.pinView);
  fitHighlights();
  syncDiscovery(t);
  delete t.pinView;
  requests?.syncPlace();
}
function render() {
  if(!$("#top").inert||!isHome(active))resetNearbySize();
  $("#top").inert=false;
  $("#near-info").disabled=false;
  const t=active, info=infoOf(t), big=t.big;
  document.title=(t.ask?"שאלה":caption(t))+" · הרשות שלי";
  $("#top").innerHTML=toolbar(t,false);
  if(topicList.open)topicList.close();
  const home=isHome(t);
  if(!home)syncDiscovery(t);
  const layer=layerOf(t), spread=!!info.row&&layer===2&&!big;
  const deep=!!info.row&&layer===3&&!big;
  const reading=guide?.reading(t);
  const besideMap=t.mapOrigin&&layer===1&&!big&&(info.row||reading);
  // Move only the brief. Moving the iframe would restart GovMap.
  $("#near-map").toggleAttribute("data-brief",!!besideMap);
  $("#near-layout").toggleAttribute("data-map-brief",!!besideMap);
  if(besideMap)$("#near-answer").before(story);
  else if(story.parentElement!==page)$("#geo").before(story);
  $("#desk").hidden=!deep;
  if(!deep)desk.stop();
  page.className=home||besideMap?"home":big?"large":t.ask?"answers":
    deep?"investigate":spread?"background":info.row||reading&&layer===1?"reading":reading?"answers":"explore";
  document.body.dataset.layer=layer;
  syncIdentity();
  depth.hidden=!(info.row||reading)||!!big||layer===1;
  depth.innerHTML=depth.hidden?"":depthBar(t,info);
  $("#reader-home").hidden=!home&&!besideMap;
  story.hidden=!!big||home||deep;
  if(reading&&!big&&!spread){
    story.innerHTML=guide.readLayer(t,reading,factsFor(displayValue),title);
  }else if(deep){
    story.replaceChildren();
    desk.show(t,info);
  }else if(spread){
    story.innerHTML=views.layout(info,layer,t.moment).main;
    if(layer===2)overviewSources(info,t.moment);

  }else story.innerHTML=home||big?"":t.ask?reply(t,c,tile,guide?.followUp(t.ask)):
    info.row?frontCard(info):directory(t);
  const view=!big&&t.views?.[layer];
  if(view&&Array.isArray(view.open))story.querySelectorAll("details").forEach((d,i)=>d.open=view.open.includes(i));
  if(t.ask&&!home)page.classList.toggle("pending",!!story.querySelector(".ask-state"));
  showMapAnswer(t);
  if(besideMap){
    local.show(t.mapOrigin.mapView);
    const tools=story.querySelector(".eyebrow .item-actions");
    tools.querySelector(".map-link")?.remove();
    tools.insertAdjacentHTML("afterbegin",button("near-list",ic("back")+"לרשימה","tiny"));
    $("#near-layout").scrollTop=0;
  }else if(home)showNearby(t);
  // Measure with the final map back button, which can wrap the toolbar.
  fitStory();
  displayMap();
  if(t.update)updateFollows();
  renderModal();
}

function displayMap() {
  const t=active;
  $("#geo").hidden=!t.big&&(!page.classList.contains("reading")||narrow.matches);
  if(!$("#geo").hidden){
    const info=infoOf(t);
    const timeline=layerOf(t)>1&&info.row&&!info.mapped&&
      (info.row.kind==="project"||Number.isInteger(t.moment));
    const stage=timeline?views.currentStage(info,t.moment)?.id:undefined;
    map.show(t,guide?.mapInfo(t,info)||info,zoneOf(t),stage);
  }
}
function readingPane() {
  return story.querySelector(".brief-body,.listing,.discovery-body")||story;
}
function changeDepth(n) {
  if(!(rowOf(active)||guide?.reading(active))||![1,2,3].includes(n))return;
  if(layerOf(active)===n&&!active.big&&!panel.open)return;
  remember();
  Object.assign(active,{layer:n,big:false,doc:null,y:active.views?.[n]?.y||0});
  display();
}

// A session records only public routes and source positions. Unsent drafts,
// user-entered questions, responses, and map coordinates stay in memory.
function publicState(t) {
  const {uid,key,browse,topic,zone,big,records,y,mapY,doc}=t;
  const preview=t.preview;
  return {uid,slot:t.slot,key,browse,topic,zone,big,records,y,mapY,update:t.update,from:t.from,layer:layerOf(t),
    published:t.published,...guide?.state(t),
    views:t.views,desk:t.desk,moment:t.moment,compare:t.compare,wide:t.wide,preview:preview&&{id:preview.id,page:preview.page,record:preview.record,zoom:preview.zoom},
    doc:doc&&!t.ask?{id:doc.id,record:doc.record,page:doc.page,openedPage:doc.openedPage,zoom:doc.zoom,y:doc.y,left:doc.left}:null};
}
function restored(s) {
  if(!s||typeof s.uid!=="string"||s.key&&typeof s.key!=="string")return;
  const row=infoOf(s).row;
  if(s.key&&!row||s.topic&&!c.topics.labels.has(s.topic)||s.zone&&!c.zones.has(s.zone))return;
  const t=publicState(s);
  if(row&&t.preview){
    const link=views.documents(c.describe(row),t.moment).find(link=>link.doc===t.preview.id);
    if(link&&documentId(link.doc)&&Number.isSafeInteger(t.preview.page)&&t.preview.page>0)t.preview.title=link.title;
    else t.preview=null;
  }
  if(t.doc) {
    const source=row&&views.documents(c.describe(row),t.moment).find(link=>link.doc===t.doc.id);
    if(!source||!documentId(t.doc.id)||!Number.isSafeInteger(t.doc.page)||t.doc.page<1)t.doc=null;
    else {
      t.doc.title=source?.title||"מסמך המקור";
      if(!c.records.has(t.doc.record))t.doc.record="";
    }
  }
  return t;
}
function route(t) {
  const r=rowOf(t), url=new URL(location.pathname,location.origin);
  if(ragMode)url.searchParams.set("rag",ragMode);
  if(r)url.searchParams.set(r.kind,r.id);
  else if(t.topic)url.searchParams.set("topic",t.topic);
  else if(t.zone)url.searchParams.set("area",t.zone);
  else if(t.browse)url.searchParams.set("browse",t.browse);
  if(t.topic&&t.records)url.searchParams.set("list","records");
  if(layerOf(t)>1&&Number.isInteger(t.moment)){
    const info=infoOf(t);
    const stage=info.row&&views.currentStage(info,t.moment);
    if(stage)url.searchParams.set("at",stage.id);
  }
  if(t.published)url.searchParams.set("published","1");
  guide?.write(t,url.searchParams);
  if(guide?.reading(t))url.searchParams.set("layer",layerOf(t));
  if(r&&(layerOf(t)>1||defaultLevel(r)!==layerOf(t)))url.searchParams.set("layer",layerOf(t));
  if(r&&t.update&&layerOf(t)===1)url.searchParams.set("update",t.update);
  if(t.big)url.searchParams.set("map","1");
  if(t.big&&layerOf(t)>1&&r?.kind==="project"){
    const stage=c.stages.get(r.id)?.[t.moment];
    if(stage)url.searchParams.set("at",stage.id);
    if(stage&&t.compare&&c.data.events[t.compare]?.issue===r.id&&t.compare!==stage.id){
      url.searchParams.set("compare",t.compare);
    }
  }
  return url.pathname+url.search;
}
// Shared links identify a public item and selection, never the tab session.
function shareLink(t,info,level) {
  const url=new URL(route(t),location.href),q=url.searchParams;
  q.delete("rag");
  if(info.row&&level===3){
    if(t.desk?.map&&!t.big&&!t.doc)q.set("panel","map");
    if(["progress","native"].includes(t.desk?.mode))q.set("mode",t.desk.mode);
    else if(t.desk?.study!=null)q.set("study",Number(t.desk.study)+1);
  }
  const file=t.doc||(level===3&&t.preview);
  if(file&&info.row){
    if(!views.documents(info,t.moment).some(d=>d.doc===file.id))return null;
    q.set(t.doc?"source":"preview",file.id);
    q.set("page",file.page);
  }
  return url.href;
}
function fromURL() {
  const params=new URLSearchParams(location.search), hash=new URLSearchParams(location.hash.slice(1));
  if(privateReader&&!guide&&params.has("investigation"))return {uid:uid(),layer:1};
  let key;
  for(const [kind,id] of [...hash,...params]) {
    if(c.items.has(kind+":"+id)){key=kind+":"+id;break;}
  }
  const section=params.get("section")||"";
  if(!key&&section.startsWith("insights-")&&c.items.has("insight:"+section.slice(9)))key="insight:"+section.slice(9);
  const t={uid:uid(),key,big:params.get("map")==="1",published:params.get("published")==="1"};
  const update=Number(params.get("update"));
  if(key&&Number.isSafeInteger(update)&&update>0)t.update=update;
  const requested=Number(params.get("layer"));
  t.layer=[1,2,3].includes(requested)?requested:["records","details"].includes(params.get("view"))?3:section?2:defaultLevel(rowOf(t));
  if(!key) {
    if(["insights","finance","officials","topics"].includes(section))t.browse=section;
    else if(c.topics.labels.has(params.get("topic")))t.topic=params.get("topic");
    else if(c.zones.has(params.get("area")))t.zone=params.get("area");
    else if(directoryLabel(params.get("browse"))||params.get("browse")==="saved")t.browse=params.get("browse");
    if(guide&&t.browse==="discover")Object.assign(t,guide.parse(params));
    t.layer=guide?.reading(t)?([2,3].includes(requested)?requested:1):isHome(t)||t.browse==="saved"?1:2;
    if(isHome(t))t.big=false;
    if(t.topic&&params.get("list")==="records")t.records=true;
  }else if(!t.published&&key.startsWith("question:")&&guide?.entries?.has(key.slice(9))){
    Object.assign(t,{browse:"discover",investigation:key.slice(9),key:undefined});
  }
  const info=infoOf(t);
  if(!info.row)return t;
  if(t.layer>1&&params.has("at")){
    const i=milestones(c,info).findIndex(e=>e.id===params.get("at"));
    if(i>=0)t.moment=i;
    const other=params.get("compare");
    if(t.big&&i>=0&&info.row.kind==="project"&&other&&other!==params.get("at")&&
       c.data.events[other]?.issue===info.row.id)t.compare=other;
  }
  if(t.layer===3){
    const mode=params.get("mode"),study=Number(params.get("study"))-1;
    if(info.record&&["progress","native"].includes(mode))t.desk={mode};
    else if(Number.isInteger(study)&&views.examine(info,t.moment).checks?.[study]?.study)t.desk={study:String(study)};
    if(info.record&&params.get("panel")==="map")t.desk={...t.desk,map:true};
  }
  if(params.has("source")||t.layer===3&&params.has("preview")){
    const field=params.has("source")?"doc":"preview";
    t[field]={id:params.get(field==="doc"?"source":"preview"),page:Number(params.get("page")),record:context(t)};
    return restored(t);
  }
  return t;
}
function save() {
  try{sessionStorage.setItem(storageKey,JSON.stringify({active:active.uid,tabs:tabs.map(t=>t.ask?{uid:t.uid,from:t.from}:publicState(t))}));}catch{}
}
function capture() {
  if(!$("#desk").hidden)desk.snapshot();
  active.y=readingPane().scrollTop;
  if(rowOf(active)&&!active.big){
    active.views??={};
    active.views[layerOf(active)]={y:active.y,open:[...story.querySelectorAll("details")].flatMap((d,i)=>d.open?[i]:[])};
  }
  if(active.doc&&panel.open) {
    active.doc.y=panel.scrollTop;
    active.doc.left=panel.querySelector(".page-image")?.scrollLeft||0;
  }
  const slot=active.doc?.step||active.slot||active.uid;
  if(active.explore||active.ask||active.near||active.mapOrigin||active.listQuery||active.draft||active.returnKey||active.mapRadius){
    // Keep source history separate from the live map tab and answer.
    const {draft,listQuery,returnKey}=active;
    if(active.explore)privateViews.set(slot,{...active});
    else if(active.ask)privateViews.set(slot,{...active,mapView:undefined});
    else if(active.near)privateViews.set(slot,active.doc?{...active}:active);
    else privateViews.set(slot,{transient:{draft,listQuery,returnKey,mapRadius:active.mapRadius,mapOrigin:active.mapOrigin}});
    if(privateViews.size>50)privateViews.delete(privateViews.keys().next().value);
  }else privateViews.delete(slot);
}
function remember() {
  capture();
  history.replaceState({...publicState(active),previousTab:history.state?.previousTab,
    mapStep:!!active.big&&history.state?.mapStep,sourceStep:!!active.doc&&history.state?.sourceStep},"",route(active));
  save();
}
function display(push=true,initial=false) {
  requests?.dismiss();
  if(!initial)$("#route-notice").hidden=true;
  clearPopup();
  const snapshot=publicState(active);
  const previous=history.state;
  if(push&&previous?.uid!==active.uid)snapshot.previousTab=previous?.uid;
  if(!push&&previous?.uid===active.uid)snapshot.previousTab=previous.previousTab;
  if(!push&&active.doc&&history.state?.sourceStep)snapshot.sourceStep=history.state.sourceStep;
  if(active.big&&previous?.uid===active.uid&&previous.slot===active.slot&&
     (push?!previous.big:previous.mapStep))snapshot.mapStep=true;
  history[push?"pushState":"replaceState"](snapshot,"",route(active));
  if(push&&snapshot.previousTab)active.openLength=history.length;
  render();
  if(!panel.open&&!initial)page.focus({preventScroll:true});
  readingPane().scrollTop=active.y||0;
  save();
}
function navigate(fields) {
  remember();
  // Only a radius the resident explicitly chose follows this tab. A new
  // point must never inherit the old address, filters or source selection.
  const mapRadius=active.near?.preset??active.mapRadius;
  const replace=!!active.explore;
  const next={uid:active.uid,from:active.from,slot:uid(),mapRadius,...fields};
  if(fields.investigation&&fields.layer===1&&isHome(active)&&active.near?.pin&&!panel.open)
    next.mapOrigin=active;
  if(isHome(next)&&mapRadius&&!next.near)next.near={radius:mapRadius,preset:mapRadius};
  tabs[tabs.indexOf(active)]=next;
  active=next;
  // A selection in Discovery completes the detour. Back returns directly
  // to the originating brief, list, map or answer.
  display(!replace);
}
function addTab(keyboard){
  if(tabs.length>=tabLimit)return showTopics(true);
  remember();
  active={uid:uid(),from:active.uid,layer:1};
  tabs.push(active);
  display();
  if(keyboard)$("#top textarea").focus();
}
function pick(id) {
  const found=tabs.find(t=>t.uid===id);
  if(!found||found===active)return;
  remember();
  active=found;
  display();
}
// Following an item keeps the reading depth. Only the overview action can advance to the desk.
function visit(key,level=layerOf(active),mapOrigin) {
  if(key?.startsWith("question:")&&guide?.jump(key.slice(9)))return;
  const row=c.items.get(key);
  if(!row)return;
  const followKey=managedReader&&row.kind==="question"?"published:"+row.id:key;
  if(c.subscriptions.has(followKey)){
    c.subscriptions.save(followKey,c.version(row));
    follows.read(followKey);
  }
  if(active.key===key){
    if(level!==layerOf(active))return changeDepth(level);
    if(level===2&&row.kind==="record"&&views.currentStage(infoOf(active),active.moment)?.record!==row.id)
      return navigate({key,layer:level});
    if(panel.open)closeModal();
    return;
  }
  // The question can show a different subset and order of the project's stages.
  const origin=active.explore?.origin||active;
  if(level===2&&row.kind==="project"&&rowOf(origin)?.kind.endsWith("question")){
    const stage=views.currentStage(infoOf(origin),origin.moment);
    if(stage?.issue===row.id){
      const moment=c.stages.get(row.id)?.findIndex(e=>e.id===stage.id);
      if(moment>=0)return navigate({key,layer:level,moment});
    }
  }
  navigate({key,layer:level,mapOrigin});
}
function findZone(id){
  if(!isHome(active)||panel.open)navigate({layer:1});
  if(!local.zone(id))directoryTab({zone:id});
}
function directoryTab(fields){
  if(fields.browse&&fields.browse===active.browse&&!active.investigation&&!active.explore&&!panel.open)return;
  navigate({...fields,layer:2});
}
function closeModal() {
  requests.dismiss();
  if(active.doc) {
    if(history.state?.sourceStep)return history.back();
    dismissSource();
    return remember();
  }
  if(popup) {
    const {opener}=popup;
    clearPopup();
    renderModal();
    opener.focus({preventScroll:true});
  }
}
function dismissSource() {
  active.doc=null;
  renderModal();
  const opener=returnFocus?.isConnected ? returnFocus : panel.open?panel.querySelector(".close"):page;
  returnFocus=null;
  opener.focus({preventScroll:true});
}
function openDoc(source,opener) {
  if(!documentId(source.doc))return;
  remember();
  const alreadyOpen=!!active.doc;
  if(!popup?.references)clearPopup();
  returnFocus=opener||document.activeElement;
  const record=source.record??context(active);
  active.sourceDraft="";
  active.doc={id:source.doc,page:Number(source.page)||1,title:source.title,wide:false,
    step:active.ask||active.near?(active.doc?.step||uid()):undefined,
    record:c.records.has(record)?record:""};
  if(!alreadyOpen)history.pushState({...publicState(active),sourceStep:active.doc.step||true},"",route(active));
  renderModal();
  remember();
}
function showPage(page,control="[data-pages]") {
  const doc=active.doc;
  if(!doc?.meta||!Number.isInteger(page)||page<1||page>doc.meta.pages)return;
  // Drafts stay bound to a single page while paging through this file.
  doc.drafts??=new Map();
  if(active.sourceDraft)doc.drafts.set(doc.page,active.sourceDraft);
  else doc.drafts.delete(doc.page);
  active.sourceDraft=doc.drafts.get(page)||"";
  Object.assign(doc,{page,y:0,left:0,wide:false});
  renderModal(control);
  remember();
}

function action(target,keyboard=false) {
  const {do:a,key}=target.dataset, t=active;
  if(a==="connection-view"&&t.explore){
    story.innerHTML=discoveryPage(t,target);
    const previous=target.dataset.return;
    (previous&&story.querySelector(`[data-view="${previous}"]`)||story.querySelector("#connections button"))?.focus({preventScroll:true});
    return;
  }
  if(key&&target.closest?.(".listing,.discovery-body"))t.returnKey=key;
  switch(a) {
    case "resident-guide":
      if(target.dataset.action==="proof")return changeDepth(3);
      return guide?.act(t,target);
    case "go":case "related":{
      if(!t.explore)return visit(key,popup?.tracking?1:layerOf(t));
      const origin=t.explore.origin,row=c.items.get(key);
      if(target.dataset.moment!==undefined)return navigate({key,layer:2,moment:Number(target.dataset.moment)});
      const depth=layerOf(origin);
      const level=depth>1&&(rowOf(origin)||guide?.reading(origin))&&!c.describe(row).mapped?depth:defaultLevel(row);
      return visit(key,level,isHome(origin)&&origin.near?.pin?origin:undefined);
    }
    case "depth": {
      const level=Number(target.dataset.depth);
      if(level<layerOf(t))return changeDepth(level);
      return;
    }
    case "moment":{
      const index=Number(target.dataset.index);
      if(rowOf(t)?.kind==="project"&&index!==t.moment){t.preview=null;t.desk=null;}
      t.moment=index;
      const track=story.querySelector(".chronology");
      const info=infoOf(t);
      track.innerHTML=chronology(c,refs,info,t.moment,brief(info));
      overviewSources(info,t.moment);
      if(t.investigation||info.row.kind==="project")fitStory();
      if(info.record)depth.innerHTML=depthBar(t,info);
      const turn=target.dataset.turn;
      track.dataset.turn=turn||"";
      const selected=track.querySelector('.moment[aria-pressed=true]');
      const pager=turn&&track.querySelector(`[data-turn="${turn}"]:enabled`);
      (pager||selected).focus({preventScroll:true});
      if(!turn&&narrow.matches)track.querySelector(".moment-caption").scrollIntoView({block:"nearest"});
      return remember();
    }
    case "wider":return changeDepth(2);
    case "proof":
      if(guide?.reading(t))return changeDepth(3);
      if(layerOf(t)===2&&depth.contains(target))return visit(key,3);
      return;
    case "retry-desk":desk.stop();return desk.show(t,infoOf(t));
    case "all-questions":requests.dismiss();return desk.toggleQuestions();
    case "archive":return chooseArchive(target);
    case "maintained":return directoryTab({browse:"discover"});
    case "directory":return directoryTab({browse:"discover",classic:managedReader});
    case "published":return navigate({key,layer:1,published:true});
    case "brief":{
      const nearby=target.closest?.("#near-results .nearby-picks");
      if(nearby)t.nearReturn={key,top:$("#near-layout").scrollTop,results:$("#near-results").scrollTop};
      return visit(key,1,nearby?t:undefined);
    }
    case "ask-map":return navigate({layer:1,draft:t.ask?.query});
    case "find-zone":return findZone(key);
    case "account":return openAccount();
    case "share":{
      requests.dismiss();
      const selection=desk.inspected(t,true),info=infoOf(selection),level=layerOf(t);
      return openShare({opener:target,city:c.name,municipality:c.city,title:caption(selection),t:selection,info,level,brief,views,popup,
        source:primarySource(info),compare:c.data.events[selection.compare],link:shareLink(selection,info,level),
        reviewed:!popup&&!selection.doc&&guide?.share(selection)});
    }
    case "expand-doc":if(t.preview)return openDoc({...t.preview,doc:t.preview.id},target);return;
    case "home":
      if(!isHome(t))return navigate({layer:1});
      // Panning and zooming change the map even before a pin is placed.
      if(t.mapView)local.clear();
      resetNearbySize();$("#near-layout").scrollTop=0;
      return;
    case "topics-list":return showTopics();
    case "dismiss-topics":return topicList.close();
    case "dismiss-notice":$("#route-notice").hidden=true;return page.focus();
    case "new":return addTab(keyboard);
    case "ask-filter":{
      const query=$(".list-filter input").value.trim(),input=$("#top textarea");
      if(!query)return;
      if(input.value.trim()&&input.value.trim()!==query){
        story.querySelector(".no-matches span").textContent=" יש טיוטה בשורת החיפוש. נקו אותה לפני העברת הסינון.";
        return input.focus();
      }
      input.value=query;
      input.focus();
      input.dispatchEvent(new Event("input",{bubbles:true}));
      return;
    }
    case "clear-filter":{
      const field=$(".list-filter input");
      field.value="";field.dispatchEvent(new Event("input",{bubbles:true}));field.focus();
      return;
    }
    case "pick":if(topicList.open)topicList.close();return pick(key);
    case "remove": {
      const i=tabs.findIndex(tab=>tab.uid===key);
      if(i<0||tabs.length===1)return;
      if(topicList.open)topicList.close();
      capture();
      const [removed]=tabs.splice(i,1);
      for(const [slot,view] of privateViews)if(view.uid===key){
        view.ask?.controller?.abort();
        privateViews.delete(slot);
      }
      if(removed===active){
        const next=tabs.find(item=>item.uid===removed.from)||tabs[Math.min(i,tabs.length-1)];
        // Closing a fresh child tab should not leave its opener twice in
        // browser history. The popstate handler restores the previous view.
        // Embedded maps may have added a child history entry. In that case
        // Back would navigate only the frame and strand the removed tab.
        if(history.state?.previousTab===next.uid&&history.length===removed.openLength){
          window.addEventListener("popstate",()=>$("#top .current")?.focus({preventScroll:true}),{once:true});
          return history.back();
        }
        active=next;
      }
      display(false);
      if(!panel.open)$("#top .current")?.focus({preventScroll:true});
      return;
    }
    case "saved":return showTracking();
    case "dismiss-connections":return returnFromDiscovery(t);
    case "map-finding":{
      const origin=t.explore.origin;
      tabs[tabs.indexOf(t)]=active=origin;
      display(false);
      return local.selectFinding(origin.mapView,target.dataset.finding);
    }
    case "discover":
      if(target.classList?.contains("discover"))return openDiscovery(t);
      return directoryTab({browse:"discover",classic:managedReader});
    case "services":case "finance":case "officials":case "projects":
    case "insights":case "topics":case "records":case "areas":case "questions":
      return directoryTab({browse:a});
    case "zone": case "topic":{
      const id=(a==="zone"?"area":"topic")+":"+key;
      if(c.subscriptions.has(id)&&watched(id)){
        c.subscriptions.save(id,watchVersion(watched(id)));
        follows.read(id);
      }
      return directoryTab({[a]:key});
    }
    case "show-questions": case "show-records":
      t.records=a==="show-records";t.y=0;return display(false);
    case "summary":return changeDepth(1);
    case "map":
      // Only pop a map that we opened ourselves. A shared map link can be
      // the first entry in this tab and must close inside the Reader.
      if(t.big&&history.state?.mapStep)return history.back();
      remember();
      if(t.big){t.big=false;t.y=t.mapY;delete t.compare;}
      else {t.mapY=t.y;t.big=true;t.y=0;}
      display(t.big);
      return;
    case "retry-map":
      if(!c.geo)return loadMap();
      return map.retry();
    case "references":{
      const info=infoOf(t),body=document.createElement("div");
      body.innerHTML=sourceList(target.dataset.support?brief(info).more.documents:brief(info).references,true);
      return openInfo({opener:target,title:info.title,label:target.textContent,icon:"book",body,references:true});
    }
    case "source":{
      return openDoc(target.dataset,target);
    }
    case "close":return closeModal();
    case "prev":return showPage(t.doc.page-1,"[data-do=prev]:enabled");
    case "next":return showPage(t.doc.page+1,"[data-do=next]:enabled");
    case "first-page":return showPage(t.doc.openedPage);
    case "zoom":zoomPage(content,t.doc);return remember();
    case "retry-doc":t.doc.error=false;t.doc.meta=null;return renderModal("[data-pages]");
    case "save":{
      const row=watched(key);
      if(!row)return;
      const area=target.closest(".item-actions")||story;
      const index=[...area.querySelectorAll(".save")].indexOf(target);
      if(follows.subscribed(key))return showTracking(null,key);
      const adding=!c.subscriptions.has(key);
      const first=adding&&!c.subscriptions.entries().length;
      const saved=toggleFollow(key);
      const notice=$("#route-notice");
      if(!saved||first){
        notice.dataset.bookmark=saved?"saved":"error";
        notice.setAttribute("role",saved?"status":"alert");
        const summary=saved?"הפריט נשמר בדפדפן הזה.":"לא ניתן לעדכן את המעקב. בדקו שהדפדפן מאפשר שמירת נתונים ונסו שוב.";
        notice.innerHTML=`<span>${summary}</span>
          ${saved?button("saved","למעקב שלי","tiny outline"):""}
          ${button("dismiss-notice",ic("close"),"tiny",'aria-label="סגירת ההודעה"')}`;
        notice.hidden=false;
      }else if(notice.dataset.bookmark)notice.hidden=true;
      if(!saved)return;
      const buttons=area.querySelectorAll(".save");
      (buttons[Math.min(index,buttons.length-1)]||story.querySelector("button")).focus({preventScroll:true});
      return;
    }
    case "retry-ask":return requests.retry(t);
    case "near-list":
      closeMapAnswer();
      if(restoreNearbyChoice())return;
      return ($("#near-results .nearby-picks .choice:not([hidden])")||page).focus({preventScroll:true});
    case "previous":
      if(!t.ask?.onMap)return history.back();
      closeMapAnswer();
      return ($("#near-results .all-nearby summary,#near-results .study-filters summary")||page).focus({preventScroll:true});
  }
}
async function loadMap(initial,outline) {
  c.mapFailed=false;
  // This same request supplies the dated source directory used by
  // saved extracts. An answer may arrive before the map is ready.
  c.sourcesReady=(initial?initial.then(data=>{
    if(data)c.setGeography(data);
    else c.mapFailed=true;
  }):geography(c)).catch(()=>{c.mapFailed=true;});
  // The catalogue can finish before either geography response.
  outline?.then(data=>{
    if(data?.city===c.city&&active&&isHome(active)&&!c.geo&&!c.mapFailed)local.overview(data);
  });
  await c.sourcesReady;
  local.directoryReady(c);
  if(!active)return;
  requests?.mapReady();
  if(isHome(active))return showNearby(active);
  const info=infoOf(active);
  if(["map-question","renter-question"].includes(info.row?.kind)||active.browse==="areas"||active.zone) {
    if(!info.row||layerOf(active)===1){
      story.innerHTML=info.row?frontCard(info):directory(active);
      fitStory();
    }
  } else if(!isArticle(active)) {
    // Keep buttons under the pointer in place while the map finishes loading.
    for(const card of story.querySelectorAll(".tile[data-key]")) {
      const row=c.items.get(card.dataset.key);
      if(!row||!c.describe(row).mapped)continue;
      card.innerHTML=tileContent(row,false);
    }
    const grid=story.querySelector(".listing");
    if(grid)fitListing(grid);
  }
  if(!$("#geo").hidden)displayMap();
}
function setupNearby(data){
  trackMapMarkers($("#reader-home"));
  local=nearby(data,choice,()=>{requests?.dismiss();closePlace();closeMapAnswer();resetNearbySize();},openInfo,navigate,
    input=>{
      const area={...input};
      const zone=area.zone&&watched("area:"+area.zone);
      if(zone||c.geo.local_map.objects[area.zone]?.layer==="neighborhoods"){
        area.comparisons=areaPages(c,area.zone,area.features,refs);
        input.comparisons=area.comparisons;
        area.records=zone?.records.map(r=>r.id)||[];
        area.features=[];
        area.questions=[];
      }
      const story=featureStory(c,area.feature,area.site,refs);
      if(story){
        area.site=story.site;
        area.records=story.records;
        area.questions=[];
      }
      const focused=reviewedFeature(area.feature);
      if(focused?.length){
        area.records=[];
        area.questions=[];
      }
      const cards=highlights(c,brief,guide,area);
      const limit=focused?.[0]?.locations.get(area.feature)||reviewedFeature(area.zone)?.[0]?.locations.get(area.zone);
      return {title:story?.title,limit:limit||(area.comparisons?.size?"הגבול במפה משמש להתמצאות. יש לבדוק מגרש לפי התשריט המחייב וטבלת הזכויות.":""),
        watch:zone?followButton(zone):"",cards:cards.join("")};
    },managedReader);
}
async function start() {
  watchSourceLinks(document);
  $("#near-tools").insertAdjacentHTML("afterbegin",town);
  const nearInfo=$("#near-info");
  nearInfo.innerHTML=ic("info");
  nearInfo.onclick=()=>{
    const body=document.createElement("div");
    body.className="place-notes";
    body.textContent=$("#near-status").textContent;
    local?.legend(body);
    const provider=$("#near-provider");
    if(provider.dataset.provider){
      const local=provider.dataset.provider==="local";
      const action=document.createElement("button");
      action.type="button";action.className="tiny outline";action.id="near-map-switch";
      action.textContent=local?"חזרה ל־GovMap":"בחירה במפת גיבוי מקומית";
      const note=document.createElement("p");
      note.textContent=local?"המפה המקומית מבוססת על OpenStreetMap. הכיסוי חלקי.":
        "אם GovMap מתעכבת, המפה תמשיך לנסות להיטען. מפת גיבוי מבוססת OpenStreetMap זמינה לבחירתכם בלבד.";
      action.onclick=()=>{closeModal();provider.click();};
      body.append(note,action);
    }
    openInfo({opener:nearInfo,label:nearInfo.title,title:"מפת "+c.name,icon:"info",body});
  };
  document.body.classList.add("resident-first");
  if(managedReader){
    // Reload the page and its authorised catalogue together on a change of identity.
    window.addEventListener("reader-account-change",()=>{
      // Restore the list through its public route, without saving account
      // details, pending notification choices or a private question.
      if(panel.dataset.view==="following"&&(panel.open||$("#identity").dataset.from==="following")){
        const url=new URL(location.pathname,location.origin);
        url.searchParams.set("browse","saved");
        history.replaceState(history.state,"",url);
        closeModal();
      }
      location.reload();
    });
    window.addEventListener("pageshow",e=>{if(e.persisted)location.reload();});
  }
  const catalog=load();
  // The managed gateway serves one municipality. Fetch its map alongside
  // the catalogue, retaining setGeography's city check and the retry path.
  const initialMap=managedReader?json("/context-api/resident-geography?research=1&progress_preview=1",45000).catch(()=>null):null;
  // A cold visit can spend seconds loading questions and sources. Start
  // the map from the boundary alone as soon as the connection falls behind.
  const outline=initialMap&&!location.search&&!location.hash&&window.readerMapProvider!=="local"
    ?Promise.race([initialMap,new Promise(resolve=>setTimeout(resolve,200))]).then(data=>{
      if(data===undefined)return json("/context-api/resident-geography?view=overview",6000).catch(()=>null);
      return data&&{city:data.city,name:data.name,local_map:{municipality_area:data.local_map?.municipality_area}};
    })
    :null;
  const first=outline&&await Promise.race([outline,catalog.then(()=>null)]);
  let opening;
  if(first?.local_map?.municipality_area?.geometry){
    opening=active={uid:uid(),layer:1};
    tabs=[opening];
    setupNearby(first);
    $("#top").inert=true;
    $("#top").innerHTML=toolbar(opening,false,first.name);
    $("#near-info").disabled=true;
    page.className="home";
    document.body.dataset.layer=1;
    story.hidden=true;
    $("#reader-home").hidden=false;
    latest.replaceChildren(story.querySelector(".loading"));
    showHomeMap(opening);
    local.overview(first);
  }
  c=await catalog;
  if(opening&&first.city!==c.city)throw Error("Wrong city");
  const municipality=new URL(location.href).searchParams.get("municipality");
  if(municipality&&municipality!==c.city){
    // Only a verified public directory entry may point to another collection.
    const cities=await archiveCities().catch(()=>null);
    const name=cities&&[cities.reviewed,cities.documents].find(group=>group&&Object.hasOwn(group,municipality))?.[municipality];
    story.innerHTML=`<article class="route-notice"><h1>הקישור מפנה לרשות אחרת</h1>
      <p>החיפוש כאן כולל רק מקורות של ${esc(c.name)}.</p>
      ${name?`<a href="${esc(archiveLink(municipality,cities))}">למאגר של ${esc(name)}</a>`:"<p>לא ניתן לאתר את הרשות במאגר כעת.</p>"}
      <a href="?browse=discover">בחירת רשות אחרת</a><a href="./">לחיפוש ב${esc(c.name)}</a></article>`;
    return;
  }
  refs=sources(c);
  // Earlier local bookmarks used the same namespace as private questions.
  // Only move an exact public version. Private revision IDs stay private.
  if(managedReader){
    for(const [key,version] of c.subscriptions.entries()){
      if(!key.startsWith("question:"))continue;
      const row=c.items.get(key),dest="published:"+key.slice(9);
      if(row&&c.version(row)===version&&(c.subscriptions.has(dest)||c.subscriptions.save(dest,version)))
        c.subscriptions.save(key,null);
    }
  }
  // Only independently assembled private editions carry this extension.
  if(c.data.resident_questions){
    const {residentGuide}=await import("./resident-guide.js");
    guide=residentGuide(c,{navigate,updateFollows,brief,refs});
  }
  // Reviewed overviews can exist before the first event. Give these subjects
  // the existing project view without adding entries to decision history.
  for(const issue of c.issues.values()){
    if(!issue.source_overview||c.byIssue.has(issue.id))continue;
    const lead=issue.source_checks?.find(s=>s.id===issue.source_overview&&s.text===issue.status);
    if(!lead?.sources?.length||!refs.part(lead).length)continue;
    const row={kind:"project",id:issue.id,title:issue.title,records:[],detail:{},rank:c.projects.length,
      terms:[issue.place,issue.status,...(issue.source_aliases||[])].join(" ")};
    c.byIssue.set(row.id,row.records);
    c.projects.push(row);
    c.items.set(keyOf(row),row);
  }
  follows=tracking(c,{watched,watchTile,updatesPanel:()=>guide?.entries?guide.updates():"",toggle:toggleFollow,changed:updateFollows,
    openItem:(key,update)=>{
      closeModal();
      if(key)navigate({key,layer:1,update});
      else {
        if(!isHome(active))navigate({layer:1});
        $("#top textarea")?.focus();
      }
    }});
  views=layers(c,refs,{sourceList,detailStory,brief});
  function pickPoint(tab,{x,y},level,frame){
    if(tab!==active||active.doc||![x,y,level].every(Number.isFinite))return;
    const preset=tab.mapRadius;
    const {extent,provider}=frame?.contentWindow?.municipalMapState||{};
    const center=extent&&{x:(extent.xmin+extent.xmax)/2,y:(extent.ymin+extent.ymax)/2};
    const resolution=extent&&provider==="govmap"&&frame.clientWidth?
      (extent.xmax-extent.xmin)/frame.clientWidth:undefined;
    navigate({layer:1,near:{pin:{x,y},preset,radius:preset??500,label:""},pinView:{level,center,resolution}});
  }
  desk=investigation(c,views,{action,visit,save,openDoc,pickPoint,current:()=>active});
  map=makeMap(c,openInfo,navigate,pickPoint);
  if(!local)setupNearby(c);
  history.scrollRestoration="manual";
  let saved;
  try {saved=JSON.parse(sessionStorage.getItem(storageKey));}catch{}
  if(!Array.isArray(saved?.tabs))saved=null;
  // Some public questions only exist in the map catalogue.
  const mapRoute=/(?:area|(?:map|renter)-question)=/.test(location.href)||saved?.tabs?.some(t=>t?.zone||/^(?:map|renter)-question:/.test(t?.key))||
    c.subscriptions.entries().some(([key])=>/^(area|(?:map|renter)-question):/.test(key));
  if(mapRoute)await loadMap(initialMap);
  // The loopback Google callback returns to the Reader in the same tab.
  // Restore only the already saved public tab, never an arbitrary return URL.
  let login;
  try{
    const pending=JSON.parse(sessionStorage.getItem("reader.google"));
    sessionStorage.removeItem("reader.google");
    if(managedReader&&location.search==="?view=records"&&pending?.until>Date.now())login=pending;
  }catch{}
  const routeTab=fromURL(),openSaved=routeTab.browse==="saved"||login?.following;
  const params=new URL(location.href).searchParams;
  // Warn on incomplete bookmarks without treating the default item as evidence.
  const problem=!routeTab.key&&!routeTab.investigation&&[...new Set([...c.items.values()].map(row=>row.kind))].some(k=>params.has(k))?
    "הפריט שבקישור אינו זמין במהדורה הנוכחית. אפשר לחפש אותו לפי נושא.":
    params.has("area")&&!routeTab.zone&&!routeTab.key?"האזור שבקישור אינו זמין כרגע. אפשר לבחור אזור אחר במפה.":
    params.has("topic")&&!routeTab.topic&&!routeTab.key?"התחום שבקישור אינו זמין. אפשר לחפש לפי נושא.":
    params.has("at")&&!Number.isInteger(routeTab.moment)?"השלב המבוקש לא נמצא. מוצגת ברירת המחדל של הנושא.":
    params.has("source")&&!routeTab.doc||params.has("preview")&&!routeTab.preview?
    "לא ניתן לפתוח את המקור שבקישור. אפשר לבחור מקור מתוך הפריט.":"";
  if(problem){
    const notice=$("#route-notice");
    notice.innerHTML=`<span>${esc(problem)}</span>${button("dismiss-notice",ic("close"),"tiny",'aria-label="סגירת ההודעה"')}`;
    notice.hidden=false;
  }
  const stopToken=location.hash.match(/^#unsubscribe=([\w-]{32})$/)?.[1];
  if(openSaved)delete routeTab.browse;
  tabs=[];
  try {
    tabs=(saved?.tabs||[]).map(restored).filter(Boolean).slice(0,tabLimit);
  } catch {}
  // Reload an existing tab, or open a direct URL in the current slot.
  const selected=tabs.find(t=>t.uid===history.state?.uid);
  const slot=selected||tabs.find(t=>t.uid===saved?.active)||tabs[0];
  for(const t of tabs)if(t.browse==="saved")delete t.browse;
  if((openSaved||login)&&slot&&!slot.doc)active=slot;
  else if(selected&&!problem&&!routeTab.doc&&!routeTab.preview&&!routeTab.desk&&route(selected)===route(routeTab))active=selected;
  else if(slot){
    active={...routeTab,uid:slot.uid,from:slot.from,slot:uid()};
    tabs[tabs.indexOf(slot)]=active;
  }else{
    active=routeTab;
    tabs=[active];
  }
  if(opening&&isHome(active)){
    // Reuse the same map view and pin handlers when restoring the tab ID.
    tabs[tabs.indexOf(active)]=active=Object.assign(opening,active);
  }
  requests=connectQuestions({
    c,choice,visit,openDoc,managedReader,guide,findZone,reviewed:query=>!panel.open&&guide?.exact(query),context:()=>searchSelection(desk.inspected(active),panel.open),
    scopeOwner:()=>active.doc||popup||active,
    current:()=>active,home:()=>isHome(active)&&!panel.open,local,
    source:()=>{const t=desk.inspected(active),info=infoOf(t);
      const stage=info.row&&layerOf(t)>1&&views.currentStage(info,t.moment);
      return info.row&&(stage&&refs.forEvent(stage)[0]||primarySource(info,brief(info)));},
    selectPlace:place=>{
      if(!isHome(active)||panel.open)navigate({layer:1});
      local.select(place);
    },
    openDirectory:(kind,key)=>directoryTab({[kind]:key}),
    command:a=>{
      if(panel.open){active.doc=null;clearPopup();renderModal();}
      action({dataset:{do:a}});
    },
    submit:ask=>{
      if(!managedReader&&guide?.search&&!panel.open&&active.browse==="discover"&&!active.classic&&!ask.selection&&!ask.wide){
        ask.state="reviewed";
        return guide.search(ask.query);
      }
      // Keep a pointer to an open research card without sending its prose
      // to the model or using it as evidence for another page.
      if(!panel.open&&!ask.selection&&!ask.wide)ask.card=infoOf(active).mapped?.id;
      if(managedReader&&isHome(active)&&active.near?.pin&&ask.selection?.entries!==undefined&&
          (!panel.open||popup?.preview||popup?.mapTools)){
        if(panel.open)closeModal();
        $("#top textarea").blur();
        active.ask?.controller?.abort();
        ask.onMap=true;
        active.ask=ask;
        active.wide=false;
        requests.syncPlace();
        resetNearbySize();
        showMapAnswer(active);
        $("#near-layout").scrollTop=$("#near-answer").scrollTop=0;
        return;
      }
      navigate({ask,layer:layerOf(active),wide:ask.wide,only:ask.only});
    },
    update:t=>{
      if(t.ask&&active.explore?.origin.ask===t.ask){
        const focused=story.querySelector("#connections :focus");
        const scroll=readingPane().scrollTop;
        const menu=currentSuggestions(t);
        active.explore.menu=menu;
        active.explore.heading=menu.heading||"מה עוד אפשר לגלות?";
        story.innerHTML=discoveryPage(active);
        readingPane().scrollTop=scroll;
        if(focused){
          const match=[...story.querySelectorAll("#connections button")].find(b=>
            b.dataset.do===focused.dataset.do&&b.dataset.key===focused.dataset.key);
          (match||readingPane()).focus({preventScroll:true});
        }
        return;
      }
      if(active!==t&&(!t.ask||t.ask!==active.ask))return;
      t=active;
      if(t.ask?.onMap)showMapAnswer(t);
      else{
        updateShare(t);
        story.innerHTML=reply(t,c,tile,guide?.followUp(t.ask));
        page.classList.toggle("pending",!!story.querySelector(".ask-state"));
      }
    }
  });
  document.addEventListener("click",e=>{
    const b=e.target.closest("[data-do]");
    if(b)action(b,e.detail===0);
  });
  story.addEventListener("keydown",e=>{
    if(e.key==="Enter"&&!e.isComposing&&e.target.matches(".list-filter input")){
      e.preventDefault();
      story.querySelector(".listing button:not([hidden]),[data-do=ask-filter]:not([hidden])")?.focus();
    }
  });
  // The card has its own scroll region above a fixed action row. Keep
  // the additional passage and its own page link together when expanded.
  story.addEventListener("toggle",e=>{
    if(e.target.matches(".short-source[open]"))e.target.scrollIntoView({block:"nearest"});
  },true);
  story.addEventListener("change",e=>{
    if(e.target.matches(".section-picker select"))directoryTab({browse:e.target.value});
  });
  story.addEventListener("input",e=>{
    if(!e.target.matches(".list-filter input"))return;
    active.listQuery=e.target.value;
    if(active.browse==="topics")syncDiscovery(active);
    active.y=0;
    const grid=story.querySelector(".listing");
    if(grid){
      grid.querySelector(".no-matches span").textContent="";
      fitListing(grid);grid.scrollTop=0;
    }
  });
  document.addEventListener("click",e=>{
    const a=e.target.closest("a[href]");
    if(!a||a.origin!==location.origin||e.ctrlKey||e.metaKey||e.shiftKey)return;
    const id=new URL(a.href).searchParams.get("record");
    if(a.pathname==="/"&&id&&c.records.has(id)){e.preventDefault();visit("record:"+id);}
  });
  panel.addEventListener("cancel",e=>{e.preventDefault();closeModal();});
  panel.addEventListener("change",e=>{if(e.target.matches("[data-pages]"))showPage(Number(e.target.value));});
  narrow.addEventListener("change",displayMap);
  window.addEventListener("pagehide",remember);
  window.addEventListener("storage",e=>{
    if(e.key===follows.storageKey)updateFollows();
    if(e.key===null||e.key==="reader.follows.v1."+c.city){
      c.reloadFollows();
      updateFollows();
    }
  });
  window.addEventListener("popstate",e=>{
    $("#share[open]")?.close();
    capture();
    const prior=tabs.find(t=>t.uid===e.state?.uid);
    const cached=privateViews.get(e.state?.sourceStep)||privateViews.get(e.state?.slot||e.state?.uid);
    const restoredTab=cached&&!cached.transient?cached:{...restored(e.state)||fromURL(),...cached?.transient};
    // A cached map is the live tab. Only the destination history entry
    // can tell us whether its source was open before the last click.
    if(prior===active&&active.slot===restoredTab.slot&&active.doc&&!e.state?.sourceStep&&
        !e.state?.doc&&route(active)===route(restoredTab)) {
      dismissSource();save();return;
    }
    if(prior) {
      const same=active===prior;
      active=prior;
      if(prior.slot!==restoredTab.slot||route(prior)!==route(restoredTab)) {
        if(prior.slot===restoredTab.slot&&prior.key&&prior.key===restoredTab.key){
          restoredTab.views=prior.views;restoredTab.preview=prior.preview;
          restoredTab.desk=prior.desk;restoredTab.moment=prior.moment;
          restoredTab.draft=prior.draft;restoredTab.camera=prior.camera;
          if(!restoredTab.big)restoredTab.y=prior.views?.[layerOf(restoredTab)]?.y||0;
        }
        tabs[tabs.indexOf(prior)]=restoredTab;
        active=restoredTab;
      } else if(same) {
        if(!e.state?.sourceStep&&!restoredTab.doc)active.doc=null;
        else if(restoredTab.doc)active.doc=restoredTab.doc;
      }
    } else {
      // History can refer to a closed tab. Reuse this one without reopening it.
      const next={...restoredTab,uid:active.uid,from:active.from};
      tabs[tabs.indexOf(active)]=next;
      active=next;
    }
    display(false);
    if(!panel.open){
      returnFocus=null;
      if(restoreNearbyChoice())return;
      if(active.returnKey){
        const target=[...story.querySelectorAll("[data-key]")].find(b=>b.dataset.key===active.returnKey);
        target?.focus({preventScroll:true});
      }
    }
  });
  if(active.update)await follows.refresh();
  display(false,true);
  if(openSaved)showTracking(stopToken);
  else if(!active.update&&c.subscriptions.entries().length)follows.refresh();
  if(!managedReader)window.addEventListener("reader-account-change",follows.refresh);
  document.addEventListener("visibilitychange",()=>{
    if(!document.hidden&&(panel.open||c.subscriptions.entries().length))follows.refresh();
  });
  if(!mapRoute)loadMap(initialMap,opening?null:outline);
}
$(".skip-link").onclick=e=>{e.preventDefault();page.focus({preventScroll:true});};
start().catch(error=>{
  console.error(error);
  if($("#top").inert){
    $("#reader-home").hidden=true;
    $("#top").replaceChildren();
    page.removeAttribute("class");
  }
  story.hidden=false;
  story.innerHTML='<h1>לא ניתן לטעון את המידע כרגע</h1><p>בדקו את החיבור ונסו לטעון שוב את העמוד שביקשתם.</p><a>טעינה מחדש</a>';
  story.querySelector("a").href=originalURL;
});
