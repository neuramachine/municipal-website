'use strict';
const {monitorMap,verifiedWorkflow,purpose,replacement,catalogueError}=require('../../../../municipal_reader/verification/map-retry.cjs');
const pw=require('playwright'),fs=require('fs'),assert=require('node:assert/strict'),crypto=require('crypto');
const {port,out,identity}=JSON.parse(fs.readFileSync(process.argv[2]));
const base='http://127.0.0.1:'+port;
const hash=value=>crypto.createHash('sha256').update(value).digest('hex');
const expected=JSON.parse(fs.readFileSync(process.env.F2+'/release.json'));
const {watch,consume}=require('./recovery.cjs');
let recoveryUsed=false;
async function run(profile,mode,first){
 const mobile=profile!=='desktop',browser=await pw[profile==='webkit'?'webkit':'chromium'].launch(),page=await browser.newPage({locale:'he-IL',viewport:mobile?{width:390,height:844}:{width:1390,height:930},isMobile:mobile,hasTouch:mobile}),r={profile,mode,events:[],exceptions:[],identity:identity.manifest_sha256,edition:expected.snapshot};
 page.setDefaultTimeout(15000);
 if(first)r.first=first;
 const errors=[],cancellations=[],failedPublic=new Set();
 const controlled=new WeakSet(),pending=[],completed=[];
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
 const wait=async status=>{await page.waitForFunction(status=>document.querySelector('.rh-map').contentWindow.municipalMapState.layer_statuses?.some(x=>x.status===status),status);return state()};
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
 const observer=watch(page,lookup,base),requests=new WeakMap(),failed=[];
 page.on('request',req=>{
   const u=new URL(req.url());
   const rec={pathHash:hash(u.origin+u.pathname),doc:lookup.instance(req.frame())};
   requests.set(req,rec);
   const proof={pathHash:rec.pathHash};
   observer.track(req,proof);
   if(proof.service)rec.proof=proof;
 });
 page.on('response',res=>{
   const rec=requests.get(res.request());
   if(rec){
     rec.status=res.status();rec.at=++order;rec.direct=!res.fromServiceWorker();
     if(rec.proof)rec.proof.status=rec.status;
   }
   if(res.status()===502)failed.push(rec?.proof);
 });
 page.on('requestfinished',req=>{
   const rec=requests.get(req);
   if(!rec)return;
   rec.complete=Date.now();
   if(rec.proof)rec.proof.complete=rec.complete;
   if(rec.direct&&rec.status===200&&rec.doc)completed.push({req,rec});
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
 r.before=await button.innerText();
 await button.click();
 if(mode==='recovery'){
 r.failed=await wait('unavailable');r.label=await button.innerText();r.summary=await menu.locator('summary').innerText();
 outage=false;
 const msg=menu.getByRole('status').filter({hasText:'המפה חלקית'});
 await msg.waitFor({state:'visible'});r.warning=await msg.innerText();
 assert(r.blocked.length>0);assert.deepEqual(r.pin.center,r.failed.center);
 await page.screenshot({path:out+'/'+profile+(first?'-replay':'')+'-partial.png'});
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
 assert.equal(failedPublic.size,cancellations.length);
 for(const map of cancellations)assert(failedPublic.has(map.catalogue[0]));
 for(const {event,req,kind,at} of pending){
   const rec=requests.get(req);
   if(['provider account','connectivity probe'].includes(kind)&&rec.status===401)event[3]='diagnostic';
   else if(rec.doc&&!rec.status&&directory(req,false)){
     const replacements=completed.filter(x=>x.rec.doc===rec.doc&&x.rec.at>at&&
       directory(x.req,true)===directory(req,false));
     if(replacements.length===1){
       event[3]='directory replacement';
       event.push(at,replacements[0].rec.at);
     }
   }
 }
 if(first||failed.length)assert(!r.events.some(e=>e[3]==='unresolved'),'Unrelated request failure');
 if(first){
   assert.equal(failed.length,0);
   r.recovered=await observer.verify(first.retry,false);
   assert.equal(hash(JSON.stringify(r.pin.center)),first.pin.center);
 }else if(!recoveryUsed&&failed.length===1&&failed[0]?.service){
   r.retry=await observer.verify(failed[0],true);
   consume(errors,r.retry);
 }
 },errors,cancellations);
 r.proofs=cancellations.map(replacement);
 r.publicFailures=failedPublic.size;
 if(r.retry){
   r.pass=false;
   recoveryUsed=true;
   console.warn(profile,mode,'HTTP 502',r.retry.service,'repeating full national journey once');
 }else r.pass=true;
 }catch(e){r.error=e.name+' '+e.message.split('\n')[0].replace(/https?:\S+|\d{5,}/g,'[redacted]').slice(0,145);r.last=await state().catch(()=>null);process.exitCode=1}
 finally{
   for(const state of [r.ready,r.pin,r.failed,r.end,r.last]){
     if(state?.center)state.center=hash(JSON.stringify(state.center));
   }
   await browser.close();
 }
 if(r.retry&&!r.error)return run(profile,mode,r);
 if(r.first&&r.pass)console.warn(profile,mode,'WARNING verified national layer recovery',r.recovered.service,r.recovered.status);
 fs.appendFileSync(out+'/map.jsonl',JSON.stringify(r)+'\n');console.log(profile,mode,r.pass,r.error);
}
(async()=>{for(const mode of ['normal','recovery'])for(const p of ['desktop','mobile','webkit'])await run(p,mode)})()