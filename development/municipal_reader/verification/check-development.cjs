// Live development Reader. No generated answers, account writes or saved files.
const assert=require('node:assert/strict');
const {createHash}=require('node:crypto');
const {execFileSync}=require('node:child_process');
const path=require('node:path');
const {chromium,webkit}=require(path.join(execFileSync('npm',['root','-g'],{encoding:'utf8'}).trim(),'playwright'));
const {home,example}=require('./reader-url.cjs');
const archive='http://127.0.0.1:31981/';
const katzrin='municipality-katzrin';
const added=[5523,5524,5525,5526].map(n=>'intake-kz-planning-'+n+'-2-2023');
async function get(url){
  const response=await fetch(url);
  assert.equal(response.status,200,url);
  return response;
}

async function publication(){
  // check_shared.py independently compares these IDs with the decision registry.
  const timeline='progress-timeline/reviewed.json';
  const shared=await (await get(archive+timeline)).json();
  const owners=new Map(shared.issues.map(i=>[i.id,i.city]));
  const cities=new Map();
  for(const r of shared.records.filter(r=>r.original_live&&r.is_decision)){
    const city=owners.get(r.issue);
    if(!cities.has(city))cities.set(city,[]);
    cities.get(city).push(r.id);
  }
  const local=await (await get(home+timeline)).json();
  assert.deepEqual(local.records.filter(r=>r.original_live&&r.is_decision).map(r=>r.id).sort(),cities.get(katzrin).sort());
  const data=await (await get(home+'api/presentation?research=1&progress_preview=1')).json();
  const checked=new Set(),titles=new Map();
  for(const id of added){
    const row=data.episodes.find(r=>r.id===id);
    assert.ok(row?.is_protocol_decision,id);
    titles.set(id,data.hebrew_presentation?.records?.[id]?.subject||row.subject);
    const evidence=data.evidence.find(e=>row.evidence_ids.includes(e.id));
    const event=Object.values(local.events).find(e=>e.record===id&&e.source?.sha===evidence.document_sha256);
    assert.ok(event,id);
    assert.deepEqual(event.pages,evidence.physical_pages);
    const url=new URL(event.source.viewer_url,home);
    assert.equal(url.origin,new URL(home).origin);
    assert.equal(url.hash,'#page='+evidence.primary_page);
    if(!checked.has(url.pathname)){
      const body=await (await get(url)).arrayBuffer();
      assert.equal(createHash('sha256').update(Buffer.from(body)).digest('hex'),evidence.document_sha256);
      checked.add(url.pathname);
    }
  }
  console.log('Verified restored decision source links, page numbers and file hashes',added.length,checked.size);
  return {cities,titles};
}

