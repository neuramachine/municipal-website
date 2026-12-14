// Run against the independent reader with globally installed Playwright.
const assert=require('node:assert/strict');
const {execFileSync}=require('node:child_process');
const path=require('node:path');
const {chromium,webkit}=require(path.join(execFileSync('npm',['root','-g'],{encoding:'utf8'}).trim(),'playwright'));
const {home,example}=require('./reader-url.cjs');
async function check(engine,mobile){
  const browser=await engine.launch();
  try{
    const page=await browser.newPage({viewport:mobile?{width:390,height:844}:{width:1280,height:800},
      isMobile:mobile,hasTouch:mobile,locale:'he-IL'});
    const errors=[];
    page.on('response',r=>{if(r.url().startsWith(home)&&r.status()>=400)errors.push(new URL(r.url()).pathname)});
    page.on('pageerror',e=>errors.push(e.message));
    page.on('popup',()=>errors.push('Unexpected new tab'));
    await page.goto(example,{waitUntil:'domcontentloaded'});
    const frame=page.frameLocator('main > iframe');
    const find=q=>frame.locator(q);
    const tap=async n=>mobile?n.tap():n.click();
    await find('#rag-dashboard[data-reader-ready=true]').waitFor({state:'attached'});
    if(mobile)await tap(find('[data-section=discovery]'));
    await tap(find('.layoutCollectionOverview>summary'));
    const popup='#archive-viewer:modal';
    const img=find(popup+' img:visible');
    const waitImage=async num=>{
      await find(popup+' img:visible[src*="page='+num+'"]').waitFor({timeout:32000});
      assert.ok(await img.evaluate(n=>n.complete && n.naturalHeight>0));
    };
    const root=page.url();
    for(const [id,width,height] of [
      ['80799e5656346c7c7ba6',823,3895],['afb717ae3373b2011bb6',823,2603],
      ['93c3bc5960bd88d94ddb'],['524be2b85524fed8ebe9',1697,2400]]){
      const link=find('.layoutDocumentLink[data-document-id="doc-'+id+'"]');
      const action=link.locator('small');
      await action.scrollIntoViewIfNeeded();
      await page.waitForTimeout(180);
      const position=()=>link.evaluate(n=>Math.round(n.getBoundingClientRect().top));
      const y=await position();
      await tap(action);
      await waitImage(1);
      const title=await link.locator('strong').textContent();
      assert.equal(await find('#archive-title').textContent(),title);
      const [w,h]=await img.evaluate(n=>[n.naturalWidth,n.naturalHeight]);
      if(width)assert.ok(Math.abs(w-width)<=2 && h===height);
      const src=await find('.av-original').getAttribute('href');
      assert.ok(src && new URL(src).protocol==='https:');
      const base=(await img.boundingBox()).width;
      await tap(find('.av-in'));
      assert.ok((await img.boundingBox()).width>base*1.2);
      await tap(find('.av-fit'));
      assert.equal((await img.boundingBox()).width,base);
      if(height===2400){
        assert.equal(await find('.av-pages option').count(),186);
        assert.ok(await find('.av-prev').isDisabled());
        await tap(find('.av-next'));await waitImage(2);
        await tap(find('.av-prev'));await waitImage(1);
        await find('.av-pages select').selectOption('186');await waitImage(186);
        assert.ok(await find('.av-next').isDisabled());
        assert.match(await find('.av-file').getAttribute('href'),/#page=186$/);
        for(const [width,height] of (mobile?[[320,640],[844,390],[390,844]]:[[1024,768],[1280,800]])){
          await page.setViewportSize({width,height});
          await page.waitForTimeout(150);
          assert.ok(await find(popup).evaluate(d=>d.scrollWidth<=d.clientWidth+1 && d.querySelector('.av-scroll').clientHeight>110));
        }
      }else assert.ok(await find('.av-pages').isHidden());
      if(!mobile && height===2603)await page.keyboard.press('Escape');
      else await tap(find('.av-close'));
      await find(popup).waitFor({state:'hidden'});
      await page.waitForTimeout(320);
      assert.ok(await action.isVisible());
      assert.equal(page.url(),root);
      assert.ok(Math.abs(await position()-y)<=2,'Archive moved from '+y+' to '+await position());
      console.log(engine.name(),title,w,h,'zoom, original and return OK');
    }
    assert.deepEqual(errors,[]);
  }finally{await browser.close()}
}
(async()=>{await check(chromium,false);await check(webkit,true)})().catch(e=>{console.error(e);process.exitCode=1});
