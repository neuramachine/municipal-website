// Run with check-local-map.cjs and a suite name. Only loopback fault injection.
const assert=require('node:assert/strict');
const {checkCircle}=require('./check-resident.cjs');
const lot='intake-kz-planning-5744-3-2023';
const route=base=>base+'&view=records&record='+lot+'&scope=record:'+lot+'&event=record-'+lot;
const panel=page=>page.frameLocator('main > iframe');
const open=async(page,mobile)=>panel(page).locator(mobile?'.r-mobile-map':'.r-open-map').first().click();
async function waitBoard(page,provider){
  const board=panel(page);
  try{
    await board.locator('#narrative-map[data-map-render=rendered][data-map-provider='+provider+']').waitFor();
  }catch(error){
    // Keep a slow primary render distinguishable from a completed local one.
    const state=await board.locator('#narrative-map').evaluate(n=>({
      provider:n.dataset.mapProvider,render:n.dataset.mapRender,
      events:n.ownerDocument.defaultView.testMapEvents?.slice(-12)
    }),null,{timeout:500}).catch(()=>null);
    console.error('Expected decision map',provider,'last observed',state);
    throw error;
  }
}
const menuFor=page=>page.locator('#reader-home .nationalLayers');
const selected=menu=>menu.locator('[data-national][aria-pressed=true]').evaluateAll(ns=>ns.map(n=>n.dataset.national));
const pick=async(search,choose,name,provider='local')=>{await search(name);await choose(provider);};

exports.directory=async({page,map,pack,local,home,go,ready,snap,log,search,choose,current,gov,mobile,state})=>{
  let external=0;
  await page.route(gov,r=>{external++;return r.abort();});
  await go(local);await ready('local');
  const osm=await (await page.request.get(home+'local-osm.json')).json();
  const addresses=Object.values(pack.local_map.facility_addresses);
  const sizes=[osm.roads.length,osm.buildings.length,Object.keys(osm.streets).length,addresses.length,new Set(addresses).size];
  assert.deepEqual(sizes,[727,1375,127,72,42]);log('roads, buildings, streets, institutions, addresses',sizes);
  const counts={13:1,15:15,17:5,18:20,20:45,21:11,22:14,53:1,96:10,125:1,158:1,166:1,203:18,330:61,359:1,400:15,216477:1,242999:1};
  const menu=menuFor(page),summary=menu.locator('summary'),all=menu.locator('[data-national]');
  await summary.click();await menu.locator('[data-density=all]').click();
  await page.waitForFunction(()=>document.querySelector('.rh-map').contentWindow.municipalMapState.displayMode==='all');
  assert.equal(await all.count(),41);
  assert.equal(await menu.locator('[data-national][data-status=unavailable]:disabled').count(),23);
  // Observe what the renderer actually adds to its vector source.
  await map.evaluate(n=>{
    const w=n.contentWindow,proto=w.ol.source.Vector.prototype,add=proto.addFeatures;
    proto.addFeatures=function(features){
      const result=add.call(this,features);
      if(features.length&&features.every(f=>f.get('reference')))w.checkedShapes=this.getFeatures().length;
      return result;
    };
  });
  let records=0,shapes=0;
  for(const [id,count] of Object.entries(counts)){
    const entry=menu.locator('[data-national="'+id+'"]');
    await map.evaluate(n=>{n.contentWindow.checkedShapes=0;});
    await entry.click();
    await menu.locator('[data-national="'+id+'"][data-status=partial]').waitFor({state:'attached'});
    const [size,added]=await map.evaluate(n=>{
      const w=n.contentWindow;
      return [w.municipalMapState.layer_statuses.find(r=>r.status==='partial')?.count,w.checkedShapes];
    });
    assert.equal(size,count);assert.ok(added>=count);records+=size;shapes+=added;
    await entry.click();
    await menu.locator('[data-national="'+id+'"][data-status=off]').waitFor({state:'attached'});
  }
  assert.deepEqual([records,shapes],[222,237]);log('41 controls, 18 partial, 23 unavailable, records/shapes',records,shapes);
  const presets=menu.locator('[data-preset]');
  assert.equal(await presets.count(),8);
  for(const preset of await presets.all()){
    await preset.click();
    const expected=(await preset.getAttribute('data-preset')).split(',').filter(id=>counts[id]);
    await page.waitForFunction(n=>document.querySelectorAll('#reader-home [data-national][data-status=partial]').length===n,expected.length);
    assert.deepEqual((await selected(menu)).sort(),expected.sort());
    await menu.locator('.nationalActions>button:last-child').click();
    await page.waitForFunction(()=>!document.querySelector('#reader-home [data-national][aria-pressed=true]'));
  }
  const area=menu.locator('[data-national="22"]');
  await area.click();await menu.locator('[data-save-national]').click();
  await go(local);await ready('local');await summary.click();await menu.locator('[data-apply-national]').click();
  assert.deepEqual(await selected(menu),['22']);
  await summary.click();log('eight presets and restored layer preference OK');
  await pick(search,choose,'רובע 11');
  await page.locator('.rh-selected-area').waitFor();
  assert.ok((await state()).shapes.some(s=>s.type==='polygon'));
  await pick(search,choose,'דבורנית 5');
  const details=page.locator('.rh-nearby details').filter({has:page.locator('summary',{hasText:'שכבות מקומיות'})}).first();
  await details.locator('summary').first().click();
  await details.locator('article').filter({hasText:'גוונים'}).locator('a').first().waitFor();
  const facility=Object.entries(pack.local_map.facility_addresses).find(([k])=>k.startsWith('facilities-'));
  const obj=pack.local_map.directory_points[facility[0]]||pack.local_map.objects[facility[0]];
  assert.match(await search(facility[1]),/מיקום המוסד/);
  await page.locator('.rh-addresses button').filter({hasText:obj.name}).first().click();
  await ready('local');
  const pin=(await state()).pin;
  assert.deepEqual([pin.x,pin.y],obj.geometry.bounds.slice(0,2));
  await pick(search,choose,'דליות 6');
  const select=page.locator('.rh-map-tools select');
  for(const r of [100,125,250,500,1000,2000,250]){
    await select.selectOption(String(r));await ready('local');
    assert.equal((await checkCircle(page,map,pack)).r,r);
  }
  const stops=page.locator('[data-stop-code]');
  assert.ok(await stops.count());
  const stop=stops.first(),code=await stop.getAttribute('data-stop-code');
  await stop.evaluate(n=>{for(let p=n.parentElement;p;p=p.parentElement)if(p.tagName==='DETAILS')p.open=true;});
  await stop.locator('.rh-show-stop').click();await ready('local');
  const expected=Object.values(pack.local_map.objects).find(o=>String(o.stop_code)===code);
  const bus=(await state()).pin;
  assert.deepEqual([bus.x,bus.y],expected.geometry.bounds.slice(0,2));
  log('area, school, facility, radii and stop',code);
  await pick(search,choose,'דליות 6');
  const before=await current(),view=await state();
  await page.locator('.rh-circle-list article a.rh-link').first().click();
  await open(page,mobile);await waitBoard(page,'local');
  await page.goBack();await ready('local');
  assert.deepEqual(await current(),before);assert.deepEqual(await state(),view);
  assert.deepEqual(await selected(menu),['22']);
  await go(route(local));await open(page,mobile);await waitBoard(page,'local');
  const frame=panel(page).locator('#layout-govmap');
  const focus=await frame.evaluate(n=>n.contentWindow.municipalMapState.focus);
  await frame.click();
  const dialog=panel(page).locator('#protocol-map-object[open]');
  await dialog.waitFor();
  const links=await dialog.locator('.protocolMapObjectBody a').evaluateAll(ns=>ns.map(a=>a.href));
  assert.ok(links.length&&links.every(h=>focus.shapes.some(s=>s.reference?.links?.some(l=>new URL(l.href,page.url()).href===h))));
  await snap('source');
  await dialog.locator('a[href*="'+lot+'"]').first().click();
  await dialog.waitFor({state:'hidden'});
  assert.equal(new URL(page.url()).searchParams.get('record'),lot);
  assert.equal(external,0);log('Nearby round trip, source panel and decision navigation, zero GovMap requests OK');
};

