// NODE_PATH="$(npm root -g)" node check-brief.cjs against the managed Reader.
// Real map gestures, plus a catalog sweep in a test-only browser context.
const assert=require("node:assert/strict");
const {chromium,webkit}=require("playwright");
const base="http://127.0.0.1:31990/_account/reader/";

async function metadata(all){
  const {c,active,story,frontCard,fitStory}=window.briefTest;
  await c.sourcesReady;
  await document.fonts.ready;
  const failures=[];
  let checked=0;
  for(const [key,row] of all?c.items:[[active.key]]){
    if(all){
      active.key=key;
      story.innerHTML=frontCard(c.describe(row));
      fitStory();
    }
    const facts=story.querySelector(".facts");
    const parts=[...facts.querySelectorAll(".where svg,.where dd,.when svg,.when dd")];
    const bounds=facts.getBoundingClientRect();
    const rects=parts.map(el=>el.getBoundingClientRect());
    if(!bounds.width||(!all&&parts.length!==4)||rects.some((a,i)=>a.left<bounds.left-1||a.right>bounds.right+1||
      (parts[i].tagName==="DD"&&parts[i].scrollWidth>parts[i].clientWidth+1)||
      rects.slice(i+1).some(b=>a.left<b.right&&a.right>b.left&&a.top<b.bottom&&a.bottom>b.top)))
      failures.push(key+" metadata");
    const card=story.querySelector(".brief"),body=card.querySelector(".brief-body"),actions=card.querySelector(".actions");
    const footer=actions.getBoundingClientRect();
    for(const el of [card,body,actions,facts,...facts.children,...actions.children]){
      if(el.clientWidth&&el.scrollWidth>el.clientWidth+1)failures.push(key+" width "+el.className);
    }
    if(!body.clientHeight||!footer.height||body.getBoundingClientRect().bottom>footer.top+1||
      footer.bottom>card.getBoundingClientRect().bottom+1)failures.push(key+" footer");
    if(body.scrollHeight>body.clientHeight+1&&!["auto","scroll"].includes(getComputedStyle(body).overflowY))
      failures.push(key+" inaccessible answer");
    if(facts.querySelector(".who + .gap")&&footer.top-body.lastElementChild.getBoundingClientRect().bottom>body.clientHeight/5)
      failures.push(key+" unused space above footer");
    checked++;
  }
  return {checked,failures};
}

