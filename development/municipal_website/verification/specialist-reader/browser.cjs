// Run against an isolated weekly preview. Only the authorized frozen questions enter search.
const {chromium,devices}=require('playwright'),assert=require('node:assert/strict'),fs=require('fs'),path=require('path'),crypto=require('crypto');
const here=__dirname,root=path.join(here,'..'),lab=process.env.LAB,site=path.join(lab,'candidate/current');
const json=f=>JSON.parse(fs.readFileSync(f)),manifest=json(path.join(site,'release.json')),port=32163;
const url='http://127.0.0.1:'+port+'/progress-timeline/',origin=new URL(url).origin;
const walk=json(path.join(root,'weekly/questions.json')),fresh=json(path.join(root,'specialists/questions.json'));
const {askWithRetry}=require(path.join(root,'weekly/retry.cjs'));
const catalog=json(path.join(site,'site/resident/publishers.json'));
for(const p of json(path.join(site,'site/resident/official-web.json')).pages)catalog[p.doc]={sha256:p.sha,original:p.original_sha};
const file=path.join(here,'browser.jsonl');
const mobile=['F04','F08','F09','F10','F11','F12'],screens=new Set([...mobile,'F01','F02','F03','N2','U1','U6','R12','N5','C1']);
const navCheck=new Set(['F09','U6']);
const cases={...fresh,...walk},order=['N2','F01','F02','F03','U1','R12',...mobile,...Object.keys(cases).filter(i=>!['N2','F01','F02','F03','U1','R12',...mobile].includes(i))];
assert.equal(new Set(order).size,30);assert.equal(order.length,30);
const saved=()=>fs.existsSync(file)?fs.readFileSync(file,'utf8').trim().split('\n').map(JSON.parse):[];
const sleep=ms=>new Promise(r=>setTimeout(r,ms));
const picture=(p,id,tag)=>p.screenshot({path:path.join(here,id+'-'+tag+'.png')});
const size=loc=>loc.evaluate(e=>[e.clientWidth,e.scrollWidth,e.clientHeight,e.scrollHeight]);
(async()=>{
 const b=await chromium.launch({channel:'chromium'});
 let p,ctx,lastGroup=-1;
 try{
 for(const [index,id] of order.entries()){
  const prev=saved();
  assert(prev.every(r=>r.snapshot===manifest.snapshot&&r.release===manifest.release&&r.q===cases[r.id]));
  if(prev.some(r=>r.id===id))continue;
  const isPhone=mobile.includes(id),group=index<12?Math.floor(index/6):2+Math.floor((index-12)/9);
  if(group!==lastGroup){
   await ctx?.close();ctx=await b.newContext({...(isPhone?devices['iPhone 13']:{viewport:{width:1370,height:930}}),locale:'he-IL',deviceScaleFactor:1,timezoneId:'Asia/Jerusalem'});
   ctx.setDefaultTimeout(13000);p=await ctx.newPage();lastGroup=group;
  }
  const q=cases[id],pause=prev.length>=6?Math.max(0,62000+prev.at(-6).saved-Date.now()):0;
  if(pause>0){console.log('Pacing',pause);await sleep(pause)}
  const f=p.frameLocator('main > iframe'),drop=f.locator('#municipal-search-dropdown'),input=f.locator('#ask-question');
  const tap=async x=>isPhone?x.tap():x.click();
  let waits=pause;
  console.log(id,q);
  const {res,start}=await askWithRetry(async()=>{
   const landing=await p.goto(url,{waitUntil:'domcontentloaded'});
   assert.equal(landing.headers()['x-municipal-edition'],manifest.snapshot);
   await p.locator('.rh-row').first().waitFor();
   const field=p.locator('#rh-query');await tap(field);await field.fill(q);
   const pending=p.waitForResponse(r=>r.request().method()==='POST'&&r.url()===origin+'/context-api/ask',{timeout:33000}).catch(()=>null);
   const go=field.locator('xpath=ancestor::form').locator('button[type=submit]');
   const start=performance.now();
   if(isPhone&&await go.isVisible())await go.tap();else await field.press('Enter');
   // The welcome page may show a local preview until document search is requested.
   const choice=p.locator('.rh-more:visible').first();
   await Promise.race([input.waitFor({timeout:3500}),choice.waitFor({timeout:3500})]).catch(()=>{});
   if(await choice.isVisible()&&!await input.isVisible())await tap(choice);
   const res=await pending;assert(res,'missing search request');assert.equal(res.request().postDataJSON().query,q);
   return {res,start};
  },async ms=>{waits+=ms;await sleep(ms)});
  assert.equal(res.status(),200);const data=await res.json();await res.finished();
  const request=res.request(),timing=request.timing();
  await drop.locator('xpath=self::*[@data-search-state="'+data.status+'"]').waitFor({timeout:7000});
  const visibleMs=performance.now()-start;
  const extra=drop.locator('.searchExcerpts:not([open]) > summary');
  if(await extra.isVisible())await tap(extra);
  const answers=await drop.locator('.municipalSearchAnswer p:visible').allInnerTexts();
  const row={id,q,mobile:isPhone,snapshot:manifest.snapshot,release:manifest.release,query:request.postDataJSON().query,
    record:request.postDataJSON().record,status:data.status,answers,statements:data.statements||[],http:res.status(),apiMs:timing.responseEnd,visibleMs:Math.round(visibleMs),pacingMs:waits,
    notice:answers.length?'':(await drop.innerText()).split('\n')[0],citations:[],width:await size(f.locator('html')),panel:await size(drop)};
  const nav=drop.locator('.nSearchResult[data-kind=decision]');
  row.nav=await nav.evaluateAll(links=>links.map(a=>[a.innerText,a.href]));
  if(screens.has(id)){await p.waitForTimeout(240);await picture(p,id,'answer')}
  const anchors=[];
  for(const citation of await drop.locator('.searchCitation').all()){
   const summary=citation.locator('summary');await tap(summary);
   const a=citation.locator('a').first(),href=await a.evaluate(a=>a.href),u=new URL(href);
   assert.equal(u.origin,origin);assert(u.pathname.startsWith('/context-api/corpus-source/'));
   const doc=u.pathname.split('/').pop(),page=Number(u.hash.split('=')[1]);
   const response=await ctx.request.get(href);assert.equal(response.status(),200);
   const hash=crypto.createHash('sha256').update(await response.body()).digest('hex');
   const references=row.statements.filter(st=>{const v=data.results[st.reference-1];return v.ident===doc&&v.page===page}).map(st=>st.reference);
   row.citations.push({title:await summary.innerText(),href,doc,page,hash,registered:catalog[doc].sha256===hash,
    original:catalog[doc].original,reference:references,edition:response.headers()['x-municipal-edition'],mime:response.headers()['content-type'],http:response.status()});
   await response.dispose();anchors.push(a);
  }
  for(const [j,c] of row.citations.entries()){
   const a=anchors[j];let tab;
   if(j===anchors.length-1&&!navCheck.has(id)&&await a.getAttribute('target')==='_blank'){
    await a.scrollIntoViewIfNeeded();
    if(['N2','F04','U1','F08'].includes(id))await picture(p,id,'link');
    [tab]=await Promise.all([ctx.waitForEvent('page'),tap(a)]);c.open='clicked';
   }else{tab=await ctx.newPage();await tab.goto(c.href,{waitUntil:'commit'});c.open='opened displayed URL in new tab'}
   await tab.waitForLoadState('domcontentloaded');await tab.waitForTimeout(260);
   c.opened=tab.url();c.targetMatches=c.opened===c.href;
   if(['F04','N2','F08','U1','F09','U6'].includes(id)){
    await tab.waitForTimeout(1500);await picture(tab,id,'source'+(j+1));
   }
   await tab.close();await p.bringToFront();
  }
  if(navCheck.has(id)&&row.nav.length&&await nav.first().isVisible()){
   await tap(nav.first());await p.waitForTimeout(850);
   row.decision={expected:new URL(row.nav[0][1]).searchParams.get('record'),opened:new URL(p.url()).searchParams.get('record')};
   await picture(p,id,'decision');
  }
  if(screens.has(id)){
   row.back={visible:await input.isVisible(),panel:await drop.isVisible()};
   if(row.back.visible){row.back.value=await input.inputValue();await tap(input);row.back.focus=await input.evaluate(el=>el.ownerDocument.activeElement===el)}
  }
  row.saved=Date.now();fs.appendFileSync(file,JSON.stringify(row)+'\n');
  console.log(id,row.status,row.answers,row.notice,row.citations.map(c=>[c.title,c.registered,c.targetMatches]),Math.round(row.apiMs),row.visibleMs);
 }
 }catch(e){if(p)await p.screenshot({path:path.join(lab,'diagnostic.png')}).catch(()=>{});throw e}finally{await b.close()}
})().catch(e=>{console.error(e.stack.slice(0,980));process.exitCode=1});
