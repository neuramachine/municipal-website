// Exercise the Reader timeout logic with an isolated clock and the real provider owner.
'use strict';
const {test}=require('node:test');
const assert=require('node:assert/strict');
const {readFileSync}=require('node:fs');
const vm=require('node:vm');
const source=readFileSync(require.resolve('../../municipal_website/site/map-focus.js'),'utf8');

function start(){
  let now=0;
  const timers=new Map(),switches=[];
  const frame={dataset:{},closest:()=>null,contentWindow:{
    postMessage(){},location:{replace:url=>switches.push(url)}
  }};
  const ctx=vm.createContext({top:{},location:{origin:'http://127.0.0.1'},performance:{now:()=>now},
    setTimeout(fn,delay){timers.set(fn,now+delay);return fn;},
    clearTimeout(fn){timers.delete(fn);}
  });
  vm.runInContext(source,ctx);
  const owner=ctx.MunicipalMapFocus.mapProvider(frame,{dataset:{},addEventListener(){}},()=>null);
  owner.send({requestId:1,focus:{camera_key:'view'}});
  function tick(ms,status,extra={}){
    now=ms;
    for(const [fn,due] of timers)if(due<=now){timers.delete(fn);fn();}
    if(status)owner.accept({requestId:1,status,...extra});
  }
  tick(0,'starting');
  return {tick,switches};
}

test('a slow SDK, confirmed camera and drawing can finish in the original GovMap document',()=>{
  const {tick,switches}=start();
  tick(500,'frame_loaded');
  tick(2400,'frame_loaded',{complete:true});
  tick(6100,'provider_ready');
  tick(9900,'camera_ready');
  tick(15600,'rendered');
  tick(30000);
  assert.deepEqual(switches,[]);
});

test('a blank, stalled or abandoned map still falls back once',()=>{
  for(const [milestones,deadline] of [
    [[],3750],[[[900,'frame_loaded']],5400],
    [[[900,'frame_loaded',{complete:true}]],10000],
    [[[700,'provider_ready'],[1400,'camera_ready']],8900]
  ]){
    const {tick,switches}=start();
    for(const args of milestones)tick(...args);
    tick(deadline-50,'camera_ready',{requestId:2});
    tick(deadline-20,'provider_ready',{epoch:'old'});
    tick(deadline-10,'camera',{camera:{level:4}});
    assert.equal(switches.length,0);
    tick(deadline);
    tick(deadline+30000);
    assert.equal(switches.length,1);
    assert.match(switches[0],/mode=local/);
  }
});
