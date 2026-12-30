// Opt-in. Use the real SDK, image responses and catalogue, never the fixture.
const {test}=require("node:test");
const assert=require("node:assert/strict");
const {chromium,webkit}=require("playwright");
const {base,guest,ready,layersCleared}=require("./reader-fixture.cjs");
const {nativeImage,observeCatalogue}=require("../../municipal_reader/verification/map-retry.cjs");

for(const [engine,w,h] of [[chromium,1376,832],[webkit,390,844]]){
  test(engine.name()+" live GovMap load, layer, navigation and imagery",async t=>{
    const page=await guest(t,engine,w,h,{live:true});
    const failures=[],images=new Set();
    observeCatalogue(page,failures,(...parts)=>t.diagnostic(parts.join(" ")));
    page.on("response",res=>{
      const image=nativeImage(res);
      if(image)images.add(image);
    });
    await page.addInitScript(()=>{
      window.mapEvents=[];
      addEventListener("message",e=>{
        if(e.source!==document.querySelector("#near-map")?.contentWindow||
          e.origin!==location.origin||e.data?.type!=="municipal-map-status")return;
        const {status,epoch,requestId}=e.data;
        mapEvents.push({status,epoch,requestId,ms:Math.round(performance.now())});
      });
    });
    await page.goto(base,{waitUntil:"domcontentloaded"});
    await ready(page);
    const frame=page.locator("#near-map");
    const state=()=>frame.evaluate(f=>{
      const {level,extent,layers,geometries}=f.contentWindow.municipalMapState;
      return {level,extent,layers,drawn:geometries.length};
    });
    const initial=await state();
    assert.ok(initial.drawn>0);
    const events=await page.evaluate(()=>mapEvents);
    const at=name=>events.find(e=>e.status===name)?.ms;
    for(const name of ["starting","provider_ready","camera_ready","rendered"])assert.ok(Number.isFinite(at(name)),name);
    assert.ok(events.every(e=>!e.epoch),"unexpected replacement during startup");
    t.diagnostic("Navigation to map "+at("rendered")+" ms, SDK "+(at("provider_ready")-at("starting"))+
      " ms, camera "+(at("camera_ready")-at("provider_ready"))+" ms, drawing "+(at("rendered")-at("camera_ready"))+" ms");
    assert.ok(at("rendered")-at("starting")<=35000,"map startup exceeded 35 s");
    const measure=async(label,action,confirmed,limit)=>{
      const start=performance.now();
      try{await action();await confirmed();}
      catch(error){
        t.diagnostic(label+" failed "+JSON.stringify(await frame.evaluate(f=>{
          const {provider,status,layer_statuses,layer_attempts}=f.contentWindow.municipalMapState;
          return {provider,status,layer_statuses,layer_attempts,events:window.mapEvents.slice(-8)};
        })));
        throw error;
      }
      const elapsed=Math.round(performance.now()-start);
      t.diagnostic(label+" "+elapsed+" ms");
      assert.ok(elapsed<=limit,label+" exceeded "+limit+" ms");
    };
    await page.locator("#near-search").click();
    await page.locator("#near-find").fill("405");
    const item=page.locator('#panel [data-national="405"]');
    await item.waitFor();
    const enable=async (label,button)=>{
      const settled=page.locator('#panel [data-national="405"]:is([data-status=enabled],[data-status=unconfirmed],[data-status=unavailable])');
      await measure(label,()=>button.click(),()=>settled.waitFor({timeout:10000}),10000);
      const status=await item.getAttribute("data-status");
      if(status==="enabled")assert.deepEqual((await state()).layers,["ravkav"]);
      else{
        const attempts=await frame.evaluate(f=>f.contentWindow.municipalMapState.layer_attempts);
        const failure=label+" · "+status+" · "+JSON.stringify(attempts);
        failures.push(failure);
        t.diagnostic(failure);
        assert.deepEqual((await state()).layers,[]);
      }
      return status;
    };
    // A successful manual recovery must never erase a failed first selection.
    if(await enable("Enable layer",item)!=="enabled")
      await enable("Manual retry",page.locator("#panel [data-retry-layers]"));
    await measure("Remove layer",()=>page.locator('[data-remove-layer="405"]').click(),
      ()=>layersCleared(page),10000);
    await page.locator("#modal-top .close").click();
    assert.equal((await state()).level,initial.level);
    const pad=page.frameLocator("#near-map").locator("[role=group][tabindex]");
    await measure("Pan",()=>pad.press("ArrowRight"),
      ()=>page.waitForFunction(x=>document.querySelector("#near-map").contentWindow.municipalMapState.extent.xmin>x+50,
        initial.extent.xmin,{timeout:15000}),15000);
    assert.ok(images.has("street"),"missing native street image");
    await measure("Aerial image",async()=>{
      const image=page.waitForResponse(res=>nativeImage(res)==="aerial",{timeout:15000});
      await Promise.all([image,page.locator("#near-imagery").click()]);
    },()=>ready(page),15000);
    assert.ok(images.has("aerial"));
    assert.ok(await frame.evaluate(f=>f.contentWindow.municipalMapState.background===1));
    assert.ok(await page.evaluate(()=>mapEvents.every(event=>!event.epoch)),"unexpected viewer replacement");
    assert.deepEqual(failures,[]);
  });
}
