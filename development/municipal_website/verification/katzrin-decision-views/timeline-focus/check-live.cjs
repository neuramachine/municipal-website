// Check the public preview route and the actual GovMap frame, including
// the provider's reported extent. No test substitute for the map is used.
const {chromium}=require('playwright');
const assert=require('node:assert/strict');
const base=new URL('/progress-timeline/',process.argv[2]||'http://127.0.0.1:8769');
const city='municipality-katzrin',id='intake-kz-tbr-package-328-2022';
const junction='osm:685384292';
function urlFor(record){
  const url=new URL(base);
  url.search=new URLSearchParams({research:'1',municipality:city,view:'records',
    scope:'record:'+record,event:'record-'+record,record});
  url.hash='selected-view='+record;
  return url.href;
}
async function open(browser,width,record){
  const page=await browser.newPage({viewport:{width,height:900},hasTouch:width<600});
  const errors=[];
  page.on('pageerror',e=>errors.push(e.message));
  await page.goto(urlFor(record),{waitUntil:'domcontentloaded'});
  const dash=page.frameLocator('main > iframe'),strip=dash.locator('.pt-decision-map:visible');
  const reader=await page.locator('#reader-welcome').count();
  const reveal=()=>dash.locator(width<600?'.r-mobile-map':'.r-open-map').first().click();
  if(reader){
    await dash.locator('#rag-dashboard[data-reader-ready=true]').waitFor({state:'attached',timeout:60000});
    await reveal();
  }
  await strip.waitFor({timeout:80000});
  const gov=page.frames().find(f=>f.url().includes('/govmap-focus.html'));
  async function rendered(mode,count){
    const title=await strip.locator('.pt-map-caption strong').textContent();
    await gov.waitForFunction(({mode,count,title})=>{
      const s=window.municipalMapState,f=s?.focus;
      return s?.status==='rendered'&&s.extent&&f?.decision_mode===mode&&
        title.endsWith(f.label_he)&&f.shapes.filter(x=>!x.background).length===count;
    },{mode,count,title},{timeout:45000});
    return gov.evaluate(()=>{
      const {focus,level,extent,geometries}=window.municipalMapState;
      return {sites:[...new Set(focus.shapes.flatMap(s=>s.site_ids))],symbols:focus.shapes.map(s=>s.symbol),
        camera:[level,...['xmin','ymin','xmax','ymax'].map(k=>Math.round(extent[k]))],
        drawings:geometries.length,notice:focus.map_notices.join(' ')};
    });
  }
  return {page,dash,strip,gov,rendered,errors,reader,reveal};
}

async function senior(browser,width){
  const {page,dash,strip,gov,rendered,errors,reader,reveal}=await open(browser,width,id);
  const first=await rendered('selected',1);
  function checkSite(actual){
    assert.deepEqual(actual.sites,[junction]);
    assert.deepEqual(actual.symbols,['community']);
    assert.equal(actual.drawings,1);
    assert.deepEqual(actual.camera,first.camera);
    assert.ok(actual.camera[0]>=9);
  }
  checkSite(first);
  assert.match(first.notice,/2024/);
  await gov.locator('#map-point-targets button').click();
  const details=dash.locator('.protocolMapObject[open]');
  await details.waitFor();
  const links=await details.locator('a').evaluateAll(items=>items.map(item=>item.href));
  for(const path of ['1678862567.5012.pdf#page=7','1701771007.9020.pdf#page=4','1716976784.2488.pdf#page=9'])
    assert.ok(links.some(href=>href.endsWith(path)),path);
  await page.keyboard.press('Escape');
  const expand=strip.locator('[data-expand-peer]');
  await expand.click();
  const whole=await rendered('selected',3);
  assert.deepEqual(whole.sites,[junction,'poi|POI_MID_POINT|50728','kz-poi-125313']);
  await expand.click();
  checkSite(await rendered('selected',1));
  await strip.locator('.pt-map-why').click();
  const refs=dash.locator('.pt-map-sources[open] .pt-map-reference');
  assert.equal(await refs.count(),4);
  assert.equal(await refs.filter({hasText:'מגרש גלגיליות · אזכור ללא סימון'}).locator('button').count(),0);
  await dash.locator('.pt-map-sources header button').click();
  const tab=async name=>{
    if(reader)await dash.locator(width<600?'.rm-open-decision':'.rm-return').click();
    await dash.locator('.pt-modes button').filter({hasText:name}).click();
    if(reader)await reveal();
  };
  await tab('החלטות קשורות');
  const menu=strip.locator('select');
  await menu.selectOption('intake-kz-senior-centre-budget-614');
  const compared=await rendered('native',1);
  checkSite(compared);
  await tab('ציר התקדמות');
  const buttons=dash.locator('[data-map-stage]');
  assert.equal(await buttons.count(),6);
  for(let n=0;n<6;n++){
    if(reader && width<600)await dash.locator('.rm-open-decision').click();
    await buttons.nth(n).click();
    if(reader)await dash.locator('body.map-expanded #layout-govmap').waitFor();
    checkSite(await rendered('progress',1));
  }
  await menu.selectOption('*');
  checkSite(await rendered('progress',1));
  assert.deepEqual(errors,[]);
  console.log(width,'px, selected, three locations, comparison, six stages, overview',first.camera);
  await page.close();
}

