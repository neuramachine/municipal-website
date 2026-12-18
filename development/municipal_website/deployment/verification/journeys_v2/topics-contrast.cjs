'use strict';
const assert=require('node:assert/strict');
const engines=require('playwright');
const {profiles,setup,home,log,out}=require(process.env.K+'/common.cjs');

// Measure a new quiet interval after each action. A page-level lifecycle
// event can refer to an earlier state, or stay pending across iframe changes.
// Track all frames and origins, including offline requests aborted by setup.
// collect(), the network observer and finish.cjs still enforce request errors.
function trackRequests(page){
  const open=new Set();
  let started=0,ended=0,last=performance.now();
  page.on('request',req=>{started++;open.add(req);last=performance.now()});
  const end=req=>{ended++;assert(open.delete(req),'Unmatched request');last=performance.now()};
  page.on('requestfinished',end);
  page.on('requestfailed',end);
  return async()=>{
    const start=performance.now(),deadline=start+5500;
    await page.waitForLoadState('load',{timeout:5500});
    while(performance.now()<deadline){
      const now=performance.now(),idle=now-Math.max(start,last);
      if(started>0&&!open.size&&started===ended&&idle>=500&&now<=deadline)
        return {started,ended,idle,elapsed:now-start};
      await new Promise(resolve=>setTimeout(resolve,20));
    }
    throw Error('Navigation did not settle within 5500 ms');
  };
}

// Measure these primary actions on every build, even when axe can resolve
// their contrast automatically. Preserve every separate axe follow-up.
async function tabs(profile){
  const browser=await engines[profiles[profile][0]].launch();
  try{
    const {page,go,ctx,collect}=await setup(browser,profile);
    const idle=trackRequests(page);
    const row={id:'G5.tabs',status:'PASS',targets:[],quiet:[]};
    try{
      await go(home);
      await page.locator('.rh-row').first().waitFor();
      await page.evaluate(()=>document.fonts.ready.then(()=>true));
      const audit=require('fs').readFileSync(out+'/accessible.jsonl','utf8').trim()
        .split('\n').map(JSON.parse).find(r=>r.profile===profile);
      const followed=audit.home.rows.filter(t=>t.id==='color-contrast').map(t=>t.target[0]);
      for(const tab of ['area','topics','finance','insights','officials','projects']){
        // The directory is now reached through Topics. Exercise the real link.
        if(tab==='projects'){
          // Finish the home-page check before starting same-document navigation.
          row.quiet.push(await idle());
          await page.locator('#reader-home .rh-tabs button[data-tab="topics"]').click();
        }
        const sel=tab==='projects'?'#reader-home #rh-content button.rh-directory-link':
          '#reader-home .rh-tabs button[data-tab="'+tab+'"]';
        const button=page.locator(sel);
        await button.waitFor({state:'visible'});
        const result=await button.evaluate((n,prior)=>({
          color:getComputedStyle(n).color,text:n.innerText.trim(),
          duplicate:prior.some(s=>n.matches(s)),scale:Number(getComputedStyle(document.documentElement).zoom)
        }),followed);
        assert(result.text&&result.scale===1);
        const file=profile+'-tab-'+tab;
        await button.screenshot({path:out+'/'+file+'.png',timeout:2100});
        await button.screenshot({path:out+'/'+file+'-bg.png',timeout:2100,
          style:sel+' { -webkit-text-fill-color: transparent !important; text-shadow:none !important }'});
        if(tab==='projects'){
          await button.click();
          await page.locator('#rh-content .rh-project .rh-project-title').first().waitFor();
        }
        row.targets.push({tab,sel,file,...result});
      }
      row.quiet.push(await idle());
    }catch(e){
      row.status='FAIL';
      row.error=e.message.split('\n')[0].slice(0,120);
      process.exitCode=1;
    }finally{
      log('tabs',{...row,...collect()});
      console.log(profile,'navigation contrast',row.status,row.targets.length);
      await ctx.close();
    }
  }finally{await browser.close()}
}
(async()=>{for(const profile of Object.keys(profiles))await tabs(profile)})().catch(e=>{
  console.error(e.name);process.exitCode=1;
});
