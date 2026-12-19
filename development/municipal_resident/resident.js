import {$,load,esc,ic,mark,button,keyOf,one} from "./catalog.js";
import {nearby} from "./nearby.js";
import {geography,makeMap} from "./map.js";
import {sources,cite,external,viewer,documentId,resultSource,dataFormat} from "./sources.js";
import {controls,connectQuestions,reply} from "./questions.js";
import {dateLabel} from "/progress-timeline/question-header.js";

let c, refs, map, local, tabs=[], active, returnFocus, requests;
const page=$("#page"), panel=$("#panel"), content=$("#panel-body"), story=$("#story");
const infoBody=$("#info-body");
const narrow=matchMedia("(max-width:800px)");
let infoOwner, popup;
const storageKey="resident.views.1";
const uid=()=>crypto.randomUUID();
const rowOf=t=>c.items.get(t.key);
const infoOf=t=>c.describe(rowOf(t));
const zoneOf=t=>c.zones.get(t.zone);
const isArticle=t=>!!rowOf(t)||!!t.ask;
const context=t=>t.ask?t.ask.record:infoOf(t).insight?"":one(infoOf(t).ids);
const contextName=id=>[c.issues.get(c.records.get(id)?.issue)?.title,c.event(id)?.display_date]
  .filter(Boolean).join(" · ");
const caption=t=>t.ask?.query||infoOf(t).title||zoneOf(t)?.label||c.topics.labels.get(t.topic)||
  ({insights:"התמונה הרחבה",topics:"נושאים",areas:"אזורים",saved:"המעקב שלי",records:"החלטות",questions:"שאלות"})[t.browse]||"בסביבה שלי";
function tabTitle(t) {
  const info=infoOf(t);
  if(isHome(t)&&t.near?.label)return t.near.label;
  return info.record && tabs.some(other=>other!==t && caption(other)===caption(t))
    ? info.entry.display_date+" · "+info.entry.heading:caption(t);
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
  const fallback=({saved:"bookmark",insights:"bulb",areas:"areas",topics:"layers",questions:"talk",records:"doc"})[t.browse];
  const icon=topicIcons[topic]||fallback||(isHome(t)?"pin":t.zone?"areas":info.record?"doc":
    info.insight?"bulb":info.mapped?"areas":t.topic?"layers":"talk");
  return `<i class="tab-icon" data-icon="${icon}" aria-hidden="true">${ic(icon)}</i>`;
}
const hint=text=>text?`<p class="note">${esc(text)}</p>`:"";
const badge=text=>text?`<span class="tag">${esc(text)}</span>`:"";
const quickMap=()=>button("map",ic("pin")+"מפה","tiny quick-map");
const displayValue=value=>esc(value).replace(/\d+(?:[-–/]\d+)+/g,'<bdi dir="ltr">$&</bdi>');
const fact=(kind,label,value,icon)=>value?`<div class="${kind}"><dt>${icon?ic(icon):""}${esc(label)}</dt><dd>${displayValue(value)}</dd></div>`:"";

const back=(a,text)=>button(a,ic("back")+esc(text),"return");
const title=text=>`<h1 class="headline" id="heading">${esc(text)}</h1>`;
const questionById=(id,kind="question")=>c.items.get(kind+":"+id);
function choice(row,sub="",icon="talk") {
  if(!row)return "";
  const name=row.kind==="record"?recordName(row):row.title;
  return button("go",ic(icon)+`<span>${esc(name)}${sub?`<small>${esc(sub)}</small>`:""}</span>`+ic("arrow"),
    "choice",`data-key="${esc(keyOf(row))}"`);
}
function recordName(row) {
  return c.event(row.id).heading;
}
const go=(row,label,cls="")=>button("go",esc(label||row.title),cls,`data-key="${esc(keyOf(row))}"`);

