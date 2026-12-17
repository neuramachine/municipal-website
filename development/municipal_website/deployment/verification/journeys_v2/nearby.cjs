'use strict';
const engines=require('playwright'), assert=require('node:assert/strict');
const {check}=require('./layers.cjs');
const {profiles,log,home,base,out,manifest}=require(process.env.K+'/common.cjs');
const {purpose,replacement,nativeImage}=require('../../../../municipal_reader/verification/map-retry.cjs');
const sdk='/govmap/api/govmap.api.js';
const isSDK=u=>u.origin==='https://www.govmap.gov.il'&&u.pathname===sdk;

const optional=new Map([
  ['/api/layers-catalog/configuration/maintenanceAlert','maintenance notice'],
  ['/api/personal-workspace/workspaces','personal workspace'],
  ['/api/layers-catalog/configuration/featureFlags','feature flags']
]);
let recoveryUsed=false;
async function run(profile){
  const [name,,,mobile]=profiles[profile];
  const expected='One interrupted SDK request, then real drawings, containment, radius, details, zoom and clear after reopening';
  const start=Date.now(),attempts=[];
  let pending;
  const row={id:'U1.nearby',profile,expected,attempts,status:'BLOCKED'};
  try{
    await check(engines[name],mobile,async (page,lookup)=>{
      const current={attempt:attempts.length+1,errors:[],requests:[],start:Date.now()-start,
        sdk:[],errorsDetail:[],injected:false,street:0};
      attempts.push(current);
      row.version=page.context().browser().version();
      const index=new WeakMap(),bodyReads=[],publicFailures=new Map();
      const documents=new Map();
      // A later visit in the same context cannot fill a missing request.
      page.on('framenavigated',frame=>{
        if(frame.parentFrame()?.url().split('?')[0]!==base+'/govmap-focus.html')return;
        const doc=lookup.instance(frame);
        if(doc&&!documents.has(doc))documents.set(doc,documents.size+1);
      });
      let event=0;
      page.on('pageerror',e=>current.errorsDetail.push([e.name,
        ['canceled','CanceledError: canceled'].includes(e.message)?e.message:'other']));
      // Bind the status and any subsequent body cancellation to the same
      // request. A credential-free probe never supplies native imagery.
      page.on('request',req=>{
        const u=new URL(req.url());
        if(u.origin!==base&&!u.hostname.endsWith('.gov.il'))return;
        const pathHash=require('crypto').createHash('sha256').update(u.origin+u.pathname).digest('hex');
        const rec={pathHash,kind:purpose(req),at:Date.now()-start};
        index.set(req,rec);
        current.requests.push(rec);
        if(u.origin==='https://www.govmap.gov.il' && optional.has(u.pathname) &&
           req.method()==='GET' && req.resourceType()==='xhr' && !req.redirectedFrom() &&
           req.frame().parentFrame()?.url().split('?')[0]===base+'/govmap-focus.html'){
          const doc=lookup.instance(req.frame());
          if(documents.has(doc)){
            rec.document=documents.get(doc);
            rec.service=optional.get(u.pathname);
            rec.method=req.method();
            rec.type=req.resourceType();
            rec.resource=require('crypto').createHash('sha256').update(req.url()).digest('hex');
          }
        }
        if(isSDK(u)){
          rec.urlHash=require('crypto').createHash('sha256').update(req.url()).digest('hex');
          current.sdk.push(rec);
        }
      });
      page.on('response',res=>{
        const rec=index.get(res.request());
        if(!rec)return;
        rec.responseOrder=++event;
        rec.status=res.status();
        rec.image=nativeImage(res);
        if(rec.service){
          rec.direct=!res.fromServiceWorker();
          if(pending && rec.service==='feature flags' && rec.status===200){
            bodyReads.push((async()=>{
              try{
                const flags=(await res.json()).data;
                rec.settings=!!flags && typeof flags==='object' && !Array.isArray(flags) &&
                  Object.keys(flags).length>0 && Object.values(flags).every(v=>typeof v==='boolean');
              }catch{rec.settings=false;}
            })());
          }
        }
        if(!rec.urlHash)return;
        bodyReads.push((async()=>{
          try{rec.finished=!(await res.finished());if(rec.status===200)rec.size=(await res.body()).length}
          catch{rec.readError=true}
        })());
      });
      page.on('requestfinished',req=>{
        const rec=index.get(req);
        if(!rec)return;
        rec.complete=Date.now()-start;
        if(rec.image==='street')current.street++;
      });
      page.on('requestfailed',req=>{
        const rec=index.get(req);
        if(!rec)return;
        rec.failureOrder=++event;
        rec.failure=req.failure()?.errorText||'failed';
        if(rec.kind==='public')publicFailures.set(rec,lookup(req));
      });
      await page.route(isSDK,route=>{
        current.injected=true;
        return route.abort('failed');
      },{times:1});
      await page.goto(home,{waitUntil:'domcontentloaded'});
      const step=Date.now();
      await page.locator('[data-tab=area]').click();
      const clock=()=>Math.max(1,10000-(Date.now()-step));
      await page.locator('.rh-caption p').filter({hasText:'בחרו נקודה'}).waitFor({timeout:clock()});
      const supervised=Object.hasOwn(manifest.files,'development/municipal_website/site/local-map.js');
      await page.waitForFunction(supervised=>{
        const w=document.querySelector('.rh-map')?.contentWindow;
        return w?.govmap&&w.municipalMapState?.provider==='govmap'&&w.municipalMapState.status==='rendered'&&
          (!supervised||w.municipalMapState.backgroundHealth==='reachable');
      },supervised,{timeout:clock()});
      current.controls=Date.now()-step;
      assert(current.injected&&current.controls<=10000);
      current.visible=(await page.locator('.rh-caption').innerText({timeout:1800})).slice(0,240);
      await page.screenshot({path:out+'/'+profile+'-'+current.attempt+'-interruption.png',timeout:2500});
      assert(current.street>0,'Missing native street image before reopening');
      current.streetBeforeReopen=current.street;
      current.reopen=Date.now()-start;
      return async cancellations=>{
        await Promise.all(bodyReads);
        current.proofs=cancellations.map(map=>replacement(map)||null);
        // The shared verifier alone decides warning vs single full replay.
        // Never transfer replacement credit between requests or attempts.
        for(const [rec,item] of publicFailures){
          const i=cancellations.findIndex(map=>item&&map.catalogue[0]===item);
          if(i>=0&&rec.status===undefined)rec.cancellation=i;
        }
        const good=v=>v.status===200&&v.finished&&v.complete&&v.size>0&&!v.readError;
        current.replaced=current.sdk.some(v=>v.at>=current.reopen&&good(v));
        current.cache=current.sdk.filter(v=>v.at>=current.reopen&&v.status===304&&v.finished&&v.complete&&
          current.sdk.some(p=>p.urlHash===v.urlHash&&good(p)&&p.complete<v.at)).length;
        assert(current.replaced||current.cache,'SDK not delivered on reopen');
        assert(current.street>current.streetBeforeReopen,'Missing native street image after reopening');
        // Bind a single failed GET to the same SDK document position on a
        // fresh, complete replay. A later success on this page cannot qualify.
        const failed=current.requests.filter(r=>r.status===502);
        const retry=!pending && !recoveryUsed && current.attempt===1 && failed.length===1 &&
          failed[0].service && current.proofs.every(Boolean);
        const target=retry?failed[0]:pending;
        if(target){
          const matches=current.requests.filter(r=>r.document===target.document && r.service===target.service);
          assert.equal(matches.length,1);
          const [hit]=matches;
          assert(hit.direct && hit.resource===target.resource && hit.complete && !hit.failure &&
            hit.status===(retry?502:200) && (retry||hit.service!=='feature flags'||hit.settings));
          const doc=[...documents.keys()][hit.document-1],view=doc.renders[0];
          const catalogue=doc.cancels?doc.catalogue.slice(1):doc.catalogue;
          assert((!doc.cancels||replacement(doc)) && catalogue.length &&
            catalogue.every(c=>c.valid&&c.done&&!c.failed&&c.status>=200&&c.status<300));
          assert(view?.primary && view.geometry && view.layers && view.background===0 && doc.images.has(0));
          hit.verifiedMap={provider:'govmap',street:true,geometry:view.geometry,layers:view.layers,
            catalogue:catalogue.map(c=>c.status)};
        }
        current.unresolved=current.requests.filter(r=>{
          if(retry&&r===target)return false;
          if(r.status===401&&['provider account','connectivity probe'].includes(r.kind)&&
              (!r.failure||['net::ERR_ABORTED','cancelled'].includes(r.failure)))return false;
          if(r.status>=400)return true;
          if(!r.failure||r.cancellation!==undefined)return false;
          // Starting later is insufficient. The replacement response must
          // actually follow the observed failure, even within one millisecond.
          return !current.requests.some(v=>v.responseOrder>r.failureOrder&&
            v.pathHash===r.pathHash&&v.kind===r.kind&&
            v.status>=200&&v.status<300&&v.complete&&!v.failure);
        }).map(r=>r.pathHash);
        assert.deepEqual(current.unresolved,[]);
        if(retry){
          pending=target;
          recoveryUsed=true;
          console.warn(profile,'Nearby HTTP 502, repeating complete journey once:',target.service);
          return true;
        }
      };
    });
    if(pending){
      assert.equal(attempts.length,2);
      row.recovery=pending.service;
      console.warn(profile,'WARNING verified Nearby recovery',row.recovery,'502 then 200');
    }
    row.workflow=true;
  }catch(e){
    row.workflow=false;
    row.reason=e.name+' '+e.message.split('\n')[0].replace(/https?:\S+/g,'[origin]').slice(0,145);
    if(attempts.length)attempts.at(-1).errors.push(row.reason);
  }
  row.injected=attempts.length>0&&attempts.every(a=>a.injected);
  row.replaced=attempts.every(a=>a.replaced);
  row.cache=attempts.map(a=>a.cache||0);
  row.unresolved=attempts.flatMap(a=>a.unresolved||[]);
  row.ms=Date.now()-start;
  row.status=row.workflow?'PASS':'FAIL';
  log('nearby',row);console.log(profile,row.status,row.workflow,row.injected,row.replaced,row.unresolved.length);
  if(!row.workflow)process.exitCode=1;
}
(async()=>{for(const p of Object.keys(profiles))await run(p)})().catch(e=>{console.error(e.name);process.exitCode=1});
