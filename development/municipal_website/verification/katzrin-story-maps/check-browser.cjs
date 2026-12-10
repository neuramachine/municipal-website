// Run against the real research page and provider. No intercepted map requests.
const assert=require('node:assert/strict');
const fs=require('node:fs');
const path=require('node:path');
const {chromium}=require('playwright');
const openMenuQuestion=require('../question-subjects/open-menu-question.cjs');
const data=require('../../site/progress-timeline/reviewed.json');
const city='municipality-katzrin', base='http://127.0.0.1:8769/progress-timeline/';
const phone=process.argv.includes('--phone'), width=phone?390:1440;
const folder=process.argv.find(s=>s.startsWith('--output='))?.slice(9);
const recordUrl=id=>base+'?'+new URLSearchParams({research:'1',municipality:city,view:'records',
  record:id,event:'record-'+id,scope:'record:'+id});
const stories=data.menu_questions.filter(q=>q.city===city && q.detail.cross_topic_story);
const questions=new Map(data.questions.map(q=>[q.id,q]));
const records=new Map(data.records.map(r=>[r.id,r]));

async function run(){
  const browser=await chromium.launch();
  const receipt={width,stories:[],checks:[]};
  try{
    const page=await browser.newPage({viewport:{width,height:phone?844:960}});
    page.setDefaultTimeout(30000);
    const pack=(await (await page.request.get('http://127.0.0.1:8769/context-api/resident-geography?research=1&progress_preview=1&municipality='+city)).json()).decision_places;
    const frame=page.frameLocator('main > iframe'), modal=frame.locator('#pt-dialog'), bar=frame.locator('.pt-evidence-map-tools');
    const object=frame.locator('#protocol-map-object');
    async function hash(kind,id){await page.evaluate(([k,v])=>{location.hash=new URLSearchParams([[k,v]]).toString();},[kind,id]);}
    async function ready(q,background=0){
      const geo=page.frames().find(f=>f.url().includes('govmap-focus.html'));
      assert(geo);
      await geo.waitForFunction(([id,n])=>{
        const s=window.municipalMapState;
        return s?.status==='rendered' && s.focus?.camera_key?.split('~').includes(id) &&
          s.focus.shapes.filter(x=>x.background).length===n &&
          s.geometries.length===s.focus.shapes.reduce((a,x)=>a+x.wkts.length,0);
      },[q,background],{timeout:75000});
      return geo;
    }
    async function shot(node,name){
      if(!folder)return;
      await node.scrollIntoViewIfNeeded();
      // The SDK confirms its overlays before the basemap finishes replacing its zoom tiles.
      await page.waitForLoadState('networkidle',{timeout:6000}).catch(()=>{});
      let prior=await node.screenshot();
      for(let attempt=0;attempt<4;attempt++){
        await new Promise(resolve=>setTimeout(resolve,650));
        const next=await node.screenshot();
        if(next.equals(prior))break;
        prior=next;
      }
      fs.writeFileSync(path.join(folder,name),prior);
    }
    function header(audience){return frame.locator(audience==='resident'?'#pt-resident-questions':'#pt-council-questions');}
    await page.goto(recordUrl('intake-kz-daliyot-budget-cancellation'),{waitUntil:'domcontentloaded'});
    // Enter from the story directory, then use the resident and decision menus independently.
    await frame.getByRole('link',{name:'סיפורי רוחב ('+stories.length+')',exact:true}).click();
    const moving=stories.find(s=>s.id.endsWith(':moving'));
    await modal.getByRole('link',{name:moving.title,exact:true}).click();
    for(const item of [moving,...stories.filter(s=>s!==moving)]){
      await hash('question',item.id);
      await modal.getByRole('heading',{name:item.title,exact:true}).waitFor();
      const q=questions.get(item.id), cites=new Set(q.parts.flatMap(p=>p.refs));
      const ids=q.records.filter(id=>cites.has(records.get(id).milestone));
      const visible=ids.filter(id=>pack.records[id]?.length);
      const expected=new Set(visible.flatMap(id=>pack.records[id].map(p=>p.object)));
      const action=modal.getByRole('link',{name:'המקומות בסיפור על המפה',exact:true});
      if(!visible.length){
        await modal.getByText('להחלטות המקושרות לסיפור אין מקום מסוים',{exact:false}).waitFor();
        assert.equal(await action.count(),0);
        assert.equal(await bar.isVisible(),false);
        receipt.stories.push({id:item.id,decisions:ids.length,mapped:0});
        continue;
      }
      await action.click();
      const geo=await ready(item.id);
      const drawn=await geo.evaluate(()=>window.municipalMapState.focus.shapes.map(s=>s.style_key));
      assert.deepEqual(new Set(drawn),expected);
      assert.deepEqual(await geo.evaluate(()=>window.municipalMapState.layers),[]);
      receipt.stories.push({id:item.id,decisions:ids.length,mapped:visible.length,unique:drawn.length,provider:'GovMap'});
      if(item===moving){
        await shot(frame.locator('#narrative-map'),'housing-map-'+width+'.png');
        const point=geo.locator('#map-point-targets button').first();
        await point.click();
        await object.getByRole('heading',{name:'רחוב יהודייה',exact:true}).waitFor();
        assert.equal(await object.locator('iframe').count(),0);
        assert((await object.getByText('הדיון על התיכון החדש',{exact:false}).innerText()).length>15);
        assert((await object.locator('a[href*="record=intake-kz-new-high-school"]').count())===1);
        await object.getByRole('button').click();
        const referenceId=pack.records['intake-kz-new-high-school'][0].object;
        const nearby=pack.objects[referenceId].stops;
        assert(nearby.length>0);
        await bar.locator('input[data-context="transit"]').check();
        await ready(item.id,nearby.length);
        const stop=pack.context[nearby[0].id];
        await geo.getByRole('button',{name:'פרטי מקום במפה · '+stop.name_he+' · תחנה '+stop.code,exact:true}).click();
        await object.getByText('תחנת אוטובוס · שכבת רקע',{exact:true}).waitFor();
        assert((await object.innerText()).includes('בקו אווירי'));
        assert.equal(await object.locator('a[href*="gov.il/he/pages/gtfs"]').count(),1);
        await object.getByRole('button').click();
        await bar.locator('input[data-context="transit"]').uncheck();await ready(item.id);
        receipt.checks.push('scheduled stop clicks show measured straight-line distance and the Transport Ministry source');
        const original=await geo.evaluate(()=>window.municipalMapState.extent);
        await bar.locator('input[data-context="zones"]').check();
        await ready(item.id,1);
        assert((await bar.innerText()).includes('1.1 מ׳ מגבול בתרא'));
        const after=await geo.evaluate(()=>window.municipalMapState.extent);
        for(const k of ['xmin','ymin','xmax','ymax'])assert(Math.abs(after[k]-original[k])<1);
        await bar.getByRole('link',{name:'מה מסומן ומדוע?'}).click();
        await modal.getByRole('heading',{name:'שכבות רקע בנקודות שסומנו'}).waitFor();
        assert.equal(await modal.locator('a.pt-decision-link').count(),visible.length);
        const copy=modal.locator('a[href*="/source?id="]').first();
        assert.equal((await page.request.get(await copy.getAttribute('href'))).status(),200);
        const providerLinks=await modal.getByRole('link',{name:'המקום במפת המקור'}).evaluateAll(ns=>ns.map(n=>new URL(n.href).hostname));
        assert(providerLinks.length===visible.length && providerLinks.every(host=>host.endsWith('.gov.il')));
        await modal.getByRole('link',{name:'חזרה למפה'}).click();
        assert(await bar.locator('input[data-context="zones"]').isChecked());
        await bar.getByRole('combobox').selectOption('intake-kz-yovel-daycare-budget-update');
        await geo.waitForFunction(()=>{const s=window.municipalMapState;return s.status==='rendered' &&
          s.focus?.camera_key?.endsWith('intake-kz-yovel-daycare-budget-update') && s.focus.shapes.length===1;});
        const mapElement=geo.locator('div.mapHost');await mapElement.scrollIntoViewIfNeeded();
        const box=await mapElement.boundingBox();
        const pixel=await geo.evaluate(()=>{
          const s=window.municipalMapState, ext=s.extent, ring=s.focus.shapes[0].rings[0][0];
          const x=ring.reduce((a,p)=>a+p[0],0)/ring.length, y=ring.reduce((a,p)=>a+p[1],0)/ring.length;
          return [(x-ext.xmin)*innerWidth/(ext.xmax-ext.xmin),(ext.ymax-y)*innerHeight/(ext.ymax-ext.ymin)];
        });
        await page.mouse.click(box.x+pixel[0],box.y+pixel[1]);
        await object.getByRole('heading',{name:'רובע היובל (רובע 11)',exact:true}).waitFor();
        assert((await object.innerText()).includes('השטח המסומן הוא הרובע כולו'));
        await object.getByRole('button').click();
        receipt.checks.push('actual point and polygon clicks; decision and archived geometry links; layer switch preserves camera; chapter focuses its own boundary');
      }else if(item.id.endsWith(':school-day')){
        await bar.getByRole('combobox').selectOption('intake-kz-school-choice-transport-rejected');
        await bar.getByText('מחוץ לתחום נתוני התחבורה שנבדקו',{exact:false}).waitFor();
        assert.equal(await bar.locator('input[data-context="transit"]').count(),0);
        receipt.checks.push('Keshet discloses that the transit extract does not cover the school');
      }
    }
    if(await bar.isVisible())await bar.getByRole('button',{name:'סיום תצוגת המפה'}).click();
    for(const [audience,kind,id] of [['resident','question','katzrin/yovel-daycare:opening'],['decision','council-question','katzrin/camp']]){
      await openMenuQuestion(header(audience),id);
      await modal.getByRole('link',{name:'מקומות בהחלטות המקושרות לשאלה'}).click();
      const geo=await ready(id);
      assert.equal(await geo.evaluate(()=>window.municipalMapState.focus.shapes.length),1);
      await bar.getByRole('link',{name:'חזרה לשאלה'}).click();
      assert.equal(await modal.getAttribute('data-view'),kind);
      await modal.getByRole('button',{name:'סגירת החלון',exact:true}).click();
      receipt.checks.push(audience+' menu, reviewed area, return to original answer');
    }
    await page.goto(recordUrl('intake-kz-daliyot-budget-cancellation'),{waitUntil:'domcontentloaded'});
    const map=frame.locator('.pt-progress-panel').getByRole('link',{name:'מפת ההחלטות בציר'});
    await map.click();
    const geo=await ready('intake-kz-daliyot-budget-cancellation');
    const sites=await geo.evaluate(()=>window.municipalMapState.focus.shapes);
    assert(sites.every(s=>s.type==='point'));
    const options=await bar.locator('select option').evaluateAll(opts=>opts.map(o=>o.value).filter(Boolean));
    const displayed=await frame.locator('.pt-rail .pt-stage').evaluateAll(rows=>rows.map(r=>r.dataset.stage));
    assert.deepEqual(options,displayed.map(k=>data.events[k].record).filter(r=>pack.records[r]?.length));
    await bar.locator('input[data-context="plans"]').check();
    await ready('intake-kz-daliyot-budget-cancellation',1);
    receipt.checks.push('timeline uses only its displayed decisions; no invented cycling route; plan context draws separately');
    if(folder)fs.writeFileSync(path.join(folder,'browser-'+width+'.json'),JSON.stringify(receipt,null,2)+'\n');
    console.log(JSON.stringify(receipt));
  }finally{await browser.close();}
}
run().catch(e=>{console.error(String(e.stack||e).replace(/api_token=[^&"'\s]+/g,'api_token=[redacted]'));process.exitCode=1;});
