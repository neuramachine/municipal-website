// Run with NODE_PATH="$(npm root -g)" node check.cjs while both local servers are running.
// Only sign-in and generated answers use fixtures. No login, inference or user data is required.
const {chromium,webkit}=require("playwright");
const assert=require("node:assert/strict");
const {readFileSync}=require("node:fs");
const {join}=require("node:path");
const base="http://127.0.0.1:31990/";
const school="intake-kz-noam-wing-nov";

async function check(engine,width,height){
  const mobile=width<=800;
  const browser=await engine.launch();
  const p=await browser.newPage({viewport:{width,height},isMobile:mobile,hasTouch:mobile,locale:"he-IL"});
  p.setDefaultTimeout(20000);
  const get=s=>p.locator(s);
  const click=s=>get(s).first().click();
  const goto=async query=>{
    await p.goto(base+query,{waitUntil:"domcontentloaded"});
    await get("#top input").waitFor();
  };
  const section=id=>mobile?get(".section-picker select").selectOption(id):click(`#browse [data-do="${id}"]`);
  const depth=n=>click(`#depth [data-depth="${n}"]:visible,.brief [data-depth="${n}"]:visible`);
  const desk=p.frameLocator("#investigation");
  const d=s=>desk.locator(s);
  const inside=s=>d(s).first().click();
  const mode=name=>d(`.mainCivicWorkspace[data-reader-view="${name}"]`).waitFor();
  const drawerClose=()=>inside('#layout-compact-drawer>header button');
  const screen=async n=>{
    await get(`body[data-layer="${n}"]`).waitFor();
    if(n===3){
      await get("#investigation.ready").waitFor();
      assert.equal(await d(".SearchHeader:visible").count(),0);
      assert.ok(await d(".mainCivicWorkspace").isVisible());
      assert.deepEqual(await d("html,.u-case,.u-study,.u-switch,.u-observation,.u-sources,.u-sources .toolbar")
        .evaluateAll(nodes=>nodes.filter(el=>el.clientWidth&&el.scrollWidth>el.clientWidth+2)
          .map(el=>el.className||el.tagName)),[],p.url());
    }
    assert.equal(await get(".tools .account").count(),n===1?0:1);
    assert.ok(await get("#top .share").isVisible());
    assert.ok(await get("#top .tools").evaluate(el=>Math.abs(el.getBoundingClientRect().top-
      document.querySelector("#top .logo").getBoundingClientRect().top)<10),"toolbar wrapped");
    assert.deepEqual(await p.evaluate(()=>{
      const bad=[...document.querySelectorAll("html,#top,#depth,#page,#story,#near-tools,#browse,.tab,.crumbs,.brief,.brief-body,"+
        ".discover-head,.news-grid,.feature,.chapter,.moment-copy,.item-actions,dialog[open]")]
        .filter(el=>el.clientWidth&&el.scrollWidth>el.clientWidth+2).map(el=>el.id||el.className||el.tagName);
      // A long tab title can ellipsize, but both controls must stay clear.
      for(const tab of document.querySelectorAll(".tab")){
        const rect=s=>tab.querySelector(s).getBoundingClientRect();
        const icon=rect(".tab-icon"),label=rect("span"),close=rect(".tab-close");
        if(!label.width||close.right>label.left+1||label.right>icon.left+1)bad.push("tab overlap");
      }
      const active=document.querySelector(".strip .selected")?.getBoundingClientRect();
      if(active&&(active.left< -1||active.right>innerWidth+1))bad.push("active tab off screen");
      if(document.scrollingElement.scrollHeight>innerHeight+1||scrollY!==0)bad.push("page scroll");
      return bad;
    }),[],p.url());
    if(await get("#panel").isVisible()){
      assert.equal(await get("#panel .tools,#panel .strip,#panel .account,#panel .save").count(),0);
      assert.ok(await get("#modal-top input").isVisible());
      assert.ok(await get("#modal-top .close").isVisible());
    }
    assert.equal(await get(".tab .tab-icon").count(),await get(".tab .tab-close").count());
  };
  async function searchSuggestions(root="#top"){
    const input=get(root+" .search input");
    await input.click();
    const results=get(root+" .suggestions");
    assert.equal(await results.locator("[data-command],[data-do=command],[data-do=map],[data-do=proof],[data-do=wider]").count(),0);
    await input.fill("דרכי נעם");
    await results.locator(".choice").first().waitFor();
    assert.equal(await results.locator("[data-command]").count(),0);
    await input.fill("");await input.press("Escape");
  }
  const rendered=selector=>p.waitForFunction(sel=>{
    const frame=document.querySelector(sel);
    return frame.style.visibility!=="hidden"&&frame.contentWindow?.municipalMapState?.status==="rendered";
  },selector);
  const pdf=async(root,page)=>{
    await p.waitForFunction(({root,page})=>{
      const owner=root==="#preview-body"?document.querySelector("#investigation")?.contentDocument:document;
      const box=owner?.querySelector(root);
      return box?.querySelector(".page-image img")?.naturalWidth>0&&
        Number(box.querySelector("[data-pages]")?.value)===page;
    },{root,page});
  };
  const close=async()=>{await click("#modal-top .close");await get("#panel").waitFor({state:"hidden"});};
  const errors=[],asks=[],accounts=[];
  p.on("pageerror",e=>errors.push(e.message));
  p.on("request",r=>{if(r.url().includes("/_account/"))accounts.push(r.url());});
  let email=null;
  await p.addInitScript(()=>{window.readerMapProvider="local";});
  await p.route("**/_account/*",async route=>{
    const req=route.request(),method=new URL(req.url()).pathname.split("/").pop();
    if(method==="session")return route.fulfill({json:{email,google:false,search:{remaining:11}}});
    if(method==="login"&&req.postDataJSON().password==="bad")return route.fulfill({status:401,json:{error:"invalid_login"}});
    if(["register","login"].includes(method))email=req.postDataJSON().email;
    else if(method==="logout")email=null;
    else errors.push("Unexpected account method "+method);
    return route.fulfill({json:{ok:true}});
  });
  await p.route("**/context-api/ask",route=>{
    const body=route.request().postDataJSON();asks.push(body);
    return body.scope==="decision"?route.fulfill({json:{status:"insufficient_evidence",results:[]}}):
      route.fulfill({status:403,json:{access:"sign_in"}});
  });
  // Keep clipboard and native sends inside the test page.
  await p.addInitScript(()=>{
    Object.defineProperty(navigator,"clipboard",{value:{writeText:async v=>{window.copied=v;}}});
    Object.defineProperty(navigator,"canShare",{value:()=>true});
    Object.defineProperty(navigator,"share",{value:async data=>{window.shared=data.files?.[0]?.type||"text";}});
  });
  const share=async(pattern,opener="#top .share")=>{
    const before=asks.length;
    await click(opener);
    const image=get("#share img");
    await image.waitFor();
    await p.waitForFunction(()=>document.querySelector("#share img")?.naturalWidth===1080);
    const payload=await image.getAttribute("alt");
    assert.match(payload,pattern);
    assert.equal(await get("#share").evaluate(el=>el.scrollWidth>el.clientWidth+1),false);
    await click("#share .copy");assert.equal(await p.evaluate(()=>window.copied),payload);
    let url;
    if(await get("#share .link").count()){
      await click("#share .link");
      url=new URL(await p.evaluate(()=>window.copied));
      assert.equal(url.origin,new URL(base).origin);
    }
    assert.equal(asks.length,before);
    return {payload,url};
  };
  const unshare=async()=>{await click("#share .close");await get("#share").waitFor({state:"hidden"});};
  let step="";
  try{
    step="nearby";
    await goto("");await rendered("#near-map");await screen(1);
    assert.equal(await get("#browse").isVisible(),false);
    assert.equal(await get("#depth").isVisible(),false);
    assert.equal(accounts.length,0);
    const counts=async()=>{
      await get("#near-results:not([aria-busy]) .result-types [data-near=filter]").first().waitFor();
      return (await get(".result-types b").allTextContents()).map(Number);
    };
    const frame=get("#near-map");
    const map=await frame.boundingBox();
    assert.ok(map.width>=width*.9&&map.height>=height*.47);
    if(mobile)await frame.tap();else await frame.click();
    const before=await counts();assert.equal(before.length,3);
    assert.ok(before.every(n=>n>0));
    assert.equal(await get("#near-options:visible,#near-provider:visible").count(),0);
    const near=await share(/ברדיוס של 500/);
    assert.ok(!near.url&&!near.payload.includes("127.0.0.1"));
    for(const n of before)assert.ok(near.payload.includes(String(n)));
    await unshare();
    await get("#radius").selectOption("125");
    const smaller=await counts();
    assert.ok(smaller[0]<before[0]);
    await click("#top .add-tab");await screen(1);await rendered("#near-map");
    assert.equal(await get(".tab-close").count(),2);
    assert.ok(await get("#reader-home:not(.picked)").isVisible());
    assert.equal(await get("#radius").inputValue(),"500");
    assert.equal(await get("#near-results").isVisible(),false);
    await click(".tab.selected .tab-close");assert.deepEqual(await counts(),smaller);
    assert.equal(await get("#radius").inputValue(),"125");
    await get("#radius").selectOption("500");assert.deepEqual(await counts(),before);
    await click('.result-types [data-id="questions"]');await click(".near-list .choice");
    await get(".brief .facts").waitFor();await screen(1);
    assert.equal(await get(".tab-close").count(),2);
    await click(".tab.selected .tab-close");assert.deepEqual(await counts(),before);
    assert.equal(accounts.length,0);
    await click('.result-types [data-id="records"]');
    const totals=async()=>{
      await get("#near-results:not([aria-busy]) [data-marker] .number").first().waitFor();
      const counts=await get("[data-marker]").evaluateAll(nodes=>nodes.map(node=>
        [Number(node.querySelector(".number").textContent),node.querySelectorAll(".site .choice").length]));
      for(const [shown,n] of counts)assert.equal(shown,n);
      return counts.map(pair=>pair[0]);
    };
    const grouped=await totals();
    const parent=get("[data-marker]").filter({has:get("[data-near=zoom]")}).first();
    const original=Number(await parent.locator(".number").textContent());
    await parent.locator("summary").click();
    await click("[data-marker][open] [data-near=zoom]");await get("[data-near=overview]").waitFor();
    assert.equal((await totals()).reduce((a,b)=>a+b,0),original);
    await click("[data-near=overview]");await get("[data-near=overview]").waitFor({state:"detached"});
    assert.deepEqual(await totals(),grouped);

    step="brief and source dialog";
    await goto("?record="+school);await screen(1);
    assert.ok(await get(".facts .who").isVisible()&&await get(".facts .gap").isVisible());
    const headings=async locator=>(await locator.allTextContents()).map(s=>s.trim());
    const residentCards=()=>headings(get(".facts .who dd,.facts .gap dd,.meaning p"));
    const freshDetails=async (previous,selector=get(".read-note p"))=>{
      for(const line of await headings(selector))
        assert.ok(!previous.some(t=>t.includes(line)||line.includes(t)),"Repeated card answer: "+line);
    };
    const labels=["למי זה נוגע?","למה זה חשוב?"];
    assert.deepEqual(await headings(get(".facts .who dt,.facts .gap dt")),labels);
    assert.match(await get(".brief h1").innerText(),/כיתות לימוד בדרכי נעם\?/);
    assert.match(await get(".facts .what").innerText(),/שלוש הכיתות.*כבר משמשות לחוגים/);
    assert.match(await get(".facts .who").innerText(),/תלמידי דרכי נעם/);
    assert.match(await get(".facts .gap").innerText(),/מקומות חדשים/);
    assert.doesNotMatch(await get(".brief-body").innerText(),/תעודת גמר|מה מצב הבקשה|27 מתוך 32|4530|בקרת תכן/);
    const schoolCards=await residentCards();
    const residentTitle=await get(".brief h1").innerText();
    const councilTitle="צירוף שלוש כיתות חוגים קיימות לבקשת ההרחבה";
    for(const title of [residentTitle,councilTitle]){
      await get("#top input").fill(title);
      assert.equal(await get("#top .suggestions .choice").first().getAttribute("data-key"),"record:"+school);
      await get("#top input").fill("");await get("#top input").press("Escape");
    }
    const familyShare=await share(/למי זה נוגע\?/);
    assert.match(familyShare.payload,/כבר משמשות לחוגים/);
    assert.doesNotMatch(familyShare.payload,/27 מתוך 32|4530/);
    await unshare();
    await click(".item-actions .save");
    assert.equal(await get(".item-actions .save").getAttribute("aria-pressed"),"true");
    await click(".quick-source");await pdf("#panel",14);await screen(1);
    const docShare=await share(/עמוד 14/,"#panel .share");
    assert.equal(docShare.url.searchParams.get("page"),"14");
    assert.ok(docShare.url.searchParams.has("source"));
    await unshare();await pdf("#panel",14);
    await searchSuggestions("#modal-top");
    await get("#modal-top input").fill("דרכי נעם");
    const total=await get('#panel .counter[aria-busy="false"]').textContent();
    await get("#modal-top input").press("Escape");await close();
    assert.equal(accounts.length,0);
    step="three depths";
    const tabs=await get(".tab").count();
    await click("#top .discover");
    await get("#connections:visible").waitFor();
    assert.equal(await get(".tab").count(),tabs);
    assert.match(await get("#connections-title").textContent(),/דרכי נעם/);
    assert.ok(await get("#connections [data-key^='question:']").count());
    assert.equal(await get("#connections [data-do=wider],#connections [data-key^='record:']").count(),0);
    await click("#connections [data-do=dismiss-connections]");
    await click(".explain");await screen(2);
    const selected=get('.moment[aria-pressed=true]');
    assert.match(await selected.textContent(),/03.11.2026/);
    await freshDetails(schoolCards);
    assert.match(await get(".moment-copy .read-note").innerText(),/27 מתוך 32/);
    await click(".moment-copy .read-note [data-do=source]");
    await get("#panel .text-source").filter({hasText:/נותרו 5 מתוך 32/}).waitFor();
    await close();
    await click('.moment[data-index="1"]');
    assert.match(await selected.textContent(),/27.07.2026/);
    assert.match(await get(".moment-copy .read-note").innerText(),/אין כאן אגף שני/);
    await click(".moment-copy .read-note [data-do=source]");await pdf("#panel",6);await close();
    const july=await share(/27.07.2026/);
    assert.match(july.payload,/אין כאן אגף שני/);
    assert.doesNotMatch(july.payload,/שלוש כיתות חדשות|תעודת גמר/);
    assert.equal(july.url.searchParams.get("at"),"katzrin/noam-wing#jul");
    await unshare();
    await click("#top .discover");
    assert.match(await get(".connection-focus").textContent(),/27.07.2026/);
    assert.ok(await get('#connections [data-key="record:intake-kz-noam-wing-jan"]').count());
    await click("#connections [data-do=dismiss-connections]");
    assert.equal(await get(".moment-copy [data-do=related]").getAttribute("data-key"),"record:intake-kz-noam-wing-jul");
    await click('.moment[data-index="2"]');
    await click(".go-deep");await screen(3);await mode("selected");
    assert.match(await d(".r-title").first().textContent(),/כיתות חוגים/);
    assert.equal(await d(".pt-selected-decision .pt-decision-context").count(),0);
    await freshDetails(schoolCards,d(".u-missing p"));
    assert.match(await d(".u-analysis .u-study:visible h4").textContent(),/נספרו פעמיים/);
    await inside('.u-study:visible .u-observation .u-cite');
    await pdf("#panel",8);await close();
    await inside('.u-switch [data-index="1"]');
    assert.match(await d(".u-study:visible .u-conclusion").textContent(),/היתר/);
    assert.equal(await d("#narrative-timeline-detail").getAttribute("data-episode-id"),school);
    if(mobile){
      await inside('[data-section="discovery"]');await d("#layout-compact-drawer").waitFor();
      await d(".layoutDiscovery").waitFor();
      await drawerClose();
      await inside(".r-mobile-questions");await get("#story .tile").first().waitFor();
      assert.equal(new URL(p.url()).searchParams.get("browse"),"questions");
      await click(".tab.selected .tab-close");await screen(3);
      assert.equal(await d("#narrative-timeline-detail").getAttribute("data-episode-id"),school);
    }else{
      for(const id of ["discovery","reading"]){
        const toggle=d("#narrative-toggle-"+id);
        await toggle.click();assert.equal(await toggle.getAttribute("aria-expanded"),"false");
        await toggle.click();assert.equal(await toggle.getAttribute("aria-expanded"),"true");
      }
      await inside('summary[title="שאלות על ההחלטה"]');await inside("details[open] .pt-question:visible");
      await d("#pt-dialog[open]").waitFor();
      const nestedTitle=await d("#pt-dialog-title").textContent();
      assert.equal(await d("#pt-dialog .rq-overview > .rq-overview").count(),0);
      const nested=await share(/עיון מעמיק/);
      assert.ok(nested.payload.includes(nestedTitle));
      assert.ok(nested.url.searchParams.has("question"));
      await unshare();
      await click("#top .discover");
      assert.equal(await get("#connections-title").textContent(),nestedTitle);
      await click("#connections [data-do=dismiss-connections]");
      await p.keyboard.press("Escape");await d("#pt-dialog[open]").waitFor({state:"hidden"});
    }
    await inside('.r-open-map:visible');
    await inside(mobile?".rm-open-decision:visible":".rm-return:visible");
    await inside('.r-progress');await mode("progress");
    await inside('.r-related');await mode("native");
    await inside('.pt-selected-mode');await mode("selected");
    assert.equal(await d(".u-analysis").count(),1);
    assert.equal(await d(".u-switch [aria-pressed=true]").innerText(),"היתר");
    if(mobile)await inside("#layout-decision-sources");
    await inside(".u-read");await pdf("#panel",14);await screen(3);
    await click('#panel [data-do="next"]');await pdf("#panel",15);
    await click('#panel [data-do="prev"]');await pdf("#panel",14);await close();
    if(mobile&&await d("#layout-compact-drawer").isVisible())await drawerClose();
    await inside(".r-progress");await mode("progress");
    await p.goBack();await screen(2);await p.goForward();await screen(3);
    await mode("progress");await inside(".pt-selected-mode");await mode("selected");
    assert.equal(await get(".tab").count(),tabs);
    step="optional account";
    await click("#top .account");await get("#identity[open] input[type=email]").waitFor();
    await click("#identity .switch");
    assert.equal(await get("#identity input[type=password]").getAttribute("minlength"),"15");
    await click("#identity .switch");
    await get("#identity input[type=email]").fill("test@example.org");
    await get("#identity input[type=password]").fill("bad");
    await click("#identity .solid");await get("#identity [role=alert]:not(:empty)").waitFor();
    await get("#identity input[type=password]").fill("a browser fixture only");
    await click("#identity .solid");await get('#top .account[aria-label="החשבון שלי"]').waitFor();
    await depth(1);await screen(1);await depth(2);
    await get('#top .account[aria-label="החשבון שלי"]').waitFor();
    await click("#top .account");await click("#identity .logout");
    await get('#top .account[aria-label="כניסה"]').waitFor();
    await depth(3);await screen(3);await mode("selected");

    step="catalogue search";
    const field=get("#top input");
    await field.fill("דרכי נעם");
    assert.equal(await get("#top .counter").textContent(),total);
    const n=await get("#top .choice").count();
    await click('[data-do="more-hits"]');assert.ok(await get("#top .choice").count()>n);
    await click('#top [data-key="project:katzrin/noam"]');await screen(2);
    assert.equal(asks.length,0);
    // The school-wide project is separate from the wing permit.
    await click('.stage-nav button:first-child');
    await get(".moment").filter({hasText:"23.07.2023"}).click();
    await depth(3);await screen(3);
    assert.match(await d('#evidence .part[open] summary').first().textContent(),/23.07.2023/);
    await pdf("#preview-body",8);
    await depth(1);await p.reload({waitUntil:"domcontentloaded"});
    await get(".brief").waitFor();await screen(1);
    await click(".tab.selected .tab-close");await screen(3);await mode("selected");
    step="ask scope and guest limit";
    await get("#top select.scoped").selectOption("here");
    await field.fill("שאלת בדיקה בלי תשובה מתוך ההחלטה");await field.press("Enter");
    await get(".ask-state").filter({hasText:"לא נמצא"}).waitFor();
    assert.equal(asks.at(-1).record,school);
    await click('[data-do="previous"]');await depth(1);
    await get("#top select.scoped").selectOption("city");
    await field.fill("שאלת בדיקה למכסת אורח");await field.press("Enter");
    await get(".ask-state").filter({hasText:"מכסת"}).waitFor();await screen(1);
    assert.equal(await get("[data-do=account]").count(),0);
    assert.equal(asks.at(-1).scope,"city");
    const searchShare=await share(/חיפוש במקורות/);
    assert.ok(!searchShare.url&&!searchShare.payload.includes("שאלת בדיקה"));
    await unshare();
    assert.ok(!await p.evaluate(()=>JSON.stringify([sessionStorage,localStorage]).includes("שאלת בדיקה")));
    await click('[data-do="previous"]');await screen(1);
    step="discovery, question context and evidence comparisons";
    const question="?question=katzrin%2Fnoam-wing%3Areadiness";
    await goto(question);await screen(1);
    await click("#top .discover");
    const similar=await get("#connections .jump").evaluateAll(bs=>bs.map(b=>b.dataset.key));
    assert.ok(similar.includes("question:katzrin/noam-wing:area"));
    assert.ok(similar.every(k=>k.startsWith("question:katzrin/noam-wing:")&&!k.endsWith(":readiness")));
    await click("#connections [data-do=dismiss-connections]");
    const summary=await share(/בקצרה/);
    assert.match(summary.payload,/דרכי נעם/);
    assert.match(summary.payload,/עמ׳ 14/);
    assert.equal(summary.url.searchParams.has("layer"),false);
    await click("#share .send");
    assert.equal(await p.evaluate(()=>window.shared),"image/png");
    if(!mobile){
      const download=p.waitForEvent("download");
      await click("#share .download");
      const file=await download;
      const png=readFileSync(await file.path());
      assert.equal(png.toString("ascii",1,4),"PNG");
      assert.equal(png.readUInt32BE(16),1080);
      await file.delete();
    }
    await unshare();
    await depth(2);await screen(2);
    assert.equal(await get(".moment").count(),4);
    assert.equal(await get(".link-note").count(),2);
    assert.equal(await get(".connections .jump,.overview .chapter-row").count(),0);
    const key="question:katzrin/noam-wing:area";
    const originalTabs=await get(".tab").count();
    await click("#top .discover");
    assert.equal(await get("#connections .jump").first().getAttribute("data-key"),"project:katzrin/noam-wing");
    assert.equal(await get("#connections [data-key^='question:']").count(),0);
    assert.ok(await get('#connections [data-key="record:intake-kz-noam-wing-jul"]').count());
    assert.equal(await get('#connections [data-key="finance:gamla"]').count(),0);
    await click("#connections [data-do=dismiss-connections]");
    await depth(3);await screen(3);
    assert.equal(await d(".u-switch button").count(),6);
    assert.equal(await d(".u-study:visible").count(),1);
    assert.equal(await d(".u-switch [aria-pressed=true]").getAttribute("aria-controls"),
      await d(".u-study:visible").getAttribute("id"));
    const palette=el=>["--canvas","--paper","--surface","--ink","--brand"].map(k=>getComputedStyle(el).getPropertyValue(k).trim());
    assert.deepEqual(await d("#rag-dashboard").evaluate(palette),await get("body").evaluate(palette));
    await inside(".u-study:visible [data-doc='doc-041cbc893c1517c0db7c']");
    if(mobile){
      await get("#panel .text-source").filter({hasText:/נותרו 5 מתוך 32/}).waitFor();
      await close();
    }else await d("#preview-body .text-source").filter({hasText:/נותרו 5 מתוך 32/}).waitFor();
    await inside('.u-switch [data-index="2"]');
    assert.match(await d(".u-study:visible").innerText(),/1,318.12/);
    assert.match(await d(".u-study:visible .u-missing").innerText(),/טבלת השטחים/);
    await pdf("#preview-body",6);
    assert.equal(await d(".u-study:visible [aria-current=page]").getAttribute("data-doc"),"doc-6d8d879ff6ca04aac527");
    await inside(".u-study:visible [data-doc='doc-f315e4bad4a1d4689097']");
    await pdf(mobile?"#panel":"#preview-body",6);
    if(mobile)await close();
    assert.equal(await get(".tab").count(),originalTabs);
    await click("#top .discover");
    assert.match(await get("#connections .connection-focus").textContent(),/382/);
    assert.equal(await get("#connections .source-jump").count(),3);
    assert.equal(await get('#connections [data-key="project:katzrin/noam-wing"]').count(),0);
    await click("#connections [data-do=dismiss-connections]");
    const study=await share(/382/);
    assert.equal(study.url.searchParams.get("layer"),"3");
    assert.equal(study.url.searchParams.get("study"),"3");
    assert.match(study.payload,/טבלת השטחים/);
    assert.match(study.payload,/עיון מעמיק/);
    await unshare();
    await click("#top .discover");
    await click(`#connections [data-key="${key}"]`);await screen(1);
    assert.equal(new URL(p.url()).searchParams.get("question"),"katzrin/noam-wing:area");
    assert.match(await get(".facts .what").innerText(),/1,318.12/);
    assert.match(await get(".facts .when").innerText(),/12.01.2026/);
    assert.doesNotMatch(await get(".facts").innerText(),/03.11.2026|היתר חתום|למי זה נוגע/);
    assert.equal(await get(".quick-source").getAttribute("data-page"),"6");
    const areaCard=await share(/1,128.84/);
    assert.doesNotMatch(areaCard.payload,/היתר חתום/);
    await unshare();
    await depth(2);await screen(2);
    assert.match(await selected.innerText(),/12.01.2026/);
    const areaTimeline=await share(/12.01.2026/);
    assert.match(areaTimeline.payload,/1,128.84/);
    await unshare();
    await depth(3);await screen(3);
    assert.equal(await d(".u-switch [aria-pressed=true]").innerText(),"שטח");
    await click(".tab.selected .tab-close");await screen(3);
    assert.equal(await d(".u-switch [aria-pressed=true]").innerText(),"שטח");
    assert.equal(new URL(p.url()).searchParams.get("question"),"katzrin/noam-wing:readiness");
    await depth(2);await p.goBack();await screen(3);
    assert.match(await d(".u-study:visible h4").innerText(),/382/);
    await goto(study.url.search);await screen(3);
    assert.match(await d(".u-study:visible h4").innerText(),/382/);
    await goto(july.url.search);await screen(2);
    assert.match(await selected.textContent(),/27.07.2026/);
    await goto(docShare.url.search);await pdf("#panel",14);await close();
    await goto("?insight=schools&layer=3");await screen(3);
    await inside('.u-switch [data-index="2"]');
    assert.match(await d(".u-study:visible .u-conclusion").innerText(),/82.23/);
    await pdf("#preview-body",25);
    await inside(".u-study:visible [data-page='1']");await pdf(mobile?"#panel":"#preview-body",1);
    if(mobile)await close();
    await goto("?question=katzrin%2Ftax%3Athresholds&layer=3");await screen(3);
    await inside(".u-overlap summary");
    assert.ok(await d(".u-overlap .u-observation").count()>1);
    assert.equal(await d(".u-studies").count(),0);

    step="cards follow the individual question or decision";
    await goto("?question=katzrin%2Fnoam-wing%3Acampus");await screen(1);
    assert.match(await get(".facts .what").innerText(),/חלקה 103.*חלקה 605/);
    assert.equal(await get('.facts .what bdi[dir="ltr"]').filter({hasText:"301_1"}).count(),1);
    assert.doesNotMatch(await get(".facts").innerText(),/היתר חתום|1,318.12|למי זה נוגע/);
    assert.equal(await get(".quick-source").getAttribute("data-page"),"14");
    await goto("?record=intake-kz-noam-wing-jan");await screen(1);
    assert.match(await get(".facts .what").innerText(),/בינואר/);
    assert.doesNotMatch(await get(".facts").innerText(),/27 מתוך 32|כיתות חוגים/);
    await freshDetails(schoolCards,get(".facts .who dd,.facts .gap dd"));
    await goto("?project=katzrin%2Fnoam-wing&layer=1");await screen(1);
    assert.match(await get(".facts .who").innerText(),/תלמידי דרכי נעם/);
    const projectCards=await residentCards();
    await depth(2);await screen(2);await freshDetails(projectCards);
    assert.match(await get(".read-note.help").last().innerText(),/תעודת גמר/);
    await goto("?question=katzrin%2Fshelter-funding%3Aspending");await screen(1);
    assert.match(await get(".facts .what").innerText(),/לשיפוץ מקלטים/);
    await goto("?question=katzrin%2Fshelter-funding%3Amaintenance");await screen(1);
    assert.match(await get(".facts .what").innerText(),/אחזקת מקלטים/);
    await goto("?record=intake-kz-jubilee-tax-arrears");await screen(1);
    assert.match(await get(".facts .who").innerText(),/חוב ארנונה/);
    assert.doesNotMatch(await get(".facts").innerText(),/רובע היובל|שכונות חדשות/);
    assert.equal(await get(".quick-source").getAttribute("data-page"),"7");
    await click(".quick-source");await pdf("#panel",7);await close();

    await goto("?question=katzrin%2Fdistrict12-lot-166%3Ahousing-vs-works");await screen(1);
    const limit=await get(".facts .gap dd").innerText();
    await depth(3);await screen(3);
    assert.equal(await d("#evidence .check").count(),0);
    const bounds=d("#evidence .support").filter({hasText:"מגבלות המידע"});
    assert.ok(!await bounds.locator("p").isVisible());
    await bounds.locator("summary").click();
    assert.equal(await bounds.locator("p").innerText(),limit);
    await goto("?question=katzrin%2Ftrade%3Ashift");await screen(1);
    assert.equal(await get(".quick-source").getAttribute("data-key"),"map-question:work");
    await click(".quick-source");await screen(1);
    assert.equal(new URL(p.url()).searchParams.get("map-question"),"work");

    step="plain questions at each depth";
    await goto("?record=intake-kz-licensing-6151-2-2026");await screen(1);
    assert.deepEqual(await headings(get(".facts .who dt,.facts .gap dt")),labels);
    assert.match(await get(".facts .who").innerText(),/מגרש 516/);
    assert.match(await get(".facts .gap").innerText(),/מתי הדירות יהיו מוכנות/);
    assert.doesNotMatch(await get(".brief-body").innerText(),/ביחס להחלטה|היתר 5977|6151-2\/2026/);
    const lotCards=await residentCards();
    await searchSuggestions();
    await depth(2);await screen(2);
    await freshDetails(lotCards);
    assert.deepEqual(await headings(get(".moment-copy .read-note h3")),["מה ידוע על ההיתר?"]);
    assert.match(await get(".moment-copy .read-note p").innerText(),/6151-2\/2026.*הרצפה הראשונה/);
    await click(".moment-copy .read-note [data-do=source]");
    await get("#panel .text-source").filter({hasText:/5977/}).waitFor();await close();
    await searchSuggestions();
    await depth(3);await screen(3);
    assert.deepEqual(await headings(d(".pt-selected-decision .u-note h3")),["איך אפשר לבדוק?"]);
    assert.equal(await d(".pt-selected-decision .u-note h3 svg").count(),1);
    assert.equal(await d(".pt-selected-decision .u-note p").count(),0);
    await inside(".pt-selected-decision .u-note .u-cite:last-child");await pdf("#panel",20);await close();
    assert.match(await d(".pt-selected-decision .pt-decision-summary small").innerText(),/ההיתר לבדו/);
    assert.match(await d(".pt-selected-decision .u-note .u-cite").first().innerText(),/היתר 5977/);
    await searchSuggestions();

    step="decision before supporting comparisons";
    await goto("?record=intake-kz-licensing-6230-2-2026&layer=3");await screen(3);
    assert.ok(await d(".pt-selected-decision .pt-decision-context").evaluate(el=>
      el.nextElementSibling?.matches(".u-analysis")));
    assert.ok(await d(".pt-decision-summary").first().isVisible());
    assert.match(await d(".pt-selected-decision .pt-decision-context").innerText(),/היתר 5979/);
    assert.doesNotMatch(await d(".pt-selected-decision .pt-decision-context").innerText(),/למי זה נוגע/);
    await inside(".pt-decision-context .u-cite");
    await get("#panel .text-source").filter({hasText:/5979/}).waitFor();await close();

    step="publications and map layers";
    await goto("?map-question=compare");await screen(1);
    assert.equal((await get(".quick-source").innerText()).trim(),"מקורות המידע");
    await click(".quick-source");await screen(1);
    const sources="#info-body .references";
    const publication=sources+" > .reference a";
    assert.deepEqual(await get(publication).evaluateAll(as=>as.map(a=>a.hostname)),["www.gov.il","katsrin.co.il"]);
    assert.equal(await get(sources+" .map-data a:visible").count(),0);
    await click(sources+" summary");
    assert.deepEqual(await get(sources+" .map-data a").evaluateAll(as=>as.map(a=>new URL(a.href).searchParams.get("lay"))),["22","17"]);
    await close();
    await goto("?map-question=kindergartens");
    assert.equal((await get(".quick-source").innerText()).trim(),"נתוני המפה");
    await click(".quick-source");await screen(1);
    assert.equal(await get(publication).count(),0);
    assert.match(await get(sources).innerText(),/משרד החינוך.*גני ילדים/);
    assert.match(await get(sources+" .map-data a").first().innerText(),/GovMap/);
    await close();
    await goto("?map-question=eitan-shop-center");await click(".quick-source");
    const files=await get(publication).evaluateAll(as=>as.map(a=>a.href));
    assert.deepEqual(files,["1706012043.5630","1711544348.8464"].map(id=>"https://katsrin.com/uploads/n/"+id+".pdf"));
    await close();
    await depth(3);await screen(3);
    assert.deepEqual(await d("#evidence .references > .reference a").evaluateAll(as=>as.map(a=>a.href)),files);
    assert.equal(await d('#evidence a[href*="govmap.gov.il"]:not(.map-data a)').count(),0);

    step="published primary evidence";
    await goto("?map-question=kz-core-education");
    assert.equal(await get(".quick-source").getAttribute("data-page"),"16");
    await depth(3);await pdf("#preview-body",16);await screen(3);
    await inside("#evidence .finding [data-do=source]");
    await pdf(mobile?"#panel":"#preview-body",7);
    if(mobile)await close();
    await goto("?question=katzrin%2Fsenior-day-centre%3Aservice");
    assert.match(await get(".facts .who").innerText(),/ותיקים/);
    assert.match(await get(".facts .gap").innerText(),/שירותים חברתיים/);
    const seniors=await residentCards();
    await click("#top .discover");
    assert.equal(await get('#connections [data-key*="batra-housing"]').count(),0);
    assert.ok(await get('#connections [data-key*="senior-day-centre:operator"]').count());
    await click("#connections [data-do=dismiss-connections]");
    await depth(2);
    await click("#top .discover");
    assert.ok(await get('#connections [data-key="insight:seniors"]').count());
    assert.equal(await get('#connections [data-key="insight:schools"]').count(),0);
    await click("#connections [data-do=dismiss-connections]");
    await depth(3);await pdf("#preview-body",1);
    await freshDetails(seniors,d(".u-missing p"));
    await inside('.u-switch [data-index="1"]');
    assert.match(await d(".u-study:visible").innerText(),/2 בדצמבר 2026/);
    await inside('.u-study:visible [data-page="6"]');await pdf(mobile?"#panel":"#preview-body",6);
    if(mobile)await close();
    step="map tools";
    await goto("?map-question=bus-hours");
    await click("#top .discover");
    assert.ok(await get('#connections [data-key="map-question:work"]').isVisible());
    assert.equal(await get('#connections [data-key^="project:"]').count(),0);
    await click("#connections [data-do=dismiss-connections]");
    if(mobile)await click(".map-link");
    await rendered("#map");
    assert.equal(await get("#location:visible,#map-modes:visible,#quick-layers:visible").count(),0);
    assert.ok(await get("#map-warning").isVisible());
    assert.ok(await get("#map").isVisible());
    await goto("?record=intake-kz-licensing-6153-2-2026");
    if(mobile)await click(".map-link");
    await rendered("#map");assert.match(await get("#limits").innerText(),/מגרש 514/);
    assert.equal(await get("#layer-count").textContent(),"3");
    assert.equal(await get("#location:visible,#map-modes:visible").count(),0);
    assert.equal(await get("#map-actions button").count(),3);
    await click("#map-info");await get("#info-body").waitFor();await screen(1);
    await share(/מידע על המפה/,"#info-body .share");await unshare();await close();
    if(mobile)await click("#expand");
    step="discovery, related data and text sources";
    await click("#top .discover");await click("#connections .all-topics");await screen(2);
    assert.ok(await get(".discover-head .town").isVisible());
    await share(/מה קורה בקצרין/);await unshare();
    assert.equal(await get(".news-grid .news").count(),2);
    assert.match(await get(".featured h2").innerText(),/שאלה אחת, כמה החלטות/);
    assert.deepEqual(await get(".featured .tile small").allTextContents(),["3 החלטות קשורות","3 החלטות קשורות","5 החלטות קשורות"]);
    await click('#story [data-key="insight:seniors"]');await screen(2);
    assert.deepEqual(await get("#story .measure>bdi").allTextContents(),["324","362","374","406"]);
    assert.ok(await get(".measure").evaluateAll(rows=>{
      const track=el=>el.querySelector("i").getBoundingClientRect();
      const first=track(rows[0]);
      return rows.every(row=>{
        const label=row.querySelector("span");
        return Math.abs(track(row).width-first.width)<1&&Math.abs(track(row).left-first.left)<1&&
          label.clientHeight<=parseFloat(getComputedStyle(label).lineHeight)+1;
      });
    }));
    await depth(1);await screen(1);assert.ok(await get(".meaning").isVisible());
    assert.deepEqual(await headings(get(".facts .who dt,.facts .gap dt,.meaning h2")),
      ["למי זה נוגע?","מה עדיין פתוח?","למה זה חשוב?"]);
    const family=await share(/למה זה חשוב\?/);
    assert.match(family.payload,/למי זה נוגע\?/);await unshare();
    await depth(3);await screen(3);
    if(mobile){
      await inside(".u-subject-tools [data-do=evidence]");
      assert.match(await d("#layout-drawer-subject").innerText(),/מרכז היום/);
    }
    await d(".find-text input").fill("סיעוד");await d(".text-source .found").first().waitFor();
    assert.match(await p.title(),/מרכז היום/);
    if(mobile)await drawerClose();
    await click("#top .add-tab");await screen(1);await rendered("#near-map");
    assert.ok(await get("#reader-home:not(.picked)").isVisible());
    assert.equal(await get("#top input").inputValue(),"");
    assert.equal(await get("#browse").isVisible(),false);
    await click("#top .discover");await screen(2);
    for(const kind of ["finance","officials","projects"]){
      await section(kind);
      const tile=get("#story .tile").last();
      await tile.scrollIntoViewIfNeeded();
      const y=await get("#story").evaluate(n=>n.scrollTop);
      await tile.click();await screen(2);
      await depth(3);await screen(3);assert.ok(await d("#evidence .reference").count());
      await click(".tab.selected .tab-close");
      assert.equal(new URL(p.url()).searchParams.get("browse"),kind);
      assert.ok(Math.abs(await get("#story").evaluate(n=>n.scrollTop)-y)<=2);
    }
    step="following";
    for(const category of ["topics","areas"]){
      await section(category);
      await click("#story .dir-pick");await click(".directory-tools .save");await screen(2);
    }
    await click("#top .watches");await screen(1);
    assert.equal(await get(".tracked-item").count(),3);
    await p.reload({waitUntil:"domcontentloaded"});await get(".tracked-item").first().waitFor();
    assert.equal(await get(".tracked-item").count(),3);
    await click(".tracked-item .save");assert.equal(await get(".tracked-item").count(),2);
    await click(`.tracked-item [data-key="record:${school}"]`);await screen(1);
    await goto("?council-question=katzrin%2Fmunicipal-audit&layer=3");
    assert.match(await d("#evidence").innerText(),/שאלה פתוחה/);
    await screen(3);
    step="financial comparison";
    await goto("?insight=finance&layer=2");await screen(2);
    assert.ok(await get(".chapter table").first().evaluate(table=>
      [...table.querySelectorAll("tbody bdi")].every(value=>value.getClientRects().length===1)));
    assert.deepEqual(errors,[]);
    console.log(engine.name(),width,height,"passed",before);
  }catch(e){
    console.error(engine.name(),width,step,p.url(),errors);throw e;
  }finally{await browser.close();}
}
(async()=>{
  for(const file of ["index.html","unified.css","app.js","catalog.js","layers.js","directory.js","account.js","questions.js","context.js","context.css","desk.js","desk.css","research.js","studies.js","share.js",
    "resident.css","nearby.js","map.js","sources.js","broad.js"]){
    const res=await fetch(base+(file==="index.html"?"":file));
    assert.equal(res.status,200);
    const shared=["resident.css","nearby.js","map.js","sources.js","broad.js"].includes(file);
    assert.ok(await res.text()===readFileSync(join(__dirname,shared?"../municipal_resident":"",file),"utf8"),file);
  }
  await check(chromium,1376,832);
  await check(webkit,390,844);
  await check(webkit,320,640);
})().catch(e=>{console.error(e);process.exitCode=1;});
