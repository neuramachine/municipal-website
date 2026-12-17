// Run against an isolated local Reader. No submitted query reaches the model.
const assert = require('node:assert/strict');
const path = require('node:path');
const {execFileSync} = require('node:child_process');
const {chromium,webkit} = require(path.join(execFileSync('npm',['root','-g'],{encoding:'utf8'}).trim(),'playwright'));
const {home,example} = require('./reader-url.cjs');
const {items} = require('./reader-trust/validation.json');
const base = home+'progress-timeline/';
const hazard = 'איך מדווחים על מפגע ברחוב שלי?';
const service = base+'?municipality=municipality-katzrin&view=records#service-question=katzrin%2Fservice-report';
const link = record=>base+'?'+new URLSearchParams({municipality:'municipality-katzrin',view:'records',
  record,scope:'record:'+record,event:'record-'+record});

async function check(mobile){
  const browser = await (mobile?webkit:chromium).launch();
  const device = mobile?'WebKit mobile':'Chromium desktop';
  try{
    const viewport = mobile?{width:390,height:844}:{width:1366,height:850};
    const page = await browser.newPage({viewport,locale:'he-IL',isMobile:mobile,hasTouch:mobile});
    const errors = [];
    page.on('pageerror',e=>errors.push(e.message));
    page.setDefaultTimeout(18000);
    const frame = page.frameLocator('main > iframe');
    const find = selector=>frame.locator(selector).first();
    const go = url=>page.goto(url,{waitUntil:'domcontentloaded'});
    const source = '#source-snapshot-dialog[open]';
    let submissions = 0;
    let response = {status:'insufficient_evidence',results:[],statements:[],warnings:[]};
    await page.route('**/context-api/search-suggestions*',r=>r.fulfill({json:{results:[]}}));
    await page.route('**/context-api/ask*',r=>{
      submissions++;
      return r.fulfill({json:response});
    });
    // Exercise the fallback even on a healthy network.
    await page.route('**/govmap-focus.html*',r=>r.abort());
    for(const [month,group,number] of [['nov','v2-14',14],['jan','v0-6',6],['jul','v1-3',3]]){
      await go(link('intake-kz-noam-wing-'+month));
      const card = find('.pt-selected-decision');
      await card.locator('.r-passage-links button').first().waitFor();
      assert.equal(await card.locator('.nBadge').first().textContent(),'אישור בתנאים');
      if(!mobile){
        const toggle = find('#narrative-toggle-discovery');
        assert.equal(await toggle.getAttribute('aria-expanded'),'true');
        await toggle.locator('.nEyebrow').waitFor();
        assert.match(await toggle.innerText(),/מסמכים/);
        await find('.rm-all-decisions > summary').click();
        await find('.nStoryChoice[aria-pressed=true] .nBadge.r-qualified').waitFor();
      }
      for(const [i,kind] of ['request','decision','conditions'].entries()){
        const expected = items.find(row=>row.id===group+'/'+kind).final;
        await card.locator('.r-passage-links button').nth(i).click();
        const marker = find(source+' .r-document-page span');
        await marker.waitFor();
        assert.ok((await find(source+' .r-excerpt').innerText()).includes(expected.excerpt));
        assert.ok((await find(source+' header').innerText()).includes('עמוד '+number));
        assert.ok((await find(source+' header a').getAttribute('href')).endsWith('#page='+number));
        const inView = ()=>marker.evaluate(n=>{
          const m=n.getBoundingClientRect(),b=n.closest('.layoutSourcePreviewBody').getBoundingClientRect();
          return [Math.round(parseFloat(n.style.top)*13.9),m.bottom>b.top && m.top<b.bottom];
        });
        assert.deepEqual(await inView(),[expected.top,true]);
        if(i===2){
          await find(source+' .r-zoom button').click();
          assert.deepEqual(await inView(),[expected.top,true]);
        }
        await page.keyboard.press('Escape');
        await find(source).waitFor({state:'hidden'});
      }
      console.log(device,month,'checked request, decision and conditions on page',number);
    }
    await go(example);
    await find('.pt-selected-decision .r-passage-links button').click();
    await find(source+' .r-document-page img').waitFor();
    await page.keyboard.press('Escape');
    await find(source).waitFor({state:'hidden'});
    const start = new URL(page.url()).searchParams.get('record');
    await find('#ask-question').fill(hazard);
    await frame.locator('#municipal-menu-matches a').filter({hasText:hazard}).first().click();
    async function checkService(){
      const actions = find('#pt-dialog[open] .r-service-actions');
      await actions.waitFor();
      await find('.r-open-map').waitFor({state:'hidden'});
      assert.equal(await find('body.map-expanded').count(),0);
      assert.equal(await frame.locator('.nStoryChoice[aria-pressed=true]:visible').count(),0);
      assert.equal(new URL(page.url()).searchParams.get('record'),null);
      assert.equal(await actions.locator('a[href^="tel:"]').getAttribute('href'),'tel:046962536');
      assert.equal(await actions.locator('a[href^="https:"]').getAttribute('href'),'https://www.katsrin.com/69/');
      assert.ok(await actions.evaluate(n=>n.scrollWidth<=n.clientWidth+1));
      await find('#pt-dialog .qaClose').click();
    }
    await checkService();
    await find('#pt-dialog[open]').waitFor({state:'hidden'});
    assert.equal(new URL(page.url()).searchParams.get('record'),start);
    await go(service);
    await checkService();
    await page.locator('.rh-highlight').first().waitFor();
    console.log(device,'service actions, no background decision, return to record and direct link to home');
    const coverage=page.locator('#reader-home .r-coverage');
    await coverage.locator('summary').first().click();
    await coverage.locator('section summary').click();
    await coverage.locator('li').first().waitFor();
    assert.ok((await coverage.innerText()).includes('מסמכי מקור'));
    await coverage.locator('summary').first().click();
    await page.locator('[data-tab=area]').click();
    const list=page.locator('.rh-area .rh-alternate');
    await list.locator('summary').waitFor();
    const pos=await list.locator('summary').boundingBox();
    assert.ok(pos.y>=0 && pos.y+pos.height<=viewport.height);
    if(!await list.evaluate(n=>n.open))await list.locator('summary').click();
    await list.locator('button').filter({hasText:'אזור תעשייה'}).first().click();
    await page.locator('#reader-home .rh-row a').first().waitFor();
    console.log(device,'neighborhood navigation worked without map tiles');
    await go(base);
    await page.locator('.rh-highlight').first().waitFor();
    const input=page.locator('#rh-query');
    await input.fill('מי ראש המועצה של קצרין?');
    await input.press('Enter');
    await find('#municipal-search-dropdown[data-search-state=insufficient_evidence]').waitFor();
    assert.equal(await find('.dashboardGrid').isVisible(),false);
    assert.equal(new URL(page.url()).searchParams.get('record'),null);
    assert.equal(await find('#municipal-menu-matches').isVisible(),false);
    await find('.r-broader').click();
    assert.equal(await frame.locator('#municipal-menu-matches a:visible').count(),3);
    await find('#ask-question').press('Escape');
    await find('.r-resume-search').click();
    assert.equal(submissions,1);
    await find('#municipal-menu-matches a').click();
    await find('#pt-dialog[open]').waitFor();
    assert.ok(await find('.dashboardGrid').isVisible());
    console.log(device,'simulated insufficient evidence, expanded matches, resume without resubmission, selection');
    const cited={kind:'document',title:'מקור לבדיקה',source:base,href:base,page:2,body:'קטע לבדיקה'};
    const additional={kind:'decision',title:'תוצאה נוספת לבדיקה',href:example};
    for(const status of ['answered','insufficient_evidence']){
      const answered=status==='answered';
      response={status,results:[{...cited,source_only:!answered},additional],
        statements:answered?[{text:'תשובה לבדיקה',quote:'קטע לבדיקה',reference:1}]:[]};
      await go(base);
      await page.locator('.rh-highlight').first().waitFor();
      await input.fill('מי ראש העיר של קצרין?');
      await input.press('Enter');
      const dropdown=find('#municipal-search-dropdown[data-search-state='+status+']');
      await dropdown.waitFor();
      if(answered){
        await dropdown.locator('.searchCitation summary').click();
        assert.ok(await dropdown.locator('.searchCitation blockquote').isVisible());
      }else assert.ok(await dropdown.locator('[data-source-only] blockquote').isVisible());
      const extra=dropdown.locator('#municipal-search-links a').filter({hasText:additional.title});
      assert.equal(await extra.isVisible(),false);
      await dropdown.locator('.r-broader').click();
      assert.ok(await extra.isVisible());
      assert.equal(await dropdown.locator('.r-result-heading h1').innerText(),'מי ראש העיר של קצרין?');
      await dropdown.locator('.r-result-heading button').click();
      await page.locator('#reader-home').waitFor();
      const count=submissions;
      await page.goForward({waitUntil:'domcontentloaded'});
      await page.locator('#reader-home').waitFor({state:'hidden'});
      await dropdown.waitFor();
      assert.ok(await extra.isVisible());
      const editor=find('#ask-question');
      await editor.click();
      assert.equal(await editor.inputValue(),'מי ראש העיר של קצרין?');
      await editor.fill('שאלה אחרת');
      assert.equal(await find('.dashboardGrid').isVisible(),false);
      assert.equal(new URL(page.url()).searchParams.get('record'),null);
      assert.ok(!decodeURI(page.url()).includes('שאלה'));
      await editor.fill('');
      assert.equal(await find('.dashboardGrid').isVisible(),false);
      await page.reload({waitUntil:'domcontentloaded'});
      await page.locator('#reader-home .rh-highlight').first().waitFor();
      assert.equal(new URL(page.url()).searchParams.get('record'),null);
      assert.equal(submissions,count);
    }
    assert.equal(submissions,3);
    assert.deepEqual(errors,[]);
    console.log(device,'simulated cited answer and source-only response both kept the evidence visible');
  }finally{await browser.close();}
}
check(false).then(()=>check(true)).catch(e=>{console.error(e);process.exitCode=1;});
