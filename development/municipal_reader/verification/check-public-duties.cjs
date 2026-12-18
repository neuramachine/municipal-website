// Run against the local Reader with the reviewed Katzrin edition. Browser requests are read-only.
const assert=require('node:assert/strict');
const path=require('node:path');
const {execFileSync}=require('node:child_process');
const {chromium,webkit}=require(path.join(execFileSync('npm',['root','-g'],{encoding:'utf8'}).trim(),'playwright'));
const {home}=require('./reader-url.cjs');
const {items}=require('./responsibilities/validation.json');
const review=require('./responsibilities/team-validation.json');
const base=home+'progress-timeline/', city='municipality-katzrin';
const route=base+'?municipality='+city+'&view=records#';

async function checkIndex(page){
  // Check the modules served to this browser against the independently reviewed entries.
  const result=await page.evaluate(async city=>{
    const {dutyIndex}=await import('./public-duties.js');
    const {names,roleSources}=await import('./duty-records.js');
    const data=await (await fetch('./reviewed.json')).json();
    const collection=await (await fetch('/api/presentation?research=1&progress_preview=1')).json();
    const read=()=>dutyIndex(data,collection,city);
    const {rows,byRecord,roles}=read();
    const people=[...roles.values()].map(r=>({...r,name:names[r.id]}));
    const decisions=[...byRecord.values()].map(({primary})=>[primary.record,primary.id,primary.series]);
    const entries=rows.map(r=>({
      id:r.id, sha256:r.sha, pages:r.pages, series:r.series,
      final:{date:r.date,record:r.record,body:names[r.body],actions:r.actions.map(([actor,...action])=>[names[actor],...action])}
    }));
    const wrongCity=dutyIndex(data,collection,'other').byActor.size;
    const primary=byRecord.get('intake-kz-tender-lighting-disqualification').primary;
    const episode=collection.episodes.find(e=>e.id===primary.record);
    const date=episode.date;
    episode.date='2000-01-01';
    const stale=read().byRecord.has(primary.record);
    episode.date=date;
    delete data.source_copies[primary.sha];
    const missing=read().rows.some(r=>r.record===primary.record || r.sha===primary.sha);
    delete data.source_copies[roleSources.R6.sha];
    const missingRole=read().byActor.has('sharvit');
    return {entries,decisions,wrongCity,stale,missing,people,missingRole};
  },city);
  for(const row of [...items,...review.items])assert.ok(['confirmed','corrected'].includes(row.result));
  const expected=new Map(items.map(({id,sha256,pages,final})=>[id,{id,sha256,pages,final}]));
  for(const row of review.changes)expected.set(row.id,row);
  assert.deepEqual(result.entries.map(({series,...entry})=>entry),[...expected.values()]);
  assert.deepEqual(result.people,review.people);
  assert.equal(result.wrongCity,0);
  assert.ok(!result.stale&&!result.missing&&!result.missingRole);
  assert.equal(result.decisions.length,15);
  return result;
}