async function check(engine,width,height){
  const mobile=width<=800;
  const browser=await engine.launch();
  const page=await browser.newPage({viewport:{width,height},locale:"he-IL",isMobile:mobile,hasTouch:mobile,reducedMotion:"reduce"});
  const errors=[];
  page.on("pageerror",e=>errors.push(e.message));
  const get=s=>page.locator(s).first();
  const ready=id=>page.waitForFunction(id=>{
    const frame=document.getElementById(id),state=frame.contentWindow.municipalMapState;
    return frame.clientWidth&&frame.style.visibility!=="hidden"&&state?.status==="rendered"&&state.provider==="govmap"&&
      (id!=="near-map"||!document.getElementById("near-results").hasAttribute("aria-busy"));
  },id);
  const tap=async(id,x,y)=>{
    const frame=get("#"+id);
    await frame.scrollIntoViewIfNeeded();
    const box=await frame.boundingBox();
    if(mobile)await page.touchscreen.tap(box.x+x*box.width,box.y+y*box.height);
    else await page.mouse.click(box.x+x*box.width,box.y+y*box.height);
  };
  const camera=id=>get("#"+id).evaluate(f=>{
    const {level,extent:e,focus}=f.contentWindow.municipalMapState;
    return {level,x:(e.xmin+e.xmax)/2,y:(e.ymin+e.ymax)/2,scale:(e.xmax-e.xmin)/f.clientWidth,ring:focus.orientation_ring};
  });
  try{
    await page.route(url=>url.origin+url.pathname===base+"app.js",async r=>{
      const response=await r.fetch();
      const hook="\nwindow.briefTest={get c(){return c},get active(){return active},story,frontCard,fitStory};";
      await r.fulfill({response,body:await response.text()+hook});
    });
    // A district fills the centre and native layers cover the surrounding map.
    await page.goto(base+"?question=katzrin%2Fyovel-daycare%3Aopening",{waitUntil:"domcontentloaded"});
    if(mobile)await get("#story [data-do=map]").click();
    await ready("map");
    // Compare with the level GovMap actually reports at the instant of the click.
    await page.evaluate(()=>addEventListener("message",e=>{
      if(e.source===document.getElementById("map").contentWindow&&e.data?.type==="municipal-map-object")
        window.picked=e.data;
    }));
    await tap("map",.5,.5);
    await get("#near-results .pin-range").waitFor();
    await ready("near-map");
    const before=await page.evaluate(()=>window.picked);
    const next=await camera("near-map");
    assert.equal(next.level,before.level);
    assert.ok(next.ring?.radius_m>0&&Math.hypot(next.ring.x-before.point.x,next.ring.y-before.point.y)<1);
    assert.equal(await get("#panel").isVisible(),false);

    // Open a long parcel address from the nearby list, then pick again.
    await page.goto(base,{waitUntil:"domcontentloaded"});
    await ready("near-map");
    if(mobile){
      await get("#near-map").evaluate(f=>f.contentWindow.govmap.zoomToXY({x:264416,y:765670,level:7,marker:false},"map"));
      await page.waitForFunction(()=>{
        const {extent:e,level}=document.getElementById("near-map").contentWindow.municipalMapState;
        return level===7&&Math.hypot((e.xmin+e.xmax)/2-264416,(e.ymin+e.ymax)/2-765670)<5;
      });
    }
    const start=await camera("near-map");
    const box=await get("#near-map").boundingBox();
    await tap("near-map",.5+(264416-start.x)/(box.width*start.scale),.5+(start.y-765670)/(box.height*start.scale));
    const parcel=get("#near-results .nearby-picks .choice:has-text('איפה ברובע נחלים')");
    await parcel.waitFor();
    await ready("near-map");
    await parcel.click();
    await get("#near-layout #story .brief").waitFor();
    assert.deepEqual((await page.evaluate(metadata,false)).failures,[]);
    const original=await camera("near-map");
    if(!mobile&&engine===chromium){
      // At this scale there is a numbered marker southwest of the pin.
      await tap("near-map",.43,.69);
      const panel=get("#panel.map-detail");
      await panel.waitFor();
      const mapBox=await get("#near-map").boundingBox();
      assert.ok((await panel.boundingBox()).x>=mapBox.x+mapBox.width-1,"Details cover the map");
    }
    await tap("near-map",.70,.4);
    await get("#near-layout #story .brief").waitFor({state:"hidden"});
    await ready("near-map");
    const moved=await camera("near-map");
    assert.equal(moved.level,original.level);
    assert.equal(moved.ring.radius_m,original.ring.radius_m);
    assert.ok(Math.hypot(moved.ring.x-original.ring.x,moved.ring.y-original.ring.y)>100);
    assert.equal(await get("#panel").isVisible(),false);

    await page.goto(base+"?question=katzrin%2Fdistrict12-lot-166%3Ahousing-vs-works",{waitUntil:"domcontentloaded"});
    await get(".brief .where").waitFor();
    console.log(engine.name(),width,"map picks passed");
    for(const [w,h] of [[width,height],mobile?[320,640]:engine===chromium?[1476,860]:[1024,600]]){
      await page.setViewportSize({width:w,height:h});
      const {checked,failures}=await page.evaluate(metadata,true);
      console.log(engine.name(),w,checked,"briefs,",failures.length,"layout failures");
      assert.ok(checked>0);
      assert.deepEqual(failures,[]);
    }
    assert.deepEqual(errors,[]);
  }finally{await browser.close();}
}
(async()=>{
  await check(chromium,1180,687);
  await check(webkit,1180,687);
  await check(webkit,390,844);
})().catch(e=>{console.error(e);process.exitCode=1;});
