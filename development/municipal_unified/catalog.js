import {questionBriefs} from "./studies.js";

import {ic,mark,button,esc} from "./toolbar.js";
export {ic,mark,button,esc};

// Shared Reader views also insert links after map and document loads. Adjust
// only their link labels here, without changing the original site's templates.
export function watchSourceLinks(doc,signal){
  const selector='a[target="_blank"]';
  function clean(link){
    if(!link.textContent.trimEnd().endsWith("↗"))return;
    // Archive results nest the action inside a caption beneath the title.
    const labels=doc.createTreeWalker(link,NodeFilter.SHOW_TEXT);
    while(labels.nextNode()){
      const text=labels.currentNode;
      if(text.data.includes("↗"))text.data=text.data.replace(/\s*↗\s*$/u,"");
    }
    if(!link.hasAttribute("aria-description"))link.setAttribute("aria-description","נפתח בלשונית חדשה");
  }
  function scan(node){
    if(node.matches?.(selector))clean(node);
    else node.querySelectorAll?.(selector).forEach(clean);
  }
  scan(doc.body);
  const observer=new MutationObserver(changes=>{
    for(const {target,addedNodes} of changes){
      const link=target.closest?.(selector);
      if(link)clean(link);
      else addedNodes.forEach(scan);
    }
  });
  observer.observe(doc.body,{childList:true,subtree:true});
  signal?.addEventListener("abort",()=>observer.disconnect(),{once:true});
}

import {broadQuestions,questionCards} from "./broad.js";
import {readerMaps,readerSearch,questionTopics,subscriptions,decisionIndex,decisionZones,projectUpdates,namedProject,projectEvidence}
  from "/progress-timeline/question-header.js";
import {financeIndex,financeMatches} from "/progress-timeline/finance.js";
import {dutyIndex} from "/progress-timeline/public-duties.js";
import {names,roleSources} from "/progress-timeline/duty-records.js?v=2";
import {timelineSearchRows,normalize} from "/progress-timeline/menu-search.js?v=5";
import {withDateContext,indexDecisionHistory} from "/progress-timeline/decision-history.js";
import {bindContent,identity,indexChanges,residentContent} from "/progress-timeline/decision-changes.js";

// Keep identifiers, dates and figures in source order inside Hebrew sentences.
export const displayValue=value=>esc(value).replace(/\d+(?:[-–/.,_]\d+)+%?|\d+%/g,'<bdi dir="ltr">$&</bdi>');
export const keyOf=row=>row.kind+":"+row.id;

// Projection shared by the offline text index and the on-screen quotation
// check. Source objects stay in the browser, attached to the owning field.
export function panelFields(c,row) {
  const fields=[];
  const add=(text,sources=[],heading="")=>{
    if(text&&typeof text==="string")fields.push({text,sources,heading});
  };
  if(row.actions){
    const doc=a=>({title:a.source,pages:a.pages,sha:a.sha,url:a.publicUrl});
    const role=(row.role?.refs||[]).map(id=>doc(c.roleSources[id]));
    add([row.title,row.role?.title].filter(Boolean).join(" · "),role);
    add(row.role?.note,role);
    for(const a of row.actions){
      const date=a.date.split("-").reverse().join(".");
      for(const [who,what,description] of a.actions)if(who===row.id||a.body===row.id){
        add([date,c.items.get("official:"+who)?.title,what,description].filter(Boolean).join(" · "),
          [doc(a)],a.questions?.[row.id]||a.title);
      }
    }
  }else if(row.fund){
    const f=row.fund;
    const links=refs=>refs.map(([title,sha,page])=>({title,sha,page}));
    const all=f.steps.flatMap(s=>links(s[2]));
    add([f.amount,f.status,f.summary].filter(Boolean).join(" · "),all);
    if(f.transfer)add(f.transfer.map(([name])=>name).join(" ← "),all);
    for(const [name,text,refs] of f.steps)add(name+" · "+text,links(refs));
    add(f.gap,all,"מה עדיין פתוח?");
  }else if(row.kind==="insight"){
    const links=block=>block.links;
    const all=row.blocks.flatMap(links);
    for(const text of [row.card?.what,row.entry.answer,row.card?.impact,row.entry.next])add(text,all);
    if(row.entry.contact)add([row.entry.contact[0],row.entry.contact[2]].filter(Boolean).join(" · "),[{title:row.entry.contact[0],url:row.entry.contact[1]}]);
    for(const block of row.blocks){
      add(block.note||block.text,links(block),block.title);
      if(block.columns)for(const r of block.rows||[]){
        add(block.columns.map((k,i)=>k+" "+r[i]).join(" · "),links(block),block.title);
      }
    }
  }
  return fields;
}
const index=items=>new Map(items.map(item=>[item.id,item]));
export const one=items=>items?.length===1 ? items[0] : "";
export const $=selector=>document.querySelector(selector);
export const reader=location.origin+"/";

