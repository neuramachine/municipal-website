// Run against a local Reader with MUNICIPAL_READER_PORT.
const assert=require('node:assert/strict');
const {execFileSync}=require('node:child_process');
const path=require('node:path');
const {chromium,webkit}=require(path.join(execFileSync('npm',['root','-g'],{encoding:'utf8'}).trim(),'playwright'));
const {home}=require('./reader-url.cjs');
const {checkCircle}=require('./check-resident.cjs');
const {cancelledCatalogue,verifiedWorkflow}=require('./map-retry.cjs');
const city='municipality-katzrin',start=home+'progress-timeline/?municipality='+city;

async function check(engine,mobile){
  const browser=await engine.launch(),errors=[],cancellations=[];
  let page,map,menu,pack;
  const log=(...args)=>console.log(engine.name(),...args);
  async function reset(){
    await page?.context().close();
    page=await browser.newPage({locale:'he-IL',isMobile:mobile,hasTouch:mobile,
      viewport:mobile?{width:390,height:844}:{width:1390,height:930}});
    page.setDefaultTimeout(30000);
    page.on('pageerror',e=>errors.push(e.stack?.split('\n').slice(0,3).join('\n')||e.message));
    page.on('response',r=>{if(r.url().startsWith(home)&&r.status()>=400)errors.push(r.status()+' '+r.url());});
    await page.exposeBinding('layerAbort',({frame})=>{
      if(new URL(frame.url()).origin==='https://www.govmap.gov.il')cancellations.push('Nearby');
    });
    await page.addInitScript({content:`window.addEventListener('unhandledrejection',e=>{
      if((${cancelledCatalogue.toString()})(location.origin,e.reason))window.layerAbort();
    });`});
    map=page.locator('.rh-map');
    menu=page.locator('#reader-home .nationalLayers');
  }
  async function visit(){
    await page.goto(start,{waitUntil:'domcontentloaded'});
    await page.locator('[data-tab=area]').click();
    await page.locator('.rh-caption p').filter({hasText:'בחרו נקודה'}).waitFor();
    // Observe the actual numbered GovMap drawings, including removals on a new pin.
    await map.evaluate(n=>{
      const sdk=n.contentWindow.govmap,display=sdk.displayGeometries,clear=sdk.clearGeometriesByName;
      n.markers=new Map();
      sdk.displayGeometries=function(options,...args){
        for(const [i,name] of options.names.entries()){
          if(name.startsWith('nearby-'))n.markers.set(name,options.data.tooltips[i]);
        }
        return display.call(this,options,...args);
      };
      sdk.clearGeometriesByName=function(names,...args){
        for(const name of names)n.markers.delete(name);
        return clear.call(this,names,...args);
      };
    });
  }
  async function verify(mode,ids,aliases){
    const selected=await menu.locator('[data-national][aria-pressed=true]').evaluateAll(ns=>ns.map(n=>Number(n.dataset.national)));
    assert.equal(await menu.getAttribute('data-selection'),mode);
    assert.deepEqual(selected,ids);
    assert.equal(await menu.locator('[data-suggest-layer]').count(),0);
    await page.waitForFunction(expected=>{
      const state=document.querySelector('.rh-map').contentWindow.municipalMapState;
      return state.status==='rendered'&&JSON.stringify([...state.layers].sort())===JSON.stringify(expected);
    },[...aliases].sort());
    log(mode,ids.join(','),aliases.join(','));
  }
  async function drop(id,center=false){
    const [x,y]=pack.area_pins[id]||pack.features[id].geometry.bounds;
    // Only position the camera with the SDK. Drive the actual mouse or touch
    // handler and compare the pin to the published coordinates.
    await map.scrollIntoViewIfNeeded();
    if(center){
      await map.evaluate((n,p)=>n.contentWindow.govmap.zoomToXY({...p,level:8,marker:false},'map'),{x,y});
      await page.waitForFunction(({x,y})=>{
        const e=document.querySelector('.rh-map').contentWindow.municipalMapState.extent;
        return Math.hypot((e.xmin+e.xmax)/2-x,(e.ymin+e.ymax)/2-y)<5;
      },{x,y});
    }
    const target=await map.evaluate((n,{x,y})=>{
      const b=n.getBoundingClientRect(),e=n.contentWindow.municipalMapState.extent;
      return {left:b.left+n.clientLeft+(x-e.xmin)*n.clientWidth/(e.xmax-e.xmin),
        top:b.top+n.clientTop+(e.ymax-y)*n.clientHeight/(e.ymax-e.ymin)};
    },{x,y});
    log('drop',id,x,y);
    if(mobile)await page.touchscreen.tap(target.left,target.top);
    else await page.mouse.click(target.left,target.top);
    await page.waitForFunction(({x,y})=>{
      const state=document.querySelector('.rh-map').contentWindow.municipalMapState;
      const pin=state.focus?.orientation_ring;
      return pin&&Math.hypot(pin.x-x,pin.y-y)<10&&state.status==='rendered'&&
        document.querySelector('.rh-picked .rh-nearby:not([aria-busy])');
    },{x,y});
    await checkCircle(page,map,pack);
    // Finish the automatic scroll to the pin before clicking the menu above it.
    await page.waitForFunction(()=>Math.abs(document.querySelector('.rh-map-region').getBoundingClientRect().top)<2);
  }
  const toggle=()=>menu.locator('summary').click();
  async function view(mode){
    const button=page.locator('#reader-home [data-density="'+mode+'"]');
    await button.click();
    await page.waitForFunction(mode=>{
      const state=document.querySelector('.rh-map').contentWindow.municipalMapState;
      return state.status==='rendered'&&state.displayMode===mode;
    },mode);
    assert.equal(await button.getAttribute('aria-pressed'),'true');
  }
  async function decisionSites(expected){
    await verify('none',[],[]);
    const drawn=await map.evaluate(n=>{
      const s=n.contentWindow.municipalMapState;
      return {points:s.contextPoints,sites:[...n.markers.values()],layers:s.layer_statuses};
    });
    assert.deepEqual(drawn.points,[]);
    assert.deepEqual(drawn.layers,[]);
    const ids=await page.locator('.rh-circle-list .rh-map-number').evaluateAll(ns=>
      ns.map(n=>new URL(n.nextElementSibling.href).searchParams.get('record')));
    assert.equal(drawn.sites.length,ids.length);
    assert.ok(ids.length<=3);
    if(expected!=null)assert.equal(ids.length,expected);
    const objects=ids.map((id,i)=>{
      const place=pack.decision_places.records[id].find(p=>p.name===drawn.sites[i]&&
        p.object&&!p.context_for&&!p.orientation_only&&!p.fallback);
      assert.ok(place,'Number must identify a place directly linked to '+id);
      return place.object;
    });
    assert.equal(new Set(objects).size,ids.length);
    log('numbered decision sites',drawn.sites);
  }
  async function workflow(){
    await visit();await verify('none',[],[]);
    await drop('schools-213389',true);
    await decisionSites(3);
    await drop('stop-20323');
    await decisionSites(3);
    await page.locator('.rh-map-tools select').selectOption('250');
    await page.locator('.rh-picked .rh-nearby:not([aria-busy])').waitFor();
    await checkCircle(page,map,pack);await decisionSites();
    await page.locator('.rh-reset').click();
    await verify('none',[],[]);
    await drop('yovel-rmi-112-lot-378',true);
    await decisionSites(1);
    await toggle();await view('all');
    await menu.locator('[data-national="362"]').click();
    await verify('manual',[362],['michrazim']);
    await view('focus');await verify('manual',[362],[]);
    await view('context');await verify('manual',[362],['michrazim']);
    await toggle();
    await page.locator('.rh-reset').click();
    await drop('schools-213389',true);
    await verify('manual',[362],['michrazim']);
    await toggle();await menu.locator('[data-save-national]').click();
    const key='reader.layers.v1.'+city+'.nearby';
    assert.equal(await page.evaluate(k=>localStorage.getItem(k),key),'["362"]');
    await visit();await verify('none',[],[]);
    await drop('kz-district12-lot-504',true);
    await decisionSites();
    await toggle();await menu.locator('[data-apply-national]').click();
    await verify('saved',[362],['michrazim']);
    await menu.locator('[data-restore-national]').click();
    await verify('none',[],[]);
    assert.equal(await page.evaluate(k=>localStorage.getItem(k),key),null);
    await toggle();
    const directory=page.locator('#reader-home .placeDirectory');
    await directory.locator('summary').click();
    await directory.locator('input').fill('112/2025');
    await directory.locator('[data-area-id="yovel-rmi-112-lot-378"]').click();
    await page.locator('.rh-selected-area').waitFor();
    await verify('none',[],[]);
  }
  try{
    await reset();
    pack=await (await page.request.get(home+'context-api/resident-geography?municipality='+city+'&research=1&progress_preview=1')).json();
    await verifiedWorkflow(engine.name()+' Nearby pins',workflow,errors,cancellations,reset);
    log('Nearby direct pin checks passed');
  }catch(error){
    log('last state',await map.evaluate(n=>{
      const {status,focus,layer_statuses,layer_attempts}=n.contentWindow.municipalMapState;
      return {status,center:focus?.center,layer_statuses,layer_attempts};
    },null,{timeout:1000}).catch(()=>null),errors);
    throw error;
  }finally{await browser.close();}
}

(async()=>{await check(chromium,false);await check(webkit,true);})().catch(error=>{
  console.error(error);process.exitCode=1;
});
