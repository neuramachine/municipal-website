const assert = require('node:assert/strict');
const test = require('node:test');
const {EventEmitter}=require('node:events');
const {cancelledCatalogue,observeCatalogue,verifiedWorkflow} = require('./map-retry.cjs');

const origin = 'https://www.govmap.gov.il';
const reason = {name:'CanceledError', message:'canceled', code:'ERR_CANCELED',
  isAxiosError:true, __CANCEL__:true,
  config:{signal:{aborted:true}, method:'get', url:'/api/layers-catalog/baseLayers'}};
const cancellation = 'CanceledError: canceled';

test('only an aborted GovMap catalogue GET qualifies',()=>{
  assert.equal(cancelledCatalogue(origin,reason),true);
  assert.equal(cancelledCatalogue('https://municipalityguide.org',reason),false);
  for(const change of [{method:'post'},{signal:{aborted:false}},{url:'/api/other'}]){
    assert.equal(cancelledCatalogue(origin,{...reason,config:{...reason.config,...change}}),false);
  }
  assert.equal(cancelledCatalogue(origin,{...reason,code:'ERR_BAD_RESPONSE'}),false);
});

test('requires an error-free replay, even when the map rendered',async()=>{
  for (const repeat of [false,true]){
    const errors=[], events=[];
    let runs=0, resets=0;
    const check=verifiedWorkflow('map',async()=>{
      if(++runs===1||repeat){errors.push(cancellation);events.push(true);}
    },errors,events,async()=>{resets++;});
    if(repeat)await assert.rejects(check,assert.AssertionError);
    else await check;
    assert.equal(runs,2);
    assert.equal(resets,1);
  }
});

test('never retry unrelated errors, unpaired cancellations or failed assertions',async()=>{
  for(const error of [cancellation,'502 /api/layers-catalog/baseLayers','Reader error',null]){
    let runs=0, resets=0;
    const errors=[], events=[];
    await assert.rejects(verifiedWorkflow('map',async()=>{
      runs++;
      if(error===null)assert.fail('missing layer');
      errors.push(error);
      if(error!==cancellation){errors.push(cancellation);events.push(true);}
    },errors,events,async()=>{resets++;}),assert.AssertionError);
    assert.equal(runs,1);
    assert.equal(resets,0);
  }
});

test('a public or authenticated catalogue HTTP error fails even with a 200 and a cancellation',async()=>{
  for(const failed of ['public','authenticated']){
    const page=new EventEmitter();
    const errors=[],events=[],log=[];
    observeCatalogue(page,errors,(...args)=>log.push(args.join(' ')));
    const request=kind=>({method:()=>'GET',url:()=>origin+reason.config.url+'?language=he'+
      (kind==='authenticated'?'&apiToken=secret':'')});
    let runs=0;
    await assert.rejects(verifiedWorkflow('catalogue',async()=>{
      runs++;
      for(const kind of ['public','authenticated'])
        page.emit('response',{request:()=>request(kind),status:()=>kind===failed?502:200});
      errors.push(cancellation);events.push(true);
    },errors,events,()=>assert.fail('HTTP errors cannot replay')),assert.AssertionError);
    assert.equal(runs,1);
    assert.deepEqual(errors,['502 '+failed+' /api/layers-catalog/baseLayers',cancellation]);
    assert.equal(log.length,2);
    assert.ok(log.every(line=>!line.includes('secret')));
  }
});

test('only actual catalogue GET responses are counted, also with logging off',()=>{
  const page=new EventEmitter(),errors=[];
  observeCatalogue(page,errors);
  const url=origin+reason.config.url;
  const respond=(href,method,status)=>page.emit('response',{
    request:()=>({method:()=>method,url:()=>href}),status:()=>status
  });
  respond(url,'OPTIONS',502);
  respond('https://example.org'+reason.config.url,'GET',502);
  respond(origin+'/api/layers-catalog/other','GET',502);
  respond(url,'GET',200);
  assert.deepEqual(errors,[]);
  respond(url,'GET',403);
  assert.deepEqual(errors,['403 public /api/layers-catalog/baseLayers']);
});

const {monitorMap, purpose, replacement}=require('./map-retry.cjs');
const {renderEvidence}=require('../../municipal_website/deployment/macos/map-evidence.js');

