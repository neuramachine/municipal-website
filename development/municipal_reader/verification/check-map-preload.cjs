// Local Reader with the real GovMap SDK. Fail only the home map, then
// delay the decision SDK past the old timeout without opening Map.
const assert=require('node:assert/strict');
const path=require('node:path');
const {execFileSync}=require('node:child_process');
const {chromium,webkit}=require(path.join(execFileSync('npm',['root','-g'],{encoding:'utf8'}).trim(),'playwright'));
const {home}=require('./reader-url.cjs');
const {nativeImage}=require('./map-retry.cjs');

async function check(engine,mobile){
  const browser=await engine.launch();
  try{
    const page=await browser.newPage({locale:'he-IL',isMobile:mobile,hasTouch:mobile,
      viewport:mobile?{width:375,height:667}:{width:1210,height:816}});
    page.setDefaultTimeout(16000);
    let downloads=0;
    await page.route('**/govmap.api.js',async route=>{
      if(route.request().frame().parentFrame()===page.mainFrame())return route.abort();
      if(++downloads===1)await page.waitForTimeout(4100);
      return route.continue();
    });
    await page.goto(home,{waitUntil:'domcontentloaded'});
    await page.waitForFunction(()=>{
      const f=document.querySelector('.rh-map'),s=f?.contentWindow?.municipalMapState;
      return f?.closest('[inert]')&&s?.provider==='local'&&s.status==='rendered';
    });
    const dashboard=page.frameLocator('main>iframe'),map=dashboard.locator('#layout-govmap');
    const open=dashboard.locator(mobile?'.r-mobile-map':'.r-open-map').first();
    const close=dashboard.locator(mobile?'.rm-open-decision':'.rm-return').first();
    const view=()=>map.evaluate(f=>{
      const s=f.contentWindow.municipalMapState;
      return [f.clientWidth,f.clientHeight,s.level,s.extent,s.focus.camera_key];
    });
    async function openInPlace(){
      const before=await view();
      await open.click();
      await map.waitFor();
      assert.deepEqual(await view(),before);
      // A mismatched preload size used to schedule a second fit after 200ms.
      await page.waitForTimeout(450);
      assert.deepEqual(await view(),before);
    }
    const feed=page.locator('.rh-overview'),decisions=feed.locator('.rh-highlight a');
    let imagery=false;
    page.on('response',r=>{if(nativeImage(r))imagery=true;});
    let previous,host;
    for(const link of [decisions.first(),decisions.nth(1),feed.locator('a[href*="#map-question="]').first()]){
      const url=new URL(await link.getAttribute('href'));
      const question=new URLSearchParams(url.hash.slice(1)).get('map-question');
      await link.click();
      await page.locator('#reader-home').waitFor({state:'hidden'});
      await page.waitForFunction(({previous,question,record})=>{
        const doc=document.querySelector('main>iframe').contentDocument;
        const f=doc.querySelector('#layout-govmap'),s=f?.contentWindow?.municipalMapState;
        const key=s?.focus?.camera_key;
        return s?.provider==='govmap'&&s.status==='rendered'&&s.geometries.length&&key&&key!==previous&&
          (question?key.includes('/'+question+'/'):doc.querySelector('#narrative-timeline-detail').dataset.episodeId===record);
      },{previous,question,record:url.searchParams.get('record')});
      if(!imagery)await page.waitForResponse(r=>Boolean(nativeImage(r)));
      assert.equal(await map.isVisible(),false);
      const current=await map.evaluate(f=>{
        const w=f.contentWindow;
        return {key:w.municipalMapState.focus.camera_key,host:w.performance.timeOrigin,
          warm:f.closest('#narrative-map').inert&&f.clientHeight>0};
      });
      assert.ok(current.warm);
      host??=current.host;
      assert.equal(current.host,host);
      previous=current.key;
      await openInPlace();
      if(!question){
        await close.click();
        await page.goBack();
      }
    }
    await dashboard.locator('.map-attribution a[download]').waitFor();
    assert.ok(await map.evaluate((f,key)=>{
      const s=f.contentWindow.municipalMapState,credit=f.nextElementSibling;
      return s.provider==='govmap'&&s.focus.camera_key===key&&
        !f.contentDocument.querySelector('a[href*="openstreetmap.org"]')&&
        credit.querySelector('a[href*="openstreetmap.org/copyright"]')&&
        credit.getBoundingClientRect().top>=f.getBoundingClientRect().bottom-1;
    },previous));
    const streets=map.contentFrame().locator('.street-context');
    await streets.waitFor();
    const before=await view(),box=await map.boundingBox();
    const x=box.x+box.width*.38,y=box.y+box.height*.47;
    await page.mouse.move(x,y);
    await page.mouse.down();
    await page.mouse.move(x+90,y+30,{steps:12});
    assert.equal(await streets.evaluate(n=>getComputedStyle(n).opacity),'0');
    await page.mouse.up();
    await page.waitForFunction(xmin=>{
      const w=document.querySelector('main>iframe').contentDocument.querySelector('#layout-govmap').contentWindow;
      return w.municipalMapState.extent.xmin!==xmin&&
        w.getComputedStyle(w.document.querySelector('.street-context')).opacity==='1';
    },before[3].xmin,{timeout:4000});
    const panned=await view();
    await close.click();
    await openInPlace();
    assert.deepEqual(await view(),panned);
    assert.equal(downloads,1);
    console.log(engine.name(),'home fallback, delayed GovMap, stable decision and question views, pan and external credit passed');
  }finally{await browser.close();}
}
(async()=>{await check(chromium,false);await check(webkit,true);})().catch(e=>{console.error(e);process.exitCode=1;});
