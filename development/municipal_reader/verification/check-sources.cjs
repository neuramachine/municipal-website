// Run against the independent reader with globally installed Playwright.
const assert=require('node:assert/strict');
const {execFileSync}=require('node:child_process');
const path=require('node:path');
const {chromium,webkit}=require(path.join(execFileSync('npm',['root','-g'],{encoding:'utf8'}).trim(),'playwright'));
// This suite also exercises the live, multi-city archive.
process.env.MUNICIPAL_READER_PORT ||= '31981';
const {home,example}=require('./reader-url.cjs');

async function openArchive(frame,mobile){
  if(mobile)await frame.locator('[data-section=discovery]').tap();
  else {
    const rail=frame.locator('#narrative-toggle-discovery');
    if(await rail.getAttribute('aria-expanded')==='false'){
      await rail.locator('.nEyebrow').waitFor();
      await rail.click();
    }
  }
  const summary=frame.locator('.layoutCollectionOverview>summary');
  await (mobile?summary.tap():summary.click());
}

async function checkPublicPanel(page,mobile){
  // The packaged Reader loads the same script without the local live-catalog opt-in.
  await page.route('**/municipalities/ask?*',async route=>{
    const response=await route.fetch();
    const body=(await response.text()).replace(' data-live-catalog','');
    await route.fulfill({response,body});
  });
  const rows=[{text_pages:2},{text_pages:0},{text_pages:1,snippet:'קטע מתוך המסמך',match_page:2}]
    .map((row,i)=>({id:'doc-'+String(i+1).repeat(20),title:'מסמך '+i,format:'PDF',pages:2,...row}));
  await page.route('**/context-api/corpus?*',route=>route.fulfill({
    json:{results:rows,total:rows.length,page:1,pages:1}
  }));
  const requests=[];
  await page.route('**/context-api/reader-source/**',route=>{
    const url=new URL(route.request().url());
    requests.push(url);
    // Fail the page image for one file and the metadata for the next.
    if(url.pathname.endsWith(rows[2].id) && !url.searchParams.has('page'))
      return route.fulfill({json:{kind:'pdf',pages:2,original:'https://example.org/source.pdf'}});
    return route.fulfill({status:503,body:''});
  });
  await page.goto(example,{waitUntil:'domcontentloaded'});
  const frame=page.frameLocator('main > iframe');
  const tap=n=>mobile?n.tap():n.click();
  await frame.locator('#rag-dashboard[data-reader-ready=true]').waitFor({state:'attached'});
  await openArchive(frame,mobile);
  const cards=frame.locator('#municipal-document-results a.layoutDocumentLink');
  await cards.nth(2).waitFor();
  assert.deepEqual(await cards.locator('span').allTextContents(),[
    'ניתן לחפש בטקסט של המסמך.','טקסט לחיפוש אינו זמין. ניתן לפתוח את המקור.',rows[2].snippet
  ]);
  const dialog=frame.locator('#archive-viewer:modal');
  for(const i of [2,0]){
    const link=cards.nth(i);
    await tap(link.locator('small'));
    await dialog.locator('[role=status]').filter({hasText:'לא ניתן'}).waitFor();
    const file=dialog.locator('.av-file');
    assert.ok(await file.isVisible());
    assert.equal(await file.evaluate(n=>n.href),await link.evaluate(n=>n.href));
    assert.equal(await dialog.locator('.av-original').isVisible(),i===2);
    await tap(dialog.locator('.av-close'));
    await dialog.waitFor({state:'hidden'});
  }
  assert.deepEqual(requests.map(u=>[u.pathname.split('/').pop(),u.searchParams.get('page')]),
    [[rows[2].id,null],[rows[2].id,'2'],[rows[0].id,null]]);
  assert.ok(requests.every(u=>!u.searchParams.has('live')));
}

async function check(engine,mobile){
  const browser=await engine.launch();
  try{
    const page=await browser.newPage({viewport:mobile?{width:390,height:844}:{width:1280,height:800},
      isMobile:mobile,hasTouch:mobile,locale:'he-IL'});
    const errors=[];
    page.on('response',r=>{
      if(r.url().startsWith(home)&&r.status()>=400)errors.push(new URL(r.url()).pathname);
    });
    page.on('pageerror',e=>errors.push(e.message));
    page.on('popup',()=>errors.push('Unexpected new tab'));
    await page.goto(example,{waitUntil:'domcontentloaded'});
    const frame=page.frameLocator('main > iframe');
    const find=q=>frame.locator(q);
    const tap=async n=>mobile?n.tap():n.click();
    await find('#rag-dashboard[data-reader-ready=true]').waitFor({state:'attached'});
    await openArchive(frame,mobile);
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
      assert.equal(new URL(await img.evaluate(n=>n.src)).searchParams.get('live'),'1');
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
    await checkPublicPanel(page,mobile);
    assert.deepEqual(errors,[
      '/context-api/reader-source/doc-'+'3'.repeat(20),
      '/context-api/reader-source/doc-'+'1'.repeat(20)
    ]);
    console.log(engine.name(),'public preview URLs, text availability and PDF fallbacks OK');
  }finally{await browser.close()}
}
(async()=>{await check(chromium,false);await check(webkit,true)})().catch(e=>{console.error(e);process.exitCode=1});
