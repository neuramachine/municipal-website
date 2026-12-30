// No server, key or network required. Run the production iframe in Chromium.
const {test,before,after}=require("node:test");
const assert=require("node:assert/strict");
const {join}=require("node:path");
const {chromium}=require("playwright");
const {mockGovMap}=require("./govmap-fixture.cjs");
const site=join(__dirname,"../../municipal_website/site");
const origin="http://reader.test";
let browser;
before(async()=>{browser=await chromium.launch();});
after(async()=>{await browser?.close();});

const polygon="POLYGON((199900 699900,200100 699900,200100 700100,199900 699900))";
function selection(requestId=1,extra={}){
  return {type:"municipal-map-focus",requestId,supervised:true,decision_places:true,
    public_url:"https://www.govmap.gov.il/",layers:[],pick_location:true,
    focus:{center:{x:200000,y:700000,crs:2039},level:7,radius_m:0,kind:"resident-question",
      camera_key:"test",shapes:[{type:"polygon",style_key:"selection",color:"#6854ac",wkts:[polygon]}]},
    ...extra};
}

async function viewer(t,options={}){
  const page=await browser.newPage(),errors=[];
  t.after(async()=>{await page.close();assert.deepEqual(errors,[]);});
  page.setDefaultTimeout(4000);
  page.on("pageerror",e=>errors.push(e.message));
  await page.route("**/*",route=>{
    const url=new URL(route.request().url());
    if(url.origin===origin){
      if(url.pathname==="/")return route.fulfill({contentType:"text/html",body:`<!doctype html>
        <script src="/map-focus.js"></script>
        <script>window.messages=[];addEventListener("message",e=>messages.push(e.data));</script>
        <iframe data-provider="govmap" width="720" height="480" src="/govmap-focus.html?layout=inline"></iframe>`});
      if(["/govmap-focus.html","/govmap-focus.js","/map-focus.js"].includes(url.pathname))
        return route.fulfill({path:join(site,url.pathname)});
    }
    errors.push("Unexpected request "+url.origin+url.pathname);
    return route.abort();
  });
  if(options.tiles)await page.addInitScript(()=>{
    const fetch=window.fetch;
    window.fetch=(url,opts)=>fetch(url,opts).catch(error=>{
      if(String(url).startsWith("https://basemaps.govmap.gov.il/"))window.firstProbeFailed=true;
      throw error;
    });
  });
  const requests=await mockGovMap(page,options);
  const start=new Date("2026-01-01T12:00:00Z");
  await page.clock.install({time:start});
  await page.clock.pauseAt(new Date(+start+1000));
  await page.goto(origin);
  const frame=page.frames().find(f=>f.url().includes("govmap-focus.html"));
  const status=(name,id=1)=>page.waitForFunction(([name,id])=>
    messages.some(m=>m.status===name&&m.requestId===id),[name,id]);
  const calls=name=>frame.evaluate(name=>(window.sdkFixture?.calls||[]).filter(c=>c.name===name).map(c=>c.params),name);
  const called=(name,n=1)=>frame.waitForFunction(([name,n])=>
    window.sdkFixture?.calls.filter(c=>c.name===name).length>=n,[name,n]);
  const send=message=>page.evaluate(m=>frames[0].postMessage(m,location.origin),message);
  await page.waitForFunction(()=>messages[0]?.status==="ready");
  return {page,frame,requests,send,calls,called,status,
    tick:ms=>page.clock.runFor(ms),state:()=>frame.evaluate(()=>municipalMapState),
    release:()=>frame.evaluate(()=>sdkFixture.release()),
    set:patch=>frame.evaluate(p=>Object.assign(sdkFixture.options,p),patch),
    events:()=>page.evaluate(()=>messages.map(m=>[m.status,m.requestId]))};
}