exports.recovery=async({page,map,local,go,ready,snap,log,search,choose,current,gov,state})=>{
  const button=page.locator('.rh-provider'),retry=page.locator('.rh-caption button').filter({hasText:'ניסיון נוסף'});
  let missing=true,offline=false,scripts=0;
  await page.route('**/vendor/ol.js',r=>missing?r.abort():r.continue());
  await page.route(gov,r=>{
    if(r.request().url().endsWith('govmap.api.js'))scripts++;
    return offline?r.abort():r.continue();
  });
  await go(local);await retry.waitFor();assert.equal(scripts,0);
  await snap('missing-ol');
  let start=Date.now();
  await button.click();await ready('govmap');assert.ok(scripts);
  log('Return to GovMap after missing OpenLayers',Date.now()-start,'ms');
  await snap('restored');
  await button.click();await retry.waitFor();
  missing=false;start=Date.now();await retry.click();await ready('local');
  log('OpenLayers retry',Date.now()-start,'ms');
  await pick(search,choose,'דליות 6');
  await page.locator('.rh-map-tools select').selectOption('250');await ready('local');
  const before=await current(),view=await state();
  missing=true;offline=true;
  await button.click();await retry.waitFor();
  missing=false;await retry.click();await ready('local');
  assert.deepEqual(await current(),before);assert.deepEqual(await state(),view);
  log('pin, camera, radius, group memberships and links survived both failures');
  missing=true;await go(local);await retry.waitFor();await button.click();await retry.waitFor();
  const places=page.locator('.rh-places button');
  assert.ok(await places.count()>0);await places.first().click();
  await page.locator('#rh-content .rh-link').first().click();
  await page.waitForURL(/record=/);log('directory to decision with neither renderer OK');
};

const {nativeImage}=require('./map-retry.cjs');

