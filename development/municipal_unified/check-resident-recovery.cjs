// NODE_PATH="$(npm root -g)" node check-resident-recovery.cjs
// Use published loopback data in a fresh profile. No live login, search or sharing.
const {chromium,webkit}=require("playwright");
const assert=require("node:assert/strict");
const origin="http://127.0.0.1:31990",base=origin+"/_account/reader/";

async function check(engine,width,height){
  const browser=await engine.launch();
  try{
    const p=await browser.newPage({viewport:{width,height},isMobile:width<800,hasTouch:width<800,
      locale:"he-IL",reducedMotion:"reduce"});
    p.setDefaultTimeout(15000);
    const errors=[],sent=[];
    const first=s=>p.locator(s).first(),click=s=>first(s).click(),wait=s=>first(s).waitFor();
    const query=first("#top textarea"),filter=first(".list-filter input");
    const doc="doc-65a7eaee1fe1c578c427";
    const conditions="סייג לדוגמה בלבד. האישור מותנה בקבלת מסמך נוסף.";
    const answer={status:"answered",statements:[{reference:1,basis:"decision",text:"הצעה לדוגמה",background:conditions}],
      results:[{ident:doc,title:"מסמך לבדיקה",page:14,record:"intake-kz-noam-wing-nov",
        href:"/context-api/corpus-source/"+doc+"#page=14"}]};
    p.on("pageerror",e=>errors.push(e.message));
    await p.addInitScript(()=>{
      window.readerMapProvider="local";
      Object.defineProperty(navigator,"clipboard",{value:{writeText:async value=>{window.copied=value;}}});
    });
    await p.route("**/*",r=>{
      const req=r.request(),url=new URL(req.url());
      if(url.origin!==origin)return r.abort();
      if(url.pathname==="/_account/session")return r.fulfill({json:{google:false}});
      if(url.pathname==="/_account/tracking/state")
        return r.fulfill({json:{city:"municipality-katzrin",keys:[],updates:[],simulated:true}});
      if(req.method()==="GET")return r.continue();
      if(url.pathname!=="/context-api/ask"){errors.push(req.method()+" "+url.pathname);return r.abort();}
      sent.push({id:req.headers()["x-reader-search"],body:req.postDataJSON()});
      return r.fulfill(sent.length===1?{status:503,headers:{"Retry-After":"1"},body:""}:{json:answer});
    });

    await p.goto(base,{waitUntil:"domcontentloaded"});
    await wait("#near-latest [data-do=services]");
    await query.press("Enter");
    await wait('.suggestions [data-key^="service-question:"]');
    await query.press("Escape");
    await query.fill("מים");
    await wait(".suggestions [data-do=find-zone]");
    await query.press("Enter");
    const water='[data-key="service-question:katzrin/service-water"]';
    await wait(".suggestions "+water);
    assert.equal(await query.inputValue(),"מים");
    await query.fill("");
    await click("#near-latest [data-do=services]");
    await filter.fill("נזילה");
    await click(".listing "+water);
    await wait('.overview a[href="tel:1800200744"]');
    await wait(".overview .service-links a[rel~=noopener]");
    await p.goBack();
    await wait(".listing");
    assert.equal(await filter.inputValue(),"נזילה");
    await filter.fill("ביטוי לבדיקה ללא התאמה");
    await wait(".no-matches");
    await click("[data-do=ask-filter]");
    assert.equal(await query.inputValue(),await filter.inputValue());
    assert.equal(sent.length,0);

    const draft="מה הוחלט? טקסט פרטי לבדיקה";
    await query.fill(draft);
    await query.press("Enter");
    await wait("[data-retry-at]");
    assert.ok(await first("[data-do=retry-ask]").isDisabled());
    await click("[data-do=retry-ask]");
    await wait(".answer-finding");
    assert.equal(sent.length,2);
    assert.ok(sent[0].id);
    assert.deepEqual(sent[0],sent[1]);
    await click("#top .share");
    await click("#share .copy");
    await p.waitForFunction(()=>!!window.copied);
    const copy=await p.evaluate(()=>window.copied);
    assert.ok(copy.includes(conditions)&&copy.includes("14")&&!copy.includes(draft));
    await click("#share .close");

    await p.goto(base+"?question=katzrin%2Fyovel-daycare%3Aopening",{waitUntil:"domcontentloaded"});
    await click(".brief .actions [data-do=source]");
    const page=first("#panel [data-pages]"),field=first("#modal-top textarea");
    await wait("#panel .page-image img");
    const cited=await page.inputValue();
    await field.fill(draft);await field.press("Escape");
    await click("#panel [data-do=next]");
    await wait("#panel [data-do=first-page]");
    assert.equal(await field.inputValue(),"");
    await click("#panel [data-do=first-page]");
    await wait("#panel .page-image img");
    assert.equal(await page.inputValue(),cited);
    assert.equal(await field.inputValue(),draft);
    await click("#modal-top .close");
    await click(".brief .save");await click("#top .watches");
    await wait("[data-track=login]");
    await click("[data-track=remove]");await click("[data-track=undo]");
    await wait(".tracked-item");
    await click("[data-track=login]");
    await first("#password").fill("temporary fixture");
    await click("#reveal-password");await click("#mode");
    assert.equal(await first("#password").inputValue(),"");
    assert.equal(await first("#password").getAttribute("type"),"password");
    assert.ok(!await p.evaluate(q=>JSON.stringify([location.href,history.state,localStorage,sessionStorage]).includes(q),draft));
    assert.equal(sent.length,2);
    assert.deepEqual(errors,[]);
    console.log(engine.name(),width,height,"service, retry, share, source and saved-item recovery passed");
  }finally{await browser.close();}
}

(async()=>{
  await check(chromium,1366,900);
  await check(webkit,390,844);
  await check(webkit,320,640);
})().catch(e=>{console.error(e);process.exitCode=1;});
