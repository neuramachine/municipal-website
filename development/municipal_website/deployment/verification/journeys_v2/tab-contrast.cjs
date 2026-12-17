'use strict';
const assert=require('node:assert/strict');
const engines=require('playwright');
const {profiles,setup,home,log,out}=require(process.env.K+'/common.cjs');

// Measure these primary actions on every build, even when axe can resolve
// their contrast automatically. Preserve every separate axe follow-up.
async function tabs(profile){
  const browser=await engines[profiles[profile][0]].launch();
  try{
    const {page,go,ctx,collect}=await setup(browser,profile);
    const row={id:'G5.tabs',status:'PASS',targets:[]};
    try{
      await go(home);
      await page.locator('.rh-row').first().waitFor();
      await page.evaluate(()=>document.fonts.ready.then(()=>true));
      const audit=require('fs').readFileSync(out+'/accessible.jsonl','utf8').trim()
        .split('\n').map(JSON.parse).find(r=>r.profile===profile);
      const followed=audit.home.rows.filter(t=>t.id==='color-contrast').map(t=>t.target[0]);
      for(const tab of ['area','topics','projects']){
        const sel='#reader-home .rh-tabs button[data-tab="'+tab+'"]';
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
        row.targets.push({tab,sel,file,...result});
      }
      await page.waitForLoadState('networkidle');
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