// Distinguish blocked SDK downloads from blocked reachability checks and
// require evidence that a working SDK, not a startup timeout, was replaced.
async function network(page){
  const fault={mode:'normal',images:0,blocked:0,checks:0,rejected:0,first:0};
  await page.addInitScript(()=>window.addEventListener('message',e=>{
    if(e.origin===location.origin&&e.data?.type==='municipal-map-status'){
      (window.testMapEvents??=[]).push(e.data.status);
    }
  }));
  page.on('response',r=>{
    if(r.url().startsWith('https://basemaps.govmap.gov.il/')&&r.request().resourceType()==='image'&&r.ok())fault.images++;
  });
  await page.route('https://basemaps.govmap.gov.il/**',r=>{
    const request=r.request();
    const image=request.resourceType()==='image'&&new URL(request.frame().url()).hostname==='www.govmap.gov.il';
    const check=request.resourceType()==='fetch'&&new URL(request.frame().url()).pathname==='/govmap-focus.html';
    if(!check&&!image&&!fault.other){
      fault.other=true;
      console.log('Additional tile request',request.resourceType(),new URL(request.frame().url()).hostname);
    }
    if(check)fault.checks++;
    const stop=fault.mode==='all'||(fault.mode==='aerial'&&request.url().includes('/tms/'))||
      (fault.mode==='isolated'&&(check?!fault.rejected:image&&!fault.blocked))||
      (fault.mode==='transient'&&Date.now()<fault.until)||
      (fault.mode==='get'&&request.method()!=='HEAD')||
      (fault.mode==='sdk-only'&&image);
    if(!stop)return r.continue();
    fault.first||=Date.now();
    if(check)fault.rejected++;
    if(image)fault.blocked++;
    return r.abort('failed');
  });
  return fault;
}
const settle=page=>page.waitForFunction(()=>{
  const s=document.querySelector('.rh-map').contentWindow?.municipalMapState;
  return s?.status==='rendered'&&s.provider==='govmap'&&['partial','reachable'].includes(s.backgroundHealth);
});
async function verifyFailure(page,fault,log,label){
  const events=await page.evaluate(()=>window.testMapEvents);
  const i=events.indexOf('background_failed');
  assert.ok(i>=0&&events.slice(0,i).includes('rendered'),JSON.stringify(events));
  assert.equal(events.filter(s=>s==='background_failed').length,1);
  assert.ok(fault.blocked&&fault.rejected>=2);
  log(label,Date.now()-fault.first,'ms from first blocked request, SDK images blocked',fault.blocked,'network checks blocked',fault.rejected);
}
exports.tiles=async({page,base,go,ready,snap,log,state})=>{
  const fault=await network(page);
  fault.mode='all';await go(base);await ready('local');
  await verifyFailure(page,fault,log,'startup background loss');
  await snap('tiles-fallback');
  const before=await state(),length=await page.evaluate(()=>history.length);
  fault.mode='normal';
  const start=Date.now();
  await page.locator('.rh-provider').click();await ready('govmap');await settle(page);
  assert.ok(fault.images);log('GovMap recovery',Date.now()-start,'ms');
  const after=await state();
  assert.ok(Math.hypot(before.x-after.x,before.y-after.y)<5&&before.level===after.level);
  assert.equal(await page.evaluate(()=>history.length),length);
};
// A fresh browser context keeps the SDK's recovered image cache from
// fulfilling the intended failed GET before the test can intercept it.
exports.zoom=async({page,base,map,go,ready,log,state,mobile,search,choose})=>{
  const fault=await network(page);
  fault.mode='isolated';
  await go(base);await ready('govmap');await settle(page);
  assert.equal(fault.rejected,1);assert.equal(fault.blocked,1);
  log('one missing image and one canceled check kept GovMap');
  fault.mode='normal';
  if(mobile){
    await page.route('**/api/search-service/autocomplete',r=>r.abort());
    await pick(search,choose,'דליות 6','govmap');
    await settle(page);
  }
  await map.scrollIntoViewIfNeeded();await page.waitForTimeout(450);
  const level=(await state()).level;
  const zoom=async()=>{
    const box=await map.boundingBox();
    const x=box.x+box.width/2+73,y=box.y+box.height/2;
    if(mobile){
      await page.touchscreen.tap(x,y);await page.touchscreen.tap(x,y);
    }else{
      await page.mouse.move(x,y);await page.mouse.wheel(0,-120);
    }
  };
  fault.mode='transient';fault.until=Date.now()+950;
  await zoom();
  await page.waitForFunction(l=>document.querySelector('.rh-map').contentWindow.municipalMapState.level===l,level+1);
  await settle(page);assert.ok(fault.rejected>1);log('intermittent tile failures recovered without switching');
  fault.mode='all';fault.first=fault.blocked=fault.rejected=0;
  await zoom();await ready('local');
  await verifyFailure(page,fault,log,'post-start zoom background loss');
  assert.equal((await state()).level,level+2);
  await page.waitForTimeout(1100);assert.equal(await map.getAttribute('data-provider'),'local');
};
const decisionView=frame=>frame.evaluate(n=>{
    const {focus,level,extent:e,background,geometries,layers}=n.contentWindow.municipalMapState;
    const panel=n.closest('#narrative-map');
    return {shapes:focus.shapes,level,background,x:(e.xmin+e.xmax)/2,y:(e.ymin+e.ymax)/2,
      decision:n.ownerDocument.querySelector('#narrative-timeline-detail').dataset.episodeId,
      selection:[...panel.querySelectorAll('[data-national][aria-pressed=true]')].map(x=>x.dataset.national).sort(),
      drawn:geometries.length,layers:layers.slice().sort()};
  });

