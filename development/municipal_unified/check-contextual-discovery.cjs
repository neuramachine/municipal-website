// NODE_PATH="$(npm root -g)" node check-contextual-discovery.cjs
// Guest Reader, real catalogue and local map. No inference or account changes.
const {chromium,webkit}=require("playwright");
const assert=require("node:assert/strict");
const base="http://127.0.0.1:31990/_account/reader/";

async function check(engine,width,height){
  const browser=await engine.launch(),mobile=width<=800;
  try{
    const p=await browser.newPage({viewport:{width,height},locale:"he-IL",isMobile:mobile,hasTouch:mobile});
    p.setDefaultTimeout(16000);
    const errors=[],sent=[];
    p.on("pageerror",error=>errors.push(error.message));
    await p.addInitScript(()=>{window.readerMapProvider="local";});
    await p.route("**/context-api/ask*",route=>{
      sent.push(route.request().postDataJSON());
      return route.fulfill({json:{status:"insufficient_evidence",results:[]}});
    });
    const get=s=>p.locator(s).first(),click=s=>get(s).click(),wait=s=>get(s).waitFor();
    const field=get("#top textarea"),submit=async text=>{await field.fill(text);await field.press("Enter");};
    let origin;
    const discover=async()=>{
      origin=p.url();
      const before=sent.length;
      const {title,shown}=await p.evaluate(()=>{
        const list=document.querySelector("#story .listing,#story .discovery-body")||
          document.querySelector("#near-answer:not([hidden])")||document.querySelector("#near-results:not([hidden])");
        const area=list?.getBoundingClientRect();
        const shown=[...document.querySelectorAll("#story button[data-key],#near-answer button[data-key],#near-results button[data-key]")].filter(b=>{
          const r=b.getBoundingClientRect();
          return r.height&&(!area||r.bottom>area.top&&r.top<area.bottom);
        }).map(b=>b.dataset.key);
        return {title:document.querySelector("#heading,.study-detail h2")?.textContent,shown};
      });
      await click("#top .discover");await wait("#story .discovery-body #connections");
      assert.equal(new URL(p.url()).searchParams.get("browse"),"discover");
      assert.equal(sent.length,before);
      assert.equal(await get("#connections").evaluate(el=>el.closest("#page.explore")!==null&&
        el.clientWidth>=document.getElementById("story").clientWidth*.95&&
        [el,...el.querySelectorAll(".cluster,.jump,.discover-head,.all-topics")].every(e=>e.scrollWidth<=e.clientWidth+1)),true);
      const keys=await p.locator("#connections [data-key]").evaluateAll(nodes=>nodes.map(n=>n.dataset.key));
      assert.equal(keys.length,new Set(keys).size);
      if(title)assert.notEqual(await get("#connections-title").innerText(),title);
      assert.deepEqual(keys.filter(k=>shown.includes(k)),[],origin);
      if(!keys.length)await wait("#connections .note,#connections [data-finding],#connections [data-doc]");
      return keys;
    };
    const dismiss=async()=>{
      await p.keyboard.press("Escape");await get("#connections").waitFor({state:"detached"});
      assert.equal(p.url(),origin);
    };
    const ready=()=>p.waitForFunction(()=>document.querySelector("#near-map").contentWindow?.municipalMapState?.status==="rendered"&&
      !document.querySelector("#near-results").hasAttribute("aria-busy"));
    await p.goto(base+"?map-question=school-density");await wait(".brief");
    const openTitle=await get(".brief h1").innerText();
    const density=await discover();
    assert.ok(!(await get("#connections").innerText()).includes(openTitle));
    assert.ok(!density.includes("map-question:school-density"));
    for(const kind of ["map-question","question","project","record"])
      assert.ok(density.some(k=>k.startsWith(kind+":")),kind+" absent from "+density);
    assert.ok(density.includes("map-question:school-bus")&&density.includes("map-question:school-register"));
    await click("#connections [data-do=dismiss-connections]");await wait(".brief");
    assert.equal(await get(".brief h1").innerText(),openTitle);
    for(const key of ["map-question:school-bus",...["question","project","record"].map(kind=>density.find(k=>k.startsWith(kind+":")))]){
      await discover();await click('#connections [data-key="'+key+'"]');
      const split=key.indexOf(":");
      await p.waitForURL(url=>url.searchParams.get(key.slice(0,split))===key.slice(split+1));
      await wait(".brief,.overview,.chronology");
      await p.goBack();await wait(".brief");
      assert.equal(await get(".brief h1").innerText(),openTitle);
    }
    console.log(engine.name(),width,"school density has four distinct groups, all four destinations and Back passed");
    await p.goto(base+"?topic=education");
    await wait(".listing .tile");
    const education=await discover();
    assert.ok(education.length>1);
    assert.ok(!education.some(key=>key.includes("motorsport")||key.includes("industry:173")));
    assert.match(await get("#connections-title").innerText(),/חינוך/);
    await dismiss();
    await get(".list-filter input").fill("גמלא");
    const matches=await p.locator(".listing .tile:not([hidden])").evaluateAll(nodes=>nodes.map(n=>n.dataset.key));
    const filtered=await discover();
    assert.ok(filtered.length&&filtered.every(key=>!matches.includes(key)),filtered.join(","));
    assert.ok(filtered.some(key=>key.includes("gamla")));
    await dismiss();
    await click("#top .logo");await wait("#near-latest .choice");await ready();
    const map=get("#near-map");
    const camera=()=>map.evaluate(frame=>frame.contentWindow.municipalMapState.extent);
    const pad=p.frameLocator("#near-map").getByRole("group",{name:/ניווט במפה בחצים/});
    const first=await camera();
    await pad.press("ArrowRight");
    await p.waitForFunction(x=>document.querySelector("#near-map").contentWindow.municipalMapState.extent.xmin>x+50,first.xmin);
    const moved=await camera();
    assert.ok((await discover()).length);
    await dismiss();assert.deepEqual(await camera(),moved);
    await submit("בית ספר גמלא");
    await wait("#near-results:not([aria-busy]) .nearby-picks .choice");await ready();
    const school=await discover();
    assert.ok(school.length&&!school.some(key=>key.includes("yovel-daycare")));
    assert.match(await get("#connections-title").innerText(),/גמלא/);
    await click("#connections [data-key]");await wait("#near-layout .brief");
    await click('[data-do="near-list"]');await wait("#near-results .nearby-picks");
    const query="מתי ייפתח המעון ביובל?";
    await submit(query);await wait("#near-answer .ask-state [data-edit-query]");
    assert.deepEqual(await discover(),[],"The school selection must exclude an unrelated daycare");
    await dismiss();
    await click("#top .add-tab");await wait("#near-latest .choice");await ready();
    await submit(query);await wait("#story .ask-state [data-edit-query]");
    await field.fill("גמלא");
    // The suggestions cover the toolbar on phones. Dismiss them while
    // retaining the draft to check which query actually controls Discovery.
    await wait("#draft-suggestions");await field.press("Escape");
    assert.equal(await field.inputValue(),"גמלא");
    const hits=await discover();
    assert.ok(!hits.includes("question:katzrin/yovel-daycare:opening"));
    assert.ok(hits.some(key=>key.includes("yovel-daycare")));
    assert.ok(!hits.some(key=>school.includes(key)));
    assert.ok(!(await p.evaluate(()=>JSON.stringify([location.href,history.state,sessionStorage]))).includes(query));
    await click("#connections [data-key]");await wait(".brief");
    await p.goBack();await wait("#story .ask-state");
    assert.deepEqual(await discover(),hits);
    assert.equal(sent.length,2);
    await click("#connections .all-topics");await wait(".discover-head");
    // These two neighbourhoods share the same town-wide register entries.
    // Discovery must keep each comparison on the actual selected area.
    for(const [name,id] of [["גמלא","zone-24427"],["נווה","zone-24428"]]){
      await click("#top .logo");await wait("#near-latest .choice");await ready();
      await field.fill(name);await wait("[data-do=find-zone]");await field.press("Enter");
      await wait("#near-results:not([aria-busy]) .nearby-picks");await ready();
      const keys=await discover();
      assert.ok(keys.length&&keys.includes("map-question:compare~"+id),JSON.stringify(keys));
      assert.ok(!keys.some(k=>k.includes("arnona-order")||k.includes("conditional-emergency-loan")));
      await dismiss();
    }
    assert.equal(sent.length,2);
    // Also allow projects whose published decisions belong to this subject.
    // A complete, small directory can branch through its published links.
    await p.goto(base+"?browse=topics");await wait(".dir-pick");
    const topics=await p.locator(".dir-pick").evaluateAll(items=>items.map(b=>[b.dataset.key,b.innerText.trim()]));
    const listKeys=()=>p.locator(".listing .tile").evaluateAll(items=>items.map(b=>b.dataset.key));
    const projects=await p.evaluate(async()=>{
      const {load,keyOf}=await import("./catalog.js"),c=await load();
      return c.projects.map(item=>[keyOf(item),item.records.map(id=>"record:"+id)]);
    });
    // This edition has a single synagogue map. Planning and budget
    // entries explicitly mentioning synagogues are valid other routes.
    const synagogues=await p.evaluate(async()=>{
      const {load,keyOf}=await import("./catalog.js"),c=await load();
      return [...c.items.values()].filter(r=>r.title.includes("כנסת")).map(keyOf);
    });
    const filter=get(".list-filter input");
    let decisions=0;
    for(const [id,label] of topics){
      // Each topic starts from a fresh index. This also keeps the combined
      // sweep below WebKit's per-document history update limit.
      await p.goto(base+"?browse=topics");await wait(".dir-pick");
      await filter.fill(label);
      const fromIndex=await discover();await dismiss();
      await click('.dir-pick[data-key="'+id+'"]');await wait(".listing .tile");
      const allowed=new Set(await listKeys()),links=[fromIndex,await discover()];await dismiss();
      await get(".listing").evaluate(el=>el.scrollTop=el.scrollHeight);
      links.push(await discover());await dismiss();
      if(id==="religion"){
        assert.ok(links.every(picks=>picks.some(key=>key.startsWith("project:"))&&picks.some(key=>key.startsWith("record:"))));
        for(const key of synagogues)allowed.add(key);
      }
      if(await get("[data-do=show-records]").count()){
        await click("[data-do=show-records]");await wait(".listing .tile");
        for(const key of await listKeys())allowed.add(key);
        links.push(await discover());await dismiss();decisions++;
      }
      await p.goBack();await wait(".dir-pick:visible");
      await field.fill(label);await wait("#draft-suggestions [data-submit]");
      await click("#draft-suggestions [data-submit]");await wait("#story .ask-state [data-edit-query]");
      links.push(await discover());await dismiss();
      for(const [key,ids] of projects)if(ids.some(k=>allowed.has(k)))allowed.add(key);
      for(const [n,picks] of links.entries()){
        assert.ok(picks.length,"missing topic "+id+" view "+n);
        const extra=picks.filter(k=>!allowed.has(k));
        if(!extra.length)continue;
        assert.ok(n>0&&n<links.length-1&&allowed.size<=3,id+" "+extra);
        const related=await p.evaluate(async keys=>{
          const {load,keyOf,json}=await import("./catalog.js"),c=await load();
          c.setGeography(await json("/context-api/resident-geography?research=1&progress_preview=1"));
          return keys.flatMap(key=>{
            const info=c.describe(c.items.get(key));
            return [...c.related(info).map(keyOf),...info.ids.map(id=>"record:"+id),"project:"+info.issue?.id];
          });
        },[...allowed]);
        assert.ok(extra.every(key=>related.includes(key)),id+" "+extra);
      }
    }
    assert.equal(sent.length,2+topics.length);
    console.log(engine.name(),width,topics.length,"topics, filters, scrolled lists and searches,",decisions,"decision lists passed");
    await p.goto(base+"?browse=areas");await wait(".dir-pick");
    await filter.fill("דליות");
    const street=await discover();await dismiss();
    await click(".dir-pick:not([hidden])");await wait(".listing .tile");
    assert.ok(street.some(key=>key.startsWith("record:")));
    assert.ok((await discover()).some(key=>key.includes("daliyot")));
    assert.match(await get("#connections").innerText(),/להתמצאות בלבד/);await dismiss();
    await click("#top .logo");await wait("#near-latest .choice");await ready();
    await click("#near-search");await click('[data-study="land"]');
    await wait("#near-results:not([aria-busy]) [data-locate]");await ready();
    const places=await p.locator("#near-results [data-locate]").allTextContents();
    await discover();const location=get("#connections [data-finding]");
    const name=await location.evaluate(el=>el.querySelector("span").firstChild.textContent);
    assert.ok(!places.some(text=>text.includes(name)));
    await location.click();await wait("#near-results:not([aria-busy]) .study-detail");await ready();
    assert.ok((await get(".study-detail h2").innerText()).includes(name));
    const href=await get(".study-detail a[href]").getAttribute("href");
    await discover();
    assert.ok(!(await get("#connections").innerText()).includes(name));
    assert.equal(await p.locator('#connections a[href="'+href+'"]').count(),0);
    await dismiss();
    // A delayed page-specific reply cannot become a new request or
    // recommend the same citation, another page or an unrelated entry.
    await p.goto(base+"?record=intake-kz-noam-wing-nov");
    const source=get(".brief .quick-source[data-doc]");
    const {doc,page,title}=await source.evaluate(b=>({...b.dataset}));
    await source.click();await wait("#panel .page-image");
    let finish;
    const pending=new Promise(resolve=>finish=resolve);
    const hit=n=>({ident:doc,page:n,title,href:"/context-api/corpus-source/"+doc+"#page="+n,page_evidence:true});
    const before=sent.length;
    await p.route("**/context-api/ask*",async route=>{
      sent.push(route.request().postDataJSON());
      await pending;
      await route.fulfill({json:{status:"answered",results:[hit(Number(page)),hit(Number(page)+1)],
        statements:[{reference:1,text:"בדיקת מקור"},{reference:2,text:"עמוד אחר"}]}});
    },{times:1});
    const modal=get("#modal-top textarea");
    const request=p.waitForRequest("**/context-api/ask*");
    await modal.fill("מה מופיע בעמוד הזה?");await modal.press("Enter");await request;
    await wait("#story .ask-state");
    try{await discover();}finally{finish();}
    await p.waitForFunction(()=>document.querySelector("#connections .note")?.textContent.includes("לא נמצאו"));
    assert.equal(await p.locator("#connections [data-doc],#connections [data-key]").count(),0);
    assert.equal(sent.length,before+1);
    await dismiss();
    await wait(".answer-finding [data-doc]");
    const sources=await p.locator(".answer-finding [data-doc]").evaluateAll(bs=>bs.map(b=>[b.dataset.doc,b.dataset.page]));
    assert.deepEqual(sources,[[doc,page]]);
    assert.deepEqual(errors,[]);
    console.log(engine.name(),width,"viewport, site, scoped and city searches, Back, areas, findings and delayed citations passed");
  }finally{await browser.close();}
}

(async()=>{
  await check(chromium,1376,832);
  await check(webkit,390,844);
  await check(webkit,320,640);
})().catch(error=>{console.error(error);process.exitCode=1;});
