// Run after starting the separate reader. Pass an optional new directory for screenshots.
const assert = require('node:assert/strict');
const path = require('node:path');
const fs = require('node:fs');
const {execFileSync} = require('node:child_process');
const {chromium,webkit} = require(path.join(execFileSync('npm',['root','-g'],{encoding:'utf8'}).trim(),'playwright'));
const {home,example}=require('./reader-url.cjs');
const output = process.argv[2] && path.resolve(process.argv[2]);
const afek = 'אני גר באפק. האם עבודות התשתית מסדירות גם את הרישום של המגרש שלי?';
const collection = 'איך אפשר לבדוק אם הקרטוניות הרשומות בקצרין מפונות בזמן?';
const decision = 'intake-kz-cardboard-paper-offer';
const loan = 'אושרה הלוואה של כ־5.37 מיליון ש״ח לגגות. מה מממן את שאר הפרויקט?';
const normalize = text => text.replace(/\s/g,'');
async function check(mobile) {
  const device = mobile ? 'mobile' : 'desktop';
  const browser = await (mobile ? webkit : chromium).launch();
  try {
    const viewport = mobile ? {width:390,height:844} : {width:1440,height:900};
    const p = await browser.newPage({viewport,locale:'he-IL',timezoneId:'Asia/Jerusalem',hasTouch:mobile,isMobile:mobile});
    p.setDefaultTimeout(12000);
    const errors=[];
    p.on('pageerror',err=>errors.push(err.message));
    p.on('request',r=>{if(new URL(r.url()).port==='8769')errors.push('Unexpected original website request')});
    p.on('response',r=>{if(r.url().startsWith(home)&&r.status()>=400)errors.push([r.status(),r.url()])});
    const frame = p.frameLocator('main > iframe');
    const find = selector=>frame.locator(selector).first();
    const click = selector=>find(selector).click();
    const wait = ()=>p.waitForTimeout(380);
    const dialog = '#pt-dialog[open]';
    const evidence = '.pt-question-sources.rq-citations';
    const data = await (await p.request.get(home+'progress-timeline/reviewed.json')).json();
    async function load(url=example){
      await p.goto(url,{waitUntil:'domcontentloaded',timeout:45000});
      await find('#rag-dashboard[data-reader-ready=true]').waitFor({state:'attached',timeout:45000});
      await p.locator('#reader-welcome').waitFor({state:'hidden'});
    }
    async function capture(name){
      if(!output)return;
      await p.mouse.move(1,1);
      await wait();
      const file=path.join(output,device+'-'+name+'.png');
      fs.writeFileSync(file,await p.screenshot({scale:'css'}),{flag:'wx'});
      console.log(file);
    }
    async function fits(){
      const overflow = await find(dialog).evaluate(node=>{
        const elements = [node,...node.querySelectorAll('.qaContent,h2,h3,p,button,summary'),...document.querySelectorAll('.rq-row')];
        return elements.filter(el=>el.clientWidth && el.scrollWidth>el.clientWidth+1).map(el=>el.id||el.className||el.tagName);
      });
      assert.deepEqual(overflow,[]);
    }
    async function checkText(title){
      await find(dialog).waitFor();
      assert.equal(await find('#pt-dialog-title').textContent(),title);
      const question = data.questions.find(q=>q.title===title);
      const text=await frame.locator(dialog+' .qaContent>.pt-section').evaluateAll(sections=>sections.map(node=>{
        const section=node.cloneNode(true);
        section.querySelectorAll('.rq-refs,details,.pt-links').forEach(el=>el.remove());
        return section.textContent;
      }));
      for(const part of question.parts)assert.ok(text.some(t=>normalize(t).includes(normalize(part.text))),part.text);
      await fits();
      console.log(device,title,question.parts.length,'original passages preserved');
    }
    await load();
    await click(mobile?'.r-mobile-questions':'.r-questions');
    await click('.pt-subject-choice[data-subject=property]:visible');
    await frame.locator('a.layoutQuestion:visible').filter({hasText:afek}).first().click();
    await find(dialog+' .rq-refs').waitFor();
    await p.waitForTimeout(1500);
    await checkText(afek);
    assert.equal(await frame.locator(evidence+' .rq-row').count(),10);
    assert.equal(await frame.locator(dialog+' .qaContent .pt-metadata').count(),0);
    assert.equal(await frame.locator(dialog+' .pt-decision-link:visible').count(),1);
    await capture('answer');
    const origin=p.url();
    const refs=frame.locator(dialog+' .rq-refs');
    const expected=[[1],[2,3],[4,5,6],[7],[8,9,10]];
    assert.equal(await refs.count(),expected.length);
    for(const [i,numbers] of expected.entries()){
      const ref=refs.nth(i);
      const ids=numbers.map(number=>'rq-source-'+number);
      assert.equal(await ref.getAttribute('aria-controls'),ids.join(' '));
      await ref.click();
      await wait();
      const row=find('#'+ids[0]);
      assert.ok(await row.evaluate(n=>n===document.activeElement && n.getBoundingClientRect().top>=0 && n.getBoundingClientRect().top<innerHeight));
      assert.equal(p.url(),origin);
      if(i===0)await capture('sources');
      if(i===1){
        const pages=await row.locator('.rq-page').evaluateAll(links=>links.map(a=>a.hash));
        assert.deepEqual(pages,['#page=1','#page=21','#page=38']);
        assert.equal(await row.locator('.rq-extern').count(),1);
        await row.locator('summary').click();
        assert.ok(await row.locator('details[open] p').first().isVisible());
        await row.locator('summary').click();
      }
    }
    console.log(device,'all five references reached the right source without navigation');
    if(mobile){
      await p.setViewportSize({width:320,height:650});
      await wait();
      await fits();
      await refs.nth(1).click();
      await wait();
      await fits();
      await p.setViewportSize(viewport);
    }
    await load(home+'progress-timeline/?research=1&municipality=municipality-katzrin&view=records&scope=record%3A'+decision+'&event=record-'+decision+'&record='+decision);
    await click('#pt-record-guidance summary');
    assert.equal(await frame.locator('#narrative-reading a').filter({hasText:collection}).count(),0);
    await frame.locator('#pt-record-guidance a.layoutQuestion').filter({hasText:collection}).first().click();
    await find('#pt-dialog:modal').waitFor();
    await wait();
    await checkText(collection);
    await capture('dialog');
    const groups=frame.locator(dialog+' details[data-question-sources]');
    assert.deepEqual(await groups.locator('summary').allTextContents(),['מקור אחד','3 מקורות']);
    await groups.nth(1).locator('summary').click();
    await find(dialog+' .pt-topic').scrollIntoViewIfNeeded();
    await wait();
    assert.equal(await groups.nth(1).locator('.pt-source-citation:visible').count(),3);
    const close=await find(dialog+' .qaClose').boundingBox();
    assert.ok(close && close.y>=0 && close.y+close.height<=viewport.height);
    await fits();
    await capture('dialog-sources');
    await click(dialog+' .qaClose');
    await find(dialog).waitFor({state:'hidden'});
    assert.equal(new URL(p.url()).searchParams.get('record'),decision);
    console.log(device,'source counts, scroll, close and decision return passed');
    await load();
    await find('#ask-question').fill(loan);
    await click('#municipal-menu-matches a[data-kind=question]');
    const action=dialog+' .pt-details-button';
    await find(action).waitFor();
    await wait();
    const url=p.url();
    const before=await find(dialog+' .qaContent .pt-section').elementHandle();
    for(const method of ['close','escape','back']){
      await click(action);
      await find('#pt-question-details:modal').waitFor();
      assert.ok(await before.evaluate(n=>n.isConnected));
      if(method==='close')await click('#pt-question-details .qaClose');
      if(method==='escape')await p.keyboard.press('Escape');
      if(method==='back')await p.goBack();
      await find('#pt-question-details:modal').waitFor({state:'hidden'});
      await find(action+':focus').waitFor();
      assert.equal(p.url(),url);
      assert.equal(await find('#pt-dialog-title').textContent(),loan);
      assert.ok(await before.evaluate(n=>n.isConnected));
    }
    console.log(device,loan,'same answer after Close, Escape, Back');

    // Expanded maps hide the normal evidence column. Verify the actual
    // links and their order both beside the map and back in the answer.
    const sports='מה התקדם בשיפוץ מתקני הספורט לתושבים ולתלמידים ב־2025?';
    await load();
    await find('#ask-question').fill(sports);
    await click('#municipal-menu-matches a[data-kind=question]');
    await find(dialog+' .pt-show-location:visible').waitFor();
    await checkText(sports);
    const original=p.url();
    const sources=()=>frame.locator('.rq-row').evaluateAll(rows=>rows.map(row=>
      [row.id,...Array.from(row.querySelectorAll('a'),a=>a.href)]));
    const links=await sources();
    assert.equal(links.length,13);
    await click(dialog+' .pt-show-location');
    await find('body.map-expanded #layout-govmap').waitFor();
    await wait();
    if(!mobile){
      await find(dialog+' .rm-return').waitFor();
      assert.equal(await frame.locator(dialog+' .pt-decision-link:visible').count(),1);
      assert.ok(!await find(dialog+' .pt-show-location').isVisible());
      const toolbar=find(dialog+' .pt-answer-actions');
      assert.ok(await toolbar.evaluate(el=>el.offsetHeight<=52 && el.scrollWidth<=el.clientWidth));
      const answerRefs=frame.locator(dialog+' .rq-refs');
      for(const [index,count] of [1,7,5].entries()){
        const ref=answerRefs.nth(index);
        await ref.click();
        const shown=frame.locator('.rq-sources:visible .rq-row');
        assert.equal(await shown.count(),count);
        assert.equal(await shown.evaluateAll(rows=>rows.map(r=>r.id).join(' ')),await ref.getAttribute('aria-controls'));
        assert.equal(p.url(),original);
        await fits();
        if(index<2)await ref.click();
      }
      await click(action);
      await click('#pt-question-details:modal .qaClose');
      await find(action+':focus').waitFor();
      assert.equal(await frame.locator('.rq-sources:visible .rq-row').count(),5);
      for(const width of [1024,830,1486]){
        await p.setViewportSize({width,height:720});
        await wait();
        await fits();
        assert.deepEqual(await sources(),links);
        assert.equal(await frame.locator(evidence+' .rq-row').count(),width<=900 ? 13 : 0);
      }
    }
    await click(mobile?'.rm-open-decision':'.rm-return');
    await find('body.map-expanded').waitFor({state:'detached'});
    await wait();
    assert.equal(p.url(),original);
    assert.deepEqual(await sources(),links);
    assert.equal(await frame.locator(evidence+' .rq-row').count(),13);
    await checkText(sports);
    console.log(device,'map return kept all 13 sources and their original links');
    assert.deepEqual(errors,[]);
  } finally {await browser.close()}
}
(async()=>{
  if(output)fs.mkdirSync(output);
  await check(false);
  await check(true);
})().catch(err=>{console.error(err);process.exitCode=1});
