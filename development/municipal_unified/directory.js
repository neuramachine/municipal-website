import {button,esc,ic,displayValue,keyOf} from "./catalog.js";
import {storyPlaces} from "./map.js";
import {questionBriefs} from "./studies.js";
import {normalize} from "/progress-timeline/menu-search.js?v=5";

// Reuse the Reader welcome illustration on local, non-map surfaces.
export const town=`<svg class="town" viewBox="0 0 370 140" fill="none" stroke="currentColor" stroke-linejoin="round" stroke-width="2" aria-hidden="true">
          <circle cx="100" cy="56" r="39" fill="#f9d89e" stroke="none"/>
          <path d="M0 80Q60 35 118 79T246 67T370 78V140H0Z" fill="#d9d5fb" stroke="none"/>
          <path d="M12 121H357M37 121V78L71 51L105 78V121M48 83H61V98H48ZM78 83H90V121H78ZM104 121V65H138V121M139 121V48H227V121M130 48L183 19L236 48ZM158 57V110M174 57V110M192 57V110M208 57V110M147 111H220M229 121V81L257 60L287 81V121M240 90H252V106H240ZM264 90H276V106H264ZM318 121V73M304 86Q283 86 307 46Q320 13 333 48Q355 87 332 87Z"/>
          <path d="M8 130H105M123 130H277M291 130H348" opacity=".42"/>
        </svg>`;

const sections=[
  ["insights","סקירות","chart"],["projects","מיזמים ונושאים","path"],
  ["topics","תחומים","grid"],["areas","אזורים","pin"],["finance","כסף ומימון","wallet"],
  ["officials","מי במועצה","users"],["questions","שאלות","talk"],["records","החלטות","doc"]
];
export const directoryLabel=kind=>kind==="discover"?"סקירה כללית":kind==="services"?"שירותים לתושבים":sections.find(([id])=>id===kind)?.[1];
export const category=t=>t.topic?"topics":t.zone?"areas":t.browse;
// Keep topic pages, filtered indexes and searches on the same published
// membership. Some topics have only questions, or only decisions.
export function topicEntries(c,topic){
  return {
    insights:c.insights.filter(r=>r.entry.browse?.includes(topic)),
    questions:c.questions.filter(r=>c.topics.subjects(r).includes(topic)),
    decisions:c.timeline.filter(r=>c.topics.byRecord.get(r.id)?.includes(topic))
  };
}
export function topicPicks(c,topic,records=false){
  const {insights,questions,decisions:all}=topicEntries(c,topic);
  // Directory membership can come from a vote spanning many subjects.
  // For suggestions, use a published subject or an unambiguous link.
  const focused=questions.filter(row=>!row.detail?.awaiting_source_review&&c.topics.subjects(row).length===1);
  const answers=[...insights.filter(r=>r.entry.browse[0]===topic),...c.topics.distinct(focused)];
  const decisions=all.filter(row=>c.topics.byRecord.get(row.id).length===1);
  const issues=new Set(decisions.map(row=>c.records.get(row.id).issue));
  for(const row of focused)if(c.topics.direct(row))issues.add(c.describe(row).issue?.id);
  const projects=c.projects.filter(row=>issues.has(row.id)&&c.describe(row).subjects[0]===topic);
  const rank=row=>c.describe(row).card?.discovery?0:row.kind==="insight"||row.audience==="resident"?1:2;
  answers.sort((a,b)=>rank(a)-rank(b));
  const [lead,other]=records?[decisions,answers]:[answers,decisions];
  return [...lead.slice(0,2),...other.slice(0,1),...projects,...lead.slice(2),...other.slice(1)].map(row=>({row}));
}
export function navigation(t) {
  const current=t.browse==="services"?"questions":category(t);
  // On small screens the four visible shortcuts stay out of the “more” menu.
  const shortcuts=new Set(["insights","topics","questions","records"]);
  const nested=t.topic||t.zone;
  const options=sections.filter(([id])=>current!=="discover"||!shortcuts.has(id))
    .map(([id,label])=>`<option value="${id}" ${!nested&&id===current?"selected":""}>${esc(label)}</option>`).join("");
  return `<nav id="browse" aria-label="עיון במידע"${current==="discover"?' class="shortcuts"':""}>
    <label class="section-picker">${ic("list")}<span>${current==="discover"?"עוד":"בחירת מדור"}</span>
      <select aria-label="בחירת מדור">${current==="discover"||nested?'<option value="" disabled selected>בחירת מדור</option>':""}${options}</select></label>`+
    sections.map(([id,label,icon])=>button(id,ic(icon)+`<span>${esc(label)}</span>`,"",
      id===current?'aria-current="page"':shortcuts.has(id)?"data-shortcut":"")).join("")+"</nav>";
}

