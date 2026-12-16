// Each phase runs in a fresh process. Browser storage is disposable and never exported to results.
const fs = require('node:fs'), path = require('node:path'), crypto = require('node:crypto');
const {execFileSync} = require('node:child_process'), pw = require('playwright');
const refs = require('./controls.json');
const cfg = JSON.parse(fs.readFileSync(process.argv[2])), phase = process.argv[3];
const {root, output, profiles, assets, snapshot, port} = cfg;
const check = (ok,reason)=>{if(!ok)throw new Error(reason)};
check(Number.isInteger(port)&&port>=31000&&port<64000&&fs.existsSync(root+'/private-test'),'Private service required');
const base='http://127.0.0.1:'+port, home=base+'/progress-timeline/', dashboard=home+'?view=records';
const clock=path.resolve(root,'../../clock'), state=root+'/storage.json';
const sleep=ms=>new Promise(resolve=>setTimeout(resolve,ms));
const hash=data=>crypto.createHash('sha256').update(data).digest('hex');
const norm=s=>s.normalize('NFC').replace(/[\s\u200e\u200f\u202a-\u202e\u2066-\u2069]+/gu,'');
const browsers=new Map();
const terminal = e=>String(e.message).split('\n').slice(0,5).join(' ').replace(/\?.*?(?=\s|$)/g,'').slice(0,330);
function advance(seconds=61) {
  fs.writeFileSync(clock+'.tmp',String(Number(fs.readFileSync(clock))+seconds));
  fs.renameSync(clock+'.tmp',clock);
}
function prepare(command){
  execFileSync(cfg.python,['-I','-B',path.join(__dirname,'fixture.py'),root,'prepare'],
    {input:JSON.stringify(command),stdio:['pipe','ignore','pipe']});
}
function record(row) {
  fs.appendFileSync(output+'/events.jsonl',JSON.stringify(row)+'\n');
  console.log(row.id,row.status,row.reason||'',row.elapsed_ms||'');
}
async function visitor(profile='desktop',saved){
  const [engine,width,height,touch]=profiles[profile];
  if(!browsers.has(engine)) browsers.set(engine,await pw[engine].launch());
  const browser=browsers.get(engine);
  const c=await browser.newContext({storageState:saved,locale:'he-IL',timezoneId:'Asia/Jerusalem',
    viewport:{width,height},hasTouch:touch,isMobile:touch,serviceWorkers:'block'});
  c.setDefaultTimeout(8500);
  const p=await c.newPage(), f=p.frameLocator('main > iframe');
  const s={c,p,f,profile,engine,version:browser.version(),errors:[],failures:[],http:[],posts:[],offsite:0};
  // Block all non-local provider traffic. Log paths only, never cookies or query strings.
  await c.route(u=>u.origin!==base,route=>{s.offsite++;return route.abort()});
  p.on('pageerror',e=>s.errors.push(terminal(e)));
  c.on('requestfailed',r=>{
    const u=new URL(r.url());
    if(u.origin===base)s.failures.push([u.pathname,r.failure()?.errorText]);
  });
  c.on('response',r=>{
    const u=new URL(r.url());
    if(u.origin===base&&r.status()>=400)s.http.push([u.pathname,r.status()]);
  });
  c.on('request',r=>{if(r.url()===base+'/context-api/ask')s.posts.push({at:Date.now(),query:r.postDataJSON().query})});
  return s;
}
async function test(id,expected,s,fn) {
  const started=Date.now(), observed={}, row={id,expected,observed,profile:s.profile,engine:s.engine,
    version:s.version,attempt:1,status:'PASS'};
  try{
    await fn(observed);
    check(!s.errors.length,'Unhandled page exception');
    check(!s.http.some(([url,code])=>url!=='/context-api/ask'||![401,403,429].includes(code)),
      'Unexpected HTTP error');
    check(!s.failures.some(([url])=>url==='/context-api/ask'||url.startsWith('/_account/')),
      'Account or search transfer failed');
  }catch(e){
    row.status=e.incomplete?'INCOMPLETE':'FAIL';
    row.reason=terminal(e);
    try{
      await s.p.screenshot({path:output+'/'+id+'.png',timeout:3000});
      row.screenshot=id+'.png';
    }catch{}
  }finally{
    Object.assign(row,{elapsed_ms:Date.now()-started,errors:s.errors.splice(0),network:s.failures.splice(0),
      http:s.http.splice(0),external_intercepted:s.offsite});
    s.offsite=0;
    record(row);
  }
}
async function open(s,url=home) {
  const r=await s.p.goto(url,{waitUntil:'domcontentloaded'});
  check(r?.ok()&&r.headers()['x-municipal-edition']===snapshot,'Wrong page status or edition');
  if(url===home) await s.p.locator('.rh-highlight a').first().waitFor();
  else await s.f.locator('#site-account').waitFor();
}
async function account(s) {
  const r=await s.c.request.get(base+'/_account/session',{maxRedirects:0});
  check(r.status()===200&&r.headers()['x-municipal-edition']===snapshot,'Session unavailable');
  const {email,tier,requested,search,google}=await r.json();
  return {email,tier,requested,...search,google};
}
async function navigation(){
  const published=JSON.parse(fs.readFileSync(root+'/releases/candidate/site/resident/presentation.json'));
  const titles=published.hebrew_presentation.records;
  for(const profile of Object.keys(profiles)){
    for(const [mode,cut] of [['rapid',null],['presentation',Object.keys(assets)[0]],['timeline',Object.keys(assets)[1]]]){
      const s=await visitor(profile);
      await test('U2.'+mode+'.'+profile,'Exact assets and record through fast entry, history and reload, including recovery from the first truncated transfer',s,async o=>{
        const start=Date.now(), jobs=[],requests=new Map();
        let step='cold';
        o.transfers=[];o.steps=[];
        s.p.on('request',r=>{
          const url=new URL(r.url()).pathname;
          if(!assets[url])return;
          const row={url,step,start:Date.now()-start};
          requests.set(r,row);o.transfers.push(row);
        });
        s.p.on('requestfailed',r=>{if(requests.has(r))requests.get(r).error=r.failure()?.errorText});
        s.p.on('response',r=>{
          const x=requests.get(r.request());if(!x)return;
          x.http=r.status();x.edition=r.headers()['x-municipal-edition'];
          jobs.push((async()=>{
            try{const data=await r.body();x.bytes=data.length;x.digest=hash(data);x.match=x.digest===assets[x.url]}
            catch(e){x.bodyError=terminal(e)}
            x.end=Date.now()-start;
          })());
        });
        const mark=step=>o.steps.push({step,ms:Date.now()-start});
        const selected=async id=>{
          const card=s.f.locator('.pt-selected-decision');
          await card.waitFor();
          const actual=await s.f.locator('#narrative-timeline-detail').getAttribute('data-episode-id');
          const title=await card.locator('.r-title').first().innerText();
          o.steps.push({step,id,actual,title,ms:Date.now()-start});
          check(actual===id && new URL(s.p.url()).searchParams.get('record')===id &&
            norm(title).includes(norm(titles[id].subject)),'Wrong decision identity or visible title');
        };
        if(cut)fs.writeFileSync(root+'/cut',cut);
        try{
          const entry=await s.p.goto(home,{waitUntil:'domcontentloaded'});
          check(entry.ok()&&entry.headers()['x-municipal-edition']===snapshot,'Wrong home edition');
          const link=s.p.locator('.rh-highlight a').first();
          const reload=s.p.locator('#rh-feedback button');
          await link.or(reload).first().waitFor();
          if(await reload.isVisible()){
            o.firstNotice=await s.p.locator('#rh-feedback').innerText();
            check(cut&&fs.existsSync(root+'/cut-used')&&o.firstNotice.trim().length>0,
              'Unexpected feed error or no actionable recovery');
            o.recovery={attempt:2,control:await reload.innerText(),ms:Date.now()-start};
            await s.p.screenshot({path:output+'/U2.'+mode+'.'+profile+'.notice.png'});
            await reload.click();
          }
          await link.waitFor();mark('feed');
          const target=s.p.locator('.rh-highlight a[href*="record="]').first();
          const href=await target.evaluate(a=>a.href);
          const id=new URL(href).searchParams.get('record');
          step='rapid';await target.click();await selected(id);
          step='back';await s.p.goBack();await target.waitFor();mark(step);
          step='forward';await s.p.goForward();await selected(id);
          step='direct';
          const record=titles[refs.record]?refs.record:id;
          const url=new URL(href);
          for(const [k,v] of Object.entries({record,scope:'record:'+record,event:'record-'+record}))url.searchParams.set(k,v);
          await open(s,url.href);await selected(record);
          step='warm';await s.p.reload({waitUntil:'domcontentloaded'});await selected(record);
        }catch(e){
          // Preserve the failure. Never retry after a failed resident action.
          o.firstError=terminal(e);
          o.lastStep=step;
          throw e;
        }finally{
          o.injected=!!cut&&fs.existsSync(root+'/cut-used');
          for(const name of ['cut-used','cut'])if(fs.existsSync(root+'/'+name))fs.unlinkSync(root+'/'+name);
          await Promise.all(jobs);
        }
        check(!cut||o.injected,'Fault did not reach the intended resource');
        for(const url of Object.keys(assets)){
          const list=o.transfers.filter(x=>x.url===url);
          // WebKit may return an empty buffer for the deliberately severed
          // socket. Reject all other byte mismatches, including a short 200.
          const interrupted=x=>x===list[0]&&url===cut&&o.injected&&x.error&&
            (x.bytes===0||x.bytes===undefined);
          check(list.length>0&&list.every(x=>(x.match!==false||interrupted(x))&&
            (!x.http||x.http===200&&x.edition===snapshot)),'Missing or wrong asset');
          const usable=x=>x.match&&x.http===200&&x.edition===snapshot;
          for(const group of [['cold','rapid','back','forward'],['direct'],['warm']]){
            const items=list.filter(x=>group.includes(x.step));
            if(!items.some(usable))throw Object.assign(Error('No proven matching bytes for '+url+' in '+group[0]),{incomplete:true});
          }
          if(cut===url)check(interrupted(list[0])&&list.slice(1).some(usable),
            'Unconfirmed interruption or no successful replacement');
          for(const item of list.filter(x=>!usable(x))){
            check(list.some(x=>usable(x)&&x.end>=item.start),
              'Unresolved asset cancellation');
          }
        }
      });
      await s.c.close();
    }
  }
}

