// Exercise startup failure before a real GovMap session. Intercept only the
// local configuration request, leaving tile, provider and geometry responses real.
const {chromium}=require('playwright');
const assert=require('node:assert/strict');
const base=process.argv[2]||'http://127.0.0.1:8769';
const id='intake-kz-tech-5479';
async function check(browser,width,budget){
  const page=await browser.newPage({viewport:{width,height:900},hasTouch:width<600});
  let requests=0;
  try{
    await page.route('**/context-api/map-config',route=>
      ++requests<=budget?route.abort('aborted'):route.continue());
    const url=new URL('/progress-timeline/',base);
    url.search=new URLSearchParams({research:'1',municipality:'municipality-katzrin',view:'records',
      record:id,scope:'record:'+id,event:'record-'+id});
    url.hash='selected-view='+id;
    await page.goto(url.href,{waitUntil:'domcontentloaded'});
    const dash=page.frameLocator('main > iframe');
    if(await page.locator('#reader-welcome').count()){
      await dash.locator('#rag-dashboard[data-reader-ready=true]').waitFor({state:'attached',timeout:60000});
      // Open the mobile map once the actual vote has replaced the initial
      // municipal overview. A new selection starts its own recovery attempt.
      await dash.locator('.pt-decision-map:not([hidden])').waitFor({state:'attached',timeout:60000});
      await dash.locator(width<600?'.r-mobile-map':'.r-open-map').first().click();
    }
    const panel=dash.locator('#narrative-map');
    const strip=dash.locator('.pt-decision-map:visible');
    const retry=strip.locator('.pt-map-retry');
    await strip.waitFor({timeout:70000});
    const start=page.url();
    const title=await strip.locator('strong').first().textContent();
    assert.match(title,/משרדים/);
    if(budget===2){
      await retry.waitFor({timeout:40000});
      assert.equal(requests,2);
      await strip.locator('.pt-map-why').click();
      assert.match(await dash.locator('.pt-map-sources[open]').textContent(),/201000/);
      await dash.locator('.pt-map-sources header button').click();
      await retry.click();
    }
    await panel.locator('xpath=self::*[@data-map-render="rendered"]').waitFor({timeout:55000});
    assert.equal(requests,budget+1);
    assert.equal(await retry.isVisible(),false);
    assert.equal(await strip.locator('strong').first().textContent(),title);
    assert.equal(page.url(),start);
    const gov=page.frames().find(f=>f.url().includes('/govmap-focus.html'));
    assert.equal(await gov.evaluate(()=>window.municipalMapState.focus.town_only),true);
    await strip.locator('[data-map-context]').click();
    await gov.waitForFunction(id=>window.municipalMapState?.status==='rendered'&&
      municipalMapState.focus?.context_owner===id&&municipalMapState.focus.shapes.some(
        s=>s.site_ids?.includes('kz-parcel-201092-5')),id);
    console.log(width,'px, interrupted requests',budget,'selection, sources and later parcel recovered');
  }finally{await page.close();}
}
(async()=>{
  const browser=await chromium.launch();
  try{
    await check(browser,390,2);
    await check(browser,1440,1);
  }finally{await browser.close();}
})().catch(e=>{console.error(e.stack);process.exitCode=1;});
