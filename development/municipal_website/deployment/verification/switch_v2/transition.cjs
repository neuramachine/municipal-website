// Keep one signed-in resident tab open throughout the three controller calls.
// Host-specific integrity and sessions are also checked by the HTTP probes.
const fs=require('node:fs'),crypto=require('node:crypto');
const [dir,port,output]=process.argv.slice(2);
const {chromium}=require('playwright');
const base='http://127.0.0.1:'+Number(port);
if(!fs.existsSync(dir+'/clock')||Number(port)<31000||Number(port)>64000)throw Error('Not a private workspace');
const sleep=ms=>new Promise(ok=>setTimeout(ok,ms));
async function signal(file){
  const deadline=Date.now()+960000;
  while(!fs.existsSync(dir+'/'+file)){
    if(Date.now()>deadline)throw Error('Transition signal timeout');
    await sleep(50);
  }
}
async function run(){
  const browser=await chromium.launch();
  try{
    const ctx=await browser.newContext({locale:'he-IL'});
    const page=await ctx.newPage();
    page.setDefaultTimeout(6000);
    await ctx.route(u=>u.origin!==base,r=>r.abort());
    const email='switch-browser@example.invalid';
    const registration=await ctx.request.post(base+'/_account/register',{
      headers:{Origin:base},data:{email,password:crypto.randomBytes(24).toString('hex')}});
    if(!registration.ok())throw Error('Isolated account unavailable');
    const frame=page.frameLocator('main>iframe');
    let errors=[],network=[];
    page.on('pageerror',e=>errors.push(e.name));
    page.on('requestfailed',r=>{if(new URL(r.url()).origin===base)network.push([new URL(r.url()).pathname,r.failure()?.errorText])});
    page.on('response',r=>{if(r.url().startsWith(base+'/')&&r.status()>=400)network.push([new URL(r.url()).pathname,r.status()])});
    const journal=(transition,stage,observation)=>{
      fs.appendFileSync(output+'/browser-live.jsonl',JSON.stringify({transition,stage,observation,errors,network})+'\n');
    };
    const matches=(observed,expected)=>expected.some(
      target=>target.pin===observed.pin && target.edition===observed.edition);
    const visit=async(expected,stage)=>{
      const start=Date.now(),v={stage};
      try{
        const r=await page.goto(base+'/progress-timeline/?view=records',{waitUntil:'domcontentloaded',timeout:7000});
        v.pin=r.headers()["x-reader-release"];v.http=r.status();v.edition=r.headers()['x-municipal-edition'];
        if(r.ok()){
          const account=frame.locator('#site-account.signed-in');
          await account.click();
          await frame.locator('#logout').waitFor();
          v.sameUser=(await frame.locator('#account-info').innerText())===email;
          v.ok=v.sameUser&&matches(v,expected);
        }else v.ok=false;
      }catch(e){
        v.ok=false;v.error=e.message.split('\n')[0].slice(0,145);
      }
      v.ms=Date.now()-start;
      return v;
    };
    for(const key of ['promote','rollback','failed-start']){
      await signal(key+'.plan');
      const plan=JSON.parse(fs.readFileSync(dir+'/'+key+'.plan'));
      const prior=await visit([plan.before],'before');
      journal(key,'prior',prior);
      fs.writeFileSync(dir+'/'+key+'.ready','');
      await signal(key+'.start');
      await sleep(300);
      const during=await visit([plan.before,plan.after],'during');
      journal(key,'during',during);
      if(!during.ok)await page.screenshot({path:output+'/G3.'+key+'.png',timeout:2500}).catch(()=>{});
      // Keep sampling the visible signed-in account and the serving route
      // until the controller finishes, including the entire warm-up interval.
      const samples=[];
      do{
        const v={at:Date.now()};
        try{
          const r=await ctx.request.get(base+'/_account/session',{timeout:3000});
          v.pin=r.headers()['x-reader-release'];
          v.edition=r.headers()['x-municipal-edition'];
          const session=await r.json();
          v.ok=r.status()===200&&session.email===email&&session.search.remaining===20&&
            matches(v,[plan.before,plan.after])&&
            await frame.locator('#logout').isVisible()&&await frame.locator('#account-info').innerText()===email;
          await r.dispose();
        }catch(e){v.ok=false;v.reason=e.name}
        v.ms=Date.now()-v.at;samples.push(v);journal(key,'sample',v);
        await sleep(300);
      }while(!fs.existsSync(dir+'/'+key+'.end')&&Date.now()-samples[0].at<900000);
      await signal(key+'.end');
      const after=await visit([plan.after],'recovery');
      journal(key,'after',after);
      const row={prior,during,after,errors,network,samples};
      fs.writeFileSync(dir+'/'+key+'.tmp',JSON.stringify(row));
      fs.renameSync(dir+'/'+key+'.tmp',dir+'/'+key+'.result');
      errors=[];network=[];
    }
  }finally{await browser.close()}
}
run().catch(e=>{console.error(e.name);process.exitCode=1});
