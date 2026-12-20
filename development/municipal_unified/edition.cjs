// Read the published edition through the same catalogue and named geography
// as the resident UI. Only the local publication command can import it.
const {chromium}=require("playwright");

async function capture(){
  const {load}=await import("/catalog.js");
  const {geography}=await import("/map.js");
  const c=await load();
  if(c.insightsFailed)throw Error("Missing reviews");
  await geography(c);
  const subjects={},facts={},owners=new Map();
  const unique=a=>[...new Set(a.filter(Boolean))].sort();
  const doc=s=>c.data.source_copies[s?.sha||s?.sha256]||(/^https:\/\//.test(s?.url||"")?s.url:null);
  const link=l=>l.href?.match(/^\/context-api\/corpus-source\/(doc-[0-9a-f]{20})/)?.[1]||
    (/^https:\/\//.test(l.href||"")?l.href:null);
  for(const [k,r] of c.items)subjects[k]=c.describe(r).entry?.heading||r.title;
  for(const [id,label] of c.categories)subjects["topic:"+id]=label;
  for(const [id,zone] of c.zones)subjects["area:"+id]=zone.label;
  for(const [id,record] of c.records){
    // Only authored history and directly cited context documents count.
    const entry=c.event(id),ctx=c.decisionContext[id];
    if(!entry||ctx?.municipality_id!==c.city)continue;
    for(const ref of ctx.context_documents||[]){
      const files=unique((ref.references||[]).map(link));
      if(!files.length)continue;
      for(const e of c.stages.get(record.issue)||[]){
        if(e.record||e.heading!==ref.title_he||e.body!==ref.limit_he||!files.includes(doc(e.source)))continue;
        if(!owners.has(e.id))owners.set(e.id,[]);
        owners.get(e.id).push(id);
      }
    }
  }
  const events=Object.values(c.data.events);
  for(const e of events){
    const file=doc(e.source);
    if(!file||!e.body||!e.heading||!c.issues.has(e.issue))continue;
    const project="project:"+e.issue;
    const record=e.record&&"record:"+e.record;
    const owner=owners.get(e.id);
    const target=subjects[record]?record:owner?.length===1?"record:"+owner[0]:project;
    if(!subjects[target])continue;
    const match=[project,record,...(owners.get(e.id)||[]).map(id=>"record:"+id)];
    if(record){
      for(const l of c.data.links){
        if(!["history","dependency"].includes(l.relation)||![l.src,l.dst].includes(e.id))continue;
        const prior=c.data.events[l.src===e.id?l.dst:l.src];
        if(prior?.record&&e.observed&&prior.observed&&e.observed>prior.observed)
          match.push("record:"+prior.record);
      }
      for(const k of c.topics.byRecord.get(e.record)||[])match.push("topic:"+k);
      for(const [id,z] of c.zones)if(z.records.has(e.record))match.push("area:"+id);
      for(const r of [...c.finance,...c.officials])if(r.records.includes(e.record))match.push(r.kind+":"+r.id);
    }
    facts[e.id]={target,title:e.heading,subject:subjects[project],text:e.body,proof:[file],
      match:unique(match.filter(k=>subjects[k]))};
  }
  for(const [key,row] of c.items){
    const {answer,insight,mapped}=c.describe(row);
    if(row.detail?.awaiting_source_review)continue;
    const text=insight?.answer||answer?.answer||mapped?.answer||row.detail?.answer;
    if(typeof text!=="string"||!text.trim())continue;
    const refs=unique([...(answer?.citations||[]),...(answer?.parts||[]).flatMap(p=>p.refs||[]),
      ...(insight?.records||[]).map(id=>c.event(id)?.id)]);
    const proof=unique([...refs.map(id=>doc(c.data.events[id]?.source)),
      ...(answer?.parts||[]).flatMap(p=>(p.sources||[]).map(doc)),
      ...(row.detail?.sources||[]).map(doc),...(row.blocks||[]).flatMap(b=>b.links.map(link)),
      ...(mapped?.sources||[]).map(id=>doc(c.geo.sources[id]))]);
    if(proof.length)facts[key]={title:subjects[key],text,proof,refs,match:[key],target:key,
      summary:row.card?.what||"",meaning:row.card?.impact||""};
  }
  return {city:c.city,name:c.name,subjects,facts};
}

(async()=>{
  const browser=await chromium.launch();
  try{
    const p=await browser.newPage();
    const origin="http://127.0.0.1:"+Number(process.argv[2]);
    await p.route("**/*",r=>new URL(r.request().url()).origin===origin?r.continue():r.abort());
    // Load modules without starting the resident shell or touching any profile.
    await p.goto(origin+"/catalog.js");
    const edition=await p.evaluate(capture);
    process.stdout.write(JSON.stringify(edition));
  }finally{await browser.close()}
})().catch(e=>{console.error(e);process.exitCode=1});
