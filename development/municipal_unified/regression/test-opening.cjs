// Hold back the actual application graph and the catalogue independently.
// A cold guest can type before either arrives. Never spend a real search.
const {test}=require("node:test");
const assert=require("node:assert/strict");
const {chromium,webkit}=require("playwright");
const {base,guest,ready}=require("./reader-fixture.cjs");

for(const engine of [chromium,webkit]){
  test(engine.name()+" cold home starts the viewer and keeps live search input",async t=>{
    const page=await guest(t,engine,390,844);
    const input=page.locator("#top textarea"),map=page.locator("#near-map");
    let releaseApp,releaseData,viewers=0,queries=0;
    const app=new Promise(resolve=>releaseApp=resolve),data=new Promise(resolve=>releaseData=resolve);
    page.on("request",request=>{
      if(new URL(request.url()).pathname==="/govmap-focus.html")viewers++;
    });
    await page.route("**/reader/app.js*",async route=>{await app;await route.continue();});
    await page.route("**/progress-timeline/reviewed.json",async route=>{await data;await route.continue();});
    await page.route("**/context-api/ask",route=>{
      queries++;
      return route.fulfill({json:{status:"insufficient_evidence",results:[]}});
    });
    try{
      await page.goto(base,{waitUntil:"commit"});
      await page.locator(".street-preview canvas").waitFor();
      assert.ok(await input.isEditable());
      assert.ok(await map.evaluate(frame=>frame.inert));
      await page.waitForFunction(()=>document.querySelector("#near-map").contentWindow.govmap);
      const original=await input.elementHandle();
      const query="מה ידוע על הבנייה?";
      await input.fill(query);
      await input.press("Enter");
      assert.equal(queries,0);
      const edit=engine===webkit;
      if(edit)await input.fill("מעון");
      releaseApp();
      await page.waitForFunction(()=>document.querySelector("#near-map").contentWindow.municipalMapState?.status==="rendered");
      assert.equal(viewers,1);
      assert.equal(queries,0);
      assert.ok(await original.evaluate(el=>el===document.activeElement));
      releaseData();
      await page.locator("#top[data-opening]").waitFor({state:"detached"});
      if(edit){
        await ready(page);
        assert.equal(await input.inputValue(),"מעון");
        assert.ok(await original.evaluate(el=>el===document.activeElement));
      }else await page.locator("#story .ask-state,#story #heading").first().waitFor();
      assert.equal(queries,edit?0:1);
      assert.equal(viewers,1);
      assert.ok(!page.url().includes(encodeURIComponent(query)));
    }finally{releaseApp();releaseData();}
  });
}

test("a place chosen while the viewer script is still downloading reaches GovMap",async t=>{
  const page=await guest(t,chromium,390,844);
  let release;
  const held=new Promise(resolve=>release=resolve);
  await page.route("**/govmap-focus.js*",async route=>{await held;await route.continue();});
  try{
    await page.goto(base,{waitUntil:"domcontentloaded"});
    await page.locator("#near-latest .choice").first().waitFor();
    await page.waitForFunction(()=>!!document.querySelector("#near-map").contentWindow.MunicipalMapFocus);
    await page.locator("#top textarea").fill("יובל");
    await page.locator(".suggestions [data-do=find-zone]").first().click();
    await page.locator("#near-results[aria-busy]").waitFor();
    release();
    await ready(page);
    await page.locator("#near-results .nearby-picks .choice").first().waitFor();
    assert.match(await page.locator("#top [data-clear-area]").innerText(),/יובל/);
  }finally{release();}
});

test("a quick answer cancels the unused viewer and Home starts it again",async t=>{
  const page=await guest(t,webkit,390,844,{provider:{hold:"create"}});
  const map=page.locator("#near-map"),input=page.locator("#top textarea");
  const creating=()=>page.waitForFunction(()=>document.querySelector("#near-map")
    .contentWindow.sdkFixture?.calls.some(c=>c.name==="create"));
  await page.route("**/context-api/ask",route=>route.fulfill({json:{status:"insufficient_evidence",results:[]}}));
  await page.goto(base);
  await creating();
  await page.locator("#near-latest .choice").first().waitFor();
  await input.fill("מה ידוע על הבנייה?");
  await input.press("Enter");
  await page.locator("#story .ask-state").first().waitFor();
  assert.equal(await map.getAttribute("src"),null);
  await page.locator("#top .logo").click();
  await creating();
  await map.evaluate(f=>f.contentWindow.sdkFixture.release());
  await ready(page);
});
