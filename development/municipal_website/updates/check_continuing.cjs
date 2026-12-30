// Private local previews. Read the active reviewed contents, never send a draft.
const assert = require('node:assert/strict');
const {chromium, webkit} = require('playwright');
const clean=s=>s.replace(/[\s\u200e\u200f\u2066-\u2069\u061c]/gu,'');
const optional=Number(process.argv[2]);
if(process.argv[2]) assert.ok([32333,32335,32337,32339,32341,32343,32345,32347].includes(optional),'Select a private resident preview');
const ports = process.argv[2]?[optional]:[32329,32330,32331];
async function visit(browser,port,width,height){
  const origin='http://127.0.0.1:'+port;
  const phone=width<500;
  const p=await browser.newPage({viewport:{width,height},locale:'he-IL',isMobile:phone,hasTouch:phone,serviceWorkers:'block'});
  p.setDefaultTimeout(20000);
  const errors=[];
  p.on('pageerror',e=>errors.push(e.message));
  p.on('response',r=>{if(r.status()>=400)errors.push([r.status(),r.url()]);});
  p.on('request',r=>{
    if(r.url().startsWith('http') && new URL(r.url()).origin!==origin) errors.push('External request');
    if(r.method()!=='GET' && r.url()!==origin+'/context-api/ask') errors.push(r.method());
  });
  const guide=p.locator('.rq-plus');
  const click=async selector=>guide.locator(selector).first().click();
  const dataPath=port===ports[0]?'/progress-timeline/reviewed.json':'/questions.json';
  const [res]=await Promise.all([p.waitForResponse(r=>r.url()===origin+dataPath),
    p.goto(origin+'/?browse=discover',{waitUntil:'domcontentloaded'})]);
  const payload=await res.json(),data=payload.resident_questions||payload;
  const items=data.projects.flatMap(x=>x.questions);
  const detail=async(id,num)=>{
    const nodes=guide.locator('[data-action=open]');
    const i=await nodes.evaluateAll((buttons,k)=>buttons.findIndex(b=>b.dataset.id===k&&!b.dataset.step),id);
    assert.ok(i>=0,'Question missing on discovery page '+id);
    await nodes.nth(i).click();
    await guide.locator('.rq-answer').waitFor();
    assert.equal(new URL(p.url()).searchParams.get('investigation'),id);
    if(num>1)assert.equal(await guide.locator('.rq-step').count(),num);
  };
  const fits=async()=>{
    await p.evaluate(()=>document.fonts.ready);
    const overflow=await guide.evaluate(el=>[el,...el.querySelectorAll('*')].filter(
        x=>x.clientWidth && x.scrollWidth>x.clientWidth+2).map(x=>[x.tagName,x.className,x.clientWidth,x.scrollWidth]));
    assert.deepEqual(overflow,[]);
    assert.ok(await p.evaluate(()=>document.documentElement.scrollWidth<=innerWidth+1));
  };
  const verify=async v=>{
    assert.equal(clean(await guide.locator('.rq-answer').innerText()),clean(v.answer));
    const refs=guide.locator('.rq-ref [data-doc]');
    const actual=await refs.evaluateAll(rows=>rows.map(x=>[x.dataset.doc,x.dataset.page||x.dataset.section]));
    assert.deepEqual(actual,v.proof.map(x=>[x.doc,String(x.page||x.section)]));
    await fits();
  };
  await guide.locator('.featured').waitFor();
  await fits();
  let history=0,links=0;
  for(const q of items){
    await detail(q.id,q.versions.length);
    await verify(q.versions.at(-1));
    for(let i=0;i<q.versions.length;i++){
      const v=q.versions[i];
      if(q.versions.length>1)await click('.rq-step[data-step="'+(i+1)+'"]');
      await verify(v);
      history++;
      links+=v.proof.length;
    }
    await click('[data-action=home]');
  }
  for(const panel of ['money','check','places','takepart','find']){
    if(!await guide.locator('[data-lens="'+panel+'"]').count()) continue;
    await click('[data-lens="'+panel+'"]');
    await fits();
    if(panel==='money'){
      for(const group of data.continuing.collections){
        await click('[data-group="'+group.id+'"]');
        assert.equal(await guide.locator('.rq-flow li').count(),group.steps.length);
        for(const summary of await guide.locator('.rq-calc summary').all())await summary.click();
        await fits();
      }
    }
    if(panel==='check'){
      const summaries=guide.locator('.rq-fact summary');
      assert.equal(await summaries.count(),data.continuing.checks.length);
      for(const summary of await summaries.all())await summary.click();
      await fits();
    }
    if(panel==='places'){
      for(const area of data.continuing.places){
        await click('.rq-select button[data-place="'+area.id+'"]');
        assert.equal(await guide.locator('.rq-point').count(),area.points.length);
        assert.equal(await guide.locator('.rq-group .rq-block').count(),area.projects.length);
        await fits();
      }
    }
    if(panel==='takepart')assert.equal(await guide.locator('.rq-state').count(),data.continuing.windows.length);
    if(panel==='find'){
      const field=guide.getByRole('searchbox');
      await field.fill(items[0].title);
      await field.press('Enter');
      const result=guide.locator('.rq-results [data-id]').first();
      await result.waitFor();
      assert.equal(await result.getAttribute('data-id'),items[0].id);
      await fits();
      await field.fill('0000000/999999');
      await field.press('Enter');
      await p.waitForFunction(()=>document.querySelector('.rq-results').innerText.includes('לא נמצאה'));
      assert.equal(await result.count(),0);
    }
    await click('[data-action=home]');
  }
  assert.deepEqual(errors,[]);
  console.log(JSON.stringify({port,width,height,authority:data.continuing.code,questions:items.length,
    edition:res.headers()['x-municipal-edition'],history,links,errors}));
  await p.close();
}
(async()=>{
  for(const [engine,w,h] of [[chromium,1440,1000],[webkit,390,844],[webkit,320,640]]){
    // The Reader records both tab and route state. Pace the complete
    // history traversal below WebKit's 100 history writes in ten seconds.
    const browser=await engine.launch({slowMo:engine===webkit?300:0});
    try {for(const port of ports)await visit(browser,port,w,h);}
    finally {await browser.close();}
  }
})().catch(err=>{console.error(err);process.exitCode=1;});
