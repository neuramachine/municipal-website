// Run against the restarted local website with globally installed Playwright.
// The map frame captures the site's draw requests so every answer can be tested
// without asking the remote GovMap renderer to repaint hundreds of times.
const assert = require('node:assert/strict');
const fs = require('node:fs');
const path = require('node:path');
const { chromium } = require('playwright');

const base = process.env.MUNICIPAL_SITE_URL || 'http://127.0.0.1:8769';
const preview = 'research=1&progress_preview=1';

async function read(url) {
  const response = await fetch(base + url);
  assert.ok(response.ok, url + ' returned ' + response.status);
  return response.json();
}

function unique(rows) {
  return [...new Map(rows.map(row => [JSON.stringify([row.city, row.kind, row.id]), row])).values()];
}

function cityCases(data, packs) {
  const cases = data.questions.map(q => ({ city:q.city, kind:'question', id:q.id, title:q.title }));
  cases.push(...data.menu_questions.filter(q => q.kind !== 'dashboard-question'));
  for (const [city, pack] of packs) {
    for (const q of pack.questions || []) {
      cases.push({ city, kind:'map-question', id:q.id, title:q.title });
      for (const choice of q.choices || []) {
        cases.push({ city, kind:'map-question', id:q.id + '~' + choice.area, title:q.title });
      }
    }
    for (const q of pack.renters || []) cases.push({ city, kind:'renter-question', id:q.id, title:q.title });
  }
  return Map.groupBy(unique(cases), row => row.city);
}

function sourcesFor(row, view, pack) {
  const specific = new Set();
  for (const shape of view.focus.shapes.filter(s => !s.background)) {
    for (const site of shape.site_ids || []) {
      for (const record of view.record_ids) {
        if (!pack.local_map.record_sites[record]?.includes(site)) continue;
        for (const [layer, ids] of Object.entries(pack.local_map.decisions[record]?.specific || {})) {
          for (const id of ids) {
            if (pack.local_map.near[site]?.[layer]?.includes(id)) specific.add(id);
          }
        }
      }
    }
  }
  if (view.focus.question_layer_mode !== 'curated') return {specific, pointLayers:[]};
  const [id] = row.id.split('~');
  const mapId = row.kind === 'renter-question' ? pack.renters.find(q => q.id === id)?.related?.[0] : id;
  const supplied = pack.questions.find(q => q.id === mapId) || pack.decision_places.interest[id];
  return {specific, pointLayers:supplied?.layers || []};
}

