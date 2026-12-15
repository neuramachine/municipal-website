// Run against a local Reader with the current municipal atlas and no AI requests.
const assert=require('node:assert/strict');
const {execFileSync}=require('node:child_process');
const path=require('node:path');
const {chromium,webkit}=require(path.join(execFileSync('npm',['root','-g'],{encoding:'utf8'}).trim(),'playwright'));
const {home}=require('./reader-url.cjs');
const {checkCircle}=require('./check-resident.cjs');
const {cancelledCatalogue,verifiedWorkflow}=require('./map-retry.cjs');
const source=require('../../municipal_intelligence_refresh/resident_geography/local_sources/katzrin/geography.json');
const park='intake-kz-antiquities-exemption';
const url=home+'progress-timeline/?municipality='+source.city;
const decision=url+'&'+new URLSearchParams({view:'records',record:park,event:'record-'+park,scope:'record:'+park});
const codes=source.bus.stops.map(s=>s.code).sort();
const directions=[['59862','טבריה'],['59863','קניון לב קצרין']];
const stopCodes=locator=>locator.evaluateAll(nodes=>nodes.map(n=>n.dataset.stopCode).sort());
async function checkComparisons(parent,source,center){
  const links=await parent.locator('.placeComparisons a').evaluateAll(nodes=>nodes.map(n=>new URL(n.href).href));
  const urls=links.map(link=>new URL(link));
  assert.deepEqual(urls.map(u=>u.searchParams.get('lay')),[source+',125,210506',source+',125,237756,214075']);
  for(const url of urls){
    assert.equal(url.origin,'https://www.govmap.gov.il');
    assert.equal(url.searchParams.get('c'),[center.x,center.y].map(n=>n.toFixed(2)).join(','));
  }
}

