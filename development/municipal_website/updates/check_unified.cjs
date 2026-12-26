// Exercise both real private Unified sites. Only loopback requests to this edition are allowed.
const {chromium,webkit}=require('playwright');
const fs=require('node:fs'),path=require('node:path'),assert=require('node:assert/strict'),crypto=require('node:crypto');
const out=process.argv[2],desk='http://127.0.0.1:32240';
const lot='intake-kz-licensing-6199-2-2026';
const hash=bytes=>crypto.createHash('sha256').update(bytes).digest('hex');
const audit={};
async function run(engine,mobile,side,state){
  const active=side==='candidate',profile=mobile?'phone':'desktop',suffix=profile+'-'+side;
  const {unified:url,snapshot}=state.readers[side];
  const root=state.result,errors=[],verified=audit[suffix]={snapshot,briefs:[],documents:[]};
  const b=await engine.launch();
  const p=await b.newPage({viewport:mobile?{width:390,height:844}:{width:1376,height:832},locale:'he-IL',isMobile:mobile,hasTouch:mobile});
  const shot=name=>p.screenshot({path:path.join(out,suffix+'-'+name+'.png'),animations:'disabled'});
  p.setDefaultTimeout(14000);
  p.on('pageerror',e=>errors.push(e.message));
  p.on('response',res=>{
    if(res.url().startsWith(url+'/')&&res.status()===200&&res.headers()['x-municipal-edition']!==snapshot)errors.push('Mixed edition '+res.url());
  });
  await p.route(u=>u.protocol.startsWith('http')&&u.origin!==url,r=>{
    if(new URL(r.request().url()).hostname==='127.0.0.1')errors.push('Other origin '+r.request().url());
    return r.abort();
  });
  const api=async endpoint=>{
    const response=await p.request.get(url+endpoint);
    assert.equal(response.status(),200,endpoint);
    assert.equal(response.headers()['x-municipal-edition'],snapshot);
    return response.json();
  };
  try{
    const data=await api('/api/resident-content');
    assert.equal(Object.keys(data.decision_briefs).length,10);
    const counts=await api('/context-api/municipality-document-counts');
    assert.equal(counts.total-counts.web_pages,active?2353:2341);
    const go=async k=>{
      await p.evaluate(()=>{if(location.protocol==='http:')window.addEventListener('pagehide',()=>sessionStorage.clear(),{once:true})});
      await p.goto(url+'/?record='+k,{waitUntil:'domcontentloaded'});
      await p.locator('.brief .facts').waitFor();
    };
    const decode=async()=>{
      const image=p.locator('#panel[open] .page-image img').first();
      await image.waitFor();
      await image.evaluate(el=>el.decode());
    };
    const close=async()=>{
      await p.locator('#panel .close').first().click();
      await p.locator('#panel[open]').waitFor({state:'hidden'});
    };
    const deep=async k=>{
      await p.locator('.explain').first().click();
      const link=p.locator('.go-deep:visible').first();
      assert.equal(await link.getAttribute('data-key'),'record:'+k);
      await link.click();
      await p.locator('#investigation.ready').waitFor();
      const f=p.frameLocator('#investigation');
      assert.equal(await f.locator('#narrative-timeline-detail').getAttribute('data-episode-id'),k);
      return f;
    };
    const timeline=await api('/progress-timeline/reviewed.json');
    for(const [k,brief] of Object.entries(data.decision_briefs)){
      await go(k);
      const event=timeline.events[timeline.records.find(v=>v.id===k).milestone];
      for(const [key,sel] of Object.entries({title:'.brief h1',what:'.facts .what dd',who:'.facts .who dd',why:'.facts .gap dd'})){
        assert.equal((await p.locator(sel).first().textContent()).trim(),brief[key]);
      }
      if(k===lot){await p.evaluate(()=>document.fonts.ready);await p.waitForTimeout(1000);await shot('brief')}
      for(const q of [event.heading,brief.title]){
        const input=p.locator('#top textarea');
        await input.fill(q);
        await p.locator('#top .suggestions .choice[data-key="record:'+k+'"]').first().waitFor();
        await input.fill('');await input.press('Escape');
      }
      const hit=p.locator('.quick-source').first();
      assert.equal(await hit.getAttribute('data-doc'),brief.doc);
      assert.equal(await hit.getAttribute('data-page'),String(brief.page));
      await hit.click();await decode();
      assert.equal(await p.locator('#panel [data-pages]').inputValue(),String(brief.page));
      await close();
      const frame=await deep(k);
      assert((await frame.locator('#narrative-timeline-detail').textContent()).includes(event.heading));
      await p.goBack();await p.locator('body[data-layer="2"]').waitFor();
      assert.equal(await p.locator('.go-deep:visible').first().getAttribute('data-key'),'record:'+k);
      verified.briefs.push(k);
    }
    await go(lot);
    const f=await deep(lot),l=s=>f.locator(s).first();
    if(mobile)await l('[data-section=discovery]').click();
    else if(await l('#narrative-toggle-discovery').getAttribute('aria-expanded')==='false')await l('#narrative-toggle-discovery').click();
    await l('.layoutCollectionOverview>summary').click();
    const input=l('#municipal-document-search');
    async function search(q,doc,match){
      const reply=p.waitForResponse(r=>r.url().includes('/context-api/corpus?')&&new URL(r.url()).searchParams.get('q')===q&&r.status()===200);
      await input.fill(q);await input.press('Enter');await reply;
      await l('#municipal-document-results[data-corpus-state=ready]').waitFor();
      const hit=l('[data-document-id="'+doc+'"]');
      if(match)await hit.waitFor();else assert.equal(await hit.count(),0);
      return hit;
    }
    for(const [doc,r] of Object.entries(root.admissions)){
      const hit=await search(r.meta.catalog_title,doc,active);
      if(doc.includes('cecbde73')){
        await input.scrollIntoViewIfNeeded();await p.waitForTimeout(300);await shot('catalogue');
      }
      if(active){
        assert.equal(await hit.locator('strong').innerText(),r.meta.catalog_title);
        assert.match(await hit.innerText(),/טקסט לחיפוש אינו זמין/);
        await hit.click();await decode();
        if(doc.includes('cecbde73'))await shot('original');
        await close();
        assert.equal(hash(await (await p.request.get(url+'/context-api/corpus-source/'+doc)).body()),r.sha);
      }else assert.equal((await p.request.get(url+'/context-api/corpus-source/'+doc)).status(),404);
      verified.documents.push(doc);
    }
    const x=root.items.find(x=>x.item===33708);
    const hit=await search('שינויים בסמכות מהנדס',x.doc,true);
    assert.equal(await hit.locator('strong').innerText(),(active?x.after:x.before).catalog_title);
    await l('.layoutDocumentDates>summary').click();
    await l('#municipal-document-from').fill('2023-02-05');
    const done=p.waitForResponse(r=>r.url().includes('date_to=2023-02-05'));
    await l('#municipal-document-to').fill('2023-02-05');await done;
    await l('#municipal-document-results[data-corpus-state=ready]').waitFor();
    assert.equal(await hit.count(),active?1:0);await shot('date');
    assert(await p.evaluate(()=>document.documentElement.scrollWidth<=innerWidth+1));
    assert.deepEqual(errors,[]);
    console.log(suffix,verified.briefs.length,'briefs',verified.documents.length,'catalogue checks');
    fs.writeFileSync(path.join(out,'unified.json'),JSON.stringify(audit,null,2));
  }catch(e){console.log(suffix,verified.briefs.length,verified.documents.length,errors.slice(0,3));await shot('error');throw e}
  finally{await b.close()}
}
(async()=>{
  fs.mkdirSync(out,{recursive:true});
  const state=await (await fetch(desk+'/state')).json();
  assert(!state.busy&&!state.error);
  for(const side of ['candidate','retained']){
    await Promise.all([run(chromium,false,side,state),run(webkit,true,side,state)]);
  }
})().catch(e=>{console.error(e);process.exitCode=1});
