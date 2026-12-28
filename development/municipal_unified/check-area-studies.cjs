// Run with NODE_PATH="$(npm root -g)" node check-area-studies.cjs against the unified preview.
// The maps and sources are real. Only the optional geocoding responses are simulated.
const assert=require("node:assert/strict");
const {chromium,webkit}=require("playwright");
const base="http://127.0.0.1:31990/";
async function check(engine,width,height){
  const mobile=engine===webkit;
  const b=await engine.launch();
  try{
    const p=await b.newPage({viewport:{width,height},locale:"he-IL",isMobile:mobile,
      hasTouch:mobile,reducedMotion:"reduce"});
    p.setDefaultTimeout(45000);
    const errors=[],unexpected=[];
    p.on("pageerror",e=>{errors.push(e.message);console.error(e.stack);});
    p.on("request",r=>{
      if(/mode=local|\/local-osm\.json|\/local-map\.js|\/context-api\/ask/.test(r.url()))unexpected.push(r.url());
    });
    const get=s=>p.locator(s).first(),click=s=>get(s).click();
    const visit=async params=>{
      await p.goto(params?base+"?"+new URLSearchParams({...params,map:1}):base,{waitUntil:"domcontentloaded"});
      await rendered(params?"map":"near-map");
    };
    const rendered=id=>p.waitForFunction(id=>{
      const f=document.getElementById(id),s=f?.contentWindow?.municipalMapState;
      return f?.style.visibility!=="hidden"&&s?.status==="rendered"&&s.provider==="govmap";
    },id);
    const state=(id="near-map")=>get("#"+id).evaluate(f=>{
      const {focus,level}=f.contentWindow.municipalMapState;
      return {sites:focus.shapes.flatMap(x=>x.site_ids||[]),colors:focus.shapes.map(x=>x.comparison_color).filter(Boolean),
        level,center:focus.center,key:focus.camera_key,shapes:focus.shapes.map(s=>s.type)};
    });
    const ready=async()=>{
      await get("#near-results:not([aria-busy]) #area-view").waitFor({state:"attached"});
      if(await get(".study-filters:not([open])").count())await click(".study-filters summary");
      await get("#area-view").waitFor();
      await rendered("near-map");
    };
    const select=async(name,value)=>{
      await get("#area-"+name).selectOption(value);
      await ready();
      assert.equal(await get("#area-"+name).inputValue(),value);
    };
    const summary=()=>get("#near-results h2").innerText();
    const snap=async name=>{
      const size=await p.evaluate(()=>[document.documentElement.scrollWidth,innerWidth]);
      assert.ok(size[0]<=size[1]+1,name+" viewport "+size);
      if(!mobile&&await get("#near-results").isVisible())
        assert.ok(await get("#near-results").evaluate(r=>r.scrollHeight<=r.clientHeight+1),name+" panel overflow");
      if(process.env.OUT){
        await p.waitForTimeout(400);
        await p.screenshot({path:process.env.OUT+"/"+width+"-"+name+".png"});
      }
    };
    await visit();
    const camera=()=>get("#near-map").evaluate(f=>{
      const {level,extent}=f.contentWindow.municipalMapState;
      return {level,extent};
    });
    const townView=await camera();
    await get("#near-map").evaluate(f=>{
      const initial=f.getBoundingClientRect();
      f.resized=false;
      f.watchSize=new ResizeObserver(()=>{
        const r=f.getBoundingClientRect();
        if(r.width!==initial.width||r.height!==initial.height)f.resized=true;
      });
      f.watchSize.observe(f);
    });
    await click("#near-stories");await ready();
    assert.equal(await get("#near-map").evaluate(f=>{f.watchSize.disconnect();return f.resized;}),false,
      "opening findings must not resize the map even while loading");
    assert.deepEqual(await camera(),townView,"town findings must not move the map");
    assert.equal(await p.locator("#area-region optgroup option").count(),32);
    assert.equal(await p.locator("#area-region option:has-text('גבול חלקי')").count(),4);
    assert.match(await summary(),/143.*414/);
    await snap("changes");
    // A Batra polygon touches district 11 at one vertex. The raw bounds
    // differ from the published coordinate by a fraction of a micrometre.
    await select("region","zone-24424");
    assert.match(await summary(),/66 שלבים/);
    await select("region","zone-24425");
    assert.match(await get("#near-results .check").innerText(),/חלקי/);
    await select("region","plan-תמל/ 1032");
    await select("filter","permit");
    assert.match(await summary(),/41.*57/);
    await select("topic","planning");await select("year","2026");
    await snap("permits-filtered");
    await select("year","");await select("topic","");
    await click('[data-near="later"]');await ready();
    assert.match(await get(".study-pages").innerText(),/7–12/);
    await click('[data-near="earlier"]');await ready();
    await click("[data-locate]");
    await get('#near-results:not([aria-busy]) .study-detail').waitFor();
    const project=await get("[data-study-stage]").getAttribute("data-id");
    await click("[data-study-stage]");await rendered("map");
    const route=new URL(p.url());
    assert.equal(route.searchParams.get("project"),project);
    assert.ok(route.searchParams.get("at").startsWith(project+"#"));
    assert.ok((await state("map")).sites.length);
    await p.goBack();await ready();
    assert.equal(await get("#area-filter").inputValue(),"permit");
    await select("region","municipality-katzrin");
    assert.equal(await get("#top .strip .tab.selected [data-do=pick]").getAttribute("title"),"קצרין");
    await select("view","district");assert.match(await summary(),/^258 /);
    await select("filter","cells");
    assert.ok((await state()).sites.length);
    await snap("planning");
    if(width===320){
      assert.deepEqual(errors,[]);assert.deepEqual(unexpected,[]);
      console.log(width,"narrow layout, filtering, navigation and planning passed");
      return;
    }
    await select("view","environment");assert.match(await summary(),/^24 /);
    await select("filter","govmap_soil");
    assert.equal(await p.locator("#near-results .study-layers").count(),0);
    await snap("environment");
    // Additional national layers remain accessible in the map's layer menu.
    await click("#near-search");
    await click("#panel .nationalLayers>summary");
    await get('#panel .nationalLayers a[href*="227366"]').waitFor();
    await click('#panel [data-national="53"]');
    await p.waitForFunction(()=>document.getElementById("near-map").contentWindow.municipalMapState.layer_statuses
      .some(r=>r.alias.toLowerCase()==="water_flow"&&r.status==="enabled"));
    await get('#panel [data-national="53"][aria-pressed="true"]').waitFor();
    await click('#panel [data-national="53"]');
    await click("#modal-top .close");await ready();
    await select("view","money");assert.match(await summary(),/8.*42/);
    await select("filter","case");
    assert.equal(await p.locator("[data-study-row][data-locate]").count(),3);
    await click("[data-locate]");
    await get("#near-results:not([aria-busy]) .study-detail").waitFor();
    assert.match(await get("[data-study-row]").innerText(),/600,000/);
    await snap("budget");
    await click('[data-near="study-back"]');await ready();
    await click('[data-near="later"]');await ready();
    assert.equal(await p.locator("[data-study-row]").count(),2);
    assert.deepEqual((await state()).sites,[]);
    await select("view","access");assert.match(await summary(),/^162 /);
    await select("filter","transport");assert.match(await summary(),/^45 /);
    const overview=await state();
    await click("[data-locate]");
    await get('#near-results:not([aria-busy]) .study-detail').waitFor();
    await click("[data-study-row] .stopDirections summary");
    assert.ok((await get(".stopDirections").innerText()).length>30);
    await snap("bus");
    assert.equal(await p.locator('[data-near="isolate"]').count(),0);
    const one=await state();
    assert.equal(one.sites.length,1);assert.ok(one.level>overview.level);
    const frame=get("#near-map");
    const position=await frame.evaluate(f=>{
      const {extent:e,focus:{center}}=f.contentWindow.municipalMapState;
      return {x:f.clientWidth*(center.x-e.xmin)/(e.xmax-e.xmin),y:f.clientHeight*(e.ymax-center.y)/(e.ymax-e.ymin)};
    });
    if(mobile)await frame.tap({position});else await frame.click({position});
    await p.waitForTimeout(450);
    assert.deepEqual((await state()).sites,one.sites);
    assert.equal(await get("#area-filter").inputValue(),"transport");
    assert.ok(await get(".study-detail").isVisible());
    await click('[data-near="study-back"]');await ready();
    assert.deepEqual((await state()).sites,overview.sites);
    await select("filter","addresses");
    assert.match(await summary(),/^4 /);
    assert.ok((await state()).sites.includes("address|ADDR|53851699"));
    await click('[data-locate]:has-text("דליות 6")');
    await get('#near-results:not([aria-busy]) .study-detail').waitFor();
    await snap("services");
    await click('#top .share');await get("#share img").waitFor();
    assert.equal(await p.locator("#share button.link").count(),0);
    const shared=await get("#share img").getAttribute("alt");
    assert.ok(shared.includes("כתובות שירותים")&&shared.includes("תחבורה וגישה לשירותים"),shared);
    await click("#share .close");
    console.log(width,"areas, dated stages, sources, GovMap layer, budgets, services and buses passed");
    const openStage=async(project,stage,compare)=>visit({project,layer:2,at:project+"#"+stage,
      ...compare&&{compare:project+"#"+compare}});
    const lot="katzrin/district12-lot-165",lot504="katzrin/district12-lot-504";
    await openStage(lot,"homes-permit");
    assert.deepEqual((await state("map")).sites,["kz-parcel-201054-145"]);
    await click("#limits button");
    const source=await get('#panel a[href*="/corpus-source/"]').getAttribute("href");
    const res=await p.request.get(source);
    assert.ok(res.ok());assert.equal((await res.body()).subarray(0,4).toString(),"%PDF");
    await click("#panel .close");
    await openStage(lot504,"start504");assert.deepEqual((await state("map")).sites,[]);
    await click("#map-compare");await click("[data-project-map]");await rendered("map");
    assert.ok((await state("map")).key.includes("/context/"));
    assert.match(await get("#map-warning").innerText(),/אין מיקום מאומת/);
    await click("#map-compare");await rendered("map");
    assert.deepEqual((await state("map")).sites,[]);
    await openStage(lot504,"start504","a504");
    const partial=await state("map");
    assert.equal(partial.sites.length,1);
    assert.match(await get("#map-warning").innerText(),/רק לשלב/);
    await snap("partial");
    await openStage("katzrin/district12-lot-166","homes-registry","works-permit");
    assert.equal((await state("map")).sites.length,1);
    assert.match(await get("#map-warning").innerText(),/אותם סימונים/);
    const projectId="katzrin/public-core",first=projectId+"#plan-education",last=projectId+"#plan-terminal";
    await visit({project:projectId,layer:2});await click("#map-compare");
    await get("#compare-from").selectOption(first);await get("#compare-to").selectOption(first);
    assert.ok(await get("#compare-stages").isDisabled());
    await get("#compare-to").selectOption(last);await click("#compare-stages");
    await get("#comparison-status button").waitFor();await rendered("map");
    assert.equal(new URL(p.url()).searchParams.get("compare"),first);
    assert.equal(new URL(p.url()).searchParams.get("at"),last);
    const pair=await state("map");
    assert.deepEqual(pair.colors.sort(),["#277284","#277284","#645089"]);
    assert.deepEqual(pair.sites.sort(),["kz-core-399","kz-core-400","kz-core-413"]);
    await snap("comparison");
    await click("#limits button");
    assert.equal(await p.locator('#panel a[href*="/corpus-source/"]').count(),2);
    await snap("comparison-sources");await click("#panel .close");
    await click("#top .share");await get("#share img").waitFor();
    const description=await get("#share img").getAttribute("alt");
    assert.ok(description.includes("קריית החינוך")&&description.includes("למסוף"),description);
    await get("#share .capture-local").waitFor();
    await click("#share .close");
    await p.reload({waitUntil:"domcontentloaded"});await rendered("map");
    assert.equal((await state("map")).key,pair.key);
    await click("#comparison-status button");await rendered("map");
    assert.equal(new URL(p.url()).searchParams.get("compare"),null);
    await p.goBack();await rendered("map");
    assert.equal((await state("map")).key,pair.key);
    await visit({project:projectId,layer:2,at:last,compare:lot+"#homes-permit"});
    assert.equal(await get("#comparison-status").isVisible(),false);
    await visit({question:"katzrin/trade:errands"});
    assert.deepEqual((await state("map")).sites.sort(),["address|ADDR|53851699","address|ADDR|72912800"]);
    await snap("services-map");
    await visit({question:"katzrin/trade:pharmacy-shopping"});
    assert.deepEqual((await state("map")).sites,[]);
    await visit({finance:"gamla"});
    assert.equal((await state("map")).sites.length,2);
    await click("#limits button");
    assert.ok(await p.locator('#panel a[href*="/corpus-source/"]').count()>=2);
    await click("#panel .close");
    await visit({finance:"emergency"});
    assert.ok(!(await state("map")).sites.some(x=>x!=="municipality-katzrin"));
    await visit();
    const input=get("#top textarea"),lookup='.place-hit:has-text("GovMap")';
    await input.fill("דליות 6");
    await get('.place-hit:has-text("בנק לאומי")').waitFor();
    // Verify that partial results, late replies and points outside the
    // supported bounds never silently move the resident's pin.
    await p.evaluate(()=>{
      window.calls=[];
      document.getElementById("near-map").contentWindow.govmap.geocode=({keyword})=>{
        window.calls.push(keyword);
        const hit={ResultCode:1,X:264807.931,Y:766563.593};
        if(keyword.includes(" 2 "))return Promise.resolve({...hit,ResultCode:2});
        if(keyword.includes(" 3 "))return Promise.resolve({...hit,X:0});
        if(keyword.includes(" 4 "))return new Promise(done=>{window.late=()=>done(hit);});
        return Promise.resolve({data:hit});
      };
    });
    for(const number of [2,3]){
      await input.fill("דליות "+number);
      await get(lookup).waitFor();
      assert.equal(await p.evaluate(()=>window.calls.length),number-2);
      await click(lookup);
      await get('.place-hits a[href="https://www.govmap.gov.il/"]').waitFor();
      assert.ok(!await get("#near-results").isVisible());
    }
    await input.fill("דליות 4");await click(lookup);
    await p.waitForFunction(()=>!!window.late);
    await input.fill("דליות 6");await p.evaluate(()=>window.late());
    await get('.place-hit:has-text("בנק לאומי")').waitFor();
    await click(lookup);await click('.place-hit:has-text("דליות 6 · קצרין")');
    await click(".all-nearby summary");
    await get(".result-types").waitFor();await rendered("near-map");
    assert.ok(Math.abs((await state()).center.x-264807.931)<1);
    assert.ok(await p.evaluate(()=>!JSON.stringify([history.state,localStorage,sessionStorage,location.href]).includes("264807.931")));
    console.log(width,"permit, incomplete parcel, date comparison, sharing, service address and simulated geocoding passed");
    assert.deepEqual(errors,[]);assert.deepEqual(unexpected,[]);
    const toggle=async()=>{
      await click("#near-info");
      await click("#near-map-switch");
    };
    await toggle();
    await p.waitForFunction(()=>{
      const s=document.getElementById("near-map").contentWindow.municipalMapState;
      return s?.status==="rendered"&&s.provider==="local";
    });
    assert.ok(unexpected.length&&unexpected.every(url=>/mode=local|local-map\.js|local-osm\.json/.test(url)));
    await toggle();await rendered("near-map");
    assert.ok(Math.abs((await state()).center.x-264807.931)<1);
    assert.deepEqual(errors,[]);
    console.log(width,"GovMap and explicit local switch with return to the selected point passed");
  }finally{await b.close();}
}
(async()=>{
  for(const args of [[chromium,1440,900],[webkit,390,844],[webkit,320,640]])await check(...args);
})().catch(e=>{console.error(e);process.exitCode=1;});