async function draft(s,ref) {
  await open(s);
  // Give the frame its own guest ticket before submission and verify the
  // balance via an independent session read with this browser's cookies.
  await s.f.locator('#account-search-counter:not(:empty)').waitFor({state:'attached'});
  await s.p.locator('#rh-query').fill(ref.query);
  return account(s);
}
async function submit(s,ref,o,retry=false){
  const now=Date.now(), count=s.posts.length;
  const a={attempt:retry?2:1,query:ref.query,start:now};
  (o.attempts??=[]).push(a);
  const drop=s.f.locator('#municipal-search-dropdown');
  const response=s.p.waitForResponse(r=>r.url()===base+'/context-api/ask'&&r.request().method()==='POST',
    {timeout:20000}).catch(()=>null);
  if(retry)await drop.locator('.searchAskButton').click();
  else{
    await s.p.locator('#rh-query').press('Enter');
    await sleep(450);
    const more=s.p.locator('.rh-more:visible').first();
    if(await more.isVisible()&&!await s.f.locator('#ask-question').isVisible())await more.click();
  }
  const r=await response;
  check(r,'No response to submitted query');
  a.http=r.status();a.ms=Date.now()-now;
  a.contentLength=r.headers()['content-length'];
  const req=r.request().postDataJSON();
  check(req.query===ref.query&&req.municipality===refs.city,'Submitted identity changed');
  check(r.headers()['x-municipal-edition']===snapshot,'Mixed response edition');
  const data=r.headers()['content-type']?.includes('application/json')?await r.json():{};
  a.state=data.access?'access':data.status||(a.http===429?'rate_limited':'error');
  a.denial=data.access;
  await s.f.locator('#municipal-search-dropdown[data-search-state="'+a.state+'"]').waitFor({state:'attached'});
  a.display_ms=Date.now()-now;
  a.current=await s.f.locator('#ask-question').inputValue();
  a.after=await account(s);
  check(s.posts.length===count+1&&a.current===ref.query,'Duplicate submission or changed query');
  if(a.state==='answered'){
    await drop.locator('.municipalSearchAnswer p').first().waitFor();
    a.visible=await drop.locator('.municipalSearchAnswer p:visible').allInnerTexts();
    const sources=data.statements.map(t=>data.results[t.reference-1]);
    a.evidence=sources.map(row=>[row.ident,row.page]);
    check(a.http===200&&JSON.stringify(a.visible.map(norm))===JSON.stringify(ref.answers.map(norm))&&
      JSON.stringify(data.statements.map(t=>norm(t.text)))===JSON.stringify(ref.answers.map(norm)),
      'Visible or returned answer differs from reviewed reference');
    check(sources.some(row=>row.ident===ref.doc&&row.page===ref.page),'Missing reviewed citation');
    const link=drop.locator('.searchCitation a').first();
    const u=new URL(await link.evaluate(a=>a.href));
    check(u.origin===base&&u.pathname.endsWith('/'+ref.doc)&&u.hash==='#page='+ref.page,'Wrong displayed citation');
    const source=await s.c.request.get(u.href,{maxRedirects:0});
    a.digest=hash(await source.body());
    check(source.ok()&&a.digest===ref.digest,'Changed cited bytes require review');
    await source.dispose();
  }else if(a.state==='access'){
    await s.f.locator('#account-dialog[open]').waitFor();
    await s.f.locator(data.access==='sign_in'?'#guest:visible':'#account-offer:visible').waitFor();
    a.notice=(await s.f.locator('#account-dialog').innerText()).slice(0,190);
    check(a.notice.length>0,'No visible allowance notice');
  }else{
    await drop.locator('.searchAskButton').waitFor();
    a.notice=(await drop.innerText()).slice(0,250);
    const counter=drop.locator('#account-search-counter');
    a.counter=await counter.isVisible()?await counter.innerText():null;
    check(['busy','rate_limited','timed_out'].includes(a.state)&&a.notice.length>15,'Missing actionable retry');
  }
  return a;
}