// The initial catalogues can take longer than ordinary lookups on mobile.
async function read(url,timeout=45000,takeDownload) {
  const response=await (takeDownload?.(url)??fetch(url,{signal:AbortSignal.timeout(timeout)}));
  if(!response.ok) throw Error("Reader unavailable");
  return {data:await response.json(),...identity(response)};
}

export async function json(url,timeout=15000,takeDownload) {
  return (await read(url,timeout,takeDownload)).data;
}

export async function load(takeDownload) {
  const resource=url=>read(url,45000,takeDownload);
  const [reviewed,presentation,editorial]=await Promise.all([
    resource("/progress-timeline/reviewed.json"),
    resource("/api/presentation?research=1&progress_preview=1"),
    residentContent()
  ]);
  const collection=presentation.data;
  const data=withDateContext(reviewed.data);
  const municipality=data.cities[0];
  const city=municipality.id;
  // A reload can straddle two workers. Only decorate decisions from one edition.
  const briefs=bindContent(data,editorial,reviewed,presentation);
  const issues=index(data.issues.filter(i=>i.city===city));
  const records=index(data.records.filter(r=>issues.has(r.issue)));
  const event=id=>data.events[records.get(id)?.milestone];
  const changes=indexChanges(collection,data);
  const decisions=decisionIndex(collection,event,(sha)=>data.source_copies[sha],changes);
  const topics=questionTopics(collection,city,data);
  topics.labels.set("independent","שאלות נוספות");
  const timeline=timelineSearchRows(collection,records,issues,data.events).get(city)
    .filter(r=>r.kind==="record" && records.has(r.id))
    .sort((a,b)=>(event(b.id).observed||"").localeCompare(event(a.id).observed||""));
  const questions=data.menu_questions.filter(q=>q.city===city);
  let insights=[],insightsFailed=false;
  try {insights=await broadQuestions(city,data);}
  catch {insightsFailed=true;}
  // Every surface uses one set of published identities, dates and relationships.
  const byIssue=new Map(), stages=new Map();
  for(const row of timeline) {
    const id=records.get(row.id).issue;
    if(!byIssue.has(id))byIssue.set(id,[]);
    byIssue.get(id).push(row.id);
  }
  for(const e of Object.values(data.events)){
    if(!issues.has(e.issue))continue;
    if(!stages.has(e.issue))stages.set(e.issue,[]);
    stages.get(e.issue).push(e);
  }
  // Publication order can interleave several sources. Keep undated entries
  // separate at the end and preserve the published order for equal dates.
  const sortDate=e=>e.undatedLabel||!e.observed?"~":e.observed;
  for(const list of stages.values())list.sort((a,b)=>{
    const left=sortDate(a),right=sortDate(b);
    return left===right?a.seq-b.seq:left<right?-1:1;
  });
  // The backend can supply a reviewed document timeline with no register decisions.
  for(const item of issues.values()){
    if(item.source_timeline===true&&stages.has(item.id)&&!byIssue.has(item.id))byIssue.set(item.id,[]);
  }
  const projects=[...byIssue].map(([id,records],rank)=>{
    const item=issues.get(id);
    const terms=[item.place,item.status,...(item.source_aliases||[])].join(" ");
    return {kind:"project",id,title:item.title,records,detail:{},terms,rank};
  });
  const evidence=projectEvidence(data), projectList=[...issues.values()];
  const funds=financeIndex(data,collection,city);
  const finance=funds.map((fund,rank)=>({kind:"finance",id:fund.id,title:fund.title,records:fund.records.map(r=>r[0]),
    detail:{},fund,terms:[...fund.refs,...(fund.keywords||[]),fund.status,fund.summary].join(" "),rank}));
  const duties=dutyIndex(data,collection,city);
  const officials=[...duties.byActor].map(([id,actions],rank)=>{
    const role=duties.roles.get(id);
    return {kind:"official",id,title:names[id]||role?.alias||role?.title,role,actions,
      records:[...new Set(actions.map(a=>a.record))],detail:{},terms:[role?.alias,role?.title].join(" "),rank};
  });
  const published=[...insights,...projects,...finance,...officials,...questions,...timeline];
  const items=new Map(published.map(r=>[keyOf(r),r]));
  const answers=index(data.questions.filter(q=>q.city===city));
  // Compare published sections within the same subject. A shared introduction
  // is useful background, but the question's own section should come first.
  const sectionsByIssue=new Map();
  for(const q of answers.values()){
    if(!sectionsByIssue.has(q.issue))sectionsByIssue.set(q.issue,new Map());
    sectionsByIssue.get(q.issue).set(q.id,q.parts.filter(p=>p.kind!=="record_request"&&p.text));
  }
  function answerSections(answer){
    const group=sectionsByIssue.get(answer.issue);
    const parts=group.get(answer.id);
    if(parts.length<2)return parts;
    const others=[...group.values()].filter(list=>list!==parts);
    const shared=new Set(others.flatMap(list=>list.map(p=>p.text)));
    const own=parts.filter(p=>!shared.has(p.text));
    if(own.length)return own;
    const sameLead=others.filter(list=>list[0]?.text===parts[0].text);
    if(!sameLead.length)return parts;
    // With identical answers, only promote a section if its own heading
    // contains a term from the question that no other heading shares.
    if(sameLead.some(list=>list.length===parts.length&&list.every((p,i)=>p.text===parts[i].text))){
      const words=new Set(normalize(answer.title).split(" ").filter(w=>w.length>=4));
      for(const [id,list] of group)if(sameLead.includes(list)){
        for(const term of normalize(answers.get(id).title).split(" "))words.delete(term);
      }
      const hits=parts.filter(p=>normalize(p.basis).split(" ").some(w=>words.has(w)));
      if(hits.length===1)return hits;
    }
    // When every passage is shared, preserve the author's order and
    // prefer two adjacent passages that are presented together only here.
    for(let i=0;i+1<parts.length;i++){
      const repeated=others.some(list=>list.some((p,j)=>p.text===parts[i].text&&
        list[j+1]?.text===parts[i+1].text));
      if(!repeated)return parts.slice(i,i+2);
    }
    return parts;
  }
  const council=index([...issues.values()].flatMap(i=>i.council_questions||[]));
  const versions=new Map();
  const cards=await questionCards(answers,questionBriefs);
  function displayTitle(row,card) {
    if(!card||row.title===card.title)return;
    row.aliases=[...(row.aliases||[]),row.title];
    row.terms=[row.terms,row.title].join(" ");
    row.title=card.title;
  }
  for(const row of questions)if(row.kind==="question")displayTitle(row,cards.get(row.id));
  // Use the plain question for discovery, keeping the original heading
  // searchable and the dated record intact in the timeline.
  for(const row of timeline){
    const copy=briefs?.[row.id],entry=event(row.id);
    if(!copy||changes.get(row.id)?.step.warning||entry.source?.sha!==copy.sha256||
      data.source_copies[copy.sha256]!==copy.doc||
      !entry.pages?.includes(copy.page))continue;
    row.brief=copy;
    displayTitle(row,copy);
  }
  // Bind numbered place queries to their own labels. Build the vocabulary from
  // the municipality's location fields, never from arbitrary answer text.
  const labels=new Set(), locations=new Map();
  const fieldName=word=>normalize(word.replace(/ות$/u,"ה"));
  for(const issue of projectList){
    for(const [,word] of (issue.place||"").matchAll(/(\p{L}+)\s+\d/gu))labels.add(fieldName(word));
  }
  function identifiers(text,location=false){
    const fields=[];
    // One label can cover a list of individual numbers and disjoint ranges.
    const groups=/([\p{L} ]+?)\s+(\d+(?:\s*[-–,]\s*\d+)*)/gu;
    for(const [,phrase,numbers] of (text||"").matchAll(groups)){
      const words=phrase.trim().split(/\s+/);
      // A published location can qualify a field with its registry before the list.
      const first=fieldName(words[0]);
      const label=location&&labels.has(first)?first:fieldName(words.at(-1));
      for(const [,from,to] of numbers.matchAll(/(\d+)(?:\s*[-–]\s*(\d+))?/g))
        fields.push({label,from:+from,to:Number(to||from)});
    }
    return fields;
  }
  for(const issue of projectList)
    locations.set(issue.id,identifiers(issue.place,true).concat(identifiers(issue.title)));
  function placeMatches(query){
    if(!/^(?:\p{L}+\s+\d+\s*)+$/u.test(query))return;
    const wanted=identifiers(query);
    if(!wanted.every(f=>labels.has(f.label)))return;
    const includes=(fields,target)=>fields.some(f=>
      (f.label===target.label||/^[בכלמהש]/u.test(f.label)&&f.label.slice(1)===target.label)&&
      f.from<=target.from&&target.from<=f.to);
    const hits=[];
    for(const row of published){
      const issue=row.kind==="project"?row.id:row.kind==="record"?records.get(row.id)?.issue:answers.get(row.id)?.issue;
      const fields=identifiers(row.title).concat(locations.get(issue)||[]);
      if(wanted.every(f=>includes(fields,f)))hits.push({row,exact:normalize(row.title)===query});
    }
    return hits;
  }
  let match=readerSearch(published);
  function search(query) {
    const places=placeMatches(normalize(query));
    if(places)return {hits:places,decisionOnly:false};
    const result=match(query);
    if(!result.decisionOnly&&normalize(query).length>=2){
      const project=namedProject(projectList,query,data.events,evidence);
      const fund=financeMatches(funds,query,normalize,true)[0];
      const best=project?items.get("project:"+project.id):fund?items.get("finance:"+fund.id):null;
      if(best&&!result.hits.some(hit=>hit.row===best))result.hits.push({row:best});
      const n=result.hits.findIndex(h=>best?h.row===best:h.row.kind==="insight"&&!h.similar);
      if(n>0&&!result.hits[0]?.exact)result.hits.unshift(...result.hits.splice(n,1));
    }
    return result;
  }
  const available=new Set([...insights.flatMap(q=>q.entry.browse||[]),...questions.flatMap(q=>topics.subjects(q)),...timeline.flatMap(r=>topics.byRecord.get(r.id)||[])]);
  const categories=new Map([...topics.labels].filter(([id])=>available.has(id)));
  const catalog={
    projects,finance,officials,duties,roleSources,byIssue,stages,answerSections,evidence,
    decisionContext:collection.resident_decision_context||{},
    mapRecordIndex:new Map(collection.episodes.filter(r=>r.municipality_id===city)
      .map(r=>r.id).sort().map((id,i)=>[id,i])),
    city, name:municipality.label, data, issues, records, event, answers, council, decisions,
    topics, categories, changes, timeline, questions, insights, insightsFailed, items, search,
    history:indexDecisionHistory(data), subscriptions:subscriptions(city),
    reloadFollows(){this.subscriptions=subscriptions(city);},
    zones:new Map(), maps:new Map(), geo:null, answerMaps:new Map(),
    setGeography(g) {
      if (g.city!==city) throw Error("Wrong city");
      this.geo=g;
      this.zones=decisionZones(g);
      // Combine directory records only. Map selections retain their original
      // point, line or polygon and all existing area links remain usable.
      const aliases=zone=>normalize(zone.label.split(" · ")[0]).split(" ")
        .filter(word=>word!==normalize(this.name)).map(word=>word.replace(/^ה(?=[א-ת]{3})/,"")).sort().join(" ");
      for(const [key,point] of this.zones){
        if(point.type!=="point")continue;
        const street=[...point.records.values()][0].kind==="street";
        const candidates=[...this.zones].filter(([id,shape])=>aliases(point)===aliases(shape)&&
          (street?shape.type==="line"&&[...shape.records.values()][0].kind==="street":
            shape.type==="polygon"&&g.local_map.near?.[key]?.neighborhoods?.includes(id)));
        if(candidates.length!==1)continue;
        const [id,shape]=candidates[0];
        point.directoryId=id;
        (shape.directoryAliases??=[]).push(point.label);
        shape.directoryRecords??=new Map(shape.records);
        for(const [record,place] of point.records)shape.directoryRecords.set(record,place);
        point.directoryRecords=shape.directoryRecords;
      }
      this.maps=index([...g.questions,...g.renters]);
      // Use only the Reader's explicit feature links, including area-specific choices
      // and approved maps which do not have a separate menu entry.
      this.byFeature=readerMaps(g,city).byFeature;
      for(const group of this.byFeature.values())for(const row of group) {
        if(items.has(keyOf(row)))continue;
        items.set(keyOf(row),{...row,detail:{},rank:items.size,terms:row.locations.map(f=>f.text).join(" ")});
        if(row.id!==row.mapId) {
          const question=this.maps.get(row.mapId);
          const choice=question.choices.find(item=>row.id===row.mapId+"~"+item.area);
          this.maps.set(row.id,{...question,answer:choice.text||question.answer,features:row.features,
            sources:row.sourceIds,choices:[]});
        }
      }
      // A story may link a different follow-up question or a single area.
      // Join only the same published question, with no area choice.
      for(const map of g.questions) {
        const answer=answers.get(map.story_question);
        if(!answer||map.title!==answer.title||map.choices?.length)continue;
        this.answerMaps.set(map.id,answer);
        const row=items.get("map-question:"+map.id);
        if(row)displayTitle(row,cards.get(answer.id));
      }
      match=readerSearch([...items.values()]);
    },
    version(row) {
      if(row.kind==="insight")return row.revision;
      if(row.fund)return row.fund.version;
      if(row.kind==="official")return JSON.stringify([row.role?.refs,row.actions.map(r=>r.id)]);
      const {issue,answer,mapped}=this.describe(row);
      if(issue&&!mapped) {
        if(!versions.has(issue.id))versions.set(issue.id,projectUpdates(data,issue));
        return versions.get(issue.id);
      }
      // Items without project histories still have a published answer.
      const text=JSON.stringify([row.title, mapped||answer?.answer||row.detail]);
      let version=0;
      for(let i=0;i<text.length;i++)version=(Math.imul(version,31)+text.charCodeAt(i))|0;
      return "item:"+version;
    },
    describe(row) {
      if (!row) return {};
      const id=row.id;
      const record=row.kind==="record"?records.get(id):null;
      const answer=row.kind==="question"?answers.get(id):row.kind==="map-question"?this.answerMaps.get(id):null;
      const request=row.kind==="council-question"?council.get(id):null;
      const mapped=["map-question","renter-question"].includes(row.kind)?this.maps.get(id):null;
      const issue=issues.get(row.kind==="project"?row.id:record?.issue||answer?.issue||request?.issue);
      const ids=record?[id]:(row.records||[]).filter(k=>records.has(k));
      const insight=row.kind==="insight"?row.entry:null;
      const categories=insight?insight.browse||[]:row.kind==="project"?[...new Set(ids.flatMap(k=>topics.byRecord.get(k)||[]))]:row.fund?["finance"]:row.actions?["administration"]:record?topics.byRecord.get(id)||[]:topics.subjects(row);
      return {row,record,answer,request,mapped,issue,ids,insight,card:cards.get(answer?.id),
        topic:insight?categories[0]:one(categories),subject:topics.labels.get(categories[0]),subjects:categories,
        step:record?changes.get(id):null, decision:record?decisions.get(id):null,
        entry:record?event(id):null, title:record?issue.title:row.title};
    },
    // Only authored connections, or the item's own case and citations. A
    // shared budget decision, meeting, broad topic or publisher isn't enough.
    related(info) {
      const {row,entry,issue,insight,answer,mapped}=info;
      if(!row)return [];
      const direct=new Set([...(row.fund?.questions||[]),...(insight?.questions||[]),mapped?.story_question]
        .filter(Boolean).map(id=>"question:"+id));
      if(info.request?.context_question)direct.add("question:"+info.request.context_question);
      for(const pair of row.detail?.parts||[])direct.add(pair.join(":"));
      if(row.detail?.related_question)direct.add(row.detail.related_question.join(":"));
      const reviewed=new Set(insights.filter(r=>r.entry.questions.includes(answer?.id||row.id))
        .flatMap(r=>r.entry.questions));
      const matches=[];
      for(const q of questions) {
        if(q===row||q.detail.awaiting_source_review||q.title===row.title)continue;
        const other=answers.get(q.id)||this.answerMaps.get(q.id);
        if(answer&&other===answer)continue;
        const map=["map-question","renter-question"].includes(q.kind)&&this.maps.get(q.id);
        const explicit=direct.has(keyOf(q))||q.detail.related_question?.join(":")===keyOf(row)||
          q.detail.parts?.some(pair=>pair.join(":")===(answer?"question:"+answer.id:keyOf(row)));
        const same=issue&&issue.id===other?.issue;
        const cited=other?.citations||[];
        const common=cited.filter(id=>data.events[id]?.issue===issue?.id&&answer?.citations?.includes(id)).length;
        let score=0;
        if(explicit)score=100;
        else if(same&&(entry?cited.includes(entry.id):!answer||common))score=10+common+(reviewed.has(q.id)?10:0);
        else if(mapped&&map&&map!==mapped&&mapped.layers?.some(l=>map.layers?.includes(l))
            &&mapped.sources?.some(s=>map.sources?.includes(s))){
          const places=mapped.features?.some(f=>map.features?.includes(f));
          const sameData=mapped.sources.length===map.sources.length&&mapped.sources.every(s=>map.sources.includes(s));
          if(places||sameData)score=(places?2:0)+(sameData?1:0);
        }
        if(score)matches.push({q,score});
      }
      matches.sort((a,b)=>b.score-a.score||Number(b.q.audience==="resident")-Number(a.q.audience==="resident"));
      return topics.distinct(matches.map(m=>m.q));
    },
    extended(row) {
      const url=new URL(reader);
      if(row){url.searchParams.set(row.kind,row.id);url.searchParams.set("layer","3");}
      return url.href;
    }
  };
  return catalog;
}
