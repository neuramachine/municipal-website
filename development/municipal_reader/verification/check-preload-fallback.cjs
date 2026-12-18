// Block the SDK during a hidden decision preload. Healthy GovMap and
// native imagery are tested separately in check-map-preload.cjs.
const assert=require('node:assert/strict');
const path=require('node:path');
const {execFileSync}=require('node:child_process');
const {chromium,webkit}=require(path.join(execFileSync('npm',['root','-g'],{encoding:'utf8'}).trim(),'playwright'));
const {home}=require('./reader-url.cjs');

async function check(engine,mobile){
  const browser=await engine.launch();
  try{
    const page=await browser.newPage({locale:'he-IL',isMobile:mobile,hasTouch:mobile,
      viewport:mobile?{width:390,height:844}:{width:1280,height:900}});
    page.setDefaultTimeout(12000);
    const documents=[],errors=[];
    let interrupted=0;
    page.on('pageerror',error=>errors.push(error.name));
    page.on('request',r=>{
      if(r.resourceType()==='document'&&new URL(r.url()).pathname==='/govmap-focus.html')
        documents.push(new URL(r.url()).searchParams.get('mode'));
    });
    await page.route('**/govmap.api.js',route=>{
      interrupted++;
      return route.abort();
    });
    const lot='intake-kz-planning-5744-3-2023';
    const url=new URL('progress-timeline/',home);
    url.search=new URLSearchParams({municipality:'municipality-katzrin',view:'records',
      record:lot,scope:'record:'+lot,event:'record-'+lot});
    await page.goto(url.href,{waitUntil:'domcontentloaded'});
    const board=page.frameLocator('main > iframe'),panel=board.locator('#narrative-map');
    const frame=board.locator('#layout-govmap');
    await page.waitForFunction(()=>document.querySelector('main > iframe')?.contentDocument
      ?.querySelector('#layout-govmap')?.contentWindow.municipalMapState?.status==='fallback');
    assert.ok(interrupted>0);
    assert.ok(await panel.evaluate(p=>p.inert));
    const pack=await (await page.request.get(home+'context-api/resident-geography?municipality=municipality-katzrin&research=1&progress_preview=1')).json();
    const place=pack.decision_places.records[lot].find(p=>p.object&&!p.fallback&&!p.orientation_only&&!p.context_for);
    assert.deepEqual(documents,[null]);
    await board.locator(mobile?'.r-mobile-map':'.r-open-map').first().click();
    await board.locator('#narrative-map[data-map-render=rendered][data-map-provider=local]').waitFor();
    assert.deepEqual(documents,[null,'local']);
    assert.deepEqual(await frame.evaluate(n=>n.contentWindow.municipalMapState.focus.shapes[0].wkts),
      pack.decision_places.objects[place.object].geometry.wkts);
    assert.ok(await board.locator('.protocolAerial').isDisabled());
    const links=panel.locator('.map-attribution a');
    await links.last().waitFor();
    const targets=await links.evaluateAll(nodes=>nodes.map(n=>{
      const b=n.getBoundingClientRect();
      return [new URL(n.href).pathname,b.width,b.height];
    }));
    assert.deepEqual(targets.map(t=>t[0]),['/copyright','/local-osm.json']);
    assert.ok(targets.every(([,w,h])=>w>=24&&h>=24),JSON.stringify(targets));
    assert.deepEqual(errors,[]);
    console.log(engine.name(),mobile?'mobile':'desktop','hidden preload, one local switch, geometry and attribution passed');
  }finally{await browser.close();}
}

(async()=>{
  for(const [engine,mobile] of [[chromium,false],[chromium,true],[webkit,true]])await check(engine,mobile);
})().catch(error=>{console.error(error);process.exitCode=1;});
