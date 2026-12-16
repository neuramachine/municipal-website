// Exercise the question route first, then its actual selected decision in the reader.
// Run with NODE_PATH="$(npm root -g)" node verification/map-sync/check-reader.cjs
const {chromium,webkit,request} = require('playwright');
const assert = require('node:assert/strict');
const {execFileSync} = require('node:child_process');
const path = require('node:path');
const reader = path.resolve(__dirname,'../..');

// Match actual published IDs with the source registry, even as new votes arrive.
function registry(city) {
  const sql = `
import json, sqlite3, sys
from start import inputs
database=inputs()/'development/municipal_intelligence_refresh/progress_pilot/pilot.sqlite3'
with sqlite3.connect(database.as_uri()+'?mode=ro',uri=True) as db:
    rows=db.execute('''SELECT r.id FROM records r JOIN issues i ON r.issue=i.id
        WHERE i.city=? AND r.is_decision=1 AND r.original_live=1 ORDER BY r.id''',(sys.argv[1],))
    print(json.dumps([row[0] for row in rows]))
`;
  return JSON.parse(execFileSync('python3',['-B','-c',sql,city],{cwd:reader,encoding:'utf8'}));
}
const origin='http://127.0.0.1:'+Number(process.env.MUNICIPAL_READER_PORT||31981);
const release='http://127.0.0.1:8769';
const city='municipality-katzrin';
const id='intake-kz-clalit-clinic-lease';
const question='katzrin/cross-topic:care';
const label='למי אפשר לפנות בקצרין כשצריך מרפאה, ליווי להורה מבוגר או שירות שיקום?';

async function compare(){
  const client=await request.newContext();
  async function get(host,path){
    const response=await client.get(host+path,{timeout:60000});
    assert.equal(response.status(),200,path);
    return response.json();
  }
  try{
    const path='/context-api/resident-geography?municipality='+city+'&research=1&progress_preview=1';
    const pack=await get(origin,path);
    const expected=await get(release,path);
    for(const key of new Set([...Object.keys(pack),...Object.keys(expected)])){
      assert.deepEqual(pack[key],expected[key],'Different geography field '+key);
    }
    const data=await get(origin,'/progress-timeline/reviewed.json');
    assert.deepEqual(data,await get(release,'/progress-timeline/reviewed.json'),'Different timeline editions');
    const issues=new Set(data.issues.filter(i=>i.city===city).map(i=>i.id));
    const ids=data.records.filter(r=>issues.has(r.issue)&&r.is_decision&&r.original_live).map(r=>r.id);
    const expectedIds=registry(city);
    assert.ok(expectedIds.length>0);
    assert.deepEqual(ids.sort(),expectedIds);
    assert.deepEqual(ids.sort(),Object.keys(pack.decision_places.records).sort());
    assert.equal(data.questions.find(q=>q.id===question)?.title,label);
    const items=pack.decision_places.records[id].filter(p=>p.object);
    assert.deepEqual(items.map(p=>p.site_id),['poi|POI_MID_POINT|87906']);
    console.log('Same full geography response, timeline export and',ids.length,'registered decision IDs on both ports');
  }finally{await client.dispose()}
}
async function check(engine,phone){
  const browser=await engine.launch();
  try{
    const page=await browser.newPage({viewport:phone?{width:390,height:844}:{width:1440,height:900},
      isMobile:phone,hasTouch:phone,locale:'he-IL'});
    const errors=[];
    page.on('pageerror',e=>errors.push(e.stack?.split('\n').slice(0,2).join(' ')||e.message));
    page.on('request',r=>{if(new URL(r.url()).port==='8769')errors.push('Reader requested port 8769')});
    page.on('response',r=>{if(r.url().startsWith(origin)&&r.status()>=400)errors.push(String(r.status())+' '+new URL(r.url()).pathname)});
    const url=new URL('/progress-timeline/',origin);
    url.search=new URLSearchParams({research:1,municipality:city,view:'records',scope:'record:'+id,
      event:'record-'+id,record:id,search_label:label});
    url.hash='question='+encodeURIComponent(question);
    const dash=page.frameLocator('main > iframe');
    const find=s=>dash.locator(s).first();
    const answer='dialog.pt-docked-answer[open]';
    const open=async()=>{
      await find(phone?'.r-mobile-map':'.r-open-map').click();
      await find('body.map-expanded #layout-govmap').waitFor();
      await find('#narrative-map[data-map-render="rendered"]').waitFor({timeout:65000});
    };
    await page.goto(url.href,{waitUntil:'domcontentloaded',timeout:55000});
    await find(answer+' h2').waitFor({timeout:65000});
    assert.equal(await find(answer+' h2').innerText(),label);
    await open();
    await find(phone?'.rm-open-decision':'.rm-return').click();
    assert.equal(await find(answer+' h2').innerText(),label);
    await find(answer+' .qaClose').click();
    await find('.r-title').waitFor();
    assert.match(await find('.r-title').innerText(),/כללית/);
    await open();
    const gov=page.frames().find(f=>f.url().includes('/govmap-focus.html'));
    assert.equal(new URL(gov.url()).searchParams.get('layout'),'inline');
    await gov.waitForFunction(()=>window.municipalMapState?.status==='rendered'&&
      window.municipalMapState.focus?.decision_mode==='selected',null,{timeout:45000});
    const ids=await gov.evaluate(()=>window.municipalMapState.focus.shapes.filter(s=>!s.background).flatMap(s=>s.site_ids));
    assert.deepEqual(ids,['poi|POI_MID_POINT|87906']);
    assert.equal(await find('#rag-dashboard').evaluate(n=>n.entityPlaces().selected[0].record_id),id);
    await find('.pt-map-why').click();
    assert.match(await find('.pt-map-sources[open] article h3').innerText(),/כללית/);
    console.log(engine.name(),'question, map, return, Clalit decision, one clinic marker and sources passed');
    assert.deepEqual(errors,[]);
  }finally{await browser.close()}
}
(async()=>{
  await compare();
  for(const [engine,phone] of [[chromium,false],[webkit,true]]){
    if(process.argv[2] && process.argv[2]!==engine.name())continue;
    try{await check(engine,phone)}catch(e){console.error(engine.name(),e.stack);process.exitCode=1}
  }
})().catch(e=>{console.error(e);process.exitCode=1});