exports.imagery=async({page,mobile,base,go,snap,log})=>{
  const fault=await network(page);
  const board=panel(page),frame=board.locator('#layout-govmap');
  let streets=0,aerial=0;
  page.on('response',r=>{
    const kind=nativeImage(r);
    if(kind==='street')streets++;
    if(kind==='aerial')aerial++;
  });
  await go(route(base));await open(page,mobile);await waitBoard(page,'govmap');
  const current=()=>decisionView(frame);
  const original=await current(),toggle=board.locator('.protocolAerial');
  if(original.background===1){
    await toggle.click();
    await board.locator('.protocolAerial[aria-pressed="false"]').waitFor();
    await waitBoard(page,'govmap');
    // The initially selected aerial view is already cached. Zoom into a new
    // tile grid on streets before exercising the imagery failure.
    const level=original.level;
    await frame.evaluate((n,view)=>n.contentWindow.govmap.zoomToXY(view,'map'),
      {x:original.x,y:original.y,level:level+1,marker:false});
    await panel(page).locator('body').evaluate(async(b,l)=>{
      const end=performance.now()+5000;
      while(b.querySelector('#layout-govmap').contentWindow.municipalMapState.level!==l){
        if(performance.now()>end)throw Error('Zoom not confirmed');
        await new Promise(r=>setTimeout(r,60));
      }
    },level+1);
  }
  await page.waitForTimeout(550);const before=await current();
  assert.equal(before.background,0);assert.ok(fault.images);
  assert.ok(streets>0);assert.equal(before.decision,lot);
  assert.ok(before.drawn&&before.selection.length&&before.layers.length);
  log('primary street images',streets,'geometries',before.drawn,'selected',before.selection,'enabled',before.layers);
  await snap('healthy');
  fault.mode='aerial';await toggle.click();await waitBoard(page,'local');
  await verifyFailureInDecision();
  async function verifyFailureInDecision(){
    const events=await board.locator('body').evaluate(b=>b.ownerDocument.defaultView.testMapEvents);
    assert.ok(events.includes('background_failed')&&fault.blocked&&fault.rejected>=2,JSON.stringify({events,fault}));
    log('decision aerial loss',Date.now()-fault.first,'ms');
  }
  const after=await current();
  log('camera before and after',before.level,after.level);
  function preserved(view){
    assert.equal(view.level,before.level);assert.deepEqual(view.shapes,before.shapes);
    assert.ok(Math.hypot(view.x-before.x,view.y-before.y)<5);
    assert.equal(view.decision,before.decision);assert.deepEqual(view.selection,before.selection);
    assert.equal(view.drawn,before.drawn);
  }
  preserved(after);
  await snap('aerial-fallback');
  fault.mode='normal';const start=Date.now();
  const prior=aerial;
  await Promise.all([page.waitForResponse(r=>nativeImage(r)==='aerial'),
    board.locator('.protocolSwitch').click().then(()=>waitBoard(page,'govmap'))]);
  const restored=await current();
  assert.equal(restored.background,1);preserved(restored);
  assert.deepEqual(restored.layers,before.layers);
  log('decision recovery with selected aerial imagery',Date.now()-start,'ms','new aerial images',aerial-prior);
  await page.waitForTimeout(550);await snap('aerial');
};

exports.pan=async({page,base,map,go,ready,log,state,search,choose,current})=>{
  const fault=await network(page);
  await page.route('**/api/search-service/autocomplete',r=>r.abort());
  await go(base);await ready('govmap');
  await pick(search,choose,'דליות 6','govmap');
  await settle(page);
  const results=await current(),view=await state();
  await map.scrollIntoViewIfNeeded();await page.waitForTimeout(500);
  const box=await map.boundingBox(),x=box.x+box.width/2,y=box.y+box.height/2;
  // Reproduce a stalled camera after successful rendering.
  await map.evaluate(n=>{n.contentWindow.govmap.zoomToXY=()=>{};});
  const start=Date.now();
  await page.mouse.move(x,y);await page.mouse.down();await page.mouse.move(x+64,y,{steps:4});await page.mouse.up();
  await ready('local');
  log('stalled drag to local',Date.now()-start,'ms');
  const after=await state();
  assert.ok(after.x<view.x-100);assert.equal(after.level,view.level);
  assert.deepEqual(results,await current());assert.equal(fault.rejected,0);
};

// Original reproduction blocked every non-HEAD request to the tile host.
// Require a real SDK image loss, an automatic switch and the same camera.
exports.frameOnly=async({page,base,go,ready,snap,log,state})=>{
  const fault=await network(page);fault.mode='get';
  await go(base);await ready('govmap');
  const before=await state();
  await ready('local');await verifyFailure(page,fault,log,'GET-only outage');
  assert.equal(fault.images,0);
  const after=await state();
  assert.equal(after.level,before.level);
  assert.ok(Math.hypot(before.x-after.x,before.y-after.y)<5);
  await snap('get-fallback');
};