test("a transferred pin waits for the measured scale even at the correct center and level",async t=>{
  const v=await viewer(t,{hold:"zoom"});
  const request=selection();
  request.focus.pin_resolution=await v.frame.evaluate(level=>MunicipalMapFocus.metersPerPixel(level),request.focus.level);
  await v.send(request);await v.called("zoom");
  const [target]=await v.calls("zoom");
  await v.frame.evaluate(view=>sdkFixture.extent(view),{...target,scale:request.focus.pin_resolution*.93});
  await v.tick(240);
  assert.deepEqual(await v.calls("draw"),[]);
  assert.ok(!(await v.events()).some(([status])=>status==="camera_ready"||status==="rendered"));
  await v.release();await v.tick(60);await v.status("rendered");
  assert.equal((await v.calls("draw")).length,1);
  assert.equal((await v.calls("zoom")).length,1);
});

test("slow creation, camera and geometry must each be acknowledged before rendering",async t=>{
  const v=await viewer(t,{hold:"create"});
  await v.send(selection());await v.called("create");
  await v.tick(19999);
  assert.equal((await v.state()).status,"starting");
  assert.deepEqual(await v.calls("zoom"),[]);
  await v.set({hold:"zoom"});await v.release();await v.called("zoom");
  await v.tick(5900);
  assert.equal((await v.state()).status,"provider_ready");
  assert.deepEqual(await v.calls("draw"),[]);
  await v.set({hold:"draw"});await v.release();await v.tick(60);await v.called("draw");
  await v.tick(9900);
  assert.equal((await v.state()).status,"camera_ready");
  await v.release();await v.status("rendered");
  assert.deepEqual((await v.events()).map(([status])=>status),
    ["ready","starting","provider_ready","camera","camera_ready","rendered"]);
  const [create]=await v.calls("create");
  assert.deepEqual([create.target,create.language,create.layers,create.visibleLayers],["map","he",[],[]]);
  const [draw]=await v.calls("draw");
  assert.equal(draw.geometryType,"polygon");
  assert.deepEqual(draw.wkts,[polygon]);
  assert.equal(draw.clearExisting,false);
  assert.deepEqual((await v.state()).geometries,draw.names);
  assert.equal(await v.frame.locator("svg,canvas,#map > *").count(),0,"no separate polygon overlay");
});

for(const [part,sdkFailures,configFailures,expected] of [
  ["SDK",1,0,"rendered"],["configuration",0,1,"rendered"],
  ["SDK",2,0,"fallback"],["configuration",0,2,"fallback"]
])test(part+" failing "+(sdkFailures||configFailures)+" time(s) → "+expected,async t=>{
  const v=await viewer(t,{sdkFailures,configFailures});
  await v.send(selection());await v.status(expected);
  assert.equal(v.requests.sdk,sdkFailures?2:1);
  assert.equal(v.requests.config,configFailures?2:1);
  assert.equal(await v.frame.locator("#fallback").count(),0,"supervised viewer must notify the host");
  assert.equal((await v.calls("create")).length,expected==="rendered"?1:0);
});

test("a rejected creation fails promptly and a fresh selection can recover",async t=>{
  const v=await viewer(t,{reject:"create"});
  await v.send(selection());await v.status("fallback");
  assert.match((await v.state()).fallback_reason,/startup/);
  await v.set({reject:null});await v.send(selection(2));await v.status("rendered",2);
  assert.equal((await v.calls("create")).length,2);
});

test("a silent onLoad times out at 20 s, and its late callback cannot claim success",async t=>{
  const v=await viewer(t,{hold:"create"});
  await v.send(selection());await v.called("create");
  await v.tick(19999);assert.equal((await v.state()).status,"starting");
  await v.tick(1);await v.status("fallback");
  await v.release();await v.tick(1000);
  assert.equal((await v.state()).status,"fallback");
  assert.deepEqual(await v.calls("zoom"),[]);
});