async function check(engine,{cities,titles}){
  const browser=await engine.launch(),mobile=engine===webkit;
  try{
    const page=await browser.newPage({locale:'he-IL',isMobile:mobile,hasTouch:mobile,
      viewport:mobile?{width:390,height:844}:{width:1366,height:850}});
    page.setDefaultTimeout(35000);
    const errors=[];
    page.on('pageerror',e=>errors.push(e.message));
    page.on('response',r=>{
      if(r.status()>=400&&[home,archive].some(url=>r.url().startsWith(url)))errors.push([r.status(),r.url()]);
    });
    page.on('request',r=>{if(new URL(r.url()).port==='8890')errors.push('Obsolete server dependency');});
    await page.route('**/context-api/ask*',r=>{errors.push('Unexpected AI request');return r.abort();});
    await page.route('**/_account/activity',r=>r.fulfill({status:204}));
    const go=url=>page.goto(url,{waitUntil:'domcontentloaded'});
    const one=q=>page.frameLocator('main>iframe').locator(q).first();
    const city=page.locator('#rh-city');
    const first=page.locator('.rh-highlight a').first();
    async function feed(id){
      await first.waitFor();
      assert.equal(await city.inputValue(),id);
      assert.ok(await page.locator('#reader-home').evaluate(n=>n.scrollWidth<=innerWidth));
    }
    async function selected(id){
      // A prepared iframe can already contain a hidden default record.
      // Read the active ID as soon as the dashboard is actually on screen.
      await page.locator('main:not([inert])>iframe').waitFor();
      await page.locator('#reader-welcome').waitFor({state:'hidden'});
      await one('.pt-selected-decision .r-title').waitFor();
      assert.equal(await one('#narrative-timeline-detail').getAttribute('data-episode-id'),id);
      const address=new URL(page.url());
      assert.equal(address.searchParams.get('record'),id);
      const logo=new URL(await one('.municipalityBrand').getAttribute('href'),address);
      assert.equal(logo.searchParams.get('municipality'),address.searchParams.get('municipality'));
      assert.equal(logo.searchParams.has('record'),false);
    }
    const bookmark=new URL(example);
    const start=bookmark.searchParams.get('record');
    await go(example);
    await selected(start);
    await one('.municipalityBrand').click();
    await feed(katzrin);
    await page.goBack({waitUntil:'domcontentloaded'});
    await selected(start);
    await page.goForward({waitUntil:'domcontentloaded'});
    await feed(katzrin);
    for(const [id,title] of titles){
      for(const [key,value] of Object.entries({record:id,scope:'record:'+id,event:'record-'+id}))bookmark.searchParams.set(key,value);
      await go(bookmark.href);
      await selected(id);
      assert.equal((await one('.r-title').innerText()).trim(),title);
    }
    await one(mobile?'.layoutSectionNav [data-section=search]':'.municipalityBrand').click();
    await feed(katzrin);
    const choices=await city.locator('optgroup').first().locator('option').evaluateAll(opts=>opts.map(n=>n.value));
    assert.deepEqual(choices.sort(),[...cities.keys()].filter(c=>c!==katzrin).sort());
    console.log(engine.name(),'bookmark, Home, Back, Forward and restored records passed');
    let archiveLink, total=0;
    for(const id of [katzrin,...choices]){
      if(id!==katzrin){
        await city.selectOption(id);
        await page.waitForURL(url=>url.port==='31981'&&url.searchParams.get('municipality')===id,{waitUntil:'domcontentloaded'});
        await feed(id);
      }
      await page.locator('.rh-overview .rh-all').first().click();
      const anchors=page.locator('#rh-content>.rh-list a[href*="record="]');
      await anchors.first().waitFor();
      const more=page.locator('#rh-content>.rh-more');
      for(let i=0;i<cities.get(id).length&&await more.isVisible();i++)await more.click();
      const links=await anchors.evaluateAll(nodes=>nodes.map(a=>a.href));
      assert.deepEqual(links.map(link=>new URL(link).searchParams.get('record')).sort(),cities.get(id).sort(),id);
      assert.ok(links.every(link=>new URL(link).searchParams.get('municipality')===id));
      total+=links.length;
      if(id===choices.at(-1)){
        archiveLink=new URL(links[0]);
        await anchors.first().click();
        await selected(archiveLink.searchParams.get('record'));
        await one('.municipalityBrand').click();
        await feed(id);
      }
    }
    await city.selectOption(katzrin);
    await page.waitForURL(url=>url.port==='31982',{waitUntil:'domcontentloaded'});
    await feed(katzrin);
    archiveLink.port='31982';
    await go(archiveLink.href);
    await page.waitForURL(url=>url.port==='31981',{waitUntil:'domcontentloaded'});
    await selected(archiveLink.searchParams.get('record'));
    await go(home);
    await feed(katzrin);
    const counts=await (await get(home+'context-api/municipality-document-counts?municipality='+katzrin)).json();
    const documents=await (await get(home+'context-api/corpus?municipality='+katzrin)).json();
    assert.equal(counts.total,documents.total);
    await page.locator('#reader-home .r-coverage>summary').click();
    const info=page.locator('#reader-home .r-coverage p').filter({hasText:documents.total.toLocaleString('he-IL')});
    await info.waitFor();
    if(counts.web_pages)assert.ok((await info.innerText()).includes(counts.web_pages.toLocaleString('he-IL')+' דפי אינטרנט'));
    const corpus=page.waitForResponse(r=>r.url().startsWith(archive+'context-api/corpus?')&&new URL(r.url()).searchParams.get('live')==='1');
    await page.locator('#reader-home .r-coverage a[href*="documents=live"]').click();
    const card=one('.layoutCollectionOverview[open] .layoutDocumentLink');
    await card.waitFor();
    const result=await (await corpus).json();
    assert.ok(result.total>0);
    assert.ok((await card.getAttribute('href')).includes(result.results[0].id));
    await card.click();
    await one('#archive-viewer[open]').waitFor();
    assert.equal(await one('#archive-title').innerText(),result.results[0].title);
    const preview=one('#archive-viewer .av-scroll img:visible');
    if(['PDF','Web page','Image'].includes(result.results[0].format)){
      await preview.waitFor();
      assert.ok(await preview.evaluate(n=>n.complete&&n.naturalWidth>0));
    }else await one('#archive-viewer .av-file:visible').waitFor();
    await one('#archive-viewer .av-close').click();
    await card.waitFor();
    assert.deepEqual(errors,[]);
    console.log(engine.name(),total,'decision links in',cities.size,'cities, city bookmark and local document viewer passed');
  }finally{await browser.close();}
}
(async()=>{
  const data=await publication();
  for(const engine of [chromium,webkit])await check(engine,data);
})().catch(e=>{console.error(e);process.exitCode=1;});
