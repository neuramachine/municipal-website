// Run on a local Reader. Optionally supply MUNICIPAL_RESIDENT_DIR to exercise
// public document ids from the published resident snapshot without a deployment.
const assert=require('node:assert/strict');
const {execFileSync}=require('node:child_process');
const path=require('node:path'),fs=require('node:fs');
const {chromium,webkit}=require(path.join(execFileSync('npm',['root','-g'],{encoding:'utf8'}).trim(),'playwright'));
const {home,example}=require('./reader-url.cjs');
const resident=process.env.MUNICIPAL_RESIDENT_DIR;
const query='האם שביל האופניים בדליות כבר פתוח?';
const address='דליות 6';
const find=(p,s)=>p.frameLocator('main > iframe').locator(s).first();
async function check(engine,mobile){
  const browser=await engine.launch();
  try{
    const p=await browser.newPage({viewport:mobile?{width:390,height:844}:{width:1390,height:900},
      isMobile:mobile,hasTouch:mobile,locale:'he-IL'});
    p.setDefaultTimeout(20000);
    const errors=[],requests=[],asked=[];
    p.on('pageerror',e=>errors.push(e.message));
    p.on('request',r=>requests.push(new URL(r.url()).pathname));
    await p.route('**/context-api/ask',r=>{
      asked.push(r.request().postDataJSON().query);
      return r.fulfill({status:504,body:''});
    });
    if(resident){
      for(const [pattern,name] of [['**/progress-timeline/reviewed.json','timeline'],
        ['**/api/presentation*','presentation'],['**/context-api/resident-geography*','geography']])
        await p.route(pattern,r=>r.fulfill({path:path.join(resident,name+'.json'),contentType:'application/json'}));
    }
    async function start(){
      await p.goto(home,{waitUntil:'domcontentloaded'});
      await p.locator('.rh-row').first().waitFor();
    }
    const tab=name=>p.locator('[data-tab='+name+']').click();
    await start();
    assert.ok(!requests.some(s=>['/progress-timeline/reviewed.json','/context-api/resident-geography','/municipalities/ask'].includes(s)));
    assert.ok(await p.locator('#reader-home').evaluate(n=>n.scrollWidth<=innerWidth));
    await tab('area');
    await p.locator('.rh-chip').first().click();
    await p.locator('.rh-row').first().waitFor();
    await p.locator('.rh-follow').first().click();
    await tab('recent');
    await p.locator('.rh-chip').nth(1).click();
    await p.locator('.rh-follow').click();
    await tab('projects');
    await p.locator('.rh-chips button').filter({hasText:'תקציב ומימון'}).click();
    await p.locator('.rh-project .rh-kinds').first().waitFor();
    assert.ok((await p.locator('.rh-project .rh-kinds').allTextContents()).every(t=>t.includes('תקציב ומימון')));
    await p.locator('.rh-project .rh-follow').first().click();
    await tab('saved');
    await p.locator('#rh-content>.rh-project').nth(2).waitFor();
    assert.equal(await p.locator('.rh-follow[aria-pressed=true]').count(),3);
    const key=await p.evaluate(()=>Object.keys(localStorage).find(k=>k.startsWith('reader.follows.')));
    // Simulate a prior read marker, leaving the published records untouched.
    await p.evaluate(k=>{
      const entries=JSON.parse(localStorage.getItem(k));
      entries[Object.keys(entries).find(n=>n.startsWith('project:'))]='previous';
      localStorage.setItem(k,JSON.stringify(entries));
    },key);
    await start();
    await p.locator('#rh-saved.rh-new').waitFor();
    await tab('saved');
    await p.locator('.rh-changed').click();
    await p.locator('#rh-saved.rh-new').waitFor({state:'detached'});
    await p.locator('.rh-project>.rh-link').first().click();
    await find(p,'.rq-project[open]').waitFor();
    assert.equal(await find(p,'.rq-follow').getAttribute('aria-pressed'),'true');
    await find(p,'.rq-ledger summary').click();
    await find(p,'.rq-ledger[open] .rq-note').waitFor();
    await find(p,'.rq-ledger[open] .rq-update a').waitFor();
    await find(p,'.rq-follow').click();
    await find(p,'#ask-question').fill(query);
    await find(p,'#municipal-menu-matches a[data-kind=question]').waitFor();
    const before=await find(p,'#municipal-menu-matches').innerText();
    assert.ok(before.includes('התאמה חלקית'));
    assert.deepEqual(asked,[]);
    await find(p,'.searchAskButton').click();
    await find(p,'[data-search-state=timed_out]').waitFor();
    assert.equal(await find(p,'#municipal-menu-matches').innerText(),before);
    assert.deepEqual(asked,[query]);
    await start();
    await tab('topics');
    await p.locator('.rh-question').first().waitFor();
    await p.locator('#rh-query').fill(query);
    await p.locator('#rh-query').press('Enter');
    await p.locator('.rh-question').filter({hasText:'אופניים'}).first().click();
    await find(p,'#pt-dialog[open]').waitFor();
    assert.ok((await find(p,'#pt-dialog-title').innerText()).includes('אופניים'));
    console.log(engine.name(),'fast home, area, topics, saved changes, projects, search and timeout passed');
    if(resident){
      const qid='katzrin/district12:housing-readiness';
      const data=JSON.parse(fs.readFileSync(path.join(resident,'timeline.json')));
      const question=data.questions.find(q=>q.id===qid);
      const record=question.records.find(id=>data.records.some(r=>r.id===id&&r.is_decision));
      const dest=new URL(example);
      for(const [name,value] of Object.entries({record,scope:'record:'+record,event:'record-'+record}))dest.searchParams.set(name,value);
      dest.hash=new URLSearchParams({question:qid});
      await p.goto(dest.href,{waitUntil:'domcontentloaded'});
      await find(p,'#pt-dialog[open] .rq-refs').waitFor();
      const copies=p.frameLocator('main > iframe').locator('.pt-citation-copy');
      const expected=question.parts.filter(part=>part.kind!=='record_request').flatMap(part=>(part.sources||[])
        .filter(s=>s.sha).map(s=>home+'context-api/corpus-source/'+data.source_copies[s.sha]+(s.pages.length?'#page='+s.pages[0]:'')));
      assert.ok(expected.length>0);
      assert.deepEqual(await copies.evaluateAll(ns=>ns.map(n=>n.href)),expected);
      await find(p,'.rq-overview summary').click();
      await find(p,'.rq-overview .rq-jump').click();
      await find(p,'#pt-dialog .rq-refs').click();
      if(mobile){
        await find(p,'.rq-back').click();
        assert.ok(await find(p,'.rq-refs').evaluate(n=>n===document.activeElement));
      }
      const deleted=question.parts[0].sources[0].sha;
      delete data.source_copies[deleted];
      await p.route('**/progress-timeline/reviewed.json',r=>r.fulfill({json:data}));
      await p.reload({waitUntil:'domcontentloaded'});
      await find(p,'.rq-row .r-unavailable').waitFor({state:'attached'});
      assert.equal(await p.frameLocator('main > iframe').locator('a[href*=":8794/"]').count(),0);
      console.log(engine.name(),expected.length,'registered links, section jumps and unavailable copy passed');
    }
    if(!mobile){
      await start();
      await p.locator('#rh-query').fill(address);
      await p.locator('#rh-query').press('Enter');
      await find(p,'.rm-around .rm-results article a').waitFor({timeout:35000});
      const contents=()=>find(p,'.rm-results').innerText();
      const initial=await contents();
      await find(p,'.rm-around select').selectOption('250');
      assert.notEqual(await contents(),initial);
      assert.ok(!await find(p,'.timelinePanel').isVisible());
      assert.ok(!decodeURI(p.url()).includes(address));
      assert.ok(!await p.evaluate(a=>JSON.stringify(localStorage).includes(a),address));
      const target=find(p,'.rm-results article a');
      const id=new URL(await target.evaluate(a=>a.href)).searchParams.get('record');
      await target.click();
      await find(p,'#narrative-timeline-detail[data-episode-id="'+id+'"]').waitFor({state:'attached'});
      await find(p,'.r-title').waitFor();
      console.log(engine.name(),'address, distance selection, privacy and nearby record passed');
    }
    // A slow document preview can arrive after the answer service fails.
    // It must keep the city scope and hide serialized index fields.
    const cityQuery='כמה כסף אישרה מועצת קצרין בישיבה 312 לשיפוץ מוזיאון קצרין?';
    let release;
    const gate=new Promise(resolve=>{release=resolve;});
    await p.route('**/context-api/search-suggestions',async r=>{
      await gate;
      await r.fulfill({json:{results:[{kind:'connection',status:'graph_field',title:'מוזיאון',
        matched:'subject label = test',href:example}]}});
    });
    await start();
    const preview=p.waitForRequest(r=>r.url().endsWith('/context-api/search-suggestions'));
    await p.locator('#rh-query').fill(cityQuery);
    await p.locator('#rh-query').press('Enter');
    await p.locator('.rh-more').first().click();
    assert.equal((await preview).postDataJSON().record,'');
    assert.deepEqual(asked,[query]);
    await find(p,'.searchAskButton').click();
    await find(p,'[data-search-state=timed_out]').waitFor();
    release();
    const result=find(p,'#municipal-search-dropdown [data-kind=connection]');
    await result.waitFor();
    assert.ok(!(await result.innerText()).includes('subject label'));
    assert.deepEqual(asked,[query,cityQuery]);
    assert.deepEqual(errors,[]);
    console.log(engine.name(),'city scope, delayed document fallback and clean snippets passed');
  }finally{await browser.close();}
}
(async()=>{await check(chromium,false);await check(webkit,true);})().catch(e=>{console.error(e);process.exitCode=1;});
