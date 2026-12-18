// Exercise the published catalogue with isolated browser storage. Topic browsing
// needs neither map tiles nor a generated answer.
const assert=require('node:assert/strict');
const path=require('node:path');
const {execFileSync}=require('node:child_process');
const {chromium,webkit}=require(path.join(execFileSync('npm',['root','-g'],{encoding:'utf8'}).trim(),'playwright'));
const {home}=require('./reader-url.cjs');
const base=home+'progress-timeline/?municipality=municipality-katzrin&section=';
const storage='reader.follows.v1.municipality-katzrin';

async function check(engine,mobile){
  const browser=await engine.launch();
  try{
    const page=await browser.newPage({viewport:mobile?{width:390,height:844}:{width:1366,height:900},
      isMobile:mobile,hasTouch:mobile,locale:'he-IL'});
    page.setDefaultTimeout(8000);
    const errors=[];
    page.on('pageerror',e=>errors.push(e.message));
    await page.route(url=>url.origin!==new URL(home).origin,r=>r.abort());
    await page.route('**/context-api/ask',r=>{errors.push('Unexpected request');return r.abort();});
    const get=s=>page.locator(s),frame=page.frameLocator('main>iframe');
    const article=frame.locator('#pt-dialog[open][data-view=tracking]');
    const answer=frame.locator('#pt-dialog[open][data-view=question]');
    const query=get('#rh-query');
    const browse=get('[data-tab=topics]');
    const saved=()=>page.evaluate(key=>Object.keys(JSON.parse(localStorage.getItem(key)||'{}')).sort(),storage);
    const cards=get('.rh-subject-card');
    const reflow=async()=>{
      await page.evaluate(()=>document.fonts.ready);
      const overflow=await page.evaluate(()=>[...document.querySelectorAll('#reader-home,.rh-tabs,.rh-quick-links,.rh-subject-card,.rh-topic-tools,.rh-caption')]
        .filter(n=>n.scrollWidth>n.clientWidth+1).map(n=>n.className||n.id));
      assert.deepEqual(overflow,[]);
    };
    await page.goto(home+'progress-timeline/',{waitUntil:'domcontentloaded'});
    await browse.click();
    assert.equal(await browse.innerText(),'לפי נושא');
    assert.equal(await get('.rh-tabs [data-tab=projects]').count(),0);
    await get('.rh-feature').first().waitFor();
    assert.equal(await get('.rh-feature').count(),6);
    await reflow();
    await get('.rh-directory-link').click();
    await get('.rh-project').first().waitFor();
    while(await get('#rh-content>button.rh-more:visible').count())await get('#rh-content>button.rh-more').click();
    const links=await get('.rh-project .rh-project-title').evaluateAll(nodes=>nodes.map(a=>a.href));
    assert.equal(new Set(links).size,180);
    await get('.rh-filter').selectOption('budget');
    assert.ok((await get('.rh-kinds').allTextContents()).every(t=>t.includes('תקציב ומימון')));
    await page.goBack();
    await get('[data-topic=education]').click();
    assert.equal(page.url(),base+'topics-education');
    const registration=get('.rh-quick-links a').first();
    assert.match(await registration.innerText(),/רושמים ילד/);
    await registration.click();
    await frame.locator('#pt-dialog[open][data-view=service-question] .qaClose').click();
    await registration.waitFor();
    const school=cards.filter({hasText:'דרכי נעם'}),bus=cards.filter({hasText:'הצבי בקשת'});
    for(const card of [bus,school]){
      await card.locator('.rh-question').click();
      await answer.waitFor();
      const url=page.url();
      await answer.locator('a[href*="tracking="]').click();
      await article.waitFor();
      assert.equal(await article.locator('h2').innerText(),await card.locator('h4').textContent());
      assert.ok(await article.locator('.r-gap').isVisible());
      if(card===bus)assert.match(await article.locator('.r-gap').innerText(),/מי זכאי לנסוע/);
      await article.locator('.qaClose').click();
      await answer.waitFor();
      assert.equal(page.url(),url);
      await answer.locator('.qaClose').click();
      await card.waitFor();
    }
    await school.locator('.rh-project-title').click();
    await article.locator('.rq-resident-links summary').click();
    await article.locator('.rq-resident-links a').first().click();
    await answer.locator('.qaClose').click();
    await article.locator('.rq-follow').click();
    await article.locator('.qaClose').click();
    await school.waitFor();
    assert.equal(await school.locator('.rh-follow').getAttribute('aria-pressed'),'true');
    assert.equal(await get('.rh-topic-tools .rh-follow').getAttribute('aria-pressed'),'false');
    await get('.rh-topic-tools .rh-follow').click();
    assert.deepEqual(await saved(),['project:katzrin/noam','topic:education']);
    await get('#rh-saved').click();
    await get('#rh-content>.rh-project').nth(1).waitFor();
    assert.equal(await get('.rh-changed').count(),0);
    await page.goBack();
    await get('.rh-topic-tools .rh-all').click();
    assert.equal(await get('.rh-filter').inputValue(),'education');
    await page.goBack();
    await get('.rh-topic-stories a[href$="-event-4057"]').click();
    await get('.rh-insight').waitFor();
    await page.goBack();
    await registration.waitFor();
    await page.goForward();
    await get('.rh-insight').waitFor();
    await page.goBack();
    await get('.rh-more-subjects summary').first().click();
    await get('.rh-more-subjects .rh-project-title').first().waitFor();
    await get('[data-tab=home]').click();
    await query.fill('דרכי נעם');
    await get('#rh-content>.rh-project .rh-project-title').first().click();
    assert.match(await article.locator('h2').innerText(),/^דרכי נעם/);
    await article.locator('.qaClose').click();
    await query.waitFor();
    assert.equal(await query.inputValue(),'דרכי נעם');
    await browse.click();
    const topics=await get('[data-topic]').evaluateAll(nodes=>nodes.map(n=>n.dataset.topic));
    const services=new Set();
    if(mobile)await page.setViewportSize({width:320,height:700});
    for(const key of topics){
      const tile=get('[data-topic="'+key+'"]');
      if(!(await tile.isVisible()))await get('#rh-content .rh-alternate>summary').first().click();
      await tile.click();
      await get('#rh-content .rh-back').waitFor();
      await reflow();
      for(const href of await get('.rh-quick-links a[href*="service-question="]').evaluateAll(nodes=>nodes.map(a=>a.href)))services.add(href);
      if(key==='planning')assert.match(await cards.first().innerText(),/רובע 12/);
      if(key==='safety'){
        assert.match(await get('.rh-quick-links').innerText(),/מרחב מוגן/);
        await cards.filter({hasText:'שיפוץ המקלטים'}).locator('.rh-project-title').click();
        assert.match(await article.locator('h2').innerText(),/מקלטים/);
        await article.locator('.qaClose').click();
        await get('.rh-topic-stories a[href$="-event-rising-lion"]').waitFor();
        assert.equal(await get('.rh-topic-tools').count(),0);
      }
      // Exercise both paths without pushing two more entries per topic
      // in a rapid loop (WebKit rate-limits history writes).
      if(key==='education')await get('#rh-content .rh-back').click();
      else await page.goBack();
      await get('.rh-feature').first().waitFor();
    }
    assert.equal(services.size,44);
    // Simulate an edition missing the emergency source, in this page alone.
    await page.route('**/progress-timeline/reviewed.json',async route=>{
      const response=await route.fetch(),data=await response.json();
      const hash=Object.keys(data.source_copies).find(h=>h.startsWith('6d8d879f'));
      assert.ok(hash);
      delete data.source_copies[hash];
      await route.fulfill({response,json:data});
    },{times:1});
    await page.goto(base+'topics-safety',{waitUntil:'domcontentloaded'});
    await get('.rh-quick-links').waitFor();
    assert.equal(await cards.count(),0);
    assert.equal(await get('.rh-topic-stories').count(),0);
    assert.deepEqual(errors,[]);
    console.log(engine.name(),topics.length,'topic routes,',services.size,'services, 180 overviews, search, nested returns, follows and missing source passed');
  }finally{await browser.close();}
}
(async()=>{await check(chromium,false);await check(webkit,true);})().catch(e=>{console.error(e);process.exitCode=1;});