async function checkStreets(page,frame,fault,snap,log,label){
  await frame.scrollIntoViewIfNeeded();
  await frame.contentFrame().locator('#map [aria-hidden=true] canvas').first().waitFor();
  // Use a screenshot of the final composited viewport in Playwright.
  // Checking the underlay's own canvas would miss an opaque white iframe.
  const bytes=await frame.screenshot();
  const elapsed=Date.now()-fault.first;
  const count=await page.evaluate(async encoded=>{
    const image=new Image();
    image.src='data:image/png;base64,'+encoded;await image.decode();
    const c=document.createElement('canvas');c.width=image.width;c.height=image.height;
    const g=c.getContext('2d');g.drawImage(image,0,0);
    const d=g.getImageData(0,0,c.width,c.height).data;
    let pixels=0;
    for(let i=0;i<d.length;i+=4)if(d[i]===197&&d[i+1]===207&&d[i+2]===214)pixels++;
    return pixels;
  },bytes.toString('base64'));
  log(label,elapsed,'ms from first blocked image to screenshot, local street pixels',count,'SDK images blocked',fault.blocked,'images loaded',fault.images,'transport checks',fault.checks);
  await snap(label);
  assert.ok(count>100&&fault.blocked&&!fault.images&&fault.checks&&!fault.rejected);
}

// Stronger isolation: drop only images inside the provider. Probes still
// succeed. Check the visible street drawing, then exercise full local mode.
exports.imageOnly=async({page,map,base,go,ready,snap,log,state,search,choose,current})=>{
  const fault=await network(page);fault.mode='sdk-only';
  await page.route('**/api/search-service/autocomplete',r=>r.abort());
  await go(base);await ready('govmap');await settle(page);
  await checkStreets(page,map,fault,snap,log,'image-only');
  await pick(search,choose,'דליות 6','govmap');await settle(page);
  await checkStreets(page,map,fault,snap,log,'image-only-pin');
  const before=await state(),results=await current(),start=Date.now();
  await page.locator('.rh-provider').click();await ready('local');
  log('manual switch to full local map',Date.now()-start,'ms');
  const after=await state();
  assert.equal(after.level,before.level);
  assert.ok(Math.hypot(before.x-after.x,before.y-after.y)<5);
  assert.deepEqual(await current(),results);
  await snap('manual-rescue');
};

// Isolate the decision's imagery from Nearby's prior tile requests.
exports.imageDecision=async({page,base,go,snap,log,mobile})=>{
  const fault=await network(page);fault.mode='sdk-only';
  await go(route(base));await open(page,mobile);await waitBoard(page,'govmap');
  const board=panel(page),decision=board.locator('#layout-govmap');
  await page.waitForFunction(()=>document.querySelector('main > iframe').contentDocument
    .querySelector('#layout-govmap').contentWindow.municipalMapState.backgroundHealth==='reachable');
  const focus=await decision.evaluate(n=>n.contentWindow.municipalMapState.focus.shapes);
  assert.ok(focus.some(s=>s.type==='polygon'&&s.reference?.links?.length));
  await checkStreets(page,decision,fault,snap,log,'image-only-decision');
  await board.locator('.protocolSwitch').click();await waitBoard(page,'local');
  assert.deepEqual(await decision.evaluate(n=>n.contentWindow.municipalMapState.focus.shapes),focus);
};

exports.panLoss=async({page,map,base,go,ready,log,state,snap})=>{
  const fault=await network(page);
  await go(base);await ready('govmap');await settle(page);
  assert.ok(fault.images);
  await map.scrollIntoViewIfNeeded();
  const before=await state(),box=await map.boundingBox(),y=box.y+box.height/2;
  fault.mode='all';
  await page.mouse.move(box.x+box.width-24,y);await page.mouse.down();
  await page.mouse.move(box.x+90,y,{steps:8});await page.mouse.up();
  await page.waitForFunction(x=>{
    const s=document.querySelector('.rh-map').contentWindow.municipalMapState;
    return s.provider==='govmap'&&(s.extent.xmin+s.extent.xmax)/2>x+500;
  },before.x);
  await page.waitForTimeout(300);
  const panned=await state();await ready('local');
  await verifyFailure(page,fault,log,'pan background loss');
  const local=await state();
  assert.equal(local.level,panned.level);assert.ok(Math.hypot(panned.x-local.x,panned.y-local.y)<5);
};

// Network failures and a gateway error both fire the script error handler.
// Abort here so the ordinary HTTP error checks stay active for all responses.
exports.sdkDownload=async({page,base,home,go,ready,log})=>{
  let requests=0,configs=0;
  page.on('request',r=>{if(r.url()===home+'context-api/map-config')configs++;});
  await page.route('https://www.govmap.gov.il/govmap/api/govmap.api.js',route=>{
    requests++;
    return requests===2?route.continue():route.abort('failed');
  });
  await go(base);await ready('govmap');
  assert.deepEqual([requests,configs],[2,1]);
  await go(base);await ready('local');
  assert.deepEqual([requests,configs],[4,2]);
  log('SDK download retry retained configuration, repeated failure opened local map');
};

