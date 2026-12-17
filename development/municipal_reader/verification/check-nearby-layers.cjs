// Run against a local Reader with MUNICIPAL_READER_PORT.
const assert=require('node:assert/strict');
const {execFileSync}=require('node:child_process');
const path=require('node:path');
const {chromium,webkit}=require(path.join(execFileSync('npm',['root','-g'],{encoding:'utf8'}).trim(),'playwright'));
const {home}=require('./reader-url.cjs');
const {checkCircle}=require('./check-resident.cjs');
const {cancelledCatalogue,observeCatalogue,verifiedWorkflow}=require('./map-retry.cjs');
const local=process.argv.includes('--local'),provider=local?'local':'govmap';
const city='municipality-katzrin',start=home+'progress-timeline/?municipality='+city+(local?'&mode=local':'');

async function check(engine,mobile){
  const browser=await engine.launch(),errors=[],cancellations=[];
  let page,map,menu,pack,circle;
  const log=(...args)=>console.log(engine.name(),...args);
  async function reset(){
    await page?.context().close();
    page=await browser.newPage({locale:'he-IL',isMobile:mobile,hasTouch:mobile,
      viewport:mobile?{width:390,height:844}:{width:1390,height:930}});
    page.setDefaultTimeout(30000);
    if(local)await page.route(/^https:\/\/([\w-]+\.)*govmap\.gov\.il\//,route=>{
      errors.push('Unexpected GovMap request');return route.abort();
    });
    observeCatalogue(page,errors,log);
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
    if(!local)await page.locator('[data-tab=area]').click();
    await page.locator('.rh-caption p').filter({hasText:'בחרו נקודה'}).waitFor();
    assert.equal(await map.evaluate(n=>n.contentWindow.municipalMapState.provider),provider,
      'Nearby must use the requested renderer');
    // Observe the actual numbered provider drawings, including removals on a new pin.
    await map.evaluate(n=>{
      const sdk=n.contentWindow.localRenderer||n.contentWindow.govmap,display=sdk.displayGeometries,clear=sdk.clearGeometriesByName;
      n.markers=new Map();
      sdk.displayGeometries=function(options,...args){
        for(const [i,name] of options.names.entries()){
          if(name.startsWith('nearby-')){
            const [x,y]=options.wkts[i].match(/[\d.]+/g).map(Number);
            n.markers.set(name,{x,y,title:options.data.tooltips[i],number:Number(name.split('-').at(-1))});
          }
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
    assert.equal(await map.getAttribute('data-provider'),provider);
    log(mode,ids.join(','),aliases.join(','));
  }
  async function resetPin(){
    await page.locator('.rh-reset').click();
    // Reset moves the provider camera asynchronously. Wait for its actual
    // acknowledgement before issuing the next, competing zoomToXY.
    await page.locator('.rh-caption p').filter({hasText:'בחרו נקודה'}).waitFor();
  }
  async function drop(id,center=false){
    const [x,y]=Array.isArray(id)?id:pack.area_pins[id]||pack.features[id].geometry.bounds;
    // Only position the camera with the SDK. Drive the actual mouse or touch
    // handler and compare the pin to the published coordinates.
    await map.scrollIntoViewIfNeeded();
    if(center){
      await map.evaluate((n,p)=>(n.contentWindow.localRenderer||n.contentWindow.govmap).zoomToXY({...p,level:8,marker:false},'map'),{x,y});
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
    circle=await checkCircle(page,map,pack);
    // Finish the automatic scroll to the pin before clicking the menu above it.
    await page.waitForFunction(mobile=>{
      const root=document.querySelector('#reader-home'),view=root.getBoundingClientRect();
      const region=root.querySelector('.rh-map-region').getBoundingClientRect();
      if(Math.abs(region.top-view.top)<2)return true;
      const map=root.querySelector('.rh-map').getBoundingClientRect();
      const first=root.querySelector('.rh-circle-list>article')?.getBoundingClientRect();
      return mobile&&Math.abs(root.scrollHeight-root.clientHeight-root.scrollTop)<2&&
        map.top>=view.top&&map.bottom<=view.bottom&&first?.top>=map.bottom&&first.bottom<=view.bottom;
    },mobile);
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
  async function decisionSites(expected,subset){
    await verify('none',[],[]);
    const drawn=await map.evaluate(n=>{
      const s=n.contentWindow.municipalMapState;
      return {points:s.contextPoints,sites:[...n.markers.values()],layers:s.layer_statuses};
    });
    assert.deepEqual(drawn.points,[]);
    if(local){
      assert.equal(drawn.layers.length,41);
      assert.ok(drawn.layers.every(r=>r.local&&['off','unavailable'].includes(r.status)));
    }else assert.deepEqual(drawn.layers,[]);
    const rows=page.locator('.rh-circle-list>article'),card=page.locator('.rh-place-card');
    assert.equal(drawn.sites.length,await rows.count());
    assert.ok(drawn.sites.length<=(page.viewportSize().width<=740?3:5));
    if(expected!=null)assert.equal(drawn.sites.length,expected);
    const groups=[];
    for(const [i,marker] of drawn.sites.entries()){
      const row=rows.nth(i);
      assert.equal(marker.number,Number(await row.locator('.rh-map-number').textContent()));
      await row.locator('.rh-place-info').click();
      assert.equal(await card.locator('h3').innerText(),marker.title);
      assert.equal(await card.locator('.rh-link').first().getAttribute('href'),await row.locator('a').getAttribute('href'));
      const sites=await card.locator('.rh-group-site').evaluateAll(ns=>ns.map(n=>({
        key:n.dataset.object,ids:[...n.querySelectorAll('.rh-link')].map(a=>new URL(a.href).searchParams.get('record'))
      })));
      for(const site of sites){
        assert.deepEqual(site.ids.sort(),[...circle.links.get(site.key)].sort());
      }
      const anchor=pack.decision_places.objects[sites[0].key].geometry;
      const [x,y,east,north]=anchor.bounds;
      assert.ok(marker.x>=x&&marker.x<=east&&marker.y>=y&&marker.y<=north);
      const ids=new Set(sites.flatMap(site=>site.ids));
      if(sites.length>1){
        assert.equal(marker.title,sites.length+' מקומות · '+(ids.size===1?'החלטה אחת':ids.size+' החלטות'));
        assert.ok((await row.locator('small').innerText()).startsWith(marker.title));
      }
      groups.push(sites.map(s=>s.key));
      await card.locator('.rh-close-place').click();
    }
    // Every qualifying object occurs exactly once, including places that
    // share a record or coordinates. Check the published WKT independently.
    assert.deepEqual(groups.flat().sort(),[...(subset||circle.links.keys())].sort());
    log('places per marker',groups.map(g=>g.length));
    return groups;
  }
  // Project the same screen pixel through the real provider extents on
  // both sides of a wheel event. The pin itself can move across the screen.
  async function wheelAt(pos,step=1){
    const project=()=>map.evaluate((n,p)=>{
      const b=n.getBoundingClientRect(),{extent:e,level,focus}=n.contentWindow.municipalMapState;
      const sx=(e.xmax-e.xmin)/n.clientWidth,sy=(e.ymax-e.ymin)/n.clientHeight;
      return {level,sx,sy,pin:focus.orientation_ring,
        x:e.xmin+(p.x-b.left-n.clientLeft)*sx,y:e.ymax-(p.y-b.top-n.clientTop)*sy};
    },pos);
    await page.mouse.move(pos.x,pos.y);
    const before=await project();
    await page.mouse.wheel(0,-120*step);
    await page.waitForFunction(level=>{
      const s=document.querySelector('.rh-map').contentWindow.municipalMapState;
      return s.status==='rendered'&&s.level===level&&s.focus.level===level&&
        !document.querySelector('.rh-nearby[aria-busy]');
    },before.level+step,{timeout:5000});
    // Let the provider finish the gesture and the homepage settle.
    await page.waitForTimeout(200);
    const after=await project();
    const drift=Math.hypot((before.x-after.x)/after.sx,(before.y-after.y)/after.sy);
    log('wheel',before.level,after.level,'anchor drift',drift.toFixed(2),'px');
    assert.ok(drift<2,'The same ground point must stay under the cursor');
    assert.deepEqual(after.pin,before.pin);
    return checkCircle(page,map,pack);
  }
  async function checkZoomLocations(){
    // Dan Street and the field school in the reported Katzrin views.
    const preset=page.locator('.rh-map-tools select');
    const choose=async value=>{
      await preset.selectOption(String(value));
      await page.locator('.rh-picked .rh-nearby:not([aria-busy])').waitFor();
      circle=await checkCircle(page,map,pack);
      assert.equal(circle.r,value);
    };
    await drop([264561,765987],true);
    const box=await map.boundingBox();
    const center={x:Math.round(box.x+box.width/2),y:Math.round(box.y+box.height/2)};
    await wheelAt(center);
    await wheelAt(center);
    const close=await wheelAt(center);
    assert.ok(close.count>=3);
    await choose(125);
    assert.equal(circle.count,3);
    assert.equal(new Set([...circle.links.values()].flatMap(ids=>[...ids])).size,4);
    const original=await decisionSites(3);
    const closer=await wheelAt(center);
    assert.deepEqual(closer.links,circle.links);
    assert.deepEqual(await decisionSites(3),original);
    assert.equal(closer.shapes.length,3);
    // Zoom again until the original lot centres leave the map. The visible
    // parts of those three lots must retain clickable numbers and decisions.
    const clipped=await wheelAt(center);
    assert.deepEqual(clipped.links,circle.links);
    assert.equal(clipped.shapes.length,3);
    assert.deepEqual(await decisionSites(3),original);
    assert.ok(await map.evaluate(n=>{
      const e=n.contentWindow.municipalMapState.extent;
      return [...n.markers.values()].every(m=>m.x>=e.xmin&&m.x<=e.xmax&&m.y>=e.ymin&&m.y<=e.ymax);
    }));
    await wheelAt(center,-1);
    await wheelAt(center,-1);
    await resetPin();
    await verify('none',[],[]);
    await drop([264985,765937],true);
    await choose(250);
    assert.equal(circle.count,2);
    const west={x:center.x-68,y:center.y-31};
    const school=await wheelAt(west);
    assert.deepEqual(school.links,circle.links);
    await decisionSites(2);
    await wheelAt(west,-1);
    await choose(500);
    await resetPin();
    await verify('none',[],[]);
  }
  async function splitAndMerge(){
    const original=circle;
    const groups=await decisionSites(mobile?3:5);
    assert.ok(groups[0].length>1);
    if(mobile){
      await page.locator('.rh-place-info').first().tap();
      await page.locator('.rh-zoom-group').tap();
    }else{
      const pos=await map.evaluate(n=>{
        const marker=[...n.markers.values()][0],e=n.contentWindow.municipalMapState.extent,b=n.getBoundingClientRect();
        return {x:b.left+n.clientLeft+(marker.x-e.xmin)*n.clientWidth/(e.xmax-e.xmin),
          y:b.top+n.clientTop+(e.ymax-marker.y)*n.clientHeight/(e.ymax-e.ymin)};
      });
      await wheelAt(pos);
    }
    await page.locator('.rh-nearby:not([aria-busy]) .rh-overview').waitFor({timeout:7000});
    const zoomed=await checkCircle(page,map,pack);
    assert.ok(zoomed.level>original.level);
    assert.deepEqual([zoomed.x,zoomed.y,zoomed.r],[original.x,original.y,original.r]);
    const children=await decisionSites(null,groups[0]);
    assert.ok(children.length>1);
    if(mobile)await page.locator('.rh-overview').tap();
    else{
      const b=await map.boundingBox();
      await wheelAt({x:b.x+b.width/2,y:b.y+b.height/2},-1);
    }
    await page.locator('.rh-overview').waitFor({state:'detached',timeout:7000});
    const restored=await checkCircle(page,map,pack);
    assert.deepEqual([restored.x,restored.y,restored.r,restored.level],
      [original.x,original.y,original.r,original.level]);
    assert.deepEqual(await decisionSites(),groups);
    if(!mobile){
      const viewport=page.viewportSize();
      // Crossing the breakpoint must regroup the same places without a new pin.
      for(const width of [680,viewport.width]){
        await page.setViewportSize({...viewport,width});
        const expected=width<=740?3:5;
        await page.waitForFunction(count=>document.querySelectorAll(
          '.rh-nearby:not([aria-busy]) .rh-circle-list>article').length===count,expected,{timeout:6000});
        const resized=await checkCircle(page,map,pack);
        assert.deepEqual([resized.x,resized.y,resized.r],[original.x,original.y,original.r]);
        const resizedGroups=await decisionSites(expected);
        if(width===viewport.width)assert.deepEqual(resizedGroups,groups);
      }
    }
  }
  async function workflow(){
    await visit();await verify('none',[],[]);
    if(!mobile)await checkZoomLocations();
    await drop('schools-213389',true);
    await splitAndMerge();
    await drop('stop-20323');
    await decisionSites(mobile?3:5);
    await page.locator('.rh-map-tools select').selectOption('250');
    await page.locator('.rh-picked .rh-nearby:not([aria-busy])').waitFor();
    circle=await checkCircle(page,map,pack);await decisionSites();
    await resetPin();
    await verify('none',[],[]);
    await drop('yovel-rmi-112-lot-378',true);
    await decisionSites(1);
    if(local){
      await toggle();await view('all');
      assert.ok(await menu.locator('[data-national="362"]').isDisabled());
      await menu.locator('[data-national="22"]').click();
      await verify('manual',[22],['neighborhoods_area']);
      return;
    }
    await toggle();await view('all');
    await menu.locator('[data-national="362"]').click();
    await verify('manual',[362],['michrazim']);
    await view('focus');await verify('manual',[362],[]);
    await view('context');await verify('manual',[362],['michrazim']);
    await toggle();
    await resetPin();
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

(async()=>{
  // An error on desktop still fails the gate. Collect the phone evidence too.
  for(const engine of [chromium,webkit]){
    try{await check(engine,engine===webkit);}
    catch(error){console.error(engine.name(),error);process.exitCode=1;}
  }
})().catch(error=>{console.error(error);process.exitCode=1;});