async function closePoints(browser){
  const {page,dash,strip,gov,rendered,errors,reader}=await open(browser,1440,'intake-kz-pais-program-344');
  const normal=await rendered('selected',3);
  assert.deepEqual(normal.sites.sort(),['kz-ancient-exact','kz-poi-121995','kz-poi-125287']);
  const toggle=strip.locator('[data-map-context]');
  await toggle.click();
  const hub=await rendered('selected',1);
  assert.deepEqual(hub.sites,['address|ADDR|53768532']);
  assert.match(hub.notice,/דבורנית 3/);
  await toggle.click();
  const restored=await rendered('selected',3);
  assert.deepEqual(restored.sites.sort(),normal.sites);
  assert.deepEqual(restored.camera,normal.camera);
  const targets=gov.locator('#map-point-targets button');
  const badge=gov.locator('#map-point-targets button[aria-label*="2 מקומות סמוכים"]');
  if(reader){
    // In the wider inline viewport the initial level is 8. The two points
    // are ~32 pixels apart there, so first check both individual markers.
    assert.equal(restored.camera[0],8);
    assert.equal(await targets.count(),2);
    assert.equal(await badge.count(),0);
    await gov.evaluate(()=>{
      const {extent:e}=window.municipalMapState;
      govmap.zoomToXY({x:(e.xmin+e.xmax)/2,y:(e.ymin+e.ymax)/2,level:7,marker:false},'map');
    });
    await gov.waitForFunction(()=>window.municipalMapState.level===7);
  }
  await badge.click();
  const cards=dash.locator('.protocolMapObject[open] article');
  await cards.first().waitFor();
  assert.equal(await cards.count(),2);
  assert.ok(await cards.evaluateAll(items=>items.every(card=>card.querySelector('a'))));
  await page.keyboard.press('Escape');
  await gov.evaluate(()=>{
    const {focus}=window.municipalMapState;
    const [x,y]=focus.shapes.find(s=>s.type==='point').wkts[0].match(/[\d.]+/g).map(Number);
    govmap.zoomToXY({x,y,level:10,marker:false},'map');
  });
  await targets.nth(1).waitFor();
  assert.equal(await badge.count(),0);
  assert.deepEqual(errors,[]);
  console.log('Two nearby points, one badge, two source cards, two separate markers at level 10 and a separate hub context');
  await page.close();
}

(async()=>{
  const browser=await chromium.launch();
  try{
    await senior(browser,1440);
    await senior(browser,390);
    await closePoints(browser);
  }finally{await browser.close();}
})().catch(e=>{console.error(e.stack);process.exitCode=1;});