test('authenticated, foreign, lookalike and incomplete cancellation fingerprints never qualify',()=>{
  for(const url of [reason.config.url+'?apiToken=x','https://example.org'+reason.config.url,
    '/other/layers-catalog/baseLayers',null]){
    assert.equal(cancelledCatalogue(origin,{...reason,config:{...reason.config,url}}),false);
  }
  for(const key of ['name','message','code','isAxiosError','__CANCEL__','config']){
    const partial={...reason};delete partial[key];assert.equal(cancelledCatalogue(origin,partial),false);
  }
  assert.equal(cancelledCatalogue(origin,{...reason,config:{...reason.config,params:{apiToken:'x'}}}),false);
});

// Emit the browser lifecycle in the same order as a public GET superseded
// by a private one. Frame identity and navigation are deliberately independent.
async function scenario(errors,events,change={}){
  const page=new EventEmitter();
  page.exposeBinding=async(_,fn)=>{page.report=fn;};
  page.addInitScript=async()=>{};
  const owner={url:()=>'http://127.0.0.1:31988/govmap-focus.html'};
  const provider=()=>({url:()=>origin+'/',parentFrame:()=>owner});
  let frame=provider();
  owner.childFrames=()=>[frame];
  await monitorMap(page,errors,events);
  const get=(url,type='xhr')=>({url:()=>url,method:()=>'GET',frame:()=>frame,resourceType:()=>type,headers:()=>({})});
  const reply=(req,status,done=true)=>{
    page.emit('response',{request:()=>req,url:req.url,status:()=>status,ok:()=>status===200,
      headers:()=>({'content-type':'image/png'})});
    if(done)page.emit('requestfinished',req);
  };
  const path=origin+reason.config.url+'?language=he';
  const first=get(path);
  page.emit('request',first);
  if(change.http)reply(first,change.http);
  else page.emit('requestfailed',first);
  page.report({frame},'cancel');
  page.emit('pageerror',{name:'CanceledError',message:'canceled'});
  if(change.otherMap)frame=provider();
  if(change.navigation)page.emit('framenavigated',frame);
  if(!change.missing){
    const next=get(path+'&apiToken=private'+(change.unrelated?'&unrelated=1':''));
    page.emit('request',next);
    reply(next,change.failed||200,!change.incomplete);
  }
  if(!change.noImage){
    const tile=get('https://basemaps.govmap.gov.il/'+(change.aerial?'tms/orto2025me_update/':'backgroundMaps/streets_and_buildings_9_2026/')+'1/1/1.png');
    tile.resourceType=()=>change.fetch?'fetch':'image';
    page.emit('request',tile);reply(tile,change.tileStatus||200);
  }
  if(!change.noRender)page.report({frame:owner},'render',{primary:!change.local,geometry:!change.wrong,
    layers:!change.noLayer,background:0,selected:2,drawn:1});
  if(change.exception)page.emit('pageerror',{name:'TypeError'});
}

test('only a verified replacement can turn a repeated cancellation into a warning',async t=>{
  const warnings=t.mock.method(console,'warn',()=>{});
  for(const replay of [false,true]){
    let runs=0,resets=0;
    const errors=[],events=[];
    await verifiedWorkflow('decision',()=>scenario(errors,events,{noRender:++runs===1&&replay}),
      errors,events,async()=>{resets++});
    assert.equal(runs,replay?2:1);assert.equal(resets,replay?1:0);
    const warning=warnings.mock.calls.at(-1).arguments.join(' ');
    assert.match(warning,/WARNING verified/);assert.doesNotMatch(warning,/private|apiToken/);
    assert.match(warning,new RegExp('"attempt":'+runs));
  }
});

test('no credit across frames, navigations, prior pages or attempts, or for incomplete map evidence',async()=>{
  for(const key of ['otherMap','navigation','unrelated','missing','incomplete','noImage','fetch',
                    'aerial','noRender','wrong','noLayer','local']){
    const errors=[],events=[];
    await scenario(errors,events);
    assert.ok(replacement(events[0]));
    errors.length=0;
    await assert.rejects(verifiedWorkflow(key,()=>scenario(errors,events,{[key]:true}),
      errors,events,async()=>{}),assert.AssertionError);
    assert.equal(replacement(events.at(-1)),undefined,key);
  }
});

test('failed HTTP, exceptions and failed interactions cannot be rescued by replacement',async()=>{
  for(const change of [{http:401},{http:403},{http:502},{failed:502},{tileStatus:401},{exception:true},{ui:true}]){
    const errors=[],events=[];let runs=0;
    await assert.rejects(verifiedWorkflow('blocked',async()=>{
      runs++;await scenario(errors,events,change);
      if(change.ui)assert.fail('wrong decision');
    },errors,events,async()=>{}),assert.AssertionError);
    assert.equal(runs,1);
  }
});

