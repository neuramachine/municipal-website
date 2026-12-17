// Live smoke check against the local Reader. No accounts or model queries.
const assert=require('node:assert/strict');
const {execFileSync}=require('node:child_process');
const path=require('node:path');
const {chromium,webkit}=require(path.join(execFileSync('npm',['root','-g'],{encoding:'utf8'}).trim(),'playwright'));
const {home}=require('./reader-url.cjs');
const {monitorMap,verifiedWorkflow}=require('./map-retry.cjs');
const url=home+'progress-timeline/?municipality=municipality-katzrin';
const park='intake-kz-antiquities-exemption';
const planning=['mehoziot_app_taba','sub_gush_all','parcel_all'];
const groups=[
  [203,21,15,14,11,202,359,362,363],
  [125,124,224990,22,13],
  [17,18,330,400],
  [96,200555,100],
  [20,210506,239488,242999],
  [53,142,237715,227584,227582,227583,227580,227581],
  [303,166,216477,216478,200540,159,158,442]
];
async function state(map){
  return map.evaluate(n=>{
    const {status,layers,focus,geometries,layer_statuses,layer_attempts}=n.contentWindow.municipalMapState;
    return {status,layers,layer_statuses,layer_attempts,center:focus?.center,ring:focus?.orientation_ring,
      shapes:focus?.shapes.map(s=>s.wkts),count:geometries.length};
  });
}
async function confirmed(map,expected){
  const end=Date.now()+17000;
  let value;
  do{
    value=await state(map);
    if(value.status==='rendered' && JSON.stringify(value.layers.slice().sort())===JSON.stringify(expected.slice().sort()))return value;
    await new Promise(resolve=>setTimeout(resolve,100));
  }while(Date.now()<end);
  assert.fail(JSON.stringify({expected,status:value.status,actual:value.layers,
    reports:value.layer_statuses,attempts:value.layer_attempts}));
}
async function katzrinBorders(card){
  for(const id of ['125','202','124','224990']){
    const source=card.locator('[data-lookup="'+id+'"]');
    await source.locator('b,small,button').first().waitFor();
    assert.equal(await source.locator('button').count(),0,await source.innerText());
  }
  const municipal=card.locator('[data-lookup="125"]');
  assert.equal(await municipal.locator('b').count(),1);
  assert.match(await municipal.innerText(),/רשות מקומית · קצרין/);
  assert.match(await municipal.innerText(),/4100/);
  assert.match(await municipal.innerText(),/אינה סטטוטורית/);
  const area=await card.locator('[data-lookup="202"]').innerText();
  assert.match(area,/מרחב תכנון · קצרין/);
  assert.match(area,/קוד מרחב תכנון 220/);
  assert.doesNotMatch(area,/עיריית|4100/);
  assert.match(await card.locator('[data-lookup="124"]').innerText(),/לא צוין שם ועד/);
  assert.match(await card.locator('[data-lookup="224990"]').innerText(),/נפה · רמת הגולן/);
  const govmap=new URL(await card.locator('a[href^="https://www.govmap.gov.il/"]').getAttribute('href'));
  assert.equal(govmap.searchParams.get('lay'),'125,202,124,224990');
  assert.ok(await card.evaluate(n=>n.scrollWidth<=n.clientWidth+2));
}
async function katzrinCensus(card){
  await card.locator('[data-lookup="13"] b,button').first().waitFor();
  const text=await card.innerText();
  assert.match(text,/כל היישוב קצרין.*7,630/);
  assert.deepEqual(await card.locator('.censusAges bdi').allTextContents(),['32.3%','52.8%','14.9%']);
  assert.match(text,/2022/);
  assert.match(text,/ברדיוס/);
  const url=new URL(await card.locator('a[href^="https://data.gov.il/"]').getAttribute('href'));
  assert.deepEqual(JSON.parse(url.searchParams.get('filters')),{LocalityCode:'4100'});
  assert.equal(new URL(await card.locator('a[href^="https://www.govmap.gov.il/"]').getAttribute('href')).searchParams.get('lay'),'13');
  assert.ok(await card.evaluate(el=>el.scrollWidth<=el.clientWidth+1));
}
async function katzrinDrainage(card,atStop=false){
  for(const id of [142,227366,53]){
    const part=card.locator('[data-lookup="'+id+'"]');
    await part.locator('b,button').first().waitFor();
    assert.equal(await part.locator('button').count(),0,await part.innerText());
  }
  const text=await card.innerText();
  assert.match(text,/אגן ניקוז · משושים \(64\)/);
  assert.match(text,/רשות ניקוז · כנרת \(1\)/);
  assert.match(text,/1:100,000/);
  assert.equal(await card.locator('a[href^="https://www.over.org.il/archive/"]').count(),2);
  const plan=new URL(await card.locator('a').last().getAttribute('href'));
  assert.equal(plan.searchParams.get('lay'),'227584,227582,227583,227580,227581');
  if(atStop){
    // Closest projection on water_flow feature 65157160, measured from
    // the stop using the original ITM vertices. This segment has no name.
    const lines=card.locator('[data-lookup="53"]');
    assert.match(await lines.innerText(),/כ־32 מ׳/);
    assert.match(await lines.innerText(),/ללא שם/);
    assert.match(await lines.innerText(),/2014/);
    const u=new URL(await lines.locator('a').first().getAttribute('href'));
    assert.equal(u.searchParams.get('bs'),'53|266152.28,765850.80');
  }
  assert.ok(await card.evaluate(el=>el.scrollWidth<=el.clientWidth+1));
}
async function checkLayerRecovery(map,menu,search,dialog,active){
  // After the unmodified live checks, hold one lookup open, then omit a
  // different layer. Keep the pre-existing overlays and outline in both cases.
  await dialog.locator('.protocolMapInfoHeader button').click();
  await map.evaluate(n=>{
    const w=n.contentWindow, sdk=w.govmap, real=sdk.getLayerRenderer.bind(sdk);
    let held=false;
    sdk.getLayerRenderer=(args,host)=>{
      if(args.LayerNames.includes('water_flow')&&!held){
        held=true;
        return new Promise(()=>{});
      }
      if(args.LayerNames.includes('layer_227583'))return Promise.resolve({data:{renderers:[]}});
      return real(args,host);
    };
  });
  await menu.locator(':scope > summary').click();
  await search.fill('53');
  await menu.locator('[data-national="53"]').click();
  const expected=[...active.layers,'water_flow'];
  const recovered=await confirmed(map,expected);
  assert.equal(recovered.layer_attempts.water_flow,2);
  assert.deepEqual(recovered.shapes,active.shapes);
  await search.fill('227583');
  await menu.locator('[data-national="227583"]').click();
  await menu.locator('[data-national="227583"][data-status="unavailable"]').waitFor();
  const unavailable=await confirmed(map,expected);
  assert.equal(unavailable.layer_attempts.layer_227583,3);
  assert.deepEqual(unavailable.center,active.center);
  assert.deepEqual(unavailable.shapes,active.shapes);
  assert.match(await menu.locator('.nationalLayers > summary').innerText(),/1 לא אושרו/);
  console.log('Held request recovered, absent layer identified, other layers and outline preserved');
}
async function checkCensusAndServices(page){
  const calls=[];
  await page.route('**/context-api/map-object?*',route=>route.fulfill({json:{census:{
    status:'ok',area:7,members:['12','7'],locality:'Town',population:1230,
    age_percent:[25,62,null],source_url:'https://data.gov.il/'
  }}}));
  await page.route('**/context-api/map-circle-points?*',route=>{
    const layer=new URL(route.request().url()).searchParams.get('layers');
    calls.push(layer);
    const failed=layer==='100'&&calls.filter(id=>id==='100').length===1;
    return route.fulfill({json:{points:[],incomplete_layers:failed?['100']:[]}});
  });
  await page.goto(home+'govmap-focus.html?layout=inline',{waitUntil:'domcontentloaded'});
  await page.evaluate(()=>{
    const point={x:210000,y:650000}, {pointCheck}=window.MunicipalMapFocus;
    document.body.replaceChildren(pointCheck(point,{kind:'census',expand:true}),
      pointCheck(point,{kind:'health',services:['100','200555'],expand:true,radius:500}));
  });
  const census=page.locator('.censusCheck');
  await census.locator('.censusAges').waitFor();
  assert.match(await census.innerText(),/12 ו־7 יחד.*1,230/);
  assert.match(await census.innerText(),/הנקודה באזור 7/);
  assert.deepEqual(await census.locator('bdi').allTextContents(),['25%','62%','לא פורסם']);
  const hospitals=page.locator('[data-lookup="100"]');
  await hospitals.locator('button').waitFor();
  assert.doesNotMatch(await hospitals.innerText(),/לא נמצאו/);
  await page.locator('[data-lookup="200555"] b').waitFor();
  await hospitals.locator('button').click();
  await hospitals.locator('b').waitFor();
  assert.match(await hospitals.innerText(),/לא נמצאו/);
  assert.deepEqual(calls.sort(),['100','100','200555']);
  console.log('Combined areas, withheld percentage and isolated service retry passed');
}
// A controlled outage verifies the retry and first-answer behaviour without
// depending on the live service failing during this check.
async function checkOutage(page){
  let release;
  const held=new Promise(resolve=>{release=resolve;});
  const calls=[];
  await page.route('**/context-api/map-object?*',async route=>{
    const layers=new URL(route.request().url()).searchParams.get('layers');
    calls.push(layers);
    if(layers==='21,15')return route.fulfill({json:{cadastre_status:'ok',matches:[{name:'Test parcel',fields:[]}]}});
    assert.equal(layers,'203');
    if(calls.filter(id=>id==='203').length===1){
      await held;
      return route.fulfill({json:{plans_status:'unavailable',plans:[],limited:true}});
    }
    return route.fulfill({json:{plans_status:'ok',plans:[{name:'Example',fields:[{value:'P-1'}]}]}});
  });
  await page.goto(home+'govmap-focus.html?layout=inline',{waitUntil:'domcontentloaded'});
  await page.evaluate(()=>{
    const card=window.MunicipalMapFocus.pointCheck({x:200000,y:700000},{expand:true});
    document.body.replaceChildren(card);
  });
  const card=page.locator('.planningCheck');
  try{
    await card.getByText('Test parcel',{exact:true}).waitFor();
    assert.equal(await card.locator('button').count(),0);
  }finally{release();}
  const retry=card.locator('[data-lookup="203"] button');
  await retry.waitFor();
  assert.match(await card.innerText(),/אינם זמינים/);
  assert.match(await card.innerText(),/Test parcel/);
  await retry.click();
  await card.getByText('P-1 · Example',{exact:true}).waitFor();
  assert.match(await card.innerText(),/Test parcel/);
  const missing=card.locator('.planUses');
  await missing.locator('summary').click();
  assert.match(await missing.innerText(),/אין פירוט ייעודים/);
  assert.doesNotMatch(await missing.innerText(),/מזהה להשוואה/);
  assert.equal(await missing.locator('a').getAttribute('href'),'https://ags.iplan.gov.il/xplan/?p1=P-1');
  assert.deepEqual(calls.sort(),['203','203','21,15']);
  console.log('Delayed planning response, isolated outage and single-source retry passed');

  // Hold the first GovMap response. XPLAN should already be able to finish,
  // while the second GovMap lookup must be waiting for the first to resolve.
  let finish;
  const gate=new Promise(resolve=>{finish=resolve;});
  const order=[];
  await page.route('**/context-api/map-object?*',async route=>{
    const layers=new URL(route.request().url()).searchParams.get('layers');
    order.push(layers);
    if(layers==='203')return route.fulfill({json:{plans_status:'ok',plans:[]}});
    if(layers==='21,15'){
      await gate;
      return route.fulfill({json:{cadastre_status:'empty',matches:[]}});
    }
    if(layers==='202'){
      const result=order.filter(id=>id==='202').length===1?{status:'unavailable'}:
        {status:'ok',items:[{name:'Shared area',code:'004',kind:'Regional'}]};
      return route.fulfill({json:{jurisdictions:{202:result}}});
    }
    if(layers==='124'||layers==='224990'){
      const items=layers==='124'?[{name:'Village',code:'021',authority:'Council',authority_code:'001'}]:[];
      return route.fulfill({json:{jurisdictions:{[layers]:{status:items.length?'ok':'empty',items}}}});
    }
    assert.equal(layers,'125');
    return route.fulfill({json:{authority_status:'ok',matches:[{name:'Test authority',fields:[]}]}});
  });
  await page.evaluate(()=>{
    const {pointCheck}=window.MunicipalMapFocus;
    const options={expand:true,govmapRequests:{}},point={x:200000,y:700000};
    document.body.replaceChildren(pointCheck(point,options),pointCheck(point,{...options,kind:'authority'}));
  });
  try{
    await page.locator('[data-lookup="203"]').getByText(/לא חזרו תכניות/).waitFor();
    await page.locator('[data-lookup="125"]').getByText(/ממתינים/).waitFor();
    await page.locator('[data-lookup="202"] button').waitFor();
    await page.locator('[data-lookup="124"]').getByText(/Village/).waitFor();
    await page.locator('[data-lookup="224990"]').getByText(/לא נמצאה התאמה/).waitFor();
    assert.deepEqual(order.slice().sort(),['124','202','203','21,15','224990']);
  }finally{finish();}
  await page.getByText(/Test authority/).waitFor();
  assert.equal(order.at(-1),'125');
  await page.locator('[data-lookup="202"] button').click();
  await page.locator('[data-lookup="202"]').getByText(/Shared area/).waitFor();
  assert.match(await page.locator('[data-lookup="124"]').innerText(),/021.*Council.*001/);
  assert.deepEqual(order.slice().sort(),['124','125','202','202','203','21,15','224990']);
  console.log('Separate GovMap requests and independent XPLAN response passed');
}

