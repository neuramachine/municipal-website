// One timed sample of the existing home, bookmark, suggestions and preview cases per profile.
const {setup,profiles,home,log,record,question,timeline}=require(process.env.K+'/common.cjs');
const ref=require(process.env.X+'/cases-v2.json'),pw=require('playwright'),assert=require('assert/strict');
(async()=>{for(const profile of Object.keys(profiles)){
 const b=await pw[profiles[profile][0]].launch();
 try{
 const {ctx,page,frame,go,collect}=await setup(b,profile);
 let asks=0;
 page.on('request',r=>{if(new URL(r.url()).pathname==='/context-api/ask')asks++});
 async function time(id,action){
  const start=Date.now(),row={id,status:'FAIL'};
  try{row.result=await action();row.status='PASS'}catch(e){row.error=e.message.slice(0,350)}
  log('timing',{...row,...collect(),ms:Date.now()-start});
 }
 const feed=page.locator('.rh-overview .rh-highlight a').first();
 const load=async()=>{await go(home);await feed.waitFor();let s=await feed.innerText();assert(s.trim());return s.slice(0,80)};
 await time('P1',load);await time('P2',load);
 await time('P3',async()=>{await page.locator('#rh-query').fill(ref.service.query);const t=page.locator('.rh-question').filter({hasText:ref.service.title}).first();await t.waitFor();return t.innerText()});
 await page.locator('#rh-query').fill(''); await feed.waitFor();
 const id=new URL(await feed.evaluate(a=>a.href)).searchParams.get('record');assert(id);
 const selected=async()=>{await frame.locator('.pt-selected-decision').waitFor();const shown=await frame.locator('#narrative-timeline-detail').getAttribute('data-episode-id');assert.equal(shown,id);return shown};
 await time('P5',async()=>{await feed.click();return selected()});
 await page.goto('about:blank');
 await time('P6',async()=>{await go(record(id)+'#selected-view='+id);return selected()});
 await time('P4',async()=>{
  const input=frame.locator('#ask-question'),q=ref.claims.find(r=>r.name==='span').query;
  const resp=page.waitForResponse(r=>r.url().endsWith('/search-suggestions')&&r.ok(),{timeout:5500}).catch(()=>null);
  await input.fill(q);
  const first=frame.locator('#municipal-search-dropdown .nSearchResult:visible').first();
  await first.waitFor();assert(await resp);assert.equal(asks,0);
  return first.innerText()
 });
 await ctx.close();
 }finally{await b.close()}
}})().catch(e=>{console.error(e);process.exitCode=1});
