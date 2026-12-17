// Playwright init script shared by the Reader checks and staged readiness.
// Send only booleans/counts to the harness. Never export a token or geometry.
'use strict';
function cancelledCatalogue(origin, reason) {
  const c=reason?.config;
  if(origin!=='https://www.govmap.gov.il'||reason?.name!=='CanceledError'||
     reason.message!=='canceled'||reason.code!=='ERR_CANCELED'||reason.isAxiosError!==true||
     reason.__CANCEL__!==true||c?.signal?.aborted!==true||c.method!=='get'||typeof c.url!=='string')return false;
  let url;
  try{url=new URL(c.url,origin);}catch{return false;}
  return url.origin===origin && ['/api/layers-catalog/baseLayers','/layers-catalog/baseLayers'].includes(url.pathname)
    && !url.searchParams.has('apiToken') && !c.params?.has?.('apiToken') &&
    !Object.hasOwn(c.params||{},'apiToken');
}

// Match only the SDK's own HTTP rejection. The network observer must also
// see the completed 502 on the same document, followed by a clean new run.
function catalogue502(origin, reason) {
  const c=reason?.config;
  if(origin!=='https://www.govmap.gov.il'||reason?.name!=='AxiosError'||reason.isAxiosError!==true||
     reason.code!=='ERR_BAD_RESPONSE'||reason.response?.status!==502||c?.method!=='get'||
     reason.message!=='Request failed with status code 502'||typeof c.url!=='string')return false;
  let url;
  try{url=new URL(c.url,origin);}catch{return false;}
  return url.origin===origin&&['/api/layers-catalog/baseLayers','/layers-catalog/baseLayers'].includes(url.pathname);
}

function renderEvidence(request,state) {
  // Archive overviews and single-point references can have a center but no
  // input shape array. The SDK builds their marker from the projected center.
  const shapes=f=>(f.shapes||[]).flatMap(s=>s.wkts);
  const center=request.focus.center;
  const sameCenter=!center || (center.crs===2039&&center.x===state.focus.center?.x&&center.y===state.focus.center?.y);
  const expected=shapes(request.focus), actual=shapes(state.focus);
  const outlines=(state.focus.shapes||[]).filter(s=>s.type!=='point').flatMap(s=>s.wkts).length;
  const geometry=request.focus.point_only ?
    actual.length===1 && actual[0]==='POINT('+state.focus.center.x+' '+state.focus.center.y+')' :
    JSON.stringify(expected)===JSON.stringify(actual);
  const layers=request.layers.every(alias=>state.layer_statuses.some(row=>row.alias===alias&&
    (row.status==='enabled' ? state.layers.includes(alias) :
      request.density && ['hidden','zoom','sparse','nearby'].includes(row.status))));
  return {background:state.background,geometry:geometry && (expected.length>0 || sameCenter) &&
      state.geometries.length>=Math.max(outlines,Number(!!actual.length||!!request.focus.radius_m)),
    layers,selected:request.layers.length,drawn:state.geometries.length,
    primary:!request.local && state.provider==='govmap' && state.status==='rendered' &&
      state.background===(request.background===1?1:0)};
}

if(typeof window==='undefined')module.exports={cancelledCatalogue,catalogue502,renderEvidence};
else if(location.origin==='https://www.govmap.gov.il'){
  addEventListener('unhandledrejection',e=>{
    if(cancelledCatalogue(location.origin,e.reason))window.mapEvidence('cancel');
    else if(catalogue502(location.origin,e.reason))window.mapEvidence('catalogue502');
  });
}else if(location.pathname==='/govmap-focus.html' && parent!==window){
  let request;
  addEventListener('message',e=>{
    if(e.source===parent && e.origin===location.origin && e.data?.type==='municipal-map-focus')request=e.data;
  });
  const observe=e=>{
    const d=e.data;
    if(e.origin!==location.origin||e.source!==window||d?.type!=='municipal-map-status'||d.probe||
       d.status!=='rendered'||d.provider!=='govmap'||!request||d.requestId!==request.requestId||
       (d.epoch||'')!==(request.epoch||''))return;
    window.mapEvidence('render',renderEvidence(request,window.municipalMapState));
  };
  parent.addEventListener('message',observe);
  addEventListener('pagehide',()=>parent.removeEventListener('message',observe),{once:true});
}
