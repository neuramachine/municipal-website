// Local Reader and published evidence only. No questions are submitted.
const assert = require('node:assert/strict');
const {execFileSync} = require('node:child_process');
const path = require('node:path');
const {chromium, webkit} = require(path.join(execFileSync('npm',['root','-g'],{encoding:'utf8'}).trim(),'playwright'));
const {home} = require('./reader-url.cjs');
const base = home+'progress-timeline/?municipality=municipality-katzrin&view=records';
const route = key => base+'&record=intake-kz-'+key;
const cases = [
  ['yovel-447-ancillary',3,'אישור בתנאים','שתי דירות עצמאיות','דירה אחת בלבד'],
  ['culture-square-cancellation',2,'פסילת המכרז','10.6%','4.7%'],
  ['culture-square-selection',2,'בחירת ההצעה הזולה','אחת','שלוש'],
  ['school-capital-august-2025',1,'אישור תקציבי','1,123,742','1,478,652.40'],
  ['licensing-5302-1-2018-1524',4,'סתירה בין המקורות','אישור בכפוף','דחייה באותה ישיבה'],
  ['planning-5741-4-2024',3,'סתירה בין המקורות','5854','5796'],
  ['planning-5866-1-2023',2,'אישור בתנאים','פיתוח והריסה','לתחילת בניית הדירות'],
  ['planning-5749-3-2024',3,'סתירה בין המקורות','5749-3/2024','5750-3/2024'],
  ['licensing-4902-5-2024',3,'אישור שינוי בבקשה','128 בתנאים','112']
];

async function check(engine){
  const mobile=engine===webkit, browser=await engine.launch();
  try{
    const page=await browser.newPage({locale:'he-IL',isMobile:mobile,hasTouch:mobile,
      viewport:mobile?{width:390,height:844}:{width:1366,height:850}});
    const errors=[];
    page.on('pageerror',e=>errors.push(e.message));
    page.setDefaultTimeout(12000);
    const frame=page.frameLocator('main > iframe');
    const find=s=>frame.locator(s);
    const card=find('#narrative-timeline .pt-selected-decision');
    const change=card.locator('.rc-change');
    async function go(key){
      await page.goto(route(key),{waitUntil:'domcontentloaded'});
      await card.waitFor();
    }
    for(const [key,count,badge,before,after] of cases){
      await go(key);
      assert.equal(await card.locator('.nBadge').first().textContent(),badge,key);
      assert.equal(await card.locator('.rc-conflict').count(),Number(badge==='סתירה בין המקורות'));
      const native=find('.nTimelineEvent[data-event-id="record-intake-kz-'+key+'"]');
      assert.ok((await native.getAttribute('aria-label')).includes(badge),key);
      assert.equal(await find('#narrative-story-picker [data-item-id="intake-kz-'+key+'"] .nBadge').textContent(),badge);
      const toggle=change.locator('summary');
      await toggle.focus();
      await page.keyboard.press('Enter');
      await change.locator('table').waitFor();
      for(const [col,value] of [[2,before],[3,after]]){
        const cells=await change.locator('td:nth-child('+col+')').allTextContents();
        assert.ok(cells.some(c=>c.includes(value)),key+' '+value);
      }
      assert.ok(await change.evaluate(el=>el.scrollWidth<=el.clientWidth+1),key);
      if(key==='yovel-447-ancillary'){
        const pages=await find('.layoutInlineEvidence[data-view-id="record:intake-kz-yovel-447-ancillary"] .layoutInlinePassage')
          .evaluateAll(nodes=>nodes.map(n=>n.dataset.page));
        assert.deepEqual([...new Set(pages)],['4']);
      }
      if(key==='licensing-5302-1-2018-1524'){
        const links=await card.locator('.rc-conflict a').evaluateAll(nodes=>nodes.map(n=>n.href));
        assert.ok(links[0].endsWith('doc-bdfb184272543628d355#page=8'));
        assert.ok(links[1].endsWith('doc-1f4d9aaacd9b88c8bc10'));
        assert.match(await card.locator('.r-passage-links').textContent(),/8/);
      }
      await find('.r-progress').first().click();
      const stages=find('.pt-rail .pt-stage');
      await stages.first().waitFor();
      assert.equal(await stages.count(),count,key);
      if(key==='planning-5741-4-2024')assert.doesNotMatch((await stages.allTextContents()).join(' '),/מגרש (501|509|510)/);
      if(key==='culture-square-cancellation')assert.deepEqual(await stages.locator('.pt-role').allTextContents(),['פסילת המכרז','בחירת ההצעה הזולה']);
      console.log(engine.name(),key,count,'stages');
    }
    await go('yovel-447-july');
    await change.locator('summary').click();
    await change.locator('[data-decision-target="intake-kz-yovel-447-ancillary"]').click();
    await card.locator('.r-title').filter({hasText:'יחידת סמך'}).waitFor();
    await page.goBack();
    await card.locator('.r-title').filter({hasText:'דו־משפחתי'}).waitFor();
    await page.goto(base+'#question=katzrin/yovel-447-home:units',{waitUntil:'domcontentloaded'});
    const preview=find('.pt-question-preview button').first();
    if(mobile)await find('.r-source-toggle').click();
    await preview.click();
    const dialog=find('#source-snapshot-dialog[open]');
    await dialog.locator('img:visible').waitFor();
    assert.ok((await dialog.locator('header a').getAttribute('href')).endsWith('doc-5c3be240b3019e29e58c#page=4'));
    await go('daliyot-head-acceptance');
    assert.equal(await change.count(),0);
    assert.deepEqual(errors,[]);
    console.log(engine.name(),'navigation, question preview and unrelated decision passed');
  }finally{await browser.close();}
}

async function verifyEdition(){
  const {indexChanges}=await import('../site/progress-timeline/decision-changes.js');
  const get=async url=>(await fetch(home+url)).json();
  const [collection,data]=await Promise.all([get('api/presentation?research=1&progress_preview=1'),get('progress-timeline/reviewed.json')]);
  const book=await get('api/resident-content');
  data.editorial={book,conflicts:Object.keys(book.comparisons.conflicts)};
  const matched=indexChanges(collection,data);
  assert.equal(matched.size,24);
  for(const {comparison,chain} of matched.values())assert.ok(comparison && chain.length);
  const id='intake-kz-yovel-447-ancillary', {event}=matched.get(id);
  const copies={...data.source_copies};
  delete copies[Object.keys(copies).find(sha=>sha.startsWith('88bfcf6242093c3e6c0c'))];
  assert.equal(indexChanges(collection,{...data,source_copies:copies}).get(id).comparison,undefined);
  const factory='intake-kz-licensing-5302-1-2018-1524';
  delete copies[matched.get(factory).step.register];
  const unavailable=indexChanges(collection,{...data,source_copies:copies}).get(factory);
  assert.equal(unavailable.comparison,undefined);
  assert.equal(unavailable.step.status,'נדרש בירור');
  for(const invalid of [{observed:'2000-01-01'},{source:{sha:'0'.repeat(64)}},{pages:[5]}]){
    const events={...data.events,[event.id]:{...event,...invalid}};
    assert.ok(!indexChanges(collection,{...data,events}).has(id));
  }
  assert.equal(indexChanges(collection,{...data,issues:data.issues.map(i=>({...i,city:'other'}))}).size,0);
  console.log('Matched records, missing copy and mismatched evidence passed');
}

(async()=>{
  await verifyEdition();
  for(const engine of [chromium,webkit])await check(engine);
})().catch(e=>{console.error(e);process.exitCode=1;});
