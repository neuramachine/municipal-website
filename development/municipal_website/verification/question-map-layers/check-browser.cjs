const assert = require('node:assert/strict');
const fs = require('node:fs');
const path = require('node:path');
const { chromium } = require('playwright');

const base = process.env.MUNICIPAL_SITE_URL || 'http://127.0.0.1:8769';
const output = process.env.MUNICIPAL_CHECK_OUTPUT || __dirname;
const katzrin = 'municipality-katzrin';
const moving = 'katzrin/cross-topic:moving';
const district = 'intake-kz-district12-branding';

function timeline(params, kind, id) {
  const query = new URLSearchParams({research:'1',municipality:katzrin,...params});
  return base + '/progress-timeline/?' + query + (kind ? '#' + new URLSearchParams([[kind,id]]) : '');
}

function decision(id) {
  return {view:'records',record:id,scope:'record:'+id,event:'record-'+id};
}

async function mapFrame(dashboard) {
  await dashboard.locator('#layout-govmap').scrollIntoViewIfNeeded({timeout:40000});
  return dashboard.frameLocator('#layout-govmap');
}

async function drawn(gov, camera, checked) {
  await gov.locator('body').evaluate(async (body, {camera,checked}) => {
    const win = body.ownerDocument.defaultView;
    const dash = win.parent.document;
    for (let i = 0; i < 1200; i++) {
      const s = win.municipalMapState;
      const selection = [...dash.querySelectorAll('input[data-layer-id]:checked')].map(n=>n.dataset.layerId);
      if (s?.status === 'rendered' && (!camera || s.focus.camera_key?.includes(camera)) &&
          (checked === undefined || JSON.stringify(selection) === JSON.stringify(checked)) &&
          (checked === undefined || JSON.stringify([...new Set((s.focus.shapes || []).filter(s=>s.layer).map(s=>s.layer))].sort()) === JSON.stringify([...checked].sort()))) return;
      await new Promise(resolve => setTimeout(resolve, 50));
    }
    const s=win.municipalMapState;
    throw Error('Map did not draw ' + camera + '. ' + JSON.stringify({status:s?.status,camera:s?.focus?.camera_key,
      checked:[...dash.querySelectorAll('input[data-layer-id]:checked')].map(n=>n.dataset.layerId),
      background:s?.focus?.shapes?.filter(x=>x.layer).map(x=>[x.layer,x.label_he])}));
  }, {camera,checked}, {timeout:65000});
  return gov.locator('body').evaluate(body => {
    const s=body.ownerDocument.defaultView.municipalMapState;
    return {
      shapes:(s.focus.shapes || []).map(x => ({name:x.label_he,type:x.type,layer:x.layer,links:x.reference?.links?.length})),
      aliases:s.layers, bounds:s.focus.bounds, extent:s.extent, geometryCount:s.geometries.length
    };
  });
}

async function openQuestion(page, url, camera, checked) {
  await page.goto(url, {waitUntil:'domcontentloaded'});
  const dashboard=page.frameLocator('main > iframe');
  await dashboard.locator('#pt-dialog[open]').waitFor({timeout:45000});
  const gov=await mapFrame(dashboard);
  const result=await drawn(gov,camera,checked);
  return {dashboard,gov,result};
}

async function movingStory(browser, width) {
  const page=await browser.newPage({viewport:{width,height:width<600?844:900},hasTouch:width<600,isMobile:width<600});
  try {
    const url=timeline({view:'stories',history:'research:cross-topic:katzrin/moving'}, 'question', moving);
    const {dashboard,gov,result}=await openQuestion(page,url,moving,[]);
    assert.deepEqual(result.shapes.map(s=>[s.type,s.name]), [
      ['polygon','קצרין - רובע 12'],['polygon','רובע היובל (רובע 11)'],['point','רחוב יהודייה']
    ]);
    assert.ok(result.shapes.every(s=>s.links>0));
    assert.equal(result.geometryCount,3);
    await dashboard.locator('#narrative-map').screenshot({path:path.join(output,'housing-'+width+'.png')});
    const layers=dashboard.locator('.protocolLayerMenu');
    await layers.locator('summary').click();
    const plan=layers.locator('input[data-layer-id="plans"]');
    assert.ok(await plan.isVisible(), 'Planning must remain available');
    await plan.check();
    const manual=await drawn(gov,moving,['plans']);
    const outlines=manual.shapes.filter(s=>s.layer==='plans');
    assert.ok(outlines.length>0);
    assert.ok(outlines.every(s=>!s.name.includes('תמל/ 1032')), 'The existing District 12 outline was repeated');
    for (const k of ['xmin','ymin','xmax','ymax']) {
      assert.ok(Math.abs(result.extent[k]-manual.extent[k])<1, 'The layer changed the camera on ' + k);
    }
    await plan.uncheck();
    await drawn(gov,moving,[]);
    await layers.locator('summary').click();
    await gov.getByRole('button',{name:'פרטי מקום במפה · רחוב יהודייה',exact:true}).click();
    const place=dashboard.locator('#protocol-map-object[open]');
    await place.getByRole('heading',{name:'רחוב יהודייה',exact:true}).waitFor();
    assert.ok(await place.locator('a[href*="record=intake-kz-new-high-school"]').count());
    return {width, ...result, planningOptIn:outlines.map(s=>s.name), cameraPreserved:true, sourceCardOpened:true};
  } finally {
    await page.close();
  }
}

