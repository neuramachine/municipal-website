// Exercise the public stories, original-source links, current-city search and graph.
const openMenuQuestion = require('../question-subjects/open-menu-question.cjs');
const assert = require('node:assert/strict');
const fs = require('node:fs');
const {chromium} = require('playwright');
const root = require('node:path').resolve(__dirname,'../../../..');
const edition = require(root+'/development/municipal_intelligence_refresh/katzrin_narratives/cross-topic/edition.json');
const snapshot = require('../../site/progress-timeline/reviewed.json');
const city = edition.city;
const base = 'http://127.0.0.1:8769/progress-timeline/';
const width = process.argv.includes('--phone') ? 390 : 1440;
const output = process.argv.find(s=>s.startsWith('--output='))?.slice(9);
const receipt = {width,stories:[],checkedDecisionItems:[],checkedMapQuestions:[]};
function storyUrl(story) {
  const history='research:'+story.scenario;
  return base+'?'+new URLSearchParams({research:'1', municipality:city, view:'stories',history,scope:'history:'+history});
}
function recordUrl(id, municipality=city) {
  return base+'?'+new URLSearchParams({research:'1',municipality,view:'records',record:id,event:'record-'+id,scope:'record:'+id});
}
async function run() {
  const browser=await chromium.launch();
  try {
    const page=await browser.newPage({viewport:{width,height:width<600?844:960}});
    page.setDefaultTimeout(30000);
    await page.addInitScript(()=>{
      window.crossStoryMap=[];
      window.addEventListener('message',({data})=>{
        if (['municipal-map-status','municipal-map-focus'].includes(data?.type)) window.crossStoryMap.push(data);
      });
    });
    const frame=page.frameLocator('main > iframe'), modal=frame.locator('#pt-dialog');
    const head=title=>modal.getByRole('heading',{name:title,exact:true});
    const geo=await (await page.request.get('http://127.0.0.1:8769/context-api/resident-geography?research=1&progress_preview=1&municipality='+city)).json();
    if (process.argv.includes('--decisions')) {
      const checked=new Set();
      for (const story of edition.stories) {
        const q=snapshot.questions.find(item=>item.id===story.question);
        for (const id of q.records) {
          if (checked.has(id)) continue;
          checked.add(id);
          await page.goto(recordUrl(id),{waitUntil:'domcontentloaded'});
          const selected=frame.locator('#narrative-timeline-detail[data-episode-id="'+id+'"]');
          await selected.waitFor();
          const article=frame.getByRole('link',{name:'סיפור רוחב להחלטה זו',exact:true});
          await article.click();
          await head(story.title).waitFor();
          assert.ok((await modal.innerText()).includes(story.summary));
          await page.keyboard.press('Escape');
          await modal.waitFor({state:'hidden'});
          const crop=selected.locator('button:enabled:has(img.nEvidenceCrop),button:enabled:has(svg.nEvidenceCrop[data-loaded="true"])').first();
          await crop.click();
          const image=frame.locator('#source-snapshot-dialog[open] img:visible');
          await image.waitFor();
          const opened=await image.evaluate(async n=>{
            await n.decode();return {width:n.naturalWidth,height:n.naturalHeight,src:n.currentSrc};
          });
          assert.ok(opened.width>0 && opened.height>0);
          const res=await page.request.get(opened.src);assert.equal(res.status(),200);
          const bytes=await res.body();assert.equal(bytes.toString('ascii',1,4),'PNG');
          assert.deepEqual([opened.width,opened.height],[bytes.readUInt32BE(16),bytes.readUInt32BE(20)]);
          opened.sha256=require('node:crypto').createHash('sha256').update(bytes).digest('hex');
          receipt.checkedDecisionItems.push({id,story:story.key,crop:opened});
        }
      }
      const indexUrl=base+'?research=1&municipality='+city+'#city-stories='+city;
      await page.goto(indexUrl,{waitUntil:'domcontentloaded'});await head('סיפורי רוחב לתושבים').waitFor();
      assert.equal(await modal.locator('li a').count(),edition.stories.length);
      receipt.indexUrl=indexUrl;
      if(output) fs.writeFileSync(output,JSON.stringify(receipt,null,2)+'\n');
      console.log('Verified each of '+checked.size+' individual decision destinations, source images, reverse article links and city directory.');
      return;
    }
    const graphPage=await browser.newPage();
    for (const story of edition.stories) {
      const q=snapshot.questions.find(q=>q.id===story.question);
      await page.goto(recordUrl(q.records[0]),{waitUntil:'domcontentloaded'});
      await frame.getByRole('link',{name:'סיפורי רוחב ('+edition.stories.length+')',exact:true}).click();
      await head('סיפורי רוחב לתושבים').waitFor();
      assert.equal(await modal.locator('li a').count(),edition.stories.length);
      await modal.getByRole('link',{name:story.title,exact:true}).click();
      await head(story.title).waitFor();
      assert.equal(new URL(page.url()).searchParams.get('history'),'research:'+story.scenario);
      let body=await modal.innerText();
      for(const paragraph of [story.summary,...story.parts.map(p=>p.text),story.limitation,story.action]) assert.ok(body.includes(paragraph),story.key);
      assert.equal(await modal.locator('section:has(details)').count(),story.parts.length);
      const destinations=await modal.locator('.pt-decision-link').evaluateAll(nodes=>nodes.map(a=>new URL(a.href).searchParams.get('record')));
      assert.deepEqual(destinations,q.records);
      const copies=await modal.locator('a[href*="/source?id="]').evaluateAll(nodes=>nodes.map(a=>new URL(a.href).searchParams.get('id')));
      assert.deepEqual(new Set(copies),new Set(story.parts.flatMap(p=>p.sources.map(s=>edition.sources[s.key].sha))));
      for(const part of story.parts) {
        const section=modal.locator('section').filter({has:frame.getByRole('heading',{name:part.heading,exact:true})}).first();
        const details=section.locator('details').filter({hasText:'פרטי המקורות'});
        await details.locator('summary').click();
        for(const source of part.sources) {
          const key=edition.sources[source.key].sha;
          const copy=details.locator('a[href*="'+key+'"]').first();
          assert.ok(await copy.isVisible());
          assert.equal(new URL(await copy.getAttribute('href')).hash, source.pages.length?'#page='+source.pages[0]:'');
        }
        await details.locator('summary').click();
        if(part.service_link) assert.equal(await section.getByRole('link',{name:part.service_link.label,exact:true}).getAttribute('href'),edition.sources[part.service_link.key].url);
        if(part.table) {
          const table=section.locator('details').filter({has:frame.locator('table')});
          await table.locator('summary').click();
          assert.equal(await table.locator('tbody tr').count(),part.table.rows.length);
        }
      }
      assert.ok(await modal.evaluate(e=>e.scrollWidth <= e.clientWidth+1),'article overflows at '+width);
      assert.equal(await modal.getByRole('link',{name:'המקורות והקשרים בגרף',exact:true}).count(),0);
      const graph=new URL('http://127.0.0.1:8794/');
      graph.search=new URLSearchParams({research:'1',municipality:city,view:'connections',issue:q.issue,entity:'q:'+q.id});
      await graphPage.goto(graph.href);
      await graphPage.getByRole('heading',{name:story.title,exact:true}).waitFor();
      const edgeCount=await graphPage.locator('#neighbors .card').count();
      assert.equal(edgeCount,story.parts.reduce((n,p)=>n+p.sources.length+p.stages.length,0));
      // Check the same story without a fragment, as when chosen in the native catalogue.
      await page.goto(storyUrl(story),{waitUntil:'domcontentloaded'});
      await head(story.title).waitFor();
      await modal.locator('.pt-decision-link').last().click();
      await frame.locator('#narrative-timeline-detail[data-episode-id="'+q.records.at(-1)+'"]').waitFor();
      assert.equal(new URL(page.url()).searchParams.get('view'),'records');
      receipt.checkedDecisionItems.push(q.records.at(-1));
      const menu=frame.locator('#pt-resident-questions');
      await openMenuQuestion(menu, q.id);
      await head(q.title).waitFor();
      await frame.locator('#narrative-timeline-detail[data-episode-id="'+q.records[0]+'"]').waitFor();
      await page.keyboard.press('Escape');await modal.waitFor({state:'hidden'});
      const search=frame.locator('#ask-question');await search.fill(q.title);
      await frame.locator('#municipal-menu-matches [data-menu-id="'+q.id+'"]').waitFor();
      await search.press('Enter');await head(q.title).waitFor();
      const mapped=q.parts.find(part=>part.map_question)?.map_question;
      if(mapped) {
        await modal.getByRole('link',{name:mapped.title,exact:true}).click();
        await modal.getByRole('heading',{name:mapped.title,exact:true}).waitFor();
        assert.equal(await modal.getByRole('link',{name:'הצגה במפה',exact:true}).count(),0);
        await frame.locator('#protocol-map-info[data-resident-question]').waitFor({state:'attached'});
        const compiled=geo.questions.find(x=>x.id===mapped.id), feature=geo.features[compiled.features[0]];
        const mapFrame=page.frames().find(f=>f.url().includes('govmap-focus.html'));
        const dash=page.frames().find(f=>f.url().includes('/municipalities/ask'));
        const req=await mapFrame.waitForFunction(wkt=>window.crossStoryMap.find(m=>m.type==='municipal-map-focus'&&m.focus?.shapes?.some(s=>s.wkts.includes(wkt))),feature.geometry.wkts[0]).then(h=>h.jsonValue());
        const response=await dash.waitForFunction(id=>window.crossStoryMap.find(m=>m.type==='municipal-map-status'&&m.requestId===id&&['rendered','fallback'].includes(m.status)),req.requestId).then(h=>h.jsonValue());
        assert.equal(response.status,'rendered',mapped.id);
        receipt.checkedMapQuestions.push({id:mapped.id,feature:feature.name_he,status:response.status});
      }
      receipt.stories.push({key:story.key,url:storyUrl(story),decisions:destinations,sourceDocuments:new Set(copies).size,graphEdges:edgeCount,index:true,nativeStory:true,residentMenu:true,search:true});
      console.log(width,story.key,'checked');
    }
    // An earlier single-decision timeline keeps its default mode; another city has no Katzrin controls.
    await page.goto(recordUrl('intake-kz-gamla-elevator'),{waitUntil:'domcontentloaded'});
    assert.ok(await frame.getByRole('button',{name:'ציר התקדמות',exact:true}).isDisabled());
    await page.goto(recordUrl('archive-s7-ta35-579','municipality-tel-aviv'),{waitUntil:'domcontentloaded'});
    await frame.locator('#narrative-timeline-detail[data-episode-id="archive-s7-ta35-579"]').waitFor();
    assert.equal(await frame.getByRole('link',{name:/סיפורי רוחב/}).count(),0);
    await graphPage.close();
    if(output) fs.writeFileSync(output,JSON.stringify(receipt,null,2)+'\n');
  } finally { await browser.close(); }
}
run().catch(err=>{console.error(err);process.exitCode=1;});