function entry(row,title,answer,date){
  return button("go",`<span class="news-copy"><span class="news-title"><strong>${displayValue(title)}</strong>
    ${date?`<small>${displayValue(date)}</small>`:""}</span>
    ${answer&&answer!==title&&answer.length<=150?`<span class="teaser">${displayValue(answer)}</span>`:""}</span>${ic("chevron")}`,
    "choice",`data-key="${esc(keyOf(row))}"`);
}

// Public comparisons can have a plan polygon and a source page for each
// place, without any council vote. Plans can touch neighbouring boundaries.
// Require both the published area association and the map intersection.
export function areaPages(c,zone,features,refs){
  const result=new Map();
  for(const {id,sourceFeatures} of questionBriefs){
    if(!sourceFeatures)continue;
    const row=c.items.get("question:"+id),{card,answer}=c.describe(row);
    if(!card?.sourceFeatures||row.detail?.awaiting_source_review)continue;
    const visible=storyPlaces(c,keyOf(row)).map(p=>p.id).filter(id=>features.includes(id));
    const pages=answer.parts[card.primary.part].sources.flatMap((s,i)=>
      sourceFeatures[i]?.zone===zone&&visible.includes(sourceFeatures[i].id)?refs.fromSource(s).filter(l=>l.doc&&l.page):[]);
    if(pages.length)result.set(id,pages);
  }
  return result;
}

// A facility and its decision marker can use different map points. Only
// join them through an explicit, revision-checked public question.
export function featureStory(c,feature,site,refs){
  if(!feature&&!site)return;
  for(const copy of questionBriefs){
    if(!copy.feature||feature&&copy.feature!==feature||!c.geo?.features[copy.feature])continue;
    const row=c.items.get("question:"+copy.id);
    if(!row||row.detail?.awaiting_source_review)continue;
    const {answer,card}=c.describe(row);
    if(card?.feature!==copy.feature)continue;
    const places=storyPlaces(c,keyOf(row));
    if(places.length!==1||site&&places[0].id!==site)continue;
    const {part,source,page}=card.primary;
    const links=refs.fromSource(answer.parts[part].sources[source]).filter(l=>l.doc&&l.page===page);
    if(links.length)return {site:places[0].id,links,records:row.records,title:card.where};
  }
}

// Reuse approved story locations. A town-wide decision mentioning a
// neighbourhood alongside many others cannot place every question there.
export function atPlace(c,row,{site,zone,records,comparisons}){
  if(!row||!c.geo)return false;
  if(row.kind==="record")return records?.includes(row.id);
  if(comparisons?.has(row.id))return true;
  if(site)return storyPlaces(c,keyOf(row)).some(p=>p.id===site);
  const links=c.zones.get(zone)?.records;
  if(!links)return false;
  const direct=row.records?.filter(id=>links.has(id))||[];
  if(!direct.length)return false;
  // Geometry aliases are published by the map. A multi-area comparison
  // remains accessible through all findings rather than becoming a local headline.
  const groups=c.geo.local_map.drawing_groups||{};
  const drawing=id=>groups[id]||id;
  const places=new Set(storyPlaces(c,keyOf(row)).map(p=>drawing(p.id)));
  return places.has(drawing(zone))&&(places.size===1||!!c.describe(row).card?.discovery);
}

