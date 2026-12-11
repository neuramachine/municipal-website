// Exercise the resident's actual menu, search, decision reader, source panel and GovMap.
const openMenuQuestion = require('../question-subjects/open-menu-question.cjs');
const {chromium} = require('playwright');
const assert = require('node:assert/strict');
const fs = require('node:fs');
const path = require('node:path');
const city = 'municipality-katzrin';
const edition = require('../../../municipal_intelligence_refresh/katzrin_narratives/services/edition.json');
// The municipal-balances edition added the May lighting-contract decision.
const lightingStages = require('../../../municipal_intelligence_refresh/katzrin_narratives/municipal-balances/edition.json')
  .decision_histories['katzrin/street-lighting'];
const current = 'intake-kz-tender-lighting-disqualification';
const url = (id) => 'http://127.0.0.1:8769/progress-timeline/?' + new URLSearchParams({
  research:'1', municipality:city, view:'records', record:id, scope:'record:'+id, event:'record-'+id, timeline:'single'
});
const phone = process.argv.includes('--phone');
async function openMap(page, frame, modal, q, mapId) {
  const item = edition.maps.find(row => row.id === mapId);
  await modal.getByRole('link',{name:item.title,exact:true}).click();
  await modal.getByRole('heading',{name:item.title,exact:true}).waitFor();
  assert.equal(await modal.getByRole('link',{name:'הצגה במפה',exact:true}).count(),0);
  await frame.locator('#protocol-map-info[data-resident-question]').waitFor({state:'attached'});
  await frame.locator('.pt-map-legend summary').click();
  const labels = await frame.locator('.pt-map-legend li').allTextContents();
  const selected = item.features.map(key => edition.geo[key]);
  const legendLabels=selected.map(row => row.name).sort();
  assert.deepEqual(labels.map(value=>value.trim()).sort(),legendLabels);
  const dashboard = page.frames().find(f=>f.url().includes('/municipalities/ask'));
  const geo = page.frames().find(f=>f.url().includes('govmap-focus.html'));
  const expected = selected.map(row=>'POINT ('+row.coords.join(' ')+')');
  const request = await geo.waitForFunction(expected => window.serviceMapMessages.find(m=>{
    const shapes = m.focus?.shapes || [];
    return shapes.length === expected.length && expected.every(w=>shapes.some(s=>s.wkts.includes(w)));
  }),expected,{timeout:15000}).then(h=>h.jsonValue());
  const status = await dashboard.waitForFunction(id=>window.serviceMapMessages.find(m=>m.type==='municipal-map-status' &&
    m.requestId===id && ['rendered','fallback'].includes(m.status)),request.requestId,{timeout:18000}).then(h=>h.jsonValue());
  assert.equal(status.status,'rendered',q.id);
  if(expected.length>1)assert.equal(new Set(request.focus.shapes.map(s=>s.color)).size,expected.length);
  await frame.getByRole('button',{name:'סיום תצוגת השאלה'}).click();
  return {map:mapId, labels, govmap:status.status, geometries:expected};
}
async function check(data) {
  const browser = await chromium.launch();
  const page = await browser.newPage({viewport:phone?{width:430,height:932}:{width:1440,height:900}});
  page.setDefaultTimeout(20000);
  await page.addInitScript(()=>{
    window.serviceMapMessages=[];
    window.addEventListener('message',({data})=>{
      if (['municipal-map-focus','municipal-map-status'].includes(data?.type))window.serviceMapMessages.push(data);
    });
  });
  const frame=page.frameLocator('main > iframe');
  const modal=frame.locator('#pt-dialog');
  try {
    await page.goto(url(current),{waitUntil:'domcontentloaded'});
    for(const q of edition.questions) {
      const panel=frame.locator(q.audience==='resident'?'#pt-resident-questions':'#pt-council-questions');
      await openMenuQuestion(panel, q.id);
      await modal.getByRole('heading',{name:q.title,exact:true}).waitFor();
      const selected=q.records[0];
      await frame.locator('#narrative-timeline-detail[data-episode-id="'+selected+'"]').waitFor();
      const text=await modal.innerText();
      for(const part of q.parts) assert.ok(text.includes(part.text),part.basis);
      const links=await modal.locator('.pt-decision-link').evaluateAll(nodes=>nodes.map(n=>new URL(n.href).searchParams.get('record')));
      assert.ok(q.records.every(id=>links.includes(id)),q.id);
      const graphLink=modal.getByRole('link',{name:'המקורות והקשרים בגרף',exact:true});
      assert.equal(new URL(await graphLink.getAttribute('href')).searchParams.get('entity'),q.graph_entity);
      const copies=await modal.locator('a[href*="8794/source?"]').evaluateAll(nodes=>[...new Set(nodes.map(n=>n.href))]);
      assert.ok(copies.length>=2,q.id);
      for(const href of copies)assert.equal((await page.request.get(href)).status(),200,href);
      for(const part of q.parts.filter(p=>p.action)) {
        const a=modal.getByRole('link',{name:part.action[1],exact:true});
        await a.waitFor();
        assert.equal(new URL(await a.getAttribute('href')).protocol,'https:');
      }
      const result={id:q.id,menu:q.audience,selected,decision_links:links,copies_checked:copies.length};
      const map=q.parts.find(p=>p.map)?.map;
      if(map)Object.assign(result,await openMap(page,frame,modal,q,map));
      else await page.keyboard.press('Escape');
      const input=frame.locator('#ask-question');
      await input.fill(q.title);
      await frame.locator('#municipal-menu-matches [data-menu-id="'+q.id+'"]').waitFor();
      await input.press('Enter');
      await modal.getByRole('heading',{name:q.title,exact:true}).waitFor();
      await page.keyboard.press('Escape');
      result.search='opened exact answer';
      data.questions.push(result);
    }
    for(const [record,expected] of Object.entries({
      'intake-kz-sports-centre-reissue':2,'intake-kz-sports-centre-cancellation':2,'intake-kz-eitan-shop-reissue':1,
      [current]:lightingStages.length,'intake-kz-rehab-planning':2})) {
      await page.goto(url(record),{waitUntil:'domcontentloaded'});
      const progress=frame.getByRole('button',{name:'ציר התקדמות',exact:true});
      await progress.waitFor();
      const read=frame.locator('#narrative-timeline-detail[data-episode-id="'+record+'"]');
      await read.waitFor();
      const state={id:record, expected};
      if(expected===1) {
        assert.ok(await progress.isDisabled());
        const selected = frame.getByRole('button',{name:'ההחלטה שנבחרה',exact:true});
        assert.equal(await selected.getAttribute('aria-pressed'),'true');
        assert.ok(await frame.locator('#narrative-timeline').isVisible());
        state.mode='selected decision';
      } else {
        const stages=frame.locator('.pt-rail .pt-stage');
        assert.ok(await progress.isEnabled());
        assert.equal(await progress.getAttribute('aria-pressed'),'true');
        await stages.nth(expected-1).waitFor();
        state.stages=await stages.evaluateAll(ns=>ns.map(n=>n.dataset.stage));
        assert.equal(state.stages.length,expected);
        const issue=edition.stages.find(s=>s.record===record)?.issue;
        if(record===current)assert.deepEqual(state.stages,lightingStages);
        else if(issue)assert.deepEqual(state.stages,edition.decision_histories[issue]);
      }
      if(edition.stages.some(s=>s.record===record)) {
        const crop=read.locator('button:enabled svg.nEvidenceCrop[data-loaded="true"]').first();
        await crop.waitFor();await crop.click();
        const image=frame.locator('#source-snapshot-dialog[open] img:visible');await image.waitFor();
        assert.ok(await image.evaluate(n=>n.naturalWidth>900 && n.naturalHeight>1000));
        await frame.locator('#source-snapshot-dialog').getByRole('button',{name:'סגירה'}).click();
        state.crop_opens_original_page=true;
      }
      data.decisions.push(state);
    }
    const graph=new URL('http://127.0.0.1:8794/');
    const shop=edition.questions.find(q=>q.id.endsWith(':small-business'));
    graph.search=new URLSearchParams({research:'1',municipality:city,view:'connections',issue:shop.issue,entity:'q:'+shop.id});
    await page.goto(graph.href);
    const terms=edition.sources['shop-qa'];
    await page.locator('#neighbors').getByRole('link',{name:terms.title}).click();
    const sourceCard=page.locator('main .card.tint');
    await sourceCard.getByRole('link',{name:'אצל המפרסם'}).waitFor();
    const archived=sourceCard.locator('a[href*="/source?"]');
    const copyUrl=new URL(await archived.getAttribute('href'),page.url());
    assert.equal((await page.request.get(copyUrl.href)).status(),200);
    const reference=new URL(await sourceCard.getByRole('link',{name:'אצל המפרסם'}).getAttribute('href'));
    assert.equal(reference.hostname,'katsrin.com');
    data.graph={from_question:shop.id,document:terms.title,publisher:reference.href,archive_status:200};
    const unlinked='katzrin/trade:errands';
    graph.searchParams.set('entity','q:'+unlinked);
    await page.goto(graph.href);
    await page.locator('.card.tint .question').click();
    await page.locator('#answer[open]').waitFor();
    assert.equal(new URL(page.url()).searchParams.get('record'),null);
    assert.equal(await page.locator('#answer .decision-link').count(),0);
    data.graph.standalone_question=unlinked;
  } finally { await browser.close(); }
}
const results={viewport:phone?'430x932':'1440x900',questions:[],decisions:[]};
const dest=process.argv.find(s=>s.endsWith('.json'));
check(results).then(()=>{if(dest)fs.writeFileSync(path.resolve(dest),JSON.stringify(results,null,2)+'\n');
  console.log(results.viewport, results.questions.length+' answers and '+results.decisions.length+' decision views passed.');
}).catch(err=>{console.error(err,results.questions.map(r=>r.id),results.decisions.map(r=>r.id));process.exitCode=1;});