async function runCity(page, city, rows, data, pack, savedAnswers) {
  const record = data.records.find(record => record.original_live && record.is_decision &&
    data.issues.find(issue => issue.id === record.issue)?.city === city);
  const route = new URLSearchParams({research:'1', municipality:city});
  if (record) {
    route.set('view', 'records');
    route.set('record', record.id);
    route.set('scope', 'record:' + record.id);
    route.set('event', 'record-' + record.id);
  }
  const packLoaded = page.waitForResponse(r => r.url().includes('/context-api/resident-geography?') && r.ok());
  await page.goto(base + '/progress-timeline/?' + route, {waitUntil:'domcontentloaded'});
  await packLoaded;
  const dash = page.frameLocator('main > iframe');
  await dash.locator('#pt-dialog').waitFor({state:'attached'});
  if (rows.length) {
    await page.evaluate(({ kind, id }) => { location.hash = new URLSearchParams([[kind,id]]).toString(); }, rows[0]);
    await dash.locator('#pt-dialog[open]').waitFor();
  }
  const result = await page.evaluate(async ({ rows, savedAnswers }) => {
    const doc = document.querySelector('main > iframe').contentDocument;
    const win = doc.defaultView;
    const root = doc.getElementById('rag-dashboard');
    const panel = doc.getElementById('narrative-map');
    const dialog = doc.getElementById('pt-dialog');
    const native = doc.getElementById('question-answer-dialog');
    const update = root.residentGeographyMap.update;
    let active;
    root.residentGeographyMap.update = function(story, view, unmapped) {
      active = {view, unmapped};
      return update(story, view, unmapped);
    };
    // Let the initial context reach the same ready point as an ordinary map.
    const provider = doc.getElementById('layout-govmap').contentWindow;
    const awaitMessage = async () => {
      for (let tries = 0; !provider.auditMap && tries < 200; tries++) {
        await new Promise(resolve => setTimeout(resolve, 25));
      }
      if (!provider.auditMap) throw Error('The map did not send a draw request');
    };
    await awaitMessage();
    function restore(kind, id) {
      const url = new URL(location.href);
      url.hash = new URLSearchParams([[kind,id]]).toString();
      history.replaceState(null, '', url);
      dispatchEvent(new HashChangeEvent('hashchange'));
    }
    const checked = () => [...panel.querySelectorAll('input[data-layer-id]:checked')].map(n => n.dataset.layerId);
    const found = [];
    for (const row of rows) {
      restore(row.kind, row.id);
      if (dialog.dataset.view !== row.kind) {
        await new Promise(resolve => setTimeout(resolve, 0));
        restore(row.kind, row.id);
      }
      const title = dialog.querySelector('#pt-dialog-title').textContent;
      const view = active?.view;
      const primary = view?.focus.shapes.filter(s => !s.background) || [];
      const enabled = checked();
      const options = [...panel.querySelectorAll('input[data-layer-id]')].map(n => n.dataset.layerId);
      const output = {id:row.id, kind:row.kind, title:row.title, opened:dialog.open && title === row.title,
        observedTitle:title,
        fallback:active?.unmapped?.key, checked:enabled, options, primary:primary.map(s => s.label_he)};
      if (view?.local_map) {
        const map = win.MunicipalMapFocus;
        const layers = map.localLayers(view.local_map, view.record_ids, view.focus, view.layers);
        const items = enabled.flatMap(layer => (layers.get(layer)?.objects || []).map(id => ({layer,id})));
        const displayed = map.localFocus(view.focus, view.local_map, layers, enabled, view.record_ids, view.key);
        const drawn=displayed.shapes.filter(s=>!s.background);
        // Different site identities can legitimately share one marker. Verify
        // every source, its label, geometry group and links on the actual shape.
        const group=id=>view.local_map.drawing_groups?.[id]||id;
        const retained=primary.every(s=>drawn.some(d=>{
          const same=s.wkts.join('|')===d.wkts.join('|')||
            (s.site_ids?.length&&group(s.site_ids[0])===group(d.site_ids?.[0]));
          return same&&d.label_he.includes(s.label_he)&&(s.site_ids||[]).every(k=>d.site_ids?.includes(k))&&
            (s.reference?.links||[]).every(a=>d.reference.links.some(b=>a.href===b.href));
        }));
        const ids=displayed.shapes.map(s=>group(s.background?'layer/'+s.layerObjectId:s.site_ids?.[0])||s.wkts.join('|'));
        if(new Set(ids).size!==ids.length)throw Error('Repeated drawing for '+row.id);
        Object.assign(output, {
          view:{focus:{shapes:primary.map(s => ({site_ids:s.site_ids, symbol:s.symbol})),
            question_layer_mode:view.focus.question_layer_mode}, record_ids:view.record_ids},
          items, displayed:displayed.shapes.filter(s => s.background).map(s => ({name:s.label_he, layer:s.layer})),
          consolidated:primary.length-drawn.length,
          linkedMap:view.key.includes('/answer/'),
          primaryPreserved:retained&&drawn.length<=primary.length
        });
      }
      found.push(output);
    }
    // The answer dialog for built-in questions uses the same event whether
    // reached from a menu, a decision's guiding questions, or a saved link.
    history.replaceState(null,'',location.pathname + location.search);
    dispatchEvent(new HashChangeEvent('hashchange'));
    if (savedAnswers.length) native.show();
    const guided = savedAnswers.map(q => {
      win.dispatchEvent(new win.CustomEvent('research-guidance-map', {detail:{
        city:q.municipality_id, id:q.id, title:q.question_he, broad:false, guiding:q.kind!=='dashboard-question',
        entries:q.record_ids.map(record => ({record, title:'', date:''}))
      }}));
      return {id:q.id, checked:checked(), primary:active?.view?.focus.shapes.length || 0,
        fallback:active?.unmapped?.key || null};
    });
    if (native.open) native.close();
    return {found, guided};
  }, {rows, savedAnswers});
  for (const observed of result.found) {
    const id = city + ' ' + observed.kind + ' ' + observed.id;
    assert.ok(observed.opened, 'Answer did not open for ' + id + ': ' + observed.title + ' / ' + observed.observedTitle);
    delete observed.observedTitle;
    assert.ok(observed.primary.length || observed.fallback, 'Question map was not scoped for ' + id);
    assert.ok(observed.checked.length <= 1, 'Too many automatic layers for ' + id);
    if (!observed.view) {
      assert.deepEqual(observed.checked, [], 'Inherited layers for ' + id);
      continue;
    }
    assert.ok(observed.primaryPreserved, 'Source locations lost for ' + id);
    const {specific, pointLayers} = sourcesFor(observed, observed.view, pack);
    for (const {layer, id:feature} of observed.items) {
      const object = pack.local_map.objects[feature];
      assert.ok(specific.has(feature) || pointLayers.includes(layer) && object.geometry.type === 'point',
        'Automatic overlay without direct question evidence: ' + id + ' ' + object.name);
    }
    if (observed.checked.length) assert.ok(observed.displayed.length, 'Checked layer is empty: ' + id);
    delete observed.view;
  }
  for (const q of result.guided) {
    assert.ok(q.primary || q.fallback, 'Unscoped saved answer: ' + q.id);
    if (!q.primary) assert.deepEqual(q.checked, [], 'Inherited layers for saved answer ' + q.id);
  }
  return result;
}