async function brandingDecision(browser, width) {
  const page=await browser.newPage({viewport:{width,height:width<600?844:900},hasTouch:width<600,isMobile:width<600});
  try {
    await page.goto(timeline(decision(district)), {waitUntil:'domcontentloaded'});
    const dashboard=page.frameLocator('main > iframe');
    const gov=await mapFrame(dashboard);
    const initial=await drawn(gov,district,[]);
    assert.deepEqual(initial.shapes.map(s=>[s.type,s.name]), [['polygon','קצרין - רובע 12']]);
    assert.ok(initial.shapes[0].links);
    assert.equal(initial.geometryCount,1);
    await dashboard.locator('#narrative-map').screenshot({path:path.join(output,'district-12-'+width+'.png')});
    const menu=dashboard.locator('.protocolLayerMenu');
    await menu.locator('summary').click();
    const planning=menu.locator('input[data-layer-id="plans"]');
    await planning.check();
    const manual=await drawn(gov,district,['plans']);
    const extra=manual.shapes.filter(s=>s.layer==='plans');
    assert.ok(extra.some(s=>s.name.includes('220-1055144')), 'The citywide plan is available by choice');
    assert.ok(extra.every(s=>!s.name.includes('תמל/ 1032')), 'The district outline was drawn twice');
    for(const axis of ['xmin','ymin','xmax','ymax'])assert.ok(Math.abs(initial.extent[axis]-manual.extent[axis])<1);
    await planning.uncheck();
    const cleared=await drawn(gov,district,[]);
    assert.deepEqual(cleared.shapes,initial.shapes);
    return {width,initial,manual:extra.map(s=>s.name)};
  } finally {
    await page.close();
  }
}

async function otherQuestions(browser) {
  const page=await browser.newPage({viewport:{width:1365,height:900}});
  const checks={};
  try {
    const dorm='katzrin/dorms:why-halved';
    const dormMap=await openQuestion(page,timeline(decision('intake-kz-dorm-first'),'question',dorm),dorm,['plans']);
    assert.equal(dormMap.result.shapes.filter(s=>s.layer==='plans').length,1);
    assert.match(dormMap.result.shapes.find(s=>s.layer==='plans').name,/220-1200518/);
    assert.ok(dormMap.result.bounds[2]-dormMap.result.bounds[0]<500,'A wider plan hid the cited dormitory site');
    checks.dormitory=dormMap.result;
    const school='school-bus';
    const schoolMap=await openQuestion(page,timeline({},'map-question',school),school,['transport']);
    assert.ok(schoolMap.result.shapes.some(s=>s.layer==='transport'&&s.type==='point'));
    assert.equal(schoolMap.result.shapes.filter(s=>!s.layer).length,5);
    checks.schoolBus=schoolMap.result;
    const growth=await openQuestion(page,timeline({},'map-question','growth'),'growth',[]);
    assert.equal(growth.result.shapes.filter(s=>s.type==='polygon').length,2);
    checks.housingGrowth=growth.result;

    const park='intake-kz-park-finance';
    await page.goto(timeline(decision(park)), {waitUntil:'domcontentloaded'});
    const dashboard=page.frameLocator('main > iframe');
    const gov=await mapFrame(dashboard);
    const before=await drawn(gov,park,['plans']);
    const selected=dashboard.locator('input[data-layer-id]:checked');
    const decisionLayers=await selected.evaluateAll(nodes=>nodes.map(n=>n.dataset.layerId));
    assert.match(before.shapes.find(s=>s.layer==='plans').name,/220-0346916/);
    await page.evaluate(()=>{location.hash='service-question=katzrin%2Fservice-school-register';});
    await dashboard.locator('#pt-dialog[open]').waitFor();
    const during=await drawn(gov,park,[]);
    assert.deepEqual(during.shapes,before.shapes.filter(s=>!s.layer));
    await dashboard.locator('#pt-dialog .qaClose').click();
    await drawn(gov,park,decisionLayers);
    checks.noQuestionSite={decisionLayers, whileOpen:[], afterClose:decisionLayers, sourceLocations:during.shapes};

    const query=new URLSearchParams({research:'1',municipality:'municipality-afula',
      history:'research:citizen:A2', scope:'history:research:citizen:A2',view:'stories',citizen_question:'citizen:A2:q1'});
    await page.goto(base+'/progress-timeline/?'+query, {waitUntil:'domcontentloaded'});
    const legacy=page.frameLocator('main > iframe');
    const legacyMap=await mapFrame(legacy);
    await legacy.locator('input[data-layer-id="planning"]').waitFor({state:'attached'});
    await legacy.locator('input[data-layer-id="cadaster"]').waitFor({state:'attached'});
    const actual=await drawn(legacyMap,undefined,[]);
    assert.deepEqual(actual.aliases,[]);
    checks.olderFundingQuestion={city:'Afula',automaticAliases:actual.aliases,optional:['planning','cadaster']};
    return checks;
  } finally {
    await page.close();
  }
}

async function main() {
  const browser=await chromium.launch();
  try {
    const housing=[];
    const branding=[];
    for (const width of [1365,390]) {
      branding.push(await brandingDecision(browser,width));
      console.log('District 12 branding decision, viewport',width);
      housing.push(await movingStory(browser,width));
      console.log('Katzrin housing question, viewport',width);
    }
    const other=await otherQuestions(browser);
    console.log('Live GovMap checks:',Object.keys(other).join(', '));
    fs.writeFileSync(path.join(output,'browser.json'),JSON.stringify({branding,housing,other},null,2)+'\n');
  } finally {
    await browser.close();
  }
}

main().catch(error=>{console.error(error.stack);process.exitCode=1;});
