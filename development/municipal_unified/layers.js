import {research} from "./research.js";
import {studies} from "./studies.js";
import {activeStage,overview,comparison,milestones} from "./context.js";
import {$,button,ic,esc,keyOf,json,displayValue} from "./catalog.js";
import {viewer as pageViewer,cite,documentId,dataFormat,resultSource,external} from "./sources.js";

// A GovMap viewer link identifies a layer or point, not a publication.
export function mapFormat(link) {
  if(/^https?:\/\/(?:www\.)?govmap\.gov\.il(?:[/?#]|$)/i.test(link.url))return "GovMap";
  return dataFormat(link.url);
}

const distinct=items=>[...new Set(items.filter(Boolean))];
const box=(heading,html,icon="layers")=>html?
  `<section class="cluster"><h3>${ic(icon)}${esc(heading)}</h3>${html}</section>`:"";
const note=value=>value?`<p class="note">${esc(value)}</p>`:"";
const date=e=>e?.undatedLabel||e?.display_date||"";
const plain=(key,label,more="",depth=2,icon="arrow")=>button("related",
  `<span>${esc(label)}${more?`<small>${esc(more)}</small>`:""}</span>${ic(icon)}`,
  "jump",`data-key="${esc(key)}" data-depth="${depth}"`);
const group=(list,n=4)=>list.slice(0,n).join("")+(list.length>n?
  `<details class="rest"><summary>עוד ${list.length-n}</summary>${list.slice(n).join("")}</details>`:"");

// Reuse the page viewer for scanned documents. Render a saved text source
// as text, so the separate archive site's navigation never enters this page.
export async function viewer(target,doc,info) {
  if(!documentId(doc.id))return;
  const token=document.createElement("div");
  token.className="viewer";
  const inline=target.id==="preview-body", heading=inline?"preview-title":"panel-title";
  token.innerHTML=`<h2 id="${heading}">${esc(doc.title||"מסמך המקור")}</h2><p role="status">טוענים את המקור…</p>`;
  target.replaceChildren(token);
  try{
    doc.meta??=await json("/context-api/reader-source/"+doc.id);
    if(!token.isConnected)return;
    if(doc.meta.kind!=="text"){
      pageViewer(target,doc,info);
      target.querySelector("h2").id=heading;
      return;
    }
    const path="/context-api/corpus-source/"+doc.id;
    const res=await fetch(path,{headers:{Accept:"text/plain"},signal:AbortSignal.timeout(15000)});
    if(!res.ok||!res.headers.get("content-type")?.startsWith("text/plain"))throw Error();
    const raw=await res.text();
    if(!token.isConnected)return;
    token.querySelector("p").remove();
    token.insertAdjacentHTML("beforeend",`<div class="file-links">
        <a href="${path}" target="_blank" rel="noopener" aria-description="נפתח בלשונית חדשה">פתיחת הקובץ</a>${external(doc.meta.original,"לאתר המפרסם")}</div>
      <form class="find-text" role="search"><input type="search" placeholder="חיפוש במסמך הזה" aria-label="חיפוש במסמך הזה" maxlength="120">
        <output></output><button type="submit" class="tiny">הבא ${ic("arrow")}</button></form>
      <div tabindex="0" class="text-source" dir="auto"></div>`);
    const box=token.querySelector(".text-source"), find=token.querySelector("form");
    box.textContent=raw;
    let index=0;
    find.oninput=()=>{
      index=0;
      const term=find.querySelector("input").value.trim();
      const parts=term?raw.split(term):[raw];
      find.querySelector("output").textContent=term?String(parts.length-1)+" תוצאות":"";
      box.replaceChildren();
      for(let n=0;n<parts.length;n++){
        if(n){const match=document.createElement("mark");match.textContent=term;box.append(match);}
        box.append(parts[n]);
      }
      if(parts.length>1)find.requestSubmit();
      else box.scrollTop=0;
    };
    find.onsubmit=e=>{
      e.preventDefault();
      const marks=box.querySelectorAll("mark");
      if(!marks.length)return;
      box.querySelector(".found")?.classList.remove("found");
      const hit=marks[index++%marks.length];
      hit.classList.add("found");
      box.scrollTop=hit.offsetTop-box.clientHeight/3;
    };
  }catch{
    if(token.isConnected)token.querySelector("p").innerHTML="המקור אינו זמין כעת. "+button("retry-doc","ניסיון נוסף","outline");
  }
}

export function layers(c,refs,{sourceList,detailStory,brief}) {
  function projectFor(info){
    if(info.issue)return info.issue;
    if(info.insight||info.row.actions||info.row.fund)return;
    const ids=distinct(info.ids.map(k=>c.records.get(k)?.issue));
    if(ids.length===1)return c.issues.get(ids[0]);
  }
  function relatedRecords(info) {
    const project=info.record||info.row.kind==="project"?info.issue:null;
    const ids=distinct([...info.ids,...c.byIssue.get(project?.id)||[]]);
    return ids.filter(id=>id!==info.record?.id&&c.items.has("record:"+id));
  }
  function byRecord(ids) {
    return group(ids.map(id=>plain("record:"+id,c.event(id).heading,date(c.event(id)),3,"doc")));
  }
  function officialSources(row) {
    return [...(row.role?.refs||[]).map(id=>c.roleSources[id]),...row.actions].flatMap(a=>
      refs.fromSource({title:a.source,pages:a.pages,sha:a.sha,url:a.publicUrl}));
  }
  const {examine,primaryStudy}=research(c,refs,sourceList);
  // Supplemental comparisons may introduce other documents. They must never
  // replace the subject's primary citation on the first layer.
  function documents(info,chosen){
    const cited=info.record?brief(info).evidence.map(n=>n.source).filter(Boolean):[];
    return [...primaryDocuments(info),...cited,...examine(info,chosen).docs];
  }
  function primaryDocuments(info) {
    const {row}=info;
    if(row.kind==="project")return (c.stages.get(row.id)||[]).flatMap(e=>refs.forEvent(e));
    if(row.fund)return row.fund.steps.flatMap(([, ,links])=>links.flatMap(([title,sha,page])=>refs.fromSource({title,sha,page})));
    if(row.actions)return officialSources(row);
    return refs.all(info);
  }
  function stageSources(info,chosen) {
    const stages=c.stages.get(info.row.id)||[];
    const selected=stages[activeStage(stages,chosen)];
    return selected?refs.forEvent(selected):[];
  }
  function firstSource(info,chosen) {
    const docs=info.row.kind==="project"?stageSources(info,chosen):primaryDocuments(info);
    const primary=brief(info).primary;
    const preferred=primary&&docs.find(s=>(primary.doc?s.doc===primary.doc:s.url===primary.url)&&s.page===primary.page);
    return preferred||docs.find(s=>documentId(s.doc))||docs.find(s=>!mapFormat(s));
  }
  function currentStage(info,chosen){
    if(info.insight||info.row.fund||info.row.actions)return;
    const stages=milestones(c,info);
    return stages[activeStage(stages,chosen,info.entry||brief(info).anchor)];
  }
  function currentCheck(info,t) {
    if(t.embedded)return;
    const {checks=[]}=examine(info,t.moment);
    if(!checks[0]?.study||info.record&&["progress","native"].includes(t.desk?.mode))return;
    return checks[t.desk?.study]||checks[0];
  }
  function connections(info,level,t) {
    const {row,entry,issue,insight,answer,mapped}=info;
    const jump=(q,detail,depth=2,icon="arrow")=>plain(keyOf(q),q.title,detail,depth,icon);
    const record=(e,why)=>plain("record:"+e.record,e.heading,[date(e),why].filter(Boolean).join(" · "),3,"doc");
    const questions=c.related(info);
    let title=info.title,focus=entry?.heading,sections=[];
    if(level===1){
      const reason=insight?"מתוך הסקירה":entry?"על ההחלטה הזו":mapped?"לפי נתוני המפה":issue?.title;
      sections.push(box("שאלות נוספות",group(questions.map(q=>jump(q,"",1,"chevron")),4),"talk"));
      if(!focus&&questions.length&&reason!==title)focus=reason;
      if(!questions.length)sections.push(note("אין כרגע שאלות נוספות שמקושרות ישירות לפריט הזה.")+
        button("wider","לתמונה הרחבה"+ic("arrow"),"jump"));
    }else if(level===2){
      const stage=currentStage(info,t.moment);
      focus=stage&&[date(stage),stage.heading].filter(Boolean).join(" · ");
      const projects=new Map();
      const add=(id,why)=>{
        const item=c.items.get("project:"+id);
        if(item&&item!==row&&!projects.has(item))projects.set(item,why);
      };
      if(stage)add(stage.issue,"הנושא של השלב שנבחר");
      else if(issue)add(issue.id,"הנושא של השאלה");
      for(const act of row.actions||[])add(c.records.get(act.record)?.issue,act.questions?.[row.id]||act.title);
      for(const id of row.fund?.projects||[])add(id,"במסלול המימון הזה");
      for(const id of insight?.questions||[])add(c.answers.get(id)?.issue,"מתוך שאלות הסקירה");
      const linked=new Map();
      for(const l of c.data.links){
        if(!stage||l.src!==stage.id||!l.reason||l.relation==="same_sitting")continue;
        const e=c.data.events[l.dst];
        if(!e)continue;
        if(e.issue!==stage.issue)add(e.issue,l.reason);
        else if(e.record&&c.items.has("record:"+e.record))linked.set(e,record(e,l.reason));
      }
      const reviews=c.insights.filter(r=>r!==row&&(insight?
        insight.trends?.includes(r.id)||r.entry.trends?.includes(row.id):
        r.entry.questions.includes(answer?.id||row.id)||stage&&r.entry.questions.some(id=>{
          const q=c.answers.get(id);
          return q?.issue===stage.issue&&q.citations?.includes(stage.id);
        })));
      const broader=[...projects].map(([q,reason])=>jump(q,reason));
      for(const r of reviews)broader.push(jump(r,insight?"סקירה מקושרת":answer?"הסקירה כוללת שאלה בנושא":"סקירה על אותו שלב"));
      const funds=c.finance.filter(f=>f!==row&&(row.fund?.related?.[0]===f.id||
        f.fund.questions?.includes(answer?.id||row.id)||f.fund.projects?.includes(stage?.issue||issue?.id)));
      const zones=(mapped?.features||[]).filter(k=>c.zones.get(k)?.records.size).map(k=>
        button("zone",esc(c.zones.get(k).label)+ic("arrow"),"jump",`data-key="${esc(k)}"`));
      sections.push(box("נושאים וסקירות",group(broader,3)),box("שלבים קשורים",group([...linked.values()],2),"path"),
        box("כסף ומימון",group(funds.map(f=>jump(f,f.fund.amount))),"wallet"),box("אזורים בשאלה",group(zones),"pin"));
      if(stage&&row.kind==="project"){
        const history=info.ids.map(c.event).filter(e=>e&&e.id!==stage.id&&e.issue===stage.issue);
        const other=history.filter(e=>!linked.has(e));
        sections.push(box("החלטות נוספות בנושא",group(other.map(e=>record(e)),3),"path"));
      }
      if(!sections.some(Boolean)&&stage?.record&&c.items.has("record:"+stage.record))
        sections.push(box("ההחלטה בשלב הזה",record(stage),"doc"));
      if(!sections.some(Boolean))sections.push(note("עוד אין סקירה שמקושרת לפריט הזה.")+
        button("proof","לעיון במקורות של הפריט"+ic("arrow"),"jump"));
    }else{
      const check=currentCheck(info,t);
      if(check)focus=check.title;
      const docs=check?.docs||primaryDocuments(info);
      const sources=docs.filter(s=>s.doc||s.url&&!mapFormat(s));
      const current=s=>s.doc&&t.preview?.id===s.doc&&t.preview.page===(s.page||1);
      const list=sources.sort((a,b)=>Number(current(b))-Number(current(a)))
        .map(s=>cite(s,"jump source-jump",s.title||s.publisher||"מסמך המקור"));
      sections.push(box(check?"המקורות לבדיקה הזו":"מקורות לפריט",group(distinct(list),3)||
        sourceList(docs.filter(mapFormat)),"book"));
      // Study identity is editorial. Never join by title, PDF or meeting alone.
      const matched=check?questions.filter(q=>studies[keyOf(q)]?.[0]===check.study):[];
      if(matched.length)sections.push(box("שאלות על הבדיקה",group(matched.map(q=>jump(q,"",1,"talk")),2),"talk"));
      const events=entry?c.data.links.filter(l=>l.src===entry.id&&l.relation!=="same_sitting"&&l.reason)
        .map(l=>c.data.events[l.dst]).filter(e=>e?.issue===entry.issue):
        info.ids.map(c.event);
      const relevant=events.filter(e=>e?.record&&c.items.has("record:"+e.record)&&(!check||
        refs.forEvent(e).some(s=>s.doc&&docs.some(d=>d.doc===s.doc&&d.page===s.page))));
      sections.push(box("החלטות לבדיקה",group(distinct(relevant.map(e=>record(e))),3),"doc"));
      if(!sections.some(Boolean))sections.push(note("אין כרגע מקורות ישירים נוספים לפריט הזה."));
    }
    return {title,focus,html:sections.join("")};
  }
  function financeStory(fund) {
    return fund.steps.map(([heading,text,sources],i)=>`<details class="part" ${!i?"open":""}>
      <summary>${displayValue(heading)}</summary><p>${displayValue(text)}</p>
      ${sourceList(sources.flatMap(([title,sha,page])=>refs.fromSource({title,sha,page})))}</details>`).join("");
  }
  function officialStory(row) {
    const {role,id}=row;
    const position=role?`<h3>${esc(role.title)}</h3>${note(role.note)}
      ${sourceList(officialSources({...row,actions:[]}))}`:"";
    const list=[...row.actions].sort((a,b)=>b.date.localeCompare(a.date)).map(event=>{
      const actions=event.actions.filter(([actor])=>actor===id||event.body===id);
      const items=actions.map(([actor,label,what])=>`<p><strong>${actor!==id?esc(c.items.get("official:"+actor)?.title)+" · ":""}${esc(label)}</strong> ${displayValue(what)}</p>`).join("");
      const outcome=event.actions.find(([actor])=>actor===event.body);
      return `<section class="event"><small>${event.checked?"נבדק ב־":""}${esc(event.date.split("-").reverse().join("."))} · ${esc(event.topic)}</small>
        <h3>${esc(event.questions?.[id]||event.title)}</h3>${items}
        ${outcome&&event.body!==id?note([c.items.get("official:"+event.body)?.title,outcome[2]].filter(Boolean).join(" · ")):""}
        ${sourceList(officialSources({actions:[event]}))}
        ${plain("record:"+event.record,c.event(event.record).heading,event.primary?"ההחלטה":"החלטה קשורה",3,"doc")}</section>`;
    });
    return position+note("התפקידים והפעילות מוצגים לפי מועד התיעוד במסמכים שנבדקו. היעדר תיעוד אינו מעיד על היעדר פעילות.")+
      (list.length?group(list,5):note("עדיין לא מופיע תיעוד נוסף לתפקיד הזה."));
  }
  function timeline(issue,chosen){
    const stages=c.stages.get(issue.id)||[];
    const selected=activeStage(stages,chosen);
    const section=(e,i)=>{
      const record=c.items.get("record:"+e.record);
      return `<details class="part" ${i===selected?"open":""}>
        <summary>${esc([date(e),e.heading].filter(Boolean).join(" · "))}</summary>
        <p>${displayValue(e.body)}</p>
        ${record?plain(keyOf(record),"לעיון בהחלטה","",3,"doc"):""}
        ${sourceList(record?refs.all(c.describe(record)):refs.forEvent(e))}</details>`;
    };
    if(!stages.length)return "";
    const rest=stages.map((e,i)=>i===selected?"":section(e,i)).join("");
    return section(stages[selected],selected)+(rest?`<h3>שלבים נוספים בנושא</h3>${rest}`:"");
  }
  function evidence(info,chosen) {
    const {row,insight}=info;
    if(row.fund)return financeStory(row.fund);
    if(row.actions)return officialStory(row);
    if(row.kind==="project")return timeline(info.issue,chosen);
    if(insight) {
      const sources=row.blocks.map(block=>block.links.map(resultSource).filter(Boolean));
      const selected=Math.max(0,sources.findIndex(items=>items.some(s=>documentId(s.doc))));
      return row.blocks.map((b,i)=>`<details class="part" ${i===selected?"open":""}><summary>${esc(b.title)}</summary>
        <p>${displayValue(b.note||b.text)}</p>${comparison(b,false)}${sourceList(sources[i])}</details>`).join("");
    }
    return detailStory(info,brief(info));
  }
  function layout(info,level,chosen) {
    const b=brief(info);
    if(level===2)return {main:overview(c,refs,info,b,projectFor(info),chosen)};
    const analysis=examine(info,chosen);
    const detail=evidence(info,chosen);
    const bundle=analysis.hasChecks&&info.answer?.parts.length&&!b.sections?.some(s=>s.points);
    const appendix=bundle?`<details class="u-index"><summary>הסברים ומקורות לפי סעיפי התשובה${ic("down")}</summary>${detail}</details>`:detail;
    const before=analysis.hasChecks||!info.answer;
    const body=(before?analysis.html:"")+(analysis.overlap||"")+appendix+(before?"":analysis.html);
    const main=`<article class="sheet"><div class="sheet-meta"><span class="kicker">${esc(b.label)}</span></div>
      <h1 id="heading">${displayValue(info.title)}</h1>
      <div id="evidence" class="details">${body}</div></article>`;
    const docs=info.row.kind==="project"?stageSources(info,chosen):primaryDocuments(info);
    const embedded=docs.some(s=>documentId(s.doc));
    const side=embedded?`<div class="reader-sheet">
        <div class="row"><h3>${ic("book")}עיון במקור</h3>
        ${button("expand-doc",ic("open")+"מסך מלא","tiny")}</div>
        <div id="preview-body"></div></div>`:
        (docs.length?box("מקורות ונתונים",sourceList(docs),"book"):"");
    return {main,side};
  }
  function related(info){
    if(info.row.kind==="project")return "";
    const ids=relatedRecords(info);
    return ids.length?box("החלטות קשורות",byRecord(ids),"doc"):"";
  }
  function preview(t,info,source,root){
    if(!root||!documentId(source?.doc))return;
    t.preview={id:source.doc,title:source.title,page:Number(source.page)||1,record:source.record};
    drawPreview(t,info,root);
  }
  function drawPreview(t,info,root) {
    if(!root)return;
    if(!t.preview||!documents(info,t.moment).some(x=>x.doc===t.preview.id)){
      t.preview=null;
      return preview(t,info,firstSource(info,t.moment),root);
    }
    const citations=root.ownerDocument.querySelectorAll(".u-observation [data-doc]");
    for(const b of citations){
      const active=b.dataset.doc===t.preview.id&&Number(b.dataset.page)===t.preview.page;
      if(active)b.setAttribute("aria-current","page");
      else b.removeAttribute("aria-current");
    }
    viewer(root,t.preview,info);
    root.parentElement.parentElement.scrollTop=0;
  }
  function decisionContext(info){
    const evidence=brief(info).evidence;
    const links=evidence.map(n=>{
      const ref=n.permit&&n.event.heading.match(/^\p{L}+\s+\d+(?=\s|$)/u)?.[0];
      const label=ref||n.event?.heading||n.source?.title||"להחלטה הקשורה";
      return cite(n.source,"u-cite",label);
    }).join("");
    return links?`<section class="pt-section u-note"${evidence.some(n=>n.permit)?" data-permit":""}>
      <h3>${ic("doc")}איך אפשר לבדוק?</h3><div class="u-support">${links}</div></section>`:"";
  }
  return {layout,documents,examine,primaryStudy,decisionContext,firstSource,preview,drawPreview,related,connections,currentStage,currentCheck};
}
