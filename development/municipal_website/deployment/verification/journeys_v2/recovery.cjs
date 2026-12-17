'use strict';
// A completed journey may request one fresh context. The same response on a
// different map, or a later success on the original page, gives no credit.
const assert=require('node:assert/strict'),crypto=require('node:crypto');
const {purpose,replacement}=require('../../../../municipal_reader/verification/map-retry.cjs');
const gov='https://www.govmap.gov.il',path='/api/layers-catalog/baseLayers';
const services=new Map([
  ['/api/layers-catalog/configuration/maintenanceAlert','maintenance notice'],
  ['/api/personal-workspace/workspaces','personal workspace'],
  ['/api/layers-catalog/configuration/featureFlags','feature flags'],
  ['/api/layers-catalog/api/auth','guest account']
]);
const secret=crypto.randomBytes(32);
function watch(page,lookup,base){
  const documents=new Map(),entries=[],reads=[],index=new WeakMap();
  page.on('framenavigated',frame=>{
    if(frame.parentFrame()?.url().split('?')[0]!==base+'/govmap-focus.html')return;
    const doc=lookup.instance(frame);
    if(doc&&!documents.has(doc))documents.set(doc,documents.size+1);
  });
  function track(req,rec){
    const u=new URL(req.url());
    if(u.origin!==gov||req.redirectedFrom()||req.frame().parentFrame()?.url().split('?')[0]!==base+'/govmap-focus.html')return;
    const kind=purpose(req),service=u.pathname===path?kind:services.get(u.pathname);
    if(!service)return;
    const guest=service==='guest account';
    if(guest?(kind!=='provider account'||req.method()!=='POST'||req.resourceType()!=='fetch'||u.search):
       (req.method()!=='GET'||req.resourceType()!=='xhr'))return;
    const doc=lookup.instance(req.frame());
    if(!documents.has(doc))return;
    const resource=crypto.createHmac('sha256',secret).update(req.url()).update('\0').update(req.postDataBuffer()||'').digest('hex');
    Object.assign(rec,{document:documents.get(doc),service,kind,method:req.method(),type:req.resourceType(),resource});
    if(guest)reads.push(req.allHeaders().then(h=>{rec.anonymous=!('authorization' in h||'cookie' in h);},()=>{rec.anonymous=false;}));
    entries.push({rec,doc,item:lookup(req)});
    index.set(req,rec);
  }
  page.on('response',res=>{
    const rec=index.get(res.request());
    if(!rec)return;
    rec.direct=!res.fromServiceWorker();
    if(rec.service==='feature flags'&&res.status()===200){
      reads.push(res.json().then(({data})=>{
        rec.settings=!!data&&typeof data==='object'&&!Array.isArray(data)&&Object.keys(data).length>0&&
          Object.values(data).every(v=>typeof v==='boolean');
      }).catch(()=>{rec.settings=false;}));
    }
  });
  async function verify(target,initial){
    await Promise.all(reads);
    const matches=entries.filter(({rec:r})=>r.document===target.document&&r.service===target.service);
    assert.equal(matches.length,1);
    const [{rec:hit,doc,item}]=matches;
    const guest=target.service==='guest account',catalogue=['public','authenticated'].includes(target.service);
    assert(hit.direct&&hit.resource===target.resource&&hit.complete&&!hit.failure&&
      hit.status===(initial?502:guest?401:200)&&(initial||hit.service!=='feature flags'||hit.settings));
    const view=doc.renders[0],gets=doc.cancels?doc.catalogue.slice(1):doc.catalogue;
    assert((!doc.cancels||replacement(doc))&&gets.length&&gets.every(c=>c.valid&&c.done&&!c.failed&&
      (initial&&catalogue&&c===item?c.status===502:c.status>=200&&c.status<300)));
    if(catalogue||guest){
      for(const c of gets){
        const match=entries.find(e=>e.doc===doc&&e.item===c);
        assert(match?.rec.direct&&match.rec.complete&&match.rec.status===(initial&&catalogue&&c===item?502:200));
      }
    }
    if(catalogue){
      assert(gets.includes(item)&&!doc.cancels&&gets.length===2&&!gets[0].auth&&gets[1].auth);
      assert.equal(doc.rejections||0,initial?1:0);
    }
    if(guest)assert(hit.anonymous&&gets.some(c=>c.auth&&c.status===200));
    assert(view?.primary&&view.geometry&&view.layers&&view.background===0&&doc.images.has(0));
    hit.verifiedMap={provider:'govmap',street:true,geometry:view.geometry,layers:view.layers,
      catalogue:gets.map(c=>c.status),authenticated:gets.some(c=>c.auth&&c.status===200),direct:catalogue||guest,rejections:doc.rejections||0};
    return hit;
  }
  return {track,verify};
}
function consume(errors,hit){
  const catalogue=['public','authenticated'].includes(hit.service);
  const expected=catalogue?['502 '+hit.kind+' '+path,'Browser exception: HTTP 502']:['502 '+hit.kind];
  assert.deepEqual(errors.filter(e=>e!=='CanceledError: canceled').sort(),expected.sort());
  for(const error of expected)errors.splice(errors.indexOf(error),1);
}
module.exports={watch,consume};
