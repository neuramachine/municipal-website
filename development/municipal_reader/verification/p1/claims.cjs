// Exercise the existing weekly inputs, preserving every first response.
const {chromium}=require('playwright');
const {base,home,load,log,setup,pause,out,sha}=require('./common.cjs');
const queries=require('../../../municipal_website/verification/weekly/questions.json');
async function run(browser){
  const catalog=load('publishers');
  for(const p of load('official-web').pages)catalog[p.doc]={sha256:p.sha};
  const starts=[];
  for(const [id,q] of Object.entries(queries)){
    if(starts.length>=6)await pause(Math.max(0,63000+starts.at(-6)-Date.now()));
    const {ctx,page,frame,go,collect}=await setup(browser,'desktop');
    const row={id,q,expected:'Reviewed answer or abstention with its complete source set',status:'BLOCKED'};
    try{
      await go(home);
      const query=page.locator('#rh-query');
      await page.locator('.rh-row').first().waitFor();
      await query.fill(q);
      const pending=page.waitForResponse(r=>r.request().method()==='POST'&&r.url()===base+'/context-api/ask',{timeout:30000}).catch(()=>null);
      const start=Date.now();starts.push(start);
      await query.press('Enter');await pause(450);
      const more=page.locator('.rh-more:visible').first();
      if(await more.isVisible()&&!await frame.locator('#ask-question').isVisible())await more.click();
      const r=await pending;
      row.http=r?.status();
      if(!r?.ok()||r.request().postDataJSON().query!==q)throw Error('Missing or different search');
      const data=await r.json(),drop=frame.locator('#municipal-search-dropdown');
      row.state=data.status;
      await frame.locator('#municipal-search-dropdown[data-search-state="'+data.status+'"]').waitFor();
      row.ms=Date.now()-start;
      const moreText=drop.locator('.searchExcerpts:not([open]) > summary');
      if(await moreText.isVisible())await moreText.click();
      row.answers=await drop.locator('.municipalSearchAnswer p:visible').allInnerTexts();
      row.statements=data.statements||[];row.sources=[];
      for(const c of await drop.locator('.searchCitation').all()){
        await c.locator('summary').click();
        const u=new URL(await c.locator('a').first().evaluate(a=>a.href));
        if(u.origin!==base)throw Error('Unexpected source origin');
        const doc=u.pathname.split('/').pop(),p=Number(u.hash.split('=')[1]);
        const res=await ctx.request.get(u.href,{maxRedirects:0}),hash=sha(await res.body());
        row.sources.push({doc,page:p,hash,ok:res.status()===200&&catalog[doc]?.sha256===hash&&
          row.statements.some(s=>{const v=data.results[s.reference-1];return v?.ident===doc&&v.page===p})});
        await res.dispose();
      }
      row.nav=await drop.locator('.nSearchResult[data-kind=decision]').evaluateAll(ns=>ns.map(a=>[a.innerText,a.pathname+a.search+a.hash]));
      row.status=row.sources.every(s=>s.ok)?'REVIEW':'FAIL';
    }catch(e){row.status='FAIL';row.reason=e.message.split('\n')[0]}
    await page.screenshot({path:out+'/'+id+'.png',timeout:2500}).catch(()=>{});
    log('claims',{...row,...collect()});console.log(id,row.state,row.ms,row.status,row.reason||'');
    await ctx.close();
  }
}
chromium.launch().then(async b=>{try{await run(b)}finally{await b.close()}}).catch(e=>{console.error(e.name);process.exitCode=1});
