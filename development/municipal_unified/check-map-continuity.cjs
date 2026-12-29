// NODE_PATH="$(npm root -g)" node check-map-continuity.cjs against the managed Reader.
const {chromium,webkit}=require("playwright");
const assert=require("node:assert/strict");
const base="http://127.0.0.1:31990/_account/reader/";

async function check(engine,width,height){
  const browser=await engine.launch();
  const mobile=width<800;
  const p=await browser.newPage({viewport:{width,height},locale:"he-IL",isMobile:mobile,hasTouch:mobile,reducedMotion:"reduce"});
  const errors=[];
  p.setDefaultTimeout(35000);
  p.on("crash",()=>console.error(width,"browser page crashed"));
  p.on("pageerror",e=>{console.error(e.stack);errors.push(e.message);});
  const get=s=>p.locator(s).first(),click=s=>get(s).click();
  const wait=s=>get(s).waitFor();
  const ready=async()=>{
    await p.waitForFunction(()=>{
      const f=document.getElementById("near-map"),s=f?.contentWindow.municipalMapState;
      return s?.provider==="govmap"&&s.status==="rendered"&&f.style.visibility!=="hidden"&&
        !document.getElementById("near-results").hasAttribute("aria-busy");
    });
  };
  const start=async()=>{await p.goto(base,{waitUntil:"domcontentloaded"});await wait("#near-latest .choice");await ready();};
  const results="#near-results:not([aria-busy]) ";
  try{
    const mapTap=async (x,y)=>{
      const frame=get("#near-map");
      await frame.scrollIntoViewIfNeeded();
      const box=await frame.boundingBox(),a=box.x+x*box.width,b=box.y+y*box.height;
      if(mobile)await p.touchscreen.tap(a,b);else await p.mouse.click(a,b);
    };
    const camera=id=>get(id).evaluate(f=>{
      const {level,extent:e}=f.contentWindow.municipalMapState;
      return {level,x:(e.xmin+e.xmax)/2,y:(e.ymin+e.ymax)/2,scale:(e.xmax-e.xmin)/f.clientWidth};
    });
    // Opening the first nearby brief must leave the live map in place.
    await start();
    const frame=get("#near-map");
    await frame.evaluate(f=>f.contentWindow.govmap.zoomToXY(
      {x:266600,y:766332,level:7,marker:false},"map"));
    await p.waitForFunction(()=>{
      const {extent:e,level}=document.querySelector("#near-map").contentWindow.municipalMapState;
      return level===7&&Math.abs((e.xmin+e.xmax)/2-266600)<5;
    });
    const bounds=await frame.boundingBox();
    const pinX=bounds.x+bounds.width/2+35,pinY=bounds.y+bounds.height/2+18;
    if(mobile)await p.touchscreen.tap(pinX,pinY);else await p.mouse.click(pinX,pinY);
    const first=get(results+".nearby-picks .choice");
    await first.waitFor();await ready();
    const before=await camera("#near-map");
    const selection=await frame.evaluate(f=>{
      window.nearbyDocument=f.contentDocument;
      return f.contentWindow.municipalMapState.focus.orientation_ring;
    });
    await first.click();
    await wait("#near-layout #story .brief");
    assert.ok(await frame.isVisible());
    assert.ok(await frame.evaluate(f=>f.contentDocument===window.nearbyDocument));
    assert.deepEqual(await camera("#near-map"),before);
    assert.deepEqual(await frame.evaluate(f=>f.contentWindow.municipalMapState.focus.orientation_ring),selection);
    assert.doesNotMatch(JSON.stringify(await p.evaluate(()=>history.state)),/mapOrigin|coordinates/);
    await click("#story [data-do=near-list]");
    await first.waitFor();
    assert.deepEqual(await camera("#near-map"),before);
    await click("#near-stories");await wait(results+"[data-locate]");await ready();
    await click(results+"[data-locate]");await wait(results+".study-detail");await ready();
    const parcel=await camera("#near-map");
    // Discover follows the focused project, even though the map tab has
    // no article key. Dismissing it must leave the same selection in place.
    const detail=get(results+".study-detail");
    const projectKey=await detail.locator("[data-near=study-timeline]").getAttribute("data-id");
    const projectTitle=await detail.locator("h2").innerText();
    const mapURL=p.url();
    await click("#top .discover");await wait("#connections");
    assert.equal(await get("#connections-title").innerText(),projectTitle);
    assert.ok(await get(`#connections [data-key="${projectKey}"]`).isVisible());
    assert.ok(await get("#connections .all-topics").isVisible());
    const links=await p.locator("#connections [data-key],#connections [data-doc]").evaluateAll(
      nodes=>nodes.map(n=>n.dataset.key||n.dataset.doc));
    const related=await p.evaluate(async key=>{
      const {load,keyOf}=await import("./catalog.js"),c=await load();
      const questions=c.related(c.describe(c.items.get(key))).map(keyOf);
      const docs=c.stages.get(c.items.get(key).id).map(e=>c.data.source_copies[e.source?.sha]);
      return [key,...questions,...docs];
    },projectKey);
    assert.ok(links.length>1&&links.every(id=>related.includes(id)));
    await p.keyboard.press("Escape");
    await get("#connections").waitFor({state:"hidden"});
    assert.equal(p.url(),mapURL);
    assert.ok(await detail.isVisible());
    assert.deepEqual(await camera("#near-map"),parcel);
    await mapTap(.5,.5);await wait(results+".pin-range");await ready();
    const moved=await frame.evaluate(f=>f.contentWindow.municipalMapState.focus.orientation_ring);
    assert.ok(Math.hypot(moved.x-parcel.x,moved.y-parcel.y)<2*parcel.scale);
    assert.equal((await camera("#near-map")).level,parcel.level);
    assert.equal(await get("#top .discover").getAttribute("aria-controls"),null);
    // Exercise Enter without using a resident's quota or calling the model.
    const sent=[];
    await p.route("**/context-api/ask*",r=>{
      sent.push(r.request().postDataJSON());
      return r.fulfill({json:{status:"insufficient_evidence",results:[]}});
    });
    await click("#near-search");
    const query="מה אושר כאן?";
    await get("#near-find").fill(query);
    await get("#near-find").press("Enter");
    await wait("#near-answer:visible");
    if(mobile){
      // The narrower viewport places this second pin outside the indexed sites.
      await wait("#near-answer .ask-state:has-text('לא נמצאו במפה מסמכים')");
      assert.equal(sent.length,0);
    }else{
      await wait("#near-answer .ask-state:has-text('לא נמצא מידע נוסף')");
      assert.equal(sent.length,1);
      assert.equal(sent[0].query,query);
      assert.ok(["decision","context"].includes(sent[0].scope));
      assert.doesNotMatch(JSON.stringify(sent[0]),/"(?:pin|geometry|vertices|coordinates|bounds|x|y)"/);
    }
    assert.deepEqual(await camera("#near-map"),parcel);
    assert.deepEqual(errors,[]);
    console.log(width,"brief, contextual discovery and new pin passed");
  }finally{await browser.close();}
}
(async()=>{
  await check(chromium,1376,832);
  await check(webkit,390,844);
})().catch(e=>{console.error(e);process.exitCode=1;});
