// Exercise the existing Reader. Compare both form factors with the untouched synthetic parent.
const {chromium,webkit}=require('playwright');
const fs=require('node:fs'), path=require('node:path'), assert=require('node:assert/strict');
const root=path.resolve(process.argv[2]);
const incremental=process.argv[3]==='--incremental';
const actions=process.argv[3]==='--actions';
const load=name=>JSON.parse(fs.readFileSync(path.join(root,name+'.json')));
const info=load(incremental?'B':'preview');
const previous=incremental?load('A'):null;
const origins=(actions?[32288,32289]:incremental?[32284,32285]:[32282,32283]).map(port=>'http://127.0.0.1:'+port);
const hash=bytes=>require('node:crypto').createHash('sha256').update(bytes).digest('hex');
const report={edition:info.edition,checks:[],screenshots:[],errors:[]};
const norm=s=>s.replace(/\s+/g,' ').trim();
async function verify(phone){
  const browser=await (phone?webkit:chromium).launch();
  const profile=phone?'phone':'desktop';
  try{
    const context=await browser.newContext({viewport:phone?{width:390,height:844}:{width:1376,height:880},
      isMobile:phone,hasTouch:phone,locale:'he-IL',serviceWorkers:'block'});
    const page=await context.newPage();
    page.setDefaultTimeout(9000);
    page.on('pageerror',e=>report.errors.push(e.message));
    page.on('response',r=>{if(r.status()>=400)report.errors.push(String(r.status())+' '+r.url())});
    await page.route(x=>x.protocol.startsWith('http')&&!origins.includes(x.origin),r=>{
      report.errors.push('unexpected origin '+new URL(r.request().url()).origin+' '+r.request().resourceType());
      return r.abort();
    });
    async function shot(name){
      await page.evaluate(()=>document.fonts.ready);
      await page.waitForTimeout(400);
      const file=path.join(root,profile+'-'+name+'.png');
      await page.screenshot({path:file,animations:'disabled',fullPage:true});
      report.screenshots.push(file);
      assert(await page.evaluate(()=>document.documentElement.scrollWidth-innerWidth<=1),'page overflow');
    }
    if(!incremental){
      assert.equal(new URL(info.before).origin,origins[0]);
      const resp=await page.goto(info.before,{waitUntil:'networkidle'});
      assert.equal(resp.headers()['x-municipal-edition'],actions?info.parentEdition:'before');
      await shot('before');
    }
    for(const edition of (previous?[previous,info]:[info])){
      const origin=origins[Number(edition===info)];
      const prefix=previous?(edition===previous?'before-':'after-'):'';
      let i=0;
      for(const [id,q] of Object.entries(edition.questions)){
        i++;
        const url=edition.urls[id];
        assert.equal(new URL(url).origin,origin);
        if(actions){
          const retained=await page.goto(url.replace(origin,origins[0]),{waitUntil:'networkidle'});
          assert.equal(retained.headers()['x-municipal-edition'],info.parentEdition);
          await shot('retained-'+i);
          assert(!norm(await page.locator('body').innerText()).includes(norm(q.answer)));
        }
        const resp=await page.goto(url,{waitUntil:'networkidle'});
        assert.equal(resp.headers()['x-municipal-edition'],edition.edition);
        await shot(prefix+'answer-'+i);
        const body=norm(await page.locator('body').innerText());
        assert(body.includes(norm(q.title))&&body.includes(norm(q.answer)),id+' answer missing');
        const sources=new Map(q.originals.map(x=>['doc-'+x.sha.slice(0,20)+'/'+x.physical,x]));
        const openSources=async()=>{
          await page.getByText('לעיון במקורות',{exact:true}).first().click();
          await page.locator('#investigation.ready').waitFor();
          const frame=page.frameLocator('#investigation');
          await frame.locator('[data-doc]:visible').first().waitFor();
          return frame;
        };
        const frame=await openSources();
        if(sources.size>1)await shot(prefix+'citations-'+i);
        const buttons=frame.locator('[data-doc]:visible');
        const controls=[];
        for(let j=0;j<await buttons.count();j++){
          const b=buttons.nth(j);
          controls.push([await b.getAttribute('data-doc'),Number(await b.getAttribute('data-page'))]);
        }
        for(const [k,x] of sources){
          const j=controls.findIndex(([doc,n])=>doc+'/'+n===k);
          assert(j>=0,'Missing visible citation '+k+' for '+id);
          const [doc,n]=controls[j];
          const original=await page.request.get(origin+'/context-api/corpus-source/'+doc);
          assert.equal(hash(await original.body()),x.sha);
          await buttons.nth(j).click();
          const image=(phone?page:frame).locator('img[src*="reader-source/'+doc+'?page='+n+'"]:visible').first();
          await image.waitFor();
          await image.evaluate(el=>el.decode());
          const src=new URL(await image.evaluate(el=>el.src));
          assert.equal(src.origin,origin);assert.equal(Number(src.searchParams.get('page')),n);
          assert.equal(hash(await (await page.request.get(src.href)).body()),x.image);
          if(!report.checks.some(a=>a.profile===profile&&a.sha===x.sha))await shot('source-'+x.sha.slice(0,8));
          report.checks.push({edition:edition.edition,profile,id,sha:x.sha,physical:n,original:true,image:true});
          if(phone){
            await page.locator('#panel[open] [aria-label="סגירה"]').first().click();
            await page.locator('#panel[open]').waitFor({state:'hidden'});
          }
        }
      }
    }
    assert.deepEqual(report.errors,[]);
  }finally{await browser.close();}
}
(async()=>{
  try{await verify(false);await verify(true);report.passed=true;}
  catch(e){report.passed=false;report.errors.push(e.message);throw e;}
  finally{
    const name=report.passed?'browser.json':'browser-failure-'+Date.now()+'.json';
    fs.writeFileSync(path.join(root,name),JSON.stringify(report,null,2));
    console.log(name,report.checks.length,report.errors);
  }
})().catch(e=>{console.error(e);process.exitCode=1;});