// A rejected createMap promise is observable in the Reader host, unlike a
// catalogue cancellation inside the provider. Do not wait for the watchdog.
exports.rejectedStartup=async({page,base,go,ready,log,search,choose,current,state})=>{
  let attempts=0;
  // Withhold the first SDK response until configuration has started.
  // A serialized bootstrap cannot satisfy this condition.
  const config=page.waitForRequest('**/context-api/map-config').then(()=>true);
  let concurrent=false;
  await page.route('**/govmap.api.js',async route=>{
    attempts++;
    if(attempts===1)concurrent=await Promise.race([config,page.waitForTimeout(1500).then(()=>false)]);
    return route.fulfill({contentType:'application/javascript',body:`
      window.govmap={createMap(){return Promise.reject(new Error('Map startup rejected'))}};
    `});
  });
  await page.addInitScript(()=>window.addEventListener('message',e=>{
    if(e.origin===location.origin&&e.data?.type==='municipal-map-status'&&e.data.status==='fallback')
      window.bootstrapFailures=(window.bootstrapFailures||0)+1;
  }));
  await go(base);await ready('local');
  assert.equal(attempts,1);
  assert.ok(concurrent,'Configuration must start before the SDK finishes');
  assert.equal(await page.evaluate(()=>window.bootstrapFailures),1);
  await pick(search,choose,'דליות 6');
  const before=await state(),results=await current(),start=Date.now();
  await page.locator('.rh-provider').click();await ready('local');
  log('rejected provider retry to local render',Date.now()-start,'ms');
  assert.equal(attempts,2);
  assert.equal(await page.evaluate(()=>window.bootstrapFailures),2);
  assert.deepEqual(await state(),before);
  assert.deepEqual(await current(),results);
};

// Exercise the two real browser navigation states without depending on the
// speed of the external service. Neither fixture can acknowledge a map.
exports.frameStartup=async({page,base,go,ready,log,gov})=>{
  let committed=false,documents=0,resources=0;
  await page.addInitScript(()=>window.addEventListener('message',e=>{
    const m=e.data;
    if(e.origin!==location.origin||m?.type!=='municipal-map-status')return;
    if(m.status==='starting')window.startedAt??=performance.now();
    if(m.status==='rendered')window.renders=[...(window.renders||[]),m.provider];
  }));
  await page.route(gov,route=>{
    const path=new URL(route.request().url()).pathname;
    if(path==='/govmap/api/govmap.api.js')return route.fulfill({contentType:'application/javascript',body:`
      window.govmap={createMap(id){
        const frame=document.createElement('iframe');
        frame.src='https://www.govmap.gov.il/';
        document.getElementById(id).append(frame);
      }};`});
    if(path==='/'){
      documents++;
      if(!committed)return;
      return route.fulfill({contentType:'text/html',body:'<script src="/pending.js"></script>'});
    }
    if(path==='/pending.js'){resources++;return;}
    return route.abort();
  });
  for(committed of [false,true]){
    await go(base);await ready('local');
    const {elapsed,renders}=await page.evaluate(()=>({elapsed:performance.now()-window.startedAt,renders:window.renders}));
    log(committed?'document open, resources stalled':'document never opened',Math.round(elapsed),'ms');
    assert.deepEqual(renders,['local']);
    assert.equal(documents,committed?2:1);
    assert.equal(resources,Number(committed));
    if(committed)assert.ok(elapsed>=5350&&elapsed<5900);
    else assert.ok(elapsed<4000);
  }
};