const keyButton=(action,id,html,cls="")=>button(action,html,cls,`data-key="${esc(id)}"`);
const bigQuestions=()=>c.insights.length?c.insights:c.questions.filter(q=>q.detail.cross_topic_story);
const basics=()=>bigQuestions().slice(0,3);
const isHome=t=>!isArticle(t)&&!t.browse&&!t.topic&&!t.zone;
function navigation(t) {
  const options=[["insights","התמונה הרחבה"],["topics","נושאים"],["areas","אזורים"],
    ["questions","שאלות"],["records","החלטות"]];
  const section=isHome(t)?"insights":t.topic?"topics":t.zone?"areas":t.browse;
  return options.map(([a,name])=>button(a,name,"",a===section?'aria-current="page"':"")).join("")+quickMap();
}
const formatDate=date=>/^\d{4}-\d{2}-\d{2}$/.test(date)?date.split("-").reverse().join("."):date;
function dateContext(info,source) {
  const basis=info.row.year_basis;
  if(basis?.date)return {
    when:formatDate(basis.date),
    whenLabel:({decision:"מועד ההחלטה",document:"תאריך המסמך",stage:basis.role,source:"תאריך המקור"})[basis.kind]
  };
  if(source?.date)return {when:formatDate(source.date),whenLabel:"תאריך המקור"};
  if(info.mapped)return {when:formatDate(source?.as_of||c.geo.date),whenLabel:"מועד הבדיקה"};
  // The linked decisions can span several years. They do not date the answer.
  const dates=info.ids.map(id=>c.event(id));
  if(dates.length&&dates.every(e=>e?.observed&&!e.undatedLabel)) {
    const years=[...new Set(dates.map(e=>e.observed.slice(0,4)))].sort();
    return {when:years.length===1?years[0]:years[0]+"–"+years.at(-1),whenLabel:"החלטות קשורות"};
  }
  return {};
}
function brief(info) {
  const {insight,row,record,entry,decision,issue,answer,mapped,request}=info;
  if(info.card) {
    const {primary,...card}=info.card;
    const part=answer.parts[primary.part],url=part.sources[primary.source].url;
    return {...card,hook:"מה עדיין פתוח",primary:refs.part(part).find(s=>s.url===url&&s.page===primary.page)};
  }
  if(insight)return {
    label:insight.topic,what:insight.answer,where:c.name,whenLabel:row.card?"מתי?":"מועד הבדיקה",when:insight.reviewed,
    why:insight.next,hook:row.card?"מה עדיין פתוח":insight.nextTitle,contact:insight.contact,...row.card
  };
  if(record) {
    const latest=issue.latest===entry.id;
    return {
      label:decision?.status||record.decision_type?.label_he||record.role,
      what:latest?issue.status:entry.body.length>180?entry.heading:entry.body,
      who:issue.affected,where:issue.place,when:entry.undatedLabel||entry.display_date,
      whenLabel:entry.undatedLabel?"מתי?":dateLabel(entry.date_role),
      why:issue.gap,hook:"מה עדיין פתוח",impact:issue.why
    };
  }
  if(row.detail.awaiting_source_review)return {label:"בבדיקה",what:"התשובה ממתינה לבדיקת המקורות."};
  const action=answer?.parts.find(part=>part.kind==="record_request");
  // Use a published service summary only when it links this question, the
  // same service notice and the same contact. Keep the question's own sources.
  if(action?.service_link) {
    const review=c.insights.find(r=>r.card&&r.entry.questions.includes(row.id)&&
      r.entry.contact?.[2]&&action.text.includes(r.entry.contact[2]));
    const notice=review&&answer.parts.find(part=>part.kind==="source_update"&&part.service_link&&
      review.blocks.some(block=>block.links.some(link=>link.href===part.service_link.url)));
    if(notice)return {...review.card,label:review.entry.topic,contact:review.entry.contact,
      primary:refs.part(notice)[0],hook:"מה עדיין פתוח"};
  }
  const source=row.detail.sources?.[0]||answer?.parts[0]?.sources?.[0]||c.geo?.sources[mapped?.sources?.[0]];
  // The answer's own project can cite decisions from other projects. Only
  // derive a project from records if every linked record belongs to it.
  const linked=c.issues.get(c.records.get(info.ids[0])?.issue);
  const shared=linked&&info.ids.every(k=>c.records.get(k)?.issue===linked.id)?linked:null;
  const project=row.detail.cross_topic_story?shared:issue||shared;
  const subject=info.subject!==c.topics.labels.get("independent")&&info.subject;
  const label=request?"שאלה פתוחה למועצה":row.kind==="service-question"?"שירות לתושבים":
    row.detail.cross_topic_story?info.subject||"בין נושאים":mapped?"מידע מקומי":"שאלת תושב";
  const full=request?.request||row.detail.summary||answer?.answer||mapped?.answer||row.detail.answer||issue?.status;
  const caveat=mapped?.limit||row.detail.limitation||row.detail.record_note;
  let why=caveat||project?.gap||mapped?.next_step;
  // Keep the closing qualification visible even for longer service and comparison answers.
  const sentences=full?.split(/(?<=[.!?])\s+/u)||[];
  if(!why&&sentences.length>1)why=sentences.pop();
  const text=sentences.join(" ");
  const excerpt=text.length>230&&!row.detail.summary&&!request;
  const part=excerpt&&answer?.parts[0]?.text||text;
  // A preview ends at a complete sentence. Never cut a number, date or word.
  const closing=row.kind==="comparison-question"&&part.length>230?
    part.match(/(?:^|[.!?]\s)(.{25,220})$/u)?.[1]:"";
  const what=closing||(part.length>230?part.match(/^.{25,200}[.!?](?=\s)/u)?.[0]||part:part);
  const partial=what!==text;
  const impact=row.detail.action||action?.text||mapped?.next_step||project?.why;
  return {label,what,partial,
    whatLabel:request?.request?"מה לבקש?":partial&&answer?.parts[0]?.kind==="source_update"&&answer.parts[0].basis?.length<=55?answer.parts[0].basis:"מה ידוע?",
    who:project?.affected||subject||source?.publisher||source?.title,
    whoLabel:project?.affected?"למי זה נוגע":subject?"תחום":"מקור המידע",
    where:project?.place||c.name,whereLabel:project?.place?"איפה?":"יישוב",
    ...dateContext(info,source),
    why:why||source?.title,impact:impact&&impact!==why&&!what.includes(impact)?impact:null,
    actionable:!!(row.detail.action||action||mapped?.next_step),
    hook:!why?"מקור המידע":!caveat&&project?.gap?"מה עדיין פתוח":"מה חשוב לדעת?"};
}

// Preview only complete, short passages. A missing detail is never inferred from a nearby story.
function tile(row,changed=false) {
  return row?keyButton("go",keyOf(row),tileContent(row,changed),"tile"):"";
}
function tileContent(row,changed) {
  const info=c.describe(row),b=brief(info);
  const heading=info.record?info.entry.heading:row.title;
  const meta=[info.insight?b.who:null,b.where,b.when].filter(Boolean).map(displayValue).join(" · ");
  const short=b.what&&b.what!==heading&&!info.step?.step.warning;
  const preview=info.insight&&b.impact?b.impact:short?(b.what.length<=145?b.what:b.what.match(/^.{25,140}[.!?](?=\s)/u)?.[0]||b.what):
    info.record?b.who:row.detail.summary;
  const qualifier=!info.insight&&short&&(b.partial||preview!==b.what)?"מתוך התשובה · ":"";
  return `<span class="tile-top"><span>${esc(b.label)}</span>
    ${changed?'<span class="new-info">מידע חדש</span>':ic("arrow")}</span>
    <strong>${esc(heading)}</strong>
    ${preview?`<span class="teaser">${qualifier}${esc(preview)}</span>`:""}
    ${meta?`<small>${meta}</small>`:""}`;
}

