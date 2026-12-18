// Local catalogue, archived evidence and browser-local follows only.
const assert=require('node:assert/strict');
const {createHash}=require('node:crypto');
const {execFileSync}=require('node:child_process');
const path=require('node:path');
const {chromium,webkit}=require(path.join(execFileSync('npm',['root','-g'],{encoding:'utf8'}).trim(),'playwright'));
const {home}=require('./reader-url.cjs');
const city='municipality-katzrin', base=home+'progress-timeline/?municipality='+city;
const feed=base+'&section=finance', dashboard=base+'&view=records';
const references=[
  ['613',['gamla']],['תב"ר 614',['eitan']],['59/2025',['gamla']],['4502170162',['streets']],
  ['הזמנה 4502343952',['streets']],['70-10-01-24',['streets']],['החלטה 4057',['development','recycling']],
  ['החלטת ממשלה 4057 סעיף 16',['recycling']]
];

async function checkEdition(){
  const {financeIndex,financeMatches}=await import('../site/progress-timeline/finance.js');
  const {normalize}=await import('../../municipal_website/site/progress-timeline/menu-search.js');
  const get=async url=>(await fetch(home+url)).json();
  const data=await get('progress-timeline/reviewed.json');
  const collection=await get('api/presentation?research=1&progress_preview=1');
  const items=financeIndex(data,collection,city);
  const ids=items.map(i=>i.id);
  const reviewed=require('./finance/review.json').items.filter(i=>i.result==='confirmed');
  assert.deepEqual(ids,reviewed.map(i=>i.case));
  assert.equal(new Set(ids).size,8);
  const files=new Set();
  for(const item of items){
    assert.ok(item.projects.every(id=>data.issues.some(i=>i.id===id&&i.city===city)));
    assert.ok(item.questions.every(id=>data.questions.some(q=>q.id===id&&q.city===city)));
    if(item.transfer)assert.ok(item.transfer.every(([,qid])=>item.questions.includes(qid)));
    if(item.related)assert.ok(ids.includes(item.related[0]));
    for(const [, ,refs] of item.steps)for(const [,sha] of refs)files.add(sha);
  }
  for(const sha of files){
    const response=await fetch(home+'context-api/corpus-source/'+data.source_copies[sha]);
    assert.equal(response.status,200,sha);
    assert.equal(createHash('sha256').update(Buffer.from(await response.arrayBuffer())).digest('hex'),sha);
  }
  for(const [term,expected] of [...references,['45023439',[]],['2025',[]],['רחוב 613',[]],['613 614',[]]]){
    assert.deepEqual(financeMatches(items,term,normalize,true).map(i=>i.id),expected,term);
  }
  assert.deepEqual(financeIndex(data,collection,'other'),[]);
  const copies={...data.source_copies};
  delete copies[[...files].find(s=>s.startsWith('423f8e7'))];
  assert.deepEqual(financeIndex({...data,source_copies:copies},collection,city).map(i=>i.id),ids.filter(id=>id!=='streets'));
  const key=data.records.find(r=>r.id==='intake-kz-school-capital-august-2025').milestone;
  for(const changed of [{pages:[2]},{observed:'2020-01-01'},{record:'other'},{source:{sha:'abc'}}]){
    const events={...data.events,[key]:{...data.events[key],...changed}};
    assert.deepEqual(financeIndex({...data,events},collection,city).map(i=>i.id),ids.slice(2));
  }
  console.log('Verified',items.length,'cases,',files.size,'original files, exact references and missing/mismatched evidence');
  return items;
}