async function main() {
  const [data, collection, answers] = await Promise.all([
    read('/progress-timeline/reviewed.json'),
    read('/municipalities/api/presentation?' + preview),
    read('/question-answers.json?' + preview)
  ]);
  const cities = collection.municipalities.map(city => city.id);
  const packs = new Map();
  for (let start = 0; start < cities.length; start += 8) {
    await Promise.all(cities.slice(start, start + 8).map(async city => {
      const pack = await read('/context-api/resident-geography?' + preview + '&municipality=' + encodeURIComponent(city));
      if (pack && Object.keys(pack).length) packs.set(city, pack);
    }));
  }
  const cases = cityCases(data, packs);
  const dashboard = data.menu_questions.filter(q => q.kind === 'dashboard-question').map(q => ({
    id:q.id, municipality_id:q.city, question_he:q.title, record_ids:q.records, kind:q.kind
  }));
  const guided = Map.groupBy([...answers.questions, ...dashboard], q => q.municipality_id);
  const browser = await chromium.launch();
  const results = [];
  try {
    const page = await browser.newPage({viewport:{width:1365,height:900}});
    const errors = [];
    page.on('pageerror', error => errors.push(error.message));
    await page.route(url => url.pathname === '/govmap-focus.html', route => route.fulfill({
      contentType:'text/html',
      body:`<script>
        addEventListener('message', event => {
          if (event.origin !== location.origin || event.data?.type !== 'municipal-map-focus') return;
          window.auditMap = event.data;
          parent.postMessage({type:'municipal-map-status', requestId:event.data.requestId,
            status:'rendered', provider:'govmap'}, location.origin);
        });
        parent.postMessage({type:'municipal-map-status', status:'ready'}, location.origin);
      </script>`
    }));
    const scope = new Set([...cases.keys(), ...guided.keys()]);
    for (const city of scope) {
      if (process.env.MUNICIPAL_AUDIT_CITY && process.env.MUNICIPAL_AUDIT_CITY !== city) continue;
      const result = await runCity(page, city, cases.get(city) || [], data, packs.get(city), guided.get(city) || []);
      assert.deepEqual(errors, [], 'Browser errors for ' + city);
      results.push({city, ...result});
      console.log(city, result.found.length, 'answer routes,', result.guided.length, 'saved-answer cases,',
        result.found.filter(q=>q.linkedMap).length,'linked maps,',
        result.found.filter(q=>q.consolidated>0).length,'answers with merged drawings');
    }
  } finally {
    await browser.close();
  }
  const legacy=collection.citizen_questions.map(q => ({
    id:q.id, city:q.municipality_id, route:q.route, optional_layers:q.layer_ids
  }));
  const counts={
    municipalitySelections:cities.length, withGeographyPack:[...packs.keys()],
    answerRoutes:results.reduce((sum,row)=>sum+row.found.length,0),
    savedAnswerCases:results.reduce((sum,row)=>sum+row.guided.length,0),
    legacyCatalogue:legacy.length, legacyWithSuggestedLayers:legacy.filter(q=>q.optional_layers.length).length
  };
  if (!process.env.MUNICIPAL_AUDIT_CITY) {
    fs.writeFileSync(path.join(__dirname,'catalogue.json'),JSON.stringify({counts, results, legacy},null,2)+'\n');
  }
  console.log(JSON.stringify(counts));
}

main().catch(error=>{console.error(error.stack);process.exitCode=1;});
