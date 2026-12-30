// NODE_PATH="$(npm root -g)" node check-map-discovery.cjs against the managed Reader.
// Use the live preview, the published Katzrin geography and the GovMap SDK.
// Intercept the question and the point service to exercise scope and recovery.
const {chromium,webkit}=require("playwright");
const assert=require("node:assert/strict");
const base="http://127.0.0.1:31990/_account/reader/";

async function check(engine,width,height){
  const browser=await engine.launch();
  const mobile=width<800;
  const errors=[],sent=[],lookups=[];
  async function newPage(){
    const page=await browser.newPage({viewport:{width,height},locale:"he-IL",isMobile:mobile,hasTouch:mobile,reducedMotion:"reduce"});
    page.setDefaultTimeout(35000);
    page.on("crash",()=>console.error(width,"browser page crashed"));
    page.on("pageerror",e=>{console.error(e.stack);errors.push(e.message);});
    await page.route("**/context-api/ask*",r=>{
      sent.push(r.request().postDataJSON());
      return r.fulfill({json:{status:"insufficient_evidence",results:[]}});
    });
    await page.route("**/context-api/map-object?*",r=>{
      lookups.push(new URL(r.request().url()).searchParams);
      if(lookups.length===1)return r.fulfill({status:503});
      return r.fulfill({json:{matches:[],limited:true,archive_capture:{captured:1782432000}}});
    });
    return page;
  }
  let p=await newPage();
  const get=s=>p.locator(s).first(),click=s=>get(s).click();
  const wait=s=>get(s).waitFor();
  const search=text=>get("#near-find").fill(text);
  const open=async()=>{await click("#near-search");await wait("#near-find");};
  const close=()=>click("#modal-top .close");
  const ready=async()=>{
    await p.waitForFunction(()=>{
      const f=document.getElementById("near-map"),s=f?.contentWindow.municipalMapState;
      return s?.provider==="govmap"&&s.status==="rendered"&&f.style.visibility!=="hidden"&&
        !document.getElementById("near-results").hasAttribute("aria-busy");
    });
  };
  const start=async()=>{await p.goto(base,{waitUntil:"domcontentloaded"});await wait("#near-latest .choice");await ready();};
  const select=async(name,value)=>{
    if(await get(".study-filters:not([open])").count())await click(".study-filters>summary");
    await get("#area-"+name).selectOption(value);await ready();
    assert.equal(await get("#area-"+name).inputValue(),value);
  };
  const locate=async view=>{
    await open();await click('[data-study="'+view+'"]');await ready();
    assert.equal(await get("#area-view").inputValue(),view);
    console.log(width,view,await get("#near-results h2").innerText());
  };
  const snap=async name=>{
    const bad=await p.evaluate(()=>{
      const nodes=[...document.querySelectorAll("#near-tools,#info-body,#near-results,.map-position,.map-finder,.map-themes,.map-relations,.nationalChoices,.map-questions,.map-areas,.map-stages,.placeList,#reader-home .study-detail")];
      return [document.documentElement,...nodes].filter(e=>e.clientWidth&&e.scrollWidth>e.clientWidth+2).map(e=>[e.id||e.className,e.scrollWidth,e.clientWidth]);
    });
    assert.deepEqual(bad,[],name);
    if(process.env.OUT){
      await p.waitForTimeout(520);
      await p.screenshot({path:process.env.OUT+"/"+width+"-"+name+".png"});
    }
  };
  const results="#near-results:not([aria-busy]) ";
  try{
    await start();
    if(!mobile){
      const pad=p.frameLocator("#near-map").getByRole("group",{name:/ניווט במפה בחצים/});
      const x=await get("#near-map").evaluate(f=>f.contentWindow.municipalMapState.extent.xmin);
      await pad.press("ArrowRight");
      await p.waitForFunction(x=>document.getElementById("near-map").contentWindow.municipalMapState.extent?.xmin>x+50,x);
      // Home also resets a map that was moved without placing a pin.
      await click("#top .logo");
      await p.waitForFunction(x=>Math.abs(document.getElementById("near-map").contentWindow.municipalMapState.extent?.xmin-x)<3,x);
      await ready();
      await pad.press("Enter");await wait(results+"h2");await ready();
      await click("#near-clear");await ready();
    }
    // Successive distinct taps must not be swallowed as double taps.
    await open();await click('[data-relation="polygon"]');await ready();
    const box=await get("#near-map").boundingBox();
    await snap("drawing");
    const tap=(x,y)=>mobile?p.touchscreen.tap(box.x+box.width*x,box.y+box.height*y):p.mouse.click(box.x+box.width*x,box.y+box.height*y);
    await tap(.37,.37);await tap(.65,.43);await tap(.52,.66);await tap(.37,.37);
    await wait('#near-hint:has-text("4 מתוך 100")');await ready();
    assert.deepEqual(await get("#near-map").boundingBox(),box);
    await click("#near-finish");await ready();
    const vertices=await get("#near-map").evaluate(f=>f.contentWindow.municipalMapState.focus.shapes.find(s=>s.style_key==="selection"));
    assert.equal(vertices.type,"polygon");
    assert.equal(vertices.wkts[0].split(",").length,4);
    assert.equal(await get("#near-finish").isHidden(),true);await snap("triangle");
    // Finishing the shape must not leave the map in drawing mode.
    const mapTap=async (x,y)=>{
      const frame=get("#near-map");
      await frame.scrollIntoViewIfNeeded();
      const box=await frame.boundingBox(),a=box.x+x*box.width,b=box.y+y*box.height;
      if(mobile)await p.touchscreen.tap(a,b);else await p.mouse.click(a,b);
    };
    await mapTap(.45,.72);await wait(results+".pin-range");await ready();
    await click("#near-clear");await ready();
    console.log(width,"quick outline, explicit closing tap and completion passed");
    const geo=await p.evaluate(async()=>{
      const {load}=await import("./catalog.js");
      const {geography}=await import("./map.js");
      const c=await load();await geography(c);
      const g=c.geo;
      return {campus:g.local_map.objects["schools-560"],
        yovel:g.local_map.objects["zone-24424"],plot:g.features["kz-parcel-201092-51"],
        line12:g.local_map.transport_inventory.ids.map(id=>g.local_map.objects[id])
          .filter(stop=>stop.departures?.some(([line])=>line==="12")).map(stop=>stop.stop_code).sort(),
        zones:Object.keys(g.local_map.objects).filter(id=>g.local_map.objects[id].layer==="neighborhoods").sort()};
    });
    await open();
    assert.equal(await p.locator("#panel .info-heading .share").count(),0);
    assert.deepEqual(await p.locator('#panel [aria-label="בחירת שכונה במפה"] option').evaluateAll(nodes=>nodes.map(n=>n.value).filter(Boolean).sort()),geo.zones);
    assert.equal(geo.zones.length,14);
    await click(".map-finder .nationalLayers>summary");
    await get("#panel .nationalCategory").selectOption("תחבורה");
    assert.equal(await p.locator("#panel .nationalChoices [role=group]:visible").count(),1);
    await wait('#panel [data-national="405"]');
    await get("#panel .nationalCategory").evaluate(el=>el.scrollIntoView({block:"center"}));
    await snap("transport");
    await search("RAVKAV");
    assert.equal(await p.locator("#panel [data-national]:visible").count(),1);
    await search("רַב־קו");
    assert.equal(await p.locator("#panel [data-map-stage]").count(),0);
    await click('#panel [data-national="405"]');
    await wait('#panel [data-national="405"][data-status=enabled]');
    await wait('[data-remove-layer="405"]');
    await snap("ravkav");
    await search("253177");
    const direct=new URL(await get('#panel a[data-national="253177"]').getAttribute("href"));
    assert.equal(direct.searchParams.get("lay"),"253177");
    await search("98765432100");
    assert.match(await get("#near-found").innerText(),/לא נמצאה/);
    await get("#near-find").press("Escape");
    assert.equal(await get("#near-find").inputValue(),"");
    await search("אולם ספורט");
    for(const address of ["תדהר 3","הדס 3","רימון 16"])assert.match(await get(".map-finder .placeList").innerText(),new RegExp(address));
    await search("גלבון 9");await snap("address");
    await click('#panel [data-place-id="schools-560"]');
    await ready();await wait(results+"h2");
    assert.match(await get("#near-results h2").innerText(),/גלבון 9/);
    assert.equal(await get("#near-search").getAttribute("data-count"),"1");
    assert.ok(await get("#query-hint").isHidden());
    assert.equal(lookups.length,0);
    await open();await click("#near-inspect");
    await click("#near-selected section button");
    await wait('#near-selected section:has-text("המידע חלקי")');
    assert.equal(lookups.length,2);
    assert.equal(lookups[1].get("layers"),"405");
    assert.equal(+lookups[1].get("x"),geo.campus.geometry.bounds[0]);
    assert.ok(+lookups[1].get("resolution")>0);
    await click('[data-remove-layer="405"]');await get("#near-selected").waitFor({state:"hidden"});
    await get("#near-distance").selectOption("250");await ready();
    assert.equal(await get("#radius").inputValue(),"250");
    await open();
    await search("קו 12");
    assert.ok(geo.line12.length>0);
    assert.equal(await p.locator("#panel [data-map-stage],#panel [data-national]:visible").count(),0);
    assert.deepEqual(await p.locator("#panel .placeList button:visible").evaluateAll(
      nodes=>nodes.map(n=>n.dataset.stopCode).sort()),geo.line12);
    await snap("route");
    await search("קו 15");await wait('#panel [data-stop-code="54319"]');
    assert.equal(await p.locator("#panel [data-national]:visible").count(),0);
    await search("54319");await wait('#panel [data-stop-code="54319"]');
    assert.equal(await p.locator("#panel [data-map-answer]").count(),4);
    await click(".map-questions summary");await snap("stop-questions");
    await click('#panel [data-map-answer="map-question:school-and-stop"]');
    await p.waitForFunction(()=>location.href.includes("school-and-stop"));
    await wait("#story");
    assert.match(await get("#story").innerText(),/בית ספר/);
    if(mobile){
      await snap("stop-brief");
      await click("#story [data-do=map]");
    }
    await p.waitForFunction(()=>{
      const s=document.querySelector("#map")?.contentWindow?.municipalMapState;
      return s?.status==="rendered"&&s.provider==="govmap"&&s.geometries?.length;
    });
    if(!mobile){
      const provider=p.frameLocator("#map").frameLocator("#map iframe");
      await provider.locator(".ol-viewport").first().waitFor();
      assert.match(await provider.locator(".ol-viewport").first().evaluate(el=>getComputedStyle(el).cursor),/crosshair|cursor_target/);
    }
    await snap("stop-answer");
    // Keep the resident's chosen radius when placing the next pin directly
    // on a brief, including the expanded phone map. Return with Back.
    const brief=p.url();
    // GovMap supplies the actual geographic coordinate after projection
    // and padding. The Reader must use that exact point without snapping.
    await p.evaluate(()=>window.addEventListener("message",e=>{
      if(e.source===document.querySelector("#map").contentWindow&&e.data?.type==="municipal-map-object")
        window.chosenPoint=e.data.point;
    }));
    const camera=id=>get(id).evaluate(f=>{
      const {level,extent:e}=f.contentWindow.municipalMapState;
      return {level,x:(e.xmin+e.xmax)/2,y:(e.ymin+e.ymax)/2,scale:(e.xmax-e.xmin)/f.clientWidth};
    });
    const source=await camera("#map");
    const mapBox=await get("#map").boundingBox();
    const x=mapBox.x+.34*mapBox.width,y=mapBox.y+.38*mapBox.height;
    if(mobile)await p.touchscreen.tap(x,y);else await p.mouse.click(x,y);
    // On a narrow map the same tap can land on a school marker. Keep its
    // evidence accessible and use the explicit pin action in that case.
    await wait('#panel[open] .place-notes .choice:visible, #near-results h2:visible');
    if(await get("#panel").isVisible()){
      await wait("#info-title");
      await click('#panel .place-notes .choice:has-text("סימון נקודה כאן")');
    }
    await wait(results+"h2");await ready();
    const ring=await get("#near-map").evaluate(f=>f.contentWindow.municipalMapState.focus.orientation_ring);
    const destination=await camera("#near-map");
    console.log(width,"map camera before and after pin",source,destination);
    assert.equal(destination.level,source.level);
    assert.ok(Math.abs(destination.scale/source.scale-1)<0.01);
    assert.ok(Math.hypot(destination.x-source.x,destination.y-source.y)<source.scale);
    assert.equal(ring.radius_m,250);
    assert.deepEqual({x:ring.x,y:ring.y},await p.evaluate(()=>window.chosenPoint));
    assert.doesNotMatch(JSON.stringify(await p.evaluate(()=>history.state)),/"(?:pin|near|mapRadius|pinView)"/);
    await snap("brief-new-pin");
    const question="מה אושר כאן?";
    await open();await search(question);await wait("#near-ask");
    await get("#near-find").press("Enter");
    await wait("#near-answer [data-edit-query]");
    assert.equal(sent.length,1);
    const nearby=sent.pop();
    assert.equal(nearby.query,question);
    assert.ok(nearby.record||nearby.context?.records?.length);
    assert.doesNotMatch(JSON.stringify(nearby),/"(?:pin|geometry|vertices|coordinates|bounds|x|y)"/);
    assert.deepEqual(await get("#near-map").evaluate(f=>f.contentWindow.municipalMapState.focus.orientation_ring),ring);
    await p.goBack();await p.waitForURL(brief);await wait("#map");
    console.log(width,"search, layer, opt-in lookup, retry, published address and stop links passed");
    await start();await open();
    await search("היתר 5645");
    const stage="katzrin/electrical-room-5645#permit";
    if(await get(".map-stages details").count())await click(".map-stages summary");
    await wait('[data-map-stage="'+stage+'"]');await snap("stage-search");
    await click('[data-map-stage="'+stage+'"]');
    await p.waitForFunction(stage=>new URL(location.href).searchParams.get("at")===stage&&
      document.querySelector("#map")?.contentWindow.municipalMapState?.status==="rendered",stage);
    await click("#limits button");
    await wait('#panel a[href*="doc-ade2d0f62b5be6288efb"]');await snap("permit-source");
    await start();await open();
    await search("גוש 201092 חלקה 51");await snap("parcel-search");
    await click('[data-pick-area="kz-parcel-201092-51"]');
    await ready();await wait(results+"h2");
    const native=()=>get("#near-map").evaluate(f=>{
      const s=f.contentWindow.municipalMapState;
      return {wkts:s.focus.shapes.find(s=>s.style_key==="selection")?.wkts,ack:s.geometries.length};
    });
    assert.deepEqual((await native()).wkts,geo.plot.geometry.wkts);
    assert.ok((await native()).ack>0);
    await wait(".map-linked [data-key]");
    assert.doesNotMatch(await get("#near-results").innerText(),/לא נמצאה תשובה ממוקדת/);
    await snap("parcel");
    await click('[data-near="refine"]');await ready();
    assert.equal(await get("#area-region").inputValue(),geo.plot.id);
    await select("region","zone-24425");
    assert.match(await get("#near-results .check").innerText(),/חלקי/);
    await select("region","zone-24424");
    assert.deepEqual((await native()).wkts,geo.yovel.geometry.wkts);
    assert.match(await get("#near-results h2").innerText(),/66 שלבים/);
    await click("#near-clear");await ready();
    await open();await get('#panel [aria-label="בחירת שכונה במפה"]').selectOption("zone-24426");
    await wait(results+"h2");assert.match(await get("#near-results h2").innerText(),/המשושים/);
    await click("#near-clear");await ready();
    await locate("land");await select("filter","cadaster");await snap("land");
    await click("[data-locate]");await wait(results+".study-detail");await snap("land-detail");
    await click('[data-near="study-area"]');await wait(results+"h2");assert.ok((await native()).ack);
    await click("#near-clear");await ready();
    await locate("answers");await snap("answers");await select("filter","point");
    await click("[data-locate]");await wait(results+".study-detail [data-key]");await snap("answers-detail");
    await click("#near-clear");await ready();
    await open();await click("#near-center");await wait(results+"h2");await ready();
    await click("#near-info");await wait(".map-key-help");await snap("key");await close();
    await click("#near-clear");await ready();
    console.log(width,"polygon, boundaries, filters, land, questions, centre and legend passed");
    await locate("changes");
    await click("[data-locate]");await wait(results+".study-detail");await snap("scope");
    const title=await get(".study-detail h2").innerText();
    assert.equal(await get("#top [data-clear-area] span").innerText(),title.trim());
    const allowed=await p.evaluate(async()=>{
      const {load}=await import("./catalog.js"),c=await load();
      const records=[],links=[];
      for(const b of document.querySelectorAll("[data-study-stage]")){
        const event=c.stages.get(b.dataset.id)[+b.dataset.studyStage];
        if(event.record)records.push(event.record);
        else for(const page of event.pages||[])links.push([c.data.source_copies[event.source.sha],page]);
      }
      return {records:[...new Set(records)].sort(),links};
    });
    assert.match(await get('[data-near="ask-study"]').innerText(),/2.*3/);
    assert.equal(await p.locator('[data-study-stage]:has-text("לעיון בלבד")').count(),1);
    await click('[data-near="ask-study"]');
    const input=get("#top textarea");
    assert.ok(await input.evaluate(el=>document.activeElement===el));
    await input.fill("מה מתועד בשלבים האלה במפה?");
    const response=p.waitForResponse("**/context-api/ask");
    await input.press("Enter");
    await response;
    await wait("#near-answer .ask-state");
    assert.equal(sent.length,1);
    const request=sent[0];
    assert.deepEqual((request.record?[request.record]:request.context.records).sort(),allowed.records);
    assert.deepEqual(request.context?.links||[],allowed.links);
    assert.doesNotMatch(JSON.stringify(request),/"(?:pin|geometry|vertices|coordinates|bounds|x|y)"/);
    // Opening the first nearby brief must leave the live map in place.
    await start();
    const frame=get("#near-map");
    await frame.evaluate(f=>f.contentWindow.govmap.zoomToXY(
      {x:266600,y:766332,level:7,marker:false},"map"));
    await p.waitForFunction(()=>{
      const {extent:e,level}=document.querySelector("#near-map").contentWindow.municipalMapState;
      return level===7&&Math.abs((e.xmin+e.xmax)/2-266600)<5;
    });
    const bounds=await frame.boundingBox();
    const pinX=bounds.x+bounds.width/2+35,pinY=bounds.y+bounds.height/2+18;
    if(mobile)await p.touchscreen.tap(pinX,pinY);else await p.mouse.click(pinX,pinY);
    const first=get(results+".nearby-picks .choice");
    await first.waitFor();await ready();
    const before=await camera("#near-map");
    const selection=await frame.evaluate(f=>{
      window.nearbyDocument=f.contentDocument;
      return f.contentWindow.municipalMapState.focus.orientation_ring;
    });
    await first.click();
    await wait("#near-layout #story .brief");
    await snap("nearby-brief");
    assert.ok(await frame.isVisible());
    assert.ok(await frame.evaluate(f=>f.contentDocument===window.nearbyDocument));
    assert.deepEqual(await camera("#near-map"),before);
    assert.deepEqual(await frame.evaluate(f=>f.contentWindow.municipalMapState.focus.orientation_ring),selection);
    assert.doesNotMatch(JSON.stringify(await p.evaluate(()=>history.state)),/mapOrigin|coordinates/);
    await click("#story [data-do=near-list]");
    await first.waitFor();
    assert.deepEqual(await camera("#near-map"),before);

    // A district or isolated parcel can cover the entire screen, even with
    // an active planning layer. Tap inside it to resume a radius search.
    await open();await search("248133");await click('#panel [data-national="248133"]');
    await wait('#panel [data-national="248133"][data-status=enabled]');await close();await ready();
    await click(results+'[data-near="preview"]');await wait("#panel .place-preview");await ready();
    await mapTap(.5+45/bounds.width,.5+22/bounds.height);
    await get("#panel").waitFor({state:"hidden"});await wait(results+".pin-range");await ready();
    assert.deepEqual(await camera("#near-map"),before);
    await click("#near-stories");await wait(results+"[data-locate]");await ready();
    await click(results+"[data-locate]");await wait(results+".study-detail");await ready();
    const parcel=await camera("#near-map");
    // Discover follows the focused project, even though the map tab has
    // no article key. Dismissing it must leave the same selection in place.
    const detail=get(results+".study-detail");
    const projectKey=await detail.locator("[data-near=study-timeline]").getAttribute("data-id");
    const projectTitle=await detail.locator("h2").innerText();
    const mapURL=p.url();
    await click("#top .discover");await wait("#connections");
    assert.equal(await get("#connections-title").innerText(),projectTitle);
    assert.ok(await get(`#connections [data-key="${projectKey}"]`).isVisible());
    assert.ok(await get("#connections .all-topics").isVisible());
    const links=await p.locator("#connections [data-key],#connections [data-doc]").evaluateAll(
      nodes=>nodes.map(n=>n.dataset.key||n.dataset.doc));
    const related=await p.evaluate(async key=>{
      const {load,keyOf}=await import("./catalog.js"),c=await load();
      const questions=c.related(c.describe(c.items.get(key))).map(keyOf);
      const docs=c.stages.get(c.items.get(key).id).map(e=>c.data.source_copies[e.source?.sha]);
      return [key,...questions,...docs];
    },projectKey);
    assert.ok(links.length>1&&links.every(id=>related.includes(id)));
    await p.keyboard.press("Escape");
    await get("#connections").waitFor({state:"hidden"});
    assert.equal(p.url(),mapURL);
    assert.ok(await detail.isVisible());
    assert.deepEqual(await camera("#near-map"),parcel);
    await mapTap(.5,.5);await wait(results+".pin-range");await ready();
    const moved=await frame.evaluate(f=>f.contentWindow.municipalMapState.focus.orientation_ring);
    assert.ok(Math.hypot(moved.x-parcel.x,moved.y-parcel.y)<2*parcel.scale);
    assert.equal((await camera("#near-map")).level,parcel.level);
    assert.equal(await get("#top .discover").getAttribute("aria-controls"),null);
    console.log(width,"contextual discovery and new pin after district and parcel inspection passed");

    // WebKit can reuse the public catalogue module across navigations.
    // Install the private fixture before the new context's first page load.
    await p.close();
    p=await newPage();
    const reviewedFrame=get("#near-map");
    await p.route(base,async r=>{
      const response=await r.fetch();
      await r.fulfill({response,body:(await response.text()).replace("</head>",'<script src="/_account/katzrin.js"></script></head>')});
    });
    for(const ext of ["js","css"])await p.route(url=>url.origin+url.pathname===base+"resident-guide."+ext,r=>r.fulfill({
      path:require("node:path").join(__dirname,"../municipal_website/updates/resident-guide."+ext)}));
    const answer="תשובת בדיקה",reviewedTitle="מה ידוע על המקום שנבחר?";
    await p.route("**/_account/session",r=>r.fulfill({json:{authenticated:true,admin:true}}));
    await p.route(url=>url.origin+url.pathname===base+"catalog.js",async r=>{
      const response=await r.fetch();
      const body=(await response.text()).replace('resource("/progress-timeline/reviewed.json")',
        "window.localKatzrin.catalogue($&)");
      await r.fulfill({response,body});
    });
    await p.route("**/_account/katzrin-reader",r=>r.fulfill({json:{
        events:{},issues:[],source_formats:{},approved:true,as_of:"01.01.2026",interests:[],notices:[],
        continuing:{places:[{id:"zone-24424",projects:[{project:"fixture",feature:{id:"zone-24424"}}]}],
          collections:[],checks:[],windows:[]},
        projects:[{id:"fixture",label:"בדיקת בחירה",questions:[{id:"fixture:nearby",title:reviewedTitle,
          versions:[{answer,decisions:[],proof:[],revision:"test"}]}]}]}}));

    await start();
    await open();await get('#panel [aria-label="בחירת שכונה במפה"]').selectOption("zone-24424");
    await wait(results+'[data-id="fixture:nearby"]');await ready();
    const cameraBefore=await camera("#near-map");
    await reviewedFrame.evaluate(f=>window.nearbyDocument=f.contentDocument);
    await click(results+'[data-id="fixture:nearby"]');
    await wait("#near-layout #story .brief");
    assert.equal(await get("#story #heading").innerText(),reviewedTitle);
    assert.equal(await get("#story .what dd").innerText(),answer);
    assert.ok(await reviewedFrame.evaluate(f=>f.contentDocument===window.nearbyDocument));
    assert.deepEqual(await camera("#near-map"),cameraBefore);
    await click("#story [data-do=near-list]");await wait(results+'[data-id="fixture:nearby"]');
    assert.deepEqual(errors,[]);
    console.log(width,"selected project scope",request.scope,allowed.records.length,"records",allowed.links.length,"pages");
  }catch(e){
    if(process.env.OUT)await p.screenshot({path:process.env.OUT+"/"+width+"-error.png"}).catch(()=>{});
    throw e;
  }finally{await browser.close();}
}
(async()=>{
  for(const tuple of [[chromium,1440,900],[webkit,390,844],[webkit,320,640]])await check(...tuple);
})().catch(e=>{console.error(e);process.exitCode=1;});
