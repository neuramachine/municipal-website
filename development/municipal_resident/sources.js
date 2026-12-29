import {esc,button,ic,json} from "./catalog.js";

export const documentId=id=>/^doc-[a-f0-9]{20}$/.test(id);
const file=id=>"/context-api/corpus-source/"+id;
const preview=id=>"/context-api/reader-source/"+id;
export function external(url,label) {
  if(!/^https?:\/\//i.test(url||"")) return "";
  return `<a href="${esc(url)}" target="_blank" rel="noopener noreferrer">${esc(label)} ↗</a>`;
}
// Keep raw map downloads separate from documents a resident can read.
export function dataFormat(href) {
  if(!href)return "";
  let url;
  try{url=new URL(href);}catch{return "";}
  const format=url.searchParams.get("f")||url.searchParams.get("outputFormat")||url.pathname.split(".").at(-1);
  return /geojson/i.test(format)?"GeoJSON":/json/i.test(format)?"JSON":
    /\/(?:MapServer|FeatureServer)\/\d+\/query$/i.test(url.pathname)?"GIS":"";
}

export function resultSource(row) {
  try {
    const u=new URL(row.href,location.href);
    const id=u.pathname.split("/").at(-1);
    if(u.origin===location.origin && u.pathname===file(id) && documentId(id))
      return {doc:id,title:row.title,page:Number(new URLSearchParams(u.hash.slice(1)).get("page")||row.page)||0};
    if(u.origin!==location.origin && u.protocol==="https:")return {title:row.title,url:u.href};
  } catch {}
}
export function cite(source,cls="outline",label="מקור") {
  if(!source) return "";
  const text=[label,source.page?"עמ׳ "+source.page:""].filter(Boolean).join(" · ");
  if(!documentId(source.doc)) return external(source.url,text);
  return button("source",ic("doc")+esc(text),cls,
    `data-doc="${esc(source.doc)}" data-page="${Number(source.page)||1}" data-title="${esc(source.title)}"`+
    (source.title?` aria-label="${esc(text)} · ${esc(source.title)}"`:"")+
    (source.record===undefined?"":` data-record="${esc(source.record)}"`));
}

export function sources(c) {
  const copies=c.data.source_copies;
  function fromSource(s) {
    if (!s) return [];
    const doc=copies[s.sha||s.sha256];
    const source={doc:documentId(doc)?doc:null,title:s.title,url:s.url,
      publisher:s.publisher||s.origin,date:s.date||s.as_of};
    if(!source.doc && !source.url) return [];
    return (s.pages?.length?s.pages:[s.page||0]).map(page=>({...source,page}));
  }
  function forEvent(e) {
    if(!e?.source)return [];
    return fromSource({sha:e.source.sha,title:e.source_title,pages:e.pages,url:e.source.original_url})
      .map(link=>({...link,record:e.record||""}));
  }
  function part(p) {
    if(p.sources?.length)return p.sources.flatMap(s=>{
      const relevant=new Set((p.refs||[]).map(id=>c.data.events[id])
        .filter(e=>s.sha&&e?.source?.sha===s.sha).map(e=>e.record||""));
      const record=relevant.size===1?[...relevant][0]:"";
      return fromSource(s).map(link=>({...link,record}));
    });
    return (p.refs||[]).flatMap(id=>forEvent(c.data.events[id]));
  }
  function all(info) {
    const {entry,decision,answer,row,mapped,step}=info;
    if(info.insight)return row.blocks.flatMap(b=>b.links.map(resultSource).filter(Boolean));
    const links=(decision?.links||[]).map(l=>({doc:l.href,title:entry.source_title,page:l.p.page}));
    if(step?.step.page)links.unshift({doc:copies[step.step.sha],title:entry.source_title,page:step.step.page});
    if(step?.register)links.push({doc:copies[step.step.register],title:"מרשם הבקשות"});
    if(!step?.step.onlyPage)links.push(...forEvent(entry));
    if(answer) {
      links.push(...answer.parts.flatMap(part));
      for(const id of answer.citations||[])links.push(...forEvent(c.data.events[id]));
    }
    if(mapped) for(const id of mapped.sources||[]) links.push(...fromSource(c.geo.sources[id]));
    for(const s of row?.detail?.sources||[])links.push(...fromSource(s));
    const distinct=new Map();
    const copiesByUrl=new Set(links.filter(l=>l.doc&&l.url).map(l=>l.url));
    for(const l of links) {
      if(!l.doc&&copiesByUrl.has(l.url))continue;
      if(!documentId(l.doc) && !l.url)continue;
      const key=(l.doc||l.url)+":"+(Number(l.page)||1);
      if(!distinct.has(key))distinct.set(key,l);
    }
    return [...distinct.values()].map(link=>entry?{...link,record:entry.record||""}:link);
  }
  return {all,part,forEvent,fromSource};
}

// Enlarge the loaded page in place. A retry should be the only reason to
// request the same page again while it is on screen.
export function zoomPage(target,doc){
  const page=target.querySelector(".page-image"),toggle=target.querySelector("[data-do=zoom]");
  if(!page||!toggle)return;
  doc.zoom=!doc.zoom;
  page.classList.toggle("wide",doc.zoom);
  toggle.setAttribute("aria-pressed",String(doc.zoom));
  toggle.innerHTML=ic("open")+(doc.zoom?"התאמה":"הגדלה");
  toggle.title=doc.zoom?"התאמה לרוחב":"הגדלת העמוד";
  page.querySelector(".pan-hint").hidden=!doc.zoom;
}

export function viewer(target,doc,info,{imagesOnly=false}={}) {
  const root=file(doc.id);
  target.innerHTML=`<div class="viewer">
    <h2 id="panel-title">${esc(doc.title||"מסמך המקור")}</h2>
    <div class="toolbar"></div><div class="preview"></div><div class="file-links"></div></div>`;
  const section=target.querySelector(".viewer");
  const toolbar=section.querySelector(".toolbar"), content=section.querySelector(".preview");
  const links=section.querySelector(".file-links");
  function render() {
    const meta=doc.meta, page=doc.page;
    const snapshot=imagesOnly&&meta?.kind==="text";
    const paged=meta?.kind==="pdf"||(snapshot&&meta.pages>1);
    const href=root+(paged||!meta?"#page="+page:"");
    const original=external(meta?.original,"לאתר המפרסם");
    links.innerHTML=(["capture","archive"].includes(meta?.kind)||snapshot?"":`<a href="${esc(href)}" target="_blank" rel="noopener">פתיחת הקובץ ↗</a>`)+original;
    const unavailable=()=>{
      const alternative=links.querySelector('a[href^="/context-api/corpus-source/"]')?" אפשר להשתמש בקישור לפתיחת הקובץ למטה.":"";
      content.innerHTML='<p role="status">לא ניתן להציג את העמוד כעת.'+alternative+' '+button("retry-doc","ניסיון נוסף","outline")+'</p>';
      const zoom=toolbar.querySelector("[data-do=zoom]");
      if(zoom)zoom.hidden=true;
    };
    if(doc.error) return unavailable();
    if(!meta) {
      content.innerHTML='<p role="status">טוענים את המקור…</p>';
      return;
    }
    if(meta.kind==="text"&&!imagesOnly) {
      content.innerHTML=`<iframe sandbox="allow-popups allow-popups-to-escape-sandbox" title="טקסט המקור" src="${root}"></iframe>`;
      return;
    }
    if(snapshot&&!meta.snapshot){
      content.innerHTML='<p role="status">אין תצלום מסמך זמין למקור הזה.</p>';
      return;
    }
    if(meta.kind==="other") {
      content.innerHTML="<p>לצפייה במקור יש לפתוח את הקובץ.</p>";
      return;
    }
    const valid=Number.isSafeInteger(page)&&page>=1&&page<=meta.pages;
    if(valid)doc.openedPage??=page;
    const picker=paged?`<div class="row">
      ${button("prev",ic("back"),"outline",'aria-label="עמוד קודם" '+(!valid||page===1?"disabled":""))}
      <label>עמוד <select aria-label="בחירת עמוד" data-pages>
      ${valid?"":'<option disabled selected>בחירה</option>'}
      ${Array.from({length:meta.pages},(_,i)=>`<option ${page===i+1?"selected":""}>${i+1}</option>`).join("")}
      </select> מתוך ${meta.pages}</label>
      ${button("next",ic("arrow"),"outline",'aria-label="עמוד הבא" '+(!valid||page===meta.pages?"disabled":""))}
    </div>`:"";
    if(!valid){
      toolbar.innerHTML=picker;
      links.querySelector('a[href^="/context-api/corpus-source/"]')?.setAttribute("href",root);
      content.innerHTML=`<p role="status">עמוד ${page} לא קיים במסמך. יש בו ${meta.pages} עמודים. ${paged?"בחרו עמוד מהרשימה.":""}</p>`;
      return;
    }
    const back=imagesOnly&&paged&&page!==doc.openedPage?button("first-page","חזרה לעמ׳ "+doc.openedPage,"outline"):"";
    toolbar.innerHTML=picker+button("zoom",ic("open")+(doc.zoom?"התאמה":"הגדלה"),"outline",
      `title="${doc.zoom?"התאמה לרוחב":"הגדלת העמוד"}" aria-pressed="${!!doc.zoom}"`)+back;
    const excerpts=!imagesOnly&&info.decision?.links.filter(l=>l.href===doc.id&&l.p.page===page&&l.quote)||[];
    const quote=excerpts.length?`<details class="quotes"><summary>לקריאת הקטעים מהעמוד</summary>
      ${excerpts.map(l=>`<p><strong>${esc(l.label)}</strong> ${esc(l.quote)}</p>`).join("")}</details>`:"";
    const caption=snapshot?'<p class="source-caption">תצוגה מעומדת של העותק שנבדק · עיצוב המקור אינו זמין</p>':"";
    const heading=`עמוד ${page} מתוך ${meta.pages}`;
    const id=target.id+"-pan-help";
    content.innerHTML=caption+quote+`<span class="page-progress" role="status">טוענים את עמוד ${page}…</span>
      <div class="page-image ${doc.zoom?"wide":""}" tabindex="0" role="region" aria-label="${heading}" aria-describedby="${id}">
      <small class="pan-hint" id="${id}" ${doc.zoom?"":"hidden"}>אפשר לגלול לצדדים במגע או במקשי החצים.</small>
      <img alt="${esc(doc.title)} · עמוד ${page}"></div>`;
    const image=content.querySelector("img");
    image.onerror=()=>{ if(image.isConnected)unavailable(); };
    image.onload=()=>{
      if(!image.isConnected)return;
      const progress=content.querySelector(".page-progress");
      progress.textContent=heading;
      progress.classList.add("sr-only");
      image.parentElement.scrollLeft=doc.left||0;
      if(doc.y&&target.closest("dialog"))target.closest("dialog").scrollTop=doc.y;
    };
    image.src=preview(doc.id)+"?page="+page;
  }
  render();
  if(!doc.meta && !doc.error) {
    json(preview(doc.id)).then(data=>{doc.meta=data;},()=>{doc.error=true;}).then(()=>{
      if(section.isConnected)render();
    });
  }
}