// node check-local-map.cjs interruptedJourney (isolated Reader only).
exports.interruptedJourney=async({page,home,base,mobile,pack,go,log,snap})=>{
  assert.equal(new URL(home).hostname,'127.0.0.1');
  assert.ok(!['31981','31982'].includes(new URL(home).port));
  const board=panel(page),frame=board.locator('#layout-govmap'),toggle=board.locator('.protocolAerial');
  const place=pack.decision_places.records[lot].find(p=>!p.fallback&&!p.orientation_only&&!p.context_for);
  const geometry=pack.decision_places.objects[place.object].geometry;
  assert.equal(geometry.crs,2039);assert.equal(geometry.type,'polygon');
  const [left,bottom,right,top]=geometry.bounds;
  const aliases=['mehoziot_app_taba','parcel_all'];
  const downloads={timeline:0,config:0};
  for(const [name,path] of Object.entries({timeline:'progress-timeline/reviewed.json',config:'context-api/map-config'})){
    await page.route(home+path,r=>++downloads[name]===1?r.abort('aborted'):r.continue());
  }
  // Commit the first embedded document but hold its parser, as in frameStartup.
  // The real SDK must report frame progress before the cold deadline applies.
  let embedded=0,held=0;
  const host='https://www.govmap.gov.il/**';
  const stall=r=>{
    const req=r.request();
    if(new URL(req.url()).pathname==='/held-startup.js'){held++;return;}
    if(req.resourceType()==='document'){
      embedded++;
      return r.fulfill({contentType:'text/html',body:'<script src="/held-startup.js"></script>'});
    }
    return r.continue();
  };
  await page.route(host,stall);
  await page.addInitScript(()=>addEventListener('message',event=>{
    const m=event.data;
    if(event.origin!==location.origin||m?.type!=='municipal-map-status'||
        event.source!==document.querySelector('#layout-govmap')?.contentWindow)return;
    (window.journey??=[]).push({ms:performance.now(),epoch:m.epoch||'',id:m.requestId,
      status:m.status,provider:m.provider,probe:!!m.probe});
  }));
  const events=()=>frame.evaluate(n=>n.ownerDocument.defaultView.journey);
  const images={street:[],aerial:[]};
  page.on('response',r=>{
    const kind=nativeImage(r);
    if(kind)images[kind].push(Date.now());
  });
  let navigations=0;
  await go(route(base));await open(page,mobile);
  await page.waitForFunction(()=>document.querySelector('main > iframe').contentWindow.journey?.some(e=>e.status==='frame_loaded'));
  const location=page.url();
  page.on('framenavigated',f=>{if(f===page.mainFrame())navigations++;});
  // This plan defaults to aerial. Request streets while the primary is stalled
  // so the subsequent aerial selection must deliver a new set of images.
  if(await toggle.getAttribute('aria-pressed')==='true')await toggle.click();
  await waitBoard(page,'local');
  const trace=await events(),start=trace.find(e=>e.status==='starting'&&!e.epoch);
  const local=trace.find(e=>e.status==='rendered');
  const elapsed=local.ms-start.ms;
  log('cold start',downloads,{embedded,held},'first render',local.provider,Math.round(elapsed),'ms');
  assert.deepEqual(downloads,{timeline:2,config:2});
  assert.equal(embedded,1);assert.equal(held,1);
  assert.equal(local.provider,'local');assert.equal(local.epoch,'1');
  assert.ok(elapsed>=5350&&elapsed<5900);
  assert.ok(!trace.some(e=>!e.epoch&&['camera','fallback','layers_loading'].includes(e.status)));
  assert.equal(images.street.length+images.aerial.length,0);
  const check=async(provider,level,background)=>{
    const v=await decisionView(frame);
    const offset=Math.hypot(v.x-(left+right)/2,v.y-(bottom+top)/2);
    log(provider,'level',v.level,'center offset m',offset.toFixed(2),'background',v.background,'layers',v.layers);
    assert.equal(v.decision,lot);assert.deepEqual(v.shapes[0].wkts,geometry.wkts);
    assert.ok(v.shapes[0].reference.links.some(l=>l.href===place.map_url));
    assert.equal(v.drawn,geometry.wkts.length);assert.ok(offset<5);
    assert.equal(v.level,level);assert.equal(v.background,background);
    assert.deepEqual(v.selection,['15','203']);assert.deepEqual(v.layers,aliases);
    assert.equal(await frame.evaluate(n=>n.contentWindow.municipalMapState.provider),provider);
    assert.equal(page.url(),location);assert.equal(navigations,0);
  };
  // Replay late messages through the current WindowProxy, retaining the
  // abandoned epoch but even matching the active request ID.
  async function stale(provider){
    const id=(await events()).filter(e=>!e.probe&&e.status==='rendered').at(-1).id;
    await frame.contentFrame().locator('body').evaluate((n,id)=>{
      const w=n.ownerDocument.defaultView;
      for(const status of ['camera','rendered','background_failed']){
        w.parent.postMessage({type:'municipal-map-status',epoch:'',requestId:id,status,
          provider:'obsolete',camera:{x:0,y:0,level:1},probe:true},location.origin);
      }
    },id);
    await page.waitForTimeout(200);
    assert.equal((await events()).filter(e=>e.probe).length,provider==='local'?3:6);
    assert.equal(await board.locator('#narrative-map').getAttribute('data-map-provider'),provider);
  }
  const level=await frame.evaluate(n=>{
    const w=n.contentWindow;
    return w.MunicipalMapFocus.fittedLevel(w.municipalMapState.focus,n.clientWidth,n.clientHeight,true);
  });
  await check('local',level,0);
  assert.ok(await toggle.isVisible()&&await toggle.isDisabled());
  assert.match(await toggle.innerText(),/ללא תצלום/);
  await frame.contentFrame().locator('.ol-viewport canvas').first().waitFor();
  await snap('journey-local');
  await frame.click();
  const dialog=board.locator('#protocol-map-object[open]');
  await dialog.locator('.protocolMapObjectBody article a').first().waitFor();
  assert.ok(await dialog.locator('article a').evaluateAll((ns,url)=>ns.some(n=>n.href===new URL(url,location.href).href),place.map_url));
  await snap('journey-source');
  await dialog.locator('.protocolMapInfoHeader button').click();
  await frame.contentFrame().locator('.ol-zoom-in').click();
  await page.waitForFunction(l=>document.querySelector('main > iframe').contentDocument
    .querySelector('#layout-govmap').contentWindow.municipalMapState.level===l,level+1);
  await stale('local');await check('local',level+1,0);
  log('local source, zoom, disabled aerial and stale messages verified');
  await page.unroute(host,stall);
  const back=board.locator('.protocolSwitch');
  assert.match(await back.innerText(),/חזרה ל־GovMap/);
  for(const [kind,button,background] of [['street',back,0],['aerial',toggle,1]]){
    const since=Date.now(),prior=images[kind].length;
    await Promise.all([page.waitForResponse(r=>nativeImage(r)===kind),
      button.click().then(()=>waitBoard(page,'govmap'))]);
    log(kind,'first native image',images[kind][prior]-since,'ms, acknowledged view',Date.now()-since,'ms');
    await check('govmap',level+1,background);
    await page.waitForTimeout(550);await snap('journey-'+kind);
  }
  await stale('govmap');await check('govmap',level+1,1);
  const all=(await events()).filter(e=>!e.probe);
  assert.deepEqual([...new Set(all.map(e=>e.epoch))],['','1','2']);
  assert.ok(all.some(e=>e.epoch==='2'&&e.status==='camera'));
  assert.ok(all.some(e=>e.epoch==='2'&&e.status==='rendered'&&e.provider==='govmap'));
  log('restoration stable, stale messages rejected, no navigation',images.street.length,images.aerial.length);
};

