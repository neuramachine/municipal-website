// Exercise the local Reader against its served edition, without an AI service.
const assert=require('node:assert/strict');
const {execFileSync}=require('node:child_process');
const path=require('node:path');
const {chromium,webkit}=require(path.join(execFileSync('npm',['root','-g'],{encoding:'utf8'}).trim(),'playwright'));
const {home}=require('./reader-url.cjs');
const city='municipality-katzrin';
const start=home+'progress-timeline/';
const route=start+'?municipality='+city+'&view=records';
const decision=id=>route+'&scope=record:'+id+'&event=record-'+id+'&record='+id;
const parking='katzrin/cross-topic:parking-nahalim';
const carparks='kz-d12-two-carparks';
const parcel='kz-parcel-201092-78';
const readIds=links=>links.evaluateAll(nodes=>nodes.map(a=>a.dataset.decisionTarget));

// Compare both directions of the index with the edition's explicit lists.
// One neighborhood choice must not acquire another choice's map features.
async function checkIndex(p,geo){
  const result=await p.evaluate(async ({city,parcel})=>{
    const {readerMaps}=await import('/progress-timeline/question-header.js');
    const root=document.querySelector('main > iframe').contentDocument.querySelector('#rag-dashboard');
    const pack=root.readerGeography(),index=readerMaps(pack,city);
    const pairs=map=>[...map].flatMap(([key,rows])=>rows.map(row=>[key,row.id]));
    const rows=[...new Set(index.byId.values())];
    const markers=rows.flatMap(q=>[...q.markers].flatMap(([site,ids])=>ids.map(id=>[q.id,site,id])));
    return {records:pairs(index.byRecord),features:pairs(index.byFeature),markers,
      wrongCity:readerMaps(pack,city+'-other')===null,
      prefix:index.search('גוש 201092 חלקה 7').some(h=>h.row.features.includes(parcel))};
  },{city,parcel});
  assert.ok(result.wrongCity&&!result.prefix);
  const records=[],features=[];
  for(const q of geo.questions){
    if(q.outside_local_map||q.awaiting_source_review)continue;
    for(const item of q.choices||[q]){
      if(item.outside_local_map||!item.features?.length)continue;
      const id=item.area?q.id+'~'+item.area:q.id;
      for(const key of item.features)features.push([key,id]);
      for(const d of q.decisions||[])records.push([d.id||d,id]);
    }
  }
  assert.deepEqual(result.features.sort(),features.sort());
  assert.deepEqual(result.records.sort(),records.sort());
  const places=geo.decision_places;
  for(const [map,site,id] of result.markers){
    assert.ok(records.some(([r,m])=>r===id&&m===map)&&features.some(([f,m])=>f===site&&m===map));
    assert.ok(places.records[id].some(p=>!p.orientation_only&&!p.fallback&&!p.context_for&&p.object&&
      JSON.stringify(places.objects[p.object].geometry.wkts)===JSON.stringify(geo.features[site].geometry.wkts)));
  }
  console.log(city,'map views',new Set(features.map(pair=>pair[1])).size,'decision links',records.length,
    'marker links',result.markers.length,'in',new Set(result.markers.map(pair=>pair[0])).size,'maps');
}

