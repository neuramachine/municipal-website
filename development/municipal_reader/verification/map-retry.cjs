'use strict';
const assert=require('node:assert/strict');
const probe=require.resolve('../../municipal_website/deployment/macos/map-evidence.js');
const {cancelledCatalogue}=require(probe);
const gov='https://www.govmap.gov.il', tiles='https://basemaps.govmap.gov.il';
const catalogue='/api/layers-catalog/baseLayers';

const frameURL=frame=>new URL(frame.url()||'about:blank');
function background(url){
  if(url.origin!==tiles)return;
  if(url.pathname.startsWith('/backgroundMaps/streets_and_buildings_9_2026/'))return 0;
  if(url.pathname.startsWith('/tms/orto2025me_update/'))return 1;
}
function nativeImage(response){
  const req=response.request(),kind=background(new URL(response.url()));
  if(kind!==undefined&&req.method()==='GET'&&req.resourceType()==='image'&&response.ok()&&
     response.headers()['content-type']?.startsWith('image/')&&frameURL(req.frame()).origin===gov)
    return kind===0?'street':'aerial';
}

function purpose(req){
  const url=new URL(req.url()),method=req.method();
  if(url.origin===gov&&url.pathname===catalogue&&method==='GET')
    return url.searchParams.has('apiToken')?'authenticated':'public';
  if(url.origin!==tiles&&url.origin!==gov||method==='OPTIONS')return;
  const frame=frameURL(req.frame());
  if(background(url)!==undefined&&method==='GET'){
    if(frame.origin===gov&&req.resourceType()==='image')return 'native image';
    if(frame.pathname==='/govmap-focus.html'&&req.resourceType()==='fetch'&&
       !req.headers().authorization&&!req.headers().cookie&&!url.search)return 'connectivity probe';
  }
  if(url.origin===gov&&frame.origin===gov&&
     (method==='GET'&&['/api/users-management/me','/api/users-management/refresh'].includes(url.pathname)||
      method==='POST'&&url.pathname==='/api/layers-catalog/api/auth'))return 'provider account';
  if(url.origin===gov&&url.pathname.startsWith('/api/layers-catalog/layer/'))return 'national layer';
  if(url.origin===gov&&url.pathname==='/api/search-service/autocomplete')return 'address autocomplete';
  return 'other provider';
}

function observeCatalogue(page,errors,log){
  const start=Date.now();
  page.on('response',response=>{
    const req=response.request(),url=new URL(req.url());
    if(url.origin!==gov||url.pathname!==catalogue||req.method()!=='GET')return;
    const kind=purpose(req),status=response.status();
    log?.(Date.now()-start,'ms catalogue',kind,status);
    if(status<200||status>=300)errors.push(status+' '+kind+' '+catalogue);
  });
  if(log)page.on('requestfailed',req=>{
    const kind=purpose(req);
    if(kind==='public'||kind==='authenticated')log(Date.now()-start,'ms catalogue',kind,'failed');
  });
}

// The frame object survives navigation. Bind request completion to the document
// that initiated it, even if the same iframe now contains a different map.
function catalogueError(e){
  return e.name==='AxiosError'&&e.message==='Request failed with status code 502'||
    e.name==='Unhandled Promise Rejection'&&e.message==='AxiosError: Request failed with status code 502';
}

