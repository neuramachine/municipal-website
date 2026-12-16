'use strict';
const engines=require('playwright');
const {check}=require('../check-nearby-layers.cjs');
const {profiles,log,home,base,pause,out}=require('./common.cjs');
const sdk='/govmap/api/govmap.api.js';
async function run(profile){
  const [name,,,mobile]=profiles[profile];
  const expected='One interrupted SDK request, then real drawings, containment, radius, details, zoom and clear after reopening';
  const start=Date.now(),attempts=[];
  let interrupted=false;
  const row={id:'U1.nearby',profile,expected,attempts,status:'BLOCKED'};
  try{
    await check(engines[name],mobile,async page=>{
      const current={attempt:attempts.length+1,errors:[],requests:[],start:Date.now()-start};
      attempts.push(current);
      row.version=page.context().browser().version();
      const key=r=>{
        const u=new URL(r.url());
        return u.origin===base||u.hostname.endsWith('.gov.il')?u.hostname+u.pathname:null;
      };
      const track=(r,code)=>{
        const url=key(r);
        if(url)current.requests.push({url,code,at:Date.now()-start});
      };
      page.on('requestfailed',r=>track(r,r.failure()?.errorText));
      page.on('response',r=>track(r,r.status()));
      page.on('pageerror',e=>current.errors.push(e.name));
      if(attempts.length!==1)return;
      await page.route(u=>u.hostname==='www.govmap.gov.il'&&u.pathname===sdk,r=>{
        interrupted=true;return r.abort('failed');
      },{times:1});
      await page.goto(home,{waitUntil:'domcontentloaded'});
      await page.locator('[data-tab=area]').click();
      for(let i=0;i<45&&!interrupted;i++)await pause(200);
      await pause(1800);
      current.visible=(await page.locator('.rh-caption').innerText({timeout:1800}).catch(()=>'' )).slice(0,240);
      await page.screenshot({path:out+'/'+profile+'-interruption.png',timeout:2500}).catch(()=>{});
      current.reopen=Date.now()-start;
    });
    row.workflow=true;
  }catch(e){
    row.workflow=false;
    row.reason=e.name+' '+e.message.split('\n')[0].replace(/https?:\S+/g,'[origin]').slice(0,145);
  }
  const requests=attempts.flatMap(a=>a.requests);
  row.injected=interrupted;
  row.replaced=requests.some(r=>r.url.endsWith(sdk)&&r.code===200&&r.at>=attempts[0].reopen);
  row.unresolved=requests.filter((r,i)=>!(r.code<400)&&
    !requests.slice(i+1).some(v=>v.url===r.url&&v.code>=200&&v.code<300)).map(r=>r.url);
  row.ms=Date.now()-start;
  row.status=!row.workflow?'FAIL':interrupted&&row.replaced&&!row.unresolved.length&&
    !attempts.some(a=>a.errors.length)?'PASS':'BLOCKED';
  log('nearby',row);console.log(profile,row.status,row.workflow,row.injected,row.replaced,row.unresolved.length);
}
(async()=>{for(const p of Object.keys(profiles))await run(p)})().catch(e=>{console.error(e.name);process.exitCode=1});