// A small entry point into the existing Reader. Only an explicit connection
// to the selection qualifies. A quiet area never gets the town's headlines.
export function highlights(c,brief,guide,area){
  const picks=[],seen=new Set(),ids=new Set(area?.records),places=new Set(area?.features),following=[];
  const items=guide?.entries;
  // The pin panel pages all matching summaries. Previews stay short.
  const limit=area?.mapPin?Infinity:3;
  function add(subject,title,why,answer,render){
    if(picks.length>=limit||seen.has(subject))return;
    seen.add(subject);
    const teaser=answer&&answer!==title&&answer.length<=210?answer:"";
    picks.push((area&&picks.length===1?"<h3>מה עוד אפשר לבדוק?</h3>":"")+render(`<span class="news-copy"><span class="news-title"><strong>${displayValue(title)}</strong>
      <small>${displayValue(why)}</small></span>${teaser?`<span class="teaser">${displayValue(teaser)}</span>`:""}</span>${ic("chevron")}`));
  }
  function reviewed({q,v,p},why){
    const lead=v.answer.split(/(?<=[.!?])\s/u)[0];
    add(area?q.id:p.id,q.title,why,lead,label=>guide.pick(q,label));
  }
  function linked(row){
    if(area?.site||area?.zone)return atPlace(c,row,area);
    if(following.length)return following.some(zone=>atPlace(c,row,{zone}));
    return row?.records?.some(id=>ids.has(id));
  }
  function published(row,reason){
    if(!row||row.detail?.awaiting_source_review||!c.items.has(keyOf(row)))return;
    const info=c.describe(row),b=brief(info);
    if(!b.what)return;
    const source=area?.comparisons?.has(row.id)&&info.card.sourceFeatures.find(f=>f.zone===area.zone);
    const lead=source?b[source.lead]:b.what;
    add(area?row.id:info.issue?.id||info.subject||row.id,row.title,reason,b.partial?"":lead,label=>
      button("brief",label,"choice",`data-key="${esc(keyOf(row))}"`));
  }
  const featured=questionBriefs.filter(copy=>copy.discovery).map(copy=>c.items.get("question:"+copy.id))
    .filter(row=>row&&c.describe(row).card?.discovery);
  if(area){
    if(area.zone)places.add(area.zone);
    for(const entry of items?.values()||[]){
      const hit=[...places].find(id=>entry.locations.has(id));
      if(area.site){
        const row=c.items.get("question:"+entry.q.id);
        if(row&&linked(row))reviewed(entry,c.describe(row).card?.discovery||entry.p.label);
      }else if(hit)reviewed(entry,entry.check?.summary||entry.p.label);
      else if(!area.zone&&[...ids].some(id=>entry.keys.has("decision:"+id)))reviewed(entry,"קשור להחלטה באזור");
    }
    for(const row of featured){
      if(items?.has(row.id)||!linked(row))continue;
      const pages=area.comparisons?.get(row.id);
      if(pages&&[...items?.values()||[]].some(e=>seen.has(e.q.id)&&
          e.v.proof.some(ref=>pages.some(link=>ref.doc===link.doc&&ref.page===link.page))))continue;
      published(row,c.describe(row).card.discovery);
    }
    if(area.site){
      for(const row of c.questions)if(row.kind==="question"&&linked(row)&&!items?.has(row.id)&&
        featured.some(other=>linked(other)&&c.describe(other).issue===c.describe(row).issue))published(row,"עוד באותו נושא");
      if(!picks.length)for(const id of ids)published(c.items.get("record:"+id),"החלטה במקום שנבחר");
    }
  }else if(items){
    for(const {entry,why} of guide.recommended())reviewed(entry,why);
    if(picks.length)return picks;
  }
  if(!area){
    for(const [key] of c.subscriptions.entries()){
      if(key.startsWith("question:"))continue;
      const row=c.items.get(key.replace(/^published:/,"question:"));
      if(row)published(row,"במעקב שלך");
      if(key.startsWith("area:"))following.push(key.slice(5));
      if(key.startsWith("topic:"))published(c.questions.find(q=>q.audience==="resident"&&
        c.topics.subjects(q).includes(key.slice(6))),"לפי תחום שבמעקב שלך");
    }
  }
  if((area?.site||area?.zone)&&picks.length)return picks;
  for(const row of c.questions){
    if(picks.length>=limit)break;
    if(row.audience!=="resident"||row.kind!=="question"||items?.has(row.id))continue;
    if(!linked(row)||featured.includes(row)&&area)continue;
    if(area?.zone&&items&&[...items.values()].some(e=>e.p.id===c.describe(row).issue?.id&&e.locations.size&&!e.locations.has(area.zone)))continue;
    published(row,area?"קשור להחלטה באזור":"קשור לאזור שבמעקב שלך");
  }
  if(!area&&!picks.length){
    for(const row of featured){
      published(row,c.describe(row).card.discovery);
      if(picks.length>=limit)break;
    }
  }
  if(!area&&picks.length<3&&!c.subscriptions.entries().length){
    for(const row of c.insights){
      if(row.card?.impact)published(row,row.card.impact);
      if(picks.length>=limit)break;
    }
  }
  if(area&&!picks.length&&!area.site&&!area.zone){
    for(const {row,where} of area.questions){
      published(row,where);
      if(picks.length>=limit)break;
    }
    if(!picks.length)for(const id of ids){
      published(c.items.get("record:"+id),"החלטה בסביבה");
      if(picks.length>=limit)break;
    }
  }
  return picks;
}

