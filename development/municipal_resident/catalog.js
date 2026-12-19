const icons={
 school:"m2 9 10-5 10 5-10 5L2 9Zm4 3v5q6 4 12 0v-5m4-3v7",
 bus:"M5 16V6q0-3 3-3h8q3 0 3 3v10q0 3-3 3H8q-3 0-3-3ZM5 7h14M5 13h14M8 16h.1M16 16h.1M7 19v2m10-2v2",
 house:"m2 11 10-8 10 8M5 10v11h5v-7h4v7h5V10",
 key:"M9 12a6 6 0 1 1 4 3l-2 2H8v3H3v-3l6-5ZM16 8h.1",
 leaf:"M4 17C0 4 14 8 20 3c2 13-4 20-14 16M3 21l11-10",
 music:"M9 17V6l12-3v11M9 17a3.5 3 0 1 1-7 0 3.5 3 0 1 1 7 0Zm12-3a3.5 3 0 1 1-7 0 3.5 3 0 1 1 7 0Z",
 receipt:"M5 21V3l3 2 4-2 4 2 3-2v18l-3-2-4 2-4-2-3 2ZM9 10h6m-6 4h4",
 wallet:"M4 8q-2-3 2-4h12v4M4 8h17v12H5q-2 0-2-2V7m18 5h-5v4h5",
 council:"M2 9 12 3l10 6H2Zm3 3v5m7-5v5m7-5v5M2 21h20",
 job:"M3 7h18v13H3zM9 7V4h6v3M3 12h18m-9 0v3",
 shop:"M3 10l2-6h14l2 6a3 3 0 0 1-6 0 3 3 0 0 1-6 0 3 3 0 0 1-6 0Zm2 3v7h14v-7m-9 7v-4h4v4",
 shield:"M12 2 4 5v6q0 7 8 11 8-4 8-11V5zM9 11l2 2 4-4",
 book:"M12 6Q8 3 2 5v14q6-2 10 1 4-3 10-1V5q-6-2-10 1v14",

 down:"M6 9l6 6 6-6",layers:"m12 3 10 5-10 5L2 8l10-5ZM2 12l10 5 10-5M2 16l10 5 10-5",
 areas:"M3 5l6-2 6 2 6-2v16l-6 2-6-2-6 2ZM9 3v16M15 5v16",
 photo:"M5 3h14q2 0 2 2v14q0 2-2 2H5q-2 0-2-2V5q0-2 2-2ZM3 16l6-6 5 5 2-2 5 5M16 8a1 1 0 1 1-2 0 1 1 0 1 1 2 0",
 info:"M22 12a10 10 0 1 1-20 0 10 10 0 1 1 20 0M12 11v6M12 7v.5",
 users:"M16 21v-2a4 4 0 0 0-4-4H6a4 4 0 0 0-4 4v2M13 7a4 4 0 1 1-8 0 4 4 0 1 1 8 0M22 21v-2a4 4 0 0 0-3-3.87M16 3.13a4 4 0 0 1 0 7.75",
 help:"M22 12a10 10 0 1 1-20 0 10 10 0 1 1 20 0M9 9a3 3 0 1 1 4 2.8c-1 .5-1 1.2-1 2.2M12 17h.01",
 bulb:"M9 18h6m-5 3h4M9 15c0-3-4-3-4-8a7 7 0 1 1 14 0c0 5-4 5-4 8Z",
 time:"M21 12a9 9 0 1 1-18 0 9 9 0 1 1 18 0M12 7v5l3 2",
 bookmark:"M6 3h12v18l-6-4-6 4Z",
 arrow:"M20 12H4m7-7-7 7 7 7",back:"M4 12h16m-7-7 7 7-7 7",
 pin:"M20 10c0 5-8 12-8 12S4 15 4 10a8 8 0 1 1 16 0M15 10a3 3 0 1 1-6 0 3 3 0 0 1 6 0",
 doc:"M14 2H5v20h14V7l-5-5v6h5M9 12h6m-6 4h5",close:"m6 6 12 12M18 6 6 18",plus:"M12 4v16M4 12h16",
 open:"M9 3H3v6m12-6h6v6m-6 12h6v-6M3 15v6h6",
 list:"M4 6h1m4 0h11M4 12h1m4 0h11M4 18h1m4 0h11",check:"m4 12 5 5 11-11",talk:"M20 10.5c0 4.6-3.6 8-8 8-1.3 0-2.5-.2-3.5-.7L3 20l1.7-5.3a8 8 0 1 1 15.3-4.2"
};
const ic=k=>'<svg viewBox="0 0 24 24" fill="none" aria-hidden="true" stroke="currentColor" stroke-width="1.8" stroke-linejoin="round" stroke-linecap="round"><path d="'+icons[k]+'"/></svg>';
const mark='<svg viewBox="0 0 40 40" aria-hidden="true"><rect width="40" height="40" fill="var(--brand)" rx="12"/><path d="M8 16 20 9l12 7H8Zm2 12h20M8 31h24M12 19v6m5.3-6v6m5.4-6v6m5.3-6v6" fill="none" stroke="var(--on)" stroke-width="2.1" stroke-linecap="round" stroke-linejoin="round"/></svg>';
const button=(a,html,cls="",attrs="")=>'<button type="button" class="'+cls+'" data-do="'+a+'" '+attrs+'>'+html+'</button>';
export {ic, mark, button};

import {broadQuestions,questionCards} from "./broad.js";
import {readerMaps,readerSearch,questionTopics,subscriptions,decisionIndex,decisionZones,projectUpdates}
  from "/progress-timeline/question-header.js";