async function check(engine,mobile){
  const browser=await engine.launch();
  const errors=[],cancellations=[];
  let page;
  async function fresh(){
    if(page)await page.context().close();
    page=await browser.newPage({viewport:mobile?{width:390,height:844}:{width:1376,height:860},
      locale:'he-IL',isMobile:mobile,hasTouch:mobile});
    page.setDefaultTimeout(25000);
    // Match the Reader's existing retry contract. WebKit's e.name can be
    // "Unhandled Promise Rejection" even for verified catalogue cancellations.
    page.on('pageerror',e=>errors.push(e.stack?.split('\n').slice(0,3).join('\n')||e.message));
    page.on('response',r=>{
      if(r.url().startsWith(home)&&r.status()>=400)errors.push(r.status()+' '+new URL(r.url()).pathname);
    });
    await page.exposeBinding('readerCatalogueAbort',({frame})=>{
      if(new URL(frame.url()).origin==='https://www.govmap.gov.il')cancellations.push(true);
    });
    await page.addInitScript({content:`window.addEventListener('unhandledrejection',event=>{
      if((${cancelledCatalogue.toString()})(location.origin,event.reason))window.readerCatalogueAbort();
    });`});
  }
  try{
    await fresh();
    const response=await page.request.get(home+'context-api/resident-geography?municipality='+source.city+'&research=1&progress_preview=1');
    assert.equal(response.status(),200);
    const pack=await response.json();
    const atlas=pack.local_map;
    const places={...atlas.directory_points,...atlas.objects};
    const counts={facilities:61,preschools:20,schools:5,sport_sites:15,health_sites:10,transport:45};
    assert.deepEqual(atlas.near['kz-ancient-exact'].transport,['bus-53580','bus-59863']);
    assert.equal(codes.length,45);
    assert.deepEqual(atlas.transport_inventory.ids.map(id=>atlas.objects[id].stop_code).sort(),codes);
    await verifiedWorkflow(engine.name()+' area',async()=>{
      await page.goto(url,{waitUntil:'domcontentloaded'});
      await page.locator('[data-tab=area]').click();
      const picker=page.locator('#reader-home .placeDirectory');
      await picker.locator(':scope > summary').click();
      const search=picker.locator('input'), buttons=picker.locator('button[data-stop-code]');
      await buttons.first().waitFor();
      assert.deepEqual(await stopCodes(buttons),codes);
      const group=picker.locator('select');
      const all=picker.locator('button[data-place-id]');
      assert.equal(await all.count(),156);
      for(const [layer,count] of Object.entries(counts)){
        await group.selectOption(layer);
        const ids=await all.evaluateAll(nodes=>nodes.map(n=>n.dataset.placeId));
        assert.equal(ids.length,count);
        assert.deepEqual(ids.sort(),Object.keys(places).filter(k=>places[k].layer===layer).sort());
      }
      await group.selectOption('');
      for(const key of ['preschools-9400','preschools-9401']){
        assert.equal(await picker.locator('[data-place-id="'+key+'"]').textContent(),places[key].name);
      }
      for(const code of codes){
        await search.fill(code);
        assert.deepEqual(await stopCodes(buttons),[code]);
      }
      await search.fill('2430');
      assert.match(await picker.innerText(),/לא נמצאו נסיעות לעלייה רגילה/);
      await search.fill('פארק קצרין');
      assert.deepEqual(await stopCodes(buttons),directions.map(([code])=>code));
      for(const [code,dest] of directions){
        await search.fill('פארק קצרין קו 57 '+dest);
        assert.deepEqual(await stopCodes(buttons),[code]);
        assert.ok((await picker.innerText()).includes(dest));
      }
      await search.fill('59862');
      assert.match(await picker.textContent(),/85\s*← היעד לא צוין/);
      await buttons.click();
      const panel=page.locator('.rh-picked .rh-nearby:not([aria-busy])'),map=page.locator('.rh-map');
      for(const radius of [500,100,250,1000,2000]){
        if(radius!==500)await page.locator('.rh-map-tools select').selectOption(String(radius));
        await panel.waitFor();
        const view=await checkCircle(page,map,pack);
        assert.equal(view.r,radius);
        const [x,y]=atlas.objects['bus-59862'].geometry.bounds;
        assert.ok(Math.hypot(view.x-x,view.y-y)<.01);
        const shown=await stopCodes(panel.locator('article[data-stop-code]'));
        assert.equal(shown.length,new Set(shown).size);
        for(const [code] of directions)assert.ok(shown.includes(code));
        console.log(engine.name(),radius,shown.length,'stops',await panel.locator('article a.rh-link').count(),'decisions');
      }
      // Select an actual platform from the main Nearby field. Then compare
      // a school to a similarly named sports site across the two source layers.
      const main=page.locator('#rh-query');
      await main.fill('59863');
      await main.press('Enter');
      await panel.waitFor();
      const center=()=>map.evaluate(n=>n.contentWindow.municipalMapState.focus.center);
      const platform=await center();
      assert.ok(Math.hypot(platform.x-266103,platform.y-765937)<1);
      await checkComparisons(panel,'20',platform);
      const open=async()=>picker.locator(':scope > summary').click();
      await open();
      await search.fill('גמלא');
      const school=picker.locator('[data-place-id="schools-560"]');
      const hall=picker.locator('[data-place-id="sport_sites-68937425"]');
      await school.click();
      await panel.waitFor();
      let anchor=await center();
      assert.ok(Math.hypot(anchor.x-265132,anchor.y-766202)<1);
      await checkComparisons(panel,'17',anchor);
      await open();
      assert.match(await hall.locator('..').innerText(),/637 מ׳ בקו אווירי/);
      await hall.click();
      await panel.waitFor();
      anchor=await center();
      assert.ok(Math.hypot(anchor.x-264558,anchor.y-766479)<1);
      console.log(engine.name(),'six layer filters, exact code, school and sports points passed');
      assert.equal(await page.evaluate(()=>document.documentElement.scrollWidth>innerWidth+1),false);
    },errors,cancellations,fresh);
    await fresh();
    await verifiedWorkflow(engine.name()+' decision',async()=>{
      await page.goto(decision,{waitUntil:'domcontentloaded'});
      const frame=page.frameLocator('main > iframe');
      const find=s=>frame.locator(s).first();
      await find('#rag-dashboard[data-reader-ready=true]').waitFor({state:'attached'});
      await find(mobile?'.r-mobile-map':'.r-open-map').click();
      const map=find('#layout-govmap');
      await find('#narrative-map[data-map-render="rendered"]').waitFor({state:'attached'});
      const snapshot=()=>map.evaluate(n=>{
        const {focus,geometries}=n.contentWindow.municipalMapState;
        return {center:focus.center,shapes:focus.shapes.map(s=>s.wkts),count:geometries.length};
      });
      const original=await snapshot();
      const changed=async code=>{
        await page.waitForFunction(id=>{
          const n=document.querySelector('main > iframe').contentDocument.querySelector('#layout-govmap');
          const state=n.contentWindow.municipalMapState;
          return state?.status==='rendered'&&
            state.focus.shapes.some(s=>['selected-stop','selected-place'].includes(s.style_key)&&(!id||s.layerObjectId===id))===!!id;
        },code);
      };
      for(const [code,dest] of directions){
        await find('.protocolLayerMenu>summary').click();
        const search=find('.rm-filter-input');
        await search.fill('xyz987');
        await find('.rm-clear:visible').waitFor();
        await search.fill('שכונות');
        assert.equal(await frame.locator('.protocolMapPopover label:visible').count(),1);
        await search.fill(code);
        await find('.protocolMapPopover button[data-stop-code="'+code+'"]').click();
        await changed('bus-'+code);
        const snapshotNow=await snapshot();
        assert.deepEqual(snapshotNow.shapes.slice(0,-1),original.shapes);
        const stop=atlas.objects['bus-'+code];
        assert.deepEqual(snapshotNow.shapes.at(-1),stop.geometry.wkts);
        assert.equal(snapshotNow.count,original.count+1);
        const controls=find('.rm-point-actions');
        await controls.waitFor();
        assert.ok(await controls.evaluate(n=>n.scrollWidth<=n.clientWidth+1));
        await controls.getByRole('button',{name:'תחנה '+code}).click();
        const card=find('#protocol-map-object[open]');
        await checkComparisons(card,'20',snapshotNow.center);
        await card.locator('.stopDirections summary').click();
        assert.ok((await card.locator('.stopDirections>div').allInnerTexts()).some(s=>/\b57\b/.test(s)&&s.includes(dest)));
        assert.equal(await card.locator(':scope > a').getAttribute('href'),stop.url);
        await card.locator('.protocolMapInfoHeader button').click();
        await controls.getByRole('button',{name:'חזרה למפה הקודמת'}).click();
        await changed(null);
        assert.deepEqual(await snapshot(),original);
        assert.equal(new URL(page.url()).searchParams.get('record'),park);
      }
      for(const [id,layer] of [['schools-560','17'],['sport_sites-68937425','400'],['preschools-9401','18']]){
        await find('.protocolLayerMenu>summary').click();
        const entry=places[id];
        await find('.rm-filter-input').fill(entry.name);
        await find('.protocolMapPopover button[data-place-id="'+id+'"]').click();
        await changed(id);
        const selected=await snapshot();
        assert.deepEqual(selected.shapes,[...original.shapes,entry.geometry.wkts]);
        const controls=find('.rm-point-actions');
        await controls.getByRole('button',{name:'פרטי המקום'}).click();
        const card=find('#protocol-map-object[open]');
        await checkComparisons(card,layer,selected.center);
        assert.equal(await card.locator('article h3').textContent(),entry.name);
        const link=new URL(await card.locator(':scope > a').getAttribute('href'));
        assert.equal(link.searchParams.get('lay'),layer);
        assert.equal(link.searchParams.get('c'),[selected.center.x,selected.center.y].map(n=>n.toFixed(2)).join(','));
        await card.locator('.protocolMapInfoHeader button').click();
        await controls.getByRole('button',{name:'חזרה למפה הקודמת'}).click();
        await changed(null);
        assert.deepEqual(await snapshot(),original);
      }
      console.log(engine.name(),'park directions, map geometry and return passed');
    },errors,cancellations,fresh);
  }finally{await browser.close();}
}
(async()=>{
  if(process.argv[2])assert.ok(['chromium','webkit'].includes(process.argv[2]));
  for(const engine of [chromium,webkit]){
    if(process.argv[2]&&process.argv[2]!==engine.name())continue;
    try{await check(engine,engine===webkit);}
    catch(error){console.error(engine.name(),error);process.exitCode=1;}
  }
})();
