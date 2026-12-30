// NODE_PATH="$(npm root -g)" node --test regression/test-nearby.cjs
const {test}=require("node:test");
const assert=require("node:assert/strict");
const {chromium,webkit}=require("playwright");
const {base,guest,ready}=require("./reader-fixture.cjs");

const view=page=>page.locator("#near-map").evaluate(f=>{
  const {level,extent:e,focus}=f.contentWindow.municipalMapState;
  return {level,x:(e.xmin+e.xmax)/2,y:(e.ymin+e.ymax)/2,
    sx:(e.xmax-e.xmin)/f.clientWidth,sy:(e.ymax-e.ymin)/f.clientHeight,
    ring:focus.orientation_ring};
});

test("phone can place a pin before the directory arrives",async t=>{
  const page=await guest(t,webkit,390,844);
  let release;
  const pending=new Promise(resolve=>release=resolve);
  await page.route("**/context-api/resident-geography?research=1&progress_preview=1",async route=>{
    const response=await route.fetch();
    await pending;
    await route.fulfill({response});
  });
  try{
    await page.goto(base,{waitUntil:"domcontentloaded"});
    const frame=page.locator("#near-map");
    await frame.waitFor();
    await page.waitForFunction(()=>document.querySelector("#near-map").contentWindow.municipalMapState?.status==="rendered");
    assert.ok(await page.locator("#near-search").isDisabled());
    await page.frameLocator("#near-map").locator("[role=group][tabindex]").press("Enter");
    await page.locator("#near-results[aria-busy] .loading").waitFor();
    const early=await view(page);
    assert.ok(early.ring);
    release();
    await page.locator("#near-results .nearby-picks .choice").first().waitFor();
    await ready(page);
    assert.deepEqual((await view(page)).ring,early.ring);
    assert.ok(await page.locator("#near-search").isEnabled());
  }finally{release();}
});

for(const [engine,width,height] of [[webkit,390,844],[chromium,1280,770]]){
  test(engine.name()+" expanded map keeps the ground scale and the pin radius",async t=>{
    const page=await guest(t,engine,width,height);
    await page.goto(base,{waitUntil:"domcontentloaded"});await ready(page);
    const start=await view(page),frame=page.locator("#near-map");
    if(width===390){
      // Both native controls must receive touches through the gesture surface.
      assert.ok(await frame.evaluate(f=>[48,104].every(bottom=>
        !f.contentDocument.elementFromPoint(f.clientWidth-36,f.clientHeight-bottom).matches("[role=group][tabindex]"))));
    }
    await page.locator("#near-expand").click();
    const b=await frame.boundingBox(),x=Math.round(b.x+b.width*.32),y=Math.round(b.y+b.height*.35);
    if(width===390)await page.touchscreen.tap(x,y);else await page.mouse.click(x,y);
    await page.locator(".pin-range").first().waitFor();await ready(page);
    const pin=await view(page);
    assert.equal(pin.level,start.level);
    assert.ok(Math.abs(pin.ring.x-start.x-(x-b.x-b.width/2)*start.sx)<2*start.sx);
    assert.ok(Math.abs(pin.ring.y-start.y+(y-b.y-b.height/2)*start.sy)<2*start.sy);
    const box=await frame.boundingBox(),a=box.x+box.width*.61,c=box.y+box.height*.9;
    if(width===390)await page.touchscreen.tap(a,c);else await page.mouse.click(a,c);
    await page.waitForFunction(x=>document.querySelector("#near-map").contentWindow
      .municipalMapState.focus.orientation_ring?.x>x,pin.ring.x);
    assert.equal((await view(page)).ring.radius_m,pin.ring.radius_m);
  });
}

test("native imagery, place search and paged findings survive map navigation",async t=>{
  const page=await guest(t,chromium,1280,770);
  await page.goto(base,{waitUntil:"domcontentloaded"});await ready(page);
  const frame=page.locator("#near-map");
  await frame.evaluate(f=>f.contentWindow.govmap.setBackground(1));
  await page.locator('#near-imagery[aria-pressed="true"]').click();
  await page.waitForFunction(()=>document.querySelector("#near-map").contentWindow.municipalMapState.background===0);
  await page.locator("#near-search").click();
  for(const phrase of ['בית ספר גמלא','בית הספר גמלא','בי"ס גמלא']){
    await page.locator("#near-find").fill(phrase);
    assert.equal(await page.locator("#panel .placeList button:visible").first().getAttribute("data-place-id"),"schools-560");
    assert.equal(await page.locator('#panel .placeList [data-stop-code="54410"]').count(),0);
  }
  await page.locator("#near-find").fill("גמלא");
  assert.ok(await page.locator('#panel .placeList [data-stop-code="54410"]').isVisible());
  await page.locator("#modal-top .close").click();
  const b=await frame.boundingBox();
  await page.mouse.click(b.x+b.width*.32,b.y+b.height*.46);
  const next=page.locator("#near-results .result-nav:visible button:last-child");
  await next.click();await next.click();
  const first=page.locator("#near-results .nearby-picks .choice:visible").first();
  const key=await first.getAttribute("data-key");
  await first.evaluate(e=>window.previousRow=e);
  await page.frameLocator("#near-map").locator("[role=group][tabindex]").press("=");
  await page.waitForFunction(()=>!window.previousRow.isConnected);
  assert.equal(await first.getAttribute("data-key"),key);
  const zoomed=await view(page);
  await page.locator("#top [data-do=new]").click();await ready(page);
  await page.locator("#top [data-do=pick]").first().click();await ready(page);
  assert.equal(await first.getAttribute("data-key"),key);
  assert.deepEqual(await view(page),zoomed);
});

test("moving a phone pin near the edge keeps the circle visible at the same scale",async t=>{
  const page=await guest(t,webkit,390,844);
  await page.goto(base,{waitUntil:"domcontentloaded"});
  await ready(page);
  const frame=page.locator("#near-map");
  const tap=async(x,y)=>{
    const box=await frame.boundingBox();
    await frame.tap({position:{x:x*box.width,y:y*box.height}});
    await page.locator("#near-results:not([aria-busy]) .result-types").first().waitFor({state:"attached"});
    await ready(page);
  };
  await tap(.44,.52);
  const first=await view(page);
  await page.locator("#near-stories").click();
  await page.locator("#near-results:not([aria-busy]) .study-controls").waitFor({state:"attached"});
  await tap(.10,.52);
  const moved=await view(page);
  assert.equal(moved.level,first.level);
  assert.equal(moved.ring.radius_m,first.ring.radius_m);
  assert.ok(moved.ring.x<first.ring.x);
  const margin=await frame.evaluate(f=>{
    const {extent:e,focus:{orientation_ring:{x,y}}}=f.contentWindow.municipalMapState;
    return Math.min(x-e.xmin,e.xmax-x,y-e.ymin,e.ymax-y);
  });
  assert.ok(margin>moved.ring.radius_m,"the camera must make room for the unchanged circle");
});
