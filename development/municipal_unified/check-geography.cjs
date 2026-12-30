// NODE_PATH="$(npm root -g)" node check-geography.cjs
// Unified UI only. Exercise a genuine SDK recovery and geometry in metres.
const assert=require("node:assert/strict");
const {chromium,webkit}=require("playwright");
const fs=require("node:fs");
const base="http://127.0.0.1:31990/";
const sdk="**/govmap/api/govmap.api.js";
const slowDownload=()=>new Promise(done=>setTimeout(done,5700));
const waitForMap=(page,id,provider)=>page.waitForFunction(({id,provider})=>{
  const f=document.getElementById(id),state=f?.contentWindow?.municipalMapState;
  return f?.style.visibility!=="hidden"&&state?.status==="rendered"&&state.provider===provider;
},{id,provider});

// Two interrupted downloads exhaust automatic recovery. Keep this outage
// separate so even one local request still fails the main geography journey.
async function checkOutage(browser,options){
  const page=await browser.newPage(options);
  page.setDefaultTimeout(25000);
  let attempts=0,configs=0;
  const errors=[];
  page.on("pageerror",e=>errors.push(e.message));
  page.on("request",r=>{
    if(new URL(r.url()).pathname==="/context-api/map-config")configs++;
    if(r.url().includes("/context-api/ask"))errors.push("Unexpected question request");
  });
  await page.route(sdk,async r=>{
    if(++attempts<=2)return r.abort("failed");
    if(attempts===3)await slowDownload();
    await r.continue();
  });
  await page.goto(base,{waitUntil:"domcontentloaded"});
  await waitForMap(page,"near-map","local");
  assert.deepEqual([attempts,configs],[2,1]);
  await page.locator("#near-info").click();
  await page.locator("#near-map-switch").click();
  await waitForMap(page,"near-map","govmap");
  assert.equal(attempts,3);
  assert.deepEqual(errors,[]);
  await page.close();
  console.log("Two SDK failures, local map and delayed Return to GovMap passed");
}
async function check(engine,mobile){
 const browser=await engine.launch();
 try{
  const options={viewport:mobile?{width:390,height:844}:{width:1440,height:900},
    locale:"he-IL",isMobile:mobile,hasTouch:mobile,reducedMotion:"reduce"};
  if(!mobile)await checkOutage(browser,options);
  const p=await browser.newPage(options);
  p.setDefaultTimeout(25000);
  const errors=[],local=[],requests=[];
  p.on("pageerror",e=>{errors.push(e.message);console.error(e.stack);});
  p.on("request",r=>{
    if(/mode=local|\/local-osm.json|\/local-map.js/.test(r.url()))local.push(r.url());
    if(r.url().includes("/context-api/ask"))requests.push(r.url());
  });
  const get=s=>p.locator(s).first(),click=s=>get(s).click();
  const snap=async id=>{
    console.log(engine.name(),id);
    if(process.env.OUT)await p.screenshot({path:process.env.OUT+"/"+engine.name()+"-"+id+".png"});
    assert.ok(await p.evaluate(()=>document.documentElement.scrollWidth<=innerWidth+1),id);
  };
  let attempts=0;
  if(!mobile)await p.route(sdk,async r=>{
    if(++attempts===1)return r.abort("failed");
    if(attempts===2)await slowDownload();
    await r.continue();
  });
  const rendered=(id="map")=>waitForMap(p,id,"govmap");
  await p.goto(base,{waitUntil:"domcontentloaded"});
  await rendered("near-map");
  if(!mobile)assert.equal(attempts,2);
  console.log(engine.name(),"GovMap loaded",attempts);
  const tap=async(x,y)=>{
    const b=await get("#near-map").boundingBox();
    await p.mouse.click(b.x+x*b.width,b.y+y*b.height);
    await p.waitForTimeout(450);
    await rendered("near-map");
    await get("#near-results:not([aria-busy])").waitFor();
  };
  const mode=async name=>{await click("#near-search");await click('[data-relation="'+name+'"]');};
  await tap(.5,.5);
  await click(".all-nearby summary");
  await get(".result-types").waitFor();
  const counts=()=>p.locator("#near-results .result-types b").allTextContents();
  const before=await counts();
  await click("#near-search");await snap("tools");
  await click('[data-relation="intersects"]');
  await get("#near-results:not([aria-busy]) .result-types").waitFor({state:"attached"});
  if(await get(".all-nearby:not([open])").count())await click(".all-nearby summary");
  await get(".result-types").waitFor();
  const after=await counts();
  console.log(engine.name(),"within",before,"intersecting",after);
  assert.ok(+after[0]>=+before[0]&&+after[2]>=+before[2]);
  await click('.result-types [data-id="places"]');
  const boundary=get('.near-item:has([data-near="boundary"])');
  await boundary.locator('summary').click();
  await boundary.locator('[data-near="boundary"]').click();
  await get("#near-results:not([aria-busy])").waitFor();
  assert.equal(await get("#reader-home").getAttribute("data-relation"),"boundary");
  await snap("boundary");
  await mode("contains");await get("#near-results:not([aria-busy])").waitFor();
  await snap("contains");
  for(const kind of ["route","polygon"]){
    await mode(kind);await rendered("near-map");
    await tap(.38,.43);await tap(.66,.48);
    if(kind==="polygon")await tap(.48,.7);
    await click("#near-finish");
    await get("#near-results:not([aria-busy]) .result-types").waitFor();
    await rendered("near-map");
    await snap(kind);
    assert.ok(await get("#near-map").evaluate((f,kind)=>f.contentWindow.municipalMapState.focus.shapes
      .some(s=>s.type===(kind==="polygon"?"polygon":"line")&&s.color==="#6854ac"),kind));
    assert.ok(await p.evaluate(()=>!JSON.stringify([history.state,sessionStorage,localStorage,location.href]).includes("vertices")));
    await click("#near-clear");await rendered("near-map");
  }
  const issue="katzrin/district12-lot-166";
  const visit=async fields=>{
    await p.goto(base+"?"+new URLSearchParams({...fields,map:1}),{waitUntil:"domcontentloaded"});
    await rendered();
  };
  const state=()=>get("#map").evaluate(f=>{
    const s=f.contentWindow.municipalMapState;
    return {key:s.focus.camera_key,layers:s.layer_statuses,background:s.background,
      sites:s.focus.shapes.flatMap(x=>x.site_ids||[]),types:s.focus.shapes.map(s=>s.style_key)};
  });
  const other="katzrin/district12-lot-165";
  await visit({project:other,layer:2,at:other+"#homes-permit"});
  assert.deepEqual((await state()).sites,["kz-parcel-201054-145"]);
  // This early approval covers more parcels than the available geometry.
  const incomplete="katzrin/district12-lot-504";
  await visit({project:incomplete,layer:2,at:incomplete+"#start504"});
  assert.deepEqual((await state()).sites,[]);
  await click("#map-compare");await click("[data-project-map]");
  await rendered();
  assert.ok((await state()).key.includes("/context/"));
  assert.match(await get("#map-warning").innerText(),/אין מיקום מאומת/);
  await click("#limits button");await get("#panel a[href*='/corpus-source/']").waitFor();
  await click("#panel .close");await snap("context");
  await click("#map-compare");await rendered();
  assert.deepEqual((await state()).sites,[]);
  await visit({project:issue,layer:2,at:issue+"#works-permit"});
  assert.ok((await state()).sites.includes("kz-parcel-201054-146"));
  await click("#top .share");
  await get("#share img").waitFor();
  await get("#share .capture-local").waitFor();
  assert.deepEqual(local,[]);
  await click("#share .close");
  await click("#map-compare");
  await click('[data-stage$="#homes-registry"]');
  await get('#map-warning').filter({hasText:"33"}).waitFor();
  await rendered();
  assert.ok((await state()).key.endsWith("#homes-registry"));
  await p.goBack();await rendered();assert.ok((await state()).key.endsWith("#works-permit"));
  await click("#map-compare");await click('[data-related-map="kz-d12-two-carparks"]');
  await rendered();assert.ok((await state()).sites.includes("d12-cell-381"));
  await click("#map-compare");await click('[data-year="42"]');
  await p.waitForFunction(()=>document.getElementById("map").contentWindow.municipalMapState?.background===42);
  await rendered();await p.waitForTimeout(1100);await snap("archive");
  await click("#comparison-status button");await rendered();
  await visit({"service-question":"katzrin/library-family-hours"});
  assert.deepEqual((await state()).sites,["library-map"]);
  await click("#map-compare");
  const pharmacy=get('#panel[open] a[href*="253177"]:visible');
  await pharmacy.waitFor();
  const direct=new URL(await pharmacy.getAttribute("href"));
  assert.equal(direct.origin,"https://www.govmap.gov.il");
  assert.equal(direct.searchParams.get("lay"),"253177");
  await click("#panel .close");
  await visit({"service-question":"katzrin/library-from-home"});
  assert.deepEqual((await state()).sites,[]);
  await visit({"service-question":"katzrin/service-water"});
  await click("#map-compare");await click('[data-overlay="229423"]');await rendered();
  await p.waitForFunction(()=>document.getElementById("map").contentWindow.municipalMapState?.layer_statuses
    .some(r=>r.alias.toLowerCase()==="taagidim_maim"&&r.status!=="loading"));
  console.log("water",await state());
  await snap("water");
  await visit({finance:"gamla"});await click("#map-compare");
  await click('[data-related-map="kz-gamla-transfer"]');await rendered();
  assert.deepEqual((await state()).sites.sort(),["henArea","kz-poi-125295"]);
  await visit({project:"katzrin/promenades"});await click("#map-compare");
  assert.equal(await p.locator("[data-stage]").count(),4);
  await click('[data-related-map="daliyot-street-position"]');await rendered();
  assert.deepEqual((await state()).sites,["bike-map"]);
  await visit({"question":"katzrin/trade:plots"});
  assert.ok(!(await state()).sites.includes("cell-220-0511089-6759"));
  await click("#map-compare");await click('[data-related-map="kz-park-overlap"]');await rendered();
  await click("#map-compare");await click('[data-overlap="layers-6759-50"]');
  await click("#panel .close");
  await p.waitForFunction(()=>document.getElementById("map").contentWindow.municipalMapState?.focus?.shapes
    .some(s=>s.style_key==="intersection-layers-6759-50"));
  await rendered();
  assert.ok((await state()).types.includes("intersection-layers-6759-50"));
  await snap("overlap");
  assert.deepEqual(errors,[]);assert.deepEqual(local,[]);assert.deepEqual(requests,[]);
  console.log(engine.name(),"unified map flows passed");
 }finally{await browser.close();}
}
(async()=>{for(const engine of [chromium,webkit])await check(engine,engine===webkit);})()
.catch(e=>{console.error(e);process.exitCode=1;});
