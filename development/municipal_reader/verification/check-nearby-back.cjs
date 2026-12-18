// Fail a home preload while a decision owns the screen. Returning home
// must neither restore an obsolete map nor download its edition again.
const assert=require('node:assert/strict');
const path=require('node:path');
const {execFileSync}=require('node:child_process');
const {chromium,webkit}=require(path.join(execFileSync('npm',['root','-g'],{encoding:'utf8'}).trim(),'playwright'));
const {home}=require('./reader-url.cjs');

async function check(engine,mobile){
  const browser=await engine.launch();
  let release;
  const wait=new Promise(resolve=>{release=resolve;});
  try{
    const page=await browser.newPage({locale:'he-IL',isMobile:mobile,hasTouch:mobile,
      viewport:mobile?{width:390,height:844}:{width:1280,height:900}});
    page.setDefaultTimeout(12000);
    const errors=[],documents=[];
    let duplicates=0;
    page.on('pageerror',e=>errors.push(e.name));
    page.on('requestfailed',r=>{
      if(r.url().startsWith(home))errors.push(new URL(r.url()).pathname);
    });
    page.on('request',r=>{
      const url=new URL(r.url());
      if(url.pathname==='/context-api/resident-geography'&&r.frame().url().includes('/govmap-focus.html'))
        duplicates++;
      if(url.pathname==='/govmap-focus.html'&&r.frame().parentFrame()===page.mainFrame())
        documents.push(url.searchParams.get('mode'));
    });
    const held=page.waitForRequest(r=>r.url().endsWith('/govmap.api.js')&&r.frame().parentFrame()===page.mainFrame());
    await page.route('**/govmap.api.js',async route=>{
      if(route.request().frame().parentFrame()===page.mainFrame())await wait;
      await route.abort();
    });
    await page.goto(home,{waitUntil:'domcontentloaded'});
    await held;
    await page.locator('.rh-overview .rh-highlight a').first().click();
    await page.locator('#reader-home').waitFor({state:'hidden'});
    release();
    await page.waitForFunction(()=>document.querySelector('.rh-map')?.contentWindow.municipalMapState?.status==='fallback');
    assert.deepEqual(documents,[null]);
    await page.goBack();
    await page.locator('#reader-home').waitFor();
    await page.waitForFunction(()=>{
      const s=document.querySelector('.rh-map')?.contentWindow.municipalMapState;
      return s?.provider==='local'&&s.status==='rendered'&&s.geometries.length>0;
    });
    assert.deepEqual(documents,[null,'local']);
    assert.equal(duplicates,0);
    assert.deepEqual(errors,[]);
    console.log(engine.name(),mobile?'mobile':'desktop','Back restored Nearby with one local switch and no duplicate geography read');
  }finally{release();await browser.close();}
}
(async()=>{
  for(const [engine,mobile] of [[chromium,true],[chromium,false],[webkit,true]])await check(engine,mobile);
})().catch(error=>{console.error(error);process.exitCode=1;});
