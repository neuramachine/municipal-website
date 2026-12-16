// Opt-in real OAuth. Browser interaction at the provider belongs to a QA
// operator. Never collect credentials, callback parameters, screenshots or traces.
const {chromium}=require('playwright'),fs=require('node:fs');
const [config,events,edition,pin,mode]=process.argv.slice(2);
const stage=JSON.parse(fs.readFileSync(config));
const enabled=mode==='enabled', callback='/_account/google/callback';
const check=(v,msg)=>{if(!v)throw Object.assign(Error(msg),{safe:true})};
function validate(){
  check(stage.authorized_isolated_staging===true&&stage.manifest_sha256===pin,'Staging authorization or pin missing');
  check(Array.isArray(stage.origins)&&new Set(stage.origins).size===2&&stage.origins.length===2,
    'Two distinct hosts required');
  for(const host of stage.origins){
    const u=new URL(host);
    check(host===u.origin&&u.protocol==='https:'&&/(^|[.-])(qa|stage|staging|test)([.-]|$)/i.test(u.hostname),
      'Only explicitly named HTTPS QA environments are supported');
  }
  if(enabled)check(typeof stage.test_email==='string'&&stage.test_email.includes('@'),'Dedicated account required');
}
async function checkHost(browser,origin,i,action){
  const ctx=await browser.newContext({locale:'he-IL'}), p=await ctx.newPage();
  p.setDefaultTimeout(14000);
  const start=Date.now(),row={id:'G2.'+action+'.'+i,profile:'desktop',engine:'chromium',version:browser.version(),
    attempt:1,expected:enabled?'Real Google '+action+', restore selected decision, verify session and safe exit':
    'Disabled sign-in absent from staging entry points',status:'INCOMPLETE',
    observed:{host:origin,exceptions:0,failedRequests:0,httpErrors:[],callbacks:0,searches:0}};
  const o=row.observed,denial=action==='deny';
  const same=r=>new URL(r.url()).origin===origin;
  let step='entry';
  p.on('pageerror',()=>{if(new URL(p.url()).origin===origin)o.exceptions++});
  p.on('requestfailed',r=>{if(same(r))o.failedRequests++});
  p.on('response',r=>{
    if(!same(r))return;
    const u=new URL(r.url());
    if(r.status()>=400)o.httpErrors.push(r.status());
    if(u.pathname==='/context-api/ask')o.searches++;
    if(u.pathname===callback){
      o.callbacks++;o.callbackHttp=r.status();
      o.exchange=u.searchParams.has('code')?'code':u.searchParams.get('error')==='access_denied'?'denied':'unknown';
    }
  });
  const session=async()=>{
    const r=await ctx.request.get(origin+'/_account/session',{maxRedirects:0});
    check(r.ok()&&r.headers()['x-municipal-edition']===edition,'Session edition mismatch');
    return r.json();
  };
  const frame=p.frameLocator('main > iframe'),button=frame.locator('#site-account');
  try{
    const resp=await p.goto(origin+'/progress-timeline/',{waitUntil:'domcontentloaded'});
    check(resp.ok()&&resp.headers()['x-municipal-edition']===edition,'Unexpected edition');
    const link=p.locator('.rh-highlight a[href*="record="]').first();
    await link.waitFor();
    const route=await link.evaluate(a=>a.href);
    const id=new URL(route).searchParams.get('record');
    check(new URL(route).origin===origin&&id,'No same-host decision');
    if(enabled||denial)await link.click();
    else await p.goto(origin+'/_account/');
    const before=await session();
    check(!before.email&&before.google===enabled,'Unexpected initial session or provider configuration');
    if(!await frame.locator('#account-dialog[open]').isVisible()&&(enabled||denial))await button.click();
    await frame.locator('#email').waitFor();
    const google=frame.locator('#google');
    if(!enabled){
      check(!await google.isVisible(),'Unexpected Google entry');
      await frame.locator('#mode').click();
      check(!await google.isVisible(),'Unexpected registration entry');
    }else{
      step='provider redirect';
      const target=p.waitForURL(u=>u.origin==='https://accounts.google.com',{waitUntil:'commit'}).catch(()=>null);
      const redirect=p.waitForRequest(r=>new URL(r.url()).origin==='https://accounts.google.com'&&r.isNavigationRequest()).catch(()=>null);
      await google.click();
      const req=await redirect;
      check(req&&new URL(req.url()).searchParams.get('redirect_uri')===origin+callback,'Wrong OAuth callback');
      await target;
      o.redirect_ms=Date.now()-start;
      step='provider interaction';
      console.log(row.id,'Use only the designated QA account. Choose',action,'in the provider window.');
      await p.waitForURL(u=>u.origin===origin&&u.searchParams.get('record')===id,{timeout:180000});
      step='return';
      o.return_ms=Date.now()-start;
      check(o.callbacks===1&&o.callbackHttp===303&&o.exchange===(denial?'denied':'code'),'Unexpected provider result');
      const verifyRoute=async()=>{
        await frame.locator('.pt-selected-decision').waitFor();
        check(await frame.locator('#narrative-timeline-detail').getAttribute('data-episode-id')===id,'Lost selected item');
      };
      await verifyRoute();
      if(denial){
        await frame.locator('#account-error:visible').waitFor();
        check(!(await session()).email&&await google.isEnabled(),'Denial did not return a retryable guest');
        await frame.locator('#account-close').click();
        await verifyRoute();
      }else{
        await button.and(frame.locator('.signed-in')).waitFor();
        check((await session()).email===stage.test_email,'Unexpected Google identity');
        await p.reload({waitUntil:'domcontentloaded'});
        await verifyRoute();
        await button.click();
        await frame.locator('#logout').waitFor();
        check(await frame.locator('#account-info').innerText()===stage.test_email,'Session did not persist');
        await frame.locator('#logout').click();
        await frame.locator('#site-account:not(.signed-in)').waitFor();
        await p.reload({waitUntil:'domcontentloaded'});
        check(!(await session()).email,'Logout did not persist');
      }
    }
    check(!o.exceptions&&!o.httpErrors.length&&!o.failedRequests&&!o.searches,'Unexpected error or automatic submission');
    row.status='PASS';
  }catch(e){
    row.status=step==='provider interaction'&&!o.callbacks?'BLOCKED':'FAIL';
    row.reason=e.safe?e.message:'Could not verify '+step;
  }finally{
    row.elapsed_ms=Date.now()-start;
    fs.appendFileSync(events,JSON.stringify(row)+'\n');
    await ctx.close();
  }
}
(async()=>{
  validate();
  const browser=await chromium.launch({headless:!enabled});
  try{
    for(const [index,host] of stage.origins.entries())
      for(const action of ['deny','allow'])await checkHost(browser,host,index,action);
  }finally{await browser.close()}
})().catch(()=>{console.error('Google staging configuration or browser unavailable');process.exitCode=1});