for(const [stage,ms] of [["zoom",6060],["draw",10000]])test("stalled "+stage+" gets one bounded retry",async t=>{
  const v=await viewer(t,{hold:stage});
  await v.send(selection());await v.called(stage);
  await v.tick(ms-1);
  assert.equal((await v.calls(stage)).length,1);
  await v.tick(350);assert.equal((await v.calls(stage)).length,1);
  await v.tick(1);await v.called(stage,2);
  await v.tick(ms);await v.status("fallback");
  await v.tick(11000);
  assert.equal((await v.calls(stage)).length,2);
  assert.deepEqual((await v.state()).geometries,[]);
  assert.ok(!(await v.events()).some(([s])=>s==="rendered"));
});

test("incomplete replacement cannot erase the last confirmed polygon",async t=>{
  const v=await viewer(t);
  await v.send(selection());await v.status("rendered");
  const previous=(await v.state()).geometries;
  await v.set({incomplete:true});
  const next=selection(2);
  next.focus.shapes[0].wkts.push("POLYGON((200000 700000,200040 700000,200040 700040,200000 700000))");
  await v.send(next);await v.called("clear");
  await v.tick(350);await v.status("fallback",2);
  assert.deepEqual((await v.state()).geometries,previous);
  const draws=await v.calls("draw");
  assert.deepEqual(await v.calls("clear"),draws.slice(1).map(d=>d.names));
  await v.set({incomplete:false});
  await v.send({...next,requestId:3});await v.status("rendered",3);
  assert.deepEqual((await v.calls("clear")).at(-1),previous);
  assert.equal((await v.state()).geometries.length,2);
});

test("rapid navigation discards stale drawings and click events, preserving the newest camera",async t=>{
  const v=await viewer(t,{hold:"draw"});
  await v.send(selection());await v.called("draw");
  const next=selection(2);
  next.focus.center.x+=500;next.focus.camera_key="second";
  next.focus.shapes=[{type:"line",wkts:["LINESTRING(200400 700000,200500 700000)"],color:"#6854ac"}];
  await v.send(next);
  await v.frame.evaluate(()=>sdkFixture.pick(200000,700000));
  await v.set({hold:null});await v.release();await v.status("rendered",2);
  assert.deepEqual((await v.events()).filter(([s])=>s==="rendered"),[["rendered",2]]);
  const [first,second]=await v.calls("draw");
  assert.deepEqual(await v.calls("clear"),[first.names]);
  assert.equal(second.geometryType,"line");
  assert.deepEqual((await v.state()).geometries,second.names);
  assert.equal((await v.calls("zoom")).at(-1).x,200500);
  await v.frame.evaluate(()=>{sdkFixture.pick(34,32,4326);sdkFixture.pick(200615,700115);});
  await v.page.waitForFunction(()=>messages.some(m=>m.type==="municipal-map-object"));
  const picks=await v.page.evaluate(()=>messages.filter(m=>m.type==="municipal-map-object"));
  assert.equal(picks.length,1);
  assert.deepEqual([picks[0].point,picks[0].requestId,picks[0].level],[{x:200615,y:700115},2,7]);
});

test("duplicate, foreign-epoch and malformed requests do not change the selection",async t=>{
  const v=await viewer(t);
  await v.send(selection());await v.status("rendered");
  for(const change of [{requestId:1},{epoch:"old"},{focus:{level:5,radius_m:50001}},
    {layers:["two words"]},{public_url:"https://example.invalid/"}]){
    await v.send(selection(2,change));
  }
  await v.send(selection(3,{background:1}));await v.status("rendered",3);
  await v.send(selection(4,{background:0}));await v.status("rendered",4);
  assert.deepEqual((await v.events()).filter(([s])=>s==="starting").map(([,id])=>id),[1,3,4]);
  assert.deepEqual(await v.calls("background"),[1,0]);
  assert.equal((await v.calls("zoom")).length,1);
  assert.equal((await v.calls("draw")).length,1);
});

