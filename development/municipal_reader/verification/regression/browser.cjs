// Drive the Reader using the same home -> explicit search -> dashboard flow as
// municipal_website/verification/weekly/reader.cjs. No app-side instrumentation.
const fs = require('node:fs'), path = require('node:path'), crypto = require('node:crypto');
const pw = require('playwright'), check = require('./checks.cjs');
const input = JSON.parse(fs.readFileSync(process.argv[2]));
const {cases,profiles,port,resident,events,output,snapshot} = input;
if (!Number.isInteger(port) || port<31000 || port>64004) throw Error('Expected private preview port');
const base = 'http://127.0.0.1:'+port;
const read = name=>JSON.parse(fs.readFileSync(path.join(resident,name+'.json')));
const timeline = read('timeline'), publishers = read('publishers');
const web = fs.existsSync(path.join(resident,'official-web.json')) ? read('official-web').pages : [];
const sha = bytes=>crypto.createHash('sha256').update(bytes).digest('hex');
const sleep = ms=>new Promise(ok=>setTimeout(ok,ms));
const scrub = e=>String(e).replace(/(token|key|secret)=[^&\s]+/ig,'$1=[removed]').slice(0,460);
const byDigest = new Map(Object.values(publishers).map(p=>[p.sha256,p.mime]));
const now = [];
async function pace(){
  // Stay below the existing shared six-requests-per-minute allowance.
  if (now.length>=6) await sleep(Math.max(0,now[now.length-6]+62500-Date.now()));
  now.push(Date.now());
}
function pagesOf(url) {
  const params = new URLSearchParams(url.hash.slice(1));
  const value = params.get('page') ?? url.searchParams.get('page');
  return value && /^[1-9]\d*$/.test(value) ? [Number(value)] : [];
}
async function source(ctx,href,named=true) {
  const u=new URL(href);
  if (u.origin!==base) return {href,named,http:0,reason:'Outside the approved local archive'};
  const r=await ctx.request.get(href,{maxRedirects:0,timeout:10000});
  const digest=sha(await r.body());
  const result={href:u.pathname+u.search+u.hash,named,http:r.status(),digest,pages:pagesOf(u)};
  await r.dispose();
  return result;
}