async function check(engine,mobile){
  const browser=await engine.launch();
  try{
    const page=await browser.newPage({locale:'he-IL',viewport:mobile?{width:390,height:844}:{width:1366,height:900},
      isMobile:mobile,hasTouch:mobile,serviceWorkers:'block'});
    page.setDefaultTimeout(10000);
    const errors=[];
    page.on('pageerror',e=>errors.push(e.message));
    await page.route('**/*',r=>{
      const req=r.request();
      if(req.url().startsWith(home)){
        if(req.method()==='GET')return r.continue();
        if(req.url()===home+'_account/activity')return r.abort(); // Suppress routine analytics.
        errors.push(req.method()+' '+req.url());
      }
      return r.abort();
    });
    const open=url=>page.goto(url,{waitUntil:'domcontentloaded'});
    const frame=page.frameLocator('main>iframe'), dlg=frame.locator('#pt-dialog[open]');
    const close=()=>dlg.locator('.qaClose').click();
    const event=id=>dlg.locator('[data-activity="'+id+'"]');
    const ids=()=>dlg.locator('.rd-event').evaluateAll(nodes=>nodes.map(n=>n.dataset.activity));
    const fits=async()=>assert.ok(await dlg.evaluate(d=>d.scrollWidth<=d.clientWidth+1));
    await open(base);
    const browse=page.locator('.rh-tabs [data-tab=officials]');
    await browse.waitFor();
    assert.equal((await browse.textContent()).trim(),'מי במועצה');
    assert.ok(await browse.locator('svg').isVisible());
    const {entries,decisions}=await checkIndex(page);
    await browse.click();
    const list=page.locator('#reader-home .rh-directory');
    await list.waitFor();
    assert.equal(await browse.getAttribute('aria-pressed'),'true');
    assert.equal(new URL(page.url()).searchParams.get('section'),'officials');
    assert.equal(await list.locator('[data-group=council] a').count(),9);
    assert.equal(await list.locator('[data-group=staff] a').count(),6);
    assert.equal(await list.locator('[data-group=past] a').count(),6);
    assert.equal(await list.locator('[data-group=body] a').count(),8);
    assert.match(await list.locator('[data-group=past]').innerText(),/ניסים עזרן/);
    assert.doesNotMatch(await list.locator('[data-group=council]').innerText(),/ניסים עזרן/);
    assert.match(await list.locator('a[href*="official=shukir"]').innerText(),/עבודות הפיתוח/);
    await list.locator('details summary').click();
    assert.match(await list.locator('details').innerText(),/לילך טובי/);
    assert.ok(await page.locator('.rh-tabs').evaluate(el=>el.scrollWidth<=el.clientWidth+1));
    await page.locator('[data-tab=projects]').click();
    await page.locator('[data-tab=projects][aria-pressed="true"]').waitFor();
    await list.waitFor({state:'hidden'});
    await page.goBack();
    await list.waitFor();
    await page.reload({waitUntil:'domcontentloaded'});
    await list.waitFor();
    const query=page.locator('#rh-query');
    const filter=async term=>{await query.fill(term);await query.press('Enter');};
    await filter('לאקיים');
    await list.locator('[role=status]').waitFor();
    assert.equal(await list.locator('.rd-grid a').count(),0);
    await filter('ויקי קוגן');
    await list.locator('a[href*="official=kogan"]').waitFor();
    await filter('שלטי המזגנים');
    await list.locator('a[href*="official=betelman"]').waitFor();
    await filter('מהנדסת');
    const staff=list.locator('[data-group=staff] a');
    await staff.waitFor();
    assert.match(await staff.innerText(),/יעל שרביט/);
    assert.match(await list.locator('[data-group=past]').innerText(),/אנה ליבקין/);
    await staff.click();
    const viewer=frame.locator('#archive-viewer[open]');
    await dlg.locator('.rd-position .rd-source a').first().click();
    await viewer.locator('img:visible').waitFor();
    await viewer.locator('.av-close').click();
    assert.deepEqual(await ids(),[]);
    await close();
    await list.waitFor();
    await filter('יעקב אביחי');
    await list.locator('a[href*="official=yaakov"]').click();
    await event('b3').waitFor();
    assert.equal(await dlg.locator('.rd-event').count(),9);
    assert.match(await dlg.locator('.rd-position').innerText(),/סגן וממלא מקום ראש המועצה/);
    assert.match(await event('g1').innerText(),/3\.05%/);
    assert.match(await event('g1').locator('.rd-result').innerText(),/מליאת המועצה/);
    assert.match(await event('c1').innerText(),/תשתיות/);
    await dlg.locator('.rd-position .rd-source a').first().click();
    await viewer.locator('img:visible').waitFor();
    assert.equal(await viewer.locator('select').inputValue(),'1');
    await viewer.locator('.av-close').click();
    assert.match(await event('b3').innerText(),/אין פירוט של הצבעה אישית/);
    await fits();
    const year=dlg.getByLabel('כל השנים');
    await year.selectOption('2026');
    assert.deepEqual(await ids(),['g1','b3','b2']);
    await dlg.getByLabel('כל הפעולות').selectOption('הצבעה בעד');
    assert.deepEqual(await ids(),[]);
    await year.selectOption('2024');
    assert.deepEqual(await ids(),['c1']);
    await dlg.getByLabel('כל הפעולות').selectOption('');
    await year.selectOption('');
    await dlg.getByLabel('כל הנושאים').selectOption('תאורת רחובות וחשמל');
    await event('b3').locator('.rd-source a').click();
    await viewer.locator('img:visible').waitFor();
    assert.equal(await viewer.locator('select').inputValue(),'2');
    await viewer.locator('.av-close').click();
    await event('b3').locator('.rd-related .rd-name').click();
    await event('a5').waitFor();
    assert.match(await event('b3').innerText(),/המליצה לפסול/);
    await close();
    await year.waitFor();
    assert.deepEqual(await ids(),['b3','b2']);
    await close();
    await list.waitFor();
    assert.equal(await query.inputValue(),'יעקב אביחי');
    await page.locator('.rh-tabs [data-tab=home]').click();
    await query.fill('יעקב אביחי');
    await query.press('Enter');
    await page.locator('#reader-home a[href*="official=yaakov"]').click();
    await event('b3').locator('a.pt-decision-link').click();
    const entry=frame.locator('.rd-entry:visible .rd-open[href*="lighting-disqualification"]');
    await entry.first().click();
    await event('b4').waitFor();
    await fits();
    await event('b6').locator('.rd-source a').first().click();
    await viewer.locator('img:visible').waitFor();
    await viewer.locator('.av-close').click();
    await close();
    await entry.first().waitFor();
    await open(route+'officials='+city);
    await dlg.locator('.rd-grid').first().waitFor();
    assert.equal(await dlg.locator('.rd-grid a').count(),29);
    await dlg.locator('.rd-view input').fill('יעקב אביחי');
    await dlg.locator('.rd-grid a').click();
    await event('g1').waitFor();
    await close();
    assert.equal(await dlg.locator('.rd-view input').inputValue(),'יעקב אביחי');
    console.log(engine.name(),'directory, filters, source viewer, return, name search and decision links passed');

    for(const [record,first,series] of decisions){
      await open(route+'duties='+record);
      await dlg.locator('.rd-event:first-of-type[data-activity="'+first+'"]').waitFor();
      const related=entries.filter(x=>x.series===series);
      assert.deepEqual((await ids()).sort(),related.map(x=>x.id).sort());
      await fits();
      for(const x of related){
        const links=await event(x.id).locator('.rd-source a').evaluateAll(nodes=>nodes.map(a=>a.href));
        assert.deepEqual(links.filter(s=>s.startsWith(home)),(x.pages.length?x.pages:[0]).map(p=>
          home+'context-api/corpus-source/doc-'+x.sha256.slice(0,20)+(p?'#page='+p:'')));
      }
    }
    for(const [id,count] of [['tenders-committee:who-leads-tenders',3],['tenders-committee:acting-email',1],
        ['tenders-committee:committee-vendors',2],['water-representation:board',3],
        ['water-representation:appointment',2],['camp:disagreement',2]]){
      await open(route+'question='+encodeURIComponent('katzrin/'+id));
      const links=dlg.locator('.rd-open');
      await links.first().waitFor().catch(error=>{
        console.error(id,page.url(),errors);
        throw error;
      });
      assert.equal(await links.count(),count,id);
      const record=new URLSearchParams(new URL(await links.last().getAttribute('href')).hash.slice(1)).get('duties');
      await links.last().click();
      await event(decisions.find(([key])=>key===record)[1]).waitFor();
      await close();
      await links.first().waitFor();
    }
    assert.deepEqual(errors,[]);
    console.log(engine.name(),decisions.length,'decisions,',entries.length,'entries, citations and six questions passed');
  }finally{await browser.close();}
}

(async()=>{await check(chromium,false);await check(webkit,true);})().catch(e=>{console.error(e);process.exitCode=1;});
