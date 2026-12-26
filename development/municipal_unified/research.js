import {button,esc,ic,keyOf,displayValue} from "./catalog.js";
import {cite,documentId,resultSource} from "./sources.js";
import {activeStage} from "./context.js";
import {studies} from "./studies.js";

const distinct=values=>[...new Set(values.filter(Boolean))];

export function research(c,refs,sourceList){
  const published=new Set(Object.values(c.data.source_copies));
  // Reuse only published comparisons explicitly anchored to an event, including
  // the event's own source. A shared meeting, project or phrase isn't evidence.
  const comparisons=new Map();
  for(const q of c.answers.values()){
    const row=c.items.get("question:"+q.id);
    if(!row||row.detail?.awaiting_source_review)continue;
    for(const p of q.parts){
      if(!p.text||!p.basis||p.kind!=="source_update"||!p.refs?.length)continue;
      const links=refs.part(p);
      if(distinct(links.map(s=>s.doc||s.url)).length<2)continue;
      for(const id of p.refs){
        const e=c.data.events[id],doc=c.data.source_copies[e?.source?.sha];
        if(!e||e.issue!==q.issue||!doc||!links.some(s=>s.doc===doc))continue;
        if(!comparisons.has(id))comparisons.set(id,[]);
        comparisons.get(id).push({question:q,part:p,links});
      }
    }
  }

  function availableStudies(info){
    const key=info.answer?"question:"+info.answer.id:keyOf(info.row);
    return (studies[key]||[]).filter(s=>s.facts.every(([, ,doc])=>published.has(doc)));
  }
  function editorial(info){
    return availableStudies(info).map(s=>{
      const docs=s.facts.map(([title,,doc,page])=>({title,doc,page,record:""}));
      const facts=s.facts.map(([label,text],index)=>`<div class="u-observation">
        <strong>${displayValue(label)}</strong><p>${displayValue(text)}</p>
        ${cite(docs[index],"u-cite",docs[index].page?"למסמך":"לעותק שנבדק")}</div>`).join("");
      return {study:s,label:s.label,title:s.title,docs,body:`<p class="u-conclusion">${displayValue(s.finding)}</p><div class="u-facts">${facts}</div>
        <aside class="u-missing"><strong>${ic("help")}מה חסר להכרעה?</strong><p>${displayValue(s.missing)}</p></aside>`};
    });
  }

  function corroboration(info,focus){
    if(!focus||info.step?.step.warning)return [];
    const checks=[],seen=new Set([focus.body,info.answer?.answer,...(info.answer?.parts||[]).map(p=>p.text)]);
    for(const {question,part,links} of comparisons.get(focus.id)||[]){
      if(question===info.answer||seen.has(part.text))continue;
      seen.add(part.text);
      checks.push({title:part.basis,docs:links,body:`<p class="u-origin">${esc(question.title)}</p>
        <p class="u-conclusion">${displayValue(part.text)}</p>${sourceList(links)}`});
      if(checks.length===2)break;
    }
    return checks;
  }

  // Keep quoted material separate from the narrative. Some quotes are assigned
  // to a decision across multiple pages, so link the whole cited set together.
  function extracts(ids){
    const checks=[];
    for(const id of ids){
      const e=c.event(id),decision=c.decisions.get(id);
      if(!decision||!e||c.changes.get(id)?.step.warning)continue;
      const links=decision.links.filter(l=>l.href&&l.href===c.data.source_copies[e.source?.sha]);
      const quotes=distinct(links.map(l=>l.quote?.trim()));
      if(!quotes.length)continue;
      const pages=distinct([...(e.pages||[]),...links.filter(l=>l.quote).map(l=>l.p.page)]);
      const docs=(pages.length?pages:[0]).map(page=>({doc:links[0].href,title:e.source_title,record:id,page}));
      if(!documentId(docs[0].doc))continue;
      const label=[e.undatedLabel||e.display_date,e.heading].filter(Boolean).join(" · ");
      checks.push({title:label,docs,body:`<p class="u-origin">${esc([e.issuer,decision.status].filter(Boolean).join(" · "))}</p>
        ${quotes.map(q=>`<blockquote>${displayValue(q)}</blockquote>`).join("")}${sourceList(docs)}`});
    }
    return checks;
  }

  // When two claims use the same saved copy, make the shared basis visible.
  // Other editions or similar-looking titles must never be merged.
  function overlap(info){
    const {row,answer}=info;
    const sections=answer?answer.parts.map(p=>[p.basis||p.title,refs.part(p)]):
      info.insight?row.blocks.map(b=>[b.title,b.links.map(resultSource).filter(Boolean)]):
      row.fund?row.fund.steps.map(([name,,links])=>[name,links.flatMap(([title,sha,page])=>refs.fromSource({title,sha,page}))]):[];
    const copies=new Map();
    for(const [label,docs] of sections){
      for(const doc of docs){
        if(!label||!documentId(doc.doc))continue;
        if(!copies.has(doc.doc))copies.set(doc.doc,{doc,labels:new Set()});
        copies.get(doc.doc).labels.add(label);
      }
    }
    const shared=[...copies.values()].filter(x=>x.labels.size>1);
    if(!shared.length)return "";
    const rows=shared.map(({doc,labels})=>`<div class="u-observation">
      <strong>${esc(doc.title)}</strong><p>${esc([...labels].join(" · "))}</p>
      ${cite(doc,"u-cite","לעיון")}</div>`).join("");
    return `<details class="u-test u-overlap"><summary>אילו סעיפים נשענים על אותו מסמך?${ic("down")}</summary>
      <div class="u-proof"><p>כמה הפניות לאותו מסמך אינן אישור ממקורות שונים. כאן אפשר לראות אילו סעיפים מפנים לאותו עותק.</p>${rows}</div>
      </details>`;
  }

  function pairedDecisions(focus){
    if(!focus?.record)return [];
    const link=c.data.links.find(l=>l.src===focus.id&&l.reason&&l.relation==="history"&&
      c.data.events[l.dst]?.issue===focus.issue&&c.data.events[l.dst].record);
    if(!link)return [];
    const pair=extracts([focus.record,c.data.events[link.dst].record]);
    if(pair.length!==2)return [];
    return [{title:"מה ההבדל בין שתי ההחלטות?",docs:pair.flatMap(x=>x.docs),
      body:`<p class="u-conclusion">${displayValue(link.reason)}</p>`+pair.map(item=>
        `<section class="u-comparison"><strong>${displayValue(item.title)}</strong>${item.body}</section>`).join("")}];
  }

  function examine(info,chosen){
    const {row,entry}=info;
    if(info.request||row.detail?.awaiting_source_review)return {html:"",docs:[]};
    const stages=row.kind==="project"?c.stages.get(row.id)||[]:[];
    const focus=entry||stages[activeStage(stages,chosen)];
    let checks=editorial(info);
    if(row.kind==="project"&&info.issue?.source_timeline){
      for(const item of info.issue.source_checks||[]){
        const docs=refs.part(item);
        if(!docs.length||docs.length!==item.sources.reduce((n,s)=>n+s.pages.length,0))continue;
        checks.push({title:item.title,docs,body:`<p class="u-conclusion">${displayValue(item.text)}</p>${sourceList(docs)}`});
      }
    }
    if(!checks.length)checks=corroboration(info,focus);
    if(!checks.length&&entry)checks=pairedDecisions(entry);
    const groups=[];
    if(checks.length)groups.push(["בדיקה מול המקורות",checks]);
    if(!entry){
      const ids=stages.length?(focus?.record?[focus.record]:[]):info.ids;
      const quoted=extracts(ids);
      if(quoted.length)groups.push(["מה נכתב בהחלטות?",quoted]);
    }
    const html=groups.map(([heading,items],index)=>{
      const label=`<h3>${ic(index||!checks.length?"doc":"search")}${heading}</h3>`;
      if(items[0].label){
        const picker=items.length>1?`<div class="u-switch" role="group" aria-label="בחירת שאלה לבדיקה">
          ${items.map((item,i)=>button("study",esc(item.label),"",`data-index="${i}" aria-pressed="${!i}" aria-controls="study-${i}" aria-label="${esc(item.label+" · "+item.title)}" title="${esc(item.title)}"`)).join("")}</div>`:"";
        return `<section class="u-investigation u-studies">${label}${picker}
          ${items.map((item,i)=>`<section class="u-study" id="study-${i}" aria-labelledby="study-title-${i}" ${i?"hidden":""}><h4 id="study-title-${i}">${displayValue(item.title)}</h4>
          <div class="u-proof">${item.body}</div></section>`).join("")}</section>`;
      }
      return `<section class="u-investigation">${label}
        ${items.map((item,i)=>`<details class="u-test" ${!index&&!i&&!info.answer?"open":""}>
          <summary><span>${displayValue(item.title)}</span>${ic("down")}</summary>
          <div class="u-proof">${item.body}</div></details>`).join("")}</section>`;
    }).join("");
    return {html,checks,overlap:overlap(info),hasChecks:!!checks.length,docs:groups.flatMap(([,items])=>items.flatMap(item=>item.docs))};
  }
  return {examine,primaryStudy:info=>availableStudies(info)[0]};
}
