'use strict';
const {monitorMap,verifiedWorkflow,purpose,replacement}=require('../../../../municipal_reader/verification/map-retry.cjs');
const pw=require('playwright'),fs=require('fs'),assert=require('node:assert/strict'),crypto=require('crypto');
const {port,out,identity}=JSON.parse(fs.readFileSync(process.argv[2]));
const base='http://127.0.0.1:'+port;
const hash=value=>crypto.createHash('sha256').update(value).digest('hex');
const expected=JSON.parse(fs.readFileSync(process.env.F2+'/release.json'));
async function run(profile,mode){
 const mobile=profile!=='desktop',browser=await pw[profile==='webkit'?'webkit':'chromium'].launch(),page=await browser.newPage({locale:'he-IL',viewport:mobile?{width:390,height:844}:{width:1390,height:930},isMobile:mobile,hasTouch:mobile}),r={profile,mode,events:[],exceptions:[],identity:identity.manifest_sha256,edition:expected.snapshot};
 page.setDefaultTimeout(15000);
 const errors=[],cancellations=[],failedPublic=new Set();
 function record(response,code){
   const {hostname,pathname}=new URL(response.url());
   r.events.push([hostname,hash(pathname),code]);
 }
 page.on('response',v=>{
   if(v.status()>=400||new URL(v.url()).pathname.endsWith('govmap.api.js'))record(v,v.status());
 });
 page.on('pageerror',e=>r.exceptions.push(e.name));
 const map=page.locator('.rh-map'),menu=page.locator('#reader-home .nationalLayers'),button=menu.locator('[data-national="362"]');
 const state=()=>map.evaluate(n=>{const w=n.contentWindow,s=w.municipalMapState;return {sdk:!!w.govmap,provider:s.provider,status:s.status,center:s.focus?.center,layers:s.layers,report:s.layer_statuses,tries:s.layer_attempts,simulated:w.misses}});
 const wait=async status=>{await page.waitForFunction(status=>document.querySelector('.rh-map').contentWindow.municipalMapState.layer_statuses?.some(x=>x.status===status),status);return state()};
 try{
 const lookup=await monitorMap(page,errors,cancellations);
 page.on('requestfailed',req=>{
   if(purpose(req)==='public')failedPublic.add(lookup(req));
   record(req,req.failure()?.errorText);
 });
 // This journey never had a replay. An incomplete proof fails immediately.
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
 if(outage && ['xhr','fetch'].includes(route.request().resourceType())){r.blocked.push(hash(path));return route.abort('connectionfailed')}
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
 assert.equal(failedPublic.size,cancellations.length);
 for(const map of cancellations)assert(failedPublic.has(map.catalogue[0]));
 },errors,cancellations);
 r.proofs=cancellations.map(replacement);
 r.publicFailures=failedPublic.size;
 r.pass=true;
 }catch(e){r.error=e.name+' '+e.message.split('\n')[0].replace(/https?:\S+|\d{5,}/g,'[redacted]').slice(0,145);r.last=await state().catch(()=>null);process.exitCode=1}
 finally{
   for(const state of [r.ready,r.pin,r.failed,r.end,r.last]){
     if(state?.center)state.center=hash(JSON.stringify(state.center));
   }
   fs.appendFileSync(out+'/map.jsonl',JSON.stringify(r)+'\n');console.log(profile,mode,r.pass,r.error);await browser.close()}
}
(async()=>{for(const mode of ['normal','recovery'])for(const p of ['desktop','mobile','webkit'])await run(p,mode)})()