async function checkBrowser(engine,items){
  const mobile=engine===webkit, browser=await engine.launch();
  try{
    const page=await browser.newPage({isMobile:mobile,hasTouch:mobile,locale:'he-IL',
      viewport:mobile?{width:390,height:844}:{width:1366,height:870}});
    page.setDefaultTimeout(9000);
    const errors=[];
    page.on('pageerror',e=>errors.push(e.message));
    await page.route('**/*',r=>{
      const request=r.request();
      if(request.url().includes('/context-api/ask'))errors.push('Unexpected answer request');
      return request.method()==='GET'&&request.url().startsWith(home)?r.continue():r.abort();
    });
    const frame=page.frameLocator('main > iframe');
    const dialog=frame.locator('#pt-dialog[open]');
    const close=()=>dialog.locator('.qaClose').click();
    const show=async id=>{
      await frame.locator('#pt-dialog[open][data-question-key="finance~'+id+'"] .rf-view').waitFor();
      assert.equal(new URL(page.url()).hash,'#finance='+id);
    };
    const goto=url=>page.goto(url,{waitUntil:'domcontentloaded'});
    const cards=page.locator('.rh-finance');
    await goto(base);
    await page.locator('[data-tab=finance]').click();
    await cards.last().waitFor();
    assert.equal(await cards.count(),items.length);
    assert.ok(await page.locator('.rh-tabs').evaluate(e=>e.scrollWidth<=e.clientWidth+1));
    for(const item of items){
      await cards.locator('h3 a[href$="#finance='+item.id+'"]').click();
      await show(item.id);
      const refs=await dialog.locator('.rf-refs a').evaluateAll(nodes=>nodes.map(n=>n.href));
      assert.deepEqual(refs,item.steps.flatMap(s=>s[2].map(([,sha,p])=>
        home+'context-api/corpus-source/doc-'+sha.slice(0,20)+(p?'#page='+p:''))));
      assert.equal(await dialog.locator('.rf-gap p').innerText(),item.gap);
      assert.ok(await dialog.evaluate(d=>d.scrollWidth<=d.clientWidth+1));
      if(item.event)assert.equal(new URL(page.url()).searchParams.has('record'),false);
      if(item.transfer)for(const [label,qid] of item.transfer){
        await dialog.locator('.rf-flow a').filter({hasText:label}).click();
        const question=frame.locator('#pt-dialog[open][data-view=question]');
        await question.locator('.rf-open[href$="#finance='+item.id+'"]').waitFor();
        assert.equal(new URLSearchParams(new URL(page.url()).hash.slice(1)).get('question'),qid);
        await close();await show(item.id);
      }
      if(item.id==='gamla'){
        await dialog.locator('.rf-guide summary').click();
        await dialog.locator('.rf-guide dd').last().waitFor();
        await dialog.locator('.rf-guide summary').click();
        await dialog.locator('.rf-watch button').click();
        await dialog.locator('.rf-watch button[aria-pressed=true]').waitFor();
      }
      if(item.related){
        await dialog.locator('.rf-entry a').click();
        await show(item.related[0]);
        await close();await show(item.id);
      }
      await close();await cards.first().waitFor();
      assert.equal(page.url(),feed);
    }
    await page.locator('#rh-saved').click();
    await cards.locator('a[href$="#finance=gamla"]').first().waitFor();
    assert.equal(await cards.count(),1);
    const key='reader.follows.v1.'+city;
    await page.evaluate(k=>localStorage.setItem(k,JSON.stringify({'finance:gamla':'prior'})),key);
    await goto(base);
    await page.locator('#rh-saved.rh-new').click();
    await cards.locator('.rh-changed').click();
    await cards.locator('.rh-changed').waitFor({state:'detached'});
    await cards.locator('.rh-follow').click();
    assert.deepEqual(await page.evaluate(k=>JSON.parse(localStorage.getItem(k)),key),{});
    await page.locator('[data-tab=home]').click();
    const input=page.locator('#rh-query');
    for(const [term,ids] of references){
      await input.fill(term);await input.press('Enter');
      await page.locator('.rh-finance-hit[href$="#finance='+ids[0]+'"]').first().waitFor();
      assert.deepEqual(await page.locator('#rh-content > .rh-finance-hit').evaluateAll(nodes=>nodes.map(n=>n.hash.slice(9))),ids);
    }
    await goto(dashboard+'&record=intake-kz-school-capital-august-2025');
    const selected=frame.locator('.pt-selected-decision .rf-open');
    await selected.first().waitFor();
    assert.equal(await selected.count(),2);
    await selected.first().click();await show('gamla');
    await dialog.locator('a[data-decision-target="intake-kz-hen-tbr-613"]').click();
    await page.waitForURL(u=>u.searchParams.get('record')==='intake-kz-hen-tbr-613'&&!u.hash);
    await selected.first().waitFor();
    assert.equal(await selected.count(),1);
    await page.goBack();await show('gamla');
    await close();await selected.last().waitFor();
    await frame.locator(mobile?'.r-mobile-questions':'.r-questions').first().click();
    const filter=frame.locator('#pt-city-questions input.rq-all');
    await filter.fill('תב״ר 614');
    await frame.locator('#pt-city-questions .rf-open').click();await show('eitan');
    await close();await filter.waitFor();
    assert.equal(await filter.inputValue(),'תב״ר 614');
    await page.keyboard.press('Escape');
    await frame.locator('#ask-question').fill('4502343952');
    await frame.locator('#municipal-menu-matches a[data-kind=finance]').click();
    await show('streets');
    assert.doesNotMatch(await dialog.locator('.rf-head').innerText(),/15/);
    await goto(dashboard+'#finance=missing');
    await dialog.getByText('המידע אינו זמין במהדורה הזאת').waitFor();
    assert.equal(await dialog.locator('.rf-view').count(),0);
    assert.deepEqual(errors,[]);
    console.log(engine.name(),'catalogue, evidence, transitions, references, follows and unavailable case passed');
  }finally{await browser.close();}
}
(async()=>{
  const items=await checkEdition();
  for(const engine of [chromium,webkit])await checkBrowser(engine,items);
})().catch(e=>{console.error(e);process.exitCode=1;});