function followButton(row,remove=false) {
  const key=keyOf(row),saved=c.subscriptions.has(key);
  const label=saved?"הסרה מהמעקב":"הוספה למעקב";
  return button("save",ic("bookmark")+(remove?"הסרה":saved?"במעקב":"+ למעקב"),"outline tiny save",
    `data-key="${esc(key)}" aria-pressed="${saved}" title="${label}" aria-label="${label} · ${esc(c.describe(row).title)}"`);
}

function primarySource(info,b) {
  if(!info.row||info.row.detail?.awaiting_source_review)return;
  return b?.primary||refs.all(info).find(s=>!dataFormat(s.url));
}
const evidenceLabel=info=>info.record?"החלטות ומקורות":info.insight?"נתונים ומקורות":"איך יודעים?";
function frontCard(info) {
  const {row,record,decision,insight}=info,b=brief(info);
  const impact=decision?.permit?"אישור הבקשה לבדו אינו מעיד שהונפק היתר או שהעבודות בוצעו.":b.impact;
  const when=b.when&&b.whenLabel&&b.whenLabel!=="מתי?"&&b.whenLabel!=="תאריך המקור"?
    b.whenLabel+" · "+b.when:b.when;
  const canExpand=!row.detail?.awaiting_source_review&&(record||insight||info.answer||info.ids.length||
    info.request?.context_question||info.mapped?.table||info.mapped?.choices?.length||row.detail.parts?.length||
    b.partial||refs.all(info).length);
  return `<article class="brief">
    <div class="row eyebrow">${record?badge(b.label):`<span class="kicker">${esc(b.label)}</span>`}
      ${quickMap()}${followButton(row)}</div>
    <div class="brief-body" tabindex="0" role="region" aria-labelledby="heading">
    ${title(info.title)}
    ${warning(info)}
    <dl class="facts">
      ${fact("where",b.whereLabel||"איפה",b.where||c.name,"pin")}
      ${fact("when","מתי",when,"time")}
      ${fact("what",b.whatLabel||"מה ידוע",b.what||"המידע אינו זמין כרגע.")}
      ${fact("who",b.whoLabel||"למי זה נוגע",b.who,"users")}
      ${fact("gap",b.hook||"מה עדיין פתוח",b.why,"help")}
    </dl>
    ${impact?`<div class="meaning"><h2>${ic("bulb")}${b.actionable?"מה כדאי לעשות?":"מה זה אומר בפועל?"}</h2><p>${esc(impact)}</p></div>`:""}
    ${b.contact?.[2]?`<a class="contact" href="tel:${esc(b.contact[2])}">${esc(b.contact[0])} · <bdi>${esc(b.contact[2])}</bdi></a>`:""}
    </div>
    <div class="row actions">
      ${canExpand?button("details",ic("book")+esc(evidenceLabel(info)),"explain",
        'aria-haspopup="dialog" aria-controls="panel"'):""}
      ${external(c.extended(row),insight?"לסקירה באתר המלא":record?"להחלטה באתר המלא":"לשאלה באתר המלא")}
    </div>
  </article>`;
}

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
function directory(t) {
  const zone=zoneOf(t), heading=title(caption(t));
  const start=`${back(t.zone?"areas":t.topic?"topics":"home",t.zone?"כל האזורים":t.topic?"כל הנושאים":"לדף הבית")}${heading}`;
  if(t.browse==="areas") {
    const zones=[...c.zones].filter(([,z])=>z.records.size).sort((a,b)=>b[1].records.size-a[1].records.size);
    return start+hint(c.mapFailed?"רשימת האזורים אינה זמינה כרגע.":"בחרו אזור או רחוב כדי לראות אילו החלטות קשורות אליו.")+
      `<div class="chips">${zones.map(([k,z])=>keyButton("zone",k,esc(z.label),"outline")).join("")}</div>`;
  }
  if(t.browse==="topics") {
    return start+`<div class="chips">${[...c.categories]
      .map(([k,v])=>keyButton("topic",k,esc(v),"outline")).join("")}</div>`;
  }
  let list, type="";
  if(t.topic) {
    const decisions=c.timeline.filter(r=>c.topics.byRecord.get(r.id)?.includes(t.topic));
    const questions=[...c.insights.filter(q=>q.entry.browse?.includes(t.topic)),
      ...firstQuestions(c.questions.filter(q=>c.topics.subjects(q).includes(t.topic)))];
    list=t.records||!questions.length?decisions:questions;
    if(questions.length&&decisions.length)type=`<div class="row filter">
      ${button("show-questions","שאלות","outline",`aria-pressed="${!t.records}"`)}
      ${button("show-records","החלטות","outline",`aria-pressed="${!!t.records}"`)}</div>`;
  } else if(t.zone) {
    const local=r=>zone?.records.has(r.id);
    const stories=c.insights.filter(q=>q.records.some(id=>zone?.records.has(id)));
    list=[...stories,...c.timeline.filter(local)];
    if(stories.length)type=hint("הסקירות כוללות החלטות מהאזור. הנתונים הכלליים מתייחסים ליישוב כולו.");
  } else if(t.browse==="insights")list=bigQuestions();
  else if(t.browse==="questions")list=firstQuestions(c.questions);
  else list=c.timeline;
  const rows=list.slice(0,t.limit||8);
  return start+type+`<div class="tiles">${rows.map(row=>tile(row)).join("")||hint("לא נמצאו פריטים להצגה.")}</div>`+
    (list.length>rows.length?button("more","להצגת פריטים נוספים","outline more"):"");
}

function warning(info) {
  if(!info.step?.step.warning)return "";
  const message=info.step.register?info.step.step.warning:"עותק המרשם אינו זמין להשוואה. יש לבדוק את ההחלטה שנמסרה למבקש.";
  return `<div class="check"><strong>יש לבדוק את המקורות</strong><p>${esc(message)}</p>${
    info.step.register?cite({doc:c.data.source_copies[info.step.step.register],title:"מרשם הבקשות"},"tiny","מרשם הבקשות"):""}</div>`;
}

