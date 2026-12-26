// Run against a fresh verification workspace. Refuse all ordinary ports and nonlocal requests.
const {chromium,webkit}=require('playwright');
const fs=require('node:fs'),path=require('node:path'),crypto=require('node:crypto'),assert=require('node:assert/strict');
const root=process.argv[2],profile=process.argv[3],mobile=profile==='phone';
assert(/^verify\d+$/.test(path.basename(root))&&['desktop','phone'].includes(profile));
const key=fs.readFileSync(path.join(root,'owner.key'),'utf8'), desk='http://127.0.0.1:32270';
const file=f=>path.join(root,f);
const hash=buffer=>crypto.createHash('sha256').update(buffer).digest('hex');
const audit={profile,scenario:'scripted',checks:[],screens:[],errors:[]};
async function run(){
  const browser=await (mobile?webkit:chromium).launch();
  const context=await browser.newContext({viewport:mobile?{width:390,height:844}:{width:1376,height:880},
    isMobile:mobile,hasTouch:mobile,locale:'he-IL'});
  const p=await context.newPage(),q=await context.newPage();
  const shot=async(page,name,fullPage=false)=>{
    await page.evaluate(()=>document.fonts.ready);
    await page.waitForTimeout(380);
    const overflow=await page.evaluate(()=>document.documentElement.scrollWidth-innerWidth);
    assert(overflow<=1,name+' overflow '+overflow);
    const png=path.resolve(file(name+'.png'));
    await page.screenshot({path:png,fullPage,animations:'disabled'});
    audit.screens.push(png);
  };
  for(const page of [p,q]){
    page.setDefaultTimeout(6000);
    page.on('pageerror',e=>audit.errors.push(e.message));
    await page.route(url=>url.protocol.startsWith('http')&&!['32270','32271','32272'].some(
      port=>url.origin==='http://127.0.0.1:'+port),r=>{audit.errors.push('unexpected origin');return r.abort();});
  }
  const state=async()=> (await (await p.request.get(desk+'/state')).json()).research;
  const click=async action=>{
    const ready=p.waitForResponse(r=>r.url()===desk+'/state');
    await p.locator('[data-exercise='+action+']').click();
    assert.equal((await ready).status(),200);
    await p.waitForTimeout(140);
  };
  const view=async name=>p.getByRole('button',{name,exact:true}).click();
  try{
    assert.equal((await state()).present,false);
    await p.goto(desk+'/#owner='+key);
    await p.locator('[data-exercise=arrival]').waitFor();
    await shot(p,'operator-before');
    await click('arrival');
    assert.equal((await state()).turns.length,0);
    await shot(p,'operator-after');
    await view('Processing');
    await click('run');
    const result=await state();
    assert.equal(result.stage,'Review complete');
    assert.equal(result.private,4);
    assert.deepEqual(result.findings.filter(f=>f.adjudication).map(f=>f.field).sort(),
      ['completion','expenditure','other_project']);
    assert.equal(result.findings.find(f=>f.field==='expenditure').result,'corrected');
    assert.equal(result.previews.candidate,undefined);
    await p.locator('summary').filter({hasText:'expenditure · corrected'}).click();
    await shot(p,'processing',true);
    await view('Website differences');
    await p.getByText('Offline knowledge changes').waitFor();
    await shot(p,'differences',true);
    for(const action of ['editorial','include','build'])await click(action);
    await view('Preview');
    const ready=await state();
    audit.editions=ready.previews;
    assert.equal(ready.active,ready.previews.candidate.edition);
    for(const side of ['retained','candidate']){
      const after=side==='candidate', info=ready.previews[side];
      const href=await p.locator('#view a[href*="question="]').nth(after?1:0).getAttribute('href');
      assert.equal(href,info.url);
      await p.locator('[data-retrieve='+side+']').click();
      await p.locator('#result-'+side).getByText(/Council approved/).waitFor();
      const api=await (await p.request.get(desk+'/lookup?side='+side+'&q=0314-22')).json();
      assert.equal(api.edition,info.edition);
      const hit=api.hits[0];
      fs.writeFileSync(file(side+'-packet.json'),JSON.stringify(api,null,2));
      assert.equal(hit.generation,false);
      assert.equal(hit.evidence.length,after?2:1);
      assert.equal(hit.verified.approval.stage,'authorization');
      if(after){
        assert.equal(hit.verified.assertion.evidence.column,5);
        assert.equal(hit.verified.assertion.period,'2023-01-01 to 2023-12-31');
        assert.equal(hit.verified.uncertainty.status,'unresolved');
        await shot(p,'evidence',true);
      }
      const response=await q.goto(href);
      assert.equal(response.headers()['x-municipal-edition'],info.edition);
      await q.getByText('מה ידוע על הרחבת הספרייה בבית הספר ארז?',{exact:true}).first().waitFor();
      const text=await q.locator('body').innerText();
      assert.equal(text.includes('480,000'),after);
      assert.equal(text.includes('דיווח כספי על הרחבת הספרייה'),after);
      if(after)assert(text.includes('אין במסמכים אישור שהעבודות הושלמו'));
      await shot(q,after?'answer-after':'answer-before',true);
      const proof=hit.evidence.at(-1);
      const origin=new URL(href).origin;
      const pdf=await q.request.get(origin+'/context-api/corpus-source/'+proof.doc);
      assert.equal(hash(await pdf.body()),proof.sha);
      const sel='[data-doc="'+proof.doc+'"][data-page="'+proof.physical+'"]:visible';
      await q.locator(sel).first().click();
      const image=q.locator('#panel[open] .page-image img').first();
      await image.waitFor();
      await image.evaluate(el=>el.decode());
      const src=await image.evaluate(el=>el.src);
      assert.equal(new URL(src).searchParams.get('page'),String(proof.physical));
      const bytes=await q.request.get(src);
      assert.equal(hash(await bytes.body()),hash(await (await p.request.get(desk+'/evidence?source='+
        (after?'audit':'minutes')+'&page='+proof.physical)).body()));
      await shot(q,'source-'+side);
      if(after)audit.page=src;
    }
    audit.checks.push('four views','Hebrew answer and event','proposal gates','PDF identity and page pixels','retrieval');
    const replay=p.waitForResponse(r=>r.url()===desk+'/state');
    await p.locator('#check').click(); await replay;
    const again=await state();
    assert.deepEqual(again.turns,ready.turns);
    assert.equal(again.rev.id,ready.rev.id);
    audit.turns=again.turns.length;
    audit.revision=again.rev.id;
    fs.writeFileSync(file('review.json'),JSON.stringify(again,null,2));
    await click('withdraw');
    for(const url of [audit.page,ready.previews.candidate.url,
        'http://127.0.0.1:32272/progress-timeline/reviewed.json',desk+'/lookup?side=active&q=0314-22',
        desk+'/lookup?side=candidate&q=0314-22',desk+'/evidence?source=audit&page=2']){
      assert.equal((await p.request.get(url)).status(),409,url);
    }
    await shot(p,'withdrawn');
    await click('rollback');
    const restored=await state();
    assert.equal(restored.active,ready.previews.retained.edition);
    const packet=await (await p.request.get(desk+'/lookup?side=active&q=0314-22')).json();
    assert.deepEqual(packet,JSON.parse(fs.readFileSync(file('retained-packet.json'))));
    await q.goto(restored.previews.retained.url);
    await q.getByText(/בהחלטה אין נתונים/).first().waitFor();
    assert(!(await q.locator('body').innerText()).includes('480,000'));
    assert.equal((await p.request.get(audit.page)).status(),409);
    audit.checks.push('replay','withdrawal','blocked source, website and retrieval','restored retained pair');
    assert.deepEqual(audit.errors,[]);
    audit.passed=true;
    audit.results=['review.json','retained-packet.json','candidate-packet.json','contract.json'].map(f=>path.resolve(file(f)));
  }finally{
    fs.writeFileSync(file('browser.json'),JSON.stringify(audit,null,2));
    await browser.close();
  }
}
run().then(()=>console.log(profile,'passed',audit.checks)).catch(e=>{console.error(e);process.exitCode=1});