async function completed(s,ref,o,initial){
  let a=await submit(s,ref,o);
  if(['busy','timed_out'].includes(a.state)){
    check(a.after.remaining===initial.remaining,'Unsuccessful first request consumed allowance');
    await sleep(1500);
    a=await submit(s,ref,o,true);
  }
  check(a.state==='answered'&&a.after.remaining===initial.remaining-1&&initial.email===a.after.email,
    'Expected a correct answer and exactly one debit');
  return a;
}
async function concurrent(){
  const group=[];
  let release;
  const barrier=new Promise(ok=>release=ok), arrived=[];
  for(const [i,id] of ['R17','R25','W05'].entries()){
    const s=await visitor(Object.keys(profiles)[i]),ref=refs.queries[id];
    const initial=await draft(s,ref);
    // Synchronize actual requests, including when the mobile handoff is slower.
    await s.p.route(base+'/context-api/ask',async route=>{
      arrived.push(id);
      if(arrived.length===3)release();
      await barrier;
      s.dispatched=Date.now();
      await route.continue();
    },{times:1});
    group.push({id,s,ref,initial});
  }
  const timeout=setTimeout(release,7000);
  await Promise.all(group.map(({id,s,ref,initial})=>test('U3.'+id,
    'Original verified answer and citation, one debit and at most one busy recovery',s,async o=>{
      o.before=initial;
      check(initial.tier==='guest'&&initial.remaining===refs.limits.guest,'Unexpected starting balance');
      await completed(s,ref,o,initial);
    })));
  clearTimeout(timeout);
  const times=group.map(g=>g.s.dispatched);
  const tickets=await Promise.all(group.map(g=>ticket(g.s)));
  const spread=Math.max(...times)-Math.min(...times);
  const balances=await Promise.all(group.map(g=>account(g.s)));
  const distinct=new Set(tickets).size===3;
  record({id:'U3.synchronized',profile:'mixed',attempt:1,expected:'Three distinct simultaneous users within 250 ms, each charged once',
    status:spread<=250&&distinct&&balances.every(b=>b.remaining===refs.limits.guest-1)?'PASS':'FAIL',
    observed:{spread,distinct,balances,arrived}});
  for(const {s} of group)await s.c.close();
  // Deterministic busy-state control even on a machine fast enough for all three.
  advance();
  const s=await visitor('webkit');
  await test('U3.busy','Injected busy state retains query and balance. One visible retry succeeds.',s,async o=>{
    const ref=refs.queries.R17;
    o.before=await draft(s,ref);
    await s.p.route(base+'/context-api/ask',r=>r.fulfill({status:200,headers:{'X-Municipal-Edition':snapshot},
      json:{status:'busy',results:[]}}),{times:1});
    await completed(s,ref,o,o.before);
    check(o.attempts[0].state==='busy'&&o.attempts.length===2,'Busy control missing');
  });
  await s.c.close();
}

