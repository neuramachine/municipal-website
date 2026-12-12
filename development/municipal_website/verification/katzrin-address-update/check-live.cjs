// Run with global Playwright while the research preview is listening.
const {chromium}=require('playwright');
const assert=require('node:assert/strict');
const origin=process.argv[2]||'http://127.0.0.1:8769';
const city='municipality-katzrin';
const cases=[
  ['district12-branding',['xplan:תמל/ 1032']],
  ['tech-5479',[],1],
  ['transformers-44-accept',['govmap:22:24434']],
  ['licensing-5742-3-2024',['kz-district12-lot-501']],
  ['tech-5525-extension',['kz-parcel-201092-5']],
  ['licensing-5743-3-2024',['kz-district12-lot-503']],
  ['shelter-grant',[]],
  ['tender-lighting-disqualification',[],27],
  ['street-cleaning-2022',[],12],
  ['pais-program-344',['kz-ancient-exact','kz-poi-121995','kz-poi-125287'],1],
  ['gamla-makers',['facility-118062','govmap:22:24434','poi|POI_MID_POINT|125295']],
  ['industrial-notices-0324',['govmap:22:24434']],
  ['odem-lease',['facility-118062']],
  ['boundary-golan',[]],
  ['orange-packaging-acceptance',[]],
  ['volunteer-institution-relief',['street|STREET_MID_POINT|35961']]
];

