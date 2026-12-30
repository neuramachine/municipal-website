// Run with NODE_PATH="$(npm root -g)" node check.cjs while both local servers are running.
// Only sign-in and generated answers use fixtures. No login, inference or user data is required.
const {chromium,webkit}=require("playwright");
const assert=require("node:assert/strict");
const {readFileSync}=require("node:fs");
const {join}=require("node:path");
const base="http://127.0.0.1:31990/_account/reader/";
const school="intake-kz-noam-wing-nov";

async function check(engine,width,height){
  const mobile=width<=800;
  const browser=await engine.launch();
  const p=await browser.newPage({viewport:{width,height},isMobile:mobile,hasTouch:mobile,locale:"he-IL"});
  p.setDefaultTimeout(20000);
  const get=s=>p.locator(s);
  const click=async s=>{
    const target=typeof s==="string"?get(s).first():s;
    await target.click();
  };
  const goto=async query=>{
    // Start direct-link scenarios with a separate tab set, after the outgoing page saves its views.
    if(p.url().startsWith(base))await p.evaluate(()=>{
      window.addEventListener("pagehide",()=>sessionStorage.removeItem("unified.views.1"),{once:true});
    });
    await p.goto(base+query,{waitUntil:"domcontentloaded"});
    await get(".search-field textarea:visible").first().waitFor();
  };
  const section=async id=>{
    const shortcut=get(`#browse [data-do="${id}"]`);
    if(await shortcut.isVisible())await shortcut.click();
    else await get(".section-picker select").selectOption(id);
  };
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
      assert.equal(await d('a[target="_blank"]').filter({hasText:"↗"}).count(),0);
      assert.equal(await d(".SearchHeader:visible").count(),0);
      assert.ok(await d(".mainCivicWorkspace").isVisible());
      assert.deepEqual(await d("html,.u-case,.u-study,.u-switch,.u-observation,.u-sources,.u-sources .toolbar")
        .evaluateAll(nodes=>nodes.filter(el=>el.clientWidth&&el.scrollWidth>el.clientWidth+2)
          .map(el=>el.className||el.tagName)),[],p.url());
    }
    if(await get(".brief:visible").count()){
      assert.equal(await get(".brief [data-do=proof],.brief [data-depth='3']").count(),0);
      assert.doesNotMatch(await get(".brief .actions").innerText(),/עיון מעמיק/);
    }
    assert.equal(await get(".saved-text,.text-source,.saved-copy").count(),0);
    if(await get(".overview:visible").count()){
      assert.ok(await get("#depth .map-link").isVisible());
      assert.ok(await get("#geo").isHidden());
      assert.ok(await get(".overview").evaluate(el=>{
        const {height}=el.getBoundingClientRect();
        const article=el.querySelector(".article-body"),footer=el.querySelector(".overview-sources");
        return height+1>=el.parentElement.clientHeight&&
          (!footer.clientHeight||footer.getBoundingClientRect().top>=article.getBoundingClientRect().bottom-1);
      }),"overview should fill the sheet and keep its footer below the content");
      const next=get("#depth [data-do=proof],.overview [data-do=proof]");
      assert.equal(await next.count(),1);
      assert.equal(await next.innerText(),"לעיון מעמיק");
    }
    assert.equal(await get(".tools .account").count(),1);
    assert.ok(await get("#top .share").isVisible());
    assert.ok(await get("#top .tools").evaluate(el=>Math.abs(el.getBoundingClientRect().top-
      document.querySelector("#top .logo").getBoundingClientRect().top)<10),"toolbar wrapped");
    assert.deepEqual(await p.evaluate(()=>{
      const bad=[...document.querySelectorAll("html,#top,#depth,#page,#story,#near-tools,#browse,.strip,#top .tab,.crumbs,.brief,.brief-body,"+
        ".listing,.directory-head,.list-filter,.discover-head,.discovery-body,.featured .tile,.news-grid,.news .choice,.feature,.chapter,.moment-copy,.item-actions,dialog[open],"+
        "#info-body,.follow-center,.watch-signin,.tracked-item,.place-notes,.near-item[open],.result-types,.site,.info-heading,.references,.file-links,.search-field")]
        .filter(el=>el.clientWidth&&el.scrollWidth>el.clientWidth+2).map(el=>el.id||el.className||el.tagName);
      // A long tab title can ellipsize, but both controls must stay clear.
      for(const tab of document.querySelectorAll("#top .tab")){
        if(!tab.clientWidth)continue;
        const rect=s=>tab.querySelector(s).getBoundingClientRect();
        const icon=rect(".tab-icon"),label=rect("span"),close=tab.querySelector(".tab-close")?.getBoundingClientRect();
        if(!label.width||close?.right>label.left+1||icon.width&&label.right>icon.left+1)bad.push("tab overlap");
      }
      if(document.querySelector(".turn-page,.list-pages"))bad.push("unexpected pagination");
      const sheet=document.querySelector("#page.explore #story");
      if(sheet&&sheet.scrollHeight>sheet.clientHeight+1)bad.push("content scroll");
      const bounds=document.querySelector(".listing")?.getBoundingClientRect();
      for(const card of document.querySelectorAll(".listing button")){
        const box=card.getBoundingClientRect();
        if(box.bottom>bounds.top+1&&box.top<bounds.bottom-1&&(box.top<bounds.top-1||box.bottom>bounds.bottom+1))
          bad.push("partial row "+card.dataset.key);
        if(card.scrollHeight>card.clientHeight+1||card.scrollWidth>card.clientWidth+1||
          [...card.children].some(el=>el.getClientRects().length&&el.getBoundingClientRect().bottom>box.bottom-2))bad.push("content outside "+card.dataset.key);
      }
      const add=document.querySelector("#top .strip .add-tab")?.getBoundingClientRect();
      if(add){
        const tabs=[...document.querySelectorAll("#top .tab")].filter(t=>t.clientWidth);
        const left=tabs.at(-1).getBoundingClientRect();
        if(add.left<0||add.right>left.left||left.left-add.right>8||add.top>=left.bottom)bad.push("misplaced add button");
      }
      const active=document.querySelector(".strip .selected")?.getBoundingClientRect();
      if(active&&(active.left< -1||active.right>innerWidth+1))bad.push("active tab off screen");
      if(document.scrollingElement.scrollHeight>innerHeight+1||scrollY!==0)bad.push("page scroll");
      return bad;
    }),[],p.url());
    if(await get("#panel").isVisible()){
      assert.equal(await get("#panel .tools,#panel .strip,#panel .account,#panel .save").count(),0);
      assert.ok(await get("#modal-top textarea").isVisible());
      assert.ok(await get("#modal-top .close").isVisible());
    }
    const root=await get("#panel").isVisible()?"#modal-top":"#top";
    assert.equal(await get(".search-field:visible").count(),1);
    const scoped=await get(root+" [data-clear-area]").isVisible();
    assert.equal(await get(root+" textarea").getAttribute("placeholder"),scoped?"מה תרצו לדעת כאן?":"מה תרצו לדעת?");
    assert.equal(await get(root+" .search-field button[type=submit]").count(),1);
    const city=get("#top .site-name .city");
    assert.equal(await city.textContent(),"קצרין");
    assert.equal(await city.evaluate(el=>el.matches(":enabled,[tabindex]")),false);
    assert.equal(await get("#top .search select").count(),0);
    assert.equal(await get('#modal-top .search select,a[target="_blank"]:has-text("↗")').count(),0);
    assert.equal(await get("#top .bar .add-tab,#browse [data-do=discover],#browse option[value=discover]").count(),0);
    if(n===3)assert.equal(await get("#top .strip,#top .tab,#top .add-tab").count(),0);
    else{
      assert.ok(await get("#top .strip .add-tab").isVisible());
      assert.equal(await get("#top .add-tab").innerText(),"");
      const tabCount=await get("#top .strip .tab").count();
      assert.ok(tabCount>=1);
      assert.equal(await get("#top .tab-close").count(),tabCount===1?0:tabCount);
      assert.ok(await get("#top .tab.selected").isVisible());
      assert.equal(await get("#top .tab .tab-icon").count(),tabCount);
    }
  };
  async function searchSuggestions(root="#top"){
    const input=get(root+" .search textarea");
    await input.click();
    const results=get(root+" .suggestions");
    assert.ok(await results.isHidden());
    assert.equal(await results.locator("[data-command],[data-do=command],[data-do=map],[data-do=proof],[data-do=wider]").count(),0);
    await input.fill("דרכי נעם");
    const scope=results.locator("[data-do=scope]");
    const widen=await scope.count()&&(await scope.innerText()).includes("מעבר לכל היישוב");
    if(widen)await scope.click();
    await results.locator(".choice").first().waitFor();
    assert.equal(await results.locator("[data-command]").count(),0);
    if(widen)await scope.click();
    await input.press("Escape");assert.ok(await results.isHidden());
    await input.fill("");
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
  const publisher=async(link,url)=>{
    await link.waitFor({state:"attached"});
    assert.equal(await link.getAttribute("href"),url);
    assert.equal(await link.getAttribute("target"),"_blank");
    assert.match(await link.getAttribute("rel"),/noopener/);
  };
  const directSource=async(root,url)=>{
    const box=(root==="#preview-body"?d:get)(root);
    await publisher(box.locator(".direct-source .file-links a"),url);
    assert.equal(await box.locator(".preview,.page-image,.toolbar,.source-caption").count(),0);
    assert.equal(await box.locator(".text-source,.saved-text,.quotes,iframe,a[download],a[href*='corpus-source']").count(),0);
    assert.doesNotMatch(await box.innerText(),/לטקסט השמור|[a-f0-9]{64}/);
  };
  const close=async()=>{await click("#modal-top .close");await get("#panel").waitFor({state:"hidden"});};
  const errors=[],asks=[],accounts=[];
  p.on("pageerror",e=>errors.push(e.message));
  p.on("request",r=>{if(r.url().includes("/_account/")&&!r.url().startsWith(base))accounts.push(r.url());});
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
    return body.scope==="decision"||body.scope==="context"?route.fulfill({json:{status:"insufficient_evidence",results:[]}}):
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
  const mapInExport=async()=>{
    // Check real map pixels, independent of the PNG caption or file size.
    const pixels=await get("#share img").evaluate(img=>{
      const canvas=document.createElement("canvas");
      canvas.width=img.naturalWidth;canvas.height=img.naturalHeight;
      const ctx=canvas.getContext("2d");ctx.drawImage(img,0,0);
      const data=ctx.getImageData(0,0,canvas.width,canvas.height).data;
      let n=0;
      for(let i=0;i<data.length;i+=4)if(data[i]===241&&data[i+1]===239&&data[i+2]===232)n++;
      return n;
    });
    assert.ok(pixels>1000,"missing local map in shared image");
  };
  let step="";
  try{
    step="nearby";
    await goto("");await rendered("#near-map");await screen(1);
    assert.equal(await get("#top textarea").getAttribute("placeholder"),"מה תרצו לדעת?");
    assert.equal(await get("#top .tab").count(),1);
    assert.equal(await get("#top .tab").innerText(),"בסביבה שלי");
    assert.doesNotMatch(await get("#near-tools").innerText(),/בסביבה שלי/);
    assert.match(await get("#near-hint").innerText(),/בחרו נקודה/);
    assert.equal(await get("#browse").isVisible(),false);
    assert.equal(await get("#depth").isVisible(),false);
    assert.ok(accounts.length>0&&accounts.every(url=>new URL(url).pathname==="/_account/session"));
    const counts=async()=>{
      await get("#near-results:not([aria-busy]) .result-types").waitFor({state:"attached"});
      if(await get(".all-nearby:not([open])").count())await click(".all-nearby summary");
      await get(".result-types [data-near=filter]").first().waitFor();
      return (await get(".result-types b").allTextContents()).map(Number);
    };
    const frame=get("#near-map");
    const map=await frame.boundingBox();
    assert.ok(map.width>=width*(mobile?0.9:0.62)&&map.height>=height*.47);
    assert.ok(await get("#near-latest").isVisible());
    assert.equal(await get("#near-latest h2").innerText(),"מה כדאי לדעת בקצרין?");
    assert.equal(await get("#near-latest .choice:visible").count(),mobile?1:3);
    const search=get("#top textarea");
    await search.fill("יובל");
    await get('.suggestions [data-do="find-zone"][data-key="zone-24424"]').waitFor();
    assert.deepEqual(await get(".suggestions .line .choice").evaluateAll(items=>items.map(item=>item.dataset.key)),
      ["question:katzrin/yovel-daycare:opening","question:katzrin/yovel-daycare:money"]);
    assert.doesNotMatch(await get(".suggestions").innerText(),/ארנונה|מגרש|תוצאות במאגר/);
    await search.fill("");await search.blur();
    assert.equal(await frame.evaluate(el=>{
      const {bounds}=el.readerGeography.local_map.municipality_area.geometry;
      const fit=el.contentWindow.MunicipalMapFocus.fittedLevel({bounds},el.clientWidth,el.clientHeight,true);
      return el.contentWindow.municipalMapState.level-fit;
    }),1,"open one zoom step closer than the full municipal boundary");
    assert.equal(await get("#near-figure>button").count(),0);
    assert.ok(await get("#near-actions #near-imagery").isHidden(),"no aerial imagery on the local provider");
    await click("#near-expand");
    assert.ok((await frame.boundingBox()).height>map.height);
    await click("#near-expand");
    await click("#near-actions #near-info");await get("#info-body a[download]").waitFor();await close();
    await rendered("#near-map");
    if(mobile)await frame.tap();else await frame.click();
    const before=await counts();assert.equal(before.length,3);
    const mapDimensions=el=>[el.clientWidth,el.clientHeight];
    const nearbySize=await frame.evaluate(mapDimensions);
    assert.ok(await get("#near-latest").isHidden());
    if(!mobile)assert.deepEqual(await frame.boundingBox(),map,"pinning must not resize or move the map");
    assert.ok(before.every(n=>n>0));
    const selectedGroup=()=>get(".result-types [aria-pressed=true]").getAttribute("data-id");
    assert.equal(await selectedGroup(),"records");
    assert.ok(await get(".near-list [data-marker]").first().isVisible());
    await click(".near-list [data-marker] summary");await screen(1);
    assert.ok(await get(".near-list [open] .site .choice").first().isVisible());
    assert.equal(await get('.near-list .site a[href*="govmap.gov.il"]').count(),0);
    await click(".near-list [data-marker][open] summary");
    assert.equal(await get("#near-options:visible,#near-provider:visible").count(),0);
    const near=await share(/ברדיוס של 500/);
    await mapInExport();
    assert.ok(!near.url&&!near.payload.includes("127.0.0.1"));
    for(const n of before)assert.ok(near.payload.includes(String(n)));
    await unshare();
    await click('.result-types [data-id="places"]');
    await click(".near-list [data-feature] summary");await screen(1);
    await click(".near-list [data-feature][open] summary");
    await get("#radius").selectOption("125");
    const smaller=await counts();
    assert.ok(smaller[0]<before[0]);
    assert.equal(await selectedGroup(),"places");
    await click("#top .add-tab");await screen(1);await rendered("#near-map");
    assert.equal(await get("#top .tab-close").count(),2);
    assert.ok(await get("#reader-home:not(.picked)").isVisible());
    assert.equal(await get("#radius").inputValue(),"500");
    assert.equal(await get("#near-results").isVisible(),false);
    await click(".tab.selected .tab-close");assert.deepEqual(await counts(),smaller);
    assert.equal(await get("#radius").inputValue(),"125");
    await get("#radius").selectOption("500");assert.deepEqual(await counts(),before);
    assert.equal(await selectedGroup(),"places");
    await click('.result-types [data-id="questions"]');await click(".near-list .choice");
    await get(".brief .facts").waitFor();await screen(1);
    assert.equal(await get("#top .tab").count(),1);
    await p.goBack();assert.deepEqual(await counts(),before);
    assert.equal(await selectedGroup(),"questions");
    assert.ok(accounts.length>0&&accounts.every(url=>new URL(url).pathname==="/_account/session"));
    await click('.result-types [data-id="records"]');
    const totals=async()=>{
      await get("#near-results:not([aria-busy]) [data-marker] summary").first().waitFor();
      assert.ok((await get("[data-marker] .number").allTextContents()).every(n=>Number(n)>1),
        "a single place has a pin, never a group of one");
      const counts=await get("[data-marker]").evaluateAll(nodes=>nodes.map(node=>
        [Number(node.querySelector(".number")?.textContent??(node.querySelector("summary>svg:first-child")?1:0)),
          [...new Set([...node.querySelectorAll(".site .choice")].map(c=>c.closest(".site").dataset.place))]]));
      const keys=counts.flatMap(([,places])=>places);
      assert.ok(keys.every(Boolean));
      assert.equal(new Set(keys).size,keys.length,"a place cannot appear in two groups");
      for(const [shown,places] of counts)assert.equal(shown,places.length,"each mapped place counts once");
      return counts;
    };
    const grouped=await totals();
    const parent=get("[data-marker]").filter({has:get("[data-near=zoom]")}).first();
    assert.match(await parent.locator("summary").innerText(),/החלטות ב־/);
    assert.doesNotMatch(await get("#near-results").innerText(),/פריטים/);
    const [original,members]=grouped[Number(await parent.getAttribute("data-marker"))];
    await parent.locator("summary").click();
    await click("[data-marker][open] [data-near=zoom]");await get("[data-near=overview]").waitFor();
    const children=await totals();
    assert.equal(children.reduce((n,[count])=>n+count,0),original);
    assert.deepEqual(children.flatMap(([,places])=>places).sort(),[...members].sort());
    await click("[data-near=overview]");await get("[data-near=overview]").waitFor({state:"detached"});
    assert.deepEqual(await totals(),grouped);
    await click("#near-clear");
    const firstFinding=get("#near-latest .choice").first();
    const findingKey=await firstFinding.getAttribute("data-key");
    assert.equal(findingKey,"question:katzrin/yovel-daycare:opening");
    await firstFinding.click();await screen(1);
    assert.equal("question:"+new URL(p.url()).searchParams.get("question"),findingKey);
    assert.equal(await get("#top .tab").count(),1);

    step="brief and source dialog";
    await goto("?record="+school);await screen(1);
    if(!mobile){
      await rendered("#map");
      const size=await get("#map").evaluate(mapDimensions);
      assert.ok(size.every((n,i)=>Math.abs(n-nearbySize[i])<=1),"keep one map size across Layer 1");
    }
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
      await get("#top textarea").fill(title);
      assert.equal(await get("#top .suggestions .choice").first().getAttribute("data-key"),"record:"+school);
      await get("#top textarea").fill("");await get("#top textarea").press("Escape");
    }
    const familyShare=await share(/למי זה נוגע\?/);
    assert.match(familyShare.payload,/כבר משמשות לחוגים/);
    assert.doesNotMatch(familyShare.payload,/27 מתוך 32|4530/);
    await unshare();
    await click(".item-actions .save");
    assert.equal(await get(".item-actions .save").getAttribute("aria-pressed"),"true");
    const bar=await get("#top .search-field").boundingBox();
    await click(".quick-source");await pdf("#panel",14);await screen(1);
    assert.deepEqual(await get("#modal-top .search-field").boundingBox(),bar);
    const docShare=await share(/עמוד 14/,"#panel .share");
    assert.equal(docShare.url.searchParams.get("page"),"14");
    assert.ok(docShare.url.searchParams.has("source"));
    await unshare();await pdf("#panel",14);
    await searchSuggestions("#modal-top");
    await get("#modal-top textarea").fill("דרכי נעם");
    assert.equal(await get("#modal-top [data-range]").count(),0);
    assert.match(await get("#modal-top .search").getAttribute("data-decision"),/עמוד 14/);
    assert.equal(await get("#panel .counter").count(),0);
    await click('#panel [data-do="more-hits"]');
    const total=await get('#panel .counter[aria-busy="false"]').textContent();
    await get("#modal-top textarea").press("Escape");await close();
    assert.ok(accounts.length>0&&accounts.every(url=>new URL(url).pathname==="/_account/session"));
    step="brief sign-in";
    await click("#top .account");
    await get("#identity[open] #email").waitFor();
    await click("#account-close");
    await get(".brief .facts").waitFor();
    step="guest follow sign-in";
    const briefURL=p.url();
    await click("#top .watches");
    await get("#panel [data-track=login] svg").waitFor();
    await screen(1);
    assert.equal(await get("#notify-email,[data-track=news]").count(),0);
    await click("#panel [data-track=login]");
    await get("#identity[open] #email").waitFor();
    assert.equal(await get("#panel[open]").count(),0);
    assert.match(await get("#account-info").innerText(),/למעקב/);
    await click("#account-close");
    await get("#panel[open] [data-track=bell]").waitFor();
    assert.equal(await get("#panel .tracked-item").count(),1);
    await close();await screen(1);
    assert.equal(p.url(),briefURL);
    step="three depths";
    const tabs=await get("#top .tab").count();
    await click("#top .discover");
    await get("#connections:visible").waitFor();
    assert.equal(await get("#top .tab").count(),tabs);
    assert.match(await get("#connections-title").textContent(),/דרכי נעם/);
    assert.ok(await get("#connections [data-key^='question:']").count());
    assert.equal(await get("#connections [data-do=wider]").count(),0);
    const briefDecisions=await get("#connections [data-key^='record:']").evaluateAll(
      nodes=>nodes.map(node=>node.dataset.key));
    assert.deepEqual(briefDecisions.sort(),[
      "record:intake-kz-gamla-week","record:intake-kz-noam-wing-jan","record:intake-kz-noam-wing-jul"
    ].sort());
    assert.equal(await get('#connections [data-key="record:intake-kz-noam-wing-nov"]').count(),0);
    const briefQuestion=get("#connections [data-key^='question:']").first();
    const questionKey=await briefQuestion.getAttribute("data-key");
    await briefQuestion.click();await screen(1);
    assert.equal("question:"+new URL(p.url()).searchParams.get("question"),questionKey);
    await p.goBack();await screen(1);
    await click(".explain");await screen(2);
    const selected=get('.moment[aria-pressed=true]');
    assert.match(await selected.textContent(),/03.11.2026/);
    step="discovery excludes decisions already on the timeline";
    const protection="intake-kz-noam-wing-jul";
    const reviewed=await p.request.get(new URL("/progress-timeline/reviewed.json",base).href).then(r=>r.json());
    const noRepeatedDecisions=async project=>{
      const stageKeys=new Set(reviewed.records.filter(r=>r.issue===project).map(r=>"record:"+r.id));
      assert.ok(stageKeys.size>0,project);
      const links=await get("#connections [data-key^='record:']").evaluateAll(nodes=>nodes.map(n=>n.dataset.key));
      assert.equal(links.length,new Set(links).size);
      assert.deepEqual(links.filter(key=>stageKeys.has(key)),[]);
      await click("#connections [data-do=dismiss-connections]");
    };
    assert.match(await get(".moments").innerText(),/מיגון בבניין הקיים/);
    await click("#top .discover");
    assert.ok(await get('#connections [data-key="project:katzrin/noam-wing"]').isVisible());
    await noRepeatedDecisions("katzrin/noam-wing");
    step="timeline, sources and decision";
    const overviewSource=get(".overview-sources .tiny");
    assert.equal(await overviewSource.getAttribute("data-page"),"14");
    await overviewSource.click();await pdf("#panel",14);
    await click("#panel [data-do=next]");await pdf("#panel",15);
    await click("#panel [data-do=zoom]");await pdf("#panel",15);
    assert.equal(await get("#panel .page-image.wide").count(),1);
    await close();
    await freshDetails(schoolCards);
    assert.match(await get(".overview .stage-note").innerText(),/27 מתוך 32/);
    const permitURL="https://qatzrin.erpgis.co.il/pub/rtl/VaadaMainPageRishuy?permit=4530-7.2025";
    await publisher(get(".stage-note .story-link"),permitURL);
    await click('.moment[data-index="3"]');await screen(2);
    await publisher(overviewSource,permitURL);
    assert.match(await selected.innerText(),/16.11.2026/);
    await click('.moment[data-index="1"]');
    assert.match(await selected.textContent(),/27.07.2026/);
    assert.match(await get(".overview .stage-note").innerText(),/אין כאן אגף שני/);
    await click(".overview .stage-note [data-do=source]");await pdf("#panel",6);await close();
    const july=await share(/27.07.2026/);
    assert.match(july.payload,/אין כאן אגף שני/);
    assert.doesNotMatch(july.payload,/שלוש כיתות חדשות|תעודת גמר/);
    assert.equal(july.url.searchParams.get("at"),"katzrin/noam-wing#jul");
    await unshare();
    await click("#top .discover");
    assert.match(await get(".connection-focus").textContent(),/27.07.2026/);
    await noRepeatedDecisions("katzrin/noam-wing");
    assert.equal(await get("#depth .go-deep").getAttribute("data-key"),"record:"+protection);
    await depth(3);await screen(3);
    assert.equal(await d("#narrative-timeline-detail").getAttribute("data-episode-id"),protection);
    await p.goBack();await screen(2);
    assert.match(await selected.innerText(),/27.07.2026/);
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
    const permit=await share(/27 מתוך 32/);
    assert.ok(permit.payload.includes(await d(".r-title:visible").first().innerText()));
    assert.doesNotMatch(permit.payload,/נספרו פעמיים/);
    assert.equal(permit.url.searchParams.get("study"),"2");await unshare();
    assert.equal(await d("#narrative-timeline-detail").getAttribute("data-episode-id"),school);
    const allQuestions=get("#depth .item-actions .all-questions");
    await allQuestions.click();
    const filter=d(".pt-question-header details[open] .pt-subject-filter.rq-all:visible");
    await filter.fill("דרכי נעם");
    await d(".rq-matches .layoutQuestion:visible").first().waitFor();
    await filter.fill("");
    await inside(".pt-question-header details[open] .pt-subject-choice");
    const menuEntry=d(".pt-question-header details[open] .layoutQuestion[data-menu-kind=question]:visible").first();
    const menuTitle=await menuEntry.innerText();
    await menuEntry.click();
    await d("#pt-dialog[open]").waitFor();
    assert.equal(await d("#pt-dialog-title").innerText(),menuTitle);
    assert.equal(await allQuestions.getAttribute("aria-expanded"),"false");
    await inside("#pt-dialog .qaClose");
    await d("#pt-dialog[open]").waitFor({state:"hidden"});
    assert.equal(await d("#narrative-timeline-detail").getAttribute("data-episode-id"),school);
    assert.equal(new URL(p.url()).searchParams.get("record"),school);
    if(mobile){
      await inside('[data-section="discovery"]');await d("#layout-compact-drawer").waitFor();
      await d(".layoutDiscovery").waitFor();
      await drawerClose();
      await inside(".r-mobile-questions");await get("#story .tile").first().waitFor();
      assert.equal(new URL(p.url()).searchParams.get("browse"),"questions");
      await p.goBack();await screen(3);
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
      const questionURL=p.url();
      await click("#top .discover");
      assert.equal(await get("#connections-title").textContent(),"עוד על חינוך");
      assert.ok(!(await get("#connections").innerText()).includes(nestedTitle));
      assert.equal(new URL(p.url()).searchParams.get("browse"),"discover");
      await click("#connections [data-do=dismiss-connections]");
      assert.equal(p.url(),questionURL);
      await screen(3);
      assert.equal(await d("#narrative-timeline-detail").getAttribute("data-episode-id"),school);
      await p.keyboard.press("Escape");await d("#pt-dialog[open]").waitFor({state:"hidden"});
    }
    await inside('.r-open-map:visible');
    await d("#narrative-map[data-map-render=rendered]").waitFor();
    assert.equal(await d(".pt-decision-map[data-mode=selected]").isVisible(),false);
    const mapSize=d('.u-map-actions [aria-controls="narrative-map"]');
    const normal=await d("#layout-govmap").boundingBox();
    await mapSize.click();
    const wide=await d("#layout-govmap").boundingBox();
    assert.ok(mobile?wide.height>normal.height:wide.width>normal.width);
    assert.ok(await d(".protocolMapTools .protocolLayerMenu").isVisible());
    await mapSize.click();
    await inside('.u-map-actions [aria-controls="protocol-map-info"]');
    await d('#protocol-map-info[open] a[download]').waitFor();
    await inside("#protocol-map-info .protocolMapInfoHeader button");
    await d("#narrative-map[data-map-render=rendered]").waitFor();
    const deepMap=await share(/עיון מעמיק · מפה/);
    await mapInExport();
    assert.equal(deepMap.url.searchParams.get("panel"),"map");await unshare();
    // The provider redraws on resize. A row toggled by render status used to
    // resize the viewport every 220 ms even when nobody touched the map.
    assert.equal(await d("#layout-govmap").evaluate(frame=>new Promise(resolve=>{
      const heights=new Set();
      const observer=new ResizeObserver(()=>heights.add(frame.clientHeight));
      observer.observe(frame);
      setTimeout(()=>{observer.disconnect();resolve(heights.size);},750);
    })),1,"map height should settle");
    await inside(mobile?".rm-open-decision:visible":".rm-return:visible");
    await inside('.r-progress');await mode("progress");
    const progress=await share(/ציר התקדמות/);
    assert.equal(progress.url.searchParams.get("mode"),"progress");await unshare();
    if(!mobile){
      await inside(".pt-stage .pt-evidence");await d("#pt-dialog[open]").waitFor();
      const julyStage=await share(/הרחבת הבקשה גם למיגון בבניין הקיים/);
      assert.equal(julyStage.url.searchParams.get("record"),"intake-kz-noam-wing-jul");
      assert.doesNotMatch(julyStage.payload,/27 מתוך 32/);await unshare();
      await inside("#pt-dialog .qaClose");
    }
    await inside('.r-related');await mode("native");
    const related=await share(/החלטות קשורות/);
    assert.equal(related.url.searchParams.get("mode"),"native");await unshare();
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
    step="optional account";
    await click("#top .account");await get("#identity[open] input[type=email]").waitFor();
    assert.ok(await get("#identity .account-sky").isVisible());
    assert.equal(await get("#identity .account-policies a").count(),2);
    await click("#reveal-password");assert.equal(await get("#password").getAttribute("type"),"text");
    await click("#reveal-password");assert.equal(await get("#password").getAttribute("type"),"password");
    await click("#identity .switch");
    assert.equal(await get("#identity input[type=password]").getAttribute("minlength"),"15");
    await click("#identity .switch");
    await get("#identity input[type=email]").fill("test@example.org");
    await get("#identity input[type=password]").fill("bad");
    await click("#identity .solid");await get("#identity [role=alert]:not(:empty)").waitFor();
    await get("#identity input[type=password]").fill("a browser fixture only");
    await click("#identity .solid");await get('#top .account[aria-label="החשבון שלי"]').waitFor();
    await depth(1);await screen(1);
    assert.equal(await get("#top .tab").count(),tabs);
    await depth(2);
    await get('#top .account[aria-label="החשבון שלי"]').waitFor();
    await click("#top .account");await click("#identity .logout");
    await get('#top .account[aria-label="כניסה"]').waitFor();
    await depth(3);await screen(3);await mode("selected");

    step="catalogue search";
    const field=get("#top textarea");
    await field.fill("דרכי נעם");
    assert.equal(await get("#top .counter").count(),0);
    const n=await get("#top .choice").count();
    await click('[data-do="more-hits"]');assert.ok(await get("#top .choice").count()>n);
    assert.equal(await get("#top .counter").textContent(),total);
    assert.equal(await get('#top [data-key="project:katzrin/noam"]').count(),0);
    await click('#top [data-do="scope"]');
    await click('#top [data-do="more-hits"]');
    assert.ok(parseInt(await get("#top .counter").textContent())>parseInt(total));
    await click('#top [data-key="project:katzrin/noam"]');await screen(3);
    await depth(2);await screen(2);
    assert.equal(asks.length,0);
    // The school-wide project is separate from the wing permit.
    await click('.stage-nav button:first-child');
    await click(get(".moment").filter({hasText:"23.07.2023"}));
    await depth(3);await screen(3);
    assert.match(await d('#evidence .part[open] summary').first().textContent(),/23.07.2023/);
    await pdf("#preview-body",8);
    await depth(1);await p.reload({waitUntil:"domcontentloaded"});
    await get(".brief").waitFor();await screen(1);
    await p.goBack();await screen(3);await p.goBack();await screen(2);
    await p.goBack();await screen(3);
    assert.equal(new URL(p.url()).searchParams.get("project"),"katzrin/noam");
    await p.goBack();await screen(3);await mode("selected");
    step="ask scope and guest limit";
    await field.click();
    assert.ok(await get("#top .suggestions").isHidden());
    await field.fill("שאלת בדיקה בלי תשובה מתוך ההחלטה");
    // Going back restores the city-wide scope selected for catalogue navigation.
    const range=get('#top [data-do="scope"]');
    if((await range.innerText()).includes("חזרה לבחירה"))await range.click();
    assert.match(await range.innerText(),/מעבר לכל היישוב/);
    await field.press("Enter");
    await get(".ask-state").filter({hasText:"לא נמצא"}).waitFor();
    const scoped=asks.at(-1);
    assert.equal(scoped.scope,"context");
    assert.deepEqual(scoped.context.records,[school]);
    assert.ok(scoped.context.pages.some(([,page])=>page===14));
    assert.ok(scoped.context.pages.length>=2);
    await click('[data-do="previous"]');await depth(1);
    await field.fill("שאלת בדיקה על ההחלטה");await click("#top .search-field .solid");
    await get(".ask-state").filter({hasText:"לא נמצא"}).waitFor();
    assert.equal(asks.at(-1).scope,"decision");
    assert.equal(asks.at(-1).record,school);
    await click("[data-edit-search]");
    assert.equal(await field.inputValue(),"שאלת בדיקה על ההחלטה");
    assert.equal(await get(".search [data-range]").count(),0);
    await field.fill("שאלת בדיקה למכסת אורח");await field.press("Enter");
    await get(".ask-state").filter({hasText:"מכסת"}).waitFor();await screen(1);
    assert.equal(await get("#top [data-do=account]").count(),1);
    assert.equal(await get(".ask-state [data-do=account]").count(),0);
    assert.equal(asks.at(-1).scope,"city");
    const searchShare=await share(/חיפוש במקורות/);
    assert.ok(!searchShare.url&&!searchShare.payload.includes("שאלת בדיקה"));
    await unshare();
    assert.ok(!await p.evaluate(()=>JSON.stringify([sessionStorage,localStorage]).includes("שאלת בדיקה")));
    await click('[data-do="previous"]');await screen(1);
    step="discovery from a service question";
    await goto("?service-question=katzrin%2Fservice-works-start");await screen(1);
    await click("#top .discover");
    const serviceLinks=get("#connections .jump");
    assert.equal(await serviceLinks.first().getAttribute("data-key"),"service-question:katzrin/service-works-end");
    assert.equal(await get('#connections [data-key*="motorsport"]').count(),0);
    assert.ok(await get("#connections").evaluate(el=>el.scrollHeight<=el.clientHeight&&el.scrollWidth<=el.clientWidth));
    await serviceLinks.first().click();await screen(1);
    assert.equal(new URL(p.url()).searchParams.get("service-question"),"katzrin/service-works-end");
    await p.goBack();await screen(1);
    assert.equal(new URL(p.url()).searchParams.get("service-question"),"katzrin/service-works-start");
    step="daycare guide and original project questions";
    await goto("?question=katzrin%2Fyovel-daycare%3Aopening&published=1");await screen(1);
    await click("#top .discover");
    const guideLinks=get("#connections .jump:visible");
    const menuKeys=()=>guideLinks.evaluateAll(bs=>bs.map(b=>b.dataset.key));
    const featuredKeys=()=>get("#connections .guide-group .jump:visible")
      .evaluateAll(nodes=>nodes.map(node=>node.dataset.key));
    const menuFits=async()=>assert.ok(await get("#connections").evaluate(el=>
      el.scrollHeight<=el.clientHeight&&el.scrollWidth<=el.clientWidth),step);
    const openList=view=>click(`#connections [data-view="${view}"]`);
    const backToGuide=async view=>{
      await click(`#connections [data-return="${view}"]`);
      assert.equal(await p.evaluate(()=>document.activeElement.dataset.view),view);
    };
    const daycare=await menuKeys();
    assert.deepEqual(await featuredKeys(),[
      "question:katzrin/yovel-daycare:local-centres","service-question:katzrin/early-years",
      "question:katzrin/yovel-daycare:first-budget","question:katzrin/yovel-daycare:handover"
    ]);
    assert.equal(daycare.length,new Set(daycare).size);
    assert.ok(!daycare.includes("question:katzrin/yovel-daycare:opening"));
    for(const key of ["project:katzrin/yovel-daycare","record:intake-kz-yovel-daycare-funding",
      "map-question:yovel-daycare-district"])assert.ok(daycare.includes(key),key);
    await openList("steps");
    assert.deepEqual(await guideLinks.evaluateAll(bs=>bs.map(b=>b.dataset.key)),[
      "question:katzrin/yovel-daycare:local-centres","service-question:katzrin/early-years",
      "question:katzrin/yovel-daycare:monthly-fee","question:katzrin/yovel-daycare:application"
    ]);
    await menuFits();await backToGuide("steps");
    await openList("questions");
    const allDaycare=[];
    for(let i=0;i<6;i++){
      await menuFits();allDaycare.push(...await menuKeys());
      const next=get("#connections .guide-pages button").last();
      if(await next.isDisabled())break;
      await click(next);
    }
    assert.equal(new Set(allDaycare).size,6);
    assert.ok(allDaycare.includes("question:katzrin/yovel-daycare:deadline"));
    await backToGuide("questions");
    assert.deepEqual(await menuKeys(),daycare);
    await guideLinks.nth(1).click();await screen(1);
    assert.equal(new URL(p.url()).searchParams.get("service-question"),"katzrin/early-years");
    await click("#top .discover");await menuFits();
    assert.equal(await get("#connections .guide-group").first().locator(".jump").count(),3);
    assert.ok(!(await menuKeys()).includes("service-question:katzrin/early-years"));
    await p.keyboard.press("Escape");await get("#connections").waitFor({state:"hidden"});
    await p.goBack();await screen(1);
    assert.equal(new URL(p.url()).searchParams.get("question"),"katzrin/yovel-daycare:opening");
    const guideCases=await p.evaluate(async()=>{
      const {residentGuides,questionBriefs}=await import("./studies.js");
      return [...Object.entries(residentGuides),...questionBriefs.filter(q=>q.guide).map(q=>["question:"+q.id,q.guide])];
    });
    for(const [key,guide] of guideCases){
      step="discovery guide "+key;
      const split=key.indexOf(":");
      await goto("?"+key.slice(0,split)+"="+encodeURIComponent(key.slice(split+1))+"&published=1");
      await get(".brief h1").waitFor();
      await click("#top .discover");
      await p.evaluate(()=>document.fonts.ready);
      const links=await menuKeys();
      assert.deepEqual(await featuredKeys(),[...guide.steps.slice(0,2),...guide.decisions.slice(0,2)].map(([id])=>id));
      assert.ok(!links.includes(key)&&links.length===new Set(links).size);
      await menuFits();
      await openList("steps");await menuFits();
      assert.deepEqual(await menuKeys(),guide.steps.map(([id])=>id));
      await backToGuide("steps");
      await openList("questions");await menuFits();
      assert.deepEqual((await menuKeys()).slice(0,2),guide.decisions.slice(0,2).map(([id])=>id));
      await backToGuide("questions");
      assert.deepEqual(await menuKeys(),links);
    }
    step="specific service suggestions";
    await goto("?service-question=katzrin%2Fservice-vet");await screen(1);
    await click("#top .discover");
    assert.deepEqual(await menuKeys(),["service-question:katzrin/service-parks-dog"]);
    await goto("?service-question=katzrin%2Fservice-park-ticket");await screen(1);
    await click("#top .discover");
    assert.equal(await get("#connections [data-do=related]").count(),0);
    assert.ok(await get("#connections [data-do=source]").isVisible());
    step="keep the selected decision when opening its full project";
    await goto("?question=katzrin%2Fnoam-wing%3Areadiness&layer=2&at=katzrin%2Fnoam-wing%23nov");
    await screen(2);
    const decisionText=await selected.innerText();
    const decisionSource=get(".overview-sources [data-do=source]").first();
    const sourceDoc=await decisionSource.getAttribute("data-doc");
    await click("#top .discover");
    await click('#connections [data-key="project:katzrin/noam-wing"]');
    await screen(2);
    assert.equal(new URL(p.url()).searchParams.get("at"),"katzrin/noam-wing#nov");
    assert.equal(await selected.innerText(),decisionText);
    assert.equal(await decisionSource.getAttribute("data-doc"),sourceDoc);
    assert.equal(await decisionSource.getAttribute("data-page"),"14");
    await p.goBack();await screen(2);
    assert.equal(new URL(p.url()).searchParams.get("question"),"katzrin/noam-wing:readiness");
    assert.equal(await selected.innerText(),decisionText);
    step="discovery, question context and evidence comparisons";
    const question="?question=katzrin%2Fnoam-wing%3Areadiness";
    await goto(question);await screen(1);
    await click("#top .discover");
    const similar=await get("#connections .jump").evaluateAll(bs=>bs.map(b=>b.dataset.key));
    assert.ok(similar.includes("question:katzrin/noam-wing:area"));
    assert.equal(similar.length,new Set(similar).size);
    assert.ok(!similar.includes("question:katzrin/noam-wing:readiness"));
    for(const key of ["map-question:kz-noam-campus","project:katzrin/noam-wing","record:intake-kz-noam-wing-jul"])
      assert.ok(similar.includes(key),key);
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
    const originalTabs=await get("#top .tab").count();
    await click("#top .discover");
    assert.ok(await get("#connections [data-key^='question:katzrin/noam-wing:']").count());
    assert.equal(await get('#connections [data-key="finance:gamla"]').count(),0);
    await noRepeatedDecisions("katzrin/noam-wing");
    await depth(3);await screen(3);
    assert.equal(await d(".u-switch button").count(),6);
    assert.equal(await d(".u-study:visible").count(),1);
    assert.equal(await d(".u-switch [aria-pressed=true]").getAttribute("aria-controls"),
      await d(".u-study:visible").getAttribute("id"));
    const palette=el=>["--canvas","--paper","--surface","--ink","--brand"].map(k=>getComputedStyle(el).getPropertyValue(k).trim());
    assert.deepEqual(await d("#rag-dashboard").evaluate(palette),await get("body").evaluate(palette));
    await inside(".u-study:visible [data-doc='doc-041cbc893c1517c0db7c']");
    if(mobile){
      await directSource("#panel",permitURL);
      await close();
    }else{
      await directSource("#preview-body",permitURL);
      assert.equal(await d("#preview-body .file-links a").getAttribute("href"),permitURL);
    }
    await inside('.u-switch [data-index="2"]');
    assert.match(await d(".u-study:visible").innerText(),/1,318.12/);
    assert.match(await d(".u-study:visible .u-missing").innerText(),/טבלת השטחים/);
    await pdf("#preview-body",6);
    assert.equal(await d(".u-study:visible [aria-current=page]").getAttribute("data-doc"),"doc-6d8d879ff6ca04aac527");
    await inside(".u-study:visible [data-doc='doc-f315e4bad4a1d4689097']");
    await pdf(mobile?"#panel":"#preview-body",6);
    if(mobile)await close();
    await click("#top .discover");
    assert.match(await get("#connections .connection-focus").textContent(),/382/);
    assert.equal(await get("#connections .source-jump").count(),3);
    assert.equal(await get('#connections [data-key="project:katzrin/noam-wing"]').count(),1);
    assert.equal(await get('#connections [data-key="question:katzrin/noam-wing:readiness"]').count(),0);
    await click("#connections [data-do=dismiss-connections]");
    await screen(3);
    assert.equal(await d(".u-switch [aria-pressed=true]").getAttribute("data-index"),"2");
    const study=await share(/382/);
    assert.equal(study.url.searchParams.get("layer"),"3");
    assert.equal(study.url.searchParams.get("study"),"3");
    assert.match(study.payload,/טבלת השטחים/);
    assert.match(study.payload,/עיון מעמיק/);
    await unshare();
    await click("#top .discover");
    await click(`#connections [data-key="${key}"]`);await screen(3);
    assert.equal(await d(".u-switch [aria-pressed=true]").innerText(),"שטח");
    await depth(1);await screen(1);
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
    await depth(2);await screen(2);
    assert.equal(await get("#top .tab").count(),originalTabs);
    await p.goBack();await screen(3);await p.goBack();await screen(2);
    await p.goBack();await screen(1);await p.goBack();await screen(3);
    assert.equal(new URL(p.url()).searchParams.get("question"),"katzrin/noam-wing:area");
    await p.goBack();await screen(3);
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

    step="a related decision outside a shorter timeline still opens in the same layer";
    const handover="katzrin/noam:school-handover";
    await goto("?question="+encodeURIComponent(handover)+"&layer=2");await screen(2);
    const handoverTabs=await get("#top .tab").count();
    assert.equal(await get(".moment").count(),2);
    assert.doesNotMatch(await get(".moments").innerText(),/מיגון בבניין הקיים/);
    const sameTab=()=>get("#top .tab.selected [data-do=pick]").getAttribute("data-key");
    const schoolTab=await sameTab();
    await click("#top .discover");
    const linked=get(`#connections [data-key="record:${protection}"]`);
    assert.match(await linked.innerText(),/האם גם הבניין הקיים בדרכי נעם יקבל מיגון/);
    assert.match(await linked.innerText(),/27\.07\.2026/);
    assert.equal(await get("#connections [data-do=proof],#connections [data-depth]").count(),0);
    await linked.click();await screen(2);
    assert.equal(await sameTab(),schoolTab);
    assert.equal(await get("#top .tab").count(),handoverTabs);
    assert.equal(new URL(p.url()).searchParams.get("record"),protection);
    assert.equal(new URL(p.url()).searchParams.get("layer"),"2");
    assert.equal(await get("#investigation").count(),0);
    assert.match(await get(".overview h1").innerText(),/מיגון בבניין הקיים/);
    assert.match(await selected.innerText(),/27.07.2026/);
    await p.getByRole("button",{name:"לעיון מעמיק",exact:true}).click();await screen(3);
    assert.equal(await d("#narrative-timeline-detail").getAttribute("data-episode-id"),protection);
    await p.goBack();await screen(2);
    assert.match(await selected.innerText(),/27.07.2026/);
    await p.goBack();await screen(2);
    assert.equal(new URL(p.url()).searchParams.get("question"),handover);
    assert.match(await selected.innerText(),/03.11.2026/);
    await p.goForward();await screen(2);
    assert.equal(new URL(p.url()).searchParams.get("record"),protection);
    await p.goBack();await screen(2);

    if(!mobile){
      step="stage evidence must not move the timeline, sidebar or source footer";
      await p.setViewportSize({width:1184,height:664});
      await goto("?project=katzrin%2Fnoam-wing&layer=2");await screen(2);
      await p.evaluate(()=>document.fonts.ready);
      let layout;
      for(const index of [0,1,2,3,1]){
        await click(`.moment[data-index="${index}"]`);
        const positions=await get("#story").evaluate(story=>{
          const boxes=[".moments",".moment-copy",".connections .chapter",".connections .help",".overview-sources"]
            .map(s=>story.querySelector(s).getBoundingClientRect());
          return {scroll:story.scrollHeight-story.clientHeight,top:story.scrollTop,
            boxes:boxes.map(r=>[r.x,r.y,r.width,r.height])};
        });
        assert.equal(positions.scroll,0);
        assert.equal(positions.top,0);
        layout??=positions.boxes;
        assert.deepEqual(positions.boxes,layout);
      }
      await p.setViewportSize({width,height});
    }

    step="school timeline fills the sheet and pages both ways";
    await goto("?project=katzrin%2Fdistrict12-school&layer=2");await screen(2);
    const earlier=get(".stage-nav [data-turn=prev]"),later=get(".stage-nav [data-turn=next]");
    const stops=()=>get(".moment").evaluateAll(nodes=>nodes.map(el=>Number(el.dataset.index)));
    assert.deepEqual(await stops(),[7,8]);
    assert.ok(await later.isDisabled());
    if(!mobile){
      await earlier.hover();
      await p.waitForFunction(()=>getComputedStyle(document.querySelector(".turn[data-turn=prev] svg")).translate==="3px");
      assert.deepEqual(await stops(),[7,8],"hover previews the direction without changing the selection");
    }
    await earlier.click();
    assert.deepEqual(await stops(),[4,5,6]);
    if(!mobile)assert.ok(await get(".article-body").evaluate(el=>{
      const bottom=s=>el.querySelector(s).getBoundingClientRect().bottom;
      const edge=el.getBoundingClientRect().bottom-parseFloat(getComputedStyle(el).paddingBottom);
      return [".moment-copy",".connections .read-note"].every(s=>Math.abs(edge-bottom(s))<=1);
    }),"both columns should reach the lower inset above the sources");
    await earlier.click();
    assert.deepEqual(await stops(),[0,1,2,3]);
    assert.ok(await earlier.isDisabled());
    await later.click();await later.click();
    assert.deepEqual(await stops(),[7,8]);
    await screen(2);

    step="a shared budget vote does not turn other projects into daycare recommendations";
    await goto("?project=katzrin%2Fyovel-daycare&layer=2&at=katzrin%2Fyovel-daycare%23capital-329");
    await screen(2);await click("#top .discover");await menuFits();
    const recommendations=await get("#connections [data-key]").evaluateAll(bs=>bs.map(b=>b.dataset.key));
    assert.ok(recommendations.includes("question:katzrin/yovel-daycare:first-budget"));
    assert.ok(recommendations.every(key=>key.startsWith("question:katzrin/yovel-daycare:")));
    await click("#connections [data-do=dismiss-connections]");
    step="keep direct lot comparisons";
    await goto("?project=katzrin%2Fdistrict12-lot-249&layer=2&at=katzrin%2Fdistrict12-lot-249%235524-2-2023");
    await screen(2);await click("#top .discover");
    assert.equal(await get('#connections [data-key="project:katzrin/district12-lot-250"]').count(),1);
    await click("#connections [data-do=dismiss-connections]");

    step="discovery also excludes decisions on other timeline pages";
    await goto("?project=katzrin%2Fdistrict12-lot-513&layer=2");await screen(2);
    assert.match(await get(".stage-nav").innerText(),/5–6 מתוך 6/);
    await click("#top .discover");
    assert.ok(await get('#connections [data-key="question:katzrin/district12:full-files"]').isVisible());
    await noRepeatedDecisions("katzrin/district12-lot-513");
    await screen(2);
    assert.match(await get(".stage-nav").innerText(),/5–6 מתוך 6/);
    await click(".stage-nav button:first-child");
    assert.match(await get(".moments").innerText(),/14.10.2026/);
    await click(".moment[data-index='2']");
    await click("#top .discover");
    assert.ok(await get("#connections [data-do=related]").count());
    await noRepeatedDecisions("katzrin/district12-lot-513");

    step="discovery has contextual destinations even without direct questions";
    for(const [query,layer,target] of [
      ["?renter-question=renter-area-02",1,"map-question:quiet"],
      ["?service-question=katzrin%2Fservice-residence",1,"question:katzrin/tax:certificate"],
      ["?question=katzrin%2Ftrade%3Adairy-investment",1,"question:katzrin/trade:dairy-results"],
      ["?project=katzrin%2Fdistrict12-lot-513&layer=2",2,"question:katzrin/district12:full-files"],
      ["?official=swisa&layer=3",3,"official:yaakov"]
    ]){
      await goto(query);await screen(layer);await click("#top .discover");
      const items=get("#connections [data-do=related]");
      const keys=await items.evaluateAll(nodes=>nodes.map(n=>n.dataset.key));
      assert.ok(keys.includes(target),query);
      assert.equal(keys.length,new Set(keys).size);
      await click(`#connections [data-do=related][data-key="${target}"]`);await screen(layer);
      assert.ok(await get("#connections").isHidden());
      const split=target.indexOf(":");
      assert.equal(new URL(p.url()).searchParams.get(target.slice(0,split)),target.slice(split+1));
    }

    step="question cards and their source stay together";
    await goto("?question=katzrin%2Fnorth-sport%3Afunds");await screen(1);
    assert.deepEqual(await headings(get(".facts .who dt,.facts .gap dt")),labels);
    assert.match(await get(".facts .what").innerText(),/לא קובעת סכום נפרד.*27\.8 מיליון/);
    assert.match(await get(".facts .who").innerText(),/ספורטאים/);
    assert.match(await get(".facts .gap").innerText(),/תוכנית העבודה/);
    assert.doesNotMatch(await get(".facts").innerText(),/26\.12|27\.82|20 אלף/);
    assert.equal(await get(".quick-source").getAttribute("data-doc"),"doc-bbad2db11fcfc25f6ab3");
    await click(".quick-source");await pdf("#panel",82);await close();
    const sportsShare=await share(/לא קובעת סכום נפרד/);
    assert.match(sportsShare.payload,/ספורטאים/);
    assert.match(sportsShare.payload,/תוכנית העבודה/);
    await unshare();

    step="service answers keep dates and follow-up instructions on separate cards";
    await goto("?service-question=katzrin%2Fservice-school-register");await screen(1);
    assert.match(await get(".facts .what").innerText(),/פורטל הרישום/);
    assert.match(await get(".facts .who").innerText(),/10\.1\.2027.*30\.1\.2027/);
    assert.match(await get(".facts .gap").innerText(),/המועדים עודכנו/);

    step="unanswered questions distinguish the request from its background";
    await goto("?council-question=katzrin%2Fmunicipal-audit");await screen(1);
    assert.match(await get(".facts .what").innerText(),/טרם פורסמה/);
    assert.match(await get(".facts .gap").innerText(),/טבלת המעקב/);
    await click(".facts .who [data-do=related]");await screen(1);
    assert.equal(new URL(p.url()).searchParams.get("question"),"katzrin/municipal-audit:audit-vote");

    step="cards follow the individual question or decision";
    await goto("?question=katzrin%2Fnoam-wing%3Acampus");await screen(1);
    assert.match(await get(".facts .what").innerText(),/חלקה 103.*חלקה 605/);
    assert.match(await get(".facts .who").innerText(),/תא ציבורי 301/);
    assert.match(await get(".facts .gap").innerText(),/תכנית ההעמדה/);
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
    assert.match(await get(".facts .gap").innerText(),/אינה מלמדת כמה הוציאו בפועל/);
    await depth(2);await screen(2);
    await click(".overview [data-support]");
    assert.deepEqual(await get("#panel .reference [data-page]").evaluateAll(ls=>ls.map(l=>l.dataset.page)),["80","93","3"]);
    await click('#panel [data-page="93"]');await pdf("#panel",93);
    await click("#modal-top .close");await close();
    await goto("?record=intake-kz-jubilee-tax-arrears");await screen(1);
    assert.match(await get(".facts .who").innerText(),/חוב ארנונה/);
    assert.doesNotMatch(await get(".facts").innerText(),/רובע היובל|שכונות חדשות/);
    assert.equal(await get(".quick-source").getAttribute("data-page"),"7");
    await click(".quick-source");await pdf("#panel",7);await close();

    await goto("?question=katzrin%2Fdistrict12-lot-166%3Ahousing-vs-works");await screen(1);
    const limit=await get(".facts .gap dd").innerText();
    await depth(2);await screen(2);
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
    assert.deepEqual(await headings(get(".overview .stage-note h3")),["מה ידוע על ההיתר?"]);
    assert.match(await get(".overview .stage-note p").innerText(),/6151-2\/2026.*הרצפה הראשונה/);
    await publisher(get(".stage-note .story-link"),permitURL.replace("4530-7.2025","6151-2.2026"));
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
    assert.equal(await d(".pt-decision-summary>p").first().evaluate(el=>getComputedStyle(el).fontSize),"16px");
    assert.doesNotMatch(await d(".pt-decision-context").innerText(),/לטקסט השמור/);
    await publisher(d(".pt-decision-context a.u-cite"),permitURL.replace("4530-7.2025","6230-2.2026"));

    step="reviewed web copy without a file type in the timeline";
    await goto("?question=katzrin/tax:relief-count");await screen(1);
    const statisticsURL="https://www.btl.gov.il/mediniyut/situation/statistics/BtlStatistics.aspx?id=4100&type=1";
    await click(".actions .quick-source");await directSource("#panel",statisticsURL);
    await close();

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
    await depth(2);await screen(2);
    await depth(3);await screen(3);
    assert.deepEqual(await d("#evidence .references > .reference a").evaluateAll(as=>as.map(a=>a.href)),files);
    assert.equal(await d('#evidence a[href*="govmap.gov.il"]:not(.map-data a)').count(),0);

    step="published primary evidence";
    await goto("?map-question=kz-core-education");
    assert.equal(await get(".quick-source").getAttribute("data-page"),"16");
    await depth(2);await screen(2);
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
    await goto("?service-question=katzrin%2Fcommunity-resilience&layer=1");await screen(1);
    assert.equal(await get(".facts .when dd").innerText(),"אתר המועצה");
    if(!mobile){
      await rendered("#map");
      const size=await get("#map").evaluate(mapDimensions);
      assert.ok(size.every((n,i)=>Math.abs(n-nearbySize[i])<=1),"long tab titles should not shift the map");
    }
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
    await rendered("#map");assert.match(await get("#map").getAttribute("title"),/מגרש 514/);
    assert.equal(await get("#limits").isVisible(),false);
    assert.equal(await get("#layer-count").textContent(),"3");
    assert.equal(await get("#location:visible,#map-modes:visible").count(),0);
    assert.equal(await get("#map-actions button").count(),3);
    await click("#map-info");await get("#info-body").waitFor();await screen(1);
    await share(/מידע על המפה/,"#info-body .share");await unshare();await close();
    if(mobile)await click("#expand");
    step="discovery, related data and source images";
    await click("#top .discover");await click("#connections .all-topics");await screen(2);
    assert.ok(await get(".discover-head .town").isVisible());
    const discovery=get(".discovery-body");
    assert.ok(await discovery.evaluate(el=>{
      const nav=document.querySelector("#browse").getBoundingClientRect();
      const banner=el.querySelector(".discover-head").getBoundingClientRect();
      const art=el.querySelector(".town").getBoundingClientRect();
      return nav.bottom<banner.top&&art.top>=banner.top-1&&art.bottom<=banner.bottom+1&&
        banner.bottom<el.querySelector(".featured").getBoundingClientRect().top;
    }),"Discovery navigation, illustration and cards must have separate space");
    const routes=await get("#browse").evaluate(nav=>[
      ...Array.from(nav.querySelectorAll("button")).filter(b=>b.clientWidth).map(b=>b.dataset.do),
      ...(nav.querySelector("select").clientWidth?Array.from(nav.querySelectorAll("option:enabled"),o=>o.value):[])
    ]);
    assert.deepEqual(routes.sort(),["areas","finance","insights","officials","projects","questions","records","topics"]);
    assert.equal(await get("#story [data-do=feed],#story .feed-switch").count(),0);
    assert.equal(await get(".news-grid .news").count(),2);
    if(!mobile)assert.ok(await discovery.evaluate(el=>
      Math.abs(el.querySelector(".news-grid").getBoundingClientRect().bottom-el.parentElement.getBoundingClientRect().bottom)<2));
    assert.deepEqual(await get(".featured .tile small").allTextContents(),["3 החלטות קשורות","3 החלטות קשורות","5 החלטות קשורות"]);
    assert.ok(await get(".featured .tile").first().evaluate(el=>
      el.getBoundingClientRect().bottom<=el.closest(".discovery-body").getBoundingClientRect().bottom+1));
    const cards=await discovery.locator("button[data-do=go]").evaluateAll(items=>items.map(b=>({
      key:b.dataset.key,answer:b.querySelector(".teaser")?.innerText,date:b.querySelector(".story-date,.news-title small")?.innerText
    })));
    assert.ok(cards.every(c=>c.answer&&c.date));
    assert.equal(new Set(cards.map(c=>c.answer)).size,cards.length);
    assert.match(cards[0].answer,/200 הדירות האחרונות/);
    assert.match(cards[1].answer,/מועד הפתיחה עדיין לא אומת/);
    assert.match(cards[1].answer,/04-6969646/);
    const updates=cards.filter(c=>c.key.startsWith("record:"));
    const services=cards.filter(c=>c.key.startsWith("service-question:"));
    assert.ok(services.length&&services.every(c=>c.date==="אתר המועצה"));
    assert.equal(updates[0].key,"record:"+school);
    assert.equal(new Set(updates.map(c=>c.date)).size,2);
    const digest=await share(/מה קורה בקצרין/);await unshare();
    assert.match(digest.payload,/200 הדירות האחרונות/);
    assert.equal(digest.url.searchParams.get("browse"),"discover");
    const service=get(".news [data-key^='service-question:']").last();
    const serviceKey=await service.getAttribute("data-key");
    await discovery.evaluate(el=>el.scrollTop=el.scrollHeight);
    const scroll=await discovery.evaluate(el=>el.scrollTop);
    await service.click();await screen(2);
    assert.equal(await get(".feature .section-tag span").innerText(),"אתר המועצה");
    assert.equal("service-question:"+new URL(p.url()).searchParams.get("service-question"),serviceKey);
    await p.goBack();await discovery.waitFor();await screen(2);
    assert.ok(Math.abs(await discovery.evaluate(el=>el.scrollTop)-scroll)<=1);
    await click('#story [data-key="insight:seniors"]');await screen(2);
    if(!mobile)assert.ok(await get("#story").evaluate(el=>el.scrollHeight<=el.clientHeight+1));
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
    await depth(2);await screen(2);
    await depth(3);await screen(3);
    if(mobile){
      await inside(".u-subject-tools [data-do=evidence]");
      assert.match(await d("#layout-drawer-subject").innerText(),/מרכז היום/);
    }
    await directSource("#preview-body",statisticsURL);
    assert.match(await p.title(),/מרכז היום/);
    if(mobile)await drawerClose();
    await depth(2);await screen(2);
    await click("#top .add-tab");await screen(1);await rendered("#near-map");
    assert.ok(await get("#reader-home:not(.picked)").isVisible());
    assert.equal(await get("#top textarea").inputValue(),"");
    assert.equal(await get("#browse").isVisible(),false);
    await click("#top .discover");await screen(2);
    step="same-tab Discovery";
    const selectedTab=()=>get("#top .tab.selected [data-do=pick]").getAttribute("data-key");
    const tabID=await selectedTab();
    const browseTop=(await get("#browse").boundingBox()).y;
    await section("topics");await screen(2);
    assert.equal((await get("#browse").boundingBox()).y,browseTop);
    await click("#top .discover");await get(".discover-head").waitFor();await screen(2);
    assert.doesNotMatch(await get("#top .tab.selected").innerText(),/לגלות|גילוי/);
    await section("topics");await screen(2);
    await click('.dir-pick[data-key="education"]');await screen(2);
    const education=get(".listing .tile").filter({hasText:"קנינו דירה ברובע הנחלים"}).first();
    const listFilter=get(".list-filter input");
    await listFilter.fill("דירה נחלים");
    await screen(2);
    const headline=await education.locator("strong").innerText();
    await education.click();await screen(2);
    assert.equal(await selectedTab(),tabID);
    assert.equal(await get("#top .tab").count(),2);
    assert.equal(await get("#top .tab.selected span").innerText(),"רובע הנחלים");
    assert.equal(await get("#top .tab.selected .current").getAttribute("title"),headline);
    await p.goBack();await education.waitFor();await screen(2);
    assert.equal(await listFilter.inputValue(),"דירה נחלים");
    assert.ok(!await p.evaluate(()=>JSON.stringify([history.state,sessionStorage]).includes("דירה נחלים")));
    await p.goForward();await get(".overview").waitFor();await screen(2);
    if(!mobile){
      const questions=await get(".overview .chapters").boundingBox();
      const note=await get(".overview .connections .read-note").boundingBox();
      assert.ok(note.x+note.width<=questions.x,"keep the supporting card to the left of the overview");
    }
    await click("#depth .map-link");await get("#page.large").waitFor();await rendered("#map");
    await p.goBack();await get(".overview").waitFor();await screen(2);
    assert.equal(await get(".overview h1").innerText(),headline);
    await p.goBack();await education.waitFor();
    await click('[data-do="show-records"]');await screen(2);
    step="scrollable directories";
    for(const kind of ["topics","areas","insights","questions","records","finance","officials","projects"]){
      await section(kind);await screen(2);
      const list=get("#story .listing");
      const total=await list.locator("button").count();
      if(kind==="records"){
        await listFilter.fill("מגרש 514");
        const filtered=await share(/מגרש 514/);
        assert.doesNotMatch(filtered.payload,/מגרש 513/);
        assert.ok(!filtered.url);await unshare();
      }
      const sample=await list.locator("button").first().locator("strong,:scope > span:not(.tile-top)").first().textContent();
      await listFilter.fill("zz-no-matches-123456");
      assert.equal(await list.locator("button:visible").count(),0);
      assert.ok(await list.locator(".no-matches").isVisible());
      await listFilter.fill(sample.slice(0,25));
      assert.ok(await list.locator("button").first().isVisible());
      assert.ok(await list.locator("button:visible").count()<total||total===1);
      await listFilter.fill("");
      assert.equal(await list.locator("button:visible").count(),total);
      assert.equal(await list.evaluate(el=>el.scrollTop),0);
      const end=await list.evaluate(el=>el.scrollHeight-el.clientHeight);
      if(["questions","records","projects"].includes(kind))assert.ok(end>0);
      if(end>0){
        await list.evaluate(el=>el.scrollTop=el.scrollHeight);
        await screen(2);
        assert.ok(await list.evaluate(el=>Math.abs(el.scrollHeight-el.clientHeight-el.scrollTop)<=1));
        assert.ok(await list.locator("button").last().evaluate(el=>
          el.getBoundingClientRect().top>=el.parentElement.getBoundingClientRect().top-1));
      }
      if(!["finance","officials","projects"].includes(kind))continue;
      const tile=list.locator(".tile").last(),id=await tile.getAttribute("data-key");
      await tile.click();await screen(2);
      assert.equal(await selectedTab(),tabID);
      await depth(3);await screen(3);assert.ok(await d("#evidence .reference").count());
      await p.goBack();await screen(2);
      await p.goBack();await list.waitFor();await screen(2);
      assert.equal(new URL(p.url()).searchParams.get("browse"),kind);
      assert.equal(await tile.getAttribute("data-key"),id);
      assert.ok(Math.abs(await list.evaluate(el=>el.scrollTop)-end)<=1,"restore list position");
    }
    step="following";
    for(const category of ["topics","areas"]){
      await section(category);
      const pick=category==="areas"?'#story .dir-pick[data-key*=":"]':"#story .dir-pick";
      await click(pick);
      assert.ok(await listFilter.isVisible());
      assert.equal(await get(".directory-head .list-filter ~ *:visible,.directory-tools button:visible").count(),0);
      await click("#heading [popovertarget]");
      await click(".directory-tools .save");await screen(2);
      await p.keyboard.press("Escape");
      assert.ok(!await get(".directory-tools").isVisible());
    }
    const savedFrom=p.url(),openTabs=await get("#top .tab").count();
    await click("#top .watches");await screen(2);
    assert.equal(await get("#panel .tracked-item").count(),3);
    assert.equal(await get("#panel .share").count(),0);
    assert.equal(p.url(),savedFrom);
    await close();await screen(2);
    assert.equal(await get("#top .tab").count(),openTabs);
    await p.reload({waitUntil:"domcontentloaded"});await click("#top .watches");
    assert.equal(await get(".tracked-item").count(),3);
    await click(".tracked-item [data-track=remove]");assert.equal(await get(".tracked-item").count(),2);
    await click(`.tracked-item [data-key="record:${school}"]`);await screen(1);
    await goto("?council-question=katzrin%2Fmunicipal-audit&layer=3");
    assert.match(await d("#evidence").innerText(),/שאלה פתוחה/);
    await screen(3);
    step="financial comparison";
    await goto("?insight=finance&layer=2");await screen(2);
    assert.ok(await get(".chapter table").first().evaluate(table=>
      [...table.querySelectorAll("tbody bdi")].every(value=>value.getClientRects().length===1)));
    step="context after switching tabs, stages and source pages";
    await goto("?record="+school+"&layer=2");
    await click('.moment[data-index="1"]');
    await click("#top .add-tab");
    await click('#top .tab:not(.selected) [data-do=pick]');
    await field.fill("מה הוחלט?");await field.press("Enter");
    await get(".ask-state").filter({hasText:"לא נמצא"}).waitFor();
    const stageQuery=asks.at(-1);
    assert.equal(stageQuery.context.focus,"intake-kz-noam-wing-jul");
    assert.ok(stageQuery.context.records.includes(school));
    await goto("?record="+school);await click(".quick-source");await pdf("#panel",14);
    await click('#panel [data-do=next]');await pdf("#panel",15);
    const beforeSourceSearch=asks.length;
    await get("#modal-top textarea").fill("מה מופיע בעמוד הזה?");
    await click("#modal-top .search-field .solid");
    await get(".ask-state").filter({hasText:"לא נמצא"}).waitFor();
    assert.equal(asks.length,beforeSourceSearch+1);
    assert.equal(asks.at(-1).context.page,15);
    assert.deepEqual(asks.at(-1).context.records,[]);
    assert.ok(asks.at(-1).context.doc.startsWith("doc-"));
    step="decision cards returned by search";
    await goto("");
    const resultIds=["intake-kz-gamla-week","intake-kz-schools-capital-december","intake-kz-school-capacity"];
    await p.route("**/context-api/ask",route=>route.fulfill({json:{
      status:"insufficient_evidence",results:resultIds.map(id=>({kind:"decision",href:"?record="+id}))
    }}),{times:1});
    await field.fill("אילו החלטות התקבלו בנוגע לבית הספר גמלא?");
    await field.press("Enter");
    const decisions=get('#story .details .tile[data-key^="record:"]');
    await decisions.nth(2).waitFor();
    assert.deepEqual(await decisions.evaluateAll(nodes=>nodes.slice(0,3).map(card=>{
      const top=card.querySelector(".tile-top");
      const label=top.firstElementChild.getBoundingClientRect();
      const arrow=top.lastElementChild.getBoundingClientRect();
      const title=card.querySelector("strong").getBoundingClientRect();
      return label.left>arrow.right&&top.getBoundingClientRect().bottom<=title.top&&
        card.scrollWidth<=card.clientWidth+1?card.dataset.key:"overlap in "+card.dataset.key;
    })),resultIds.map(id=>"record:"+id));
    step="answer and citation history";
    await goto("");
    const [docId,docPage]=scoped.context.pages.find(([,page])=>page===14);
    const privateQuery="שאלת בדיקה לפתיחת מקור",privateAnswer="תשובה מקומית לבדיקה";
    await p.route("**/context-api/ask",route=>route.fulfill({json:{
      status:"answered",statements:[{text:privateAnswer,reference:1}],
      results:[{ident:docId,page:docPage,title:"מקור לבדיקה",href:"/context-api/corpus-source/"+docId}]
    }}),{times:1});
    const sentBeforeCitation=asks.length;
    await field.fill(privateQuery);await field.press("Enter");
    await click(".answer-finding [data-doc]");await pdf("#panel",docPage);
    const savedView=await p.evaluate(()=>JSON.stringify([location.href,history.state,sessionStorage]));
    for(const part of [privateQuery,privateAnswer,docId])assert.ok(!savedView.includes(part));
    await close();
    const answer=get(".answer-finding").filter({hasText:privateAnswer});
    await answer.waitFor();
    await p.goForward();await pdf("#panel",docPage);
    await p.goBack();await get("#panel").waitFor({state:"hidden"});
    await answer.waitFor();
    assert.equal(await get("#heading").textContent(),privateQuery);
    assert.equal(asks.length,sentBeforeCitation);
    step="answer before the dated source directory";
    // Both model outputs need the same edition-specific source check.
    // Keep the real directory pending until the response has arrived.
    for(const model of ["8B","27B"]){
      let release,arrived;
      const unblock=new Promise(resolve=>release=resolve);
      const waiting=new Promise(resolve=>arrived=resolve);
      await p.route("**/context-api/resident-geography?*",async route=>{
        const response=await route.fetch();
        const directory=await response.json();
        arrived(Object.entries(directory.sources).find(([,s])=>s.as_of&&s.url));
        await unblock;
        await route.fulfill({response});
      },{times:1});
      try{
        await goto("");
        const [source,item]=await waiting;
        const text="שורת בדיקה מתוך תמצית מתוארכת";
        await p.route("**/context-api/ask",route=>route.fulfill({json:{
          model,status:"answered",extracts:[{source,text,as_of:item.as_of}],statements:[],results:[]
        }}),{times:1});
        const sent=p.waitForResponse("**/context-api/ask");
        await field.fill("מה נכתב בתמצית שנשמרה?");
        await field.press("Enter");
        await (await sent).finished();
        await p.evaluate(()=>new Promise(resolve=>requestAnimationFrame(()=>requestAnimationFrame(()=>resolve()))));
        assert.match(await get("#story .ask-state").innerText(),/מחפשים/);
        release();
        await get(".answer-finding").filter({hasText:text}).waitFor();
      }finally{release();}
    }
    step="tab limit";
    await goto("");
    for(let i=1;i<10;i++)await click("#top .add-tab");
    await screen(1);
    await p.reload({waitUntil:"domcontentloaded"});await screen(1);
    assert.equal(await get("#top .tab").count(),10);
    await click("#top .add-tab");await get("#open-topics[open]").waitFor();
    assert.equal(await get("#open-topics .tab").count(),10);
    assert.equal(await get("#open-topics .tab-close").count(),10);
    await click("#open-topics .close");
    const draft="שאלת בדיקה כשכל הלשוניות פתוחות";
    const sent=asks.length;
    await field.fill(draft);await field.press("Enter");
    await get(".ask-state").filter({hasText:"מכסת"}).waitFor();
    assert.equal(asks.length,sent+1);
    assert.equal(await get("#top .tab").count(),10);
    await click('[data-do="previous"]');await get("#reader-home").waitFor();
    await click("#top .add-tab");
    await click("#open-topics .tab-close");await screen(1);
    assert.equal(await get("#top .tab").count(),9);
    if(mobile){
      await click("#top .topics-list");
      const pick=get("#open-topics [data-do=pick]").nth(4);
      const id=await pick.getAttribute("data-key");
      await pick.click();
      assert.equal(await get("#top .tab.selected [data-do=pick]").getAttribute("data-key"),id);
    }
    await click("#top .add-tab");await screen(1);
    assert.equal(await get("#top .tab").count(),10);
    await click("#top .tab:first-child [data-do=pick]");await screen(1);
    const firstTab=get("#top .tab:first-child");
    const firstId=await firstTab.locator("[data-do=pick]").getAttribute("data-key");
    await click("#top .discover");await screen(2);
    await firstTab.locator(".tab-close").click();
    await get(`#top .tab [data-key="${firstId}"]`).first().waitFor({state:"detached"});
    assert.equal(await get("#top .tab").count(),9);
    await screen(1);
    assert.deepEqual(errors,[]);
    console.log(engine.name(),width,height,"passed",before);
  }catch(e){
    console.error(engine.name(),width,step,p.url(),errors);throw e;
  }finally{await browser.close();}
}
(async()=>{
  const shell=await fetch(base).then(res=>res.text());
  const version=shell.match(/src="\.\/app\.js\?__preview=([a-f0-9]{64})"/)?.[1];
  assert.ok(version,"The preview shell must version its JavaScript");
  const pin=body=>body.replace(/(["'])((?:\/|\.\/|\.\.\/)[a-zA-Z0-9_./-]+\.(?:css|js)(?:\?v=[0-9]+)?)\1/g,
    (_,quote,path)=>quote+path+(path.includes("?")?"&":"?")+"__preview="+version+quote);
  for(const file of ["index.html","unified.css","app.js","catalog.js","tracking.js","tracking.css","layers.js","directory.js","account.js","questions.js","question-views.js","context.js","context.css","desk.js","desk.css","research.js","studies.js","share.js",
    "resident.css","nearby.js","map.js","sources.js","broad.js"]){
    const res=await fetch(base+(file==="index.html"?"":file));
    assert.equal(res.status,200);
    const shared=["resident.css","nearby.js","map.js","sources.js","broad.js"].includes(file);
    let expected=readFileSync(join(__dirname,shared?"../municipal_resident":"",file),"utf8");
    // The account gateway scopes Reader resources to the cookie path.
    if(file==="index.html")expected=expected.replace(/(href|src)="\/(?=(resident|tracking|unified|context)\.css|app\.js)/g,'$1="./')
      .replaceAll("http://127.0.0.1:31982/","/");
    assert.equal(await res.text(),file==="index.html"?pin(expected):expected,file);
    if(file!=="index.html"){
      const versioned=await fetch(base+file+"?__preview="+version);
      assert.equal(versioned.status,200,file);
      assert.equal(await versioned.text(),pin(expected),file);
    }
  }
  const stale=(version[0]==="0"?"1":"0")+version.slice(1);
  assert.equal((await fetch(base+"questions.js?__preview="+stale)).status,409);
  await check(chromium,1376,832);
  await check(webkit,390,844);
  await check(webkit,320,640);
  await require("./check-presentation.cjs")();
})().catch(e=>{console.error(e);process.exitCode=1;});