// One update per source and project, so a batch of similar votes can't
// crowd out other news. The full directory keeps every decision.
export function recentDecisions(c,brief,count,covered=new Set()){
  const updates=[],sources=new Set(),projects=new Set();
  for(const row of c.timeline){
    const e=c.event(row.id);
    if(!e?.observed||e.undatedLabel||covered.has(row.id)||projects.has(e.issue))continue;
    const source=e.source?.sha||e.id;
    if(sources.has(source))continue;
    const info=c.describe(row),b=brief(info);
    sources.add(source);
    projects.add(e.issue);
    covered.add(row.id);
    updates.push(entry(row,b.headline||e.heading,info.step?.step.warning?"":b.what,row.date||e.display_date));
    if(updates.length===count)break;
  }
  return updates;
}

// Give residents a complete answer before asking them to choose a section.
// Keep publication order and use the same reviewed copy as the item itself.
export function discovery(c,t,brief,tabIcon,links="") {
  const covered=new Set(),subjects=new Set(),stories=[];
  for(const row of c.insights){
    const info=c.describe(row),subject=info.topic||row.entry.topic;
    const count=new Set(info.ids).size;
    const related=row.entry.questions||[];
    if(count<2||related.length<2||subjects.has(subject))continue;
    const b=brief(info);
    if(!b.what||b.what===row.title)continue;
    subjects.add(subject);
    for(const id of info.ids)covered.add(id);
    for(const id of related)covered.add(id);
    const when=[b.whenLabel,b.when].filter(Boolean).join(" · ");
    stories.push(button("go",
      `<span class="tile-top"><span>${tabIcon({key:keyOf(row)})}${esc(b.label)}</span><small>${count} החלטות קשורות</small></span>
       <strong>${displayValue(row.title)}</strong>
       <span class="teaser">${displayValue(b.what)}${b.contact?.[2]?
         ` <span class="story-contact">${esc(b.contact[0])} · <bdi dir="ltr">${esc(b.contact[2])}</bdi></span>`:""}</span>
       <span class="story-date"><span>${displayValue(when)}</span>${ic("arrow")}</span>`,
      "tile",`data-key="${esc(keyOf(row))}"`));
    if(stories.length===3)break;
  }

  const updates=recentDecisions(c,brief,2,covered);
  function sampleQuestions(kind){
    const rows=[],topics=new Set();
    for(const row of c.questions){
      if(row.kind!==kind||row.audience!=="resident"||row.detail.awaiting_source_review||covered.has(row.id))continue;
      const info=c.describe(row);
      if(topics.has(info.subject)||info.ids.some(id=>covered.has(id)))continue;
      if(!row.detail.sources?.length&&!info.answer?.parts.some(part=>part.sources?.length))continue;
      const b=brief(info);
      if(!b.what||b.partial||b.what.length>150||b.what===row.title)continue;
      topics.add(info.subject);
      rows.push(entry(row,row.title,b.what,b.sourceLabel||b.when));
      if(rows.length===2)break;
    }
    return rows;
  }
  const group=(icon,title,entries)=>entries.length?
    `<section class="news"><h2>${ic(icon)}${title}</h2>${entries.join("")}</section>`:"";
  const services=sampleQuestions("service-question");
  const news=group("calendar","מה הוחלט לאחרונה?",updates)+(services.length?
    group("talk","שירותים לתושבים",services):group("talk","שאלות של תושבים",sampleQuestions("question")));
  return `${navigation(t)}
    <div class="discovery-body" role="region" aria-labelledby="heading" tabindex="0">
      <header class="discover-head">
        <div><p>החלטות, תקציבים ושירותים לתושבים</p><h1 id="heading">מה קורה ב${esc(c.name)}?</h1>
          ${button("home",ic("pin")+"בסביבה שלי"+ic("arrow"),"local-link")}</div>
        ${town}
      </header>
      ${links?`<div class="row discovery-links">${links}</div>`:""}
      ${stories.length?`<section class="featured tiles" aria-label="שאלה אחת, כמה החלטות">${stories.join("")}</section>`:""}
      ${news?`<div class="news-grid">${news}</div>`:""}
      ${stories.length||news?"":'<p class="note">אין כרגע פריטים להצגה. אפשר לבחור מדור למעלה.</p>'}
    </div>`;
}