test("add, combine, remove and re-add layers without losing the selection or zoom",async t=>{
  const v=await viewer(t,{ids:{fixture_new:999001}});
  await v.send(selection());await v.status("rendered");
  await v.frame.evaluate(()=>sdkFixture.extent({x:200030,y:700110,level:9}));
  const before=await v.state();
  const a="parcel_all",b="sub_gush_all",c="fixture_new";
  for(const [id,layers] of [[2,[a,a]],[3,[a,b,c]],[4,[c]],[5,[]],[6,[c]]]){
    await v.send(selection(id,{layers}));await v.status("rendered",id);
    const state=await v.state();
    assert.deepEqual(state.layers,[...new Set(layers)]);
    assert.deepEqual(state.layer_statuses,state.layers.map(alias=>({alias,status:"enabled"})));
    assert.deepEqual(state.extent,before.extent);
    assert.deepEqual(state.geometries,before.geometries);
  }
  assert.deepEqual(await v.calls("lookup"),[[a],[b,c]]);
  assert.deepEqual(await v.calls("visible"),[
    {on:[a],off:[]},{on:[a,b,c],off:[]},{on:[c],off:[a,b]},{on:[],off:[c]},{on:[c],off:[]}
  ]);
  assert.deepEqual((await v.calls("opacity")).map(o=>o.opacity),[65,35,35,100,100,100]);
  assert.equal((await v.calls("zoom")).length,1);
  assert.equal((await v.calls("draw")).length,1);
});

test("retry missing aliases only, preserve good ones and require native visibility",async t=>{
  const v=await viewer(t,{missing:["school"],unconfirmed:["ravkav"]});
  const layers=["parcel_all","school","ravkav"];
  await v.send(selection(1,{layers}));await v.called("lookup");
  await v.tick(900);await v.called("visible");
  await v.tick(3480);
  assert.equal((await v.state()).status,"layers_loading");
  await v.tick(60);await v.status("rendered");
  assert.deepEqual(await v.calls("lookup"),[layers,["school"],["school"]]);
  const partial=await v.state();
  assert.deepEqual(partial.layers,["parcel_all"]);
  assert.deepEqual(partial.layer_statuses.map(r=>r.status),["enabled","unavailable","unconfirmed"]);
  assert.ok(partial.geometries.length);
  await v.set({missing:[],unconfirmed:[]});
  await v.send(selection(2,{layers}));await v.status("rendered",2);
  assert.deepEqual((await v.state()).layers,layers);
  assert.deepEqual((await v.calls("lookup")).at(-1),["school"]);
});

for(const late of [true,false])test("shared catalogue deadline with "+(late?"late first response":"two stalled lookups"),async t=>{
  const v=await viewer(t,{hold:"lookup"});
  await v.send(selection(1,{layers:["school"]}));await v.called("lookup");
  await v.tick(2599);assert.equal((await v.calls("lookup")).length,1);
  await v.tick(1);await v.called("lookup",2);
  await v.tick(2399);assert.equal((await v.state()).status,"layers_loading");
  if(late)await v.release();
  else {
    // Last in-flight lookup expires at 5 s. The loop may finish its
    // 600 ms backoff, but must not send a third lookup after the deadline.
    await v.tick(601);
  }
  await v.status("rendered");
  assert.equal((await v.state()).layer_statuses[0].status,late?"enabled":"unavailable");
  await v.release();await v.tick(5000);
  assert.equal((await v.calls("lookup")).length,2);
  assert.deepEqual((await v.state()).layers,late?["school"]:[]);
});

test("a missing catalogue reports directory failure, distinct from an absent layer",async t=>{
  const v=await viewer(t,{noDirectory:true});
  await v.send(selection(1,{layers:["school"]}));await v.called("lookup");
  await v.tick(900);await v.status("directory_failed");
  assert.equal((await v.calls("lookup")).length,3);
  assert.deepEqual(await v.calls("visible"),[]);
  assert.ok(!(await v.events()).some(([s])=>s==="rendered"));
});