function insightStory(row) {
  const entry=row.entry;
  const blocks=row.blocks.map(block=>{
    const table=block.columns?`<div class="table"><table aria-label="${esc(block.title)}"><thead><tr>
      ${block.columns.map(v=>`<th scope="col">${esc(v)}</th>`).join("")}</tr></thead><tbody>
      ${block.rows.map(values=>"<tr>"+values.map((v,j)=>j?
        `<td><bdi>${esc(v)}</bdi></td>`:`<th scope="row"><bdi>${esc(v)}</bdi></th>`).join("")+"</tr>").join("")}
      </tbody></table></div>`:"";
    const links=block.links.map(resultSource).filter(Boolean);
    const refs=sourceList(links);
    return `<details class="review-block"><summary>${esc(block.title)}${ic("down")}</summary>
      ${table}<p>${esc(block.note||block.text)}</p>
      ${links.length>1?`<details class="support"><summary>מקורות (${links.length})</summary>${refs}</details>`:refs}</details>`;
  }).join("");
  const [name,url,phone]=entry.contact||[];
  return `<p class="lead">${esc(entry.answer)}</p>
    <div class="review-meta">${hint([entry.topic,entry.eventDate,"נבדק ב־"+entry.reviewed].filter(Boolean).join(" · "))}
      ${phone?`<p>${external(url,name)} · <a dir="ltr" href="tel:${esc(phone)}">${esc(phone)}</a></p>`:""}</div>
    <div class="review-blocks">${blocks}</div>`;
}
function sourceList(list) {
  // Group the cited pages under their document without inventing a page range.
  const groups=new Map(),data=new Map();
  for(const link of list) {
    const format=dataFormat(link.url);
    if(format){data.set(link.url,{...link,format});continue;}
    const key=link.doc||link.url;
    if(!key)continue;
    if(!groups.has(key))groups.set(key,new Map());
    groups.get(key).set(link.page||0,link);
  }
  const documents=[...groups.values()].map(group=>{
    const links=[...group.values()].sort((a,b)=>a.page-b.page);
    const first=links[0];
    const meta=[first.publisher,formatDate(first.date)].filter(v=>v&&v!==first.title);
    const pageButton=link=>cite(link,"tiny",link.page?"":link.doc?"לעותק שנבדק":/\.pdf(?:$|[?#])/i.test(link.url)?"למסמך PDF":"לפרסום המקורי");
    const pages=links.length>5?`${pageButton(first)}<details><summary>עוד ${links.length-1} עמודים</summary>
      <div>${links.slice(1).map(pageButton).join("")}</div></details>`:links.map(pageButton).join("");
    return `<div class="reference"><div class="reference-title">${ic("doc")}<div><strong>${esc(first.title||"מסמך המקור")}</strong>
      ${meta.length?"<small>"+esc(meta.join(" · "))+"</small>":""}</div></div>
      <div class="pages" role="group" aria-label="${esc(first.title||"מסמך המקור")}">${pages}</div></div>`;
  });
  const datasets=data.size?`<details class="map-data"><summary>נתוני המפה (${data.size})</summary>
    ${[...data.values()].map(s=>s.doc?cite(s,"tiny",(s.title||"נתונים")+" · עותק שנבדק"):
      external(s.url,(s.title||"נתונים")+" · "+s.format)).join("")}</details>`:"";
  const label=documents.length>1?"המקורות להסבר":documents.length?"המקור להסבר":"";
  return documents.length||datasets?`<div class="references">${label?`<h4>${label}</h4>`:""}${documents.join("")}${datasets}</div>`:"";
}
function stepView(e,selected) {
  const date=e.undatedLabel||e.display_date;
  const links=e.record?refs.all(c.describe(c.items.get("record:"+e.record))):refs.forEvent(e);
  const row=c.items.get("record:"+e.record);
  return `<section class="step ${e===selected?"selected":""}">
    <div class="time">${esc(date)}${!e.undatedLabel?hint(dateLabel(e.date_role)):""}</div>
    <div><h3>${esc(e.heading)}</h3><p>${esc(e.body)}</p>${hint(e.selector||e.source_title)}
    <div class="row">${cite(links[0],"tiny","למסמך")}${row&&e!==selected?go(row,"פתיחת ההחלטה","tiny"):""}</div>
    ${links.length>1?`<details><summary>מקורות נוספים</summary>${sourceList(links.slice(1))}</details>`:""}</div>
  </section>`;
}
function detailStory(info,b) {
  const {row,entry,issue,answer,request,mapped,step}=info;
  let text="";
  if(info.insight)return insightStory(row);
  if(entry) {
    const steps=[...c.history(entry.id)].map(k=>c.data.events[k]).sort((a,b)=>a.seq-b.seq);
    if(step?.comparison)text+=`<h2>מה השתנה?</h2><p>${esc(step.comparison.lead)}</p>
      ${sourceList(step.comparison.sources.flatMap(([title,sha,page])=>refs.fromSource({title,sha,page})))}`;
    text+=`<h2>${steps.length===1?"מה כתוב בהחלטה?":"מה קרה ומתי?"}</h2>${steps.map(e=>stepView(e,entry)).join("")}`;
    const other=Object.values(c.data.events).filter(e=>e.issue===issue.id && !steps.includes(e));
    if(other.length)text+=`<details><summary>מסמכים נוספים באותו נושא (${other.length})</summary>
      ${hint("המסמכים האלה קשורים לנושא הרחב. הם לא בהכרח שלבים באותה החלטה.")}
      ${other.map(e=>stepView(e,entry)).join("")}</details>`;
  } else if(row.detail.awaiting_source_review)text=hint("התשובה ממתינה לבדיקת המקורות.");
  else if(request) {
    text=`<p class="lead">${esc(request.request)}</p>`;
    if(request.context_question)text+=`<h3>הרקע לבקשה</h3>`+choice(questionById(request.context_question));
  } else {
    const parts=answer?.parts||[];
    const used=new Set(),data=[];
    const partLinks=parts.map(p=>refs.part(p));
    const primary=b.primary;
    const selected=Math.max(0,partLinks.findIndex(list=>primary&&list.some(s=>s.doc===primary.doc&&s.page===primary.page)));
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
      const docs=list.filter(s=>!dataFormat(s.url));
      data.push(...list.filter(s=>dataFormat(s.url)));
      const support=points&&docs.length?`<details class="support"><summary>כל העמודים שנבדקו</summary>${sourceList(docs)}</details>`:sourceList(docs);
      return `<details class="part" ${index===selected?"open":""}><summary>${esc(label)}</summary>
        ${body}${support}</details>`;
    }).join("");
    const full=mapped?.answer||row.detail.answer||answer?.answer||row.detail.summary;
    if(full&&!parts.some(p=>p.text===full)&&(!parts.length||mapped))
      text+=`<p class="lead">${displayValue(full)}</p>`;
    const limit=mapped?.limit||row.detail.limitation;
    if(limit&&limit!==full)text+=`<aside class="check"><h3>מה חשוב לדעת?</h3><p>${displayValue(limit)}</p></aside>`;
    if(mapped?.table)text+=`<div class="table"><table><thead><tr>${mapped.table.columns.map(x=>"<th>"+esc(x)+"</th>").join("")}</tr></thead>
      <tbody>${mapped.table.rows.map(r=>"<tr>"+r.map(x=>"<td>"+esc(x)+"</td>").join("")+"</tr>").join("")}</tbody></table></div>`;
    for(const item of mapped?.choices||[])text+=`<details><summary>${esc(item.name)}</summary><p>${esc(item.text)}</p></details>`;
    if(row.detail.record_note!==limit)text+=hint(row.detail.record_note);
    const extra=refs.all(info).filter(s=>!used.has(key(s)));
    data.push(...extra.filter(s=>dataFormat(s.url)));
    const more=extra.filter(s=>!dataFormat(s.url));
    if(more.length)text+=parts.length?`<details><summary>מקורות נוספים לשאלה</summary>${sourceList(more)}</details>`:sourceList(more);
    text+=sourceList(data);
    for(const [kind,id] of row.detail.parts||[])text+=choice(questionById(id,kind));
    if(mapped?.story_question&&!answer)text+=choice(questionById(mapped.story_question));
  }
  const linked=entry?[]:info.ids.map(id=>c.items.get("record:"+id)).filter(Boolean);
  return text+(linked.length?`<details class="records"><summary>החלטות קשורות (${linked.length})</summary>${linked.map(r=>choice(r,c.event(r.id).display_date,"doc")).join("")}</details>`:"");
}

function followedItems() {
  return c.subscriptions.entries().flatMap(([key,seen])=>{
    const row=c.items.get(key);
    if(!row)return [];
    const version=c.version(row);
    // Older bookmarks for standalone answers stored only the year. A
    // format change alone is not a published update.
    const changed=seen!==version&&!(version.startsWith("item:")&&seen===String(row.relevance_year||""));
    return [{row,changed}];
  });
}

function updateFollows() {
  const changed=followedItems().some(entry=>entry.changed);
  for(const dot of document.querySelectorAll(".update-dot"))dot.hidden=!changed;
  if(active.browse==="saved")story.innerHTML=watchlist();
  else if(rowOf(active)){
    const control=story.querySelector(".save");
    if(control)control.outerHTML=followButton(rowOf(active));
  }
}

function watchlist() {
  const list=followedItems().reverse().sort((a,b)=>Number(b.changed)-Number(a.changed));
  const head=title("המעקב שלי");
  if(!list.length)return `${head}<div class="empty-saved">${ic("bookmark")}
    <h2>עדיין אין פריטים במעקב</h2>
    <p>בחרו <strong>+ למעקב</strong> בשאלה, בסקירה או בהחלטה כדי לחזור אליה מכאן.</p>
    ${button("home",ic("pin")+"למפה ולחיפוש","outline")}</div>`;
  return head+hint("המעקב נשמר בדפדפן הזה בלבד. פריטים שהתעדכנו יופיעו בראש הרשימה.")+
    `<div class="tracked">${list.map(({row,changed})=>`<div class="tracked-item">
      ${tile(row,changed)}${followButton(row,true)}</div>`).join("")}</div>`;
}

function toolbar(t,modal) {
  const city=c.name;
  const scope=modal&&t.doc?t.doc.record:context(t);
  const search=controls(t,city,scope,contextName(scope),modal,isHome(t));
  if(modal) {
    const label=t.doc&&t.details?"חזרה להסבר":"סגירה";
    return `<div class="bar">${button("close",ic("close"),"close",`aria-label="${label}" title="${label}"`)}${search}</div>`;
  }
  const brand=button("home",mark+`הרשות שלי${!context(t)?"":"<span>"+esc(city)+"</span>"}`,"logo",'aria-label="לדף הבית"');
  const updates=followedItems().some(entry=>entry.changed);
  const dot=`<span class="update-dot" role="img" aria-label="יש עדכונים" ${updates?"":"hidden"}></span>`;
  const tools=`<div class="tools">
    ${button("saved",ic("bookmark")+"מעקב"+dot,"soft watches",t.browse==="saved"?'aria-current="page"':'')}
    ${button("new",ic("plus")+"נושא נוסף","outline")}</div>`;
  const strip=tabs.length===1&&isHome(t)?"":`<nav class="strip" aria-label="נושאים ושאלות פתוחים">
    ${tabs.map(item=>`<div class="tab${item===active?" selected":""}">
      ${button("pick",tabIcon(item)+`<span>${esc(tabTitle(item))}</span>`,item===active?"current":"",
        `data-key="${esc(item.uid)}" title="${esc(tabTitle(item))}"`)}
      ${button("remove",ic("close"),"tab-close",`data-key="${esc(item.uid)}" aria-label="סגירת ${esc(tabTitle(item))}"`)}
    </div>`).join("")}</nav>`;
  return `<div class="bar">${brand}${search}${tools}</div>${strip}`;
}
function clearPopup() {
  popup?.onClose?.();
  popup=null;
}
function openInfo(options) {
  if(panel.open||!options.opener?.getClientRects().length)return;
  requests.dismiss();
  popup=options;
  renderModal();
  return closeModal;
}
function renderModal() {
  const {doc,details}=active;
  const showing=!!(doc||details||popup);
  if(infoOwner!==active||!details) {
    infoOwner=null;
    infoBody.replaceChildren();
  }
  if(!doc)content.replaceChildren();
  if(!showing) {
    if(panel.open)panel.close();
    $("#modal-top").replaceChildren();
    return;
  }
  $("#modal-top").innerHTML=toolbar(active,true);
  content.hidden=!doc;
  infoBody.hidden=!!doc;
  panel.dataset.view=doc?"source":popup?"place":"evidence";
  panel.setAttribute("aria-labelledby",doc?"panel-title":"info-title");
  if(doc)viewer(content,doc,infoOf(active));
  else if(!infoOwner) {
    const info=infoOf(active);
    infoBody.innerHTML=`<div class="info-heading">
      <span class="info-kind">${ic(popup?.icon||"book")}${esc(popup?.label||evidenceLabel(info))}</span>
      <h2 id="info-title">${esc(popup?.title||info.title)}</h2></div>`;
    if(popup)infoBody.append(popup.body);
    else {
      infoOwner=active;
      infoBody.insertAdjacentHTML("beforeend",`<div id="evidence" class="details">${detailStory(info,brief(info))}</div>`);
      if(active.expanded)infoBody.querySelectorAll("details").forEach((d,i)=>{d.open=active.expanded.includes(i);});
    }
  }
  if(!panel.open)panel.showModal();
  panel.scrollTop=(doc?doc.y:popup?0:active.infoY)||0;
  panel.querySelector(".close").focus({preventScroll:true});
}
function render() {
  const t=active, info=infoOf(t), big=t.big;
  document.title=(t.ask?"שאלה":caption(t))+" · הרשות שלי";
  $("#top").innerHTML=toolbar(t,false);
  $("#top .current")?.setAttribute("aria-current","page");
  $("#top .selected")?.scrollIntoView({inline:"nearest",block:"nearest"});
  const home=isHome(t),tracking=t.browse==="saved"&&!big;
  page.className=home?"home":tracking?"tracking":big?"large":t.ask?"answers":isArticle(t)?"reading":"explore";
  $("#browse").hidden=!!(home||tracking||big||isArticle(t));
  $("#browse").innerHTML=home||tracking?"":navigation(t);
  $("#reader-home").hidden=!home;
  story.hidden=!!big||home;
  story.innerHTML=home?"":tracking?watchlist():t.ask?reply(t,c,tile):
    info.row?frontCard(info):directory(t);
  if(t.ask)page.classList.toggle("pending",!!story.querySelector(".ask-state"));
  if(home)local.show(t);
  displayMap();
  renderModal();
}

function displayMap() {
  const t=active;
  $("#geo").hidden=isHome(t)||!t.big&&(narrow.matches||t.browse==="saved"||!!t.ask);
  if(!$("#geo").hidden)map.show(t,infoOf(t),zoneOf(t));
}
function readingPane() {
  return story.querySelector(".brief-body")||story;
}

// A session records only public routes and source positions. Unsent drafts,
// user-entered questions, responses, and map coordinates stay in memory.
function publicState(t) {
  const {uid,key,browse,topic,zone,details,big,limit,records,y,infoY,mapY,mapDetails,doc,expanded}=t;
  return {uid,key,browse,topic,zone,details,big,limit,records,y,infoY,mapY,mapDetails,expanded,
    doc:doc&&!t.ask?{id:doc.id,record:doc.record,page:doc.page,zoom:doc.zoom,y:doc.y,left:doc.left}:null};
}
function restored(s) {
  if(!s||typeof s.uid!=="string")return;
  const row=c.items.get(s.key);
  if(s.key&&!row||s.topic&&!c.topics.labels.has(s.topic))return;
  const t=publicState(s);
  if(!row)t.details=false;
  if(t.doc) {
    const source=refs.all(c.describe(row)).find(link=>link.doc===t.doc.id);
    if(!documentId(t.doc.id)||!Number.isSafeInteger(t.doc.page)||t.doc.page<1)t.doc=null;
    else {
      t.doc.title=source?.title||"מסמך המקור";
      if(!c.records.has(t.doc.record))t.doc.record="";
    }
  }
  return t;
}
function route(t) {
  const r=rowOf(t), url=new URL("/",location.origin);
  if(r)url.searchParams.set(r.kind,r.id);
  else if(t.topic)url.searchParams.set("topic",t.topic);
  else if(t.zone)url.searchParams.set("area",t.zone);
  else if(t.browse)url.searchParams.set("browse",t.browse);
  if(t.details)url.searchParams.set("view","details");
  if(t.big)url.searchParams.set("map","1");
  return url.pathname+url.search;
}
function fromURL() {
  const params=new URLSearchParams(location.search), hash=new URLSearchParams(location.hash.slice(1));
  let key;
  for(const [kind,id] of [...hash,...params]) {
    if(c.items.has(kind+":"+id)){key=kind+":"+id;break;}
  }
  const section=params.get("section")||"";
  if(!key&&section.startsWith("insights-")&&c.items.has("insight:"+section.slice(9)))key="insight:"+section.slice(9);
  const t={uid:uid(),key,big:params.get("map")==="1",details:!!key&&params.get("view")==="details"&&params.get("map")!=="1"};
  if(!key) {
    if(section==="insights")t.browse="insights";
    else if(c.topics.labels.has(params.get("topic")))t.topic=params.get("topic");
    else if(params.get("area"))t.zone=params.get("area");
    else if(["insights","topics","questions","records","areas","saved"].includes(params.get("browse")))t.browse=params.get("browse");
  }
  return t;
}
function save() {
  try{sessionStorage.setItem(storageKey,JSON.stringify({active:active.uid,tabs:tabs.filter(t=>!t.ask).map(publicState)}));}catch{}
}
function capture() {
  active.y=readingPane().scrollTop;
  if(infoOwner===active&&active.details&&!active.doc) {
    active.expanded=[...infoBody.querySelectorAll("details")].flatMap((d,i)=>d.open?[i]:[]);
    active.infoY=panel.scrollTop;
  }
  if(active.doc&&panel.open) {
    active.doc.y=panel.scrollTop;
    active.doc.left=panel.querySelector(".page-image")?.scrollLeft||0;
  }
}
function remember() {
  capture();
  history.replaceState({...publicState(active),detailStep:active.details&&!active.doc&&history.state?.detailStep,sourceStep:!!active.doc&&history.state?.sourceStep},"",route(active));
  save();
}
function display(push=true) {
  requests?.dismiss();
  clearPopup();
  const snapshot=publicState(active);
  if(!push&&active.doc&&history.state?.sourceStep)snapshot.sourceStep=true;
  if(!push&&active.details&&!active.doc&&history.state?.detailStep)snapshot.detailStep=true;
  history[push?"pushState":"replaceState"](snapshot,"",route(active));
  render();
  if(!panel.open)page.focus({preventScroll:true});
  readingPane().scrollTop=active.y||0;
  save();
}
function navigate(fields,add=false) {
  remember();
  const next={uid:add?uid():active.uid,...fields};
  if(add)tabs.push(next);
  else tabs[tabs.indexOf(active)]=next;
  active=next;
  display();
}
function pick(id) {
  const found=tabs.find(t=>t.uid===id);
  if(!found||found===active)return;
  remember();
  active=found;
  display();
}
function visit(key) {
  if(!c.items.has(key))return;
  if(c.subscriptions.has(key))c.subscriptions.save(key,c.version(c.items.get(key)));
  if(active.key===key) {if(panel.open)closeModal();return;}
  const previous=tabs.find(t=>t.key===key && t!==active);
  if(previous)return pick(previous.uid);
  navigate({key},isArticle(active)||active.browse==="saved"||!!active.near?.pin||isHome(active)&&tabs.length===1);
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
  } else if(active.details) {
    if(history.state?.detailStep)return history.back();
    action({dataset:{do:"summary"}});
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
  clearPopup();
  returnFocus=opener||document.activeElement;
  const record=source.record??context(active);
  active.doc={id:source.doc,page:Number(source.page)||1,title:source.title,wide:active.wide,
    record:c.records.has(record)?record:""};
  if(!alreadyOpen)history.pushState({...publicState(active),sourceStep:true},"",route(active));
  renderModal();
  remember();
}
function showPage(page) {
  const doc=active.doc;
  if(!doc||!Number.isInteger(page)||page<1||page>doc.meta?.pages)return;
  Object.assign(doc,{page,y:0,left:0});
  renderModal();
  remember();
}

function action(target) {
  const {do:a,key}=target.dataset, t=active;
  switch(a) {
    case "go": return visit(key);
    case "home": {
      if(isHome(t))return;
      const home=tabs.find(isHome);
      if(home)return pick(home.uid);
      return navigate({},isArticle(t));
    }
    case "new":
      navigate({},true);
      $("#top input").focus({preventScroll:true});
      return;
    case "pick": return pick(key);
    case "remove": {
      const i=tabs.findIndex(tab=>tab.uid===key);
      if(i<0)return;
      capture();
      const [removed]=tabs.splice(i,1);
      removed.ask?.controller?.abort();
      if(!tabs.length)tabs.push({uid:uid()});
      if(removed===active)active=tabs[Math.min(i,tabs.length-1)];
      display(false);
      if(!panel.open)$("#top .current")?.focus({preventScroll:true});
      return;
    }
    case "saved": {
      const saved=tabs.find(item=>item.browse==="saved");
      if(saved)return pick(saved.uid);
      return navigate({browse:"saved"},true);
    }
    case "insights": case "topics": case "records": case "areas": case "questions":
      return navigate({browse:a},isArticle(t)||!!t.near?.pin);
    case "zone": case "topic": return navigate({[a]:key},isArticle(t)||!!t.near?.pin);
    case "show-questions": case "show-records":
      t.records=a==="show-records"; t.limit=8; t.y=0;return display(false);
    case "more": {
      const y=story.scrollTop;
      t.limit=(t.limit||8)+12;render();story.scrollTop=y;return remember();
    }
    case "details":
      if(t.details)return;
      remember();
      t.details=true;t.big=false;
      history.pushState({...publicState(t),detailStep:true},"",route(t));
      renderModal();save();
      return;
    case "summary":
      capture();
      t.details=false;
      renderModal();remember();
      story.querySelector(".explain")?.focus({preventScroll:true});
      return;
    case "map":
      remember();
      if(t.big){t.big=false;t.details=t.mapDetails;t.y=t.mapY;}
      else {t.mapDetails=t.details;t.mapY=t.y;t.big=true;t.details=false;t.y=0;}
      display();
      return;
    case "retry-map":
      if(!c.geo)return loadMap();
      return map.retry();
    case "source":return openDoc(target.dataset,target);
    case "close":return closeModal();
    case "prev":return showPage(t.doc.page-1);
    case "next":return showPage(t.doc.page+1);
    case "zoom":t.doc.zoom=!t.doc.zoom;return showPage(t.doc.page);
    case "retry-doc":t.doc.error=false;t.doc.meta=null;return renderModal();
    case "save":{
      const row=c.items.get(key);
      if(!row)return;
      const result=c.subscriptions.save(key,c.subscriptions.has(key)?null:c.version(row));
      if(!result){target.textContent="השמירה נכשלה";return;}
      const index=[...story.querySelectorAll(".save")].indexOf(target);
      updateFollows();
      const buttons=story.querySelectorAll(".save");
      (buttons[Math.min(index,buttons.length-1)]||story.querySelector("button")).focus({preventScroll:true});
      return;
    }
    case "retry-ask":return requests.retry(t);
    case "previous":return tabs.some(item=>item.uid===t.from)?pick(t.from):history.back();
  }
}
async function loadMap() {
  c.mapFailed=false;
  try{await geography(c);}catch{c.mapFailed=true;}
  if(!active)return;
  if(isHome(active))return local.show(active);
  const info=infoOf(active);
  if(["map-question","renter-question"].includes(info.row?.kind)||active.browse==="areas"||active.zone) {
    story.innerHTML=info.row?frontCard(info):directory(active);
  } else if(active.browse==="saved"){
    if(c.subscriptions.entries().some(([key])=>c.describe(c.items.get(key)).mapped))updateFollows();
  } else if(!isArticle(active)) {
    // Keep buttons under the pointer in place while the map finishes loading.
    for(const card of story.querySelectorAll(".tile[data-key]")) {
      const row=c.items.get(card.dataset.key);
      if(!c.describe(row).mapped)continue;
      card.innerHTML=tileContent(row,false);
    }
  }
  if(!$("#geo").hidden)map.show(active,info,zoneOf(active));
}
async function start() {
  c=await load();
  refs=sources(c);
  map=makeMap(c,openInfo);
  local=nearby(c,choice,()=>requests?.dismiss(),openInfo);
  history.scrollRestoration="manual";
  let saved;
  try {saved=JSON.parse(sessionStorage.getItem(storageKey));}catch{}
  // Some public questions only exist in the map catalogue.
  const mapRoute=/(?:map|renter)-question=/.test(location.href)||saved?.tabs?.some(t=>/^(?:map|renter)-question:/.test(t?.key))||
    c.subscriptions.entries().some(([key])=>/^(map|renter)-question:/.test(key));
  if(mapRoute)await loadMap();
  const routeTab=fromURL();
  try {
    tabs=(saved?.tabs||[]).map(restored).filter(Boolean);
    active=tabs.find(t=>t.uid===history.state?.uid&&route(t)===route(routeTab));
  } catch {}
  if(!active) {
    active=routeTab;tabs.push(active);
  }
  requests=connectQuestions({
    c,choice,visit,openDoc,context:()=>active.doc?.record??context(active),
    current:()=>active,home:()=>isHome(active)&&!panel.open,local,
    related:()=>{
      if(active.doc&&active.doc.record!==context(active))
        return c.related(c.describe(c.items.get("record:"+active.doc.record)));
      return isArticle(active)?c.related(infoOf(active)):basics();
    },
    source:()=>{const info=infoOf(active);return info.row&&primarySource(info,brief(info));},
    openDirectory:(kind,key)=>navigate({[kind]:key},isArticle(active)||!!active.near?.pin),
    command:a=>{
      if(panel.open){active.doc=null;clearPopup();renderModal();}
      action({dataset:{do:a}});
    },
    submit:ask=>navigate({ask,from:active.uid},true),
    update:t=>{
      if(active!==t)return;
      story.innerHTML=reply(t,c,tile);
      page.classList.toggle("pending",!!story.querySelector(".ask-state"));
    }
  });
  document.addEventListener("click",e=>{
    const b=e.target.closest("[data-do]");
    if(b)action(b);
  });
  panel.addEventListener("cancel",e=>{e.preventDefault();closeModal();});
  panel.addEventListener("change",e=>{if(e.target.matches("[data-pages]"))showPage(Number(e.target.value));});
  narrow.addEventListener("change",displayMap);
  window.addEventListener("pagehide",remember);
  window.addEventListener("storage",e=>{
    if(e.key===null||e.key==="reader.follows.v1."+c.city){
      c.reloadFollows();
      updateFollows();
    }
  });
  window.addEventListener("popstate",e=>{
    capture();
    const prior=tabs.find(t=>t.uid===e.state?.uid);
    const restoredTab=restored(e.state)||fromURL();
    if(prior===active&&active.doc&&!e.state?.sourceStep&&!restoredTab.doc&&route(active)===route(restoredTab)) {
      dismissSource();save();return;
    }
    if(prior===active&&active.key&&active.key===restoredTab.key&&!active.doc&&!restoredTab.doc&&
      active.big===restoredTab.big&&active.details!==restoredTab.details) {
      clearPopup();
      active.details=restoredTab.details;
      renderModal();save();
      if(!active.details)story.querySelector(".explain")?.focus({preventScroll:true});
      return;
    }
    if(prior) {
      const same=active===prior;
      active=prior;
      if(!prior.ask && (prior.key!==restoredTab.key || route(prior)!==route(restoredTab))) {
        tabs[tabs.indexOf(prior)]=restoredTab;
        active=restoredTab;
      } else if(same) {
        if(!e.state?.sourceStep&&!restoredTab.doc)active.doc=null;
        else if(restoredTab.doc)active.doc=restoredTab.doc;
      }
    } else {
      if(!isArticle(active))tabs.splice(tabs.indexOf(active),1);
      active=restoredTab;tabs.push(active);
    }
    display(false);
    if(!panel.open)returnFocus=null;
  });
  display(false);
  if(!mapRoute)loadMap();
}
start().catch(error=>{
  console.error(error);
  story.innerHTML='<h1>לא ניתן לטעון את המידע כרגע</h1><p>בדקו שאתר הרשות המקומי זמין ונסו שוב.</p><a href="/">טעינה מחדש</a>';
});
