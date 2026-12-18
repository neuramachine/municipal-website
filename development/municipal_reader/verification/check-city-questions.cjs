// Local Reader. The test browser owns its storage and simulates a missing
// citation in its own catalogue response. No edit to a release or resident data.
const assert=require('node:assert/strict');
const path=require('node:path');
const {execFileSync}=require('node:child_process');
const {chromium,webkit}=require(path.join(execFileSync('npm',['root','-g'],{encoding:'utf8'}).trim(),'playwright'));
const {home}=require('./reader-url.cjs');

const base=home+'progress-timeline/';
const list=base+'?municipality=municipality-katzrin&section=insights';
const storage='reader.follows.v1.municipality-katzrin';
const facts={
  housing:['1,280','80,010','14.6%','1,229'],
  moves:['+34','+53','-23','402'],
  water:['48,440','26,474','126,080','154,441'],
  waste:['2.10','1.79','14.6%','15.7%','6,223'],
  earnings:['11,844','15,140','3,296','21.8%','26.8%','0.6%'],
  schools:['24 כיתות','2021/22','1,435','243','212'],
  finance:['68 אגורות'],streets:['68.75%'],seniors:['שש שעות','324','374','406','17.4%']
};
async function check(engine,mobile){
  const browser=await engine.launch();
  try{
    const page=await browser.newPage({viewport:mobile?{width:390,height:844}:{width:1366,height:900},
      locale:'he-IL',isMobile:mobile,hasTouch:mobile});
    page.setDefaultTimeout(10000);
    const errors=[];
    page.on('pageerror',e=>errors.push(e.message));
    await page.route('**/context-api/ask',route=>{errors.push('Unexpected search submission');return route.abort();});
    const open=url=>page.goto(url,{waitUntil:'domcontentloaded'});
    const frame=page.frameLocator('main>iframe');
    const cards=page.locator('.rh-insight-card');
    const article=page.locator('.rh-insight');
    const back=async()=>{await page.goBack();await article.waitFor();};
    const reflow=async()=>{
      await page.evaluate(()=>document.fonts.ready);
      const overflow=await page.evaluate(()=>[...document.querySelectorAll('#reader-home,.rh-tabs,.rh-insight-views,.rh-insight,.rh-comparison,.rh-insight-card')]
        .filter(e=>e.scrollWidth>e.clientWidth+1).map(e=>e.id||e.className));
      assert.deepEqual(overflow,[]);
    };
    await open(base);
    await page.locator('[data-tab=insights]').click();
    await cards.first().waitFor();
    assert.equal(page.url(),list);
    assert.equal(await cards.count(),Object.keys(facts).length);
    await reflow();
    const search=page.locator('#rh-query');
    await search.fill('מרכז יום');
    await search.press('Enter');
    assert.equal(await cards.count(),1);
    await cards.first().locator('h3 a').click();
    await article.waitFor();
    assert.equal(page.url(),list+'-seniors');
    await article.locator('.rh-insight-return').click();
    for(const [id,expected] of Object.entries(facts)){
      await page.locator('.rh-insight-card h3 a[href$="-'+id+'"]').click();
      await article.waitFor();
      assert.equal(page.url(),list+'-'+id);
      const content=await article.innerText();
      for(const fact of expected)assert.ok(content.includes(fact),id+' missing '+fact);
      assert.doesNotMatch(content,/NaN|undefined|Infinity/);
      assert.equal(await article.locator('.rh-insight-part:not(:has(.rh-insight-sources a[href]))').count(),0);
      const rows=article.locator('.rh-comparison tbody tr');
      assert.ok(await rows.count()>=2);
      assert.equal(await rows.locator(':is(th,td):empty').count(),0);
      assert.equal(await article.locator('details p').count(),['schools','seniors'].includes(id)?2:1);
      assert.equal(await article.locator('.rh-insight-related .rh-question').count(),4);
      assert.ok(await article.locator('.rh-insight-sources a').count()>=5);
      assert.ok(await article.locator('.rh-insight-gap').isVisible());
      await article.locator('summary').click();
      assert.ok(await article.locator('details p').first().isVisible());
      await reflow();
      if(mobile){
        await page.setViewportSize({width:320,height:700});
        await reflow();
        await page.setViewportSize({width:390,height:844});
      }
      await page.goBack();
      await cards.first().waitFor();
    }
    await page.goBack();
    await article.waitFor();
    assert.equal(page.url(),list+'-seniors');
    await page.goBack();
    await cards.first().waitFor();
    assert.equal(await cards.count(),1);
    assert.equal(await search.inputValue(),'מרכז יום');
    assert.ok(!JSON.stringify(await page.evaluate(()=>history.state)).includes('מרכז יום'));
    await page.goBack();
    await page.locator('.rh-overview').waitFor();
    await search.fill('מקומות בבתי הספר');
    const hit=page.locator('.rh-insight-hit[href$="-schools"]');
    await hit.click();
    await article.waitFor();
    await page.goBack();
    await hit.waitFor();
    assert.equal(await search.inputValue(),'מקומות בבתי הספר');
    await hit.click();
    await article.waitFor();
    await page.reload({waitUntil:'domcontentloaded'});
    await article.waitFor();
    const related=article.locator('.rh-insight-related');
    for(const cls of ['.rh-question','.rh-project-title']){
      await related.locator(cls).first().click();
      await frame.locator('#pt-dialog[open]').waitFor();
      await back();
    }
    await related.locator('.rh-link').first().click();
    await frame.locator('.pt-selected-decision a[href$="insights-schools"]').first().click();
    await article.waitFor();
    assert.equal(page.url(),list+'-schools');
    const follow=article.locator('.rh-follow');
    await follow.click();
    await page.locator('#rh-saved').click();
    await cards.first().waitFor();
    await page.reload({waitUntil:'domcontentloaded'});
    await cards.first().waitFor();
    assert.equal(await cards.count(),1);
    assert.equal(await cards.locator('.rh-changed').count(),0);
    assert.equal(await cards.locator('.rh-follow').getAttribute('aria-pressed'),'true');
    // Only a prior revision should produce a notification. Keep it unread
    // when the source is unavailable, and clear it only on acknowledgement.
    await page.evaluate(key=>localStorage.setItem(key,JSON.stringify({'insight:schools':'earlier'})),storage);
    await page.route('**/progress-timeline/reviewed.json',async route=>{
      const response=await route.fetch();
      const data=await response.json();
      const permit=Object.keys(data.source_copies).find(hash=>hash.startsWith('56272f52'));
      assert.ok(permit);
      delete data.source_copies[permit];
      await route.fulfill({response,json:data});
    },{times:1});
    await open(list+'-schools');
    await cards.first().waitFor();
    assert.equal(await cards.count(),Object.keys(facts).length-1);
    assert.equal(await article.count(),0);
    assert.match(await page.locator('#rh-feedback').innerText(),/אינה זמינה/);
    await open(base);
    await page.locator('#rh-updates').click();
    await cards.locator('.rh-changed').click();
    assert.equal(await cards.locator('.rh-changed').count(),0);
    await open(base);
    await page.locator('.rh-overview').waitFor();
    await page.locator('#rh-saved').click();
    await cards.first().waitFor();
    assert.equal(await cards.locator('.rh-changed').count(),0);
    await cards.locator('.rh-follow').click();
    await page.locator('.rh-empty').waitFor();
    assert.equal(await page.evaluate(key=>localStorage.getItem(key),storage),'{}');
    await open(list);
    const views=page.locator('.rh-insight-views');
    const current=views.locator('[aria-current=page]');
    await current.waitFor();
    assert.equal(await current.innerText(),'מגמות ושינויים');
    await search.fill('4057');
    await search.press('Enter');
    await cards.locator('h3 a[href$="-event-4057"]').waitFor();
    assert.equal(await cards.count(),1);
    await views.locator('a[href$="-events"]').click();
    assert.equal(page.url(),list+'-events');
    assert.equal(await current.innerText(),'אירועים מרכזיים');
    assert.equal(await cards.count(),3);
    await reflow();
    const resolution=list+'-event-4057';
    for(const [id,terms] of [
      ['district12',['65 דירות','200 הדירות','5876']],
      ['rising-lion',['שני מיליון','283 אלף','נווה וגמלא']],
      ['4057',['27.8','13.91','79/2026','864','50 מיליון']]
    ]){
      await cards.locator('h3 a[href$="-event-'+id+'"]').click();
      await article.waitFor();
      const content=await article.innerText();
      for(const value of terms)assert.ok(content.includes(value),id+' missing '+value);
      assert.equal(await article.locator('.rh-insight-part:not(:has(.rh-insight-sources a[href]))').count(),0);
      assert.ok(await related.locator('.rh-link').count());
      await reflow();
      if(id!=='4057'){
        await article.locator('.rh-insight-return').click();
        assert.equal(page.url(),list+'-events');
      }
    }
    assert.equal(await related.locator('.rh-link small').count(),3);
    assert.equal(await article.locator('.rh-insight-sources a[href$="#page=82"]').count(),2);
    await related.locator('a[href$="insights-schools"]').click();
    assert.equal(page.url(),list+'-schools');
    await related.locator('a[href$="insights-event-4057"]').click();
    assert.equal(page.url(),resolution);
    await article.locator('.rh-event-decisions').click();
    assert.equal(await related.locator('h3:focus').innerText(),'החלטות קשורות');
    assert.ok(await related.locator('.rh-link').first().evaluate(a=>a.getBoundingClientRect().top<innerHeight));
    await related.locator('.rh-link').first().click();
    await frame.locator('.pt-selected-decision a[href$="insights-event-4057"]').first().click();
    await article.waitFor();
    assert.equal(page.url(),resolution);
    await follow.click();
    await page.locator('#rh-saved').click();
    await cards.locator('h3 a[href$="-event-4057"]').click();
    assert.equal(await follow.getAttribute('aria-pressed'),'true');
    await follow.click();
    assert.equal(await page.evaluate(key=>localStorage.getItem(key),storage),'{}');
    await page.route('**/progress-timeline/reviewed.json',async route=>{
      const response=await route.fetch();
      const data=await response.json();
      const tender=Object.keys(data.source_copies).find(hash=>hash.startsWith('26b3047e'));
      assert.ok(tender);
      delete data.source_copies[tender];
      await route.fulfill({response,json:data});
    },{times:1});
    await open(resolution);
    await cards.first().waitFor();
    assert.equal(await cards.count(),2);
    assert.equal(await article.count(),0);
    assert.match(await page.locator('#rh-feedback').innerText(),/אינה זמינה/);
    await views.locator('a[href$="=insights"]').click();
    assert.equal(await cards.count(),Object.keys(facts).length);
    assert.deepEqual(errors,[]);
    console.log(engine.name(),mobile?'mobile':'desktop','passed');
  }finally{await browser.close();}
}
(async()=>{
  await check(chromium,false);
  await check(webkit,true);
})().catch(e=>{console.error(e);process.exitCode=1;});
