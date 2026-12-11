// Verify the resident's route from a story or a question to its decisions and sources.
const openMenuQuestion = require('../question-subjects/open-menu-question.cjs');
const {chromium} = require('playwright');
const assert = require('node:assert/strict');
const fs = require('node:fs');
const {createHash} = require('node:crypto');
const editionName = ['public-space', 'resident-followup', 'public-money', 'municipal-balances', 'schools-and-facilities', 'community-investment', 'everyday-services'].find(name => process.argv.includes('--' + name)) || 'community';
const edition = require('../../../municipal_intelligence_refresh/katzrin_narratives/' + editionName + '/edition.json');
const registry = require('../../../municipal_intelligence_refresh/katzrin_narratives/' + editionName + '/source-registry.json');
const snapshot = require('../../site/progress-timeline/reviewed.json');
const revisedStories = (edition.story_updates || []).map(update => ({
  ...snapshot.issues.find(i => i.id === update.id), ...update
}));
const stories = [...edition.issues, ...revisedStories];
const historyFor = issue => edition.decision_histories[issue] ||
  revisedStories.find(i => i.id === issue).history_stages;
const city = 'municipality-katzrin';
const base = 'http://127.0.0.1:8769/progress-timeline/';
const phone = process.argv.includes('--phone');
const result = {viewport:phone ? '430x932' : '1440x900', stories:[], decisions:[], questions:[], maps:[], graph:[]};

function route(params) {
  return base + '?' + new URLSearchParams({research:'1', municipality:city, ...params});
}
function recordUrl(record) {
  return route({view:'records', record, scope:'record:' + record, event:'record-' + record, timeline:'single'});
}

function selectedHistory(stage) {
  const history = edition.decision_histories[stage.issue];
  const records = new Map(edition.stages.filter(s => s.record).map(s => [s.id, s.record]));
  // Complete new histories have reviewed pairs for individual decision views.
  // Two contracts can share a land policy without progressing one another.
  if (!history.every(id => records.has(id))) return history;
  const related = new Set([stage.record]);
  for (const [first, second] of edition.decision_pairs) {
    if (first === stage.record) related.add(second);
    if (second === stage.record) related.add(first);
  }
  return history.filter(id => related.has(records.get(id)));
}

async function checkMap(page, frame, modal, mapId) {
  const item = edition.maps.find(m => m.id === mapId);
  await modal.getByRole('link', {name:item.title, exact:true}).click();
  await modal.getByRole('heading',{name:item.title,exact:true}).waitFor();
  assert.equal(await modal.getByRole('link',{name:'הצגה במפה',exact:true}).count(),0);
  await frame.locator('#protocol-map-info[data-resident-question]').waitFor({state:'attached'});
  await frame.locator('.pt-map-legend summary').click();
  const labels = (await frame.locator('.pt-map-legend li').allTextContents()).map(s => s.trim());
  const place = edition.geo[item.features[0]];
  assert.deepEqual(labels, [place.name]);
  const geo = page.frames().find(f => f.url().includes('govmap-focus.html'));
  const board = page.frames().find(f => f.url().includes('/municipalities/ask'));
  const expected = place.coords ? 'POINT (' + place.coords.join(' ') + ')' : 'POLYGON ((';
  const request = await geo.waitForFunction(prefix => window.communityMapMessages.find(m => {
    const shapes = m.focus?.shapes || [];
    return m.type === 'municipal-map-focus' && shapes.length === 1 && shapes[0].wkts.some(w => w.startsWith(prefix));
  }), expected).then(h => h.jsonValue());
  const status = await board.waitForFunction(id => window.communityMapMessages.find(m =>
    m.type === 'municipal-map-status' && m.requestId === id && ['rendered','fallback'].includes(m.status)),
    request.requestId, {timeout:20000}).then(h => h.jsonValue());
  assert.equal(status.status, 'rendered');
  await frame.getByRole('button', {name:'סיום תצוגת השאלה'}).click();
  result.maps.push({id:mapId, label:labels[0], geometry:place.coords ? 'point' : 'district polygon', status:status.status});
}

