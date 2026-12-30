// Real host with an isolated clock. Only the iframe's browser boundary is stubbed.
const {test}=require("node:test");
const assert=require("node:assert/strict");
const {readFileSync}=require("node:fs");
const vm=require("node:vm");
const source=readFileSync(require.resolve("../../municipal_website/site/map-focus.js"),"utf8");

function host(t){
  t.mock.timers.enable({apis:["setTimeout","Date"],now:0});
  const events=[],replacements=[],sent=[],moves=[];
  const button=new EventTarget(),controller=new AbortController();
  button.dataset={};
  const frame={dataset:{},getClientRects:()=>[{}],contentWindow:{
    location:{replace:url=>replacements.push(new URL(url,"http://reader.test"))},
    postMessage:msg=>sent.push(msg),govmap:{zoomToXY:v=>moves.push(v)}
  }};
  const ctx=vm.createContext({top:{},document:{hidden:false},location:{origin:"http://reader.test"},
    performance:{now:Date.now},setTimeout,clearTimeout,
    municipalDiagnostic(code,id,elapsed){events.push({code,elapsed});return id||"incident";}});
  vm.runInContext(source,ctx);
  const owner=ctx.MunicipalMapFocus.mapProvider(frame,button,()=>"example",null,controller.signal);
  const send=(id=1,key="original")=>owner.send({requestId:id,focus:{camera_key:key}});
  const accept=(status,other={})=>owner.accept({status,requestId:1,...other});
  const tick=ms=>t.mock.timers.tick(ms);
  send();
  return {owner,button,events,replacements,sent,moves,controller,send,accept,tick};
}

for(const milestone of ["starting","frame_loaded","provider_ready","camera_ready","layers_loading"]){
  test("35 s inactivity after "+milestone+" ignores unrelated events",t=>{
    const h=host(t);
    h.accept("starting");
    if(milestone!=="starting"){h.tick(34000);h.accept(milestone);}
    h.tick(34999);
    h.accept("camera_ready",{requestId:0});
    h.accept("provider_ready",{epoch:"old"});
    h.accept("camera",{camera:{x:200000,y:700000,level:6}});
    assert.deepEqual(h.replacements,[]);
    assert.deepEqual(h.events,[]);
    h.tick(1);
    assert.deepEqual(h.events.map(e=>e.code),["provider_timeout"]);
    h.tick(1000);
    assert.equal(h.replacements.length,1);
    const url=h.replacements[0];
    assert.equal(url.pathname,"/govmap-focus.html");
    assert.equal(url.searchParams.get("v"),"1");
    assert.equal(url.searchParams.get("mode"),h.button.dataset.provider);
    assert.equal(h.accept("rendered"),false,"old frame cannot resolve a new attempt");
    assert.equal(h.accept("ready",{epoch:"1"}),true);
    h.send(2);
    assert.equal(h.sent.at(-1).epoch,"1");
    assert.equal(h.sent.at(-1).local,h.owner.local);
    assert.equal(h.sent.at(-1).restore.level,6);
    assert.equal(h.accept("rendered",{epoch:"1",requestId:2}),true);
    assert.equal(h.events.at(-1).code,h.owner.local?"local_fallback":"recovered");
    h.tick(60000);
    assert.equal(h.replacements.length,1);
    t.diagnostic("Recovered via "+url.searchParams.get("mode"));
  });
}

test("host navigation waits 15 s for the matching camera and restores the requested move",t=>{
  const h=host(t),view={x:200012,y:700003,level:9};
  h.accept("rendered");h.owner.move(view);
  h.tick(14999);h.accept("camera",{requestId:0,camera:view});
  assert.deepEqual(h.moves,[view]);assert.deepEqual(h.events,[]);
  h.tick(1);
  assert.equal(h.events[0].code,"provider_timeout");
  h.tick(1000);
  assert.equal(h.replacements.length,1);
  h.accept("ready",{epoch:"1"});h.send(2);
  assert.deepEqual(h.sent.at(-1).restore,view);
});

test("confirmed move cancels recovery, deliberate switch retains the camera only for the same selection",t=>{
  const h=host(t),camera={x:190001,y:710003,level:8};
  h.accept("starting");h.accept("rendered");h.owner.move(camera);
  h.tick(14999);h.accept("camera",{camera});h.tick(60000);
  assert.deepEqual(h.replacements,[]);
  h.button.dispatchEvent(new Event("click"));
  assert.equal(h.replacements[0].searchParams.get("mode"),"local");
  h.accept("ready",{epoch:"1"});h.send(2);
  assert.deepEqual(h.sent.at(-1).restore,camera);
  h.accept("rendered",{epoch:"1",requestId:2});
  h.button.dispatchEvent(new Event("click"));
  assert.equal(h.replacements[1].searchParams.get("mode"),"govmap");
  h.accept("ready",{epoch:"2"});h.send(3,"another");
  assert.equal(h.sent.at(-1).restore,null);
});

test("abandoning the host cancels pending start, move and retry timers",t=>{
  const h=host(t);
  h.accept("starting");h.owner.move({x:200020,y:700150,level:5});
  h.controller.abort();h.tick(90000);
  h.owner.retry();h.send(2);
  assert.deepEqual(h.events,[]);
  assert.deepEqual(h.replacements,[]);
  assert.equal(h.sent.length,1);
});
