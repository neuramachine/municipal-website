// Use the actual Reader, including its explicit document-search action after local previews.
const {chromium}=require('playwright');
const fs=require('node:fs'), path=require('node:path'), assert=require('node:assert/strict');
const crypto=require('node:crypto');
const {askWithRetry}=require('./retry.cjs');
const [folder,port,output]=process.argv.slice(2);
assert([32143,32153].includes(Number(port)));
const url='http://127.0.0.1:'+port+'/progress-timeline/';
const questions=require('./questions.json');
const manifest=JSON.parse(fs.readFileSync(path.join(folder,'release.json')));
const read=name=>fs.readFileSync(path.join(folder,'site/resident',name));
const catalog=JSON.parse(read('publishers.json'));
if(manifest.files['resident/official-web.json']){
 for(const p of JSON.parse(read('official-web.json')).pages)
  catalog[p.doc]={sha256:p.sha,urls:[p.final_url],refreshed:true,original:p.original_sha};
}
const done=()=>fs.existsSync(output)?fs.readFileSync(output,'utf8').trim().split('\n').map(x=>JSON.parse(x)):[];
const sleep=ms=>new Promise(resolve=>setTimeout(resolve,ms));
async function run(browser) {
 let ctx,page,input,drop;
 for(const [idx,[id,q]] of Object.entries(questions).entries()){
  assert(done().every(r=>r.snapshot===manifest.snapshot && questions[r.id]===r.q));
  if(done().some(r=>r.id===id))continue;
  // Standard guest sessions, below the trial and rolling request limits.
  const prev=done().slice(-6);
  if(prev.length===6)await sleep(Math.max(0,62000+prev[0].timestamp-Date.now()));
  const first=!page || idx===9;
  if(first){
   await ctx?.close();
   ctx=await browser.newContext({locale:'he-IL'});
   page=await ctx.newPage();page.setDefaultTimeout(13000);
   const frame=page.frameLocator('main > iframe');
   input=frame.locator('#ask-question');drop=frame.locator('#municipal-search-dropdown');
  }
  console.log(id,q);
  const {res,state}=await askWithRetry(async()=>{
   // Reload the form in the same guest session. Only a completed check is saved.
   const visit=await page.goto(url,{waitUntil:'domcontentloaded'});
   assert.equal(visit.headers()['x-municipal-edition'],manifest.snapshot);
   await page.locator('.rh-row').first().waitFor();
   const response=page.waitForResponse(r=>r.request().method()==='POST'&&r.url().endsWith('/context-api/ask'),{timeout:30000}).catch(()=>null);
   await page.locator('#rh-query').fill(q);await page.locator('#rh-query').press('Enter');
   await page.waitForTimeout(450);
   if(await page.locator('.rh-more:visible').count() && !await input.isVisible())await page.locator('.rh-more:visible').first().click();
   await input.waitFor();const state=await drop.getAttribute('data-search-state');
   const res=await response;
   assert(res,'missing ask, state '+state);
   assert.equal(res.request().postDataJSON().query,q);
   console.log('HTTP',res.status());
   return {res,state};
  });
  assert.equal(res.status(),200,'Reader rejected '+id+' with HTTP '+res.status());
  const data=await res.json(),request=res.request(), post=request.postDataJSON();
  await res.finished();const ms=Math.round(request.timing().responseEnd);
  await drop.locator('xpath=self::*[@data-search-state="'+data.status+'"]').waitFor({timeout:4000});
  const extra=drop.locator('.searchExcerpts:not([open]) > summary');
  if(await extra.isVisible())await extra.click();
  const answers=await drop.locator('.municipalSearchAnswer p:visible').allInnerTexts();
  const sources=[];
  for(const citation of await drop.locator('.searchCitation').all()){
   const title=await citation.locator('summary').innerText();
   await citation.locator('summary').click();
   const href=await citation.locator('a').first().evaluate(a=>a.href);
   const link=new URL(href),doc=link.pathname.split('/').pop();
   assert.equal(link.origin,new URL(url).origin);
   const r=await ctx.request.get(href),hash=crypto.createHash('sha256').update(await r.body()).digest('hex');
   assert.equal(r.status(),200);assert.equal(hash,catalog[doc].sha256);
   const pageNumber=Number(link.hash.split('=')[1]);
   assert(data.statements.some(c=>{const v=data.results[c.reference-1];return v.ident===doc && v.page===pageNumber}));
   if(catalog[doc].refreshed)assert(r.headers()['content-type'].startsWith('text/plain'));
   sources.push({doc,original:catalog[doc].original,page:pageNumber,title,href,hash,publisher:catalog[doc].urls[0],refreshed:!!catalog[doc].refreshed});
  }
  const nav=await drop.locator('.nSearchResult[data-kind=decision]').evaluateAll(links=>links.map(a=>[a.innerText,a.href]));
  const row={id,q,snapshot:manifest.snapshot,record:post.record,state,status:data.status,answers,sources,nav,
   statements:data.statements,ms:ms>0?ms:Math.round(Date.now()-request.timing().startTime),timestamp:Date.now()};
  console.log(row.status,row.ms,answers,sources.map(s=>[s.title,s.page]),nav.length);
  fs.appendFileSync(output,JSON.stringify(row)+'\n');
 }
 await ctx?.close();
}
(async()=>{const b=await chromium.launch({channel:'chromium'});try{await run(b)}finally{await b.close()}})().catch(e=>{console.error(e);process.exitCode=1});
