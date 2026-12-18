// Local Reader only. Watch actual paints and dashboard requests, including
// clicks before the HTML or geographic answers have arrived.
const assert=require('node:assert/strict');
const path=require('node:path');
const {execFileSync}=require('node:child_process');
const {chromium,webkit}=require(path.join(execFileSync('npm',['root','-g'],{encoding:'utf8'}).trim(),'playwright'));
const {home}=require('./reader-url.cjs');

async function check(engine,mobile){
  const browser=await engine.launch();
  const name=engine.name();
  try{
    const page=await browser.newPage({isMobile:mobile,hasTouch:mobile,locale:'he-IL',
      viewport:mobile?{width:390,height:844}:{width:1390,height:930}});
    page.setDefaultTimeout(10000);
    const errors=[],asks=[];
    let loads=0;
    page.on('pageerror',e=>errors.push(e.message.replace(/apiToken=[^&\s]+/gi,'apiToken=[redacted]')));
    page.on('request',req=>{if(new URL(req.url()).pathname==='/municipalities/ask')loads++;});
    await page.route('**/context-api/ask',r=>{
      asks.push(r.request().postDataJSON());
      return r.fulfill({status:504,body:''});
    });
    const feed=page.locator('.rh-overview'),decision=feed.locator('.rh-highlight a').first();
    const frame=page.frameLocator('main>iframe');
    const root=frame.locator('#rag-dashboard[data-reader-ready=true]');
    async function checkPreload(){
      // After measuring the handoff, require the hidden map to finish.
      // A fresh visit would otherwise cancel the previous provider's requests.
      await frame.locator('#narrative-map[inert][data-map-render=rendered]').waitFor({state:'attached',timeout:20000});
      await page.waitForFunction(()=>{
        const nearby=document.querySelector('.rh-map');
        return !nearby||nearby.contentWindow?.municipalMapState?.status==='rendered';
      },null,{timeout:20000});
    }
    async function start(){
      await page.goto(home,{waitUntil:'domcontentloaded'});
      await decision.waitFor();
      await page.evaluate(()=>{
        const welcome=document.querySelector('#reader-welcome');
        window.flashes=[];
        new MutationObserver(records=>{
          if(!welcome.hidden||records.some(r=>r.oldValue===null))window.flashes.push('welcome');
        }).observe(welcome,{attributes:true,attributeFilter:['hidden'],attributeOldValue:true});
        document.addEventListener('click',event=>{
          const a=event.target.closest('a');
          if(!a?.closest('#reader-home'))return;
          const url=new URL(a.href),id=url.searchParams.get('record'),hash=url.hash;
          const start=performance.now();
          window.handoff=null;
          requestAnimationFrame(function inspect(){
            if(document.querySelector('#reader-home').hidden){
              const doc=document.querySelector('main>iframe').contentDocument;
              window.handoff={ms:Math.round(performance.now()-start),target:hash||id,
                record:doc.querySelector('#narrative-timeline-detail')?.dataset.episodeId,
                dialog:doc.querySelector('#pt-dialog[open]')?.dataset.view,
                selected:doc.querySelector('.pt-selected-decision')?.innerText.trim().length};
            }else if(location.hash===hash&&new URLSearchParams(location.search).get('view')==='records')requestAnimationFrame(inspect);
          });
        },true);
      });
    }
    async function opened(link){
      const url=new URL(await link.getAttribute('href'));
      await link.click();
      await page.waitForFunction(()=>window.handoff);
      const info=await page.evaluate(()=>window.handoff);
      console.log(name,info.target,info.ms+' ms to first visible frame');
      if(url.hash){
        const [kind]=new URLSearchParams(url.hash.slice(1)).keys();
        assert.equal(info.dialog,kind,'Unexpected first visible answer');
        assert.equal(new URL(page.url()).hash,url.hash);
      }else{
        assert.equal(info.record,url.searchParams.get('record'));
        assert.ok(info.selected>0);
        assert.ok(!info.dialog);
      }
      assert.deepEqual(await page.evaluate(()=>window.flashes),[]);
      assert.equal(loads,1);
    }
    async function back(destination=feed){
      await page.goBack();
      await destination.waitFor();
      assert.ok(!await page.locator('main>iframe').isVisible());
    }

    // The first request is intentionally held. The feed must stay visible
    // and the first selection must complete with this exact document.
    let release,arrived;
    const gate=new Promise(resolve=>release=resolve),waiting=new Promise(resolve=>arrived=resolve);
    await page.route('**/municipalities/ask?*',async r=>{arrived();await gate;await r.continue();},{times:1});
    await start();
    await waiting;
    const first=new URL(await decision.getAttribute('href')).searchParams.get('record');
    await decision.click();
    assert.ok(await feed.isVisible());
    assert.ok(await page.locator('#reader-welcome').isHidden());
    assert.equal(loads,1);
    release();
    await page.waitForFunction(()=>window.handoff);
    assert.equal((await page.evaluate(()=>window.handoff)).record,first);
    assert.deepEqual(await page.evaluate(()=>window.flashes),[]);
    const node=await root.elementHandle();
    await back();
    await page.goForward();
    await frame.locator('.pt-selected-decision').waitFor();
    assert.equal(await frame.locator('#narrative-timeline-detail').getAttribute('data-episode-id'),first);
    await back();
    for(const link of await feed.locator('.rh-highlight a').all()){
      await opened(link);
      await back();
    }
    for(const link of await feed.locator('.rh-question').all()){
      const title=await link.evaluate(n=>n.lastChild.textContent);
      await opened(link);
      assert.equal(await frame.locator('#pt-dialog-title').innerText(),title);
      await frame.locator('#pt-dialog[open] .qaClose').click();
      await feed.waitFor();
    }
    assert.ok(await node.evaluate(n=>n.isConnected));
    assert.deepEqual(asks,[]);
    assert.equal(loads,1);
    assert.deepEqual(await page.evaluate(()=>window.flashes),[]);
    await page.locator('[data-tab=projects]').click();
    const project=page.locator('.rh-project-title').first();
    await opened(project);
    await back(project);
    const query='כמה כסף אישרה מועצת קצרין בישיבה 312 לשיפוץ מוזיאון קצרין?';
    await page.locator('[data-tab=home]').click();
    await page.locator('#rh-query').fill(query);
    const sent=page.waitForRequest(r=>r.url().endsWith('/context-api/ask'));
    await page.locator('#rh-query').press('Enter');
    await sent;
    assert.deepEqual(asks,[{query,municipality:'municipality-katzrin',record:''}]);
    await checkPreload();
    assert.equal(loads,1);
    assert.deepEqual(await page.evaluate(()=>window.flashes),[]);
    assert.deepEqual(errors,[]);
    console.log(name,'one dashboard, no loading screen, correct first frames, history, project and explicit search passed');

    // Hold only the answer data on a fresh visit. Loading the base city
    // must not briefly reveal its default record instead of the question.
    loads=0;
    let releaseGeo;
    const geoGate=new Promise(resolve=>releaseGeo=resolve);
    await page.route('**/context-api/resident-geography?*',async r=>{
      await geoGate;
      await r.continue();
    });
    await start();
    await root.waitFor({state:'attached'});
    const question=feed.locator('a[href*="#map-question="]').first();
    const title=await question.evaluate(n=>n.lastChild.textContent);
    await question.click();
    assert.ok(await feed.isVisible());
    assert.ok(await page.locator('#reader-welcome').isHidden());
    releaseGeo();
    await page.waitForFunction(()=>window.handoff);
    assert.equal((await page.evaluate(()=>window.handoff)).dialog,'map-question');
    assert.equal(await frame.locator('#pt-dialog-title').innerText(),title);
    await checkPreload();
    assert.equal(loads,1);
    assert.deepEqual(await page.evaluate(()=>window.flashes),[]);
    assert.deepEqual(errors,[]);
    console.log(name,'delayed geography opened the selected answer directly');

    // Expire only the pending selection timer while its default frame is held.
    // Releasing that frame must never substitute a different decision.
    await page.unroute('**/context-api/resident-geography?*');
    let unblock;
    const slow=new Promise(resolve=>unblock=resolve);
    await page.route('**/municipalities/ask?*',async route=>{
      await slow;
      await route.continue();
    },{times:1});
    await start();
    await page.evaluate(()=>{
      const later=window.setTimeout;
      window.setTimeout=(fn,delay,...args)=>later(fn,delay===25000?25:delay,...args);
    });
    const url=new URL(await decision.getAttribute('href'));
    await decision.click();
    const retry=page.locator('#reader-welcome button');
    await retry.waitFor();
    unblock();
    assert.equal(new URL(page.url()).searchParams.get('record'),url.searchParams.get('record'));
    assert.equal(await frame.locator('#rag-dashboard').count(),0);
    await retry.click();
    await root.waitFor({state:'attached'});
    await page.locator('#reader-welcome').waitFor({state:'hidden'});
    assert.equal(await frame.locator('#narrative-timeline-detail').getAttribute('data-episode-id'),url.searchParams.get('record'));
    assert.equal(asks.length,1);
    assert.deepEqual(errors,[]);
    console.log(name,'timed-out background frame discarded and chosen decision recovered');
  }finally{await browser.close();}
}
(async()=>{await check(chromium,false);await check(webkit,true);})().catch(e=>{console.error(e);process.exitCode=1;});