async function check() {
  const browser = await chromium.launch();
  try {
    const page = await browser.newPage({viewport:phone ? {width:430,height:932} : {width:1440,height:900}});
    page.setDefaultTimeout(45000);
    await page.addInitScript(() => {
      window.communityMapMessages = [];
      window.addEventListener('message', ({data}) => {
        if (['municipal-map-focus','municipal-map-status'].includes(data?.type)) window.communityMapMessages.push(data);
      });
    });
    const frame = page.frameLocator('main > iframe');
    const modal = frame.locator('#pt-dialog');
    await page.goto(recordUrl(edition.issues[0].seed), {waitUntil:'domcontentloaded'});
    for (const q of edition.questions) {
      const menu = frame.locator(q.audience === 'resident' ? '#pt-resident-questions' : '#pt-council-questions');
      await openMenuQuestion(menu, q.id);
      await modal.getByRole('heading', {name:q.title, exact:true}).waitFor();
      await frame.locator('#narrative-timeline-detail[data-episode-id="' + q.records[0] + '"]').waitFor();
      const answer = await modal.innerText();
      for (const part of q.parts) assert.ok(answer.includes(part.text), q.id + ' ' + part.basis);
      const linked = await modal.locator('.pt-decision-link').evaluateAll(nodes=>nodes.map(n=>new URL(n.href).searchParams.get('record')));
      assert.ok(q.records.every(r => linked.includes(r)));
      const copies = await modal.locator('a[href*="8794/source?"]').evaluateAll(ns => [...new Set(ns.map(n=>n.href))]);
      assert.ok(copies.length);
      for (const href of copies) assert.equal((await page.request.get(href)).status(),200);
      for (const part of q.parts.filter(p=>p.action)) {
        assert.equal(await modal.getByRole('link',{name:part.action[1],exact:true}).getAttribute('href'),
          edition.sources[part.action[0]].url);
      }
      const map = q.parts.find(p=>p.map)?.map;
      if (map) await checkMap(page, frame, modal, map); else await page.keyboard.press('Escape');
      const input = frame.locator('#ask-question');
      await input.fill(q.title);
      await frame.locator('#municipal-menu-matches [data-menu-id="'+q.id+'"]').waitFor();
      await input.press('Enter');
      await modal.getByRole('heading',{name:q.title,exact:true}).waitFor();
      await page.keyboard.press('Escape');
      result.questions.push({id:q.id,menu:q.audience,selected:q.records[0],decision_links:linked,archived_sources:copies.length,search:'opened exact answer'});
    }
    for (const s of edition.stages.filter(s=>s.record)) {
      await page.goto(recordUrl(s.record),{waitUntil:'domcontentloaded'});
      const selected = frame.locator('#narrative-timeline-detail[data-episode-id="'+s.record+'"]');
      await selected.waitFor();
      const timeline = frame.getByRole('button',{name:'ציר התקדמות',exact:true});
      const history = selectedHistory(s);
      await timeline.waitFor();
      if (history.length === 1) {
        assert.ok(await timeline.isDisabled());
        assert.equal(await timeline.getAttribute('aria-pressed'),'false');
        await frame.locator('.nTimelineEvent').first().waitFor();
      } else {
        const stages = frame.locator('.pt-rail .pt-stage');
        await stages.nth(history.length-1).waitFor();
        assert.equal(await timeline.getAttribute('aria-pressed'),'true');
        assert.deepEqual(await stages.evaluateAll(ns=>ns.map(n=>n.dataset.stage)),history);
      }
      const crop = selected.locator('button:enabled svg.nEvidenceCrop[data-loaded="true"]').first();
      await crop.click();
      const image = frame.locator('#source-snapshot-dialog[open] img:visible');
      await image.waitFor();
      // Already published pages keep their original resolution. Verify the actual
      // response bytes and decoded size, including older pages reused by a new vote.
      const opened = await image.evaluate(async n => {
        await n.decode();
        return {src:n.currentSrc, width:n.naturalWidth, height:n.naturalHeight};
      });
      const url = new URL(opened.src);
      const pageNumber = Number(url.searchParams.get('page'));
      assert.ok(s.pages.includes(pageNumber), s.record);
      const source = registry.sources.find(x => x.sha256 === edition.sources[s.source].sha);
      const expected = source.images[pageNumber];
      const response = await page.request.get(opened.src);
      assert.equal(response.status(), 200);
      const bytes = await response.body();
      assert.equal(createHash('sha256').update(bytes).digest('hex'), expected.sha256);
      assert.equal(bytes.toString('ascii', 1, 4), 'PNG');
      assert.deepEqual([opened.width, opened.height], [bytes.readUInt32BE(16), bytes.readUInt32BE(20)]);
      const reused = !expected.path.includes('/katzrin_narratives/' + editionName + '/');
      if (!reused) assert.ok(opened.width > 900 && opened.height > 1000);
      assert.ok(opened.width > 0 && opened.height > 0);
      await frame.locator('#source-snapshot-dialog').getByRole('button',{name:'סגירה'}).click();
      result.decisions.push({id:s.record,chronology:history.length,stage_ids:history,source_crop:'opened', pageNumber, source_sha256:expected.sha256, reused, width:opened.width, height:opened.height});
    }
    for (const i of stories) {
      const storyId = 'research:progress:' + i.id;
      const storyUrl = route({view:'stories',history:storyId,scope:'history:'+storyId});
      const history = historyFor(i.id);
      await page.goto(history.length === 1 ? storyUrl+'#summary='+encodeURIComponent(i.id) : storyUrl,{waitUntil:'domcontentloaded'});
      if (history.length === 1) {
        await modal.getByRole('heading',{name:i.title,exact:true}).waitFor();
        assert.ok((await modal.innerText()).includes(i.gap));
        await page.keyboard.press('Escape');
        assert.ok(await frame.getByRole('button',{name:'ציר התקדמות',exact:true}).isDisabled());
      } else {
        await frame.getByRole('heading',{name:i.title,exact:true}).first().waitFor();
        const stages = frame.locator('.pt-rail .pt-stage');
        await stages.nth(history.length-1).waitFor();
        assert.deepEqual(await stages.evaluateAll(ns=>ns.map(n=>n.dataset.stage)), history);
      }
      result.stories.push({id:storyId,title:i.title});
      const q = edition.questions.find(q=>q.id===i.lead_question);
      const graph = new URL('http://127.0.0.1:8794/');
      graph.search = new URLSearchParams({research:'1',municipality:city,view:'connections',issue:i.id,entity:q.graph_entity});
      await page.goto(graph.href);
      const source = Object.keys(q.parts[0].cites)[0];
      // The same archive can be cited under several map labels. Follow its source identity.
      await page.locator('#neighbors a[href*="entity=doc%3A'+edition.sources[source].sha+'"]').first().click();
      const card = page.locator('main .card.tint');
      await card.getByRole('link',{name:'אצל המפרסם'}).waitFor();
      const copies = await card.locator('a[href*="/source?"]').evaluateAll(ns=>ns.map(n=>n.href));
      assert.ok(copies.length);
      for (const href of copies) {
        assert.equal(new URL(href).searchParams.get('id'), edition.sources[source].sha);
        assert.equal((await page.request.get(href)).status(),200);
      }
      result.graph.push({issue:i.id,source,source_status:200,source_links:copies.length});
    }
  } finally { await browser.close(); }
}
const output = process.argv.find(s=>s.endsWith('.json'));
check().then(()=>{
  if(output) fs.writeFileSync(output,JSON.stringify(result,null,2)+'\n');
  console.log(result.viewport, result.stories.length+' stories, '+result.decisions.length+' decisions, '+result.questions.length+' questions and '+result.maps.length+' maps passed.');
}).catch(error=>{console.error(error.message, result.questions.length, result.decisions.length, result.stories.length);process.exitCode=1;});
