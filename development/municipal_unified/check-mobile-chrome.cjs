// Cold phone visit with the installed Chrome and the real cross-origin viewer.
const assert=require("node:assert/strict");
const {chromium,devices}=require("playwright");
const {nativeImage}=require("../municipal_reader/verification/map-retry.cjs");
const {base,ready}=require("./regression/reader-fixture.cjs");

async function check(url,pin){
  const phone=devices["Pixel 7"];
  // Match the browser's native scale to the emulated phone. Otherwise the
  // cross-origin viewer can get a fraction of its actual CSS viewport.
  const browser=await chromium.launch({channel:"chrome",args:["--force-device-scale-factor="+phone.deviceScaleFactor]});
  const timings={},errors=[];
  let stage="phone setup";
  try{
    const page=await browser.newPage({...phone,locale:"he-IL",timezoneId:"Asia/Jerusalem"});
    const cdp=await page.context().newCDPSession(page);
    await cdp.send("Network.enable");
    await cdp.send("Network.emulateNetworkConditions",{offline:false,latency:130,
      downloadThroughput:300000,uploadThroughput:120000,connectionType:"cellular4g"});
    await cdp.send("Emulation.setCPUThrottlingRate",{rate:3});
    page.setDefaultTimeout(45000);
    const frame=page.locator("#near-map");
    const start=performance.now(),elapsed=()=>Math.round(performance.now()-start);
    const image=(kind,previous=[])=>page.waitForEvent("requestfinished",async request=>{
      if(request.resourceType()!=="image")return false;
      const response=await request.response();
      return response&&nativeImage(response)===kind&&!previous.includes(request.frame());
    });
    page.on("pageerror",e=>errors.push(e.name));
    page.on("request",r=>{
      const u=new URL(r.url());
      if(u.pathname==="/govmap-focus.html")timings.viewer??=elapsed();
      if(u.pathname==="/local-osm.json"||u.searchParams.get("mode")==="local")errors.push("local fallback");
    });
    page.on("requestfinished",r=>{
      const u=new URL(r.url());
      if(u.pathname==="/progress-timeline/reviewed.json")timings.catalogue??=elapsed();
      if(u.pathname==="/context-api/resident-geography"&&!u.searchParams.has("view"))timings.directory??=elapsed();
    });
    const draw=async visit=>{
      // Returning from aerial can leave street tiles in flight. Only a
      // completed tile from the new document can prove a successful reload.
      const [street,home]=await Promise.all([image("street",page.frames()),visit()]);
      assert.ok(home.ok(),"Reader did not load");
      if(pin)assert.equal(home.headers()["x-reader-release"],pin);
      await page.waitForFunction(()=>{
        const f=document.querySelector("#near-map"),s=f?.contentWindow?.municipalMapState;
        return f?.clientWidth&&!f.inert&&getComputedStyle(f).visibility==="visible"&&
          s?.provider==="govmap"&&s.status==="rendered"&&s.geometries?.length;
      });
      const viewer=street.frame();
      const host=await (await frame.elementHandle()).contentFrame();
      assert.ok(viewer.parentFrame()===host,"Street tiles belong to a different map");
      const [w,h]=await viewer.evaluate(()=>[innerWidth,innerHeight]);
      const [width,height]=await host.evaluate(()=>[innerWidth,innerHeight]);
      assert.ok(Math.abs(w-width)<=1&&Math.abs(h-height)<=1,"GovMap does not fill the phone frame");
      return viewer;
    };
    stage="cold GovMap streets";
    const viewer=await draw(()=>page.goto(url,{waitUntil:"domcontentloaded"}));
    timings.draw=elapsed();
    const tap=async(x,y)=>{
      const b=await frame.boundingBox();
      await page.touchscreen.tap(b.x+b.width*x,b.y+b.height*y);
    };
    const camera=()=>frame.evaluate(f=>{
      const {level,focus}=f.contentWindow.municipalMapState;
      return {level,ring:focus.orientation_ring};
    });
    // Tap as soon as the first draw is usable, before waiting for results.
    stage="early pin and results";
    await tap(.44,.45);
    await page.waitForFunction(()=>document.querySelector("#near-map").contentWindow.municipalMapState.focus?.orientation_ring);
    const first=await camera();
    assert.ok(first.ring.radius_m>0);
    await page.locator("#near-results:not([aria-busy]) .nearby-picks .choice").first().waitFor();
    await ready(page);
    timings.results=elapsed();
    assert.ok(timings.viewer<Math.max(timings.directory,timings.catalogue),
      "Viewer did not start alongside the cold directory and catalogue downloads");
    const settled=await camera();
    assert.ok(first.ring.x===settled.ring.x&&first.ring.y===settled.ring.y&&
      first.ring.radius_m===settled.ring.radius_m,"Directory arrival changed the pin");
    stage="move pin at constant zoom";
    await tap(.67,.58);
    await page.waitForFunction(x=>document.querySelector("#near-map").contentWindow
      .municipalMapState.focus.orientation_ring?.x>x+1,first.ring.x);
    await ready(page);
    const second=await camera();
    assert.equal(second.level,first.level);
    assert.equal(second.ring.radius_m,first.ring.radius_m);
    stage="native aerial and return to streets";
    const [aerial]=await Promise.all([image("aerial"),page.locator("#near-imagery").tap()]);
    await page.waitForFunction(()=>document.querySelector("#near-map").contentWindow.municipalMapState.background===1);
    assert.ok(aerial.frame()===viewer,"Aerial imagery came from another viewer");
    await page.locator("#near-imagery").tap();
    await page.waitForFunction(()=>document.querySelector("#near-map").contentWindow.municipalMapState.background===0);
    stage="repeat visit";
    const again=elapsed();
    await draw(()=>page.reload({waitUntil:"domcontentloaded"}));
    timings.repeat=elapsed()-again;
    assert.deepEqual(errors,[]);
    await page.close();
    console.log("PASS mobile Chrome GovMap",new URL(url).host,"same zoom and radius, streets, aerial and reload");
  }catch(e){
    console.error("FAIL mobile Chrome GovMap",new URL(url).host,stage,e.name,
      e.code==="ERR_ASSERTION"?e.message.split("\n")[0]:"",errors);
    process.exitCode=1;
  }finally{
    console.log("Mobile Chrome milliseconds",timings);
    await browser.close();
  }
}

(async()=>{
  const [mode,pin,...extra]=process.argv.slice(2);
  if(!mode)return check(base);
  assert.ok(mode==="--live"&&/^[a-f0-9]{64}$/.test(pin)&&!extra.length,"Use --live INSTALLED_MANIFEST_SHA256");
  for(const host of ["municipalityguide.org","new.municipalityguide.org"])await check("https://"+host+"/",pin);
})().catch(e=>{console.error(e.name,e.message.split("\n")[0]);process.exitCode=1;});
