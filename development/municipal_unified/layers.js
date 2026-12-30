import {research} from "./research.js";
import {questionBriefs,residentGuides,serviceConnections,studies} from "./studies.js";
import {activeStage,overview,comparison,eventCitation,milestones,publication} from "./context.js";
import {$,button,ic,esc,keyOf,json,displayValue} from "./catalog.js";
import {viewer as pageViewer,cite,documentId,dataFormat,resultSource} from "./sources.js";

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
const plain=(key,label,more="",icon="arrow")=>button("related",
  `<span>${esc(label)}${more?`<small>${esc(more)}</small>`:""}</span>${ic(icon)}`,
  "jump",`data-key="${esc(key)}"`);
const group=(list,n=4)=>list.slice(0,n).join("")+(list.length>n?
  `<details class="rest"><summary>עוד ${list.length-n}</summary>${list.slice(n).join("")}</details>`:"");

// Resolve secondary entrances through the original question, including its revision check.
const guideOrigins=new Map();
for(const [key,guide] of [...Object.entries(residentGuides),...questionBriefs.map(q=>["question:"+q.id,q.guide])])
  for(const service of guide?.also||[])guideOrigins.set(service,key);

// Show the same page images in the dialog and the evidence pane.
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
    // A "snapshot" of extracted text can be a generated printout. Only
    // original files, approved captures and archived HTML have a visual source.
    if(!["pdf","image","capture","archive"].includes(doc.meta.kind)){
      token.classList.add("direct-source");
      const link=publication(doc.meta.original);
      const status=token.querySelector("p");
      if(link){
        status.className="file-links";
        status.innerHTML=link;
      }else status.textContent="אין תצלום או קישור ישיר למקור הזה.";
      return;
    }
    pageViewer(target,doc,info,{imagesOnly:true});
    target.querySelector("h2").id=heading;
    if(["archive","capture"].includes(doc.meta.kind)){
      // Keep the original image untouched. Offer the same reviewed actions
      // as the service answer even while the offline rendering is pending.
      const links=target.querySelector(".file-links"),row=info.row;
      if(row?.kind==="service-question"&&!row.detail.awaiting_source_review){
        const original=links.querySelector("a");
        const address=url=>url.replace(/^https:\/\/www\./i,"https://");
        for(const source of row.detail.sources||[]){
          if(!source.title)continue;
          const action=publication(source.url,"",source.title);
          if(!action)continue;
          if(original&&address(original.href)===address(new URL(source.url).href))
            original.innerHTML=ic("link")+esc(source.title);
          else links.insertAdjacentHTML("beforeend",action);
        }
      }
      const preview=target.querySelector(".preview");
      preview.before(links);
      preview.insertAdjacentHTML("beforebegin",note("זהו צילום של עמוד שמור. הקישורים בתמונה אינם פעילים."));
    }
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
    return group(ids.map(id=>plain("record:"+id,c.event(id).heading,date(c.event(id)),"doc")));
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
    if(row.kind==="project"){
      const stages=c.stages.get(row.id)||[];
      return stages.length?stages.flatMap(e=>refs.forEvent(e)):overviewSources(info);
    }
    if(row.fund)return row.fund.steps.flatMap(([, ,links])=>links.flatMap(([title,sha,page])=>refs.fromSource({title,sha,page})));
    if(row.actions)return officialSources(row);
    return refs.all(info);
  }
  function overviewSources(info) {
    const issue=info.issue;
    const lead=issue?.source_overview&&issue.source_checks?.find(s=>s.id===issue.source_overview&&s.text===issue.status);
    return lead?refs.part(lead):[];
  }
  function stageSources(info,chosen) {
    const stages=c.stages.get(info.row.id)||[];
    const selected=stages[activeStage(stages,chosen)];
    return selected?refs.forEvent(selected):overviewSources(info);
  }
  function firstSource(info,chosen) {
    const docs=info.row.kind==="project"?stageSources(info,chosen):primaryDocuments(info);
    const primary=brief(info).primary;
    const preferred=primary&&docs.find(s=>(primary.doc?s.doc===primary.doc:s.url===primary.url)&&s.page===primary.page);
    return preferred||docs.find(s=>documentId(s.doc))||docs.find(s=>!mapFormat(s));
  }
  function currentStage(info,chosen,stages=milestones(c,info)){
    if(!stages.length)return;
    return stages[activeStage(stages,chosen,info.entry||brief(info).anchor)];
  }
  function currentCheck(info,t) {
    if(t.embedded)return;
    const {checks=[]}=examine(info,t.moment);
    if(!checks[0]?.study||info.record&&["progress","native"].includes(t.desk?.mode))return;
    return checks[t.desk?.study]||checks[0];
  }
  // Keep exploratory links separate from the authored relationships in c.related.
  // Map variants join the catalogue asynchronously, after the first paint.
  let pool,geography,frequency,byDocument;
  const words=text=>distinct(text.toLowerCase().match(/\p{L}{4,}|\b\d{3,}\b/gu)||[]);
  const questionLinks=(label,rows)=>box(label,rows.slice(0,3).map(r=>
    plain(keyOf(r),r.title,"","chevron")).join(""),"talk");
  function furtherReading(info,questions,level,stage,compact=false) {
    if(!pool||geography!==c.geo){
      geography=c.geo;
      byDocument=null;
      frequency=new Map();
      pool=[];
      for(const row of c.items.values()){
        if(!row.kind.endsWith("question")||row.detail?.awaiting_source_review)continue;
        const terms=new Set(words(row.title));
        for(const term of terms)frequency.set(term,(frequency.get(term)||0)+1);
        pool.push({...c.describe(row),terms});
      }
    }
    const {row,answer,issue,mapped,ids}=info;
    // A guide can fall back here after one of its destinations is withdrawn.
    const available=pool.filter(q=>q.row!==row&&q.row.title!==row.title&&(!answer||q.answer!==answer)
      &&!q.row.detail?.awaiting_source_review&&c.items.get(keyOf(q.row))===q.row);
    const terms=words(row.title);
    // Words order suggestions within a group. They never establish a citation.
    const overlap=q=>terms.reduce((n,w)=>n+(q.terms.has(w)?1/frequency.get(w):0),0);
    const ranked=(matches,score=overlap)=>{
      const seen=new Set();
      return matches.map(q=>({q,score:score(q)})).sort((a,b)=>b.score-a.score)
        .map(({q})=>q.row).filter(r=>!seen.has(r.title)&&seen.add(r.title)).slice(0,3);
    };
    const links=(label,matches,score)=>questionLinks(label,ranked(matches,score));
    // A decision may also be cited in another project's questions.
    const selected=stage||info.entry;
    if(selected){
      let cited=available.filter(q=>q.answer?.citations?.includes(selected.id));
      if(stage){
        // A single vote may fund several projects. Prefer questions about
        // this one, while keeping direct citations for projects without any.
        const local=cited.filter(q=>q.issue?.id===stage.issue);
        if(local.length)cited=local;
      }
      if(cited.length){
        const label=stage?"שאלות שמפנות לשלב הזה":"שאלות שמפנות להחלטה הזו";
        if(compact)return box(label,group(ranked(cited).map(r=>plain(keyOf(r),r.title,"","chevron")),1),"talk");
        return links(label,cited);
      }
    }
    if(questions.length)return questionLinks("עוד שאלות בנושא",questions);
    if(mapped){
      const nearby=available.filter(q=>q.mapped&&(mapped.related?.includes(q.row.id)||
        q.mapped.related?.includes(row.id)||q.mapped.id===mapped.id));
      if(nearby.length)return links("שאלות מקושרות במפה",nearby);
      const places=available.filter(q=>q.mapped?.features?.some(id=>mapped.features?.includes(id)));
      if(places.length)return links("עוד שאלות על אותם מקומות",places);
      if(row.kind==="renter-question"){
        const renters=available.filter(q=>q.row.kind===row.kind&&q.mapped?.group===mapped.group);
        if(renters.length)return links("עוד שאלות של שוכרים",renters);
      }
    }
    if(row.actions){
      const actors=c.officials.filter(q=>q!==row&&q.actions.some(a=>row.actions.includes(a)));
      if(actors.length)return box("מי עוד מופיע באותן החלטות?",actors.slice(0,3).map(q=>
        plain(keyOf(q),q.title,q.actions.find(a=>row.actions.includes(a)).title,"person")).join(""),"person");
    }
    if(ids.length){
      const shared=q=>q.ids.filter(id=>ids.includes(id)).length;
      const same=available.filter(shared);
      if(same.length)return links("שאלות שמסתמכות על אותן החלטות",same,q=>shared(q)/q.ids.length+overlap(q));
    }
    if(row.actions){
      const peers=c.officials.filter(q=>q!==row&&row.role?.group&&q.role?.group===row.role.group);
      if(peers.length)return box("עוד בעלי תפקידים",peers.slice(0,3).map(q=>
        plain(keyOf(q),q.title,q.role.title,"person")).join(""),"person");
    }
    if(issue){
      const same=available.filter(q=>q.issue?.id===issue.id);
      if(same.length)return links("עוד שאלות באותו נושא",same);
    }
    // Service entries supply short, explicit search keywords. Require two
    // matches before offering a lead outside the service's own category.
    if(row.kind==="service-question"){
      const keywords=words(row.terms||"");
      const hits=q=>{
        const tokens=q.tokens??=words(q.row.terms||q.row.title);
        return keywords.filter(w=>tokens.some(t=>t===w||/^[ובכלמהש]/.test(t)&&t.slice(1)===w)).length;
      };
      const close=ranked(available.filter(q=>hits(q)>=2),q=>hits(q)+overlap(q));
      // Long project search text can crowd every service out of the menu.
      // Keep existing service suggestions and authored links intact.
      if(level===1&&!close.some(r=>r.kind===row.kind)){
        const services=available.filter(q=>q.row.kind===row.kind);
        const peers=new Set();
        for(const source of primaryDocuments(info)){
          const shared=services.filter(q=>primaryDocuments(q).some(s=>
            (source.doc||source.url)===(s.doc||s.url)));
          // A directory shared by several services needs stronger keyword support.
          for(const q of shared)if(q.subjects.some(id=>info.subjects.includes(id))&&
            hits(q)>=(shared.length===1?1:2))peers.add(q);
        }
        if(peers.size)return links("שאלות שנעזרות באותו מקור",[...peers],hits);
      }
      if(close.length)return questionLinks("שאלות עם מילות מפתח דומות",close);
    }
    for(const id of info.subjects){
      if(id==="independent"||id==="overview"||!c.categories.has(id))continue;
      const same=available.filter(q=>q.subjects.includes(id));
      if(same.length)return links("עוד בתחום "+c.categories.get(id),same);
    }
    // Standalone questions may have a published document but no assigned topic.
    // Prefer a specific shared document over a citywide register cited in many answers.
    const documents=q=>distinct(primaryDocuments(q).map(s=>s.doc));
    if(!byDocument){
      byDocument=new Map();
      for(const q of pool)for(const id of documents(q)){
        if(!byDocument.has(id))byDocument.set(id,[]);
        byDocument.get(id).push(q);
      }
    }
    const shared=documents(info).map(id=>byDocument.get(id)?.filter(q=>available.includes(q)))
      .filter(rows=>rows?.length).sort((a,b)=>a.length-b.length);
    if(shared.length)return links("שאלות שנעזרות באותו מסמך",shared[0]);
    const similar=available.filter(q=>overlap(q)>0);
    return links("שאלות דומות",similar)||note("עדיין לא נמצאו פריטים קשורים.");
  }
  function guidedMenu(info,questions){
    const current=keyOf(info.row),origin=guideOrigins.get(current);
    const available=key=>{
      const target=c.items.get(key);
      return target&&!target.detail?.awaiting_source_review;
    };
    if(!available(current)||origin&&!available(origin))return;
    const source=origin?c.describe(c.items.get(origin)):info;
    const guide=residentGuides[origin||current]||(source.row.kind==="question"&&source.card?.guide);
    if(!guide||![...guide.steps,...guide.decisions].every(([key])=>available(key)))return;

    const steps=guide.steps.filter(([key])=>key!==current);
    const actions=origin?Math.min(3,steps.length):2;
    const jump=([key,label])=>plain(key,label,"","chevron");
    const fullGuide=steps.map(jump);
    if(origin)fullGuide.push(jump([origin,guide.heading]));
    const section=(heading,icon,links,view,label)=>`<section class="cluster guide-group">
      <div class="row"><h3>${ic(icon)}${heading}</h3>
      ${button("connection-view",label,"tiny",`data-view="${view}"`)}</div>
      ${links.map(jump).join("")}</section>`;
    const related=distinct([...guide.decisions.map(([key])=>key),origin,...questions.map(keyOf)])
      .filter(key=>key!==current&&available(key));
    return {
      title:origin?guide.title:guide.heading||info.title,
      html:section("מה אפשר לעשות?","talk",steps.slice(0,actions),"steps","למדריך המלא")+
        section("החלטות ומעקב","path",guide.decisions.slice(0,4-actions),"questions","כל השאלות"),
      lists:{
        steps:{title:guide.title,items:fullGuide},
        questions:{title:"שאלות קשורות",items:related.map(key=>jump([key,c.items.get(key).title]))}
      }
    };
  }
  function reviewedConnections({q,v,entry,latest},info,level,moment){
    const project=entry.p;
    // Share a guide only when the current answer also cites its primary page.
    // A matching question ID alone doesn't identify a reviewed revision.
    if(latest&&level===1){
      const published=c.describe(c.items.get("question:"+q.id));
      const source=published.issue?.id===project.id&&published.card&&brief(published).primary;
      if(source&&v.proof.some(r=>!r.section&&r.doc===source.doc&&r.page===source.page)){
        const menu=guidedMenu(published,c.related(published));
        if(menu)return menu;
      }
    }
    const stage=latest&&level===2&&info.row&&currentStage(info,moment);
    const related=new Map();
    if(latest)for(const other of project.questions)
      if(other.id!==q.id)related.set(other.id,other.title);
    if(stage)for(const other of c.related(info)){
      const answer=c.answers.get(other.id);
      if(other.id!==q.id&&!related.has(other.id)&&answer?.issue===project.id&&answer.citations?.includes(stage.id))
        related.set(other.id,other.title);
    }
    const links=[...related].map(([id,title])=>plain("question:"+id,title,"","chevron"));
    // Historical answers and standalone questions keep their own evidence.
    const sources=v.proof.filter(r=>!r.section&&documentId(r.doc)).map(r=>
      cite({...r,record:""},"jump source-jump",r.title));
    const proof=level===3||!links.length?box("מקורות לתשובה",group(distinct(sources),2),"book"):"";
    return {title:project.label,
      focus:stage?[date(stage),stage.heading].filter(Boolean).join(" · "):undefined,
      html:proof+box("עוד שאלות בנושא",group(links,1),"talk")||note("עדיין לא נמצאו פריטים קשורים.")};
  }
  function connections(info,level,t,finding,compact=false) {
    const {row,entry,issue,insight,answer,mapped}=info;
    const jump=(q,detail,icon="arrow")=>plain(keyOf(q),q.title,detail,icon);
    const record=(e,why)=>plain("record:"+e.record,e.heading,[date(e),why].filter(Boolean).join(" · "),"doc");
    const questions=c.related(info);
    let title=info.title,focus=entry?.heading,sections=[];
    if(finding?.row===row){
      // The map can show just one stage of a longer project. Use that
      // stage for the caption and only explicit links for further reading.
      const stages=(finding.events||[]).map(item=>item.event);
      const ids=new Set(stages.map(e=>e.id));
      if(stages.length===1)focus=[date(stages[0]),stages[0].heading].filter(Boolean).join(" · ");
      const cited=questions.filter(q=>c.describe(q).answer?.citations?.some(id=>ids.has(id)));
      if(questions.length){
        const label=cited.length?(stages.length===1?"שאלות על השלב הזה":"שאלות על השלבים שבמפה"):"שאלות בנושא";
        sections.push(box(label,group((cited.length?cited:questions).map(q=>jump(q,"","chevron"))),"talk"));
      }else{
        const docs=stages.flatMap(refs.forEvent).filter(s=>s.doc);
        sections.push(box("מקורות לממצא",group(distinct(docs.map(s=>cite(s,"jump source-jump",s.title))),3),"book"));
      }
      sections.push(plain(keyOf(row),row.fund?"לפרטי המימון והמקורות":"לציר הזמן ולמקורות","","path"));
    }else if(level===1){
      const guide=guidedMenu(info,questions);
      if(guide)return guide;
      const services=row.kind==="service-question"&&serviceConnections[row.id];
      if(services&&!questions.length&&!row.detail.awaiting_source_review){
        const peers=services.map(key=>c.items.get(key)).filter(q=>q&&!q.detail?.awaiting_source_review);
        const source=primaryDocuments(info).find(s=>s.doc);
        return {title,html:questionLinks("שאלות קשורות",peers)||
          (source?box("מקור המידע",cite(source,"jump source-jump",source.title),"book"):note("עדיין לא נמצאו פריטים קשורים."))};
      }
      const reason=insight?"מתוך הסקירה":entry?"על ההחלטה הזו":mapped?"לפי נתוני המפה":issue?.title;
      sections.push(box("שאלות נוספות",group(questions.map(q=>jump(q,"","chevron")),4),"talk"));
      if(!focus&&questions.length&&reason!==title)focus=reason;
      if(!questions.length)sections.push(furtherReading(info,questions,level));
    }else if(level===2){
      // Use the whole displayed timeline, including its other pages. A
      // question may cover only a subset of a project's decisions.
      const stages=milestones(c,info);
      const stage=currentStage(info,t.moment,stages);
      const onTimeline=new Set(stages.map(e=>e.record));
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
        // A shared vote can link budget lines from unrelated projects.
        // Preserve explicit comparisons and background across projects.
        if(e.issue!==stage.issue){
          if(l.relation==="comparison"||l.relation==="background"||e.issue===issue?.id)add(e.issue,l.reason);
        }
        else if(e.record&&!onTimeline.has(e.record)&&c.items.has("record:"+e.record))
          linked.set(e.record,record(e,l.reason));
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
      sections.push(box("נושאים וסקירות",group(broader,compact?1:3)),box("שלבים קשורים",group([...linked.values()],2),"path"),
        box("כסף ומימון",group(funds.map(f=>jump(f,f.fund.amount))),"wallet"),box("אזורים בשאלה",group(zones),"pin"));
      if(!broader.length&&!linked.size&&!funds.length)sections.unshift(furtherReading(info,questions,level,stage,compact));
    }else{
      const check=currentCheck(info,t);
      if(check)focus=check.title;
      const docs=check?.docs||primaryDocuments(info);
      const sources=docs.filter(s=>s.doc||s.url&&!mapFormat(s));
      const current=s=>s.doc&&t.preview?.id===s.doc&&(t.preview.meta?.kind==="text"||t.preview.page===(s.page||1));
      const list=sources.sort((a,b)=>Number(current(b))-Number(current(a)))
        .map(s=>cite(s,"jump source-jump",s.title||s.publisher||"מסמך המקור"));
      sections.push(box(check?"המקורות לבדיקה הזו":"מקורות לפריט",group(distinct(list),3)||
        sourceList(docs.filter(mapFormat)),"book"));
      // Study identity is editorial. Never join by title, PDF or meeting alone.
      const matched=check?questions.filter(q=>studies[keyOf(q)]?.[0]===check.study):[];
      if(matched.length)sections.push(box("שאלות על הבדיקה",group(matched.map(q=>jump(q,"","talk")),2),"talk"));
      const events=entry?c.data.links.filter(l=>l.src===entry.id&&l.relation!=="same_sitting"&&l.reason)
        .map(l=>c.data.events[l.dst]).filter(e=>e?.issue===entry.issue):
        info.ids.map(c.event);
      const relevant=events.filter(e=>e?.record&&c.items.has("record:"+e.record)&&(!check||
        refs.forEvent(e).some(s=>s.doc&&docs.some(d=>d.doc===s.doc&&d.page===s.page))));
      sections.push(box("החלטות לבדיקה",group(distinct(relevant.map(e=>record(e))),3),"doc"));
      if(!matched.length&&!relevant.length)sections.unshift(furtherReading(info,questions,level));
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
        ${plain("record:"+event.record,c.event(event.record).heading,event.primary?"ההחלטה":"החלטה קשורה","doc")}</section>`;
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
        ${record?plain(keyOf(record),"לעיון בהחלטה","","doc"):""}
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
  function drawPreview(t,info,root,control) {
    if(!root)return;
    if(!t.preview||!documents(info,t.moment).some(x=>x.doc===t.preview.id)){
      t.preview=null;
      return preview(t,info,firstSource(info,t.moment),root);
    }
    const citations=root.ownerDocument.querySelectorAll(".u-observation [data-doc]");
    for(const b of citations){
      const active=b.dataset.doc===t.preview.id&&(t.preview.meta?.kind==="text"||Number(b.dataset.page)===t.preview.page);
      if(active)b.setAttribute("aria-current","page");
      else b.removeAttribute("aria-current");
    }
    const source=t.preview;
    viewer(root,source,info).then(()=>{
      if(!control||!root.isConnected||t.preview!==source)return;
      if(root.ownerDocument.activeElement===root.ownerDocument.body)
        (root.querySelector(control)||root.querySelector("[data-pages]"))?.focus({preventScroll:true});
    });
    root.parentElement.parentElement.scrollTop=0;
  }
  function decisionContext(info){
    const evidence=brief(info).evidence;
    const links=evidence.map(n=>{
      const ref=n.permit&&n.event.heading.match(/^\p{L}+\s+\d+(?=\s|$)/u)?.[0];
      const label=ref||n.event?.heading||n.source?.title||"להחלטה הקשורה";
      return eventCitation(c,n.event,n.source,"u-cite",label);
    }).join("");
    return links?`<section class="pt-section u-note"${evidence.some(n=>n.permit)?" data-permit":""}>
      <h3>${ic("doc")}איך אפשר לבדוק?</h3><div class="u-support">${links}</div></section>`:"";
  }
  return {layout,documents,examine,primaryStudy,decisionContext,firstSource,preview,drawPreview,related,connections,reviewedConnections,currentStage,currentCheck};
}
