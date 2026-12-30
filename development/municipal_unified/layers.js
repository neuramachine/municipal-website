import {topicPicks} from "./directory.js";
import {storyPlaces} from "./map.js";
import {normalize} from "/progress-timeline/menu-search.js?v=5";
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
const plain=(key,label,more="",icon="arrow",moment)=>button("related",
  `<span>${esc(label)}${more?`<small>${esc(more)}</small>`:""}</span>${ic(icon)}`,
  "jump",`data-key="${esc(key)}"`+(Number.isInteger(moment)?` data-moment="${moment}"`:""));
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
  // This index is for navigation only. Rebuild once when the map catalogue
  // joins the Reader, so a late map can add a destination without a reload.
  let directory,geography,frequency,byDocument;
  const words=text=>distinct(text.toLowerCase().match(/\p{L}{4,}|\b\d{3,}\b/gu)||[]);
  function discoveryRows(){
    if(directory&&geography===c.geo)return directory;
    geography=c.geo;
    directory=new Map();
    frequency=new Map();
    byDocument=null;
    const town=normalize(c.name);
    const maps=new Map(Array.from(c.answerMaps,([id,q])=>[q,c.items.get("map-question:"+id)]));
    for(const row of c.items.values()){
      if(row.detail?.awaiting_source_review)continue;
      const info=c.describe(row);
      const sites=geography?storyPlaces(c,keyOf(row)):[];
      const names=distinct([row.title,info.entry?.heading,info.issue?.title,sites.length===1&&sites[0].name,
        row.kind==="service-question"&&row.terms]);
      const terms=new Set(),phrases=new Set();
      for(const name of names){
        const parts=normalize(name).split(" ");
        for(const [i,w] of parts.entries()){
          if(town&&w.includes(town)||/^\d+$/.test(w))continue;
          if(w.length>=3)terms.add(w);
          const next=parts[i+1];
          // Skip question openers, isolated dates and bare numbers. Keep
          // numbered places such as a district, street or plot.
          if(!next||!i&&name.endsWith("?")||town&&next.includes(town))continue;
          if(/^\d+$/.test(next)?next.length<=3&&w.length>=4:
            w.length>=2&&next.length>=3&&w.length+next.length>=7)phrases.add(w+" "+next);
        }
      }
      for(const term of terms)frequency.set(term,(frequency.get(term)||0)+1);
      const places=distinct([...sites.map(p=>p.id),...info.mapped?.features||[]]);
      directory.set(row,{...info,terms:[...terms],phrases:[...phrases],places,map:maps.get(info.answer),
        site:sites.length===1?sites[0].name:undefined});
    }
    return directory;
  }
  // For questions without a project, choose their most specific shared
  // publication before a general register used by dozens of other answers.
  function commonPublication(info){
    if(!byDocument){
      byDocument=new Map();
      for(const q of directory.values()){
        if(!q.answer||q.mapped)continue;
        for(const id of distinct(primaryDocuments(q).map(s=>s.doc))){
          if(!byDocument.has(id))byDocument.set(id,[]);
          byDocument.get(id).push(q.row);
        }
      }
    }
    const groups=primaryDocuments(info).map(s=>byDocument.get(s.doc))
      .filter(rows=>rows?.length>1).sort((a,b)=>a.length-b.length);
    return (groups[0]||[]).filter(row=>row!==info.row).map(row=>({row,detail:"שאלה שנעזרת באותו מסמך"}));
  }
  // Start with the open decision or selected stage, then follow authored
  // links, questions citing it, sibling decisions, and the actual map sites.
  function itemPicks(info,stage,questions){
    const {row,issue,answer,mapped,insight}=info;
    // Reviewed service links take precedence, including a reviewed empty list.
    if(row.kind==="service-question"&&Object.hasOwn(serviceConnections,row.id))return companions([row]);
    // A vote covering multiple projects is an unreliable source of terms or
    // recommendations for any one of them. Use the selected project's questions.
    const sharedVote=row.kind==="project"&&stage?.kind==="vote"&&c.data.links.some(link=>
      link.src===stage.id&&link.relation==="history"&&c.data.events[link.dst]?.issue!==stage.issue);
    const rows=discoveryRows(),origin=rows.get(row);
    if(!origin)return [];
    const selected=stage||info.entry;
    const owner=selected?.issue||issue?.id;
    const records=new Set(selected?[selected.record].filter(Boolean):info.ids);
    const events=new Set(selected?[selected.id]:answer?.citations||[...records].map(id=>c.event(id)?.id));
    const independent=!issue||!info.ids.some(id=>c.records.get(id)?.issue===issue.id);
    if(!independent)for(const id of events)if(c.data.events[id]?.issue!==owner)events.delete(id);
    const direct=[],linked=[],siblings=[],nearby=[];
    const projects=new Set();
    const project=(id,detail)=>{
      const item=c.items.get("project:"+id);
      if(!item||projects.has(id))return;
      projects.add(id);
      linked.push({row:item,detail});
    };
    if(stage)project(owner,"הנושא של השלב שנבחר");
    for(const link of c.data.links){
      if(!events.has(link.src)||!link.reason||link.relation==="same_sitting")continue;
      const next=c.data.events[link.dst];
      if(!next)continue;
      if(next.issue!==owner){
        if(!["comparison","background"].includes(link.relation))continue;
        project(next.issue,link.reason);
      }
      if(next.record)linked.push({row:c.items.get("record:"+next.record)});
    }
    for(const a of row.actions||[])project(c.records.get(a.record)?.issue,a.questions?.[row.id]||a.title);
    for(const id of insight?.questions||[])project(c.answers.get(id)?.issue);
    for(const id of row.fund?.projects||[])project(id);
    for(const q of questions){
      const other=c.describe(q);
      if(other.issue&&(!issue||other.answer?.citations?.some(id=>events.has(id))))project(other.issue.id);
    }
    // A comparison can cite several individual projects. Their own dated
    // decisions are valid destinations even when the comparison has no file.
    for(const id of records){
      const e=c.event(id);
      if(!e||!events.has(e.id))continue;
      linked.push({row:c.items.get("record:"+id)});
      if(independent)project(e.issue);
    }
    const atStage=selected?.record&&rows.get(c.items.get("record:"+selected.record));
    const terms=new Set(origin.terms),places=new Set(origin.places),phrases=new Set(origin.phrases);
    if(atStage&&atStage!==origin){
      for(const term of atStage.terms)terms.add(term);
      for(const phrase of atStage.phrases)phrases.add(phrase);
      for(const place of atStage.places)places.add(place);
    }
    const keywords=row.kind==="service-question"?normalize(row.terms).split(" ").filter(w=>w.length>=3):[];
    const standalone=answer&&!issue&&!mapped&&!info.ids.length;
    const subjects=info.subjects.filter(id=>c.categories.has(id)&&!["overview","independent"].includes(id));
    const question=answer?.id||row.id;
    for(const other of rows.values()){
      const candidate=other.row;
      if(row===candidate||answer&&other.answer===answer||mapped&&other.mapped?.id===mapped.id)continue;
      const pick={row:other.map||candidate};
      const same=owner&&other.issue?.id===owner;
      const cited=other.answer?.citations?.some(id=>events.has(id));
      const onMap=other.mapped&&(other.mapped.story_question===question||
        other.ids.some(id=>records.has(id)&&(!owner||selected||c.records.get(id)?.issue===owner))||
        other.mapped.related?.includes(mapped?.id));
      if(cited&&(selected||same)||onMap){
        (same||onMap?direct:linked).push(pick);
        if(selected&&cited&&!same)project(other.issue?.id);
        continue;
      }
      if(same){siblings.push(pick);continue}
      if(candidate.fund){
        if(candidate.fund.projects?.includes(owner)||candidate.fund.questions?.includes(question)||
          row.fund?.related?.includes(candidate.id))linked.push({...pick,detail:candidate.fund.amount});
        continue;
      }
      if(candidate.actions){
        if(row.actions?.some(a=>candidate.actions.includes(a))||selected&&candidate.records.includes(selected.record))
          linked.push(pick);
        else if(row.actions?.length===0&&row.role?.group&&candidate.role?.group===row.role.group)
          siblings.push({...pick,detail:candidate.role.title});
        continue;
      }
      if(other.insight&&(other.insight.questions.includes(question)||insight?.trends?.includes(candidate.id)||
        other.insight.trends?.includes(row.id)||selected&&other.insight.questions.some(id=>{
          const q=c.answers.get(id);
          return q?.issue===owner&&q.citations?.includes(selected.id);
        }))){
        linked.push(pick);continue;
      }
      if(cited&&independent){linked.push(pick);continue}
      if(mapped&&other.mapped&&(mapped.related?.includes(candidate.id)||
        mapped.sources?.filter(id=>other.mapped.sources?.includes(id)).length>=2||
        mapped.group&&mapped.group===other.mapped.group&&row.kind===candidate.kind)){
        siblings.push(pick);continue;
      }
      // One broadly tagged vote or a word in a citywide heading is not a
      // relationship. Prefer a shared site, then distinctive terms in the
      // same subject. A specific phrase can connect different subjects.
      const topic=other.subjects.some(id=>subjects.includes(id));
      const site=places.size&&other.places.some(id=>places.has(id));
      const shared=other.terms.filter(w=>terms.has(w));
      const phrase=other.phrases.some(pair=>phrases.has(pair));
      const weight=shared.reduce((sum,w)=>sum+1/frequency.get(w),0);
      const specific=shared.some(w=>frequency.get(w)<rows.size/20);
      const service=keywords.some(word=>other.terms.includes(word));
      if(site&&(topic||shared.length||places.size===1&&other.places.length===1)||
         topic&&specific&&(shared.length>=3||service)||phrase&&shared.length&&(topic||specific||standalone)){
        nearby.push({...pick,site:!!site,weight,phrase});
      }else if(keywords.length&&other.answer){
        const text=other.tokens??=new Set(normalize(other.answer.answer).split(" "));
        if(keywords.filter(w=>text.has(w)).length>=2)nearby.push({...pick,site:false,weight});
      }
    }
    // Maps of a directly connected project come before a different use
    // of the same neighbourhood name.
    const relatedMap=pick=>projects.has(c.answers.get(rows.get(pick.row)?.mapped?.story_question)?.issue);
    nearby.sort((a,b)=>Number(b.site)-Number(a.site)||Number(relatedMap(b))-Number(relatedMap(a))||
      Number(!!b.phrase)-Number(!!a.phrase)||b.weight-a.weight);
    const primary=companions([row]).map(p=>({...p,row:rows.get(p.row)?.map||p.row}));
    if(standalone)linked.push(...commonPublication(info));
    // Map selections retain the ordered, layer-specific comparisons.
    if(mapped){
      primary.push(...similar(info));
      primary.sort((a,b)=>Number(!!a.detail)-Number(!!b.detail));
    }
    const picks=[...(stage?direct.concat(primary):primary.concat(direct)),...linked,...siblings,...nearby];
    return sharedVote?picks.filter(({row:related})=>related?.kind==="question"&&
      c.describe(related).issue?.id===issue?.id):picks;
  }
  function guidedMenu(info,questions,shown){
    const current=keyOf(info.row),origin=guideOrigins.get(current);
    const available=key=>{
      const target=c.items.get(key);
      return target&&!target.detail?.awaiting_source_review;
    };
    if(!available(current)||origin&&!available(origin))return;
    const source=origin?c.describe(c.items.get(origin)):info;
    const guide=residentGuides[origin||current]||(source.row.kind==="question"&&source.card?.guide);
    if(!guide||![...guide.steps,...guide.decisions].every(([key])=>available(key)))return;

    const steps=guide.steps.filter(([key])=>key!==current&&!shown.has(key));
    const decisions=guide.decisions.filter(([key])=>key!==current&&!shown.has(key));
    if(!steps.length||!decisions.length)return;
    const actions=origin?Math.min(3,steps.length):2;
    const jump=([key,label])=>plain(key,label,"","chevron");
    const fullGuide=steps.map(jump);
    if(origin&&!shown.has(origin))fullGuide.push(jump([origin,guide.heading]));
    const section=(heading,icon,links,view,label)=>`<section class="cluster guide-group">
      <div class="row"><h3>${ic(icon)}${heading}</h3>
      ${button("connection-view",label,"tiny",`data-view="${view}"`)}</div>
      ${links.map(jump).join("")}</section>`;
    const related=distinct([...decisions.map(([key])=>key),origin,...questions.map(keyOf)])
      .filter(key=>key!==current&&!shown.has(key)&&available(key));
    return {
      displayed:[...steps.slice(0,actions),...decisions.slice(0,4-actions)].map(([key])=>c.items.get(key)),
      heading:guide.title!==info.row.title?guide.title:undefined,
      html:section("מה אפשר לעשות?","talk",steps.slice(0,actions),"steps","למדריך המלא")+
        section("החלטות ומעקב","path",decisions.slice(0,4-actions),"questions","כל השאלות"),
      lists:{
        steps:{title:guide.title,items:fullGuide},
        questions:{title:"שאלות קשורות",items:related.map(key=>jump([key,c.items.get(key).title]))}
      }
    };
  }
  function reviewedConnections({q,v,entry,latest},info,level,moment,shown=new Set()){
    const project=entry.p;
    const sources=v.proof.filter(r=>!r.section&&documentId(r.doc)).map(r=>
      cite({...r,record:""},"jump source-jump",r.title));
    const proof=box("מקורות לתשובה",group(distinct(sources),2),"book");
    const heading=project.label!==q.title?"עוד על "+project.label:undefined;
    const empty=note("עדיין לא נמצאו פריטים קשורים.");
    // A previous version must never acquire the project's later decisions.
    if(!latest)return {heading,html:proof||empty};
    const published=c.describe(c.items.get("question:"+q.id));
    const source=published.issue?.id===project.id&&published.card&&brief(published).primary;
    const verified=source&&v.proof.some(r=>!r.section&&r.doc===source.doc&&r.page===source.page);
    if(verified&&level===1)return connections(published,level,{moment},null,shown);

    const stages=level===2&&info.row?milestones(c,info):[];
    const stage=stages.length&&currentStage(info,moment,stages);
    const siblings=project.questions.filter(other=>other.id!==q.id&&!shown.has("question:"+other.id));
    const cites=other=>stage&&c.answers.get(other.id)?.citations?.includes(stage.id);
    siblings.sort((a,b)=>Number(!!cites(b))-Number(!!cites(a)));
    const links=siblings.map(other=>plain("question:"+other.id,other.title,"","chevron"));
    const picks=(v.decisions||[]).map(d=>({row:c.items.get("record:"+d.id)}));
    const owner=c.items.get("project:"+project.id);
    const origin=verified?published:c.describe(owner);
    if(origin.row)picks.push(...itemPicks(origin,stage,c.related(origin)));
    const exclude=[published.row,...Array.from(shown,key=>c.items.get(key)),
      ...project.questions.map(item=>c.items.get("question:"+item.id)),
      ...stages.map(e=>c.items.get("record:"+e.record))];
    if(stages.length)exclude.push(owner);
    else if(owner)picks.push({row:owner});
    const menu=suggestions({picks,shown:exclude,query:q.title,extra:true});
    const html=(level===3?proof:"")+box("עוד שאלות בנושא",group(links,3),"talk")+menu.html;
    return {heading,focus:stage&&date(stage),html:html||proof||empty};
  }
  // Use authored relationships and the originating decisions as navigation
  // links. Only actual published destinations may leave a selection.
  function companions(shown,allowed=()=>true){
    const picks=[],seen=new Set(shown);
    const add=(row,detail)=>{
      if(!row||seen.has(row)||row.detail?.awaiting_source_review||!allowed(row))return;
      seen.add(row);picks.push({row,detail});
    };
    for(const item of shown){
      const info=c.describe(item);
      const services=item.kind==="service-question"&&serviceConnections[item.id];
      if(services){
        for(const key of services)add(c.items.get(key));
        continue;
      }
      for(const row of c.related(info)){
        const other=c.describe(row);
        const shared=info.mapped?.features?.filter(id=>other.mapped?.features?.includes(id));
        const names=shared?.map(id=>c.geo.features[id]?.name_he).filter(Boolean);
        add(row,names?.length&&other.subject!==info.subject?"מקומות משותפים במפות · "+names.slice(0,2).join(", "):undefined);
      }
      const project=projectFor(info);
      if(project)add(c.items.get("project:"+project.id));
      for(const id of info.ids){
        if(!info.issue||c.records.get(id)?.issue===info.issue.id)add(c.items.get("record:"+id));
      }
      for(const id of item.fund?.projects||[])add(c.items.get("project:"+id));
      for(const action of item.actions||[])add(c.items.get("record:"+action.record));
    }
    return picks;
  }

  // Related topics are navigation, never evidence for a claim. Start with
  // the published category and rank by the actual map and place labels.
  function similar(info){
    const {row,mapped,subjects}=info,topic=subjects[0];
    if(!c.categories.has(topic)||["independent","overview"].includes(topic))return [];
    const places=new Set((mapped?.features||[]).map(id=>normalize(c.geo?.features[id]?.name_he)).filter(Boolean));
    const terms=new Set(words(normalize(row.title)));
    const ranked=[];
    for(const pick of topicPicks(c,topic)){
      const q=c.describe(pick.row);
      if(q.subjects[0]!==topic||q.row===row||mapped&&mapped.id===q.mapped?.id)continue;
      const layer=mapped?.layers?.some(id=>q.mapped?.layers?.includes(id));
      const feature=mapped?.features?.some(id=>q.mapped?.features?.includes(id));
      const location=c.geo&&places.size&&storyPlaces(c,keyOf(q.row)).some(p=>places.has(normalize(p.name)));
      const title=normalize(q.row.title);
      const named=[...places].some(name=>name.length>=4&&title.includes(name));
      const shared=words(title).filter(word=>terms.has(word)).length;
      // A topic alone cannot tie a project or decision to a mapped place.
      if(!layer&&!feature&&!location&&!named&&!shared)continue;
      ranked.push({...pick,layer,feature,location,named,shared});
    }
    // A map can be its topic's only entry. A distinct subject phrase
    // in the published answer may also occur in planning or funding titles.
    // Require a pair of words, one of which is also in the map's question.
    if(!ranked.length&&mapped?.answer){
      const text=normalize(mapped.answer).split(" ");
      const phrases=[];
      for(let i=1;i<text.length;i++){
        const pair=text.slice(i-1,i+1);
        if(!pair.some(w=>terms.has(w))||pair.some(w=>w.length<3))continue;
        const pattern=pair.map(w=>"[ובכלמהש]?"+(terms.has(w)?w:w.replace(/^[ובכלמהש](?=[א-ת]{3,}$)/u,""))).join(" ");
        phrases.push(new RegExp("(?:^| )"+pattern+"(?: |$)","u"));
      }
      if(phrases.length)for(const other of c.items.values()){
        if(other===row||other.detail?.awaiting_source_review)continue;
        const title=normalize(other.title);
        if(phrases.some(re=>re.test(title)))ranked.push({row:other});
      }
      return ranked;
    }
    return ranked.sort((a,b)=>Number(!!b.layer)-Number(!!a.layer)||Number(!!b.feature)-Number(!!a.feature)||
      Number(!!b.location)-Number(!!a.location)||Number(b.named)-Number(a.named)||
      Number(!!c.describe(b.row).card?.discovery)-Number(!!c.describe(a.row).card?.discovery)||b.shared-a.shared);
  }

  function suggestions({heading,label,picks,shown=[],query,notice,extra=false,study=false,diverse=true}){
    const seen=new Set(),groups=new Map();
    const block=(row,origin=false)=>{
      const {answer,mapped,entry}=c.describe(row);
      // A map alias, a question and its short Reader title can all lead
      // to the same answer. Compare both identities and displayed wording.
      const ids=[keyOf(row),answer&&"question:"+answer.id,mapped&&"map:"+mapped.id,
        ...[row.title,row.brief?.title,entry?.heading,...row.aliases||[]].filter(Boolean).map(normalize)];
      if(!origin&&ids.some(id=>seen.has(id)))return false;
      for(const id of ids)if(id)seen.add(id);
      return true;
    };
    for(const row of shown)if(row)block(row,true);
    if(query)seen.add(normalize(query));
    const add=(name,icon,html,issue)=>{
      if(!groups.has(name))groups.set(name,{icon,items:[],more:[],issues:new Set()});
      const group=groups.get(name);
      // Show different projects first when one case has many follow-ups.
      if(diverse&&issue&&group.issues.has(issue))group.more.push(html);
      else {group.items.push(html);group.issues.add(issue);}
    };
    for(const {row,detail,moment,finding,heading:name} of picks){
      if(finding){
        if(seen.has(finding)||seen.has(normalize(name)))continue;
        seen.add(finding);seen.add(normalize(name));
        add("עוד במפה","areas",button("map-finding",`<span>${esc(name)}<small>${esc(detail)}</small></span>${ic("pin")}`,
          "jump",`data-finding="${esc(finding)}"`));
        continue;
      }
      if(!row||row.detail?.awaiting_source_review||c.items.get(keyOf(row))!==row||!block(row))continue;
      const {entry,mapped,issue}=c.describe(row);
      const title=row.brief?.title||entry?.heading||row.title;
      const sub=[detail,entry&&date(entry)].filter(Boolean).join(" · ");
      const link=plain(keyOf(row),title,sub,"chevron",moment);
      if(entry)add(study?"החלטות לבדיקה":"החלטות קשורות","doc",link,issue);
      else if(study)add("שאלות על הבדיקה","talk",link,issue);
      else if(row.kind==="map-question"||mapped?.features?.length)add("עוד במפה","areas",link);
      else if(row.kind.endsWith("question"))add("שאלות נוספות","talk",link,issue);
      else if(row.fund)add("כסף ומימון","wallet",link);
      else if(row.actions)add("מי במועצה","users",link);
      else add("מיזמים וסקירות","path",link);
    }
    const html=[...groups].map(([name,{icon,items,more}])=>box(name,items.concat(more).slice(0,3).join(""),icon)).join("");
    return {heading,label,html:html||(extra?"":note(notice||"לא נמצאו פריטים נוספים שמתאימים לבחירה הזו."))};
  }
  function connections(info,level,t,finding,shown=new Set()){
    const {row,entry,mapped}=info;
    const questions=c.related(info);
    const focused=finding?.row===row;
    const stages=focused?(finding.events||[]).map(item=>item.event):level===2?milestones(c,info):[];
    const stage=focused?stages.length===1&&stages[0]:level===2&&currentStage(info,t.moment,stages);
    const exclude=[row,...Array.from(shown,key=>c.items.get(key))];
    // Even stages on another timeline page are part of the open story.
    for(const e of stages)if(e.record)exclude.push(c.items.get("record:"+e.record));
    const guide=level===1&&!focused&&guidedMenu(info,questions,shown);
    const picks=itemPicks(info,stage,questions);
    const sections=[];
    let focus=stage&&date(stage);
    if(guide){
      sections.push(guide.html);
      exclude.push(...guide.displayed);
    }
    if(focused){
      const ids=new Set(stages.map(e=>e.id));
      const cited=questions.filter(q=>c.describe(q).answer?.citations?.some(id=>ids.has(id)));
      picks.unshift(...cited.map(row=>({row})));
      if(!cited.length){
        const docs=stages.flatMap(refs.forEvent).filter(s=>s.doc);
        sections.push(box("מקורות לממצא",group(distinct(docs.map(s=>cite(s,"jump source-jump",s.title))),3),"book"));
      }
    }else if(level===3){
      const check=currentCheck(info,t);
      if(check&&check.title!==row.title)focus=check.title;
      const docs=check?.docs||primaryDocuments(info);
      const sources=docs.filter(s=>s.doc||s.url&&!mapFormat(s));
      const current=s=>s.doc&&t.preview?.id===s.doc&&(t.preview.meta?.kind==="text"||t.preview.page===(s.page||1));
      const list=sources.sort((a,b)=>Number(current(b))-Number(current(a)))
        .map(s=>cite(s,"jump source-jump",s.title||s.publisher||"מסמך המקור"));
      sections.push(box(check?"המקורות לבדיקה הזו":"מקורות לפריט",group(distinct(list),3)||
        sourceList(docs.filter(mapFormat)),"book"));
      // Only exact study and page matches may be labelled as evidence.
      // All other destinations go in the separate discovery groups below.
      if(check){
        const matched=questions.filter(q=>studies[keyOf(q)]?.[0]===check.study);
        const events=entry?c.data.links.filter(l=>l.src===entry.id&&l.relation!=="same_sitting"&&l.reason)
          .map(l=>c.data.events[l.dst]).filter(e=>e?.issue===entry.issue):info.ids.map(c.event);
        const relevant=events.filter(e=>e?.record&&refs.forEvent(e).some(s=>
          s.doc&&docs.some(d=>d.doc===s.doc&&d.page===s.page)));
        const exact=suggestions({picks:[...matched,...relevant.map(e=>c.items.get("record:"+e.record))].map(row=>({row})),
          shown:exclude,extra:true,study:true});
        sections.push(exact.html);
        exclude.push(...matched,...relevant.map(e=>c.items.get("record:"+e.record)));
      }
    }
    // A precise site can identify a decision more clearly than the
    // broad planning category without repeating the decision or project.
    const site=entry&&discoveryRows().get(row)?.site;
    const place=site&&![row.title,entry.heading,info.issue.title].some(title=>normalize(title)===normalize(site));
    const heading=guide?.heading||(place?"עוד על "+site:
      info.subjects[0]==="independent"?"מה עוד אפשר לגלות?":undefined);
    const menu=suggestions({picks,shown:exclude,extra:true,diverse:!!mapped||!!info.insight});
    sections.push(menu.html);
    if(level===2&&mapped){
      const zones=(mapped.features||[]).filter(k=>c.zones.get(k)?.records.size).map(k=>
        button("zone",esc(c.zones.get(k).label)+ic("arrow"),"jump",`data-key="${esc(k)}"`));
      sections.push(box("אזורים בשאלה",group(zones),"pin"));
    }
    if(!sections.some(Boolean)){
      const source=primaryDocuments(info).find(s=>s.doc);
      sections.push(source?box("מקור המידע",cite(source,"jump source-jump",source.title),"book"):
        note("לא נמצאו פריטים נוספים שמתאימים לבחירה הזו."));
    }
    return {heading,focus,lists:guide?.lists,label:focused?"בעקבות הבחירה במפה":undefined,html:sections.join("")};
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
  return {layout,documents,examine,primaryStudy,decisionContext,firstSource,preview,drawPreview,related,connections,reviewedConnections,companions,similar,suggestions,currentStage,currentCheck};
}
