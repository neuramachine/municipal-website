import {esc,ic,button,keyOf,displayValue} from "./catalog.js";
import {answerOverview} from "./question-views.js";
import {cite,external,resultSource,dataFormat} from "./sources.js";
import {dateLabel,readerQuestion} from "/progress-timeline/question-header.js";

// Decorative skyline, separate from the geographic map and source material.
const town=`<svg class="skyline" viewBox="0 0 450 190" aria-hidden="true" fill="none" xmlns="http://www.w3.org/2000/svg">
  <defs>
    <g id="cypress"><path fill="#91c9bb" d="M-10 -19Q-9 -61 0 -69Q9 -61 10 -19Q7 -7 0 -7Q-9 -7 -10 -19"/><path d="M0 0V-43m0 19 5-7m-5 13-5-6"/></g>
    <g id="windows" fill="#aba5e7"><path d="M0 0h6v10H0zM15 0h6v10h-6zM30 0h6v10h-6z"/></g>
    <g id="block"><path fill="#fff" d="M0 0h56v86H0z"/><path fill="#cac7f8" d="M56 0l15 7v79H56z"/><use href="#windows" x="10" y="13"/><use href="#windows" x="10" y="35"/><use href="#windows" x="10" y="57"/></g>
  </defs>
  <circle cx="160" cy="76" r="51" fill="#ffdb9f"/>
  <path d="M0 78Q51 55 120 88T229 94Q292 58 360 100T450 122V190H0Z" fill="#e1dffa"/>
  <path d="M0 111Q54 73 129 120T277 105Q353 84 450 163V190H0Z" fill="#c5e6dc"/>
  <g stroke="#625d9a" stroke-width="1.6" stroke-linecap="round" stroke-linejoin="round">
    <path d="M33 47h72m-61 0q7-12 19-8q12-27 26 1h7M264 36h72m-59 0q7-12 16-9q11-19 25 3M199 17q6-3 11 5q1-7 9-8M226 48q7-3 11 5q1-7 9-8"/>
    <use href="#block" x="65" y="85"/><use href="#block" transform="translate(116 66) scale(.83 1.3)"/>
    <path fill="#c3c0f1" d="M291 121V76h42v88h-42z"/><use href="#windows" x="294" y="89"/>
    <path fill="#fff" d="M282 133v-20l54-21 54 21v54H282z"/><path fill="#f9b78c" d="M278 115l58-30 59 30z"/>
    <use href="#windows" x="330" y="127"/><use href="#cypress" x="84" y="168"/><use href="#cypress" x="381" y="173"/>
    <path fill="#fff" d="M153 114h156v52H153z"/><path fill="#bbb3ee" d="M148 108h166v8H148z"/>
    <path fill="#f5f4ff" d="M168 108l63-41 64 41z"/><circle cx="231" cy="92" r="8" fill="#fff"/><path d="M231 87v5l4 2"/>
    <path fill="#c0bbef" d="M219 165v-27a12 12 0 0 1 24 0v27z"/><path d="M231 165v-27"/>
    <use href="#windows" x="167" y="132"/><use href="#windows" x="262" y="132"/>
    <path fill="#fff" d="M203 160h56v6h-56zM197 166h68v6h-68z"/>
    <use href="#cypress" x="145" y="167"/><use href="#cypress" x="314" y="170"/>
    <path d="M0 143q45-20 86 1t107 27v19H0z" fill="#a7d6c9"/><path d="M245 183q57-35 106-25t104 1v40H217z" fill="#c1dfd6"/>
    <path d="M40 166q40-8 90 10t103 3q75-18 135 5M110 188q-60-22-95-10M310 177q43-6 101 4"/>
  </g>
</svg>`;
const section=(icon,title,body)=>body?`<section class="chapter"><h2>${ic(icon)}<span>${displayValue(title)}</span></h2>${body}</section>`:"";
const link=(row,text)=>row?button("related",esc(text)+ic("arrow"),"story-link",
  `data-key="${esc(keyOf(row))}"`):"";