async function checkAreaAvailability(page){
  const calls=[];
  await page.route('**/context-api/map-object?*',route=>{
    const id=new URL(route.request().url()).searchParams.get('layers');
    calls.push(id);
    if(id==='canopy'){
      assert.equal(new URL(route.request().url()).searchParams.get('radius'),'60');
      const status=calls.filter(v=>v==='canopy').length===1?'unavailable':'empty';
      return route.fulfill({json:{canopy:{status}}});
    }
    const source={archived_at:'2026-02-01',source_url:'https://www.over.org.il/',items:[],status:'empty'};
    if(id==='362,363')return route.fulfill({json:{tenders:{
      362:{...source,status:'ok',items:[{number:'1/2024'}]},
      363:{...source,status:'ok',items:[{number:'2/2024',area:'A'}]}
    }}});
    const reply={
      303:calls.filter(v=>v==='303').length===1?{status:'unavailable'}:
        {...source,status:'ok',items:[{region:'Test region',ratings:[],overall:null}]},
      216477:{...source,status:'partial'},
      216478:{...source,status:'ok',items:[{at_point:true,category:'Test',designation:'Proposal',name:'Example'}]}
    }[id];
    return route.fulfill({json:{nature:{[id]:reply}}});
  });
  await page.goto(home+'govmap-focus.html?layout=inline',{waitUntil:'domcontentloaded'});
  await page.evaluate(()=>{
    const {pointCheck}=window.MunicipalMapFocus,point={x:200000,y:650000};
    document.body.replaceChildren(pointCheck(point,{kind:'nature',expand:true}),
      pointCheck(point,{kind:'tender',expand:true}));
  });
  const landscape=page.locator('[data-lookup="303"]');
  await landscape.locator('button').waitFor();
  await page.locator('[data-lookup="216477"] a').waitFor();
  await page.locator('[data-lookup="216478"] a').waitFor();
  await page.locator('.tenderCheck [data-lookup] a').first().waitFor();
  assert.match(await page.locator('.tenderCheck').innerText(),/לא שויכו מגרשי תכנון או חלקות/);
  assert.match(await page.locator('[data-lookup="216477"]').innerText(),/ייתכנו התאמות נוספות/);
  const proposal=await page.locator('[data-lookup="216478"]').innerText();
  assert.match(proposal,/הנקודה בשטח/);
  assert.match(proposal,/אין מספר תכנית במקור/);
  await landscape.locator('button').click();
  await landscape.locator('a').waitFor();
  assert.match(await landscape.innerText(),/אין דירוג במקור/);
  assert.deepEqual(calls.sort(),['216477','216478','303','303','362,363']);
  await page.evaluate(()=>document.body.append(window.MunicipalMapFocus.pointCheck(
    {x:200000,y:650000},{kind:'canopy',radius:60,expand:true})));
  const coverage=page.locator('.canopyCheck');
  await coverage.locator('button').click();
  await coverage.getByText(/לא נמצאו חופות ממופות/).waitFor();
  assert.doesNotMatch(await coverage.innerText(),/מ״ר|%/);
  assert.equal(await coverage.locator('button').count(),0);
  assert.deepEqual(calls.slice(-2),['canopy','canopy']);
  console.log('No guessed links or ratings, partial coverage and isolated landscape retry passed');
}
async function checkParcels(page,mobile){
  // Application 5744-3/2023 lists block 201054 and three separate parcels.
  // The coordinates below were checked separately in GovMap's parcel view.
  const record='intake-kz-planning-5744-3-2023';
  await page.goto(url+'&'+new URLSearchParams({view:'records',record,event:'record-'+record,scope:'record:'+record}),
    {waitUntil:'domcontentloaded'});
  const frame=page.frameLocator('main > iframe');
  const find=s=>frame.locator(s).first();
  await find('#rag-dashboard[data-reader-ready=true]').waitFor({state:'attached'});
  await find(mobile?'.r-mobile-map':'.r-open-map').click();
  await find('#narrative-map[data-map-render=rendered]').waitFor({state:'attached'});
  const map=find('#layout-govmap'),menu=find('.protocolLayerMenu');
  const start=await state(map);
  const samples=[[128,263976.47,765719.27],[139,264059.85,765607.35],[140,264013.23,765670.02]];
  const requests=[];
  page.on('request',r=>{
    const u=new URL(r.url());
    if(u.pathname==='/context-api/map-object'&&u.searchParams.get('layer')==='parcel_all')requests.push(u.searchParams);
  });
  async function selectParcel(index){
    const [parcel,east,north]=samples[index];
    const extent=await map.evaluate(n=>n.contentWindow.municipalMapState.extent);
    const box=await map.boundingBox();
    const x=box.x+box.width*(east-extent.xmin)/(extent.xmax-extent.xmin);
    const y=box.y+box.height*(extent.ymax-north)/(extent.ymax-extent.ymin);
    if(mobile)await page.touchscreen.tap(x,y);
    else await page.mouse.click(x,y);
    const dialog=find('#protocol-map-object[open]'),card=dialog.locator('.parcelOutline');
    await card.locator('.parcelPart[data-at-point=true]').first().waitFor();
    assert.equal(await card.locator('.parcelPart').count(),3);
    assert.equal(await card.locator('[data-at-point=true]').count(),1);
    const selected=await card.locator('[data-at-point=true] span').innerText();
    assert.equal(selected,'גוש 201054 · חלקה '+parcel);
    assert.match(await dialog.locator('article h3').first().innerText(),/504/);
    assert.equal(await dialog.locator('a[href*="5744-3.2023"]').count(),1);
    const links=await card.locator('.parcelPart a').evaluateAll(list=>list.map(a=>a.href));
    function exact(href,x,y,layers='11,14,15,21'){
      const u=new URL(href),c=Number(x).toFixed(2)+','+Number(y).toFixed(2);
      assert.equal(u.origin,'https://www.govmap.gov.il');
      assert.equal(u.searchParams.get('c'),c);
      assert.equal(u.searchParams.get('lay'),layers);
      assert.equal(u.searchParams.get('bs'),layers+'|'+c);
    }
    for(const [i,[,e,n]] of samples.entries())exact(links[i],e,n);
    const current=requests.at(-1);
    const compare=await card.locator('.lotComparison a').evaluateAll(list=>list.map(a=>a.href));
    assert.equal(compare.length,2);
    exact(compare[0],current.get('x'),current.get('y'),'14');
    exact(compare[1],current.get('x'),current.get('y'));
    assert.ok(await dialog.locator('.protocolMapObjectBody').evaluate(n=>n.scrollWidth<=n.clientWidth+1));
    return dialog;
  }
  const first=await selectParcel(2);
  await first.locator('.protocolMapInfoHeader button').click();
  await menu.locator(':scope > summary').click();
  // Presets add to the automatic planning layers. Clear those first so this
  // comparison exercises the four selected layers on their own.
  await menu.locator('.nationalLayers > summary').click();
  await menu.locator('.nationalActions button').last().click();
  await confirmed(map,[]);
  await menu.locator('.rm-filter-input').fill('מגרש וייעוד');
  await menu.locator('[data-preset="11,14,15,21"]').click();
  const active=await confirmed(map,['retzefmigrashim','mehoziot_app_yk','sub_gush_all','parcel_all']);
  assert.deepEqual(active.shapes,start.shapes);
  assert.deepEqual(active.center,start.center);
  await menu.locator(':scope > summary').click();
  const second=await selectParcel(0);
  await second.locator('.planningCheck [data-lookup="21,15"] b').first().waitFor();
  assert.match(await second.locator('.planningCheck').innerText(),/חלקה 128/);
  assert.equal(await second.locator('.lotComparison').count(),1);
  assert.equal(requests.length,2);
  assert.equal(new URL(page.url()).searchParams.get('record'),record);
  console.log(mobile?'mobile':'desktop','parcel 140 to 128, all three samples, plan comparison and original outline passed');
}
async function checkTenders(page,mobile){
  const calls=[];
  page.on('request',r=>{
    if(r.url().includes('/context-api/map-object?'))calls.push(new URL(r.url()).searchParams);
  });
  await page.goto(url,{waitUntil:'domcontentloaded'});
  await page.locator('[data-tab=area]').click();
  const directory=page.locator('#reader-home .placeDirectory'),map=page.locator('.rh-map');
  await directory.locator(':scope > summary').click();
  const input=directory.locator('input');
  await input.fill('112/2025');
  const areas=directory.locator('button[data-area-id]');
  assert.deepEqual(await areas.evaluateAll(nodes=>nodes.map(n=>n.dataset.areaId).sort()),
    ['378','439','604','611'].map(n=>'yovel-rmi-112-lot-'+n));
  await input.fill('גוש 201030 חלקה 178');
  await directory.locator('[data-area-id=yovel-rmi-112-lot-604]').click();
  const panel=page.locator('.rh-picked .rh-nearby:not([aria-busy])');
  await panel.locator('.rh-selected-area').waitFor();
  assert.match(await panel.locator('.rh-selected-area').innerText(),/נקודת דוגמה/);
  const before=await confirmed(map,[]);
  assert.equal(before.ring.radius_m,100);
  assert.match(before.shapes[0][0],/^POLYGON/);
  assert.ok(before.center.x>263775 && before.center.x<263813 && before.center.y>766231 && before.center.y<766269);
  const menu=page.locator('#reader-home .nationalLayers');
  await menu.locator(':scope > summary').click();
  await menu.locator('[data-preset="362,363,11,15,21"]').click();
  const active=await confirmed(map,['retzefmigrashim','sub_gush_all','parcel_all','michrazim','michrazim_haluka']);
  assert.deepEqual(active.shapes,before.shapes);
  assert.deepEqual(active.center,before.center);
  await menu.locator(':scope > summary').click();
  assert.equal(calls.length,0);
  const card=panel.locator('.tenderCheck');
  await card.locator('summary').click();
  await card.locator('[data-lookup] small,button').first().waitFor();
  const details=await card.innerText();
  assert.match(details,/112\/2025 · מתחם ג/);
  assert.match(details,/ג\/16015 · מגרש 604/);
  assert.match(details,/גוש 201030 · חלקה 178/);
  assert.equal(await card.locator('a[href^="https://apps.land.gov.il/"]').getAttribute('href'),
    'https://apps.land.gov.il/MichrazimSite/#/michraz/20250112');
  assert.equal(await card.locator('a[href^="https://www.over.org.il/archive/"]').count(),2);
  assert.deepEqual(calls.map(q=>q.get('layers')),['362,363']);
  assert.equal(Number(calls[0].get('x')),before.center.x);
  assert.equal(Number(calls[0].get('y')),before.center.y);
  const planning=panel.locator('.planningCheck');
  await planning.locator('summary').click();
  await planning.locator('[data-lookup="21,15"] b').first().waitFor();
  assert.match(await planning.innerText(),/חלקה 178 · גוש 201030/);
  await menu.locator(':scope > summary').click();
  await menu.locator('.nationalActions button').last().click();
  await confirmed(map,[]);
  await menu.locator('[data-preset="203,303,216477,216478"]').click();
  const context=await confirmed(map,['mehoziot_app_taba','open_area_sens','res_parks_meforat','layer_216478']);
  await menu.locator(':scope > summary').click();
  assert.deepEqual(context.shapes,before.shapes);
  assert.equal(calls.filter(q=>q.get('layers')==='303').length,0);
  const nature=panel.locator('.natureCheck');
  for(const radius of ['1000','500']){
    await page.locator('.rh-picked select[aria-label="מרחק מהנקודה שסומנה"]').selectOption(radius);
    await panel.waitFor();
    const pin=await confirmed(map,context.layers);
    assert.equal(pin.ring.radius_m,Number(radius));
    assert.deepEqual(pin.center,before.center);
    assert.equal(pin.shapes[0][0],before.shapes[0][0]);
    await nature.locator(':scope > summary').click();
    for(const id of ['303','216477','216478']){
      const part=nature.locator('[data-lookup="'+id+'"]');
      await part.locator('a,button').first().waitFor();
      assert.equal(await part.locator('a').count(),1,await part.innerText());
      const request=calls.findLast(q=>q.get('layers')===id);
      assert.equal(request.get('radius'),id==='303'?null:radius);
    }
    const landscape=await nature.locator('[data-lookup="303"]').innerText();
    assert.match(landscape,/במת הגולן · צפון הגולן/);
    assert.match(landscape,/244\.4/);
    assert.match(landscape,/רגישות כוללת · בינונית/);
    assert.match(landscape,/צומח וחי · גבוהה ביותר/);
    const reserves=await nature.locator('[data-lookup="216477"]').innerText();
    if(radius==='1000'){
      assert.match(reserves,/יהודיה/);
      assert.match(reserves,/מחוץ לשטח · כ־735 מ׳/);
      assert.match(reserves,/219-0252346/);
    }else assert.match(reserves,/אין התאמה/);
    assert.match(await nature.locator('[data-lookup="216478"]').innerText(),/אין התאמה/);
    assert.equal(await nature.evaluate(n=>n.scrollWidth<=n.clientWidth+2),true);
  }
  console.log(mobile?'mobile':'desktop','landscape unchanged, Yehudiya outside pin at 1 km and absent at 500 m passed');
  // Switching to a known point must remove both the plot outline and its details.
  await page.locator('#rh-query').fill('59862');
  await page.locator('#rh-query').press('Enter');
  await panel.locator('.rh-selected-area').waitFor({state:'detached'});
  await panel.waitFor();
  const stop=await confirmed(map,context.layers);
  assert.notDeepEqual(stop.center,active.center);
  assert.ok(!stop.shapes.flat().includes(before.shapes[0][0]));
  assert.equal(await card.locator('[data-lookup]').count(),0);
  console.log(mobile?'mobile':'desktop','tender area, planning plot, independent parcel and switched pin passed');
  const cover=panel.locator('.canopyCheck');
  // Nearby decision polygons and label positions can change with scale.
  // Compare each radius with its own drawing before enabling tree crowns.
  const range=page.locator('select[aria-label="מרחק מהנקודה שסומנה"]');
  await range.selectOption('250');
  await cover.waitFor();
  const original250=await confirmed(map,context.layers);
  assert.equal(original250.ring.radius_m,250);
  await range.selectOption(String(stop.ring.radius_m));
  await cover.waitFor();
  assert.deepEqual((await confirmed(map,context.layers)).shapes,stop.shapes);
  assert.equal(calls.filter(q=>q.get('layers')==='canopy').length,0);
  await cover.locator('summary').click();
  await cover.locator('b').waitFor();
  assert.match(await cover.innerText(),/3,620 מ״ר/);
  assert.match(await cover.innerText(),/אינה מדידה של הצל/);
  const requests=calls.filter(q=>q.get('layers')==='canopy');
  assert.equal(requests.length,1);
  assert.equal(requests[0].get('radius'),'100');
  assert.equal(Number(requests[0].get('x')),stop.center.x);
  assert.equal(Number(requests[0].get('y')),stop.center.y);
  const toggle=cover.locator('button[aria-pressed]');
  await toggle.click();
  await cover.locator('[aria-pressed=true]').waitFor();
  const drawn=await confirmed(map,context.layers);
  assert.deepEqual(drawn.center,stop.center);
  assert.deepEqual(drawn.ring,stop.ring);
  assert.deepEqual(drawn.shapes.slice(1),stop.shapes);
  assert.ok(drawn.shapes[0].length>0 && drawn.shapes[0].every(w=>w.startsWith('POLYGON')));
  assert.equal(drawn.count,stop.count+drawn.shapes[0].length);
  await toggle.click();
  await page.waitForFunction(()=>!document.querySelector('.rh-map').contentWindow.municipalMapState.focus
    .shapes.some(s=>s.style_key==='canopy'));
  assert.deepEqual((await state(map)).shapes,stop.shapes);
  await toggle.click();
  await cover.locator('[aria-pressed=true]').waitFor();
  await range.selectOption('250');
  await panel.locator('.canopyCheck:not([open])').waitFor();
  const resized=await confirmed(map,context.layers);
  assert.equal(resized.ring.radius_m,250);
  assert.deepEqual(resized.center,stop.center);
  assert.deepEqual(resized.shapes,original250.shapes);
  assert.equal(resized.count,original250.count);
  assert.equal(calls.filter(q=>q.get('layers')==='canopy').length,1);
  console.log(mobile?'mobile':'desktop','mapped crowns toggled, layers preserved and old footprints cleared on radius change');
}
async function checkTransportOutage(page){
  const counts={};
  await page.route('**/context-api/map-object?*',route=>{
    const id=new URL(route.request().url()).searchParams.get('layers');
    counts[id]=(counts[id]||0)+1;
    const point={x:200000,y:700000},archive={archived_at:'2026-10-01',source_url:'https://www.over.org.il/archive/test'};
    const result={
      20:{status:'ok',total:1,items:[{point,name:'Terminal',code:'012',distance_m:3,records:2,
        descriptions:['Platform A','Platform B']}]},
      210506:counts[id]===1?{status:'unavailable'}:{status:'empty',total:0,items:[]},
      239488:{status:'ok',total:1,items:[{name:'Campus',code:'15',point,authority:'Site manager'}]}
    }[id];
    return route.fulfill({json:{transport:{[id]:{...archive,...result}}}});
  });
  await page.goto(home+'govmap-focus.html?layout=inline',{waitUntil:'domcontentloaded'});
  await page.evaluate(()=>document.body.replaceChildren(window.MunicipalMapFocus.pointCheck(
    {x:200000,y:700000},{kind:'transport',expand:true})));
  const card=page.locator('.transportCheck'),stops=card.locator('[data-lookup="20"]');
  await stops.locator('.stopDirections summary').click();
  assert.match(await stops.innerText(),/Platform A/);
  assert.match(await stops.innerText(),/Platform B/);
  await card.getByText(/Site manager/).waitFor();
  await card.locator('[data-lookup="210506"] button').click();
  await card.getByText(/לא נמצאו קטעי דרך/).waitFor();
  assert.match(await stops.innerText(),/Platform A/);
  assert.match(await card.innerText(),/Site manager/);
  assert.deepEqual(counts,{20:1,210506:2,239488:1});
  console.log('Shared stop details and isolated road-layer retry passed');
}
async function transportReady(card){
  for(const id of ['20','210506','239488']){
    const part=card.locator('[data-lookup="'+id+'"]');
    await part.locator('a,button').first().waitFor();
    assert.equal(await part.locator('button').count(),0,await part.innerText());
    assert.equal(await part.locator('a[href^="https://www.over.org.il/archive/"]').count(),1);
  }
  assert.ok(await card.evaluate(n=>n.scrollWidth<=n.clientWidth+2));
}
async function checkTransport(page,mobile){
  const calls=[];
  page.on('request',r=>{
    const u=new URL(r.url());
    if(u.pathname==='/context-api/map-object')calls.push(u.searchParams);
  });
  await page.goto(url,{waitUntil:'domcontentloaded'});
  await page.locator('[data-tab=area]').click();
  const query=page.locator('#rh-query');
  await query.fill('59862');await query.press('Enter');
  const map=page.locator('#reader-home .rh-map'),menu=page.locator('#reader-home .nationalLayers');
  const panel=page.locator('.rh-picked .rh-nearby:not([aria-busy])'),card=panel.locator('.transportCheck');
  const range=page.locator('select[aria-label="מרחק מהנקודה שסומנה"]');
  await card.waitFor();await range.selectOption('100');await card.waitFor();
  const before=await confirmed(map,[]);
  assert.equal(before.ring.radius_m,100);
  await menu.locator(':scope > summary').click();
  await page.locator('#reader-home [data-density=all]').click();
  await menu.locator('[data-preset="20,210506,239488"]').click();
  const active=await confirmed(map,['bus_stops','roadauthority','area_authority']);
  assert.deepEqual(active.shapes,before.shapes);
  assert.deepEqual(active.center,before.center);
  assert.deepEqual(active.ring,before.ring);
  await menu.locator(':scope > summary').click();
  assert.equal(calls.length,0);
  await card.locator(':scope > summary').click();
  await transportReady(card);
  const stops=card.locator('[data-lookup="20"]'),road=card.locator('[data-lookup="210506"]');
  assert.match(await stops.innerText(),/59862 · פחות ממטר/);
  assert.match(await stops.innerText(),/59863 · כ־81 מ׳/);
  assert.match(await road.innerText(),/דרך 9088 · כ־10 מ׳/);
  assert.match(await road.innerText(),/נתיבי ישראל \(10101\)/);
  assert.match(await card.locator('[data-lookup="239488"]').innerText(),/אינה בתוך מתחם/);
  for(const [link,expected] of [[stops.locator('a').nth(1),'20|266102.55,765936.89'],
    [road.locator('a').first(),'210506|266166.56,765890.39']]){
    const source=new URL(await link.getAttribute('href'));
    assert.equal(source.origin,'https://www.govmap.gov.il');
    assert.equal(source.searchParams.get('bs'),expected);
  }
  assert.deepEqual(calls.map(q=>q.get('layers')).sort(),['20','210506','239488']);
  assert.ok(calls.every(q=>q.get('radius')==='100'&&Number(q.get('x'))===before.center.x&&Number(q.get('y'))===before.center.y));
  const directory=page.locator('#reader-home .placeDirectory');
  await directory.locator(':scope > summary').click();
  await directory.locator('input').fill('מגרש 513');
  await directory.locator('[data-area-id=kz-district12-lot-513]').click();
  await panel.locator('.rh-selected-area').waitFor();
  const site=await confirmed(map,active.layers);
  assert.notDeepEqual(site.center,before.center);
  for(const radius of ['500','1000']){
    await range.selectOption(radius);
    await card.locator(':scope > summary').click();
    await transportReady(card);
    const details=await stops.innerText();
    assert.doesNotMatch(details,/59862|59863/);
    if(radius==='500')assert.match(details,/לא נמצאו נקודות תחנה/);
    else{
      assert.match(details,/מיקומי תחנות · 7/);
      assert.match(details,/53184 · כ־734 מ׳/);
      assert.equal(new URL(await stops.locator('a').first().getAttribute('href')).searchParams.get('bs'),
        '20|264991.52,766024.74');
    }
    const now=await confirmed(map,active.layers);
    assert.deepEqual(now.center,site.center);
    assert.equal(now.ring.radius_m,Number(radius));
    assert.deepEqual(now.shapes[0],site.shapes[0]);
  }
  console.log(mobile?'mobile':'desktop','separate stops, road authority and site check, plot 513 at 500/1000 m passed');
}
async function checkFringe(page,mobile){
  await page.goto(url,{waitUntil:'domcontentloaded'});
  await page.locator('[data-tab=area]').click();
  const directory=page.locator('#reader-home .placeDirectory'),map=page.locator('.rh-map');
  await directory.locator(':scope > summary').click();
  // The picker builds the list on the native details toggle event.
  await directory.locator('[data-area-id]').first().waitFor();
  assert.equal(await directory.locator('[data-area-id]').count(),45);
  await directory.locator('input').fill('מגרש 513');
  await directory.locator('[data-area-id=kz-district12-lot-513]').click();
  const panel=page.locator('.rh-picked .rh-nearby:not([aria-busy])');
  await panel.locator('.rh-selected-area').waitFor();
  assert.match(await panel.locator('.rh-map-coverage').innerText(),/מחוץ לשטח החיפוש המקומי/);
  const before=await confirmed(map,[]);
  assert.match(before.shapes[0][0],/^POLYGON/);
  const menu=page.locator('#reader-home .nationalLayers');
  await menu.locator(':scope > summary').click();
  await menu.locator('[data-preset="125,202,124,224990"]').click();
  const active=await confirmed(map,['regional_authorities','mt_il','local_committees','layer_224990']);
  assert.deepEqual(active.center,before.center);
  assert.deepEqual(active.shapes,before.shapes);
  const selected=new URL(await panel.locator('.rh-national-source').getAttribute('href'));
  assert.equal(selected.searchParams.get('lay'),'202,125,124,224990');
  await menu.locator(':scope > summary').click();
  const card=panel.locator('.authorityCheck');
  await card.locator('summary').click();
  await katzrinBorders(card);
  const parcel=panel.locator('.planningCheck');
  await parcel.locator('summary').click();
  await parcel.locator('[data-lookup="21,15"] b').first().waitFor();
  assert.match(await parcel.innerText(),/חלקה 141 · גוש 201054/);
  const designation=new URL(await parcel.locator('.lotComparison a').first().getAttribute('href'));
  assert.equal(designation.searchParams.get('bs'),'14|264536.69,765448.97');
  const district=parcel.locator('.planUses').filter({hasText:'99000514015'});
  await district.locator('summary').waitFor();
  assert.equal(await parcel.locator('.planUses[open]').count(),0);
  assert.doesNotMatch(await parcel.innerText(),/פארק \/ גן ציבורי/);
  await district.locator('summary').click();
  assert.match(await district.innerText(),/הרשימה מתייחסת לכל שטח התכנית/);
  assert.match(await district.innerText(),/פארק \/ גן ציבורי/);
  assert.match(await district.innerText(),/מגורים א'/);
  const xplan=new URL(await district.locator('a').getAttribute('href'));
  assert.equal(xplan.origin+xplan.pathname,'https://ags.iplan.gov.il/xplan/');
  assert.equal(xplan.searchParams.get('p1'),'תמל/ 1032');
  const other=parcel.locator('.planUses').filter({hasText:'2005385668'});
  await other.locator('summary').click();
  assert.match(await other.innerText(),/תכנית מאושרת אחרת/);
  assert.doesNotMatch(await other.innerText(),/מגורים א'/);
  assert.ok(await parcel.evaluate(n=>n.scrollWidth<=n.clientWidth+2));
  assert.deepEqual((await state(map)).shapes,before.shapes);
  console.log(mobile?'mobile':'desktop','plan uses, separate editions and GovMap point link passed');
  // A synthetic address returned at both the published fringe and a point
  // beyond the municipality should select only the in-town candidate.
  const address='בדיקת גבול 17';
  const candidates=['3975972.77262 3899243.29390','3972628.13712 3893066.50367'];
  await page.route('https://www.govmap.gov.il/api/search-service/autocomplete',route=>route.fulfill({
    headers:{'Access-Control-Allow-Origin':'*'},
    json:{results:candidates.map(xy=>({text:address,type:'address',shape:'POINT('+xy+')'}))}
  }));
  const query=page.locator('#rh-query');
  await query.fill(address);
  await query.press('Enter');
  await page.locator('.rh-picked h2').filter({hasText:address}).waitFor();
  await panel.locator('.rh-map-coverage').waitFor();
  const located=await confirmed(map,active.layers);
  assert.ok(Math.hypot(located.center.x-before.center.x,located.center.y-before.center.y)<1);
  assert.equal(await panel.locator('.rh-selected-area').count(),0);
  console.log(mobile?'mobile':'desktop','municipal fringe, four boundary layers, plot 513 and parcel 141 passed');
}
// Only the embedded viewer's authenticated directory is interrupted. A real
// catalogue, native street image and the selected layer must still arrive.
async function directoryFailure(page,lookup,errors,persistent){
  assert.equal(new URL(url).hostname,'127.0.0.1');
  const directory=u=>u.origin==='https://www.govmap.gov.il'&&
    u.pathname==='/api/layers-catalog/catalog'&&u.searchParams.has('apiToken');
  let injected=0;
  const documents=[],statuses=[];
  page.on('requestfinished',req=>{
    if(directory(new URL(req.url())))documents.push(lookup.instance(req.frame()));
  });
  page.on('response',res=>{
    if(directory(new URL(res.url())))statuses.push(res.status());
  });
  // WebKit can skip network interception in the second cross-origin
  // frame. Reproduce the missing renderer data at the SDK boundary there.
  const simulate=persistent&&page.context().browser().browserType().name()==='webkit';
  if(simulate)await page.addInitScript(()=>{
    if(location.pathname!=='/govmap-focus.html'||!location.search.includes('v=1'))return;
    document.addEventListener('load',e=>{
      if(!e.target.src?.endsWith('/govmap.api.js'))return;
      window.directoryMisses=0;
      window.govmap.getLayerRenderer=async()=>{window.directoryMisses++;return {data:null};};
    },true);
  });
  await page.context().route(directory,route=>{
    if((!persistent||simulate)&&injected)return route.continue();
    injected++;
    return route.fulfill({status:502,contentType:'application/json',body:'{}'});
  });
  await page.goto(url,{waitUntil:'domcontentloaded'});
  await page.locator('[data-tab=area]').click();
  await page.locator('.rh-caption p').filter({hasText:'בחרו נקודה'}).waitFor();
  const map=page.locator('.rh-map'),menu=page.locator('#reader-home .nationalLayers');
  const dir=page.locator('#reader-home .placeDirectory');
  await dir.locator('summary').click();
  await dir.locator('input').fill('112/2025');
  await dir.locator('[data-area-id="yovel-rmi-112-lot-378"]').click();
  await page.locator('.rh-selected-area').waitFor();
  await menu.locator('summary').click();
  await menu.locator('[data-density=all]').click();
  const before=await confirmed(map,[]);
  const view=()=>map.evaluate(n=>{
    const {level,extent:e}=n.contentWindow.municipalMapState;
    return [level,(e.xmin+e.xmax)/2,(e.ymin+e.ymax)/2];
  });
  const [level,x,y]=await view();
  const layer=menu.locator('[data-national="362"]');
  await layer.click();
  await menu.locator('[data-national="362"][data-status="'+(persistent?'unavailable':'enabled')+'"]').waitFor({timeout:15000}).catch(error=>{
    console.error('Observed directory responses',statuses,'injected',injected);
    throw error;
  });
  const after=await confirmed(map,persistent?[]:['michrazim']);
  await page.locator('.rh-picked .rh-nearby:not([aria-busy])').waitFor();
  const [zoom,u,v]=await view();
  assert.equal(zoom,level);
  assert(Math.hypot(u-x,v-y)<5);
  assert.deepEqual(after.center,before.center);
  assert.deepEqual(after.ring,before.ring);
  assert.deepEqual(after.shapes,before.shapes);
  assert.equal(await layer.getAttribute('aria-pressed'),'true');
  assert.equal(await menu.locator('[data-retry-layers]').isVisible(),persistent);
  if(persistent)await menu.getByRole('status').filter({hasText:'המפה חלקית'}).waitFor();
  assert.deepEqual(statuses,persistent&&!simulate?[502,502]:[502,200]);
  assert.equal(injected,persistent&&!simulate?2:1);
  if(simulate)assert.equal(await map.evaluate(n=>n.contentWindow.directoryMisses),3);
  assert.equal(documents.length,2);
  const [original,next]=documents;
  assert(original&&next&&original!==next&&next.images.has(0));
  assert(next.catalogue.some(c=>c.valid&&c.auth&&c.done&&c.status===200));
  assert.equal(await page.evaluate(()=>performance.getEntriesByType('navigation').length),1);
  for(let i=0;i<injected;i++){
    const index=errors.indexOf('502 other provider');
    assert(index>=0);errors.splice(index,1);
  }
  console.log('Directory',statuses,simulate?'missing SDK data':'HTTP','same pin, shapes, zoom and camera, selected layer',after.layers);
}

async function check(browserType,mobile){
  const browser=await browserType.launch();
  const errors=[],aborts=[];
  let page,lookup;
  async function reset(){
    if(page)await page.context().close();
    page=await browser.newPage({isMobile:mobile,hasTouch:mobile,locale:'he-IL',
      viewport:mobile?{width:390,height:844}:{width:1376,height:860}});
    page.setDefaultTimeout(28000);
    lookup=await monitorMap(page,errors,aborts);
    page.on('response',r=>{if(r.url().startsWith(home)&&r.status()>=400)
      errors.push(r.status()+' '+new URL(r.url()).pathname);});
  }
  try{
    if(process.argv.includes('--directory')){
      for(const persistent of [false,true]){
        await reset();
        await verifiedWorkflow(browserType.name()+' directory',()=>directoryFailure(page,lookup,errors,persistent),errors,aborts);
      }
      return;
    }
    await reset();
    await verifiedWorkflow(browserType.name()+' national overlays',async()=>{
      await page.goto(url,{waitUntil:'domcontentloaded'});
      const exact=[];
      page.on('request',r=>{if(r.url().includes('/context-api/map-object?'))exact.push(r.url());});
      await page.locator('[data-tab=area]').click();
      const menu=page.locator('#reader-home .nationalLayers'), map=page.locator('.rh-map');
      // Validate the full native catalogue, independent of local samples.
      await menu.locator('summary').click();
      await page.locator('#reader-home [data-density=all]').click();
      assert.equal(await menu.locator('button[data-national]').count(),groups.flat().length);
      await menu.locator('.nationalActions button').first().click();
      await menu.locator('[data-national="203"][data-status="enabled"]').waitFor();
      await confirmed(map,planning);
      assert.ok(await map.evaluate(n=>n.getBoundingClientRect().top<innerHeight));
      await menu.locator('summary').click();
      await page.locator('#rh-query').fill('59862');
      await page.locator('#rh-query').press('Enter');
      const panel=page.locator('.rh-picked .rh-nearby:not([aria-busy])');
      await panel.waitFor();
      const before=await confirmed(map,planning);
      assert.equal(before.ring.radius_m,500);
      assert.equal(exact.length,0);
      const source=panel.locator('.rh-national-source');
      async function checkLink(ids){
        const url=new URL(await source.getAttribute('href'));
        assert.equal(url.origin,'https://www.govmap.gov.il');
        const position=before.center.x.toFixed(2)+','+before.center.y.toFixed(2);
        assert.equal(url.searchParams.get('c'),position);
        assert.equal(url.searchParams.get('lay'),ids.join(','));
        assert.equal(url.searchParams.get('bs'),ids.join(',')+'|'+position);
      }
      await checkLink([203,21,15]);
      const lookup=panel.locator('.planningCheck');
      await lookup.locator('summary').click();
      await lookup.locator('[data-lookup="203"] a[href^="https://mavat.iplan.gov.il/"]').first().waitFor();
      await lookup.locator('[data-lookup="21,15"] b').first().waitFor();
      assert.match(await lookup.innerText(),/גוש 201000/);
      const records=await lookup.locator('[data-lookup="203"]').innerText();
      assert.match(records,/סוג תכנית/);
      assert.match(records,/פרסום ברשומות/);
      assert.match(records,/עדכון במקור/);
      assert.match(await lookup.innerText(),/2011/);
      const requested=()=>exact.map(href=>new URL(href).searchParams.get('layers')).sort();
      // One request per source. Authority details stay idle until requested.
      assert.deepEqual(requested(),['203','21,15']);
      const authority=panel.locator('.authorityCheck');
      await authority.locator('summary').click();
      await katzrinBorders(authority);
      await menu.locator('summary').click();
      await menu.locator('.nationalActions button').last().click();
      const cleared=await confirmed(map,[]);
      assert.ok(await source.isHidden());
      assert.equal(await source.getAttribute('href'),null);
      assert.deepEqual(cleared.center,before.center);
      assert.deepEqual(cleared.ring,before.ring);
      assert.deepEqual(cleared.shapes,before.shapes);
      assert.deepEqual(requested(),['124','125','202','203','21,15','224990']);
      assert.ok(await lookup.getAttribute('open')!==null);
      console.log(browserType.name(),'cold map, three planning layers, on-demand check and preserved pin passed');
      const census=panel.locator('.censusCheck');
      await census.locator('summary').click();
      await katzrinCensus(census);
      await menu.locator('[data-preset="13,17,18,96,200555,20"]').click();
      const services=await confirmed(map,['stat_area_2022','school','kids_g','clinics','tipat_halav','bus_stops']);
      assert.deepEqual(services.ring,before.ring);
      assert.deepEqual(services.center,before.center);
      await checkLink([13,17,18,96,200555,20]);
      assert.deepEqual(requested(),['124','125','13','202','203','21,15','224990']);
      assert.equal(await menu.locator('a[href^="https://www.gov.il/he/service/appointment_for_family"]').count(),1);
      assert.equal(await menu.locator('a[href="https://registries.health.gov.il/Institutions"]').count(),1);
      // The original archive point is about 423 m from this bus stop.
      // Changing the radius must replace the list, without changing the pin.
      await menu.locator('summary').click();
      const range=page.locator('select[aria-label="מרחק מהנקודה שסומנה"]');
      const facilities=panel.locator('.healthCheck');
      for(const [radius,count] of [[500,1],[250,0],[2000,3],[500,1]]){
        if(await range.inputValue()!==String(radius))await range.selectOption(String(radius));
        await facilities.locator('summary').filter({hasText:radius+' מ׳'}).click();
        const found=facilities.locator('[data-lookup="200555"]');
        await found.locator('b,button').first().waitFor();
        const output=await found.innerText();
        assert.equal(await found.locator('a').count(),count,output);
        if(count){
          assert.match(output,/מכבי/);
          assert.match(output,/זויתן 128/);
          assert.match(output,/423 מ׳/);
          assert.equal(new URL(await found.locator('a').first().getAttribute('href')).searchParams.get('lay'),'200555');
        }else assert.match(output,/ייתכנו שירותים/);
        if(count===3)assert.equal((output.match(/אין כתובת מלאה/g)||[]).length,2);
        assert.ok(await facilities.evaluate(el=>el.scrollWidth<=el.clientWidth+1));
      }
      console.log(browserType.name(),'service markers at 500, 250, 2000 and 500 m passed');
      await menu.locator('summary').click();
      await menu.locator('.nationalActions button').last().click();
      await confirmed(map,[]);
      assert.equal(await facilities.count(),0);
      console.log(browserType.name(),'2022 locality scope, age bands, health links and six service overlays passed');
      await menu.locator('[data-preset="203,53,142,227584"]').click();
      const water=await confirmed(map,['mehoziot_app_taba','water_flow','basin','layer_227584']);
      await checkLink([203,53,142,227584]);
      assert.deepEqual(water.center,before.center);
      assert.deepEqual(water.ring,before.ring);
      assert.equal(requested().includes('53'),false);
      await menu.locator('summary').click();
      const drainage=panel.locator('.drainageCheck');
      await drainage.locator('summary').click();
      await katzrinDrainage(drainage,true);
      assert.equal(new URL(exact.find(s=>new URL(s).searchParams.get('layers')==='53')).searchParams.get('radius'),'500');
      await menu.locator('summary').click();
      await menu.locator('.nationalActions button').last().click();
      await confirmed(map,[]);
      console.log(browserType.name(),'drainage context, nearest segment, scale and original pin passed');
      if(!mobile){
        // Ask the live SDK for the public numeric IDs, independent of menu labels.
        const {lookup,missing}=await map.evaluate(async n=>{
          const w=n.contentWindow;
          const aliases=w.MunicipalMapFocus.nationalLayers.flatMap(l=>l.aliases);
          // A valid SDK response can omit individual renderers even while
          // their layers are drawn. Re-query only absent entries, once.
          async function read(names){
            const source=await w.govmap.getLayerRenderer({LayerNames:names},'map');
            return Object.fromEntries(source.data.renderers.map(r=>[String(r.layerId),r.layerName]));
          }
          const lookup=await read(aliases);
          const missing=aliases.filter(name=>!Object.values(lookup).includes(name));
          if(missing.length)Object.assign(lookup,await read(missing));
          return {lookup,missing};
        });
        if(missing.length)console.warn('Partial GovMap catalogue. Requested missing names once:',missing);
        assert.deepEqual(Object.keys(lookup).sort(),groups.flat().map(String).sort());
        const declared=await map.evaluate(n=>Object.fromEntries(n.contentWindow.MunicipalMapFocus.nationalLayers
          .map(l=>[l.number,l.aliases[0]])));
        assert.deepEqual(lookup,declared);
        for(const ids of groups){
          for(const id of ids)await menu.locator('[data-national="'+id+'"]').click();
          const draw=await confirmed(map,ids.map(id=>lookup[id]));
          assert.deepEqual(draw.shapes,before.shapes);
          assert.deepEqual(draw.center,before.center);
          assert.equal(await menu.locator('[data-status=enabled]').count(),ids.length);
          await checkLink(ids);
          console.log('GovMap confirmed',ids.join(','));
          await menu.locator('.nationalActions button').last().click();
          await confirmed(map,[]);
        }
      }
    },errors,aborts,reset);
    await reset();
    await verifiedWorkflow(browserType.name()+' municipal fringe',()=>checkFringe(page,mobile),errors,aborts,reset);
    await reset();
    await verifiedWorkflow(browserType.name()+' transport context',()=>checkTransport(page,mobile),errors,aborts,reset);
    await reset();
    await verifiedWorkflow(browserType.name()+' tender comparison',()=>checkTenders(page,mobile),errors,aborts,reset);
    await reset();
    await verifiedWorkflow(browserType.name()+' park planning',async()=>{
      await page.goto(url+'&'+new URLSearchParams({view:'records',record:park,event:'record-'+park,scope:'record:'+park}),
        {waitUntil:'domcontentloaded'});
      const frame=page.frameLocator('main > iframe');
      const find=s=>frame.locator(s).first();
      await find('#rag-dashboard[data-reader-ready=true]').waitFor({state:'attached'});
      await find(mobile?'.r-mobile-map':'.r-open-map').click();
      await find('#narrative-map[data-map-render=rendered]').waitFor({state:'attached'});
      const map=find('#layout-govmap'),menu=find('.protocolLayerMenu');
      await find('[data-density=all]').click();
      const original=await confirmed(map,['mehoziot_app_taba','mehoziot_app_yk']);
      await menu.locator(':scope > summary').click();
      const search=menu.locator('.rm-filter-input');
      // Start the manual preset checks from the base map after verifying
      // the plan's automatic backgrounds.
      await menu.locator('.nationalLayers > summary').click();
      await menu.locator('.nationalActions button').last().click();
      await confirmed(map,[]);
      await search.fill('גוש וחלקה');
      await menu.locator('.nationalActions button').first().click();
      await menu.locator('[data-national="15"][data-status="enabled"]').waitFor();
      await confirmed(map,planning);
      await search.fill('125');
      await menu.locator('[data-national="125"]').click();
      await search.fill('מפקד');
      await menu.locator('[data-national="13"]').click();
      await search.fill('פשט הצפה');
      await menu.locator('[data-national="227582"]').click();
      await search.fill('362');
      await menu.locator('[data-national="362"]').click();
      await search.fill('303');
      await menu.locator('[data-national="303"]').click();
      await search.fill('תחנות ורשויות תמרור');
      await menu.locator('[data-preset="20,210506,239488"]').click();
      const active=await confirmed(map,[...planning,'regional_authorities','stat_area_2022','layer_227582',
        'michrazim','open_area_sens','bus_stops','roadauthority','area_authority']);
      assert.deepEqual(active.shapes,original.shapes);
      assert.equal(active.count,original.count);
      assert.deepEqual(active.center,original.center);
      await menu.locator(':scope > summary').click();
      const box=await map.boundingBox();
      if(mobile)await page.touchscreen.tap(box.x+box.width*.51,box.y+box.height*.51);
      else await page.mouse.click(box.x+box.width*.51,box.y+box.height*.51);
      const dialog=find('#protocol-map-object[open]');
      await dialog.locator('.planningCheck [data-lookup="203"] a[href^="https://mavat.iplan.gov.il/"]').first().waitFor();
      await dialog.locator('.planningCheck [data-lookup="21,15"] b').first().waitFor();
      const authority=dialog.locator('.authorityCheck');
      await katzrinBorders(authority);
      assert.match(await dialog.innerText(),/220-0804062/);
      assert.match(await dialog.locator('.planningCheck').innerText(),/גוש 201000/);
      await katzrinCensus(dialog.locator('.censusCheck'));
      await katzrinDrainage(dialog.locator('.drainageCheck'));
      const tender=dialog.locator('.tenderCheck');
      await tender.locator('[data-lookup] small,button').first().waitFor();
      assert.equal(await tender.locator('[data-lookup] b').count(),0);
      assert.match(await tender.innerText(),/אין התאמה בנקודה בארכיון זה/);
      const landscape=dialog.locator('.natureCheck');
      await landscape.locator('[data-lookup="303"] a').waitFor();
      assert.equal(await landscape.locator('[data-lookup]').count(),1);
      assert.match(await landscape.innerText(),/רגישות כוללת/);
      const transport=dialog.locator('.transportCheck');
      assert.equal(await transport.count(),1);
      await transportReady(transport);
      assert.match(await transport.locator('[data-lookup="20"]').innerText(),/59862/);
      assert.match(await transport.locator('[data-lookup="210506"]').innerText(),/דרך 9088/);
      assert.match(await transport.innerText(),/250 מ׳/);
      const crowns=dialog.locator('.canopyCheck');
      assert.equal(await crowns.locator('[data-lookup]').count(),0);
      await crowns.locator('summary').click();
      await crowns.locator('b,button').first().waitFor();
      assert.match(await crowns.innerText(),/מ״ר של חופות עצים ממופות/);
      assert.equal(await crowns.locator('a').getAttribute('href'),'https://ags.iplan.gov.il/services/?f=PlanningPublic&s=nationalcanopytrees/MapServer');
      assert.match(await crowns.innerText(),/100 מ׳/);
      assert.equal(await crowns.locator('button').count(),0);
      assert.deepEqual((await state(map)).shapes,active.shapes);
      assert.ok(await dialog.locator('article').count()>0);
      assert.equal(new URL(page.url()).searchParams.get('record'),park);
      console.log(browserType.name(),'park outline, point lookup, source record and plan links passed');
      await checkLayerRecovery(map,menu,search,dialog,active);
    },errors,aborts,reset);
    await reset();
    await verifiedWorkflow(browserType.name()+' parcel comparison',()=>checkParcels(page,mobile),errors,aborts,reset);
    // These cases have never allowed replay. They still require the same
    // proof before accepting a cancellation on the first attempt.
    for(const test of [checkOutage,checkCensusAndServices,checkAreaAvailability,checkTransportOutage]){
      await reset();
      await verifiedWorkflow(browserType.name()+' '+test.name,()=>test(page),errors,aborts);
    }
  }finally{await browser.close();}
}
(async()=>{
  for(const engine of [chromium,webkit]){
    try{await check(engine,engine===webkit);}
    catch(error){console.error(engine.name(),error);process.exitCode=1;}
  }
})();
