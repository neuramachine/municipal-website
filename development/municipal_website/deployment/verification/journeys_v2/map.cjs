'use strict';
const {monitorMap,verifiedWorkflow,purpose,replacement,catalogueError}=require('../../../../municipal_reader/verification/map-retry.cjs');
const pw=require('playwright'),fs=require('fs'),assert=require('node:assert/strict'),crypto=require('crypto');
const {port,out,identity}=JSON.parse(fs.readFileSync(process.argv[2]));
const base='http://127.0.0.1:'+port;
const hash=value=>crypto.createHash('sha256').update(value).digest('hex');
const expected=JSON.parse(fs.readFileSync(process.env.F2+'/release.json'));
const {observeExperience,deliveredPair}=require('./recovery.cjs');
async function run(profile,mode,previous){
 const catalogues=new Map(),replay=Symbol();
 let phase='records',match;
 const mobile=profile!=='desktop',browser=await pw[profile==='webkit'?'webkit':'chromium'].launch(),page=await browser.newPage({locale:'he-IL',viewport:mobile?{width:390,height:844}:{width:1390,height:930},isMobile:mobile,hasTouch:mobile}),r={profile,mode,events:[],exceptions:[],identity:identity.manifest_sha256,edition:expected.snapshot};
 page.setDefaultTimeout(15000);
 const errors=[],cancellations=[],failedPublic=new Set();
 const controlled=new WeakSet(),pending=[],completed=[],directoryErrors=[];
 let order=0;
 // GovMap replaces its cancelled anonymous directory GET with a tokenized
 // viewer GET. This separate resource never supplies baseLayers evidence.
 function directory(req,auth){
   const u=new URL(req.url()),q=u.searchParams;
   return u.origin==='https://www.govmap.gov.il'&&u.pathname==='/api/layers-catalog/catalog'&&
     req.method()==='GET'&&req.resourceType()==='xhr'&&!req.redirectedFrom()&&!req.postDataBuffer()&&
     !!q.get('lang')&&(!auth||!!q.get('apiToken')&&!!q.get('viewerOnly'))&&
     [...q.keys()].sort().join(',')===(auth?'apiToken,lang,viewerOnly':'lang')?q.get('lang'):null;
 }
 function record(response,code,reason){
   const {hostname,pathname}=new URL(response.url());
   const event=[hostname,hash(pathname),code,reason];
   r.events.push(event);
   return event;
 }
 page.on('response',v=>{
   if(v.status()>=400||new URL(v.url()).pathname.endsWith('govmap.api.js'))record(v,v.status(),purpose(v.request())||'unknown');
 });
 page.on('pageerror',e=>r.exceptions.push(catalogueError(e)?'catalogue HTTP 502':e.name));
 const map=page.locator('.rh-map'),menu=page.locator('#reader-home .nationalLayers'),button=menu.locator('[data-national="362"]');
 const state=()=>map.evaluate(n=>{const w=n.contentWindow,s=w.municipalMapState;return {sdk:!!w.govmap,provider:s.provider,status:s.status,center:s.focus?.center,layers:s.layers,report:s.layer_statuses,tries:s.layer_attempts,simulated:w.misses}});
 const wait=async status=>{await page.waitForFunction(status=>{
   const s=document.querySelector('.rh-map').contentWindow.municipalMapState;
   return s?.status==='rendered'&&s.layer_statuses?.some(x=>x.status===status);
 },status);return state()};
 try{
 const lookup=await monitorMap(page,errors,cancellations);
 page.on('requestfailed',req=>{
   const kind=purpose(req),code=req.failure()?.errorText;
   const event=record(req,code,'unresolved');
   if(controlled.has(req))event[3]='injected';
   else if(kind==='public'){
     failedPublic.add(lookup(req));event[3]='catalogue cancellation';
   }else if(['net::ERR_ABORTED','cancelled'].includes(code)){
     pending.push({event,req,kind,at:++order});
   }
 });
 const verifyMap=observeExperience(page,lookup),requests=new WeakMap();
 page.on('request',req=>{
   const u=new URL(req.url());
   const rec={pathHash:hash(u.origin+u.pathname),doc:lookup.instance(req.frame())};
   if(rec.doc&&directory(req,false))rec.owner=req.frame().parentFrame();
   if(rec.doc&&['public','authenticated'].includes(purpose(req))&&req.resourceType()==='xhr'&&
      !req.redirectedFrom()&&!req.postDataBuffer()){
     Object.assign(rec,{key:hash(req.url()),phase,issued:++order});
     catalogues.set(lookup(req),rec);
   }
   requests.set(req,rec);
 });
 page.on('response',res=>{
   const rec=requests.get(res.request());
   if(rec){
     rec.status=res.status();rec.at=++order;rec.direct=!res.fromServiceWorker();
   }
 });
 page.on('requestfinished',req=>{
   const rec=requests.get(req);
   if(!rec)return;
   rec.complete=Date.now();
   if(rec.direct&&rec.doc&&directory(req,true)){
     rec.finished=++order;
     if(rec.status===200)completed.push({req,rec});
     if(rec.status===502)directoryErrors.push({req,rec});
   }
 });
 // Complete every resident assertion on each attempt, including the outage.
 await verifiedWorkflow(profile+' '+mode+' national layer',async()=>{
 const body=await page.request.get(base+'/map-focus.js');
 r.mapSha=crypto.createHash('sha256').update(await body.body()).digest('hex');
 assert.equal(r.mapSha,expected.files['development/municipal_website/site/map-focus.js']);
 await page.goto(base+'/progress-timeline/?municipality=municipality-katzrin&view=records',{waitUntil:'domcontentloaded'});
 const picker=page.frameLocator('main>iframe').locator('#narrative-story-picker');
 await picker.waitFor({state:'attached',timeout:25000});
 r.role=await picker.getAttribute('role');r.name=await picker.getAttribute('aria-label');
 assert.equal(r.role,'group');assert.equal(r.name,'בחירת סיפור או החלטה');
 // Finish initial geography reads before navigating away from the record.
 await page.waitForLoadState('networkidle');
 r.blocked=[];let outage=false;
 await page.route(url=>url.hostname.endsWith('govmap.gov.il'),route=>{
 const path=new URL(route.request().url()).pathname;
 if(outage && ['xhr','fetch'].includes(route.request().resourceType())){controlled.add(route.request());r.blocked.push(hash(path));return route.abort('connectionfailed')}
 return route.continue()});
 phase='area';
 await page.goto(base+'/progress-timeline/?municipality=municipality-katzrin',{waitUntil:'domcontentloaded'});
 await page.locator('[data-tab=area]').click();
 await page.locator('.rh-caption p').filter({hasText:'בחרו נקודה'}).waitFor({timeout:30000});
 r.ready=await state();
 const dir=page.locator('#reader-home .placeDirectory');
 await dir.locator('summary').click();await dir.locator('input').fill('112/2025');
 await dir.locator('[data-area-id="yovel-rmi-112-lot-378"]').click();
 await page.locator('.rh-selected-area').waitFor();
 await menu.locator('summary').click();await menu.locator('[data-density=all]').click();
 await page.waitForFunction(()=>{const s=document.querySelector('.rh-map').contentWindow.municipalMapState;return s.status==='rendered'&&s.displayMode==='all'});
 r.pin=await state();
 outage=mode==='recovery';
 const doc=await page.evaluateHandle(()=>document);
 // Require the selected layer in the mounted viewer, after the action.
 const start=new Map([...catalogues.values()].map(c=>[c.doc,c.doc.renders.length]));
 r.before=await button.innerText();
 await button.click();
 if(mode==='recovery'){
 r.failed=await wait('unavailable');r.label=await button.innerText();r.summary=await menu.locator('summary').innerText();
 outage=false;
 const msg=menu.getByRole('status').filter({hasText:'המפה חלקית'});
 await msg.waitFor({state:'visible'});r.warning=await msg.innerText();
 assert(r.blocked.length>0);assert.deepEqual(r.pin.center,r.failed.center);
 await page.screenshot({path:out+'/'+profile+'-partial.png'});
 assert(r.summary.includes('מפה חלקית')&&r.warning.includes('מכרז')&&!r.failed.layers.includes('michrazim'));
 const retry=menu.locator('[data-retry-layers]');
 await retry.waitFor({state:'visible'});await retry.focus();await page.keyboard.press('Enter');
 }
 r.end=await wait('enabled');r.selected=await button.getAttribute('aria-pressed');r.focus=await page.evaluate(()=>document.activeElement.tagName);r.navigation=await page.evaluate(()=>performance.getEntriesByType('navigation').length);
 assert.equal(r.selected,'true');assert.deepEqual(r.pin.center,r.end.center);
 await menu.locator('[data-retry-layers]').waitFor({state:'hidden'});
 r.same=await page.evaluate(x=>x===document,doc);assert(r.same);
 r.after=await menu.locator('summary').innerText();
 assert(!r.after.includes('חלקית')&&r.end.layers.includes('michrazim')&&r.end.sdk);
 assert.equal(r.navigation,1);
 assert.equal(r.end.provider,'govmap');
 for(const {event,req,kind,at} of pending){
   const rec=requests.get(req);
   if(['provider account','connectivity probe'].includes(kind)&&rec.status===401)event[3]='diagnostic';
   else if(rec.doc&&!rec.status&&directory(req,false)){
     const replacements=completed.filter(x=>x.rec.doc===rec.doc&&x.rec.at>at&&
       directory(x.req,true)===directory(req,false));
     if(replacements.length===1){
       event[3]='directory replacement';
       event.push(at,replacements[0].rec.at);
     }else if(!replacements.length&&directoryErrors.length===1){
       // The SDK cancelled its public directory request, then got a 502.
       // A new viewer must finish the same lookup in this map and actually
       // render the selected layer. The 502 still needs its own warning.
       const failed=directoryErrors[0],lang=directory(req,false);
       const owner=await (await map.elementHandle()).contentFrame();
       const fresh=completed.filter(x=>x.rec.at>failed.rec.finished&&x.rec.doc!==rec.doc&&
         x.req.frame().parentFrame()===owner&&lookup.instance(x.req.frame())===x.rec.doc&&
         directory(x.req,true)===lang);
       if(failed.rec.doc===rec.doc&&failed.rec.at>at&&directory(failed.req,true)===lang&&
          rec.owner===owner&&fresh.length===1){
         const doc=fresh[0].rec.doc;
         const rendered=()=>doc.renders.some(v=>v.primary&&v.geometry&&v.layers&&v.selected===1&&
           v.background===0&&doc.images.has(0));
         if(!rendered())await page.waitForFunction(()=>document.querySelector('.rh-map')
            .contentWindow.municipalMapState.status==='rendered');
         assert(rendered()&&doc.catalogue.some(c=>c.done&&c.valid&&c.auth&&c.status===200));
         event[3]='directory recovery';
         event.push(at,failed.rec.finished,fresh[0].rec.finished);
       }
     }
   }
 }
 r.warnings=verifyMap(errors);
 if(r.warnings.length)assert(!r.events.some(e=>e[3]==='unresolved'),'Unrelated request failure');
 if(previous||(!failedPublic.size&&cancellations.length===1)){
   assert(!failedPublic.size&&!r.warnings.length&&!r.events.some(e=>e[3]==='unresolved'));
   const mounted=await (await map.contentFrame().locator('#map iframe').elementHandle()).contentFrame();
   const current=lookup.instance(mounted);
   assert(current,'Missing active national layer viewer');
   const active={doc:current,start:start.get(current)??0};
   if(previous){
     assert.deepEqual(cancellations,[]);
     assert.deepEqual(r.exceptions,[]);
     const docs=new Set([...catalogues.values()].map(c=>c.doc));
     const proofs=[...docs].map(d=>deliveredPair(d,catalogues,false,active))
       .filter(pair=>pair?.proof.phase===previous.match.proof.phase);
     assert.equal(proofs.length,1);
     assert.deepEqual(proofs[0],previous.match);
     r.rechecked=proofs[0].proof;
   }else{
     assert.deepEqual(errors,['CanceledError: canceled']);
     match=deliveredPair(cancellations[0],catalogues,true,active);
     assert(match,'Missing same-document delivery proof');
     r.discarded=match.proof;
   }
 }else{
   assert.equal(failedPublic.size,cancellations.length);
   for(const map of cancellations)assert(failedPublic.has(map.catalogue[0]));
 }
 },errors,cancellations,async()=>{
   // The shared verifier only calls reset after all interactions and
   // matching SDK exceptions. Reopen in a new browser, never on this page.
   assert(match&&!previous);
   throw replay;
 });
 r.proofs=cancellations.map(replacement);
 r.publicFailures=failedPublic.size;
 r.pass=true;
 }catch(e){
   if(e!==replay){
     r.error=e.name+' '+e.message.split('\n')[0].replace(/https?:\S+|\d{5,}/g,'[redacted]').slice(0,145);
     r.last=await state().catch(()=>null);process.exitCode=1;
   }
 }
 finally{
   for(const state of [r.ready,r.pin,r.failed,r.end,r.last]){
     if(state?.center)state.center=hash(JSON.stringify(state.center));
   }
   await browser.close();
 }
 if(previous)r.first=previous.row;
 if(!previous&&match&&!r.error&&!r.pass){
   console.warn(profile,mode,'GovMap discarded completed catalogue. Checking once in a fresh browser.');
   return run(profile,mode,{match,row:r});
 }
 fs.appendFileSync(out+'/map.jsonl',JSON.stringify(r)+'\n');console.log(profile,mode,r.pass,r.error);
}
(async()=>{for(const mode of ['normal','recovery'])for(const p of ['desktop','mobile','webkit'])await run(p,mode)})()