const fold=(title,text,extra="",open=false)=>`<details class="chapter-row" ${open?"open":""}>
  <summary><span>${displayValue(title)}</span>${ic("down")}</summary>${text?`<p>${displayValue(text)}</p>`:""}${extra}</details>`;
// Data services and map viewers aren't readable publisher pages.
export function publication(url,cls="",title=""){
  if(!/^https:\/\//i.test(url)||dataFormat(url))return "";
  let u;
  try{u=new URL(url);}catch{return "";}
  if(u.username||u.password||/(^|\.)govmap\.gov\.il$/i.test(u.hostname)||
    /\/(?:api|rest|wfs)(?:\/|$)/i.test(u.pathname))return "";
  const label=/\.(?:docx?|pdf|xlsx?)$/i.test(u.pathname)?"למסמך המקורי":"לעמוד המקור";
  return `<a class="${esc(cls)}" href="${esc(u.href)}" target="_blank" rel="noopener noreferrer"
    aria-description="נפתח בלשונית חדשה">${ic("link")}${esc(title||label)}</a>`;
}

// A timeline event can already identify a text-only copy. Go straight to
// its publisher, but never substitute the event's URL for a different citation.
export function eventCitation(c,event,source,cls,label){
  const file=event?.source;
  if(file?.format==="txt"&&source?.doc&&c.data.source_copies[file.sha]===source.doc){
    const link=publication(file.original_url,cls,label);
    if(link)return link;
  }
  return cite(source,cls,label);
}

const note=(icon,title,value,links="")=>value?`<div class="read-note ${icon}"><h3>${ic(icon)}${esc(title)}</h3>
  <p>${displayValue(value)}</p>${links}</div>`:"";

// A length comparison is meaningful within one numeric series. Mixed measures,
// negative values and multiple units stay in a table with the original labels.
export function comparison(block,visual=true){
  const {columns,rows}=block;
  if(!columns||!rows?.length)return "";
  const values=rows.map(r=>Number(String(r[1]).replace(/,/g,"")));
  if(visual&&columns.length===2&&rows.every(r=>String(r[1]??"").trim())&&values.every(n=>Number.isFinite(n)&&n>=0)&&Math.max(...values)>0)
    return `<figure class="comparison"><figcaption>${esc(columns[1])}</figcaption>
      ${rows.map(([key,value],i)=>`<div class="measure"><span>${displayValue(key)}</span>
        <i aria-hidden="true"><i style="width:${100*values[i]/Math.max(...values)}%"></i></i>
        <bdi>${esc(value)}</bdi></div>`).join("")}</figure>`;
  return `<div class="table" tabindex="0"><table aria-label="${esc(block.title)}"><thead><tr>
    ${columns.map(col=>`<th scope="col">${esc(col)}</th>`).join("")}</tr></thead><tbody>
    ${rows.map(([key,...data])=>`<tr><th scope="row"><bdi>${esc(key)}</bdi></th>
      ${data.map(value=>`<td><bdi>${esc(value)}</bdi></td>`).join("")}</tr>`).join("")}</tbody></table></div>`;
}

export function activeStage(stages,chosen,entry){
  if(Number.isInteger(chosen)&&stages[chosen])return chosen;
  const match=entry?stages.findIndex(e=>e.id===entry.id):-1;
  return match>=0?match:Math.max(0,stages.findLastIndex(e=>!e.undatedLabel&&e.observed));
}

// A question can connect more than one project. Use its own citations, without
// inheriting unrelated milestones from a project that happens to be mentioned.
export function milestones(c,info){
  if(info.insight||info.row.fund||info.row.actions)return [];
  if(info.record||info.row.kind==="project")return c.stages.get(info.issue?.id)||[];
  if(info.request||info.row.detail.awaiting_source_review||answerOverview(c.city,keyOf(info.row)))return [];
  const ids=info.answer?.parts?.filter(p=>p.kind!=="record_request").flatMap(p=>p.refs||[]);
  const entries=ids?.length?ids.map(id=>c.data.events[id]).filter(e=>e&&(
    !info.issue||e.issue===info.issue.id||info.ids.includes(e.record)||info.row.detail.cross_topic_story
  )):info.ids.map(c.event);
  if(info.issue&&info.answer&&new Set(entries).size===1&&entries[0]?.issue===info.issue.id){
    const anchor=entries[0];
    for(const link of c.data.links){
      const next=c.data.events[link.dst];
      if(link.src===anchor.id&&next?.issue===anchor.issue&&link.reason)entries.push(next);
    }
  }
  return [...new Set(entries.filter(e=>e?.body&&c.issues.has(e.issue)))]
    .sort((a,b)=>(a.undatedLabel?"~":a.observed||"~").localeCompare(b.undatedLabel?"~":b.observed||"~"));
}

// Document titles and dates belong with their citations, not in card headings.
export function cardQuestion(title,fallback) {
  const stem=title?.trim().replace(/[?？]$/u,"");
  return stem&&stem.length<30&&!/[\d·:]/.test(stem)&&readerQuestion(title.trim())?stem+"?":fallback;
}

export const permitNotice="ההיתר לבדו אינו מעיד שהעבודות בוצעו.";

function updateQuestion(event){
  switch(event.date_role){
    case "permit_date":return "מה ידוע על ההיתר?";
    case "registry_event":return "מה מצב הבקשה?";
    case "publication_date":return "מה פורסם?";
    case "estimate_date":return "כמה זה צפוי לעלות?";
    case "budget_year":return "מה מופיע בתקציב?";
    default:return cardQuestion(event.heading,"מה עוד ידוע?");
  }
}

// Only use a supporting event when the decision names the same document
// and the same published finding. A project can contain several applications.
function decisionEvidence(c,refs,entry){
  const context=c.decisionContext[entry?.record];
  if(!context||context.municipality_id!==c.city||c.event(entry.record)?.id!==entry.id||
    c.changes.get(entry.record)?.step.warning)return [];
  const notes=[];
  const stages=c.stages.get(entry.issue)||[];
  for(const doc of context.context_documents||[]){
    if(!doc.references?.length||doc.reason_he&&doc.reason_he!==doc.title_he)continue;
    const pages=new Set(doc.references.flatMap(r=>{
      const source=resultSource(r);
      if(!source?.doc)return [null];
      return (r.pages?.length?r.pages:[source.page]).map(page=>source.doc+":"+page);
    }));
    const update=stages.find(e=>{
      if(e.record||!e.body||e.body!==doc.limit_he||e.heading!==doc.title_he)return false;
      const links=refs.forEvent(e);
      return links.length===pages.size&&links.every(s=>s.doc&&pages.has(s.doc+":"+s.page));
    });
    const source=refs.forEvent(update)[0];
    if(!source||entry.body.includes(update.body))continue;
    notes.push({label:updateQuestion(update),text:update.body,icon:"doc",tone:"blue",source,
      permit:update.date_role==="permit_date",event:update});
    break;
  }
  // Prefer the qualification on an explicit link to a previous decision.
  // Never present a later date as if it were known on the original date.
  const pairs=(context.links||[]).map(link=>({link,event:c.event(link.other)}))
    .filter(({event,link})=>event?.issue===entry.issue&&event.observed&&entry.observed&&
      !entry.undatedLabel&&!event.undatedLabel&&link.reason_he&&
      c.data.links.some(l=>l.src===entry.id&&l.dst===event.id&&l.relation!=="same_sitting"&&l.reason===link.reason_he));
  const prior=pairs.find(p=>p.event.observed<entry.observed&&p.link.limit_he);
  const later=pairs.find(p=>p.event.observed>entry.observed);
  if(prior){
    // A limitation reused across multiple links describes the whole case.
    // In that situation show the documented connection for this pair.
    const common=prior.link.limit_he===c.issues.get(entry.issue)?.gap||
      pairs.some(p=>p!==prior&&p.link.limit_he===prior.link.limit_he);
    if(common&&notes.length)return notes;
    notes.push({label:common?"איך ההחלטות קשורות?":"מה חשוב לדעת?",text:common?prior.link.reason_he:prior.link.limit_he,
      icon:common?"path":"help",tone:common?"blue":"sand",source:refs.forEvent(prior.event)[0]});
  }else if(later&&!notes.length)notes.push({label:"מה קרה בהמשך?",text:later.event.heading,
    icon:"path",tone:"blue",source:refs.forEvent(later.event)[0]});
  return notes;
}

// The first view is about the effect on residents. Document updates and
// comparisons remain available to the timeline and the evidence viewer.
export function decisionBrief(c,refs,info) {
  const {record,entry,issue}=info;
  const evidence=decisionEvidence(c,refs,entry);
  if(info.step?.step.warning)return {whatLabel:"מה נרשם בפרוטוקול?",what:entry.body,evidence,notes:[]};
  const copy=info.row.brief;
  const primary=copy&&refs.forEvent(entry).find(s=>s.doc===copy.doc&&s.page===copy.page);
  if(primary)
    return {primary,headline:copy.title,whatLabel:"מה הוחלט?",what:copy.what,who:copy.who,
      hook:"למה זה חשוב?",why:copy.why,whyIcon:"bulb",evidence};

  const records=c.byIssue.get(issue.id)||[];
  // A single-decision topic can supply its own audience. A mixed file
  // (e.g. taxes, arrears and discounts) must not lend one group to all votes.
  const single=records.length===1&&records[0]===record.id;
  const subject=record.decision_subject?.code;
  const sharedScope=subject&&records.length>1&&records.every(id=>c.records.get(id)?.decision_subject?.code===subject);
  const limit=evidence.find(n=>n.tone==="sand");
  const why=limit?.text||(single?issue.why:null);
  const who=single||sharedScope?issue.affected:null;
  // An ending can contain the decisive condition. For uncatalogued copy,
  // split a short follow-up into its own card without dropping any sentences.
  const [lead,...rest]=entry.body.split(/(?<=[.!?])\s+/u);
  const detail=rest.join(" ");
  if(!why&&lead.length>=35&&detail&&detail.length<=140)
    return {whatLabel:"מה הוחלט?",what:lead,who,why:detail,hook:"מה חשוב לדעת?",evidence};
  return {whatLabel:"מה הוחלט?",what:entry.body,who,why,
    hook:limit?"מה זה אומר בפועל?":"למה זה חשוב?",whyIcon:"bulb",evidence};
}

function connections(c,info,stages){
  const ids=new Set(stages.map(e=>e.id));
  const seen=new Set(),notes=[];
  for(const l of c.data.links){
    if(!ids.has(l.src)||!ids.has(l.dst)||!l.reason||seen.has(l.reason))continue;
    if(info.record&&l.src!==info.entry.id)continue;
    seen.add(l.reason);
    const dated=[c.data.events[l.src],c.data.events[l.dst]].filter(e=>e.display_date&&!e.undatedLabel)
      .sort((a,b)=>String(a.observed).localeCompare(String(b.observed)));
    const caption=dated.length===2?[...new Set(dated.map(e=>e.display_date))].join(" · "):l.label;
    notes.push(`<div class="link-note"><bdi dir="ltr">${esc(caption)}</bdi><p>${displayValue(l.reason)}</p></div>`);
    if(notes.length===3)break;
  }
  return section("layers","איך הדברים מתחברים?",notes.join(""));
}

export function chronology(c,refs,info,chosen,brief){
  const stages=milestones(c,info);
  if(!stages.length)return "";
  const index=activeStage(stages,chosen,brief.anchor);
  const stage=stages[index],record=c.items.get("record:"+stage.record);
  // Split the last five stops 3 + 2 instead of leaving one on a page by itself.
  const total=stages.length;
  let start=Math.floor(index/4)*4,end=Math.min(start+4,total);
  if(total>4&&total%4===1){
    if(index>=total-2){start=total-2;end=total;}
    else if(end===total-1)end--;
  }
  const move=(i,turn,label)=>button("moment",ic("chevron"),"turn",
    `aria-label="${label}" title="${label}" data-turn="${turn}" `+(i<0||i>=total?"disabled":`data-index="${i}"`));
  const paging=total<=4?"":`<div class="stage-nav">
    ${move(start-1,"prev","השלבים הקודמים")}
    <span class="stage-range"><span><bdi>${start+1}–${end}</bdi> מתוך ${total}</span>
      <i aria-hidden="true" style="--start:${100*start/total}%;--length:${100*(end-start)/total}%"></i></span>
    ${move(end,"next","השלבים הבאים")}</div>`;
  const markers=stages.slice(start,end).map((e,i)=>button("moment",
    `<span class="pin-date">${esc(e.undatedLabel?"ללא תאריך":e.display_date||"מועד לא ידוע")}</span><i aria-hidden="true"></i>
    <span>${displayValue(e.heading)}</span>`,"moment",`data-index="${start+i}" aria-pressed="${start+i===index}"`)).join("");
  const next=record?(info.record?"":link(record,"להחלטה הקשורה")):eventCitation(c,stage,refs.forEvent(stage)[0],"story-link","למקור");
  const label=stage.undatedLabel||dateLabel(stage.date_role)||stage.issuer;
  const selected=stage.id===info.entry?.id;
  const evidence=selected?brief.evidence:decisionEvidence(c,refs,stage);
  const update=evidence.find(n=>n.event&&stages.includes(n.event));
  const qualification=evidence.find(n=>n.tone==="sand"&&stages.some(e=>e.record&&e.record===n.source?.record));
  const extra=update||qualification;
  const detail=extra&&!alreadyShown(brief,extra.text)?
    note(extra.icon,extra.label,extra.text,eventCitation(c,extra.event,extra.source,"story-link","למקור")):"";
  return `<div class="timeline-head"><h2>${ic("path")}מה השתנה לאורך הזמן?</h2>${paging}</div>
    <div class="stage-window"><div class="moments" role="group" aria-label="בחירת שלב">${markers}</div></div>
    <div class="moment-copy" aria-live="polite">
      <div class="moment-caption"><strong>${esc(label)}</strong>
        ${stage.id===info.entry?.id?'<span>ההחלטה שבחרתם</span>':""}${next}</div>
      <p>${displayValue(stage.body)}</p>${detail}</div>`;
}

// Compare content rather than headings. Changing the question above a
// repeated answer does not give the reader more information.
export function alreadyShown(b,text){
  const plain=value=>value?.replace(/\s+/gu," ").trim().replace(/[.!?]+$/u,"");
  const value=plain(text);
  return !value||[b.what,b.impact,...b.notes.map(n=>n.text)].some(v=>plain(v)?.includes(value));
}

// Format only complete contacts printed in a published service answer.
// No inferred number, dial prefix, short code or automatic call.
export function serviceValue(value){
  const contact=/(?<![\w@/.-])((?:0\d{1,2}-\d{7}|1-\d{3}-\d{3}-\d{3})(?![-\d])|[\w.+-]+@(?:[\w-]+\.)+[a-z]{2,}\b)/gi;
  return String(value).split(contact).map((part,i)=>{
    if(i%2===0)return displayValue(part);
    const email=part.includes("@");
    const href=email?"mailto:"+part:"tel:"+part.replaceAll("-","");
    return `<a class="service-contact" href="${esc(href)}" aria-label="${email?"כתיבת דוא״ל":"חיוג"} ${esc(part)}"><bdi dir="ltr">${esc(part)}</bdi></a>`;
  }).join("");
}

export function serviceLinks(row){
  const links=(row.detail.sources||[]).filter(s=>s.title&&/^https:\/\//i.test(s.url)&&!dataFormat(s.url));
  if(!links.length)return "";
  return `<section class="service-links"><h2>קישורים לאתרי המפרסמים</h2>
    ${links.map(s=>`<div>${external(s.url,s.title)}
      <small>${[s.publisher,s.date].filter(Boolean).map(displayValue).join(" · ")}</small></div>`).join("")}</section>`;
}

export function overview(c,refs,info,b,project,chosen){
  const service=info.row.kind==="service-question"&&!info.row.detail.awaiting_source_review;
  const valueOf=service?serviceValue:displayValue;
  const {row,record,insight,answer,mapped}=info;
  const standalone=answerOverview(c.city,keyOf(row));
  const fund=row.fund,official=row.actions;
  const label=record&&info.issue.title!==info.entry.heading&&info.issue.title||insight?.topic||fund&&"כסף ומימון"||official&&"פעילות במועצה"||info.topic&&info.subject||b.label;
  const heading=record?info.entry.heading:info.title;
  const stages=milestones(c,info);
  const timeline=()=>{
    const history=chronology(c,refs,info,chosen,b);
    return history?`<section class="chapter chronology">${history}</section>`:"";
  };
  const lead=insight?.answer||record&&project?.status||b.passage||b.what;
  const attribution=b.sourceLabel||(insight&&[row.card?.whenLabel,row.card?.when].filter(Boolean).join(" · "));
  let content="",gap="",side="";
  if(stages.length>1)side=connections(c,info,stages);
  if(insight){
    const first=row.blocks.find(block=>block.columns);
    if(first)content+=section("list",first.title,comparison(first)+`<p>${displayValue(first.note||first.text)}</p>`);
    const rest=row.blocks.filter(block=>block!==first);
    const rows=rest.map((block,i)=>fold(block.title,block.note||block.text,comparison(block),!first&&i===0));
    // A long list can continue above the note when there is no chart.
    // Both columns keep the same reading order when stacked on a phone.
    if(!first&&rows.length>5)side=`<div class="more-questions">${rows.splice(Math.ceil(rows.length*.6)).join("")}</div>`;
    const questions=section("path","מה עוד ידוע?",rows.join(""));
    if(first)side=questions;
    else content+=questions;
    gap=insight.next;
    if(insight.contact?.[2]){
      const [name,url,phone]=insight.contact;
      content+=`<div class="contact-line">${external(url,name)} <a href="tel:${esc(phone)}"><bdi>${esc(phone)}</bdi></a></div>`;
    }
  }else if(fund){
    if(fund.transfer?.length)content+=section("wallet","איך עבר התקציב?",`<div class="fund-path">${fund.transfer.map(([title,id])=>{
        const q=c.items.get("question:"+id);
        return q?link(q,title):`<span>${esc(title)}</span>`;
      }).join(ic("arrow"))}</div>`);
    content+=section("path","מה אושר בדרך?",fund.steps.map(([title,text],i)=>fold(title,text,"",i===0)).join(""));
    gap=fund.gap;
  }else if(official){
    const actions=[...official].sort((a,b)=>b.date.localeCompare(a.date));
    content+=section("users","פעילות מתועדת",actions.map((event,i)=>{
      const record=c.items.get("record:"+event.record);
      const detail=event.actions.filter(([id])=>id===row.id||event.body===row.id)
        .map(([id,label,what])=>[id!==row.id?c.items.get("official:"+id)?.title:"",label,what].filter(Boolean).join(" · ")).join(" ");
      return fold([event.date.split("-").reverse().join("."),event.questions?.[row.id]||event.title].filter(Boolean).join(" · "),
        detail,link(record,"להחלטה הקשורה"),i===0);
    }).join(""));
    content+=`<p class="fine-print">המידע מתייחס למועד התיעוד במסמכים שנבדקו. ייתכן שהיו פעולות נוספות.</p>`;
  }else if(record||row.kind==="project"){
    content+=timeline();
    if(row.kind==="project")gap=project.gap;
  }else{
    // Keep the question's own explanation. A project summary or a list of
    // citation headings can recreate the same misleading connection.
    const fuller=mapped?.answer||row.detail.answer;
    if(stages.length>1)content+=timeline();
    else if(stages.length){
      const item=stages[0];
      const when=item.undatedLabel||item.display_date||"";
      const record=c.items.get("record:"+item.record);
      content+=section("path",item.heading,`<div class="moment-caption">${esc(when)}</div>
        ${item.body!==lead?`<p>${displayValue(item.body)}</p>`:""}${link(record,"להחלטה הקשורה")}`);
    }
    if(!standalone&&project?.status&&project.status!==lead&&!side&&!row.detail.cross_topic_story){
      const context=section("layers",project.title,`<p>${displayValue(project.status)}</p>`);
      if(content)side=context;
      else content=context;
    }
    if(b.more&&!alreadyShown(b,b.more.text)){
      const {label,text,source,documents}=b.more;
      const support=documents?.length&&(documents.length>1||!source)?
        button("references",ic("book")+"מקורות להסבר","story-link",'data-support="true" aria-haspopup="dialog"'):
        cite(source,"story-link","למקור");
      content+=section("doc",label,`<p>${displayValue(text)}</p>`+support);
    }
    if(!content&&fuller&&fuller!==lead)content+=section("list","מה ידוע?",`<p>${valueOf(fuller)}</p>`);
    if(!standalone&&!content&&answer?.parts.length){
      const bases=[...new Set(answer.parts.map(p=>p.basis||p.title).filter(Boolean))];
      if(bases.length)content+=section("path","מה אפשר לבדוק במקורות?",
        `<ul>${bases.map(label=>`<li>${esc(label)}</li>`).join("")}</ul>`);
    }
    for(const item of mapped?.choices||[])content+=fold(item.name,item.text);
    if(mapped?.table)content+=section("list",mapped.table.title||"השוואה",comparison(mapped.table));
    gap=mapped?.limit||row.detail.limitation||row.detail.record_note;
    if(b.contact?.[2])content+=`<div class="contact-line">${external(b.contact[1],b.contact[0])}
      <a href="tel:${esc(b.contact[2])}"><bdi>${esc(b.contact[2])}</bdi></a></div>`;
  }
  const notes=gap&&gap!==lead&&!alreadyShown(b,gap)?
    note("help",insight?cardQuestion(insight.nextTitle,"מה עוד כדאי לבדוק?"):
      fund||row.kind==="project"?"מה עדיין פתוח?":"מה חשוב לדעת?",gap):"";
  side+=notes;
  if(!content&&info.request)content=note("book","על מה מבוסס המידע?","השאלה עדיין פתוחה. אפשר לעיין בהחלטות שנותנות לה רקע.");
  const intro=lead?`<p class="overview-lead">${valueOf(lead)}</p>`:"";
  const hero=`<header class="feature">
    <div class="feature-copy"><div class="section-tag">${ic(fund?"wallet":official?"users":"layers")}${esc(label)}
      ${attribution?`<span>${esc(attribution)}</span>`:""}</div>
    <h1 id="heading">${displayValue(heading)}</h1>${content?intro:""}</div>
    ${fund?`<div class="figure-total"><bdi>${esc(fund.amount)}</bdi><span>${esc(fund.status)}</span></div>`:town}</header>`;
  // A standalone answer belongs in the reading area, between its title and sources.
  if(!content)content=standalone?`<div class="chapter">${intro}</div>`:intro;
  if(service)content+=serviceLinks(row);
  return `<article class="overview">${hero}<div class="article-body">
    <div class="columns${side?"":" single"}"><div class="chapters">${content}</div>
    ${side?`<aside class="connections" aria-label="הקשר ומשמעות">${side}</aside>`:""}</div></div>
    <footer class="overview-sources"></footer></article>`;
}