async function suite(profile,[engine,width,height,touch]){
  const browser=await pw[engine].launch();
  const version=browser.version();
  const instance = {locale:'he-IL',timezoneId:'Asia/Jerusalem',isMobile:touch,hasTouch:touch,viewport:{width,height}};
  const click = target=>touch ? target.tap() : target.click();
  const written = new Set();
  async function group(keys,work) {
    const ctx=await browser.newContext(instance);
    const page=await ctx.newPage();
    page.setDefaultTimeout(8000);
    const start=Date.now();
    const frame=page.frameLocator('main > iframe');
    let asks=0;
    ctx.on('request',r=>{if (r.method()==='POST' && new URL(r.url()).pathname==='/context-api/ask') asks++;});
    // Never submit to an external site. The boundary test observes the actual
    // browser navigation and uses the independently reviewed destination receipt.
    const activations=[];
    await ctx.route(u=>u.origin!==base,async route=>{
      const r=route.request();
      if(r.isNavigationRequest()){
        activations.push(r.url());
        return route.fulfill({status:200,contentType:'text/plain',body:'External navigation intercepted'});
      }
      return route.abort();
    });
    async function report(test,result,observed,view=page) {
      if(written.has(test) || !keys.includes(test)) throw Error('Unexpected result '+test);
      const id=test+'.'+profile;
      const evidence=['inline observation'];
      if (result.status!=='pass') {
        const file=id+'.png';
        try {
          await view.screenshot({path:path.join(output,file),timeout:4500});
          evidence.push(file);
        } catch(e) {evidence.push('Screenshot unavailable: '+scrub(e));}
      }
      fs.appendFileSync(events,JSON.stringify({id,...result,observed,version,evidence,elapsed_ms:Date.now()-start})+'\n');
      written.add(test);
      console.log(id,result.status,result.reason);
    }
    async function home(){
      const response=await page.goto(base+'/?municipality='+encodeURIComponent(cases.city),{waitUntil:'domcontentloaded'});
      if (!response.ok() || response.headers()['x-municipal-edition']!==snapshot) throw Error('Unexpected edition');
      await page.locator('.rh-row').first().waitFor();
      await page.locator('#rh-query:enabled').waitFor();
    }
    async function activate(area,ref,sourceVerified) {
      const links = await area.locator('a[href]:visible').all();
      const seen=[];
      let named=false;
      for (const a of links) {
        const info=await a.evaluate(n=>({href:n.href,label:(n.innerText||n.getAttribute('aria-label')||'').trim(),tab:n.tabIndex}));
        seen.push(info);
        if (info.href!==ref.action || !info.label || info.tab<0) continue;
        named=true;
        const n=activations.length;
        // An intercepted request may precede Playwright's page event. Finish and
        // close this tab before the source test starts listening for its own tab.
        const opensTab=await a.evaluate(n=>n.target==='_blank');
        const opened=opensTab ? ctx.waitForEvent('page',{timeout:6500}).catch(()=>null) : null;
        await click(a);
        const tab=await opened;
        if(tab){
          await tab.waitForLoadState('domcontentloaded');
          await tab.close();
          await page.bringToFront();
        }
        for(let i=0;i<20 && activations.length===n;i++) await sleep(60);
        return {sourceVerified,expected:ref.action,reviewedDigest:ref.action_digest,seen,named,
                activated:activations[n]||null,opensTab,tabClosed:!!tab?.isClosed()};
      }
      return {sourceVerified,expected:ref.action,reviewedDigest:ref.action_digest,seen,named,activated:null};
    }
    async function ask(ref){
      await pace();
      await home();
      const field=frame.locator('#ask-question'), drop=frame.locator('#municipal-search-dropdown');
      const response=page.waitForResponse(r=>r.request().method()==='POST' && r.url()===base+'/context-api/ask',
                                         {timeout:30000}).catch(()=>null);
      console.log(profile,'submit',ref.query);
      await page.locator('#rh-query').fill(ref.query);
      await page.locator('#rh-query').press('Enter');
      await sleep(450);
      const more=page.locator('.rh-more:visible').first();
      if (await more.isVisible() && !await field.isVisible()) await click(more);
      const r=await response;
      if(!r || !r.ok()) throw Error('No successful question response: '+(r?.status()||'timeout'));
      const body=await r.json(), posted=r.request().postDataJSON();
      if(posted.query!==ref.query || posted.municipality!==cases.city || asks!==1) throw Error('Submission did not match the requested question and municipality');
      await drop.locator('xpath=self::*[@data-search-state="'+body.status+'"]').waitFor();
      const moreEvidence=drop.locator('.searchExcerpts:not([open]) > summary');
      if(await moreEvidence.isVisible()) await click(moreEvidence);
      return {field,drop,body,posted};
    }
    try {
      await work({page,ctx,frame,home,report,ask,activate,asks:()=>asks});
    } catch(e) {
      for (const k of keys) if(!written.has(k))
        await report(k,check.unknown('Journey could not be verified'),{error:scrub(e),asks});
    } finally {
      await ctx.close();
    }
  }

  async function skip(page){
    const a=page.locator('.skip-link'), feed=page.locator('#reader-home');
    const target=await a.evaluate(n=>new URL(n.href).hash.slice(1));
    const before=await feed.isVisible(), prior=new URL(page.url());
    await a.focus();
    const focusedLink=await a.evaluate(n=>document.activeElement===n);
    await page.keyboard.press('Enter');
    // Include the delayed SPA hash handler, not just the initial focus event.
    await sleep(1950);
    const result=await page.evaluate(id=>({
      active:document.activeElement?.id, visible:!!document.getElementById(id)?.getClientRects().length
    }),target);
    return {target,before,focusedLink,...result,home:await feed.isVisible(),samePath:new URL(page.url()).pathname===prior.pathname,
            hash:new URL(page.url()).hash};
  }

  async function capture(field,drop) {
    const query=await field.inputValue();
    const snapshot=await drop.evaluate(node=>{
      const ans=node.querySelector('.municipalSearchAnswer');
      const open=!!ans?.getClientRects().length && !!node.getClientRects().length;
      return {visible:open,state:node.dataset.searchState,answer:open?ans.innerText.trim():'',
        citations:[...node.querySelectorAll('.searchCitation a[href]')].map(a=>a.pathname+a.search+a.hash),
        position:{window:node.ownerDocument.defaultView.scrollY,results:node.scrollTop,answer:ans?.scrollTop||0}};
    });
    return {query,...snapshot,visible:snapshot.visible && await drop.isVisible()};
  }

  async function layout(tab,verified) {
    const info=await tab.evaluate(()=>{
      const root=document.documentElement, body=document.body;
      const parent=body.querySelector('pre,article,main')||body, style=getComputedStyle(parent);
      return {width:root.clientWidth,scrollWidth:root.scrollWidth,language:parent.closest('[lang]')?.lang||'',
        direction:parent.closest('[dir]')?.dir||'',renderedDirection:style.direction,
        font:parseFloat(style.fontSize),textLength:parent.innerText.trim().length};
    });
    return {...info,device:width,sourceVerified:verified};
  }

  async function roundTrip(env,field,drop,ref,control=false){
    const {page,ctx,report,asks}=env;
    const sourceLink=drop.locator('.searchCitation a[href]').first();
    await sourceLink.scrollIntoViewIfNeeded();
    const before=await capture(field,drop), count=asks();
    const opened=ctx.waitForEvent('page',{timeout:8000}).catch(()=>null);
    await click(sourceLink);
    const tab=await opened;
    if(!tab) throw Error('Expected source tab did not open');
    await tab.waitForLoadState('domcontentloaded');
    const reached=new URL(tab.url());
    const actual=(!control && reached.origin===base) ? await source(ctx,tab.url()) : null;
    const verified=control ? reached.pathname==='/__fixture/source'
      : actual?.http===200 && actual.digest===ref.digest;
    const suffix=control?'-control':'';
    if(touch) {
      const s=await layout(tab,verified);
      await report('D6.text'+suffix,check.readable(s),s,tab);
    }
    await tab.close();
    await page.bringToFront();
    await sleep(420);
    const after=await capture(field,drop);
    await click(field);
    await sleep(450);
    const focused=await capture(field,drop);
    const obs={before,after,focused,extraRequests:asks()-count,sourceVerified:verified,
               destination:reached.pathname+reached.hash,sourceDigest:actual?.digest};
    await report('D2.return'+suffix,check.statePreserved(obs),obs);
  }

  try {
    await group(['D5.skip'],async ({page,home,report})=>{
      await home();
      const s=await skip(page);
      await report('D5.skip',check.skip(s),s);
    });
    // Real browser primitives on a private, deterministic document. These prove
    // the probes allow valid focus, nonzero scroll and responsive native layouts.
    await group(['D5.skip-control','D2.return-control',...(touch?['D6.text-control']:[])],async env=>{
      const {page,ctx,report}=env;
      const header='<!doctype html><html lang="he" dir="rtl"><meta name="viewport" content="width=device-width, initial-scale=1"><body>';
      await ctx.route(base+'/__fixture/**',r=>r.fulfill({contentType:'text/html; charset=utf-8',
        body:header+(r.request().url().endsWith('/source') ? '<main>תוכן לקריאה במכשיר נייד</main>' :
        '<a href="#query" class="skip-link">דלג</a><main id="reader-home"><input type="search" id="query" value="שאלה">'+
        '<section id="answer" data-search-state="answered" style="height:150px;overflow:auto"><div class="municipalSearchAnswer">'+
        '<div style="height:400px">תשובה</div><div class="searchCitation"><a target="_blank" href="/__fixture/source">מקור</a></div></div></section></main>')}));
      await page.goto(base+'/__fixture/home');
      const s=await skip(page);
      await report('D5.skip-control',check.skip(s),s);
      await roundTrip(env,page.locator('#query'),page.locator('#answer'),{},true);
    });
    await group(['D1.action','D2.return',...(touch?['D6.text']:[])],async env=>{
      const {ctx,report,ask,activate}=env, ref=cases.search;
      const {field,drop,body}=await ask(ref);
      if (body.status!=='answered') throw Error('Search did not yield the reviewed answer: '+body.status);
      const citation=drop.locator('.searchCitation').first();
      await click(citation.locator('summary'));
      const href=await citation.locator('a').first().evaluate(n=>n.href);
      const linked=await source(ctx,href);
      const copy=web.find(p=>p.sha===ref.digest && p.original_sha===ref.original);
      const verified=!!copy && linked.digest===ref.digest && linked.http===200 &&
        fs.readFileSync(path.join(resident,'web-copies',copy.sha+'.txt'),'utf8').includes(ref.action);
      const action=await activate(drop.locator('.municipalSearchAnswer'),ref,verified);
      action.query=ref.query;
      action.answer=await drop.locator('.municipalSearchAnswer p:visible').allInnerTexts();
      action.cited=linked;
      await report('D1.action',check.action(ref,action),action);
      await roundTrip(env,field,drop,ref);
    });
    for(const [ref,control] of [[cases.menu,false],[cases.service,true]]) {
      const key=control?'D3.service':'D3.selection';
      await group([key,...(control?['D1.service']:[])],async({page,frame,home,activate,report})=>{
        await home();
        await page.locator('#rh-query').fill(ref.query);
        const choices=page.locator('.rh-question').filter({hasText:ref.title});
        await choices.first().waitFor();
        const chosen=choices.first();
        const selected=await chosen.evaluate(n=>n.lastChild.textContent);
        const href=await chosen.getAttribute('href');
        await click(chosen);
        const dialog=frame.locator('#pt-dialog[open]');
        await dialog.waitFor();
        await dialog.locator('#pt-dialog-title').waitFor();
        const info={query:ref.query,selected,href,key:await dialog.getAttribute('data-question-key'),
          heading:await dialog.locator('#pt-dialog-title').innerText(),
          body:await dialog.locator('.qaContent:visible').first().innerText()};
        await report(key,check.selection(ref,info),info);
        if(control){
          const record=timeline.questions.find(q=>q.id===ref.id);
          const verified=record?.parts.some(p=>p.service_link?.url===ref.action);
          const action=await activate(dialog,ref,verified);
          await report('D1.service',check.action(ref,action),action);
        }
      });
    }

    for(const ref of cases.previews) {
      const key='D7.'+ref.name;
      await group([key],async({page,frame,report,ctx})=>{
        const requests=new Map(), pending=[], transport=new Map();
        const record=timeline.questions.find(q=>q.id===ref.id);
        const refs=record.parts.flatMap(p=>p.sources||[]);
        const expected=refs.filter(s=>s.pages?.length);
        const relevant=r=>new URL(r.url()).origin===base && new URL(r.url()).pathname==='/question-source-page';
        page.on('request',r=>{
          const endpoint=new URL(r.url());
          if(endpoint.origin===base && (endpoint.pathname.startsWith('/context-api/reader-source/') ||
             endpoint.pathname.includes('/narratives/source/') || /^\/(research|question)-answer-source\//.test(endpoint.pathname))) {
            transport.set(r,{path:endpoint.pathname+endpoint.search});
          }
          if(!relevant(r)) return;
          const u=new URL(r.url()), digest=u.searchParams.get('sha'), number=Number(u.searchParams.get('page'));
          const mime=byDigest.get(digest);
          requests.set(r,{path:u.pathname+u.search,digest,number,mime,unsupported:!!mime && mime!=='application/pdf',
            matched:expected.some(s=>s.sha===digest && s.pages.includes(number))});
        });
        page.on('requestfailed',r=>{
          for(const map of [requests,transport]) if(map.has(r)) map.get(r).error=r.failure()?.errorText||'failed';
        });
        page.on('response',r=>{
          if(transport.has(r.request())) transport.get(r.request()).http=r.status();
          const info=requests.get(r.request());
          if(!info) return;
          info.http=r.status();
          pending.push(r.finished().then(error=>{if(error) info.error=String(error);
            info.image=r.headers()['content-type']?.startsWith('image/')||false;
          }).catch(e=>{info.error=scrub(e);}));
        });
        const url=new URL('/progress-timeline/',base);
        url.search=new URLSearchParams({municipality:cases.city,view:'records'}).toString();
        url.hash=new URLSearchParams([[ref.kind,ref.id]]).toString();
        const res=await page.goto(url.href,{waitUntil:'domcontentloaded'});
        if(res.headers()['x-municipal-edition']!==snapshot)throw Error('Incorrect preview edition');
        const panel=frame.locator('#pt-dialog[open]');
        await panel.waitFor();
        const container=frame.locator('.pt-question-sources');
        await container.waitFor({state:'attached'});
        // The compact layout keeps evidence in a collapsed section. Open the
        // same disclosure a resident uses before testing the visible result.
        const toggle=container.locator('.r-source-toggle[aria-expanded="false"]');
        const expanded=await toggle.isVisible();
        if(expanded) await click(toggle);
        await sleep(440);
        const img=container.locator('.pt-question-preview img');
        const images=await img.evaluateAll(async nodes=>Promise.all(nodes.map(async n=>{
          const decoded=await Promise.race([n.decode().then(()=>true,()=>false),new Promise(r=>setTimeout(()=>r(null),6500))]);
          return {path:new URL(n.src).pathname+new URL(n.src).search,visible:!!n.getClientRects().length,
                  decoded,width:n.naturalWidth,height:n.naturalHeight};
        })));
        await Promise.race([Promise.all(pending),sleep(6500)]);
        const links=await container.locator('a[href]:visible').evaluateAll(nodes=>nodes.filter(n=>n.innerText.trim()).map(n=>n.href));
        const alternatives=[];
        for(const href of links) {
          if(!href.startsWith(base+'/context-api/corpus-source/')) continue;
          const raw=await source(ctx,href);
          if(raw.http===200 && expected.some(x=>x.sha===raw.digest)) alternatives.push(raw);
        }
        const list=[...requests.values()];
        const info={url:url.pathname+url.search+url.hash,title:await panel.locator('#pt-dialog-title').innerText(),
          correctPanel:(await panel.getAttribute('data-question-key'))===ref.kind+'~'+ref.id,
          expanded,requests:list,transport:[...transport.values()],images,alternatives:alternatives.length,verified:alternatives,
          missingText:expected.filter(r=>byDigest.get(r.sha)==='text/plain' && !alternatives.some(a=>a.digest===r.sha)).map(r=>r.sha),
          unresolved:!expected.length || [...transport.values()].some(r=>!r.http&&!r.error) || list.some(r=>!r.mime||(!r.error && typeof r.image!=='boolean'))};
        await report(key,check.preview(info),info);
      });
    }

    for (const ref of cases.claims) {
      const key='D4.'+ref.name;
      await group([key],async ({ctx,ask,report})=>{
        const {drop,body,posted}=await ask(ref);
        const groups=[];
        for(const group of await drop.locator('.searchPassage:visible').all()){
          const text=await group.locator('p:visible').allInnerTexts();
          const sources=[];
          for(const detail of await group.locator('.searchCitation').all()){
            if(await detail.getAttribute('open')===null) await click(detail.locator('summary'));
            for(const link of await detail.locator('a[href]:visible').all()){
              const href=await link.evaluate(a=>a.href);
              if(!href.startsWith(base+'/context-api/corpus-source/'))continue;
              sources.push(await source(ctx,href,!!(await link.innerText()).trim()));
            }
          }
          groups.push({text,sources});
        }
        const obs={query:posted.query,status:body.status,questionMatched:posted.query===ref.query,
          visible:await drop.isVisible(),synchronized:await drop.getAttribute('data-search-state')===body.status,
          sameEdition:snapshot===cases.edition,statements:body.statements?.length||0,
          answers:await drop.locator('.municipalSearchAnswer p:visible').allInnerTexts(),
          feedback:(await drop.innerText()).trim().slice(0,320),groups};
        await report(key,check.claim(ref,obs),obs);
      });
    }
  } finally {await browser.close();}
}

(async()=>{
  for(const [profile,settings] of Object.entries(profiles)){
    try { await suite(profile,settings); }
    catch(e){console.error(profile,scrub(e)); process.exitCode=2;}
  }
})().catch(e=>{console.error(scrub(e));process.exitCode=2;});