async function ticket(s){
  const key=(await s.c.cookies(base+'/context-api/ask')).find(c=>c.name.endsWith('_meter'));
  check(key?.value,'No usage credential');
  return key.value;
}
async function seed(s,n){prepare({op:'consume',ticket:await ticket(s),count:n})}
const emailFor=name=>'qa-'+name+'@example.invalid';
const secret=root+'/temporary-password';
if(!fs.existsSync(secret))fs.writeFileSync(secret,crypto.randomBytes(24).toString('hex'),{mode:0o600});
const password=fs.readFileSync(secret,'utf8');
async function credentials(s,email,register=true){
  await open(s,dashboard);
  await s.f.locator('#site-account').click();
  await s.f.locator('#email').waitFor();
  if(register)await s.f.locator('#mode').click();
  await s.f.locator('#email').fill(email);
  await s.f.locator('#password').fill(password);
  await s.f.locator('#submit').click();
  await s.f.locator('#site-account.signed-in').waitFor();
  check((await account(s)).email===email,'Wrong account');
}
async function profile(s,o){
  await open(s,dashboard);
  await s.f.locator('#site-account.signed-in').waitFor();
  await s.f.locator('#site-account').click();
  await s.f.locator('#account-meter').waitFor();
  const view=await s.f.locator('#account-meter').evaluate(m=>({limit:m.max,remaining:m.value}));
  const current=await account(s);
  (o.profiles??=[]).push({view,current});
  check(view.limit===current.limit&&view.remaining===current.remaining&&
    (await s.f.locator('#account-info').innerText())===current.email,'Profile and allowance disagree');
  return current;
}
function setTier(email,plan){prepare({op:'plan',email,plan})}
async function boundary(tier,s,o){
  const max=refs.limits[tier], ref=refs.queries.R17;
  if(tier!=='guest'){
    await credentials(s,emailFor(tier));
    if(tier==='paid')setTier(emailFor(tier),tier);
    await profile(s,o);
  }
  o.initial=await draft(s,ref);
  check(o.initial.tier===tier&&o.initial.remaining===max&&o.initial.limit===max,'Wrong allowance at enrollment');
  await seed(s,max-1);
  o.before=await draft(s,ref);
  check(o.before.remaining===1,'Limit minus one failed');
  const last=await submit(s,ref,o);
  check(last.state==='answered'&&last.after.remaining===0,'Final allowance did not reach zero');
  await draft(s,ref);
  const denied=await submit(s,ref,o);
  const [code,status]={guest:[401,'sign_in'],free:[403,'upgrade'],paid:[429,'daily_limit']}[tier];
  check(denied.http===code&&denied.denial===status&&denied.after.remaining===0,'Incorrect exhaustion handling');
  if(tier==='guest')advance(31*86400);
  else{
    // Account days end at Jerusalem midnight. Move to the next boundary within the session.
    const now=Number(fs.readFileSync(clock));
    const midnight=Math.floor((now+7200)/86400)*86400+86400-7200;
    advance(midnight-now+1);
  }
  o.reset=await draft(s,ref);
  check(o.reset.tier===tier&&o.reset.remaining===max,'Allowance was not renewed');
  const renewed=await submit(s,ref,o);
  check(renewed.state==='answered'&&renewed.after.remaining===max-1,'Renewed allowance not usable');
}
async function parallel(s,o){
  const email=emailFor('parallel');
  await credentials(s,email);
  const other=await visitor('mobile');
  try{
    await credentials(other,email,false);
    await seed(s,refs.limits.free-1);
    const ref=refs.queries.R17;
    const pair=[s,other];
    o.start=await Promise.all(pair.map(v=>draft(v,ref)));
    check(o.start.every(v=>v.remaining===1),'Balance is not shared across devices');
    o.sessions=[{},{}];
    const results=await Promise.allSettled(pair.map((v,i)=>submit(v,ref,o.sessions[i])));
    o.mobile={errors:other.errors,http:other.http,network:other.failures};
    check(results.every(r=>r.status==='fulfilled')&&!other.errors.length,'A simultaneous task was not observable');
    const attempts=results.map(r=>r.value);
    o.end=await Promise.all(pair.map(v=>account(v)));
    check(Math.abs(s.posts[0].at-other.posts[0].at)<1000&&attempts.filter(a=>a.state==='answered').length===1&&
      attempts.filter(a=>a.http===403&&a.denial==='upgrade').length===1&&o.end.every(v=>v.remaining===0),
      'One remaining credit must permit one answer only');
  }finally{await other.c.close()}
}
async function throttle(s,o){
  const ref=refs.queries.R17;
  o.before=await draft(s,ref);
  o.warmup=[];
  for(let i=0;i<6;i++){
    const start=Date.now();
    const r=await s.c.request.post(base+'/context-api/ask',{headers:{Origin:base},data:{municipality:refs.city,query:ref.query}});
    const body=await r.json();
    o.warmup.push({status:r.status(),state:body.status,ms:Date.now()-start});
    check(body.status==='answered'&&body.statements[0].text===ref.answers[0],'Setup search did not complete');
  }
  o.atLimit=await account(s);
  check(o.atLimit.remaining===o.before.remaining-6,'Six ordinary searches must cost six');
  const limited=await submit(s,ref,o);
  check(limited.http===429&&limited.state==='rate_limited'&&limited.after.remaining===o.atLimit.remaining,'Minute limit charged or not shown');
  await sleep(350);
  o.beforeRetry=await s.f.locator('#account-search-counter').innerText();
  await s.p.screenshot({path:output+'/G6.throttle.notice.png'});
  advance();
  const recovered=await submit(s,ref,o,true);
  check(recovered.state==='answered'&&recovered.after.remaining===limited.after.remaining-1,'Throttle did not recover');
  // The Reader renders a number after a colon. A correct API balance
  // cannot compensate for a different visible value on the retry screen.
  const shown=o.beforeRetry.match(/([0-9]+)\s*$/u);
  check(shown&&Number(shown[1])===limited.after.remaining,'Displayed retry allowance differs from the session balance');
}
async function requestMembership(s,o){
  const email=emailFor('lifecycle');
  await credentials(s,email);
  const ref=refs.queries.R17;
  const before=await draft(s,ref);
  await completed(s,ref,o,before);
  await profile(s,o);
  await s.f.locator('#account-upgrade').click();
  await s.f.locator('#request-upgrade').click();
  await s.f.locator('#request-upgrade').waitFor({state:'hidden'});
  o.pending=await account(s);
  check(o.pending.requested&&o.pending.tier==='free'&&o.pending.remaining===refs.limits.free-1,
    'Pending request granted access or reset the counter');
  await s.c.storageState({path:state});
}
async function saved(s,o,returning){
  await open(s);
  await s.p.locator('[data-tab=projects]').first().click();
  const card=s.p.locator('.rh-feature').first();
  await card.waitFor();
  const title=await card.locator('h3').innerText();
  const follow=card.locator('.rh-follow');
  if(!returning){
    check((await follow.getAttribute('aria-pressed'))!=='true','Fresh profile already follows a project');
    await follow.click();
    await card.locator('.rh-follow[aria-pressed=true]').waitFor();
    fs.writeFileSync(root+'/saved-title',title);
  }
  o.title=title;
  await s.p.locator('#rh-saved').click();
  const match=s.p.locator('#rh-content .rh-project').filter({hasText:title});
  await match.locator('.rh-follow[aria-pressed=true]').waitFor();
  check(title===fs.readFileSync(root+'/saved-title','utf8'),'Wrong saved project');
  if(returning){
    await match.locator('.rh-follow').click();
    await match.waitFor({state:'detached'});
    await open(s);
    await s.p.locator('#rh-saved').click();
    await s.p.locator('#rh-content .rh-caption').first().waitFor();
    check(!await match.count(),'Unfollow was not persisted');
  }else{
    await s.c.storageState({path:root+'/follow.json'});
    const clean=await visitor();
    try{
      await open(clean);
      await clean.p.locator('[data-tab=projects]').first().click();
      const fresh=clean.p.locator('.rh-feature').filter({hasText:title}).first();
      await fresh.waitFor();
      check(await fresh.locator('.rh-follow').getAttribute('aria-pressed')!=='true','Follow leaked across profiles');
    }finally{await clean.c.close()}
  }
}
async function accounts(only=null){
  for(const [id,expected,fn] of [
    ...Object.keys(refs.limits).map(t=>[t,t+' allowance at limit minus one, limit, denial and renewal', (s,o)=>boundary(t,s,o)]),
    ['parallel','One shared last credit across simultaneous device submissions',parallel],
    ['throttle','Six accepted, seventh throttled without charge, retry after a minute',throttle],
    ['membership','Registration, usage and pending request without automatic grant',requestMembership],
    ['follow','Saved project is present locally and isolated from another browser',(s,o)=>saved(s,o,false)]
  ]){
    if(only&&id!==only)continue;
    // Each new cohort starts late on a fresh local day. No session is carried
    // between cohorts except the pending member retained for the restart.
    if(id==='follow')advance();
    else {
      const day=(Number(fs.readFileSync(clock))+7200)%86400;
      advance(86400-day+22*3600+1800);
    }
    const s=await visitor(id==='guest'?'mobile':id==='paid'?'webkit':'desktop');
    await test('G6.'+id,expected,s,o=>fn(s,o));
    await s.c.close();
  }
}
async function returning(){
  const signed=fs.existsSync(state),follow=fs.existsSync(root+'/follow.json');
  const s=await visitor('desktop',signed?state:undefined);
  const email=emailFor('lifecycle');
  await test('G6.restart','Signed session, pending membership and usage survive process restart. An approved member retains the debit.',s,async o=>{
    if(!signed)throw Object.assign(Error('Pending account unavailable'),{incomplete:true});
    const current=await profile(s,o);
    check(current.email===email&&current.requested&&current.tier==='free'&&current.remaining===refs.limits.free-1,'Pending state lost');
    setTier(email,'paid');
    const paid=await profile(s,o);
    check(paid.tier==='paid'&&!paid.requested&&paid.remaining===refs.limits.paid-1,'Grant reset usage or did not take effect');
    await s.f.locator('#logout').click();
    await s.f.locator('#site-account:not(.signed-in)').waitFor();
    check((await account(s)).tier==='guest','Logout did not clear session');
    // Use the same task-local password after process restart.
    await credentials(s,email,false);
    const again=await profile(s,o);
    check(again.tier==='paid'&&again.remaining===paid.remaining,'Membership or usage lost after login');
  });
  await test('G6.revocation','Revoked access and expired or logged-out sessions cannot keep previous privileges',s,async o=>{
    if(!signed)throw Object.assign(Error('No saved session'),{incomplete:true});
    const initial=await account(s);
    check(initial.tier==='paid','Paid precondition unavailable');
    setTier(email,'free');
    const current=await profile(s,o);
    check(current.tier==='free'&&current.remaining===refs.limits.free-1,'Revocation failed or reset the allowance');
    const old=await s.c.storageState();
    await s.f.locator('#logout').click();
    await s.f.locator('#site-account:not(.signed-in)').waitFor();
    const prior=await visitor('desktop',old);
    try{
      o.revoked=(await account(prior)).tier;
      check(o.revoked==='guest','Logged-out credential is still accepted');
    }finally{await prior.c.close()}
    await credentials(s,email,false);
    advance(8*3600+1);
    await open(s,dashboard);
    await s.f.locator('#site-account').click();
    await s.f.locator('#email').waitFor();
    o.expired=await account(s);
    check(!o.expired.email&&o.expired.tier==='guest','Expired identity remains accessible');
  });
  await s.c.close();
  const visitor2=await visitor('desktop',follow?root+'/follow.json':undefined);
  await test('G6.saved','A saved project survives return and can be removed',visitor2,async o=>{
    if(!follow)throw Object.assign(Error('No follow saved'),{incomplete:true});
    await saved(visitor2,o,true);
  });
  await visitor2.c.close();
}
(async()=>{
  try{await ({navigation,concurrent,accounts,return:returning,throttle:()=>accounts('throttle')})[phase]()}
  finally{for(const b of browsers.values())await b.close()}
})().catch(e=>{console.error(terminal(e));process.exitCode=1});