// Delay only the redundant public GET. Never supply the authenticated response,
// the imagery, or the provider's render acknowledgement.
exports.catalogueDelay=async({page,home,base,mobile,pack,go,log,cancellations})=>{
  assert.equal(new URL(home).origin,'http://127.0.0.1:31988');
  const pattern='https://www.govmap.gov.il/api/layers-catalog/baseLayers?*';
  let delayed=0;
  const prior=cancellations.length;
  const delay=async route=>{
    if(!new URL(route.request().url()).searchParams.has('apiToken')){
      delayed++;
      await new Promise(resolve=>setTimeout(resolve,850));
    }
    await route.continue();
  };
  await page.route(pattern,delay);
  try{
    const board=panel(page),frame=board.locator('#layout-govmap');
    const place=pack.decision_places.records[lot].find(p=>!p.fallback&&!p.orientation_only&&!p.context_for);
    const geometry=pack.decision_places.objects[place.object].geometry;
    const check=async()=>{
      await waitBoard(page,'govmap');
      const v=await decisionView(frame);
      assert.equal(v.decision,lot);
      assert.deepEqual(v.shapes[0].wkts,geometry.wkts);
      assert.equal(v.drawn,geometry.wkts.length);
      assert.deepEqual(v.layers,['mehoziot_app_taba','parcel_all']);
      assert.deepEqual(v.selection,['15','203']);
      return v.background;
    };
    await go(route(base));await open(page,mobile);
    const initial=await check();
    await board.locator('.protocolAerial').click();
    await board.locator('.protocolAerial[aria-pressed="'+(initial===0)+'"]').waitFor();
    assert.equal(await check(),1-initial);
    assert.equal(delayed,1);
    assert.equal(cancellations.length-prior,1,'No verified public cancellation');
    const map=cancellations[prior];
    if(map.images.size<2)await page.waitForEvent('requestfinished',()=>map.images.size===2);
    log('delayed public GET',delayed,'catalogue',map.catalogue.map(r=>[r.auth,r.failed,r.status,r.done]),
        'native backgrounds',[...map.images],'first render',map.renders[0]);
    assert.deepEqual(map.images,new Set([0,1]));
  }finally{await page.unrouteAll({behavior:'wait'});}
};

// Force a complete SDK catalogue outage on loopback. Keep the resident's
// chosen place and camera when the real service returns in a new document.
exports.catalogueOutage=async({page,map,base,go,ready,log,errors,lookup,state})=>{
  const url=new URL(base);
  assert.equal(url.hostname,'127.0.0.1');
  assert(!['31981','31982'].includes(url.port)&&url.port);
  const isCatalogue=u=>u.origin==='https://www.govmap.gov.il'&&u.pathname==='/api/layers-catalog/baseLayers';
  const requests=[],documents=new Set();
  page.on('request',req=>{
    if(isCatalogue(new URL(req.url())))documents.add(lookup.instance(req.frame()));
  });
  const outage=async route=>{
    const req=route.request();
    assert.equal(req.method(),'GET');
    requests.push(new URL(req.url()).searchParams.has('apiToken')?'authenticated':'public');
    await route.fulfill({status:502,contentType:'application/json',body:'{}'});
  };
  await page.route(isCatalogue,outage);
  await go(base);await ready('local');
  assert.deepEqual(requests,['public','authenticated']);
  assert.equal(documents.size,1);
  assert.equal([...documents][0].rejections,2);
  assert.deepEqual([...errors].sort(),[
    '502 public /api/layers-catalog/baseLayers','502 authenticated /api/layers-catalog/baseLayers',
    'Browser exception: HTTP 502','Browser exception: HTTP 502'].sort());
  errors.length=0; // Exactly the two injected responses and matching SDK errors above.
  await map.evaluate(n=>{
    const w=n.contentWindow,view=w.municipalMapState.focus.center;
    w.localRenderer.zoomToXY({...view,level:10,marker:false});
  });
  await page.waitForFunction(()=>document.querySelector('.rh-map').contentWindow.municipalMapState.level===10);
  const before=await state();
  await page.unroute(isCatalogue,outage);
  await page.locator('.rh-provider').click();await ready('govmap');
  const after=await state();
  assert.equal(documents.size,2);
  const doc=[...documents][1];
  assert(doc.images.has(0)&&doc.catalogue.some(r=>r.auth&&r.valid&&r.done&&r.status===200));
  assert.deepEqual(after.shapes,before.shapes);
  assert.equal(after.level,before.level);
  assert(Math.hypot(after.x-before.x,after.y-before.y)<5);
  log('catalogue outage, local zoom, return with matching view and native imagery passed');
};
