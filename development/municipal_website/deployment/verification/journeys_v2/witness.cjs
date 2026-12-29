const fs=require('fs'),assert=require('node:assert/strict'),engines=require('playwright');
const {profiles,setup,log,timeline,record,question,out,base,load}=require(process.env.U+'/common.cjs');
const prior=fs.readFileSync(process.env.Q+'/navigation/routes.jsonl','utf8').trim().split('\n').map(JSON.parse);
const checks=prior.filter(r=>r.id.startsWith('U7.') && ['FAIL','INCOMPLETE'].includes(r.status));
const menu=new Map(timeline.menu_questions.map(q=>[q.kind+'~'+q.id,q]));
for(const q of timeline.questions)if(!menu.has('question~'+q.id))menu.set('question~'+q.id,{...q,kind:'question'});
const links=load('presentation').resident_decision_context;
const all=timeline.menu_questions.filter(q=>q.audience==='decision'&&q.records.length);
const [first,second]=[...new Set(all.map(q=>q.records[0]).filter(id=>links[id]?.links.length>=3))];
async function check(browser,profile){
 const {page,ctx,frame,go:navigate,collect}=await setup(browser,profile);
 async function go(url){
   // Browser returns no Response for hash navigation. Start each bookmark
   // in a fresh document so the QA response and edition checks still apply.
   if(page.url().split('#')[0]===url.split('#')[0])await page.goto('about:blank');
   await navigate(url);
 }
 const owners=new Map(),failures=[],asks=[],docLoads=[];
 const mapDocuments=new Set();
 let phase='';
 page.on('request',req=>{
   owners.set(req,phase);
   if(req.url().includes('/context-api/ask'))asks.push(phase);
   if(req.resourceType()!=='document')return;
   const url=new URL(req.url()),index=docLoads.length;
   docLoads.push([phase,url.pathname]);
   // Map recovery can replace its own iframe without reloading the
   // Reader or the decision dashboard. Keep every request in the log.
   if(url.origin!==base||url.pathname!=='/govmap-focus.html')return;
   try {
     const host=req.frame().parentFrame();
     if(host&&host!==page.mainFrame()){
       const parent=new URL(host.url());
       if(parent.origin===base&&parent.pathname==='/municipalities/ask')mapDocuments.add(index);
     }
   }catch { /* An unidentified frame is counted as an application load. */ }
 });
 function assertSameReaderDocuments(before){
   assert.deepEqual(docLoads.slice(before).filter((_,i)=>!mapDocuments.has(before+i)),[],
     'The Reader or decision dashboard reloaded during in-page navigation');
 }
 page.on('requestfailed',req=>{if(req.url().startsWith(base))failures.push([new URL(req.url()).pathname,req.failure()?.errorText,owners.get(req),phase])});
 async function run(id,fn){
  phase=id;
  let row={id,status:'PASS'},start=Date.now();
  try {await fn(row)}catch(e){row.status='FAIL';row.reason=e.message.slice(0,400);row.url=page.url();console.log(profile,id,row.reason)}
  const data=collect();if(data.errors.length||data.network.some(v=>Number(v[1])>=400))row.status='FAIL';
  log('witness',{...row,ms:Date.now()-start,...data})
 }
 const press=loc=>profiles[profile][3]?loc.tap():loc.click();
 async function verify(id,mode,hash=true){
  const selector={'selected-view':'.pt-selected-mode',progress:'.r-progress','related-view':'.r-related'}[mode];
  await frame.locator(selector+'[aria-pressed=true]').waitFor();
  await frame.locator('#narrative-timeline-detail[data-episode-id="'+id+'"]').waitFor({state:'attached'});
  if(mode==='progress')await frame.locator('.pt-progress-panel').waitFor();
  if(mode==='selected-view')await frame.locator('.pt-selected-decision').waitFor();
  if(mode==='related-view')await frame.locator('.nTimelineEvent[data-episode-id="'+id+'"][aria-pressed=true]').waitFor();
  const url=new URL(page.url());
  assert.equal(url.searchParams.get('record'),id);
  if(hash)assert.equal(url.hash,'#'+mode+'='+id);
  assert.equal(await frame.locator('.pt-modes button[aria-pressed=true]').count(),1);
  assert.equal(await frame.locator('.pt-progress-panel').isVisible(),mode==='progress');
  assert.equal(await frame.locator('.pt-selected-decision').isVisible(),mode==='selected-view');
 }
 const back=()=>page.goBack({waitUntil:'commit'}),forward=()=>page.goForward({waitUntil:'commit'});
 for(const r of checks)await run(r.id,async row=>{
   if(r.id.startsWith('U7.record.')){await go(record(r.expected));await verify(r.expected,'selected-view',false)}
   else{
    const key=r.id.slice(8),q=menu.get(key);await go(question(q));
    const d=frame.locator('#pt-dialog[open][data-question-key="'+key+'"]');await d.waitFor({timeout:2100});
    row.title=await d.locator('#pt-dialog-title').innerText();assert.equal(row.title.trim(),q.title.trim());
    row.links=await d.locator('a[data-decision-target]').evaluateAll(ns=>ns.map(n=>[n.dataset.decisionTarget,new URL(n.href).searchParams.get('record')]));
    assert.ok(q.records.every(id=>row.links.some(([a,b])=>a===id&&a===b)));
   }
   row.url=page.url();
 });
 for(const id of ['intake-kz-population-38-recommend','intake-kz-camp-planning'])await run('click.'+id,async row=>{
   const q=all.find(q=>q.records[0]===id);
   await go(question(q));const link=frame.locator('#pt-dialog[open] a.pt-topic[data-decision-target="'+id+'"]').first();await link.waitFor();
   const n=docLoads.length;
   await press(link);await verify(id,'progress');row.destination=page.url();
   await back();await frame.locator('#pt-dialog[open]').waitFor();await forward();await verify(id,'progress');
   assertSameReaderDocuments(n);
 });
 await run('buttons',async row=>{
  await go(record(first)+'#selected-view='+first);await verify(first,'selected-view');
  const n=docLoads.length;
  await press(frame.locator('.r-progress'));await verify(first,'progress');
  await press(frame.locator('.pt-selected-mode'));await verify(first,'selected-view');
  await back();await verify(first,'progress');await forward();await verify(first,'selected-view');
  await page.evaluate(id=>location.hash='progress='+id,second);await verify(second,'progress');
  await back();await verify(first,'selected-view');await forward();await verify(second,'progress');
  assertSameReaderDocuments(n);
  row.url=page.url();
 });
 await run('related',async row=>{
  await go(record(first)+'#selected-view='+first);await verify(first,'selected-view');
  await press(frame.locator('.r-related'));await verify(first,'related-view');
  const link=frame.locator('button.nTimelineEvent[data-related-decision]:not([aria-pressed=true]):visible').first();
  const id=await link.getAttribute('data-episode-id');row.target=id;
  await press(link);await verify(id,'related-view');row.url=page.url();
  await back();await verify(first,'related-view');await forward();await verify(id,'related-view');
  await page.reload({waitUntil:'domcontentloaded'});await verify(id,'related-view');
  await press(frame.locator('.pt-selected-mode'));await verify(id,'selected-view');
 });
 await run('menu',async row=>{
  await go(record(first));await verify(first,'selected-view',false);
  const trigger=frame.locator('.r-questions:visible,.r-mobile-questions:visible').first();await press(trigger);
  const panel=frame.locator('.layoutQuestions[open]');
  await panel.locator('.pt-subject-choice').first().waitFor();
  await press(panel.locator('.r-audience [aria-pressed=false]'));
  await frame.locator('#pt-council-questions[open] .pt-subject-choice').first().waitFor();
  await page.keyboard.press('Escape');await panel.waitFor({state:'hidden'});
  assert.ok(await trigger.evaluate(n=>n===document.activeElement));
 });
 await run('conflicting-bookmark',async row=>{
   await go(record(first)+'#progress='+second);await verify(second,'progress');
   row.destination=page.url();
 });
 await run('rapid',async row=>{
  await go(record(first)+'#progress='+first);await verify(first,'progress');
  await page.evaluate(([a,b])=>{location.hash='progress='+b;location.hash='selected-view='+a;location.hash='progress='+b},[first,second]);await verify(second,'progress');
  await back();await verify(first,'selected-view');await forward();await verify(second,'progress');
 });
 await run('blank',async row=>{
   await page.goto('about:blank');row.cancelled=failures;row.asks=asks;row.docLoads=docLoads;assert.equal(asks.length,0);
 });
 await ctx.close();console.log('complete',profile)
}
(async()=>{for (const profile in profiles){const b=await engines[profiles[profile][0]].launch();try{await check(b,profile)}finally{await b.close()}}})().catch(e=>{console.error(e.message);process.exitCode=1});
