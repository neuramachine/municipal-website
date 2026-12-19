import {button,esc,ic,displayValue} from "./catalog.js";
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
  const options=sections.map(([id,label])=>`<option value="${id}" ${id===current?"selected":""}>${esc(label)}</option>`).join("");
  return `<nav id="browse" aria-label="עיון במידע">
    <label class="section-picker">${ic("list")}<span>${current==="discover"?"עוד":"בחירת מדור"}</span>
      <select aria-label="בחירת מדור">${current==="discover"?'<option value="" disabled selected>בחירת מדור</option>':""}${options}</select></label>`+
    sections.map(([id,label,icon])=>button(id,ic(icon)+`<span>${esc(label)}</span>`,"",
      id===current?'aria-current="page"':"")).join("")+"</nav>";
}
export function directoryContent(c,t,tiles,topicIcons) {
  const more=(a,txt)=>button(a,txt+ic("arrow"),"tiny");
  const heading=(name,action="")=>`<div class="section-head"><h2>${esc(name)}</h2>${action}</div>`;
  const grid=(rows,byline)=>`<div class="tiles">${rows.map(q=>tiles(q,false,2,byline?.(q))).join("")}</div>`;
  const nav=(kind,id,name,icon)=>button(kind,ic(icon)+`<span>${esc(name)}</span>`+ic("arrow"),"dir-pick",`data-key="${esc(id)}"`);
  const latest=c.timeline.filter(r=>c.event(r.id)?.observed&&!c.event(r.id).undatedLabel);
  const groups=(title,rows,action)=>`<section class="news">${heading(title,action)}${rows.join("")}</section>`;
  if(t.browse==="discover") {
    function differentSubjects(rows,count){
      const seen=new Set();
      return rows.filter(row=>{
        const subject=c.topics.subjects(row)[0]||row.entry?.topic;
        if(seen.has(subject))return false;
        seen.add(subject);return true;
      }).slice(0,count);
    }
    const decisions=row=>new Set(row.records.filter(id=>c.records.has(id))).size;
    const stories=differentSubjects(c.insights.filter(r=>decisions(r)>1&&r.entry.questions?.length>1),3);
    const covered=new Set(stories.flatMap(r=>r.entry.questions));
    const questions=differentSubjects(c.topics.distinct(c.questions.filter(q=>
      q.audience==="resident"&&!q.detail.awaiting_source_review&&!covered.has(q.id))),4);
    const entry=(row,meta)=>button("go",
      `<span><small>${esc(meta)}</small>${displayValue(row.kind==="record"?row.brief?.title||c.event(row.id).heading:row.title)}</span>`+ic("chevron"),
      "choice",`data-key="${esc(row.kind+":"+row.id)}"`);
    return `<header class="discover-head">
      <div><p>החלטות, תקציבים ושירותים לתושבים</p><h1 id="heading">מה קורה ב${esc(c.name)}?</h1>
      ${button("home",ic("pin")+"בסביבה שלי"+ic("arrow"),"local-link")}</div>${town}</header>
      ${navigation(t)}
      <div class="feed-switch" role="group" aria-label="בחירת רשימה">
        ${[["recent","החלטות"],["common","שאלות"],...(stories.length?[["stories","סקירות"]]:[])].map(([key,name])=>
          button("feed",name,"",`data-key="${key}" aria-pressed="${(t.feed||"recent")===key}"`)).join("")}
      </div>
      <div class="news-grid">
        ${groups("החלטות אחרונות",latest.slice(0,4).map(r=>entry(r,
          [r.date||c.event(r.id).display_date,c.decisions.get(r.id)?.status].filter(Boolean).join(" · "))),more("records","לכל ההחלטות"))}
        ${groups("שאלות של תושבים",questions.map(q=>entry(q,c.describe(q).subject)),more("questions","לכל השאלות"))}
      </div>
      ${stories.length?`<section class="featured">${heading("שאלה אחת, כמה החלטות",more("insights","לכל הסקירות"))}
        ${grid(stories,r=>decisions(r)+" החלטות קשורות")}</section>`:""}`;
  }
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
  return (caveat?`<p class="note">${caveat}</p>`:"")+listing(rows,row=>tiles(row,false,2));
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
