// Exercise the same local provider state as a failed background load, without
// relying on the timing of a third-party outage or changing the release gate.
const assert=require('node:assert/strict');
const path=require('node:path');
const {execFileSync}=require('node:child_process');
const {chromium,webkit}=require(path.join(execFileSync('npm',['root','-g'],{encoding:'utf8'}).trim(),'playwright'));
const {home}=require('./reader-url.cjs');

async function check(engine,mobile){
  const browser=await engine.launch();
  try{
    const page=await browser.newPage({locale:'he-IL',isMobile:mobile,hasTouch:mobile,
      viewport:mobile?{width:390,height:844}:{width:1280,height:900}});
    const menu=page.locator('#reader-home .nationalLayers'),layer=menu.locator('[data-national="362"]');
    const retry=menu.locator('[data-retry-layers]');
    const wait=async(provider,status)=>{
      const center=await page.waitForFunction(({provider,status})=>{
        const s=document.querySelector('.rh-map')?.contentWindow?.municipalMapState;
        if(s?.provider===provider&&s.status==='rendered'&&
            (!status||s.layer_statuses.some(l=>l.alias==='michrazim'&&l.status===status)))return s.focus.center;
      },{provider,status});
      return center.jsonValue();
    };
    await page.goto(home+'progress-timeline/?municipality=municipality-katzrin',{waitUntil:'domcontentloaded'});
    await page.locator('[data-tab=area]').click();
    await wait('govmap');
    const directory=page.locator('#reader-home .placeDirectory');
    await directory.locator('summary').click();
    await directory.locator('input').fill('112/2025');
    await directory.locator('[data-area-id="yovel-rmi-112-lot-378"]').click();
    await page.locator('.rh-selected-area').waitFor();
    await menu.locator('summary').click();
    await menu.locator('[data-density=all]').click();
    await layer.click();
    const before=await wait('govmap','enabled');
    assert.ok(await retry.isHidden());
    await page.locator('.rh-provider').click();
    assert.deepEqual(await wait('local','unavailable'),before);
    if(!await menu.evaluate(n=>n.open))await menu.locator('summary').click();
    await retry.waitFor({state:'visible'});
    assert.match(await retry.innerText(),/GovMap/);
    await retry.focus();
    await page.keyboard.press('Enter');
    assert.deepEqual(await wait('govmap','enabled'),before);
    assert.equal(await layer.getAttribute('aria-pressed'),'true');
    assert.ok(await retry.isHidden());
    assert.equal(await page.evaluate(()=>performance.getEntriesByType('navigation').length),1);
    console.log(engine.name(),'selected layer restored at original location without a reload');
  }finally{await browser.close();}
}
(async()=>{await check(chromium,false);await check(webkit,true);})().catch(e=>{console.error(e);process.exitCode=1;});
