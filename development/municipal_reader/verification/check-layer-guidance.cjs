// Run against a local Reader with MUNICIPAL_READER_PORT. No AI or account is needed.
const assert=require('node:assert/strict');
const {execFileSync}=require('node:child_process');
const path=require('node:path');
const {chromium,webkit}=require(path.join(execFileSync('npm',['root','-g'],{encoding:'utf8'}).trim(),'playwright'));
const {home}=require('./reader-url.cjs');
const {cancelledCatalogue,verifiedWorkflow}=require('./map-retry.cjs');

const city='municipality-katzrin', start=home+'progress-timeline/?municipality='+city;
const records=start+'&view=records';
const decision=id=>records+'&'+new URLSearchParams({record:id,scope:'record:'+id,event:'record-'+id});
const lot='intake-kz-planning-5744-3-2023', foundations='intake-kz-licensing-5744-4-2024';
const parcel='kz-district12-lot-504', plot='yovel-rmi-112-lot-378';

async function check(engine,mobile){
  const browser=await engine.launch(), errors=[], cancellations=[];
  let page,frame,find,map,menu,national,geo;
  async function reset(){
    await page?.context().close();
    page=await browser.newPage({locale:'he-IL',isMobile:mobile,hasTouch:mobile,
      viewport:mobile?{width:390,height:844}:{width:1390,height:930}});
    page.setDefaultTimeout(22000);
    page.on('pageerror',e=>errors.push(e.stack?.split('\n').slice(0,3).join('\n')||e.message));
    page.on('response',r=>{
      if(r.url().startsWith(home)&&r.status()>=400)errors.push(r.status()+' '+new URL(r.url()).pathname);
    });
    await page.exposeBinding('layerAbort',({frame})=>{
      if(new URL(frame.url()).origin==='https://www.govmap.gov.il'){
        const url=new URL(page.url());
        cancellations.push(url.hash||url.searchParams.get('record')||'Nearby');
        console.warn(engine.name(),'GovMap catalogue request canceled at',cancellations.at(-1));
      }
    });
    await page.addInitScript({content:`window.addEventListener('unhandledrejection',e=>{
      if((${cancelledCatalogue.toString()})(location.origin,e.reason))window.layerAbort();
    });`});
    frame=page.frameLocator('main > iframe');
    find=s=>frame.locator(s).first();
    map=find('#layout-govmap');menu=find('.protocolLayerMenu');national=menu.locator('.nationalLayers');
  }
  const log=(...args)=>console.log(engine.name(),...args);
  const go=url=>page.goto(url,{waitUntil:'domcontentloaded'});
  const rendered=()=>find('#narrative-map[data-map-render=rendered]').waitFor({state:'attached'});
  async function openMap(){
    await find('#rag-dashboard[data-reader-ready=true]').waitFor({state:'attached'});
    if(!await find('body.map-expanded').count())await find(mobile?'.r-mobile-map':'.r-open-map').click();
    await rendered();
  }
  async function question(hash){
    // Same mounted Reader, so an unrelated topic has to clear state itself.
    await page.evaluate(h=>{location.hash=h;},hash);
    await find('#pt-dialog[open][data-view="'+hash.split('=')[0]+'"]').waitFor({state:'attached'});
    await openMap();
  }
  async function catalogue(){
    for(const box of [menu,national])if(!await box.evaluate(n=>n.open))await box.locator(':scope > summary').click();
    assert.ok(await menu.locator('.protocolMapPopover').evaluate(n=>n.scrollWidth<=n.clientWidth+2));
  }
  const closeMenu=()=>menu.locator(':scope > summary').click();
  const chosen=()=>national.locator('[data-national][aria-pressed=true]').evaluateAll(ns=>ns.map(n=>Number(n.dataset.national)));
  const suggestions=()=>national.locator('[data-suggest-layer]').evaluateAll(ns=>ns.map(n=>Number(n.dataset.suggestLayer)));
  async function checkMenu(expected,active=[],mode='manual'){
    assert.deepEqual(await chosen(),active);
    if(expected.length)assert.equal(await national.getAttribute('data-selection'),mode);
    const ids=await suggestions();
    for(const id of expected)assert.ok(ids.includes(id),'Missing suggestion '+id+' in '+ids);
    if(!expected.length)assert.deepEqual(ids,[]);
    assert.equal(await national.locator('[data-national]').count(),41);
    log(new URL(page.url()).hash||new URL(page.url()).searchParams.get('record'),expected.length?mode:'no suggestions',active.join(',')||'none');
  }
  async function automatic(ids,aliases){
    await checkMenu(ids,ids,'auto');
    for(const id of ids)await layer(id,'enabled');
    await rendered();
    const actual=await map.evaluate(n=>n.contentWindow.municipalMapState.layers);
    assert.deepEqual(actual.sort(),[...aliases].sort());
  }
  async function evidence(){
    const local=await menu.locator('input[data-layer-id]:checked').evaluateAll(ns=>ns.map(n=>n.dataset.layerId));
    return map.evaluate((node,local)=>{
      const {focus,geometries}=node.contentWindow.municipalMapState;
      return {local,center:focus.center,label:focus.label_he,town:focus.town_only,count:geometries.length,
        shapes:focus.shapes.map(s=>({sites:s.site_ids,wkts:s.wkts,reference:s.reference}))};
    },local);
  }
  async function site(key){
    const shape=(await evidence()).shapes.find(s=>s.sites?.includes(key));
    assert.ok(shape,key);
    assert.deepEqual(shape.wkts,geo.features[key].geometry.wkts);
    return shape;
  }
  const layer=(id,status)=>national.locator('[data-national="'+id+'"][data-status="'+status+'"]').waitFor({state:'attached'});
  async function choose(id,status='enabled'){
    const before=await evidence();
    await catalogue();
    await national.locator('[data-suggest-layer="'+id+'"]').click();
    await layer(id,status);
    await rendered();
    assert.equal(await national.locator('[data-suggest-layer="'+id+'"]').getAttribute('data-status'),status);
    assert.deepEqual(await evidence(),before,'Background changed a source, date, local layer or geometry');
    await closeMenu();
  }
  async function lotHistory(){
    await go(decision(lot));await openMap();
    await automatic([203,15],['mehoziot_app_taba','parcel_all']);
    await checkMenu([203,21,15,11,14],[203,15],'auto');
    const original=await evidence();
    const mention=geo.decision_places.records[lot].find(p=>!p.fallback&&!p.orientation_only&&!p.context_for);
    assert.deepEqual(original.shapes[0].wkts,geo.decision_places.objects[mention.object].geometry.wkts);
    assert.match(original.label,/2023/);
    assert.ok(original.shapes[0].reference.links.some(l=>l.href===mention.map_url));
    await find(mobile?'.rm-open-decision':'.rm-return').click();
    await frame.getByRole('button',{name:'ציר התקדמות',exact:true}).first().click();
    await openMap();
    await automatic([203,15],['mehoziot_app_taba','parcel_all']);
    await choose(15,'off');
    // Also keep a manual choice outside the suggested set.
    await catalogue();
    await national.locator('[data-national="125"]').click();
    await layer(125,'enabled');await closeMenu();
    const select=find('.pt-map-actions select');
    for(const id of [foundations,'*']){
      await select.selectOption(id);await layer(125,'enabled');await rendered();
      await checkMenu([203,21,15],[203,125]);
      const stage=await evidence();
      assert.deepEqual(stage.shapes[0].wkts,original.shapes[0].wkts);
      assert.match(stage.shapes[0].reference.note,/2024/);
      if(id==='*')assert.match(stage.shapes[0].reference.note,/2023/);
      log('stage',id,stage.label);
    }
    // Both stages refer to this one feature. Use the actual GovMap popup.
    const e=await map.evaluate(n=>n.contentWindow.municipalMapState.extent),box=await map.boundingBox();
    const x=box.x+box.width*(264013.23-e.xmin)/(e.xmax-e.xmin);
    const y=box.y+box.height*(e.ymax-765670.02)/(e.ymax-e.ymin);
    if(mobile)await page.touchscreen.tap(x,y);else await page.mouse.click(x,y);
    await find('#protocol-map-object[open] a[href*="map-question=kz-supply-1"][href*="place='+parcel+'"]').click();
    await find('#pt-dialog[open][data-view=map-question]').waitFor({state:'attached'});
    await openMap();await layer(203,'enabled');await checkMenu([21,15],[203,125]);
    const marker=await site(parcel);
    const citations=marker.reference.links.map(l=>new URL(l.href,home).searchParams.get('record')).filter(Boolean);
    assert.ok(citations.includes(lot)&&!citations.includes(foundations),'The shared marker must not add the later vote to the answer');
    await question('question='+encodeURIComponent('katzrin/district12-lot-504:lottery-permit'));
    await checkMenu([203,15],[203,125]);await site(parcel);
    assert.ok(!(await suggestions()).includes(125),'The wider background plan is not a cited decision marker');
  }
  async function otherPlaces(){
    // A multifeature question opens with its own defaults even when no
    // individual plot was picked in Nearby.
    await question('map-question=kz-yovel-streets');
    await automatic([362,363],['michrazim','michrazim_haluka']);await site(plot);
    await question('map-question=kz-friday-gamla');
    await automatic([17,20],['school','bus_stops']);await site('kz-poi-125295');
    await choose(17,'off');
    await question('map-question=school-bus&place=schools-213389');
    await automatic([17,20],['school','bus_stops']);await site('schools-213389');
    // Distinct institutions share this exact coordinate in the edition.
    const first='preschools-509570',second='preschools-509695';
    assert.deepEqual(geo.features[first].geometry.wkts,geo.features[second].geometry.wkts);
    await question('map-question=kindergartens&place='+first);
    await automatic([18,20],['kids_g','bus_stops']);await site(first);
    assert.ok(!(await suggestions()).includes(17));
    await choose(18,'off');
    await question('map-question=kindergartens&place='+second);
    await automatic([18,20],['kids_g','bus_stops']);await site(second);
    await question('map-question=kz-growth-sport&place=plan-220-1423243');
    await automatic([202,125],['regional_authorities','mt_il']);
    await site('plan-220-1423243');await site('kz-boundary-2018');
    await choose(125,'off');
    // Only the open-space renderer is missing. Exercise automatic activation
    // of both layers together and leave the live land-use response intact.
    await map.evaluate(n=>{
      const sdk=n.contentWindow.govmap,real=sdk.getLayerRenderer.bind(sdk);
      n.restoreRenderer=()=>{sdk.getLayerRenderer=real;};
      sdk.getLayerRenderer=(args,host)=>{
        const LayerNames=args.LayerNames.filter(name=>name!=='open_area_sens');
        return LayerNames.length?real({...args,LayerNames},host):Promise.resolve({data:{renderers:[]}});
      };
    });
    await question('map-question=kz-capital-park-use&place=kz-urban-garden');
    await checkMenu([203,14,303,216477,53,142],[14,303],'auto');
    await layer(303,'unavailable');await layer(14,'enabled');
    for(const key of ['kz-urban-garden','kz-urban-cell-4','plan-220-0722918'])await site(key);
    const result=await map.evaluate(n=>{
      const {layers,layer_attempts}=n.contentWindow.municipalMapState;
      return [layers,layer_attempts.open_area_sens];
    });
    assert.deepEqual(result,[['mehoziot_app_yk'],3]);
    log('simulated missing layer 303, preserved land use and all three park polygons');
    await map.evaluate(n=>n.restoreRenderer());
    const before=await evidence();
    await choose(303,'off');
    await catalogue();await national.locator('[data-restore-national]').click();await closeMenu();
    await automatic([14,303],['mehoziot_app_yk','open_area_sens']);
    assert.deepEqual(await evidence(),before);
  }
  async function tender(){
    await go(start);await page.locator('[data-tab=area]').click();
    const directory=page.locator('#reader-home .placeDirectory');
    await directory.locator(':scope > summary').click();
    await directory.locator('input').fill('112/2025');
    await directory.locator('[data-area-id="'+plot+'"]').click();
    const places=page.locator('.rh-nearby > details').filter({has:page.locator('a[href*="place='+plot+'"]')}).first();
    await places.waitFor();
    const layers=page.locator('#reader-home .nationalLayers');
    await layers.locator('summary').click();
    await layers.locator('[data-national="362"]').click();
    await layers.locator('[data-national="362"][data-status=enabled]').waitFor();
    await layers.locator('summary').click();
    if(!await places.evaluate(n=>n.open))await places.locator(':scope > summary').click();
    const links=places.locator('.rh-place-questions').filter({has:page.locator('a[href*="place='+plot+'"]')}).first();
    await links.locator('summary').click();
    await links.locator('a[href*="kz-yovel-streets"]').click();
    await openMap();await checkMenu([362,363,11,15,21],[362]);await site(plot);
    await layer(362,'enabled');
    await question('map-question=yovel-112-lots&place='+plot);
    await checkMenu([362,363],[362]);await site(plot);
    // A different plot on the very same question must start fresh.
    const other='yovel-rmi-112-lot-439';
    await question('map-question=yovel-112-lots&place='+other);
    await automatic([362,363],['michrazim','michrazim_haluka']);await site(other);
    await choose(363,'off');
    await catalogue();
    await national.locator('.nationalActions button').last().click();
    await layer(363,'off');await closeMenu();
    await question('map-question=kz-yovel-streets&place='+other);
    await checkMenu([362,363]);await site(other);
  }
  try{
    await reset();
    geo=await (await page.request.get(home+'context-api/resident-geography?municipality='+city+'&research=1&progress_preview=1')).json();
    await verifiedWorkflow(engine.name()+' Reader',async()=>{
      await lotHistory();await otherPlaces();
    },errors,cancellations,reset);
    // Each standalone bookmark has a fresh provider frame. Keep the single
    // catalogue-cancellation replay scoped to the page where it occurred.
    for(const id of ['intake-kz-tenders-acting-chair','intake-kz-camp-and-hubs']){
      await reset();
      await verifiedWorkflow(engine.name()+' '+id,async()=>{
        await go(decision(id));await openMap();await checkMenu([]);
        if(id==='intake-kz-tenders-acting-chair')assert.equal((await evidence()).town,true);
        assert.deepEqual(await map.evaluate(n=>n.contentWindow.municipalMapState.layers),[]);
      },errors,cancellations,reset);
    }
    await reset();
    await verifiedWorkflow(engine.name()+' tender',tender,errors,cancellations,reset);
    log('national layer checks passed');
  }finally{await browser.close();}
}

(async()=>{await check(chromium,false);await check(webkit,true);})().catch(error=>{
  console.error(error);process.exitCode=1;
});