import {timelineSearchRows} from "/progress-timeline/menu-search.js?v=5";
import {withDateContext,indexDecisionHistory} from "/progress-timeline/decision-history.js";
import {indexChanges} from "/progress-timeline/decision-changes.js";

export const esc=value=>String(value??"").replace(/[&<>"']/g,c=>({
  "&":"&amp;", "<":"&lt;", ">":"&gt;", '"':"&quot;", "'":"&#39;"
})[c]);
export const keyOf=row=>row.kind+":"+row.id;
const index=items=>new Map(items.map(item=>[item.id,item]));
export const one=items=>items?.length===1 ? items[0] : "";
export const $=selector=>document.querySelector(selector);
export const reader="http://127.0.0.1:31982/progress-timeline/";

export async function json(url) {
  const response=await fetch(url,{signal:AbortSignal.timeout(15000)});
  if(!response.ok) throw Error("Reader unavailable");
  return response.json();
}

export async function load() {
  const [reviewed,collection]=await Promise.all([
    json("/progress-timeline/reviewed.json"),
    json("/api/presentation?research=1&progress_preview=1")
  ]);
  const data=withDateContext(reviewed);
  const municipality=data.cities[0];
  const city=municipality.id;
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
  const published=[...insights,...questions,...timeline];
  const items=new Map(published.map(r=>[keyOf(r),r]));
  const answers=index(data.questions.filter(q=>q.city===city));
  const council=index([...issues.values()].flatMap(i=>i.council_questions||[]));
  const versions=new Map();
  const cards=await questionCards(answers);
  function displayTitle(row,card) {
    if(!card||row.title===card.title)return;
    row.aliases=[...(row.aliases||[]),row.title];
    row.terms=[row.terms,row.title].join(" ");
    row.title=card.title;
  }
  for(const row of questions)if(row.kind==="question")displayTitle(row,cards.get(row.id));
  let match=readerSearch(published);
  function search(query) {
    const result=match(query);
    // Give one relevant broader question a place before individual decisions.
    // Keep exact matches and explicit requests for decisions in their original order.
    if(!result.decisionOnly&&!result.hits[0]?.exact) {
      const n=result.hits.findIndex(h=>h.row.kind==="insight"&&!h.similar);
      if(n>0)result.hits.unshift(...result.hits.splice(n,1));
    }
    return result;
  }
  const available=new Set([...insights.flatMap(q=>q.entry.browse||[]),...questions.flatMap(q=>topics.subjects(q)),...timeline.flatMap(r=>topics.byRecord.get(r.id)||[])]);
  const categories=new Map([...topics.labels].filter(([id])=>available.has(id)));
  const catalog={
    city, name:municipality.label, data, issues, records, event, answers, council, decisions,
    topics, categories, changes, timeline, questions, insights, insightsFailed, items, search,
    history:indexDecisionHistory(data), subscriptions:subscriptions(city),
    reloadFollows(){this.subscriptions=subscriptions(city);},
    zones:new Map(), maps:new Map(), geo:null, answerMaps:new Map(),
    setGeography(g) {
      if (g.city!==city) throw Error("Wrong city");
      this.geo=g;
      this.zones=decisionZones(g);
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
      const issue=issues.get(record?.issue||answer?.issue||request?.issue);
      const ids=record?[id]:(row.records||[]).filter(k=>records.has(k));
      const insight=row.kind==="insight"?row.entry:null;
      const categories=insight?insight.browse||[]:record?topics.byRecord.get(id)||[]:topics.subjects(row);
      return {row,record,answer,request,mapped,issue,ids,insight,card:cards.get(answer?.id),
        topic:insight?categories[0]:one(categories),subject:topics.labels.get(categories[0]),
        step:record?changes.get(id):null, decision:record?decisions.get(id):null,
        entry:record?event(id):null, title:record?issue.title:row.title};
    },
    related(info) {
      if(!info.row) return [];
      const broader=insights.filter(q=>q!==info.row && (q.entry.trends?.includes(info.insight?.id) ||
        info.insight?.trends?.includes(q.id)||q.entry.questions.includes(info.row.id)||
        (!info.insight&&info.ids.some(id=>q.records.includes(id)))));
      if(info.insight)return [...broader,...info.insight.questions.map(id=>items.get("question:"+id)).filter(Boolean)];
      const candidates=questions.filter(q=>q!==info.row && !q.detail.awaiting_source_review &&
        ((info.issue && answers.get(q.id)?.issue===info.issue.id) || info.ids.some(id=>q.records?.includes(id))));
      const [kind,id]=info.row.detail?.related_question||[];
      const linked=items.get(kind+":"+id);
      if(linked&&!candidates.includes(linked))candidates.unshift(linked);
      return [...broader,...topics.distinct(candidates).sort((a,b)=>Number(b.audience==="resident")-Number(a.audience==="resident"))];
    },
    extended(row) {
      const url=new URL(reader);
      url.searchParams.set("municipality",city);
      if(row?.kind==="insight") {
        url.searchParams.set("section","insights-"+row.id);
        return url.href;
      }
      url.searchParams.set("view","records");
      const id=row?.kind==="record"?row.id:row?.kind==="map-question"?one(row.records):
        row?.records?.find(k=>records.has(k));
      if (id) {
        url.searchParams.set("record",id);
        url.searchParams.set("scope","record:"+id);
        url.searchParams.set("event","record-"+id);
      }
      if (row && row.kind!=="record") url.hash=new URLSearchParams({[row.kind]:row.id});
      return url.href;
    }
  };
  return catalog;
}
