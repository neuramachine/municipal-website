const {chromium,webkit}=require('playwright');
const assert=require('node:assert/strict');
const path=require('node:path');
const fs=require('node:fs');
const crypto=require('node:crypto');
const out=process.argv[2];
const base='http://127.0.0.1:32240';
const replay=process.argv[3]&&JSON.parse(fs.readFileSync(process.argv[3]));
const record='intake-kz-daliyot-head-acceptance';
async function check(engine, mobile, status){
  const browser=await engine.launch();
  const profile=mobile?'phone':'desktop';
  const page=await browser.newPage({viewport:mobile?{width:390,height:844}:{width:1365,height:900},locale:'he-IL',isMobile:mobile,hasTouch:mobile});
  page.setDefaultTimeout(9000);
  const errors=[];
  page.on('pageerror',e=>errors.push(e.message));
  await page.route(url=>url.hostname!=='127.0.0.1',r=>r.abort());
  const shot=k=>page.screenshot({path:path.join(out,profile+'-'+k+'.png')});
  const click=l=>mobile?l.tap():l.click();
  const fits=async()=>assert(await page.evaluate(()=>document.documentElement.scrollWidth<=innerWidth+1));
  try{
    await page.goto(base);
    await page.locator('#ready').waitFor();
    if(!mobile){
      const request=page.waitForResponse(r=>r.url()===base+'/check');
      await click(page.getByRole('button',{name:'Check for updates'}));
      assert.equal((await request).status(),202);
      const duplicate=await page.request.post(base+'/check',{headers:{'Origin':base,'X-Updates':'local'}});
      assert.equal(duplicate.status(),409);
      await page.waitForFunction(()=>!document.querySelector('#check').disabled,null,{timeout:90000});
      const fresh=await (await page.request.get(base+'/state')).json();
      assert(!fresh.error&&fresh.result.scan>status.result.scan&&fresh.result.reused);
      assert.deepEqual(fresh.result.delta,{});
      assert.equal(fresh.result.candidate.manifest,status.result.candidate.manifest);
      assert.equal((await page.request.post(base+'/publish',{headers:{'Origin':base,'X-Updates':'local'}})).status(),404);
      assert.equal((await page.request.post(base+'/check')).status(),403);
    }
    await page.selectOption('#run','270');
    assert.deepEqual(await page.locator('#metrics strong').allTextContents(),['27','35','29','29']);
    await fits();
    await shot('updates');
    await click(page.getByRole('button',{name:'Processing',exact:true}));
    await page.fill('#find','25432');
    const pending=page.locator('#view details').filter({hasText:'doc-088499f8fc7df09337ee'}).first();
    await click(pending.locator(':scope > summary'));
    assert.equal(await pending.locator('[data-action=include]').count(),0);
    const proof=status.result.items.find(x=>x.item===25432);
    const actions=pending.locator('[data-action]');
    assert.deepEqual(await actions.evaluateAll(nodes=>nodes.map(n=>n.dataset.action)),proof.review.actions);
    assert(await actions.first().isDisabled());
    assert.equal(await pending.locator('[data-action=publish]').count(),0);
    const original=await pending.getByRole('link',{name:/Inspect Collection/}).getAttribute('href');
    assert.equal(crypto.createHash('sha256').update(await (await page.request.get(base+original)).body()).digest('hex'),proof.sha);
    const bad=await page.request.post(base+'/review',{headers:{Origin:base,'X-Updates':'local'},data:{
      doc:proof.doc,scan:status.result.scan,binding:proof.review.binding,action:'include'}});
    assert.equal(bad.status(),409);
    await pending.evaluate(n=>n.scrollIntoView({block:'start'}));
    await fits();
    await shot('admission');
    await click(pending.locator('summary').filter({hasText:'Collection review'}));
    const evidence=pending.getByRole('link',{name:'Page 1 ↗',exact:true}).first();
    assert.equal(await evidence.getAttribute('href'),original+'#page=1');
    await click(pending.locator('summary').filter({hasText:'Collection review'}));
    if(proof.state==='proposed'){
      const history=pending.locator('summary').filter({hasText:'Local review history'});
      await click(history);
      await history.evaluate(el=>el.scrollIntoView({block:'start'}));
      assert.match(await pending.innerText(),/Revision [0-9]+ · approve/);
      assert.match(await pending.innerText(),/Revision [0-9]+ · include/);
      await fits();
      await shot('history');
      await click(history);
      await click(pending.locator('summary').filter({hasText:'Publisher and source version'}));
      assert((await pending.innerText()).includes(proof.review.publisher));
      assert((await pending.innerText()).includes(proof.review.review));
    }
    await page.fill('#find','25446');
    const held=page.locator('#doc-45c50cf154f6b9863f71');
    await click(held.locator(':scope > summary'));
    assert.equal(await held.locator('[data-action]').count(),0);
    assert.match(await held.innerText(),/Source review hold/);
    await page.fill('#find','25508');
    const restricted=page.locator('#view details').filter({hasText:'doc-d6cdad'}).first();
    await click(restricted.locator(':scope > summary'));
    assert.equal(await restricted.locator('[data-action],a').count(),0);
    await click(page.getByRole('button',{name:'Changes',exact:true}));
    await page.fill('#find','doc-47df04465b5a31aa93a0');
    const affected=page.locator('#view details').first();
    await click(affected.locator(':scope > summary'));
    await click(affected.getByText('Potentially affected objects',{exact:true}));
    await click(affected.getByText('question · 22',{exact:true}));
    await fits();
    await page.fill('#find','');
    for(const label of ['Processing','Website differences','Preview']){
      await click(page.getByRole('button',{name:label,exact:true}));
      if(label==='Website differences'){
        await click(page.locator('#doc-d337a16213c9e6a9b245 > summary'));
        assert.match(await page.locator('details[open]').first().innerText(),/2023-02-05/);
        await page.locator('details[open] .pair').first().evaluate(n=>n.scrollIntoView({block:'start'}));
        await shot('differences');
      }
      await fits();
    }
    assert.equal(await page.getByRole('link',{name:/Open Reader/}).count(),2);
    assert(await page.getByRole('button',{name:'Publish'}).isDisabled());
    for(const name of ['retained','candidate',...(status.result.admissions['doc-cecbde73d01af92d388b']?['notice-before','notice-after']:[]),...(replay?['replay-before','replay-after']:[])]){
      const demo=name.startsWith('replay-');
      const notice=name.startsWith('notice-');
      const doc=notice?'doc-cecbde73d01af92d388b':demo?replay.document:'doc-d337a16213c9e6a9b245';
      const day=notice?'2026-08-04':demo?replay.record.meta.catalog_date:'2023-02-05';
      const query=notice?'הגשת בקשות להקצאת קרקע':demo?'452022':'שינויים בסמכות מהנדס';
      const after=name==='candidate'||name.endsWith('-after');
      const {origin,snapshot}=demo?{origin:'http://127.0.0.1:'+(after?32244:32243),snapshot:replay[after?'after':'before'].snapshot}:status.readers[after?'candidate':'retained'];
      const coverage=await (await page.request.get(origin+'/context-api/municipality-document-counts')).json();
      assert.equal(coverage.total-coverage.web_pages,demo&&!after?2340:2341+(!demo&&after?Object.keys(status.result.admissions).length:0));
      const result=status.result.items.find(x=>x.doc===doc);
      const expected=demo?replay.record.meta.catalog_title:(name==='retained'?result.before:result.after).catalog_title;
      const browse=async range=>{
        const response=await page.request.get(origin+'/context-api/corpus',{params:{q:query,...range}});
        assert.equal(response.headers()['x-municipal-edition'],snapshot);
        return (await response.json()).results.find(row=>row.id===doc);
      };
      const row=await browse({});
      assert.equal(row?.title,(demo||notice)&&!after?undefined:expected);
      if((demo||notice)&&after){
        assert.equal(row.text_pages,0);assert.equal(row.pages,notice?1:2);
        assert(!row.match_page&&!row.snippet);
        const meta=await (await page.request.get(origin+'/context-api/reader-source/'+doc)).json();
        assert.equal(meta.original,notice?result.review.publisher:replay.record.url);
        assert.equal(meta.pages,notice?1:2);
      }
      assert.equal(Boolean(await browse({date_from:day,date_to:day})),after);
      assert(!await browse({date_from:'2023-02-06',date_to:'2023-02-06'}));
      const pdf=await page.request.get(origin+'/context-api/corpus-source/'+doc);
      if((demo||notice)&&!after)assert.equal(pdf.status(),404);
      else assert.equal(crypto.createHash('sha256').update(await pdf.body()).digest('hex'),demo?replay.record.sha:result.sha);
      const params=new URLSearchParams({research:'1',municipality:'municipality-katzrin',view:'records',scope:'record:'+record,event:'record-'+record,record});
      await page.goto(origin+'/progress-timeline/?'+params,{waitUntil:'domcontentloaded'});
      const frame=page.frameLocator('main>iframe');
      await frame.locator('#rag-dashboard[data-reader-ready=true]').waitFor({state:'attached'});
      if(mobile)await click(frame.locator('[data-section=discovery]'));
      else{
        const rail=frame.locator('#narrative-toggle-discovery');
        if(await rail.getAttribute('aria-expanded')==='false')await rail.click();
      }
      await click(frame.locator('.layoutCollectionOverview>summary'));
      const input=frame.locator('#municipal-document-search');
      await input.fill(query);
      await input.press('Enter');
      const link=frame.locator('[data-document-id="'+doc+'"]');
      if((demo||notice)&&!after){
        await frame.getByText(/לא נמצאו מסמכים בסינון זה/).waitFor();
        await input.scrollIntoViewIfNeeded();
      }else{
        await link.waitFor();
        assert.equal(await link.locator('strong').innerText(),expected);
        if(demo||notice)assert.match(await link.innerText(),/טקסט לחיפוש אינו זמין/);
        await link.scrollIntoViewIfNeeded();
      }
      assert.equal(await frame.locator('.layoutCollectionOverview .r-coverage').count(),1);
      await fits();
      await page.waitForTimeout(450);
      await shot(name);
      await click(frame.locator('.layoutDocumentDates>summary'));
      await frame.locator('#municipal-document-from').fill(day);
      const done=page.waitForResponse(r=>r.url().includes('/context-api/corpus?')&&r.url().includes('date_to='+day));
      await frame.locator('#municipal-document-to').fill(day);
      await done;
      await frame.locator('#municipal-document-results[data-corpus-state=ready]').waitFor();
      assert.equal(await link.count(),after?1:0);
      await frame.locator('#municipal-document-to').scrollIntoViewIfNeeded();
      await page.waitForTimeout(400);
      await shot(name+'-date');
      if(after){
        await click(link.locator('strong'));
        await frame.locator('#archive-viewer:modal').waitFor();
        await frame.locator('#archive-viewer img').first().waitFor();
        await frame.locator('#archive-viewer img').first().evaluate(el=>el.decode());
        await shot(name+'-original');
      }
      console.log(profile,name,expected,'date and original access verified');
    }
    assert.deepEqual(errors,[]);
  }catch(e){
    console.error(errors);
    await shot('error');
    throw e;
  }finally{await browser.close()}
}
(async()=>{
  fs.mkdirSync(out,{recursive:true});
  const status=await (await fetch(base+'/state')).json();
  assert(!status.busy&&!status.error);
  await check(chromium,false,status);
  await check(webkit,true,status);
})().catch(e=>{console.error(e);process.exitCode=1});
