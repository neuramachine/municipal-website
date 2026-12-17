// Run against a local Reader with MUNICIPAL_READER_PORT. No AI or account is needed.
const assert=require('node:assert/strict');
const {execFileSync}=require('node:child_process');
const path=require('node:path');
const {chromium,webkit}=require(path.join(execFileSync('npm',['root','-g'],{encoding:'utf8'}).trim(),'playwright'));
const {home}=require('./reader-url.cjs');
const {monitorMap,verifiedWorkflow}=require('./map-retry.cjs');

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
    await monitorMap(page,errors,cancellations);
    page.on('response',r=>{if(r.url().startsWith(home)&&r.status()>=400)
      errors.push(r.status()+' '+new URL(r.url()).pathname);});
    frame=page.frameLocator('main > iframe');
    find=s=>frame.locator(s).first();
    map=find('#layout-govmap');menu=find('.protocolLayerMenu');national=menu.locator('.nationalLayers');
  }
  const log=(...args)=>console.log(engine.name(),...args);
  const go=url=>page.goto(url,{waitUntil:'domcontentloaded'});
  const rendered=()=>find('#narrative-map[data-map-render=rendered]').waitFor({state:'attached'});
  async function openMap(full=true){
    await find('#rag-dashboard[data-reader-ready=true]').waitFor({state:'attached'});
    if(!await find('body.map-expanded').count())await find(mobile?'.r-mobile-map':'.r-open-map').click();
    await rendered();
    // These checks exercise every selected provider alias, including
    // simulated failures. The density checks cover the default local view.
    const all=find('[data-density="all"]');
    if(full&&await all.getAttribute('aria-pressed')!=='true'){
      await all.click();
      await rendered();
    }
  }
  async function question(hash,full=true){
    // Same mounted Reader, so an unrelated topic has to clear state itself.
    const params=new URLSearchParams(hash),[[kind,id]]=params,place=params.get('place');
    const key=kind+'~'+id;
    const previous=await find('#pt-dialog').getAttribute('data-question-key');
    await page.evaluate(h=>{location.hash=h;},hash);
    const dialog=find('#pt-dialog[open][data-answer-map][data-question-key="'+key+'"]');
    await dialog.waitFor({state:'attached'});
    if(place)await dialog.locator('p.rq-place-focus').filter({hasText:geo.features[place].name_he}).waitFor({state:'attached'});
    // Reader collapses the previous map on the next layout update when
    // the question changes. A different place in the same question stays open.
    if(previous!==key)await find('body:not(.map-expanded)').waitFor({state:'attached'});
    await openMap(full);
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
    const reasons=await national.locator('[data-suggest-layer][aria-pressed=true] [data-layer-reason]')
      .evaluateAll(ns=>ns.map(n=>[Number(n.dataset.layerReason),n.textContent]));
    assert.deepEqual(reasons.map(([id])=>id).sort(),[...ids].sort());
    assert.equal(new Set(reasons.map(([,text])=>text)).size,ids.length);
    assert.ok(reasons.every(([,text])=>text.length>10&&text.length<100));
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
  async function density(){
    const record='intake-kz-veteran-infrastructure-2025';
    const state=()=>map.evaluate(n=>{
      const s=n.contentWindow.municipalMapState;
      return {mode:s.displayMode,level:s.level,points:s.contextPoints,layers:s.layers,
        status:s.layer_statuses,shapes:s.focus.shapes,extent:s.extent};
    });
    async function switchView(mode){
      await find('[data-density="'+mode+'"]').click();
      await rendered();
      const current=await state();
      assert.equal(current.mode,mode);
      return current;
    }
    await go(decision(record));await openMap(false);
    await checkMenu([330,20],[330,20],'auto');
    const overview=await state();
    assert.equal(overview.mode,'context');
    assert.equal(await find('.protocolLayerCount').innerText(),'2');
    assert.deepEqual(overview.layers,[]);
    assert.deepEqual(overview.points,[]);
    assert.deepEqual(overview.status.map(s=>s.status),['zoom','zoom']);
    for(const p of geo.decision_places.records[record]){
      const g=geo.decision_places.objects[p.object].geometry;
      assert.ok(overview.shapes.some(s=>JSON.stringify(s.wkts)===JSON.stringify(g.wkts)),p.name);
    }
    const full=await switchView('all');
    assert.deepEqual(full.layers.sort(),['bus_stops','public_institutions_survey']);
    const plain=await switchView('focus');
    assert.deepEqual(plain.layers,[]);
    assert.deepEqual(plain.shapes,overview.shapes);
    assert.deepEqual(plain.extent,overview.extent);
    await checkMenu([330,20],[330,20],'auto');
    await switchView('context');
    const places=geo.decision_places;
    const anchor=places.records[record].map(p=>places.objects[p.object]).find(o=>o.symbol==='public');
    const [x,y]=anchor.geometry.bounds;
    async function zoom(level){
      await map.evaluate((n,view)=>{n.contentWindow.govmap.zoomToXY(view,'map');},{x,y,level,marker:false});
      await page.waitForFunction(level=>{
        const s=document.querySelector('main > iframe').contentDocument.getElementById('layout-govmap').contentWindow.municipalMapState;
        return s.status==='rendered'&&s.level===level&&s.displayLevel===level&&s.contextPoints?.length>0;
      },level);
      const view=await state();
      assert.deepEqual(view.layers,[]);
      assert.deepEqual(view.shapes,overview.shapes);
      const local=[...Object.values(geo.local_map.objects),...Object.values(geo.local_map.directory_points)];
      for(const point of view.points){
        const obj=local.find(o=>o.geometry.wkts.includes(point.wkts[0]));
        assert.ok(obj&&['facilities','transport'].includes(obj.layer));
        const [a,b]=obj.geometry.bounds;
        assert.ok(Math.hypot(x-a,y-b)<=350);
      }
      log('density zoom',level,view.points.length,'background symbols');
      return view;
    }
    const groups=await zoom(9);
    assert.ok(groups.points.length<=5&&groups.points.some(p=>p.count>1));
    const group=frame.frameLocator('#layout-govmap').locator('#map-point-targets button[aria-label*="מקומות בסביבה"]').first();
    await group.click();
    const popup=find('#protocol-map-object[open]');
    await popup.waitFor();
    assert.ok(await popup.locator('article h3').count()>=2);
    await popup.locator('.protocolMapInfoHeader button').click();
    const street=await zoom(10);
    assert.ok(street.points.length>groups.points.length&&street.points.length<=10);
    const focused=await switchView('focus');
    assert.deepEqual(focused.points,[]);
    assert.deepEqual(focused.extent,street.extent);
    assert.deepEqual((await switchView('context')).points,street.points);
    await question('map-question=school-bus&place=schools-213389',false);
    await checkMenu([17,20],[17,20],'auto');
    await site('schools-213389');
    const school=await state();
    assert.deepEqual(school.layers,[]);
    const only=await switchView('focus');
    assert.deepEqual(only.shapes,school.shapes.filter(s=>!s.background));
    assert.deepEqual((await switchView('context')).shapes,school.shapes);
    await question('map-question=kz-capital-park-use&place=kz-urban-garden',false);
    await checkMenu([14,303],[14,303],'auto');
    for(const key of ['kz-urban-garden','kz-urban-cell-4','plan-220-0722918'])await site(key);
    log('budget decision, comparison, grouped details, school and park passed');
  }
  async function lotHistory(){
    // Zoomed-in lot outlines stay available in the default contextual view.
    await go(decision(lot));await openMap(false);
    await automatic([203,15],['mehoziot_app_taba','parcel_all']);
    await checkMenu([203,21,15,11,14],[203,15],'auto');
    const original=await evidence();
    const mention=geo.decision_places.records[lot].find(p=>!p.fallback&&!p.orientation_only&&!p.context_for);
    assert.deepEqual(original.shapes[0].wkts,geo.decision_places.objects[mention.object].geometry.wkts);
    assert.match(original.label,/2023/);
    assert.ok(original.shapes[0].reference.links.some(l=>l.href===mention.map_url));
    await find(mobile?'.rm-open-decision':'.rm-return').click();
    await frame.getByRole('button',{name:'ציר התקדמות',exact:true}).first().click();
    await openMap(false);
    assert.equal(await find('[data-density=context]').getAttribute('aria-pressed'),'true');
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
  async function moreContexts(){
    await go(decision('intake-kz-basalt-hub-agreement'));await openMap();
    await automatic([14,11],['mehoziot_app_yk','retzefmigrashim']);
    for(const [id,feature,ids,aliases] of [
      ['clinic-library','facility-113407',[330,20],['public_institutions_survey','bus_stops']],
      ['kz-workplace','kz-poi-125287',[330,20],['public_institutions_survey','bus_stops']],
      ['eitan-shop-center','eitan-center',[14,20],['mehoziot_app_yk','bus_stops']],
      ['ev-public-places','kz-ev-place0',[210506,239488],['roadauthority','area_authority']],
      ['ev-public-places','kz-ev-address',[22,20],['neighborhoods_area','bus_stops']],
      ['cardboard-eitan-point','eitan-room',[125,22],['regional_authorities','neighborhoods_area']],
      ['school-density','zone-24427',[22,13],['neighborhoods_area','stat_area_2022']]
    ]){
      await question('map-question='+id+'&place='+feature);
      await automatic(ids,aliases);await site(feature);
    }
  }
  async function preferences(){
    const key='reader.layers.v1.'+city+'.parcel';
    const value=()=>page.evaluate(k=>localStorage.getItem(k),key);
    const save=()=>national.locator('[data-save-national]').click();
    await go(decision(lot));await openMap();
    await automatic([203,15],['mehoziot_app_taba','parcel_all']);
    const before=await evidence();
    await catalogue();
    const why=national.locator('[data-layer-reason="15"]');
    await why.waitFor();assert.match(await why.innerText(),/חלקות/);
    await closeMenu();await choose(15,'off');
    assert.equal(await value(),null,'An unsaved change should only affect this visit');
    await catalogue();await save();
    await checkMenu([203,15],[203],'saved');
    assert.deepEqual(JSON.parse(await value()),['203']);
    assert.deepEqual(await evidence(),before);
    await page.reload({waitUntil:'domcontentloaded'});await openMap();
    await checkMenu([203,15],[203],'saved');await layer(203,'enabled');
    assert.deepEqual((await evidence()).shapes.map(s=>s.wkts),before.shapes.map(s=>s.wkts));
    await question('map-question=kz-friday-gamla');
    await automatic([17,20],['school','bus_stops']);
    await question('map-question=kz-supply-1&place='+parcel);
    await checkMenu([203,15],[203],'saved');
    // Empty is an explicit preference, distinct from removing the preference.
    await catalogue();await national.locator('.nationalActions button').last().click();
    await layer(203,'off');await save();
    assert.deepEqual(JSON.parse(await value()),[]);
    await question('map-question=kz-friday-gamla');
    await question('map-question=kz-supply-1&place='+parcel);
    await checkMenu([203,15],[],'saved');
    await catalogue();await national.locator('[data-restore-national]').click();await closeMenu();
    assert.equal(await value(),null);
    await automatic([203,15],['mehoziot_app_taba','parcel_all']);
    // Reject stale IDs. A blocked write must not be reported as a success.
    await page.evaluate(k=>localStorage.setItem(k,'["203","unknown"]'),key);
    await question('map-question=kz-friday-gamla');
    await question('map-question=kz-supply-1&place='+parcel);
    await automatic([203,15],['mehoziot_app_taba','parcel_all']);
    await choose(15,'off');await catalogue();
    await national.evaluate((n,key)=>{
      const store=n.ownerDocument.defaultView.Storage.prototype,write=store.setItem;
      store.setItem=function(k,v){if(k===key)throw new Error('Storage blocked');return write.call(this,k,v);};
    },key);
    await save();
    assert.match(await national.locator('.nationalPreferences [role=status]').innerText(),/נכשלה/);
    await checkMenu([203,15],[203],'manual');
    assert.deepEqual(JSON.parse(await value()),['203','unknown']);
    log('preference reload, context isolation, empty selection, removal, invalid ID and blocked write passed');
  }
  async function nearbyPreference(){
    const layers=page.locator('#reader-home .nationalLayers');
    async function visit(){
      await go(start);await page.locator('[data-tab=area]').click();
      await layers.locator('summary').click();
    }
    await visit();
    await layers.locator('[data-national="22"]').click();
    await layers.locator('[data-national="22"][data-status=enabled]').waitFor();
    await layers.locator('[data-save-national]').click();
    await visit();
    await layers.locator('[data-national="22"][data-status=off]').waitFor();
    assert.equal(await layers.getAttribute('data-selection'),'none');
    await layers.locator('[data-apply-national]').click();
    await layers.locator('[data-national="22"][data-status=enabled]').waitFor();
    assert.equal(await layers.getAttribute('data-selection'),'saved');
    await layers.locator('[data-restore-national]').click();
    await layers.locator('[data-national="22"][data-status=off]').waitFor();
    assert.equal(await layers.getAttribute('data-selection'),'none');
    log('Nearby selection saved, reopened and removed');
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
    await verifiedWorkflow(engine.name()+' density',density,errors,cancellations,reset);
    if(process.argv.includes('--density'))return;
    await reset();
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
    for(const run of [tender,moreContexts,preferences,nearbyPreference]){
      await reset();
      await verifiedWorkflow(engine.name()+' '+run.name,run,errors,cancellations,reset);
    }
    log('national layer checks passed');
  }finally{await browser.close();}
}

(async()=>{await check(chromium,false);await check(webkit,true);})().catch(error=>{
  console.error(error);process.exitCode=1;
});