async function verify(browser,width,[slug,expected,count]){
  const id='intake-kz-'+slug;
  const page=await browser.newPage({viewport:{width,height:900},hasTouch:width===390});
  const errors=[];
  page.on('pageerror',e=>errors.push(e.stack||e.message));
  const url=new URL('/progress-timeline/',origin);
  url.search=new URLSearchParams({research:1,municipality:city,view:'records',
    scope:'record:'+id,event:'record-'+id,record:id});
  url.hash='selected-view='+id;
  const dash=page.frameLocator('main > iframe');
  const strip=dash.locator('.pt-decision-map:visible');
  let gov;
  async function read(mode='selected',optional=false,size=null){
    const title=await strip.locator('strong').first().textContent();
    await gov.waitForFunction(({mode,optional,size,title})=>{
      const s=window.municipalMapState,f=s?.focus;
      return s?.status==='rendered'&&s.extent&&f?.decision_mode===mode&&
        Boolean(f.context_owner)===optional&&title.endsWith(f.label_he)&&
        (size===null||f.shapes.filter(x=>!x.background).length===size);
    },{mode,optional,size,title},{timeout:40000});
    const data=await gov.evaluate(()=>{
      const {focus:f,extent:e,level}=window.municipalMapState;
      const drawn=f.shapes.filter(s=>!s.background);
      return {ids:drawn.flatMap(s=>s.site_ids).sort(),owner:f.context_owner,notes:f.map_notices.join(' '),
        types:drawn.map(s=>s.type),wkts:drawn.map(s=>s.wkts.join('|')),camera:[level,...['xmin','ymin','xmax','ymax'].map(k=>Math.round(e[k]))]};
    });
    assert.equal(new Set(data.wkts).size,data.wkts.length);
    assert.equal(await strip.evaluate(el=>el.scrollWidth<=el.clientWidth+1),true,'map controls overflow');
    if(optional)assert.equal(data.owner,id);
    return data;
  }
  try{
    await page.goto(url.href,{waitUntil:'domcontentloaded'});
    if(await page.locator('#reader-welcome').count()){
      await dash.locator('#rag-dashboard[data-reader-ready=true]').waitFor({state:'attached',timeout:60000});
      await dash.locator(width<600?'.r-mobile-map':'.r-open-map').first().click();
    }
    await strip.waitFor({timeout:70000});
    gov=page.frames().find(f=>f.url().includes('/govmap-focus.html'));
    const initial=await read();
    assert.deepEqual(initial.ids,expected);
    if(slug==='district12-branding'){
      assert.deepEqual(initial.types,['polygon']);
      assert.match(initial.notes,/מלוא תחום/);
    }
    if(slug==='transformers-44-accept'){
      assert.deepEqual(initial.types,['polygon']);
      assert.match(initial.notes,/44\/2023/);
    }
    if(slug==='tech-5479'||slug==='tech-5525-extension'){
      assert.match(initial.notes,/201000/);assert.match(initial.notes,/201092/);
    }
    if(slug==='shelter-grant')assert.match(initial.notes,/355,068/);
    if(slug==='licensing-5742-3-2024')assert.match(initial.notes,/208.*501/);
    if(slug==='licensing-5743-3-2024')assert.match(initial.notes,/211.*503/);
    const toggle=strip.locator('[data-map-context]');
    const sources=dash.locator('.pt-map-sources[open]');
    const mode=async t=>{
      const reader=await page.locator('#reader-welcome').count();
      // The reader switches decision modes in its reading panel.
      if(reader)await dash.locator(width<600?'.rm-open-decision':'.rm-return').click();
      await dash.locator('.pt-modes button').filter({hasText:t}).click();
      if(reader)await dash.locator(width<600?'.r-mobile-map':'.r-open-map').first().click();
    };
    if(count){
      await toggle.click();
      const layer=await read('selected',true);
      assert.equal(layer.ids.length,count);
      if(count===27)assert.match(layer.notes,/נפסל/);
      if(count===12)assert.match(layer.notes,/35\/2022/);
      if(count===1)assert.deepEqual(layer.ids,slug==='tech-5479'?['kz-parcel-201092-5']:['address|ADDR|53768532']);
      await strip.locator('.pt-map-why').click();
      const cards=sources.locator('.pt-context-reference');
      assert.equal(await cards.count(),count);
      if(count===27){
        assert.equal(await sources.locator('.pt-map-reference').count(),5);
        assert.match(layer.notes,/42 מתוך 47/);
        assert.equal(await cards.filter({hasText:'נועם וגן חרוב'}).count(),1);
        assert.equal(await cards.filter({hasText:'גן תאנה'}).count(),1);
        assert.equal(await cards.filter({hasText:'גן חב״ד'}).count(),0);
      }
      await cards.first().locator('button').click();
      assert.equal((await read('selected',true,1)).ids.length,1);
      await toggle.click();
      const restored=await read();
      assert.deepEqual(restored.ids,initial.ids);
      assert.deepEqual(restored.camera,initial.camera);
    }
    if(slug==='gamla-makers'){
      await strip.locator('.pt-map-why').click();
      const text=await sources.textContent();
      assert.match(text,/מעבדת מייקרים בגילבון/);
      assert.match(text,/גמלא הישן · דבורנית/);
      await sources.locator('header button').click();
    }
    if(slug==='industrial-notices-0324'){
      assert.deepEqual(initial.types,['polygon']);
      assert.match(initial.notes,/הפקעה/);
    }
    if(slug==='orange-packaging-acceptance'||slug==='boundary-golan'){
      await strip.locator('.pt-map-why').click();
      assert.match(await sources.textContent(),slug==='boundary-golan'?/נשוט/:/עפולה/);
      assert.equal(await sources.locator('.pt-map-reference button').count(),0);
      await sources.locator('header button').click();
    }
    if(count===12||count===27){
      const peers=await dash.locator('#rag-dashboard').evaluate(root=>root.entityPlaces().related.length);
      const related=dash.locator('.pt-modes button').filter({hasText:'החלטות קשורות'});
      assert.equal(await related.isEnabled(),peers>0);
      if(peers){
        await mode('החלטות קשורות');
        await read('native');
        await toggle.click();
        assert.equal((await read('native',true)).ids.length,count);
        await toggle.click();await read('native');
      }
      await mode('ציר התקדמות');
      const menu=strip.locator('select');
      await read('progress');
      const stageIds=await dash.locator('#rag-dashboard').evaluate(root=>root.entityPlaces().timeline.map(r=>r.record_id));
      assert.ok(stageIds.includes(id));
      assert.equal(await menu.count(),Number(stageIds.length>1));
      if(stageIds.length>1)await menu.selectOption(id);
      const stage=await read('progress');
      await toggle.click();
      assert.equal((await read('progress',true)).ids.length,count);
      await toggle.click();
      assert.deepEqual((await read('progress')).camera,stage.camera);
      for(const val of await menu.locator('option').evaluateAll(opts=>opts.map(o=>o.value))){
        await menu.selectOption(val);
        assert.deepEqual((await read('progress')).camera,stage.camera);
      }
    }
    assert.deepEqual(errors,[]);
    console.log(width,slug,'passed',initial.camera);
  }catch(e){
    console.error(width,slug,e.message,errors);
    if(gov)console.error(await gov.evaluate(()=>{
      const s=window.municipalMapState,f=s?.focus;
      return [s?.status,f?.decision_mode,f?.label_he,f?.context_owner,f?.shapes.length];
    }));
    throw e;
  }finally{await page.close();}
}
(async()=>{
  const browser=await chromium.launch();
  try{
    for(const width of [390,1440])for(const item of cases){
      if(process.argv[3]&&!process.argv[3].split(',').includes(item[0]))continue;
      if(process.argv[4]&&Number(process.argv[4])!==width)continue;
      try{await verify(browser,width,item);}
      catch(e){console.error(e.stack);process.exitCode=1;}
    }
  }finally{await browser.close();}
})().catch(err=>{console.error(err.stack);process.exitCode=1;});