test("a late lookup cannot re-enable a layer the resident already removed",async t=>{
  const v=await viewer(t,{hold:"lookup"});
  await v.send(selection(1,{layers:["school"]}));await v.called("lookup");
  await v.send(selection(2,{layers:["ravkav"]}));
  await v.set({hold:null});await v.release();await v.status("rendered",2);
  assert.deepEqual(await v.calls("visible"),[{on:["ravkav"],off:[]}]);
  assert.deepEqual((await v.state()).layers,["ravkav"]);
});

for(const outcome of ["reachable","partial","failed"])test("basemap transport "+outcome,async t=>{
  const v=await viewer(t,{tiles:n=>outcome==="reachable"||outcome==="partial"&&n>1});
  await v.send(selection());await v.status("rendered");
  await v.frame.waitForFunction(()=>municipalMapState.backgroundHealth==="checking");
  await v.tick(260);
  if(outcome!=="reachable"){
    // Synchronize with the browser's failed fetch before advancing the recheck.
    await v.frame.waitForFunction(()=>window.firstProbeFailed);
    await v.tick(1150);
  }
  await v.frame.waitForFunction(expected=>municipalMapState.backgroundHealth===expected,outcome);
  assert.equal(v.requests.tiles.length,outcome==="reachable"?1:4);
  if(outcome==="failed")await v.status("background_failed");
  else assert.equal((await v.state()).status,"rendered");
});

test("two stalled SDK downloads each expire after 10 s without fetching the configuration again",async t=>{
  const v=await viewer(t);
  const blocked=[];
  await v.page.route("**/govmap/api/govmap.api.js",route=>{blocked.push(route);});
  // Chromium can coalesce requests for the same script. Track the actual
  // script attempts, independently of the number of network requests.
  const script=v.frame.locator('script[src$="/govmap.api.js"]');
  await Promise.all([v.page.waitForRequest("**/govmap/api/govmap.api.js"),v.send(selection())]);
  const first=await script.elementHandle();
  await v.tick(9999);
  assert.ok(await first.evaluate(el=>el.isConnected));
  await v.tick(1);
  assert.ok(!await first.evaluate(el=>el.isConnected));
  const second=await script.elementHandle();
  await v.tick(9999);
  assert.equal((await v.state()).status,"starting");
  await v.tick(1);await v.status("fallback");
  assert.ok(!await second.evaluate(el=>el.isConnected));
  assert.equal(await script.count(),0);
  assert.ok(blocked.length>=1&&blocked.length<=2);
  assert.equal(v.requests.config,1);
  await Promise.all(blocked.map(route=>route.abort()));
  assert.deepEqual(await v.calls("create"),[]);
});

test("zoom-limited and hidden layers keep their selection without pretending to be active",async t=>{
  const v=await viewer(t);
  const layers=["school","parcel_all"];
  const context={mode:"context",pointLayers:["school"]};
  const cases=[
    [context,["zoom","enabled"],["parcel_all"]],
    [{mode:"focus"},["hidden","hidden"],[]],
    [{mode:"all"},["enabled","enabled"],layers]
  ];
  for(const [i,[density,expected,visible]] of cases.entries()){
    await v.send(selection(i+1,{layers,density}));await v.status("rendered",i+1);
    const state=await v.state();
    assert.deepEqual(state.layers,visible);
    const reports=Object.fromEntries(state.layer_statuses.map(r=>[r.alias,r.status]));
    assert.deepEqual(layers.map(k=>reports[k]),expected);
  }
  assert.deepEqual(await v.calls("lookup"),[["parcel_all"],["school"]]);
  assert.equal((await v.calls("zoom")).length,1);
  assert.equal((await v.calls("draw")).length,1);
});
