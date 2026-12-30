const {test}=require("node:test");
const assert=require("node:assert/strict");
const {chromium,webkit}=require("playwright");
const {base,guest,ready,layersCleared}=require("./reader-fixture.cjs");

const extra={id:"national-999001",number:"999001",national:true,group:"שכבות בדיקה",
  label_he:"שכבה חדשה עם כותרת ארוכה בעברית לצורך בדיקת תצוגה ברוחב צר",
  aliases:["fixture_new"],govmap_layers:[999001]};
const profiles=[[chromium,1376,832],[webkit,320,640]];
const layer=id=>'#panel [data-national="'+id+'"]';
const camera=page=>page.locator("#near-map").evaluate(f=>{
  const {extent,level,focus}=f.contentWindow.municipalMapState;
  return {extent,level,ring:focus.orientation_ring};
});
async function tools(page){
  await page.locator("#near-search").click();
  await page.locator("#near-find").waitFor();
  await page.locator("#panel .nationalLayers>summary").click();
}
async function dismiss(page){
  await page.locator("#modal-top .close").click();
  await page.locator("#panel").waitFor({state:"hidden"});
}

for(const [engine,width,height] of profiles){
  test(engine.name()+" loading, pan, zoom, pin, brief, list and imagery",async t=>{
    const page=await guest(t,engine,width,height,{provider:{hold:"create"}});
    await page.goto(base,{waitUntil:"domcontentloaded"});
    const frame=page.locator("#near-map");
    await page.waitForFunction(()=>document.querySelector("#near-map")?.contentWindow?.sdkFixture?.calls.length);
    assert.ok(await frame.isHidden(),"map appears interactive before onLoad");
    assert.equal(await page.locator("#near-results").getAttribute("aria-busy"),"true");
    // The approved loading label is on the figure. The footer is for errors.
    assert.ok(await page.locator("#near-figure").evaluate(el=>{
      const label=getComputedStyle(el,"::before");
      return el.clientHeight>0&&label.display!=="none"&&label.visibility==="visible"&&
        !["none","normal",'""'].includes(label.content);
    }));
    assert.ok(await page.locator("#top textarea").isEditable());
    await frame.evaluate(f=>f.contentWindow.sdkFixture.release());
    await ready(page);
    const start=await camera(page);
    const pad=page.frameLocator("#near-map").locator("[role=group][tabindex]");
    await pad.press("ArrowRight");
    assert.ok((await camera(page)).extent.xmin>start.extent.xmin);
    await pad.press("ArrowLeft");
    await pad.press("=");
    const zoomed=await camera(page);
    assert.equal(zoomed.level,start.level+1);
    assert.ok(Math.abs(zoomed.extent.xmax+zoomed.extent.xmin-start.extent.xmax-start.extent.xmin)<1);
    if(width<800)await pad.tap();else await pad.press("Enter");
    const first=page.locator("#near-results:not([aria-busy]) .nearby-picks .choice").first();
    await first.waitFor();await ready(page);
    const pin=await camera(page);
    assert.equal(pin.level,zoomed.level);
    assert.ok(pin.ring.radius_m>0);
    await frame.evaluate(f=>{window.originalMap=f.contentDocument;});
    const key=await first.getAttribute("data-key");
    await first.click();
    await page.locator("#near-layout .brief").waitFor();
    assert.deepEqual(await camera(page),pin);
    assert.ok(await frame.evaluate(f=>f.contentDocument===originalMap));
    assert.doesNotMatch(await page.evaluate(()=>JSON.stringify([history.state,location.href,sessionStorage])),
      /"coordinates"|"mapOrigin"|"vertices"|"orientation_ring"/);
    const briefURL=page.url();
    const title=await page.locator("#near-layout .brief h1").innerText();
    await page.goBack();await first.waitFor();
    assert.equal(await first.getAttribute("data-key"),key);
    assert.deepEqual(await camera(page),pin);
    await page.goForward();await page.locator("#near-layout .brief").waitFor();
    assert.equal(page.url(),briefURL);
    assert.equal(await page.locator("#near-layout .brief h1").innerText(),title);
    assert.ok(await frame.evaluate(f=>f.contentDocument===originalMap));
    assert.deepEqual(await camera(page),pin);
    await page.locator("[data-do=near-list]").click();await first.waitFor();
    assert.equal(await first.getAttribute("data-key"),key);
    assert.ok(await first.evaluate(el=>el===document.activeElement));
    for(const id of [1,0]){
      await page.locator("#near-imagery").click();
      await page.waitForFunction(id=>{
        const s=document.querySelector("#near-map").contentWindow.municipalMapState;
        return s.background===id&&s.status==="rendered";
      },id);
      assert.equal(await page.locator("#near-imagery").getAttribute("aria-pressed"),String(!!id));
      assert.deepEqual(await camera(page),pin);
    }
    await page.locator("#near-clear").click();await ready(page);
    assert.ok(!(await camera(page)).ring);
    assert.ok(await page.locator("#near-results").isHidden());
  });

  test(engine.name()+" every catalogue layer, including a newly registered layer",async t=>{
    const page=await guest(t,engine,width,height,{provider:{ids:{fixture_new:999001}}});
    await page.route("**/map-focus.js*",async route=>{
      const response=await route.fetch();
      const register="\nif(window===top)MunicipalMapFocus.nationalLayers.push("+JSON.stringify(extra)+");";
      await route.fulfill({response,body:await response.text()+register});
    });
    await page.goto(base,{waitUntil:"domcontentloaded"});await ready(page);
    const original=await camera(page);
    await tools(page);
    const rows=await page.evaluate(async()=>{
      const {explorationLayers}=await import("./map.js");
      return explorationLayers(MunicipalMapFocus);
    });
    const numbers=rows.map(r=>r.number);
    assert.ok(numbers.includes(extra.number)&&numbers.includes("17")&&numbers.includes("405"));
    assert.equal(new Set(numbers).size,rows.length,"duplicate layer number");
    const aliases=rows.flatMap(r=>r.aliases.map(a=>a.toLowerCase()));
    assert.equal(new Set(aliases).size,aliases.length,"duplicate alias");
    const controls=page.locator("#panel .nationalChoices [data-national]");
    assert.deepEqual((await controls.evaluateAll(nodes=>nodes.map(n=>n.dataset.national))).sort(),numbers.slice().sort());
    const choices=rows.filter(r=>!r.portal);
    for(const row of rows){
      assert.ok(row.label_he.trim()&&row.group.trim()&&row.aliases.length,row.number);
      assert.deepEqual(row.govmap_layers.map(String),[row.number]);
      if(row.portal){
        const link=page.locator(layer(row.number));
        const url=new URL(await link.getAttribute("href"));
        assert.equal(url.origin,"https://www.govmap.gov.il");
        assert.equal(url.searchParams.get("lay"),row.number);
        assert.equal(await link.getAttribute("aria-pressed"),null);
      }
    }
    // Supply a renderer for every declared embedded alias. This checks the
    // complete menu → SDK → acknowledgement → remove round trip, not coverage
    // or correctness of the external provider's current catalogue.
    await page.locator("#near-map").evaluate((f,rows)=>{
      for(const r of rows)for(const alias of r.aliases)
        f.contentWindow.sdkFixture.ids[alias.toLowerCase()]??=Number(r.number);
    },choices);
    const input=page.locator("#near-find");
    await input.fill(extra.aliases[0].toUpperCase());
    await page.locator(layer(extra.number)).waitFor();
    assert.equal(await page.locator("#panel [data-national]:visible").count(),1);
    await input.fill("");
    await page.locator("#panel .nationalLayers:not([open])>summary").click();
    const overflow=await page.locator("#panel .nationalChoices, #panel [data-national]").evaluateAll(nodes=>
      nodes.filter(el=>!el.clientWidth||el.scrollWidth>el.clientWidth+1||el.scrollHeight>el.clientHeight+1)
        .map(el=>el.dataset.national||el.className));
    assert.deepEqual(overflow,[]);
    for(const row of choices){
      const button=page.locator(layer(row.number));
      assert.equal(await button.getAttribute("aria-pressed"),"false",row.number);
      await button.click();
      await page.locator(layer(row.number)+'[aria-pressed=true][data-status=enabled]').waitFor();
      const active=await page.locator("#near-map").evaluate(f=>f.contentWindow.municipalMapState.layers);
      assert.deepEqual(active,row.aliases,row.number);
      await page.locator('[data-remove-layer="'+row.number+'"]').click();
      await layersCleared(page);
      assert.equal(await button.getAttribute("aria-pressed"),"false",row.number);
      assert.equal(await button.getAttribute("data-status"),"off",row.number);
    }
    await dismiss(page);
    assert.deepEqual(await camera(page),original);
    t.diagnostic(choices.length+" embedded layers, "+(rows.length-choices.length)+" portal links");
  });

  test(engine.name()+" partial layer warning, recovery, preference and clear",async t=>{
    const page=await guest(t,engine,width,height,{provider:{ids:{bus_stops:20}}});
    await page.goto(base,{waitUntil:"domcontentloaded"});await ready(page);
    await tools(page);
    await page.locator("#near-map").evaluate(f=>f.contentWindow.sdkFixture.options.missing=["ravkav"]);
    await page.locator('[data-preset="20,405"]').click();
    await page.locator(layer("405")+"[data-status=unavailable]").waitFor();
    assert.equal(await page.locator(layer("20")).getAttribute("data-status"),"enabled");
    assert.equal(await page.locator("#near-search").getAttribute("data-count"),"!");
    const retry=page.locator("#panel [data-retry-layers]");
    assert.ok(await retry.isVisible());
    assert.ok(await retry.evaluate(el=>el.previousElementSibling.textContent.includes(
      document.querySelector('[data-national="405"]').firstChild.textContent)));
    await page.locator("#near-map").evaluate(f=>f.contentWindow.sdkFixture.options.missing=[]);
    await retry.click();
    await page.locator(layer("405")+"[data-status=enabled]").waitFor();
    assert.ok(await retry.isHidden());
    assert.equal(await page.locator("#near-search").getAttribute("data-count"),"2");
    await page.locator("[data-save-national]").click();
    await page.reload({waitUntil:"domcontentloaded"});await ready(page);
    assert.equal(await page.locator("#near-search").getAttribute("data-count"),null);
    await tools(page);await page.locator("[data-apply-national]").click();
    await page.locator(layer("405")+"[data-status=enabled]").waitFor();
    assert.equal(await page.locator(layer("20")).getAttribute("aria-pressed"),"true");
    await page.locator("[data-restore-national]").click();
    await page.locator("#near-selected").waitFor({state:"hidden"});
    await layersCleared(page);
    const last=await page.locator("#near-map").evaluate(f=>f.contentWindow.sdkFixture.calls.findLast(c=>c.name==="visible"));
    assert.deepEqual(last.params,{on:[],off:["bus_stops","ravkav"]});
  });

  test(engine.name()+" missing geography keeps the Reader usable and retry restores the map",async t=>{
    const page=await guest(t,engine,width,height);
    await page.route("**/context-api/resident-geography?*",route=>route.fulfill({status:503}),{times:1});
    await page.goto(base,{waitUntil:"domcontentloaded"});
    const retry=page.locator("#near-retry");
    await retry.waitFor();
    assert.ok(await page.locator("#near-status[role=status]").isVisible());
    assert.ok(await page.locator("#top textarea").isEditable());
    assert.equal(await page.locator("#near-results").getAttribute("aria-busy"),null);
    assert.ok(await page.locator("#near-figure .mapfoot").evaluate(el=>el.scrollWidth<=el.clientWidth+1));
    await Promise.all([page.waitForEvent("domcontentloaded"),retry.click()]);
    await ready(page);
    assert.ok(await retry.isHidden());
    assert.equal(page.url(),base);
  });

  test(engine.name()+" switch to local streets and back without losing the selected pin",async t=>{
    const page=await guest(t,engine,width,height);
    await page.goto(base,{waitUntil:"domcontentloaded"});await ready(page);
    const pad=page.frameLocator("#near-map").locator("[role=group][tabindex]");
    await pad.press("Enter");
    await page.locator("#near-results:not([aria-busy]) .pin-range").waitFor();await ready(page);
    const before=await camera(page);
    const historyLength=await page.evaluate(()=>history.length);
    for(const provider of ["local","govmap"]){
      await page.locator("#near-info").click();
      await page.locator("#near-map-switch").click();
      await ready(page,provider);
      const current=await camera(page);
      assert.deepEqual(current.ring,before.ring);
      assert.equal(current.level,before.level);
      for(const k of ["x","y"]){
        const center=e=>(e[k+"min"]+e[k+"max"])/2;
        assert.ok(Math.abs(center(current.extent)-center(before.extent))<1,"camera "+k);
      }
      assert.equal(await page.evaluate(()=>history.length),historyLength,"extra Back step");
      assert.equal(await page.locator("#near-imagery").isVisible(),provider==="govmap");
      assert.equal(await page.locator("#near-map").getAttribute("data-provider"),provider);
    }
  });
}
