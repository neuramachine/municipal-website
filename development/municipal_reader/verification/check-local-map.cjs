// Run against an isolated Reader gateway. Uses the real reviewed geography
// and map UI. Only provider and missing-resource faults are injected.
const assert=require('node:assert/strict');
const fs=require('node:fs'),path=require('node:path');
const {execFileSync}=require('node:child_process');
const {chromium,webkit}=require(path.join(execFileSync('npm',['root','-g'],{encoding:'utf8'}).trim(),'playwright'));
const {home}=require('./reader-url.cjs');
const {checkCircle}=require('./check-resident.cjs');
const {monitorMap,verifiedWorkflow}=require('./map-retry.cjs');
const base=home+'progress-timeline/?municipality=municipality-katzrin';
const local=base+'&mode=local',out=process.env.MAP_EVIDENCE;
assert.ok(process.env.MUNICIPAL_READER_PORT&&new URL(home).port!=='31982','Use a separate preview');
async function check(engine,mobile){
  const browser=await engine.launch(),errors=[],cancellations=[];
  try{
    await verifiedWorkflow(engine.name()+' provider switches',()=>run(browser,engine,mobile,errors,cancellations),
      errors,cancellations,async()=>{});
  }finally{await browser.close();}
}
async function run(browser,engine,mobile,errors,cancellations){
  const log=(...args)=>console.log(engine.name(),...args);
  const page=await browser.newPage({locale:'he-IL',isMobile:mobile,hasTouch:mobile,
    viewport:mobile?{width:390,height:844}:{width:1390,height:930}});
  const attempt=cancellations.length?'replay':'initial';
  const snap=async name=>{if(out)await page.screenshot({path:path.join(out,engine.name()+'-'+name+(attempt==='replay'?'-replay':'')+'.png')});};
  const lookup=await monitorMap(page,errors,cancellations,out?(...args)=>log(attempt,...args):null);
  page.setDefaultTimeout(10000);
  page.on('response',r=>{if(r.url().startsWith(home)&&r.status()>=400)
    errors.push(r.status()+' '+new URL(r.url()).pathname);});
  const pack=await (await page.request.get(home+'context-api/resident-geography?municipality=municipality-katzrin&research=1&progress_preview=1')).json();
  const map=page.locator('.rh-map'),query=page.locator('#rh-query'),choices=page.locator('.rh-addresses');
  const ready=async provider=>{
    await page.waitForFunction(p=>{
      const n=document.querySelector('.rh-map'),s=n?.contentWindow?.municipalMapState;
      return s?.status==='rendered'&&s.provider===p&&n.style.visibility!=='hidden'&&!document.querySelector('.rh-nearby[aria-busy]');
    },provider);
  };
  const go=async url=>{
    await page.goto(url,{waitUntil:'domcontentloaded'});
    if(url===base)await page.locator('[data-tab=area]').click();
  };
  const search=async text=>{
    await query.fill(text);await query.press('Enter');
    await choices.locator('p').filter({hasNotText:/מחפשים|ממקמים/}).waitFor();
    return choices.innerText();
  };
  const choose=async provider=>{
    await choices.locator('button').first().click();
    await page.locator('.rh-picked .rh-nearby:not([aria-busy])').waitFor();
    await ready(provider);
  };
  const state=async()=>map.evaluate(n=>{
    const {focus,level,extent:e}=n.contentWindow.municipalMapState;
    return {pin:focus.orientation_ring,shapes:focus.shapes,level,x:(e.xmin+e.xmax)/2,y:(e.ymin+e.ymax)/2};
  });
  const current=async()=>{
    const circle=await checkCircle(page,map,pack),groups=[];
    for(const info of await page.locator('.rh-circle-list>article .rh-place-info').all()){
      await info.click();
      groups.push(await page.locator('.rh-group-site').evaluateAll(ns=>ns.map(n=>[n.dataset.object,...[...n.querySelectorAll('a')].map(a=>a.href)])));
      await page.locator('.rh-close-place').click();
    }
    return {shapes:circle.shapes,pin:[circle.x,circle.y,circle.r],groups,
      links:await page.locator('.rh-nearby a').evaluateAll(ns=>ns.map(n=>n.href).sort())};
  };
  let blocked=0,mode='block',start;
  const gov=/^https:\/\/([\w-]+\.)*govmap\.gov\.il\//;
  const fault=route=>{
    const url=route.request().url();
    if(mode==='hang'&&url.endsWith('govmap.api.js')){start=Date.now();return;}
    if(mode==='block'||mode==='hang'||url.includes('/autocomplete')){blocked++;return route.abort();}
    return route.continue();
  };
  const suite=process.argv[2];
  if(suite){
    try{
      const tests=require('./map-qualification.cjs');
      assert.ok(Object.hasOwn(tests,suite));
      return await tests[suite]({page,map,mobile,pack,local,base,home,go,ready,snap,log,search,choose,current,state,gov,cancellations,errors,lookup});
    }finally{await page.close();}
  }
  await page.route(gov,fault);
  try{
    await go(local);await ready('local');
    const coverage=await map.evaluate(n=>n.contentWindow.municipalMapState.layer_statuses);
    assert.equal(coverage.length,41);
    if(out)fs.writeFileSync(path.join(out,'coverage.json'),JSON.stringify(coverage,null,2));
    assert.equal(await page.locator('.nationalLayers [aria-pressed=true][data-national]').count(),0);
    assert.ok(await page.locator('[data-national="362"]').first().isDisabled());
    assert.match(await search('רובע 11'),/רובע 11 · אזור/);
    assert.match(await search('דבורנית 5'),/גוונים · מיקום המוסד/);
    await search('האלה 1');
    assert.equal(await choices.locator('button').filter({hasText:'מיקום המוסד'}).count(),4);
    assert.match(await search('דליות 6'),/דליות · רחוב בלבד/);
    assert.match(await search('יהודייה 4'),/יהודיה · רחוב בלבד/);
    assert.match(await search('דליות 9999'),/מספר הבית לא אומת/);
    assert.match(await search('דליות 6 תל אביב'),/לא נמצא/);
    await search('טיילת');
    assert.ok(await choices.locator('button').count()>1);
    assert.match(await search('בית הספר גמלא'),/מקום/);
    await search('דליות 6');await snap('search');await choose('local');
    await checkCircle(page,map,pack);await map.scrollIntoViewIfNeeded();
    await page.waitForTimeout(550);await snap('nearby');
    const menu=page.locator('#reader-home .nationalLayers');
    await menu.locator('summary').click();
    await menu.locator('[data-national="22"]').click();
    await menu.locator('[data-national="22"][data-status=partial]').waitFor({state:'attached'});
    await menu.locator('[data-save-national]').click();
    await menu.locator('summary').click();
    const prior=await current(),camera=await state(),history=await page.evaluate(()=>history.length);
    assert.equal(blocked,0);
    await page.locator('.rh-provider').click();
    await ready('local');
    assert.ok(blocked>0);
    assert.deepEqual(await current(),prior);
    assert.equal(await page.evaluate(()=>history.length),history);
    assert.equal((await state()).level,camera.level);
    assert.equal(await menu.locator('[data-national="22"]').getAttribute('aria-pressed'),'true');
    log('local search, groups, failure recovery, preference and history OK');
    const configs=[];
    page.on('request',r=>{
      if(mode==='hang'&&r.url()===home+'context-api/map-config')configs.push(r);
    });
    mode='hang';
    await go(base);await ready('local');
    log('hung startup to local render',Date.now()-start,'ms');
    assert.ok(Date.now()-start<4000);
    assert.equal(configs.length,1,'The abandoned SDK must not retry configuration');
    const config=await configs[0].response();
    assert.ok(config?.ok() && await config.finished()===null,'Startup configuration did not finish');
    // Do not intercept the SDK's own catalogue or imagery during recovery.
    await page.unroute(gov,fault);
    await page.route('**/api/search-service/autocomplete',fault);
    mode='online';
    await page.locator('.rh-provider').click();await ready('govmap');
    assert.match(await search('יהודייה 4'),/רחוב בלבד/);await choose('govmap');
    const live=await current(),view=await state();
    await page.locator('.rh-provider').click();await ready('local');
    assert.deepEqual(await current(),live);
    const here=await state();
    assert.equal(here.level,view.level);
    assert.ok(Math.hypot(view.x-here.x,view.y-here.y)<2);
    await page.locator('.rh-provider').click();await ready('govmap');
    assert.deepEqual(await current(),live);
    log('address-only failure, GovMap recovery and parity OK');
    await map.evaluate(n=>{n.contentWindow.govmap.zoomToXY=()=>{};});
    await page.locator('.rh-map-tools select').selectOption('250');
    await ready('local');
    assert.equal((await state()).pin.radius_m,250);
    await checkCircle(page,map,pack);
    mode='block';
    await page.route(gov,fault);
    const drop=async (x,y)=>{
      await map.scrollIntoViewIfNeeded();
      await map.evaluate((n,p)=>n.contentWindow.localRenderer.zoomToXY(p),{x,y,level:9});
      const b=await map.boundingBox();
      await page.mouse.click(b.x+b.width/2,b.y+b.height/2);
      await page.waitForFunction(({x,y})=>{
        const pin=document.querySelector('.rh-map').contentWindow.municipalMapState.focus.orientation_ring;
        return pin&&Math.hypot(pin.x-x,pin.y-y)<5&&!document.querySelector('.rh-nearby[aria-busy]');
      },{x,y});
    };
    await drop(265000,764700);
    assert.match(await page.locator('.rh-map-coverage').innerText(),/בתוך גבול הרשות/);
    await drop(264000,765000);
    assert.match(await page.locator('.rh-map-coverage').innerText(),/מחוץ לתחום/);
    log('municipal boundary and outside coverage OK');
    const lot='intake-kz-planning-5744-3-2023';
    const route=base+'&view=records&record='+lot+'&scope=record:'+lot+'&event=record-'+lot;
    const board=page.frameLocator('main > iframe');
    const evidence=board.locator('#layout-govmap');
    await go(route);
    await board.locator(mobile?'.r-mobile-map':'.r-open-map').first().click();
    await board.locator('#narrative-map[data-map-render=rendered][data-map-provider=local]').waitFor();
    const focus=await evidence.evaluate(n=>n.contentWindow.municipalMapState.focus);
    const place=pack.decision_places.records[lot].find(p=>!p.fallback&&!p.orientation_only&&!p.context_for);
    assert.deepEqual(focus.shapes[0].wkts,pack.decision_places.objects[place.object].geometry.wkts);
    assert.ok(focus.shapes[0].reference.links.some(l=>l.href===place.map_url));
    assert.ok(await board.locator('.protocolAerial').isDisabled());
    await snap('decision');
    await board.locator('.protocolLayerMenu > summary').click();
    await board.locator('.protocolProvider').waitFor();
    await board.locator('.protocolLayerMenu > summary').click();
    log('blocked GovMap, reviewed decision polygon and source OK');
    const initial=blocked;
    await page.route('**/context-api/resident-geography?*',async r=>{
      if(!r.request().frame().url().includes('govmap-focus'))return r.continue();
      const partial=structuredClone(pack);
      for(const [id,item] of Object.entries(partial.local_map.objects)){
        if(item.layer==='plans')delete partial.local_map.objects[id];
      }
      await r.fulfill({json:partial});
    });
    await go(route+'&mode=local');
    await board.locator(mobile?'.r-mobile-map':'.r-open-map').first().click();
    await board.locator('#narrative-map[data-map-render=rendered][data-map-provider=local]').waitFor();
    await board.locator('[data-density=all]').first().click();
    await board.locator('[data-national="15"][data-status=partial]').first().waitFor({state:'attached'});
    assert.equal(await board.locator('[data-national="203"]').first().getAttribute('data-status'),'unavailable');
    assert.deepEqual(await evidence.evaluate(n=>n.contentWindow.municipalMapState.focus.shapes[0].wkts),focus.shapes[0].wkts);
    assert.equal(blocked,initial);
    await snap('partial');
    log('one missing local layer, parcel layer and decision intact');
    await page.unroute('**/context-api/resident-geography?*');
    await page.route('**/local-osm.json',r=>r.abort());
    await go(local);await ready('local');
    assert.match(await search('דליות 6'),/אינם זמינים/);
    await map.scrollIntoViewIfNeeded();
    const box=await map.boundingBox();await page.mouse.click(box.x+box.width/2,box.y+box.height/2);
    await page.locator('.rh-picked .rh-nearby:not([aria-busy])').waitFor();
    await checkCircle(page,map,pack);
    await page.route('**/context-api/resident-geography?*',r=>r.abort());
    await go(local);await page.getByText('המפה לא נטענה.',{exact:false}).first().waitFor();
    log('navigation interruption, missing local roads and missing edition OK');
  }finally{await page.close();}
}
(async()=>{
  for(const engine of [chromium,webkit]){
    try{await check(engine,engine===webkit);}
    catch(error){console.error(engine.name(),error);process.exitCode=1;}
  }
})().catch(e=>{console.error(e);process.exitCode=1;});