test('render must correspond to the requested geography, layers and provider',()=>{
  const focus={shapes:[{wkts:['POLYGON A']}]};
  const request={focus,layers:['parcel_all']};
  const state={focus,provider:'govmap',status:'rendered',background:0,geometries:['a'],
    layers:['parcel_all'],layer_statuses:[{alias:'parcel_all',status:'enabled'}]};
  assert.ok(renderEvidence(request,state).geometry);
  for(const [field,patch] of [['geometry',{focus:{shapes:[{wkts:['POLYGON B']}]}}],
    ['geometry',{geometries:[]}],['layers',{layers:[]}],['layers',{layer_statuses:[]}],
    ['primary',{provider:'local'}],['primary',{background:1}],['primary',{status:'starting'}]])
    assert.equal(renderEvidence(request,{...state,...patch})[field],false);
});

test('HTTP 401 is diagnostic only for narrowly identified account and connectivity requests',()=>{
  const url='https://basemaps.govmap.gov.il/backgroundMaps/streets_and_buildings_9_2026/1/1/1.png';
  const owner='http://127.0.0.1:31988/govmap-focus.html';
  const req=(u,f,t='fetch',h={})=>({method:()=>'GET',url:()=>u,frame:()=>({url:()=>f}),resourceType:()=>t,headers:()=>h});
  assert.equal(purpose(req(url,owner)),'connectivity probe');
  assert.equal(purpose(req(url,owner,'fetch',{authorization:'x'})),'other provider');
  assert.equal(purpose(req(url,origin,'image')),'native image');
  assert.equal(purpose(req(origin+'/api/users-management/me',origin)),'provider account');
  assert.equal(purpose(req(origin+'/api/layers-catalog/layer/layer_sport',origin)),'national layer');
  assert.equal(purpose(req(origin+'/api/search-service/autocomplete',origin)),'address autocomplete');
  assert.equal(purpose(req(origin+'/api/unrelated',origin)),'other provider');
  assert.equal(purpose(req(origin+reason.config.url,origin)),'public');
  assert.equal(purpose(req(url,'')),'other provider');
});

test('archive center and single point inputs do not need an input polygon array',()=>{
  const center={x:264000,y:765000,crs:2039};
  const focus={center,radius_m:500};
  const state={focus,geometries:['marker'],status:'rendered',provider:'govmap',background:0};
  const request={focus,layers:[]};
  assert.ok(renderEvidence(request,state).geometry);
  assert.equal(renderEvidence(request,{...state,geometries:[]}).geometry,false);
  assert.equal(renderEvidence(request,{...state,focus:{center:{...center,x:0}}}).geometry,false);
  assert.ok(renderEvidence({focus:{center,point_only:true},layers:[]},
    {...state,focus:{center,shapes:[{type:'point',wkts:['POINT(264000 765000)']}]}}).geometry);
});

test('workflows with no existing replay budget never gain a retry',async()=>{
  const errors=[],events=[];
  await assert.rejects(verifiedWorkflow('single',()=>scenario(errors,events,{missing:true}),errors,events),
    /lacks same-map replacement evidence/);
  assert.equal(events.length,1);
});

test('a catalogue 502 must come from the SDK with a matching HTTP exception',()=>{
  const {catalogue502}=require('../../municipal_website/deployment/macos/map-evidence.js');
  const {catalogueError}=require('./map-retry.cjs');
  const message='Request failed with status code 502';
  const sdk={name:'AxiosError',code:'ERR_BAD_RESPONSE',message,isAxiosError:true,response:{status:502},
    config:{method:'get',url:'/layers-catalog/baseLayers'}};
  assert.equal(catalogue502(origin,sdk),true);
  assert.equal(catalogue502('https://localhost',sdk),false);
  for(const change of [{code:'ERR_CANCELED'},{isAxiosError:false},{response:{status:401}},
      {config:{...sdk.config,method:'post'}},{config:{...sdk.config,url:'https://other.invalid/layers-catalog/baseLayers'}},
      {config:{...sdk.config,url:'/api/layers-catalog/layer/1'}},{message:'other'}]){
    assert.equal(catalogue502(origin,{...sdk,...change}),false);
  }
  assert(catalogueError(sdk));
  assert(catalogueError({name:'Unhandled Promise Rejection',message:'AxiosError: '+message}));
  assert(!catalogueError({name:'TypeError',message}));
});
