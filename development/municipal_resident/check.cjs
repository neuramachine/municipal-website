// Run with NODE_PATH="$(npm root -g)" node check.cjs while both sites are running.
// Search responses are fixtures. All reviewed questions, maps and PDF pages are real.
const assert=require("node:assert/strict");
const {chromium,webkit}=require("playwright");
const {readFileSync}=require("node:fs");
const {join}=require("node:path");
const base="http://127.0.0.1:31989/";
const school="intake-kz-noam-wing-nov";
const street="intake-kz-daliyot-head-acceptance";
const noDate="intake-kz-population-38-accept";

async function check(engine,width,height) {
  const mobile=width<700;
  const browser=await engine.launch();
  try {
    const p=await browser.newPage({viewport:{width,height},isMobile:mobile,hasTouch:mobile,locale:"he-IL"});
    p.setDefaultTimeout(8000);
    const get=s=>p.locator(s);
    const action=(a,root="#story")=>get(root+` [data-do="${a}"]`).first();
    const click=(a,root)=>action(a,root).click();
    const ask=get("#top input"), modal=get("#modal-top input"), errors=[],calls=[];
    const goto=async q=>{
      await p.goto(base+q,{waitUntil:"domcontentloaded"});
      await get("#heading").waitFor();
    };
    const layout=async()=>{
      const bad=await p.evaluate(()=>[document.documentElement,document.querySelector("dialog[open]")]
        .filter(x=>x&&x.scrollWidth>x.clientWidth+1).map(x=>x.tagName));
      assert.deepEqual(bad,[]);
      const fixed=await p.evaluate(()=>document.scrollingElement.scrollHeight<=innerHeight+1&&scrollY===0);
      assert.ok(fixed,"The page itself must fit the viewport");
      if(await get("dialog").isVisible()){
        assert.equal(await get("#panel :is(.strip,.tools,.save,.tab,.watches)").count(),0);
        assert.ok(await get("#modal-top input").isVisible());
        assert.ok(await get("#modal-top .close").isVisible());
      }
    };
    const card=async()=>{
      if(mobile&&await get("#page.large").count())await click("map","#map-actions");
      await get("#story").waitFor();
    };
    const mapped=async()=>{
      if(mobile&&!await get("#page.large").count())await get(".quick-map:visible").click();
      await get("#map").scrollIntoViewIfNeeded();
      await p.waitForFunction(()=>{
        const m=document.querySelector("#map");
        return m.style.visibility==="visible" && m.contentWindow?.municipalMapState?.status==="rendered";
      });
      return get("#map").evaluate(m=>m.contentWindow.municipalMapState.geometries.length);
    };
    const pdf=async page=>{
      await p.waitForFunction(page=>{
        const image=document.querySelector("dialog img");
        return image?.naturalHeight>0&&new URL(image.src).searchParams.get("page")===String(page);
      },page);
      assert.equal(await get("dialog [data-pages]").inputValue(),String(page));
    };
    const openFirst=()=>click("pick","#top .strip");
    const evidence=()=>get('#panel[open][data-view="evidence"] #evidence').waitFor();
    const dismiss=async()=>{
      await click("close","#modal-top");
      await get("dialog").waitFor({state:"hidden"});
    };
    const checkMarkers=async()=>{
      await get("#near-results:not([aria-busy]) [data-marker] .number").first().waitFor();
      const totals=await get("[data-marker]").evaluateAll(markers=>markers.map(marker=>[
        Number(marker.querySelector(".number").textContent),
        marker.querySelectorAll(".site .choice").length
      ]));
      for(const [shown,expected] of totals)assert.equal(shown,expected);
      return totals.map(t=>t[0]);
    };
    const sourceFile="doc-593617551bd168a75a49";
    const source=n=>"/context-api/corpus-source/"+sourceFile+"#page="+n;
    p.on("pageerror",err=>errors.push(String(err)));
    p.on("download",()=>errors.push("unexpected download"));
    await p.addInitScript(()=>{window.readerMapProvider="local";});
    let unblock;
    await p.route("**/context-api/ask",async r=>{
      const req=r.request(),data=req.postDataJSON();
      calls.push({...data,id:req.headers()["x-reader-search"]});
      if(data.query==="שאלה בהמתנה")await new Promise(done=>{unblock=done;});
      if(data.query==="שאלה חסרה")return r.fulfill({json:{status:"insufficient_evidence",results:[]}});
      if(data.query==="אין יתרה")return r.fulfill({status:403,json:{access:"sign_in"}});
      if(data.query==="תקלה זמנית"&&calls.filter(c=>c.query===data.query).length===1)
        return r.fulfill({status:429,json:{status:"rate_limited"}});
      return r.fulfill({json:{status:"answered",results:[{title:"מסמך בדיקה",href:source(1),record:data.record,
        sources:[1,3].map(page=>({page,href:source(page)}))}],statements:[
        {text:"תשובה לבדיקה",reference:1},{text:"אין להציג ללא מקור",reference:4}]}});
    });
    // Real Nearby picker, including non-decision results and tab preservation.
    const frame=get("#near-map");
    const ring=()=>frame.evaluate(f=>f.contentWindow.municipalMapState.focus.orientation_ring);
    const counts=async()=>{
      await get("#near-results:not([aria-busy]) .result-types [data-near=filter]").first().waitFor();
      return (await get(".result-types b").allTextContents()).map(Number);
    };
    await p.goto(base,{waitUntil:"domcontentloaded"});
    await p.waitForFunction(()=>{
      const frame=document.querySelector("#near-map");
      return frame.style.visibility!=="hidden"&&frame.contentWindow?.municipalMapState?.status==="rendered";
    });
    assert.equal(await get("#browse").isVisible(),false);
    assert.equal(await get("#story").isVisible(),false);
    const box=await frame.boundingBox();
    assert.ok(box.width>=width*.9&&box.height>=height*.48);
    await layout();
    if(mobile)await frame.tap();else await frame.click();
    const before=await counts();
    assert.equal(before.length,3);
    assert.ok(before.every(n=>n>0));
    const initial=await ring();
    assert.equal(initial.radius_m,500);
    assert.equal(await get(".near-list .near-item").count(),before[0]);
    assert.ok(await get(".near-list .stopDirections").count()>0);
    await layout();
    await get("#radius").selectOption("125");
    const reduced=await counts();
    assert.ok(reduced[0]<before[0]);
    assert.equal((await ring()).radius_m,125);
    await get("#radius").selectOption("500");
    assert.deepEqual(await counts(),before);
    await get('.result-types [data-id="questions"]').click();
    await get(".near-list .choice").first().click();
    await p.waitForURL(/map-question=/);
    assert.ok(await get(".brief .facts").isVisible());
    assert.equal(await get(".tab-close").count(),2);
    const tabsVisible=await get("#top .tab").evaluateAll(tabs=>tabs.every(t=>{
      const strip=t.parentElement.getBoundingClientRect();
      const icon=t.querySelector(".tab-icon").getBoundingClientRect();
      const close=t.querySelector(".tab-close").getBoundingClientRect();
      return close.left>=strip.left-1&&close.right<icon.left&&icon.right<=strip.right+1;
    }));
    assert.ok(tabsVisible);
    await get(".tab.selected .tab-close").click();
    assert.deepEqual(await counts(),before);
    assert.deepEqual(await ring(),initial);
    assert.equal(await get('.result-types [aria-pressed=true]').getAttribute("data-id"),"questions");
    await get('.result-types [data-id="records"]').click();
    const original=await checkMarkers();
    assert.ok(original.some(n=>n>1));
    const parent=get("[data-marker]").filter({has:get("[data-near=zoom]")}).first();
    const parentTotal=Number(await parent.locator(".number").textContent());
    await parent.locator("summary").click();
    await get("[data-marker][open] [data-near=zoom]").first().click();
    await get("[data-near=overview]").waitFor();
    const children=await checkMarkers();
    assert.equal(children.reduce((sum,n)=>sum+n,0),parentTotal);
    await get("[data-near=overview]").click();
    await get("[data-near=overview]").waitFor({state:"detached"});
    assert.deepEqual(await checkMarkers(),original);
    assert.deepEqual(await ring(),initial);
    const marker=get("[data-marker]").first();
    await marker.locator("summary").first().click();
    await marker.locator(".site .choice").first().click();
    await p.waitForURL(/record=/);
    await get(".tab.selected .tab-close").click();
    assert.ok(await marker.evaluate(d=>d.open));
    assert.deepEqual(await ring(),initial);
    const storage=await p.evaluate(()=>JSON.stringify([location.href,history.state,localStorage,sessionStorage]));
    assert.ok(!storage.includes(String(initial.x))&&!storage.includes(String(initial.y)));
    await get("#near-clear").click();
    assert.equal(await get("#near-results").isVisible(),false);
    await ask.fill("דליות 4");
    await get(".place-hit").filter({hasText:"רחוב בלבד"}).first().click();
    await counts();
    assert.match(await get("#near-hint").innerText(),/רחוב בלבד/);
    assert.notEqual((await ring()).x,initial.x);
    await get("#near-clear").click();
    await ask.click();
    await get('.suggestions [data-key="insight:event-district12"]').click();
    assert.ok(await get(".brief .meaning").isVisible());
    if(!mobile){
      const [tab]=await Promise.all([p.waitForEvent("popup"),get(".brief .actions a").last().click()]);
      await tab.locator(".rh-insight-lead").waitFor();
      assert.match(await tab.locator(".rh-insight-lead").innerText(),/200/);
      await tab.close();
    }
    await get(".tab:not(.selected) .tab-close").click();
    assert.match(p.url(),/insight=event-district12/);
    await get(".tab-close").click();
    await ask.click();
    await click("insights","#top .suggestions");
    await click("records","#browse");
    assert.equal(calls.length,0);
    await layout();
    await get('#story [data-key="record:'+school+'"]').first().click();
    assert.ok(await mapped());
    const pin=p.frameLocator("#map").locator("#map-point-targets button").first();
    await pin.click();
    await get('#panel[data-view="place"] .place-notes a').first().waitFor();
    assert.ok(await modal.isVisible());
    assert.equal(await get("#place-source").count(),0);
    await get("#info-title").click();
    assert.ok(await get("dialog").isVisible());
    await p.keyboard.press("Escape");
    await get("dialog").waitFor({state:"hidden"});
    assert.match(await get("#limits .legend").innerText(),/דרכי נעם/);
    await card();
    assert.match(await get("#story").innerText(),/אישור בתנאים/);
    assert.equal(await get(".facts dt").count(),5);
    assert.equal(await get(".step").count(),0);
    await layout();
    if(mobile) {
      await click("map");
      assert.equal(await get("#story").isVisible(),false);
      await click("map","#map-actions");
    }
    await click("save");
    assert.equal(await action("save").getAttribute("aria-pressed"),"true");
    await click("details");await evidence();await layout();
    assert.equal(await get("#story .step").count(),0);
    assert.ok(await get(".step").count()>1);
    await modal.fill("טיוטה אישית");
    await p.keyboard.press("Escape");
    await click("source",".step.selected");
    await pdf(14); await layout();
    await p.goBack();
    await evidence();
    assert.equal(await p.evaluate(()=>document.activeElement.dataset.do),"source");
    await p.goForward();
    await pdf(14);
    await click("next","#panel-body");
    await pdf(15);
    await click("zoom","#panel-body");
    await pdf(15);
    await modal.fill("שאלה בהמתנה");
    await modal.press("Enter");
    await get(".ask-state").waitFor();
    await openFirst();
    await pdf(15);
    assert.ok(await get(".page-image.wide").count());
    assert.equal(calls[0].record,school);
    assert.equal(calls[0].scope,"decision");
    const answer=p.waitForResponse("**/context-api/ask");
    unblock();await answer;
    assert.equal(await get(".viewer").isVisible(),true);
    await layout();
    await p.goBack();
    await get(".answer-part").first().waitFor();
    assert.doesNotMatch(await get("#story").innerText(),/אין להציג ללא מקור/);
    await get(".answer-part [data-page='3']").click();await pdf(3);
    await click("close","#modal-top");
    await get("dialog").waitFor({state:"hidden"});
    await openFirst();await pdf(15);
    await click("close","#modal-top");
    await evidence();
    assert.equal(await modal.inputValue(),"טיוטה אישית");
    await modal.fill("פתחו את המקור");await modal.press("Enter");await pdf(14);
    await modal.fill("שאלה חסרה");
    await get("#modal-top select").selectOption("city");
    await modal.press("Enter");
    await get(".ask-state").filter({hasText:"מספיק מידע"}).waitFor();
    assert.equal(calls.at(-1).record,"");
    assert.equal(calls.at(-1).scope,"city");
    await openFirst();await pdf(14);
    await p.goBack();await get(".ask-state").waitFor();
    await click("new","#top");
    const question=await get('.suggestions [data-key="insight:event-district12"] span').evaluate(s=>s.firstChild.textContent);
    await ask.fill(question);await ask.press("Enter");
    await p.waitForURL(/insight=event-district12/);
    await get("#heading").filter({hasText:question}).waitFor();
    assert.equal(calls.length,2);
    assert.equal(await get("#top select").count(),0);
    await ask.fill("תקלה זמנית");await ask.press("Enter");
    await click("retry-ask");
    await get(".answer-part").first().waitFor();
    assert.equal(calls.at(-1).id,calls.at(-2).id);
    assert.equal(calls.at(-1).record,"");
    await ask.fill("אין יתרה");await ask.press("Enter");
    await get(".ask-state a").waitFor();
    await openFirst();await pdf(14);
    const saved=await p.evaluate(()=>JSON.stringify([sessionStorage,localStorage,history.state,location.href]));
    assert.doesNotMatch(saved,/טיוטה אישית|שאלה בהמתנה|אין יתרה|תקלה זמנית|שאלה חסרה/);
    await p.reload();await pdf(14);
    assert.equal(calls.length,5);
    assert.equal(await get("#top .tab-close").count(),2);
    await click("close","#modal-top");
    await evidence();
    assert.equal(await modal.inputValue(),"");
    await dismiss();
    await click("saved","#top");
    assert.equal(await get("#story .tile").count(),1);
    await click("go");
    assert.match(p.url(),/noam-wing/);
    await click("details");
    await click("source",".step:not(.selected)");
    await pdf(3);
    await modal.fill("שאלה על מסמך יולי");
    await modal.press("Enter");
    await get(".answer-part").first().waitFor();
    assert.equal(calls.at(-1).record,"intake-kz-noam-wing-jul");
    await openFirst();await pdf(3);
    await get("#modal-top select").selectOption("city");
    await click("close","#modal-top");
    await evidence();await dismiss();
    assert.equal(await get("#top select").inputValue(),"here");
    await ask.fill("שאלה על מסמך נובמבר");await ask.press("Enter");
    await get(".answer-part").first().waitFor();
    assert.equal(calls.at(-1).record,school);
    await goto("?record="+street);
    assert.ok(await mapped());
    assert.match(await get("#limits").innerText(),/להתמצאות/);await card();
    await click("details");await click("source",".step.selected");await pdf(2);
    await click("prev","#panel-body");await pdf(1);
    await click("close","#modal-top");
    await evidence();await dismiss();
    await goto("?record=intake-kz-arnona-order");
    assert.ok(await mapped()>1);
    assert.match(await get("#map-warning").innerText(),/אין קביעה לנכס מסוים/);
    assert.ok(!await get("dialog").isVisible());
    await get("#limits button").click();
    assert.ok(await get("#info-body p").count()>1);
    await dismiss();
    await goto("?record="+noDate);
    assert.match(await get(".facts").innerText(),/לא צוין|לא צויין|לא מופיע|לא ידוע/);
    await goto("?browse=areas");await get("[data-do=zone]").first().waitFor();
    await click("zone");assert.ok(await mapped());await layout();await card();
    await ask.fill("חינוך");await ask.press("Enter");assert.match(p.url(),/topic=education/);
    assert.equal(await get('#story .tile[data-key="insight:schools"]').count(),1);
    await click("show-records");await click("go");
    assert.match(p.url(),/record=/);
    await p.route("**/context-api/resident-geography?*",r=>r.fulfill({status:503,body:""}),{times:1});
    await goto("?record="+school);
    assert.ok(await action("details").isVisible());
    if(mobile)await click("map");
    await action("retry-map","#geo").waitFor();
    await click("retry-map","#geo");assert.ok(await mapped());await card();
    await p.route("**/context-api/reader-source/*?page=14",r=>r.fulfill({status:503,body:""}),{times:1});
    await click("details");await click("source",".step.selected");
    await action("retry-doc","#panel-body").waitFor();
    assert.match(await get(".file-links a").first().getAttribute("href"),/#page=14$/);
    await click("retry-doc","#panel-body");await pdf(14);

    // Published overviews lead into comparisons and the original source pages.
    await goto("?insight=schools&view=details");
    assert.match(p.url(),/insight=schools&view=details/);
    await evidence();await layout();
    assert.equal(await get(".review-block[open]").count(),0);
    assert.equal(await get("#evidence .review-blocks:last-child").count(),1);
    assert.doesNotMatch(await get("#evidence").textContent(),/מה יכול לשנות את התשובה|על מה מבוססת הסקירה|שאלות להמשך/);
    await get(".review-block>summary").first().click();
    const secondary=await get(".review-block table tbody td:nth-child(3)").allTextContents();
    assert.equal(Number(secondary.at(-1))-Number(secondary[1]),212);
    assert.match(await get("#evidence .lead").innerText(),/212/);
    const permit=get(".review-block").last();
    await permit.locator("summary").click();
    await layout();
    await permit.locator("[data-do=source]").click();await pdf(1);
    assert.match(await get("#panel-title").innerText(),/5876/);
    assert.ok(await modal.isVisible());
    assert.equal(await get("#modal-top select").count(),0);
    await click("close","#modal-top");await evidence();
    await p.reload();await permit.locator("[data-do=source]").waitFor();
    await dismiss();
    assert.equal(await get(".facts dt").count(),5);
    assert.equal(await get("#follow").count(),0);
    await click("new","#top");await click("insights","#top .suggestions");await click("more");
    assert.equal(await get("#story .tile").count(),12);
    await layout();
    await get('#story [data-key="insight:finance"]').click();
    await mapped();
    assert.match(await get("#limits .legend").innerText(),/מפת קצרין/);await card();
    assert.match(await get(".facts").innerText(),/68/);
    await goto("?section=insights-event-district12");
    assert.match(await get(".facts").innerText(),/200/);
    assert.match(await get(".brief .actions a").getAttribute("href"),/31982.*section=insights-event-district12/);
    assert.ok(await get(".meaning").isVisible());
    assert.equal(await get(".facts .who + .gap").count(),1);
    // The project question cites several projects. Its public service
    // notice, cards and contact agree with the linked review.
    await goto("?insight=seniors");
    const review=await get(".facts").innerText();
    assert.match(await get(".brief .actions a").innerText(),/לסקירה באתר המלא/);
    await click("details");await evidence();await layout();
    assert.equal(await get("#evidence .review-blocks:last-child").count(),1);
    assert.equal(await get("#evidence .review-block").count(),6);
    if(width>=390)assert.ok(await get("#panel").evaluate(d=>d.scrollHeight<=d.clientHeight+1));
    await dismiss();
    await goto("?question=katzrin%2Fsenior-day-centre%3Aservice");
    assert.match(await get("#heading").innerText(),/האם בית הוותיקים/);
    assert.equal(await get(".facts").innerText(),review);
    assert.match(await get(".facts .who").innerText(),/אזרחים ותיקים/);
    assert.match(await get(".facts .gap").innerText(),/מועד ההרשמה/);
    assert.match(await get(".meaning").innerText(),/לשירותים חברתיים/);
    assert.equal(await get(".contact").getAttribute("href"),"tel:04-6969646");
    assert.doesNotMatch(await get("body").innerText(),/אפשר לשאול גם|פתוחים \(/);
    await click("details");
    await click("source",".part[open]");await pdf(1);
    assert.match(await get("#panel-title").innerText(),/105\/2026/);
    await click("close","#modal-top");await evidence();
    await dismiss();
    assert.match(await action("save").innerText(),/\+ למעקב/);
    await click("save");
    assert.equal(await action("save").getAttribute("aria-pressed"),"true");
    await click("saved","#top");
    assert.equal(await get(".tracked-item").count(),2);
    await layout();
    // Simulate a bookmark saved before a project changed, without altering municipal data.
    await p.evaluate(()=>{
      const key=Object.keys(localStorage).find(k=>k.startsWith("reader.follows.v1."));
      const state=JSON.parse(localStorage[key]);
      state["question:katzrin/senior-day-centre:service"]="earlier";
      localStorage[key]=JSON.stringify(state);
    });
    await p.reload();await get(".tracked-item .new-info").waitFor();
    assert.ok(await get("#top .update-dot").isVisible());
    await get(".tracked-item .tile").first().click();
    await p.waitForURL(/senior-day-centre/);
    assert.equal(await action("save").getAttribute("aria-pressed"),"true");
    assert.ok(!await get("#top .update-dot").isVisible());
    await click("saved","#top");
    assert.equal(await get(".tracked-item .new-info").count(),0);
    await get(".tracked-item .save").first().click();
    assert.equal(await get(".tracked-item").count(),1);
    await get(".tracked-item .save").first().click();
    assert.ok(await get(".empty-saved").isVisible());
    await p.reload();await get(".empty-saved").waitFor();await layout();
    // Complete geography between press and release, when replacing a tile would lose the click.
    let releaseMap;
    const held=new Promise(resolve=>{releaseMap=resolve;});
    await p.route("**/context-api/resident-geography?*",async route=>{
      await held;
      await route.continue();
    },{times:1});
    await goto("?browse=questions");
    const topics=await get("#story .tile-top").allTextContents();
    assert.ok(new Set(topics.slice(0,4)).size>2);
    assert.match(await get("#story .tile").first().innerText(),/רובע נחלים/);
    const firstQuestion=action("go");
    await firstQuestion.hover();
    await p.mouse.down();
    releaseMap();
    await get("#map-tools").waitFor({state:mobile?"attached":"visible"});
    await p.mouse.up();
    await p.waitForURL(/question=/);
    assert.equal(await get(".facts dt").count(),5);
    await layout();

    for(const [route,detail] of [
      ["?service-question=katzrin/service-school-register","בפורטל"],
      ["?comparison-question=katzrin/daycare-tender","54/2026"]
    ]) {
      await goto(route);
      assert.equal(await get(".facts dt").count(),5);
      assert.ok((await get(".facts").innerText()).includes(detail));
      await layout();
    }
    if(!mobile) {
      const checks=await p.evaluate(async()=>{
        const {load}=await import("/catalog.js"),{broadQuestions}=await import("/broad.js");
        const {resultSource}=await import("/sources.js");
        const c=await load();
        const ready=c.insights.filter(r=>r.card?.what && r.card.who && r.card.where && r.card.when && r.card.why &&
          r.blocks.every(b=>b.links.length&&b.links.every(resultSource)));
        const key=c.insights.find(r=>r.id==="schools").entry.sections.at(-1).sources[0][1];
        const data={...c.data,source_copies:{...c.data.source_copies}};
        delete data.source_copies[key];
        const limited=await broadQuestions(c.city,data);
        return [ready.length,c.search("בתי הספר").hits[0].row.id,
          limited.some(r=>r.id==="schools"),limited.some(r=>r.id==="finance")];
      });
      assert.deepEqual(checks,[12,"schools",false,true]);
    }
    // A publication is accompanied by the explanation, issuer and relevant pages.
    await goto("?service-question=katzrin/service-school-register");
    await click("details");await evidence();
    assert.match(await get("#evidence .lead").innerText(),/פורטל/);
    assert.match(await get(".references").innerText(),/המועצה המקומית/);
    assert.doesNotMatch(await get(".references").innerText(),/פתיחה/);
    await layout();await dismiss();
    await goto("?question=katzrin%2Fgovernment%3Abuilding-2-funding");
    await click("details");await evidence();
    const section=get(".part").filter({hasText:"מה אפשר היה לעשות בכסף"});
    await section.locator(":scope>summary").click();
    assert.match(await section.locator(":scope>p").innerText(),/2024/);
    assert.match(await section.locator(".reference-title").first().innerText(),/338/);
    await section.locator('[data-page="13"]').first().click();
    await pdf(13);
    assert.match(await get(".page-image img").getAttribute("src"),/doc-e460b30815473b00042f/);
    await click("close","#modal-top");await evidence();
    assert.ok(await section.evaluate(d=>d.open));
    assert.equal(await p.evaluate(()=>document.activeElement.dataset.page),"13");
    await dismiss();
    // The map route and the matching story explain the same classroom question.
    await goto("?map-question=kz-core-education");
    assert.ok(await mapped()>=3);
    assert.equal(await get(".legend .swatch").count(),3);await card();
    const short=await get(".facts").innerText();
    assert.match(short,/לא\. התוכנית/);
    assert.doesNotMatch(short,/דונם/);
    assert.doesNotMatch(await get("body").innerText(),/התשובה המלאה|באתר המקורי|לאתר הקיים|GeoJSON/);
    const research=get(".brief .actions a");
    assert.match(await research.innerText(),/לשאלה באתר המלא/);
    assert.match(await research.getAttribute("href"),/31982.*record=intake-kz-core-approval.*#map-question=kz-core-education/);
    assert.equal(await get("#evidence").isVisible(),false);
    await click("details");await layout();
    assert.match(await get("#evidence").innerText(),/ארבע קומות/);
    assert.equal(await get("#map").isVisible(),!mobile);
    assert.equal(await get("#evidence .map-data a").isVisible(),false);
    const direct=get(".finding [data-do=source]");
    await direct.last().click();await pdf(16);
    assert.match(await get("#panel-title").innerText(),/220-1200518/);
    await click("close","#modal-top");await evidence();
    await direct.first().click();await pdf(7);
    await click("close","#modal-top");await evidence();
    await get(".map-data summary").click();
    assert.match(await get(".map-data a").getAttribute("href"),/query\?f=geojson/);
    await get(".part>summary").nth(1).click();
    assert.match(await get("#evidence").innerText(),/151\.5/);
    await layout();
    await p.goBack();await get("dialog").waitFor({state:"hidden"});
    assert.equal(await get("#evidence").isVisible(),false);
    await p.goForward();await evidence();
    assert.equal(await get("#evidence").isVisible(),true);
    await goto("?question=katzrin%2Fpublic-core%3Aclassrooms");
    assert.equal(await get(".facts").innerText(),short);
    assert.ok(await mapped()>=3);

    // Compare the parcel in the reference screenshot to the actual rendered map.
    await goto("?record=intake-kz-licensing-6153-2-2026");
    await mapped();await layout();
    assert.match(await get("#limits").innerText(),/מגרש 514/);
    assert.match(await get("#map-warning").innerText(),/201054/);
    assert.equal(await get("#layer-count").textContent(),"3");
    assert.equal(await get(".mapDensity [aria-pressed=true]").getAttribute("data-density"),"context");
    const view=async (n,outline=true)=>{
      await p.waitForFunction(({n,outline})=>{
        const state=document.querySelector("#map").contentWindow?.municipalMapState;
        return state?.status==="rendered"&&state.focus.shapes.length===n&&state.layers.includes("parcel_all")===outline;
      },{n,outline});
    };
    await view(1);
    const clipped=await get("#layers>summary,#location>button,#quick-layers button,#quick-layers span").evaluateAll(
      nodes=>nodes.filter(n=>!n.clientWidth||n.scrollWidth>n.clientWidth+1).map(n=>n.textContent));
    assert.deepEqual(clipped,[]);
    assert.ok(await get("#quick-layers button").count());
    assert.equal(await get("#top .tab-icon svg").count(),await get("#top .tab").count());
    assert.equal(await get("#map-actions button").count(),3);
    if(!mobile){
      const shortcuts=get("#quick-layers button");
      assert.deepEqual(await shortcuts.locator("b").allTextContents(),["1","2"]);
      await shortcuts.first().click();await view(2);
      assert.equal(await get("#layer-count").textContent(),"4");
      await get("[data-density=focus]").click();await view(1,false);
      await get("[data-density=all]").click();await view(2);
      await get("[data-density=context]").click();
    }
    await get("#layers>summary").click();
    await get("#layer-panel>input").fill("גבולות גושים");
    const blocks=get("#layer-panel input[data-layer-id=blocks]");
    assert.equal(await blocks.isChecked(),!mobile);
    await blocks.click();await view(mobile?2:1);await layout();
    await get("#layers>summary").click();
    await get("#map-info").click();
    assert.ok(await get("#info-body").isVisible());
    assert.match(await get(".place-notes").innerText(),/OpenStreetMap/);
    await dismiss();
    if(mobile)await card();
    if(mobile)await click("map");else await click("map","#map-actions");
    await layout();
    assert.ok(await get("#story").isHidden());
    await click("map","#map-actions");
    assert.ok(await get("#story").isVisible());

    assert.deepEqual(errors,[]);
    console.log(engine.name(),width,height,"passed");
  } finally {await browser.close();}
}
(async()=>{
  for(const name of ["index.html","resident.css","resident.js","map.js","sources.js","questions.js","catalog.js","broad.js","nearby.js"]) {
    const r=await fetch(base+(name==="index.html"?"":name));
    assert.equal(r.status,200);
    assert.equal(await r.text(),readFileSync(join(__dirname,name),"utf8"));
  }
  await check(chromium,1440,900);
  await check(webkit,390,844);
  await check(webkit,320,640);
})().catch(e=>{console.error(e);process.exitCode=1;});
