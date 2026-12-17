const engines=require('playwright'),assert=require('node:assert/strict');
const {profiles,setup,log,home,base,sha,record,timeline,manifest}=require(process.env.U+'/common.cjs');
const {claims}=require(process.env.U+'/../regression/cases-v2.json');
const ref=claims.find(q=>q.name==='span');
const checks=require(process.env.U+'/../regression/checks.cjs');
async function run(browser,profile){
 const {page,frame,ctx,go,collect}=await setup(browser,profile);
 let count=0;
 page.on('request',r=>{if(r.url()===base+'/context-api/ask')count++});
 const click=n=>profiles[profile][3]?n.tap():n.click();
 const row={status:'PASS',id:'search.source',query:ref.query};
 try{
  await go(home);
  await page.locator('#rh-query:enabled').waitFor();
  const field=frame.locator('#ask-question'),drop=frame.locator('#municipal-search-dropdown');
  const search=page.waitForResponse(r=>r.url()===base+'/context-api/ask',{timeout:30000}).catch(()=>null);
  await page.locator('#rh-query').fill(ref.query);
  await page.locator('#rh-query').press('Enter');
  await page.waitForFunction(()=>document.querySelector('.rh-more')?.getClientRects().length||document.querySelector('main>iframe')?.getClientRects().length);
  const more=page.locator('.rh-more:visible').first();
  if(await more.isVisible()&&!await field.isVisible())await click(more);
  const response=await search;assert.ok(response?.ok());
  assert.equal((await response.json()).status,'answered');
  await frame.locator('#municipal-search-dropdown[data-search-state=answered]').waitFor();
  const citation=drop.locator('.searchCitation').first();
  await click(citation.locator('summary'));
  const link=citation.locator('a[href$="#page='+ref.pages[0]+'"]').first();
  await link.scrollIntoViewIfNeeded();
  async function snapshot(){
    return {query:await field.inputValue(),...await drop.evaluate(n=>{
     const a=n.querySelector('.municipalSearchAnswer');
     return {visible:!!a.getClientRects().length,state:n.dataset.searchState,answer:a.innerText,
      citations:[...a.querySelectorAll('.searchCitation a')].map(a=>a.pathname+a.hash),
      position:{results:n.scrollTop,answer:a.scrollTop,window:n.ownerDocument.defaultView.scrollY},
      expanded:[...n.querySelectorAll('details[open]')].map(x=>x.className),results:n.querySelectorAll('a').length};
    })};
  }
  row.before=await snapshot();
  assert.equal(row.before.query,ref.query);
  assert.ok(row.before.answer.includes(ref.text));
  for(const p of ref.pages)assert.ok(row.before.citations.some(c=>c.endsWith('#page='+p)));
  // PDF tabs can omit DOMContentLoaded entirely. Observe the actual
  // navigation response, then compare the published bytes to the QA pin.
  const url=new URL(await link.evaluate(n=>n.href));
  assert.equal(url.origin,base);
  row.source=url.pathname+url.hash;
  const request=new URL(url);request.hash='';
  const opening=ctx.waitForEvent('page');
  const receiving=ctx.waitForEvent('response',{predicate:r=>r.url().split('#')[0]===request.href,timeout:8000}).catch(()=>null);
  await click(link);
  const tab=await opening,received=await receiving;
  assert.ok(received,'no matching document response');
  row.delivery={status:received.status(),type:received.headers()['content-type'],edition:received.headers()['x-municipal-edition']};
  assert.equal(row.delivery.status,200);assert.ok(row.delivery.type.startsWith('application/pdf'));
  assert.equal(row.delivery.edition,manifest.snapshot);
  const document=await ctx.request.get(url.href);assert.equal(document.status(),200);
  row.digest=sha(await document.body());row.sourceVerified=row.digest===ref.digest;
  await tab.close();await page.bringToFront();
  row.after=await snapshot();
  await click(field);
  await field.evaluate(n=>new Promise(done=>n.ownerDocument.defaultView.requestAnimationFrame(()=>done())));
  row.focused=await snapshot();
  row.extraRequests=count-1;
  row.check=checks.statePreserved(row);assert.equal(row.check.status,'pass');
  assert.deepEqual(row.before.expanded,row.after.expanded);
  assert.equal(row.before.results,row.after.results);
  await page.locator('.skip-link').focus();await page.keyboard.press('Enter');
  row.searchFocus=await field.evaluate(n=>n===n.ownerDocument.activeElement);assert.ok(row.searchFocus);
  const id=timeline.menu_questions.find(q=>q.audience==='decision'&&q.records.length).records[0];
  await go(record(id)+'#selected-view='+id);
  await frame.locator('.pt-selected-decision').waitFor();
  await page.locator('.skip-link').focus();await page.keyboard.press('Enter');
  row.recordFocus=await page.evaluate(()=>{const d=document.querySelector('main>iframe').contentDocument,a=d.activeElement;return {id:a.id,cls:a.className,visible:!!a.getClientRects().length&&a!==d.body}});
  assert.ok(row.recordFocus.visible);assert.equal(new URL(page.url()).searchParams.get('record'),id);
  assert.equal(count,1);
  // The final destination can include visible, lazy source crops. Keep the
  // document open until its requested images have actually decoded.
  await page.waitForFunction(()=>{
    const doc=document.querySelector('main>iframe')?.contentDocument;
    if(!doc?.querySelector('.pt-selected-decision'))return false;
    return [...doc.querySelectorAll('img.nEvidenceCrop[src]')].every(img=>img.complete && img.naturalWidth>0);
  });
  row.sourceImages=await frame.locator('img.nEvidenceCrop[src]').evaluateAll(images=>
    images.map(img=>[img.naturalWidth,img.naturalHeight]));
  assert.ok(row.sourceImages.every(([width,height])=>width>0&&height>0));
  assert.equal(count,1);
 }catch(e){row.status='FAIL';row.error=e.message.slice(0,320)}
 const data=collect();if(data.errors.length||data.network.some(n=>Number(n[1])>=400))row.status='FAIL';
 log('search',{...row,...data,requests:count});
 console.log(profile,row.status,row.check,row.error,count);
 await ctx.close();
}
(async()=>{for(const p of Object.keys(profiles)){const b=await engines[profiles[p][0]].launch();try{await run(b,p)}finally{await b.close()}}})().catch(e=>{console.error(e.message);process.exitCode=1});
