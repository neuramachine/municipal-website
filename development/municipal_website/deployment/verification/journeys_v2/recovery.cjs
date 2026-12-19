'use strict';
// Resident journeys check what rendered. The separate startup check in
// dual_readiness still requires a healthy catalogue and both native backgrounds.
const assert=require('node:assert/strict');
const {purpose,replacement}=require('../../../../municipal_reader/verification/map-retry.cjs');
const gov='https://www.govmap.gov.il';
function observeExperience(page,lookup){
  const requests=new WeakMap(),failures=[];
  page.on('request',req=>{
    if(new URL(req.url()).origin!==gov||req.redirectedFrom())return;
    const doc=lookup.instance(req.frame());
    if(doc)requests.set(req,{doc,kind:purpose(req),at:doc.renders.length});
  });
  page.on('response',res=>{
    const req=res.request(),item=requests.get(req);
    if(!item||res.status()<500||res.status()>599||res.fromServiceWorker())return;
    item.status=res.status();
    failures.push({req,item});
  });
  page.on('requestfinished',req=>{
    const item=requests.get(req);
    if(item)item.finished=true;
  });
  // Invoke after every resident assertion. Do not spend a retry on an HTTP
  // warning or consume a cancellation, unrelated exception or Reader error.
  return function verify(errors,record=()=>{},archiveOverview=null){
    const warnings=[],expected=[];
    for(const {req,item:{doc,kind,status,finished,at}} of failures.splice(0)){
      // Use the view acknowledged after this request, or the active view
      // if the SDK fetched a background resource after rendering.
      const view=doc.renders[at]||doc.renders.at(-1);
      const overview=doc===archiveOverview&&doc.images.has(0)&&!doc.renders.length;
      assert(finished&&(overview||view?.primary&&view.geometry&&view.layers&&doc.images.has(view.background)),
        'Missing same-document map, selection or native imagery');
      assert(!doc.cancels||replacement(doc),'Missing same-document cancellation proof');
      const gets=doc.cancels?doc.catalogue.slice(1):doc.catalogue;
      assert(gets.length&&gets.every(c=>c.done&&c.valid&&!c.failed)&&gets.some(c=>c.status===200),
        'No successful catalogue in this map');
      const catalogue=kind==='public'||kind==='authenticated';
      if(catalogue){
        assert(status===502&&doc.rejections===1&&gets.includes(lookup(req))&&gets.length===2&&
          !gets[0].auth&&gets[1].auth,'Unattributed catalogue response');
        expected.push('Browser exception: HTTP 502');
      }
      expected.push(status+' '+kind+(catalogue?' /api/layers-catalog/baseLayers':''));
      const warning={host:'www.govmap.gov.il',status,kind,provider:overview?'archive overview':'govmap',
        background:overview?0:view.background,image:true,geometry:view?.geometry,layers:view?.layers,catalogue:gets.map(c=>c.status),rejection:catalogue};
      record(req,warning);
      warnings.push(warning);
    }
    if(expected.length){
      assert.deepEqual(errors.filter(e=>e!=='CanceledError: canceled').sort(),expected.sort());
      for(const error of expected)errors.splice(errors.indexOf(error),1);
      console.warn('WARNING verified map despite GovMap response',JSON.stringify(warnings));
    }
    return warnings;
  };
}
// Axios can discard a result after both real HTTP transfers succeeded.
// This is evidence for ONE independent replay, never a successful attempt.
function deliveredPair(doc, observed, cancelled, active){
  if(!doc||doc.cancels!==Number(cancelled)||doc.catalogue.length!==2||doc.rejections)return;
  const [first,auth]=doc.catalogue;
  if(first.auth||!auth.auth||!first.language||first.language!==auth.language)return;
  const pair=doc.catalogue.map(c=>observed.get(c));
  if(!doc.catalogue.every((c,i)=>c.valid&&c.done&&!c.failed&&c.status===200&&
      pair[i]?.direct&&pair[i].status===200&&pair[i].complete&&pair[i].doc===doc))return;
  const [a,b]=pair;
  if(a.phase!==b.phase||a.issued>=b.issued||!a.key||!b.key)return;
  const area=a.phase==='area';
  if(area&&doc!==active?.doc)return;
  if(!doc.images.has(0)||!doc.renders.some((v,i)=>v.afterReplacement&&v.primary&&v.geometry&&
      v.layers&&v.background===0&&(!area||i>=active.start&&v.selected===1)))return;
  // Compare the complete requests only in memory.
  return {keys:[a.key,b.key],proof:{phase:a.phase,completed:[a.status,b.status],background:'street',
    geometry:true,layers:true,provider:'govmap',activeSelection:area}};
}
module.exports={observeExperience,deliveredPair};
