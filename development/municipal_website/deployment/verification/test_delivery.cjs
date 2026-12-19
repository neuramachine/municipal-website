'use strict';
const {test}=require('node:test');
const assert=require('node:assert/strict');
const {deliveredPair}=require('./journeys_v2/recovery.cjs');

test('a discarded catalogue needs two completed direct transfers and the native view in that document',()=>{
  for(const fault of ['none','transport','xhr','error','language','viewer','missing','order','phase','cancel',
                      'early','selection','geometry','imagery','replacement','redirect','abandoned','before click','no selection']){
    const pair=[false,true].map(auth=>({auth,valid:true,language:'he',done:true,status:200}));
    const view={selected:1,afterReplacement:true,primary:true,geometry:true,layers:true,background:0};
    const doc={catalogue:pair,cancels:1,images:new Set([0]),renders:[view]};
    const active={doc:fault==='abandoned'?{}:doc,start:fault==='before click'?1:0};
    if(fault==='no selection')view.selected=0;
    const [a,b]=pair;
    const checks=new Map(pair.map((x,i)=>[x,{doc,issued:i+1,key:String(i),complete:12,status:200,direct:true,phase:'area'}]));
    const bad=checks.get(b);
    if(fault==='transport')a.failed=true;
    if(fault==='xhr')a.done=false;
    if(fault==='error')b.status=502;
    if(fault==='language')b.language='en';
    if(fault==='viewer')bad.doc={};
    if(fault==='missing')bad.complete=null;
    if(fault==='order')bad.issued=0;
    if(fault==='phase')bad.phase='records';
    if(fault==='cancel')doc.cancels=2;
    if(fault==='early')view.afterReplacement=false;
    if(fault==='selection')view.layers=false;
    if(fault==='geometry')view.geometry=false;
    if(fault==='imagery')doc.images.clear();
    if(fault==='replacement')b.auth=false;
    if(fault==='redirect')bad.direct=false;
    assert.equal(!!deliveredPair(doc,checks,true,active),fault==='none',fault);
    assert.equal(deliveredPair(doc,checks,false,active),undefined);
    doc.cancels=0;
    assert.equal(!!deliveredPair(doc,checks,false,active),fault==='none'||fault==='cancel',fault);
  }
});