export function directoryContent(c,t,tiles,topicIcons) {
  const nav=(kind,id,name,icon,aliases)=>button(kind,ic(icon)+`<span>${esc(name)}</span>`+ic("arrow"),"dir-pick",
    `data-key="${esc(id)}"`+(aliases?` data-terms="${esc(aliases.join(" "))}"`:""));
  if(t.browse==="topics")return listing([...c.categories],([id,label])=>
    nav("topic",id,label,topicIcons[id]||"layers"),true);
  if(t.browse==="areas"){
    if(!c.geo)return c.mapFailed?`<p role="status">רשימת האזורים אינה זמינה כרגע. ${button("retry-map","ניסיון נוסף","outline")}</p>`:
      '<p role="status">טוענים את רשימת האזורים…</p>';
    const areas=[...c.zones].filter(([,z])=>z.records.size&&!z.directoryId)
      .sort((a,b)=>(b[1].directoryRecords||b[1].records).size-(a[1].directoryRecords||a[1].records).size);
    return listing(areas,([key,z])=>nav("zone",key,z.label,"pin",z.directoryAliases),true);
  }
  const rows=({finance:c.finance,officials:c.officials,projects:c.projects})[t.browse];
  if(!rows)return null;
  const caveat=t.browse==="officials"?"התפקידים מוצגים לפי המועד המתועד במקורות. הפעילות המוצגת מבוססת על מבחר מסמכים.":"";
  return (caveat?`<p class="note">${caveat}</p>`:"")+listing(rows,row=>tiles(row));
}

export function listing(rows,render,picks=false){
  if(!rows.length)return '<p class="note">לא נמצאו פריטים להצגה.</p>';
  return `<div class="listing ${picks?"pick-grid":"tiles"}" role="region" aria-labelledby="heading" tabindex="0">
    ${rows.map(render).join("")}
    <p class="no-matches" role="status" hidden>אין התאמה ברשימה הזו. נסו מילה אחרת או נקו את הסינון.<span></span></p>
  </div>${button("ask-filter",ic("search")+"העברה לשורת החיפוש","outline tiny","hidden")}`;
}

// Size the rows to the available height. Native scrolling snaps to a complete row.
export function fitListing(grid){
  const filter=grid.parentElement.querySelector(".list-filter");
  const query=normalize(filter.querySelector("input").value);
  const words=query.split(" "),items=grid.querySelectorAll(":scope > button");
  // A live WebKit grid can lay out every sibling for each removed row.
  // Apply a filter in one DOM update, preserving the actual card buttons.
  const changes=[];
  let count=0;
  for(const item of items){
    const content=query&&normalize(item.textContent+" "+(item.dataset.terms||""));
    const hidden=!!query&&!words.every(word=>content.includes(word));
    if(hidden!==item.hidden)changes.push(item);
    if(!hidden)count++;
  }
  if(changes.length){
    const parent=grid.parentElement,next=grid.nextSibling;
    grid.remove();
    for(const item of changes)item.hidden=!item.hidden;
    parent.insertBefore(grid,next);
  }
  filter.querySelector("output").textContent=query?count+" מתוך "+items.length:"";
  grid.querySelector(".no-matches").hidden=!!count;
  grid.parentElement.querySelector("[data-do=ask-filter]").hidden=!!count;
  if(!count){grid.scrollTop=0;return;}
  const style=getComputedStyle(grid),gap=parseFloat(style.rowGap);
  const min=parseFloat(style.getPropertyValue("--item-height"));
  grid.style.setProperty("--rows",Math.max(1,Math.floor((grid.clientHeight+gap)/(min+gap))));
  // Measure the space left by each title and source before clamping the preview.
  const previews=[...grid.querySelectorAll(".tile:not([hidden]) .teaser")];
  for(const el of previews){
    el.hidden=false;
    el.classList.remove("fitted");
  }
  const lines=previews.map(el=>Math.floor(el.clientHeight/parseFloat(getComputedStyle(el).lineHeight)));
  previews.forEach((el,i)=>{
    if(!lines[i])el.hidden=true;
    else{
      el.style.setProperty("--lines",Math.min(4,lines[i]));
      el.classList.add("fitted");
    }
  });
}