async function check(engine,mobile){
  const browser=await engine.launch();
  try{
    const p=await browser.newPage({locale:'he-IL',isMobile:mobile,hasTouch:mobile,
      viewport:mobile?{width:390,height:844}:{width:1390,height:930}});
    p.setDefaultTimeout(15000);
    const frame=p.frameLocator('main > iframe'), find=s=>frame.locator(s).first();
    const go=url=>p.goto(url,{waitUntil:'domcontentloaded'});
    const errors=[];
    p.on('pageerror',e=>errors.push(e.stack?.split('\n').slice(0,3).join('\n')||e.message));
    await p.route('**/context-api/ask',r=>r.fulfill({status:504,body:''}));
    await p.route('**/context-api/search-suggestions',r=>r.fulfill({json:{results:[]}}));
    const get=async url=>(await p.request.get(url)).json();
    const data=await get(start+'reviewed.json');
    const geo=await get(home+'context-api/resident-geography?municipality='+city+'&research=1&progress_preview=1');
    const question=id=>geo.questions.find(q=>q.id===id);
    // This history includes a point inside a plan. It must work when
    // opening a bookmark before the home page has loaded its map tools.
    const dorm='intake-kz-dorm-revision';
    await go(decision(dorm));
    await find('.pt-selected-decision[data-places-ready]').waitFor();
    const dormMaps=await frame.locator('#pt-record-guidance [data-menu-kind=map-question]')
      .evaluateAll(nodes=>nodes.map(a=>a.dataset.menuId).sort());
    assert.deepEqual(dormMaps,geo.questions.filter(q=>q.decisions?.some(d=>(d.id||d)===dorm)).map(q=>q.id).sort());
    console.log(engine.name(),dorm,'direct link',dormMaps);
    const story=data.questions.find(q=>q.id===parking);
    const source=question(carparks);
    // A five-place comparison cites only two votes. Check their actual
    // saved boundaries independently of the site's two different id systems.
    const expected=source.features.map(site=>source.decisions.filter(id=>
      geo.decision_places.records[id].some(m=>m.object&&
        JSON.stringify(geo.decision_places.objects[m.object].geometry.wkts)===JSON.stringify(geo.features[site].geometry.wkts))));
    assert.equal(expected.filter(ids=>ids.length).length,2);
    await go(route+'#question='+encodeURIComponent(parking));
    const dialog=find('#pt-dialog[open]');
    const parkingLink=dialog.locator('a[href*="map-question='+carparks+'"]');
    await parkingLink.waitFor();
    assert.equal(await dialog.locator('.rq-answer-connections').count(),0);
    assert.deepEqual([...new Set(await readIds(dialog.locator('a[data-decision-target]')))],story.records);
    assert.equal(await dialog.locator('.pt-details-button').isVisible(),false);
    await find('.pt-selected-decision[data-places-ready]').waitFor({state:'attached'});
    if(!mobile)await checkIndex(p,geo);
    // Exercise the same Reader adapter on both routes even when external
    // map tiles are unavailable. Never overwrite the provider references.
    const markers=async automatic=>find('#rag-dashboard').evaluate((root,{city,source,parking,automatic})=>{
      const pack=root.readerGeography();
      const shapes=source.features.map(key=>({...pack.features[key].geometry,site_ids:[key],
        reference:{evidence:true,links:[{href:'https://example.org/'}]}}));
      const view=root.readerMapLinks({city,key:city+'/'+source.id+'/'+(automatic?'/answer/'+parking:''),
        focus:{question_layer_mode:automatic?'evidence':'curated',shapes}});
      if(shapes.some(s=>s.reference.links.length!==1))throw Error('provider links changed');
      return view.focus.shapes.map(s=>s.reference.links.map(l=>new URL(l.href).searchParams.get('record')).filter(Boolean));
    },{city,source,parking,automatic});
    assert.deepEqual(await markers(true),expected);
    await parkingLink.click();
    await find('#pt-dialog[data-view=map-question][open]').waitFor();
    assert.deepEqual(await markers(false),expected);
    assert.deepEqual(await dialog.locator('.rq-marker').evaluateAll(ns=>ns.map(n=>n.previousElementSibling.dataset.decisionTarget)),source.decisions);
    await dialog.locator('.qaClose').click();
    await dialog.locator('a[href*="map-question='+carparks+'"]:focus').waitFor();
    console.log(engine.name(),story.title,source.features,expected);

    await go(start);
    await p.locator('.rh-row').first().waitFor();
    const query='גוש 201092 חלקה 78';
    await p.locator('#rh-query').fill(query);
    await p.locator('#rh-query').press('Enter');
    const results=p.locator('.rh-map-results');
    await results.locator('summary').waitFor();
    if(!await results.evaluate(s=>s.open))await results.locator('summary').click();
    const maps=geo.questions.filter(q=>q.features?.includes(parcel)).map(q=>q.id).sort();
    const ids=links=>links.evaluateAll(ns=>ns.map(a=>new URLSearchParams(a.hash.slice(1)).get('map-question')).sort());
    assert.deepEqual(await ids(results.locator('a')),maps);
    await results.locator('a[href*="kz-714-shed"]').click();
    await dialog.locator('.rq-place-focus').first().waitFor();
    assert.equal(new URLSearchParams(new URL(p.url()).hash.slice(1)).get('place'),parcel);
    await dialog.locator('.rq-place-questions summary').click();
    assert.deepEqual(await ids(dialog.locator('.rq-place-questions a')),maps.filter(k=>k!=='kz-714-shed'));
    assert.deepEqual(await readIds(dialog.locator('a[data-decision-target]')),question('kz-714-shed').decisions);
    console.log(engine.name(),query,maps);

    // Following a non-default choice should open that neighborhood directly.
    const comparison=geo.questions.find(q=>q.choices?.length>1);
    const area=comparison.choices[1];
    await go(start);
    await p.locator('.rh-row').first().waitFor();
    await p.locator('#rh-query').fill(area.name);
    await p.locator('#rh-query').press('Enter');
    await results.locator('summary').waitFor();
    if(!await results.evaluate(s=>s.open))await results.locator('summary').click();
    await results.locator('a').filter({hasText:area.name+' · '+comparison.title}).first().click();
    assert.equal(await dialog.locator('.pt-area-choice select').inputValue(),area.area);
    assert.equal(await dialog.locator('.pt-comparison-result').innerText(),area.text);
    console.log(engine.name(),area.name,area.area);

    const record='intake-kz-noam-mobile';
    await go(decision(record));
    const ready=find('.pt-selected-decision[data-places-ready]');
    await ready.waitFor();
    assert.equal(await ready.locator('.rq-connections,.rq-shared-places').count(),0);
    const presentation=await get(home+'api/presentation?research=1&progress_preview=1');
    const direct=presentation.resident_decision_context[record].links;
    const tab=find('button.r-related');
    assert.equal(Number(await tab.getAttribute('data-related-count')),direct.length);
    await tab.click();
    const context=find('.pt-bar summary[aria-label="הקשר בין ההחלטות ומסמכי מקור"]');
    await context.click();
    // The details toggle event renders this content after the click.
    await context.locator('..').getByText(direct[0].reason_he,{exact:false}).first().waitFor();
    const text=await context.locator('..').innerText();
    for(const link of direct)assert.ok(text.includes(link.reason_he)&&text.includes(link.limit_he));
    await go(decision(record));
    await ready.waitFor();
    await find('.r-mobile-map:visible,.r-open-map:visible').click();
    await find('.pt-decision-map[data-mode=selected] .pt-map-why').click();
    const places=find('.pt-map-sources[open] .rq-shared-places');
    await places.locator('summary').click();
    const shared=await readIds(places.locator('a'));
    const valid=m=>m.object&&!m.orientation_only&&!m.context_for&&!m.fallback;
    const obj=geo.decision_places.records[record].find(valid).object;
    const others=Object.keys(geo.decision_places.records).filter(id=>id!==record&&
      !direct.some(edge=>edge.other===id)&&geo.decision_places.records[id].some(m=>valid(m)&&m.object===obj));
    assert.deepEqual([...shared].sort(),others.sort());
    await places.locator('a').first().click();
    await find('#narrative-timeline-detail[data-episode-id="'+shared[0]+'"]').waitFor({state:'attached'});
    assert.equal(await frame.locator('body.map-expanded,.pt-map-sources[open]').count(),0);
    await go(decision(record));
    await ready.waitFor();
    const menu=find('#pt-record-guidance');
    await menu.locator('summary').click();
    await menu.locator('a[data-menu-kind=comparison-question]').click();
    await find('#pt-dialog[data-view=comparison-question][open]').waitFor();
    console.log(engine.name(),record,'linked',direct.map(l=>l.other),'separate shared places',shared.length);

    const lot='intake-kz-planning-5744-3-2023',feature='kz-district12-lot-504';
    await go(decision(lot));
    await ready.waitFor();
    await menu.locator('summary').click();
    const questions=data.questions.filter(q=>q.records.includes(lot));
    const lotMaps=geo.questions.filter(q=>q.decisions?.some(d=>(d.id||d)===lot)&&q.features.includes(feature));
    const paired=lotMaps.filter(m=>questions.some(q=>q.title===m.title&&q.parts.some(a=>a.map_question?.id===m.id)));
    assert.ok(paired.length);
    assert.equal(await menu.locator('.rq-menu-count').innerText(),String(questions.length+lotMaps.length-paired.length));
    for(const m of paired){
      const row=menu.locator('li:has(a[data-menu-id="'+m.id+'"])');
      assert.equal(await row.locator('[data-menu-kind=question]').innerText(),m.title);
      assert.equal(await row.locator('.rq-map-action').innerText(),'מפה');
    }
    await menu.locator('.rq-map-questions').click();
    await menu.locator('input').fill('50');
    assert.equal(await menu.locator('a:visible').count(),0);
    await menu.locator('input').fill('504');
    const matches=menu.locator('a[data-menu-kind=map-question]:visible');
    assert.deepEqual(await ids(matches),lotMaps.map(q=>q.id).sort());
    assert.ok(await matches.evaluateAll((ns,key)=>ns.every(a=>new URLSearchParams(a.hash.slice(1)).get('place')===key),feature));
    await menu.locator('a[data-menu-id="'+paired[0].id+'"]').click();
    await dialog.locator('.rq-place-focus').first().waitFor();
    assert.ok((await dialog.innerText()).includes(geo.features[feature].name_he));
    await dialog.locator('.rq-all-places').click();
    await dialog.locator('.rq-place-focus').first().waitFor({state:'detached'});
    assert.equal(new URLSearchParams(new URL(p.url()).hash.slice(1)).get('place'),null);
    await dialog.locator('.qaClose').click();
    await dialog.locator('.rq-all-places:focus').waitFor();
    await dialog.locator('.qaClose').click();
    await menu.locator('summary:focus').waitFor();
    console.log(engine.name(),lot,'504',lotMaps.length,'maps, shared question rows',paired.length);

    // A late geography response must not steal keyboard focus or clear
    // typed text. Refresh the set of questions after this menu closes.
    let release;
    const gate=new Promise(resolve=>{release=resolve;});
    await p.route('**/context-api/resident-geography*',async r=>{await gate;await r.fulfill({json:geo});});
    const budget='intake-kz-operating-budget-2026';
    await go(decision(budget));
    await menu.locator('summary').click();
    const input=menu.locator('input');
    await input.fill('2026');
    assert.equal(await menu.locator('a[data-menu-kind=map-question]').count(),0);
    release();
    await ready.waitFor();
    assert.equal(await input.inputValue(),'2026');
    assert.ok(await input.evaluate(n=>n.ownerDocument.activeElement===n));
    await menu.locator('.rq-menu-close').click();
    await menu.locator('.rq-map-questions').waitFor({state:'attached'});
    await menu.locator('summary').click();
    await menu.locator('.rq-map-questions').click();
    const visible=await menu.locator('a:visible').evaluateAll(ns=>ns.map(a=>a.dataset.menuId).sort());
    assert.deepEqual(visible,geo.questions.filter(q=>q.decisions?.some(d=>(d.id||d)===budget)).map(q=>q.id).sort());
    assert.deepEqual(errors,[]);
    console.log(engine.name(),budget,'delayed map menu',visible);
  }finally{await browser.close();}
}
(async()=>{await check(chromium,false);await check(webkit,true);})().catch(e=>{console.error(e);process.exitCode=1;});
