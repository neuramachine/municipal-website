import {button,esc,ic,displayValue,keyOf} from "./catalog.js";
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
export const directoryLabel=kind=>kind==="discover"?"סקירה כללית":sections.find(([id])=>id===kind)?.[1];
export const category=t=>t.topic?"topics":t.zone?"areas":t.browse;
export function navigation(t) {
  const current=category(t);
  // On small screens the four visible shortcuts stay out of the “more” menu.
  const shortcuts=new Set(["insights","topics","questions","records"]);
  const options=sections.filter(([id])=>current!=="discover"||!shortcuts.has(id))
    .map(([id,label])=>`<option value="${id}" ${id===current?"selected":""}>${esc(label)}</option>`).join("");
  return `<nav id="browse" aria-label="עיון במידע"${current==="discover"?' class="shortcuts"':""}>
    <label class="section-picker">${ic("list")}<span>${current==="discover"?"עוד":"בחירת מדור"}</span>
      <select aria-label="בחירת מדור">${current==="discover"?'<option value="" disabled selected>בחירת מדור</option>':""}${options}</select></label>`+
    sections.map(([id,label,icon])=>button(id,ic(icon)+`<span>${esc(label)}</span>`,"",
      id===current?'aria-current="page"':shortcuts.has(id)?"data-shortcut":"")).join("")+"</nav>";
}

function entry(row,title,answer,date){
  return button("go",`<span class="news-copy"><span class="news-title"><strong>${displayValue(title)}</strong>
    ${date?`<small>${displayValue(date)}</small>`:""}</span>
    ${answer&&answer!==title&&answer.length<=150?`<span class="teaser">${displayValue(answer)}</span>`:""}</span>${ic("chevron")}`,
    "choice",`data-key="${esc(keyOf(row))}"`);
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
export function discovery(c,t,brief,tabIcon) {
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
      ${stories.length?`<section class="featured tiles" aria-label="שאלה אחת, כמה החלטות">${stories.join("")}</section>`:""}
      ${news?`<div class="news-grid">${news}</div>`:""}
      ${stories.length||news?"":'<p class="note">אין כרגע פריטים להצגה. אפשר לבחור מדור למעלה.</p>'}
    </div>`;
}

export function directoryContent(c,t,tiles,topicIcons) {
  const nav=(kind,id,name,icon)=>button(kind,ic(icon)+`<span>${esc(name)}</span>`+ic("arrow"),"dir-pick",`data-key="${esc(id)}"`);
  if(t.browse==="topics")return listing([...c.categories],([id,label])=>
    nav("topic",id,label,topicIcons[id]||"layers"),true);
  if(t.browse==="areas"){
    if(!c.geo)return c.mapFailed?"רשימת האזורים אינה זמינה כרגע.":"טוענים את רשימת האזורים…";
    const areas=[...c.zones].filter(([,z])=>z.records.size).sort((a,b)=>b[1].records.size-a[1].records.size);
    return listing(areas,([key,z])=>nav("zone",key,z.label,"pin"),true);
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
    <p class="no-matches" hidden>לא נמצאו תוצאות. נסו מילה אחרת או נקו את הסינון.</p>
  </div>`;
}

// Size the rows to the available height. Native scrolling snaps to a complete row.
export function fitListing(grid){
  const filter=grid.parentElement.querySelector(".list-filter");
  const query=normalize(filter.querySelector("input").value);
  const words=query.split(" "),items=grid.querySelectorAll(":scope > button");
  let count=0;
  for(const item of items){
    const content=query&&normalize(item.textContent);
    item.hidden=!!query&&!words.every(word=>content.includes(word));
    if(!item.hidden)count++;
  }
  filter.querySelector("output").textContent=query?count+" מתוך "+items.length:"";
  grid.querySelector(".no-matches").hidden=!!count;
  if(!count)return;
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
