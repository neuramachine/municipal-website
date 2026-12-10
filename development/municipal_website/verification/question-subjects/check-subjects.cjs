const fs = require('node:fs');
const assert = require('node:assert/strict');
const {chromium,webkit} = require('playwright');
const path=require('node:path');
const output=__dirname, site=path.resolve(output,'../..');
const validation=require('./classification.json');
const source=new Map();
for(const question of validation.questions){
 if(!source.has(question.city)) source.set(question.city,[]);
 source.get(question.city).push(question);
}
for(const rows of source.values())rows.sort((a,b)=>a.previous_menu_position-b.previous_menu_position);
const subjects=require('../../data/question-subjects.json');
const home='http://127.0.0.1:8769/progress-timeline/';
const audit={};
const key=x=>JSON.stringify([x.kind,x.id]);
const readRows=e=>[...e.querySelectorAll('.pt-subject-section [data-menu-id]')].map(n=>({
  kind:n.dataset.menuKind,id:n.dataset.menuId,title:n.textContent,href:n.getAttribute('href'),audience:n.dataset.audience,
  subject:n.closest('[data-subject]').dataset.subject
}));
const menus={resident:'#pt-resident-questions',decision:'#pt-council-questions'};
async function run(engine,width,inventory){
 const browser=await engine.launch();
 try {
  const p=await browser.newPage({viewport:{width,height:width<600?844:960},hasTouch:width<600});
  p.setDefaultTimeout(20000);
  const errors=[];
  p.on('pageerror',err=>errors.push(err.message));
  await p.route(/^https:\/\//,route=>route.abort());
  await p.goto(home,{waitUntil:'domcontentloaded'});
  const f=p.frameLocator('main>iframe'), h=f.locator('.pt-question-header');
  await h.locator('.pt-subject-choice').first().waitFor({state:'attached'});
  const picker=f.locator('#narrative-municipality');
  if(inventory){
   const data=JSON.parse(await f.locator('#decision-collection').textContent());
   const post=new Map(data.topic_graph.assignments.map(x=>[x.episode_id,x.topic_ids]));
   for(const decision of validation.decisions)
     assert.deepEqual(post.get(decision.id),decision.published_topics,decision.id);
   const subjectNames=new Map(data.topic_graph.nodes.filter(n=>n.kind==='category').map(n=>[n.id,n.label_he]));
   subjectNames.set('overview','תמונה כללית');
   audit.graph={decisions:post.size,changed:validation.decisions.length,roots:subjectNames.size-1};
   const cityInfo={};
   const cities=await picker.locator('option').evaluateAll(nodes=>nodes.map(n=>n.value).filter(Boolean));
   for(const city of cities){
    await picker.selectOption(city);
    await f.locator('#pt-resident-questions[data-municipality-id="'+city+'"]').waitFor({state:'attached'});
    const actual=await h.evaluate(readRows), expected=source.get(city)||[], lookup=new Map(actual.map(x=>[key(x),x]));
    assert.equal(actual.length,expected.length,city);assert.equal(lookup.size,actual.length,city);
    const byGroup=new Map();
    for(const q of expected){
     const row=lookup.get(key(q));assert.ok(row,city+': '+q.id);
     assert.equal(row.title,q.title);assert.equal(row.audience,q.audience);
     const dest=q.previous_destination;
     if(dest){
      const next=new URL(row.href,home);
      assert.equal(next.hash.slice(1),dest.fragment,q.id);assert.equal(next.pathname,dest.path,q.id);
      if('record' in dest){
       assert.equal(next.searchParams.get('record'),dest.record,q.id);
       assert.equal(next.searchParams.get('answer'),dest.answer,q.id);
       assert.equal(next.searchParams.get('municipality'),q.city,q.id);
      }
     } else assert.equal(row.href,null);
     assert.equal(row.subject,q.final,q.id);
     const g=q.audience+'/'+row.subject;
     if(!byGroup.has(g))byGroup.set(g,[]);byGroup.get(g).push(key(q));
    }
    for(const [group,ids] of byGroup){
     const [aud,sub]=group.split('/');
     assert.deepEqual(actual.filter(q=>q.audience===aud&&q.subject===sub).map(key),ids,city+' '+group);
     const choice=f.locator(menus[aud]+' .pt-subject-choice[data-subject="'+sub+'"]');
     assert.equal(await choice.locator('.pt-subject-count').textContent(),String(ids.length));
     assert.equal(await choice.locator('span').first().textContent(),subjectNames.get(sub));
    }
    assert.equal(await h.locator('.pt-subject-choice').count(),byGroup.size);
    for(const [aud,sel] of Object.entries(menus))
      assert.equal(await f.locator(sel).evaluate(n=>n.hidden),!actual.some(q=>q.audience===aud));
    if(actual.length)cityInfo[city]={resident:actual.filter(q=>q.audience==='resident').length,decision:actual.filter(q=>q.audience==='decision').length,groups:byGroup.size};
   }
   assert.equal(Object.keys(cityInfo).length,source.size);
   audit.inventory={cities:cities.length,citiesWithQuestions:Object.keys(cityInfo).length,citiesByCount:cityInfo,total:Object.values(cityInfo).reduce((a,q)=>a+q.decision+q.resident,0),countsLabelsTargetsAndOrder:true};
   await p.goto(home,{waitUntil:'domcontentloaded'});
  }
  await h.locator('.pt-subject-choice').first().waitFor({state:'attached'});
  assert.equal(await h.locator(':scope > details[open]').count(),0);
  const panel=f.locator(menus.resident), other=f.locator(menus.decision);
  const target=panel.locator('.pt-subject-choice[data-subject="education"]');
  await panel.locator('summary').click();await target.waitFor();
  const menuBox=panel.locator('.layoutQuestionMenu');
  const bounds=await menuBox.boundingBox();assert.ok(bounds.x>=-1&&bounds.x+bounds.width<=width+1,'menu clips');
  if(width===1440)await menuBox.screenshot({path:output+'/desktop-subjects.png'});
  await target.focus();await p.keyboard.press('Enter');
  const sel=panel.locator('.pt-subject-section:visible');
  assert.equal(await sel.getAttribute('data-subject'),'education');
  const back=sel.locator('.pt-subject-back'), filter=sel.locator('input');
  assert.ok(await back.evaluate(n=>n===n.ownerDocument.activeElement));
  await filter.fill('xyz-nomatch');assert.equal(await sel.locator('[data-menu-id]:visible').count(),0);
  await sel.getByText('לא נמצאו שאלות מתאימות').waitFor();
  await filter.fill('');assert.ok(await sel.locator('[data-menu-id]:visible').count()>10);
  const sample=sel.locator('[data-menu-id="katzrin/early-years"]');await filter.fill('מסגרת לילד');
  assert.ok(await sample.isVisible());await filter.fill('');
  await back.click();assert.ok(await target.evaluate(n=>n===n.ownerDocument.activeElement));
  await p.keyboard.press('Escape');assert.equal(await panel.evaluate(n=>n.open),false);
  await other.locator('summary').click();
  await other.locator('.pt-subject-choice[data-subject="municipal_taxes"]').click();
  const decisionGroup=other.locator('.pt-subject-section:visible');
  if(width===390)await menuBox.or(other.locator('.layoutQuestionMenu')).filter({visible:true}).screenshot({path:output+'/phone-decisions.png'});
  const decision=decisionGroup.locator('[data-menu-id="katzrin/tax:business-assessment"]');
  const title=await decision.textContent();await decision.click();
  const modal=f.locator('#pt-dialog[open]');
  await modal.getByRole('heading',{name:title,exact:true}).waitFor();
  await f.locator('#narrative-timeline-detail[data-episode-id="intake-kz-arnona-order-2027"]').waitFor();
  await p.keyboard.press('Escape');await modal.waitFor({state:'hidden'});
  await panel.locator('summary').click();await target.click();const serviceTitle=await sample.textContent();await sample.click();
  await modal.getByRole('heading',{name:serviceTitle,exact:true}).waitFor();
  await p.keyboard.press('Escape');await modal.waitFor({state:'hidden'});
  const search=f.locator('#ask-question');await search.click();await search.fill(title);
  const match=f.locator('#municipal-menu-matches [data-menu-id="katzrin/tax:business-assessment"]');
  await match.waitFor();
  assert.ok((await match.innerText()).includes('ארנונה, אגרות והיטלים'));
  await match.click();await modal.getByRole('heading',{name:title,exact:true}).waitFor();
  await p.keyboard.press('Escape');await modal.waitFor({state:'hidden'});
  const tree=f.locator('#narrative-topics-panel');await tree.locator('summary').first().click();
  await tree.locator('[data-topic-id="municipal_taxes"]').click();
  const result=f.locator('#narrative-story-picker [data-item-kind="record"]');
  await result.first().waitFor({state:'attached'});
  const treeIds=await result.evaluateAll(ns=>ns.map(n=>n.dataset.itemId));
  assert.ok(treeIds.includes('intake-kz-arnona-order-2027'));
  assert.ok(!treeIds.includes('intake-kz-operating-budget-2026'));
  assert.equal(treeIds.length,Object.entries(subjects.decisions).filter(([id,c])=>id.startsWith('intake-kz-')&&c.subject==='municipal_taxes').length);
  await tree.locator('[data-topic-id="transport"]').click();
  assert.ok(await f.locator('#narrative-story-picker [data-item-id="intake-kz-tender-lighting-disqualification"]').count());
  await picker.selectOption('municipality-harish');
  await panel.locator('[data-menu-id="city-question:harish:update"]').waitFor({state:'attached'});
  await panel.locator('summary').click();
  const native=panel.locator('[data-menu-id="city-question:harish:update"]');
  const nativeSub=await native.evaluate(n=>n.closest('section[data-subject]').dataset.subject);
  await panel.locator('button.pt-subject-choice[data-subject="'+nativeSub+'"]').click();
  await native.click();await f.locator('#question-answer-dialog[open]').waitFor();
  assert.equal(await f.locator('#narrative-timeline-detail').getAttribute('data-episode-id'),'minutes-knafei-ruach');
  assert.deepEqual(errors,[]);
  audit['browser'+width]={engine:engine.name(),width,subjectNavigation:true,keyboardFocus:true,subjectFilter:true,originalAnswersAndDecisions:true,search:true,taxDecisionIds:treeIds,menuBounds:bounds};
 } finally {await browser.close();}
}
async function checkEditedQuestion() {
  const browser = await webkit.launch();
  try {
    const page = await browser.newPage({viewport:{width:320,height:690},hasTouch:true});
    await page.route(/^https:\/\//, route => route.abort());
    await page.route('**/progress-timeline/reviewed.json', async route => {
      const response = await route.fetch(), data = await response.json();
      const row = data.menu_questions.find(q => q.id === 'katzrin/tax:business-assessment');
      row.title += ' (בדיקת שינוי נוסח)';
      await route.fulfill({response,json:data});
    });
    await page.goto(home,{waitUntil:'domcontentloaded'});
    const frame = page.frameLocator('main>iframe'), menu = frame.locator(menus.decision);
    const extra = menu.locator('button.pt-subject-choice[data-subject="unclassified"]');
    await extra.waitFor({state:'attached'});
    await menu.locator('summary').click();
    await extra.click();
    await menu.locator('[data-menu-id="katzrin/tax:business-assessment"]').waitFor();
    assert.equal(await menu.locator('.pt-subject-section:visible [data-menu-id]:visible').count(),1);
    await menu.locator('.pt-subject-back:visible').click();
    await menu.locator('button.pt-subject-choice[data-subject="municipal_taxes"]').click();
    const dimensions = await menu.locator('.pt-subject-section:visible input').evaluate(input => ({
      font:parseFloat(getComputedStyle(input).fontSize), height:input.offsetHeight,
      documentWidth:input.ownerDocument.documentElement.scrollWidth,
      viewport:input.ownerDocument.documentElement.clientWidth,
    }));
    assert.ok(dimensions.font >= 16 && dimensions.height >= 44);
    assert.equal(dimensions.documentWidth, dimensions.viewport);
    audit.smallPhone = {changedQuestionRemainsAccessible:true,...dimensions};
  } finally {
    await browser.close();
  }
}

async function main() {
  await run(chromium,1440,true);
  await run(webkit,390,false);
  await checkEditedQuestion();
  fs.writeFileSync(output+'/checks.json',JSON.stringify(audit,null,2)+'\n');
  console.log(audit.inventory.total,'questions verified on',audit.inventory.cities,'city selections.');
}
main().catch(error => {console.error(error);process.exitCode=1;});
