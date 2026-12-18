// Run with the local Reader and globally installed Playwright.
const assert=require('node:assert/strict');
const {execFileSync}=require('node:child_process');
const path=require('node:path');
const {chromium,webkit}=require(path.join(execFileSync('npm',['root','-g'],{encoding:'utf8'}).trim(),'playwright'));
const {example,home}=require('./reader-url.cjs');

async function check(engine,views){
  const mobile=engine===webkit, browser=await engine.launch();
  try{
    const page=await browser.newPage({locale:'he-IL',isMobile:mobile,hasTouch:mobile,
      viewport:mobile?{width:390,height:844}:{width:1366,height:850}});
    await page.route('**/_account/activity',r=>r.fulfill({status:204}));
    const frame=page.frameLocator('main>iframe');
    const url=new URL(example);
    for(const [id,crop,full] of [
      ['intake-kz-daliyot-head-acceptance',true,false],
      ['intake-kz-gamla-week',true,true],
      ['intake-kz-gamla-gates',false,true]
    ]){
      for(const [key,value] of Object.entries({record:id,scope:'record:'+id,event:'record-'+id}))url.searchParams.set(key,value);
      await page.goto(url.href,{waitUntil:'domcontentloaded'});
      await page.locator('#reader-welcome').waitFor({state:'hidden'});
      if(mobile)await frame.locator('#layout-decision-sources').tap();
      const panel=frame.locator('#narrative-timeline-detail .layoutInlineEvidence[data-view-id="record:'+id+'"]');
      await panel.waitFor();
      const text=views['record:'+id].text_he.trim();
      assert.ok(text);
      assert.deepEqual(await panel.locator('.layoutSourceQuote:visible').allTextContents(),[text],id);
      assert.equal(await panel.locator('svg.nEvidenceCrop').count()>0,crop,id);
      assert.equal(await panel.locator('img.nEvidenceCrop').count()>0,full,id);
      const button=panel.locator('.layoutSnapshotZoom').first();
      if(mobile)await button.tap();
      else await button.click();
      await frame.locator('#source-snapshot-dialog[open] img:visible').waitFor();
      console.log(engine.name(),id,'excerpt and zoom passed');
    }
  }finally{await browser.close();}
}

(async()=>{
  const response=await fetch(home+'api/presentation?research=1&progress_preview=1');
  assert.equal(response.status,200);
  const {views}=(await response.json()).item_source_passages;
  for(const engine of [chromium,webkit])await check(engine,views);
})().catch(e=>{console.error(e);process.exitCode=1;});