async function monitorMap(page,errors,cancellations,log){
  observeCatalogue(page,errors,log);
  const frames=new Map(),requests=new WeakMap(),reported=new Set();
  page.on('response',response=>{
    const status=response.status();
    if(status<400)return;
    const req=response.request(),kind=purpose(req);
    if(!kind||['public','authenticated'].includes(kind))return;
    if(status===401&&['connectivity probe','provider account'].includes(kind)){
      if(!reported.has(kind))console.warn('GovMap HTTP 401:',kind,'(no imagery credit)');
      reported.add(kind);
    }else errors.push(status+' '+kind);
  });
  page.on('framenavigated',frame=>frames.delete(frame));
  page.on('framedetached',frame=>frames.delete(frame));
  function instance(frame){
    if(frameURL(frame).origin!==gov||!frame.parentFrame()||
       frameURL(frame.parentFrame()).pathname!=='/govmap-focus.html')return;
    if(!frames.has(frame))frames.set(frame,{catalogue:[],images:new Set(),renders:[],cancels:0});
    return frames.get(frame);
  }
  page.on('request',req=>{
    const url=new URL(req.url()),kind=background(url);
    if(req.method()!=='GET'||!(url.origin===gov&&url.pathname===catalogue||
        kind!==undefined&&req.resourceType()==='image'))return;
    const map=instance(req.frame());
    if(!map)return;
    const item={kind};
    if(kind===undefined){
      item.auth=url.searchParams.has('apiToken');
      item.valid=(!item.auth||!!url.searchParams.get('apiToken'))&&
        [...url.searchParams.keys()].every(k=>['language','includeAllLayers','apiToken'].includes(k));
      item.language=url.searchParams.get('language');
      map.catalogue.push(item);
    }
    requests.set(req,{item,map});
  });
  page.on('response',response=>{
    const item=requests.get(response.request())?.item;
    if(!item)return;
    item.status=response.status();
    if(item.kind!==undefined)item.image=nativeImage(response);
  });
  page.on('requestfailed',req=>{
    const item=requests.get(req)?.item;
    if(item)item.failed=true;
  });
  page.on('requestfinished',req=>{
    const item=requests.get(req)?.item;
    if(!item)return;
    item.done=true;
    if(item.image)requests.get(req).map.images.add(item.kind);
  });
  page.on('pageerror',e=>{
    const first=e.stack?.split('\n')[0];
    if(first==='CanceledError: canceled'||(e.name==='CanceledError'&&e.message==='canceled')||
       (e.name==='Unhandled Promise Rejection'&&e.message==='CanceledError: canceled'))
      errors.push('CanceledError: canceled');
    else if(catalogueError(e))errors.push('Browser exception: HTTP 502');
    else {
      const place=e.stack?.match(/(?:at |@)([\w.]+).*?:(\d+):(\d+)/);
      errors.push('Browser exception: '+e.name+(place?' '+place.slice(1).join(':'):''));
    }
  });
  await page.exposeBinding('mapEvidence',({frame},event,view)=>{
    if(event==='catalogue502'){
      const map=instance(frame);
      if(!map){errors.push('Unattributed HTTP 502');return;}
      map.rejections=(map.rejections||0)+1;
    }else if(event==='cancel'){
      const map=instance(frame);
      if(!map){errors.push('Unattributed cancellation');return;}
      map.cancels++;
      cancellations.push(map);
    }else if(event==='render'&&frameURL(frame).pathname==='/govmap-focus.html'){
      const providers=frame.childFrames().filter(f=>frameURL(f).origin===gov);
      if(providers.length===1){
        const map=instance(providers[0]);
        if(map&&map.catalogue.length && !map.renders.length)
          map.renders.push({...view,afterReplacement:map.catalogue.length===2&&!!map.catalogue[1].done});
      }
    }
  });
  await page.addInitScript({path:probe});
  // Let the independent network observer match the exact failed request.
  // Never export URLs, tokens or the frame itself.
  const lookup=req=>requests.get(req)?.item;
  // Nearby also needs the rendering document for its background GETs.
  lookup.instance=instance;
  return lookup;
}

function replacement(map){
  if(map?.cancels!==1||map.catalogue.length!==2)return;
  const [first,next]=map.catalogue;
  if(!first.valid||first.auth||!first.failed||first.status!==undefined||!next.auth||!next.valid||
     first.language!==next.language||!next.done||next.failed||!(next.status>=200&&next.status<300))return;
  const view=map.renders[0];
  if(view?.afterReplacement&&view.primary&&view.geometry&&view.layers&&map.images.has(view.background))
    return {public:'cancelled',authenticated:next.status,provider:'govmap',
      background:view.background===0?'street':'aerial',selected:view.selected,drawn:view.drawn};
}

async function verifiedWorkflow(label,run,errors,cancellations,reset){
  assert.deepEqual(errors,[]);
  for(let attempt=0;attempt<=1;attempt++){
    const prior=cancellations.length;
    await run();
    const current=cancellations.slice(prior);
    if(!current.length){assert.deepEqual(errors,[]);return;}
    assert.ok(errors.length===current.length&&errors.every(e=>e==='CanceledError: canceled'),
      label+' unmatched cancellation or other errors: '+JSON.stringify(errors));
    const proofs=current.map(replacement);
    if(proofs.every(Boolean)){
      errors.length=0;
      for(const proof of proofs)console.warn(label,'WARNING verified GovMap catalogue replacement',
        JSON.stringify({attempt:attempt+1,...proof}));
      return;
    }
    if(attempt||!reset)assert.fail(label+' lacks same-map replacement evidence');
    console.warn(label,'GovMap catalogue canceled without complete evidence. Replaying once from the initial URL.');
    errors.length=0;
    await reset();
    assert.deepEqual(errors,[]);
  }
}

module.exports={catalogueError,cancelledCatalogue,observeCatalogue,monitorMap,verifiedWorkflow,nativeImage,purpose,replacement};
