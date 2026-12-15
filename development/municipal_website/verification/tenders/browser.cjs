// Run with globally installed Playwright. Each case uses the visible resident UI.
const { chromium } = require('playwright');
const assert = require('node:assert/strict');
const { createHash } = require('node:crypto');
const fs = require('node:fs');
const path = require('node:path');
const refs = JSON.parse(fs.readFileSync(process.argv[2])).items;
const inventory=require('../../data/municipal-tenders.json').records;
const checks=[
  [31981,['R17','R18','R19']],
  [31981,['R20','R26',['האם מכרז 81/2025 בוטל?','בוטל המכרז','81/2025']]],
  [31982,[['מתי נסגר המכרז להקמת טיילת סער?','21/11/2024 12:00','56/2024'],
          ['מתי נסגר מכרז 75/2025?',null,'75/2025'],
          ['מה מחיר מסמכי מכרז הניקיון 98/2026?',null,'98/2026']]],
  [31982,[['מתי נסגר מכרז 25/2021?',null,'25/2021'],'R07','R25']],
];
const expected={R17:'500 ₪',R18:'10/07/2025 15:00',R19:'11.1.2026',R20:'ברנע',R26:'(DC)',R07:'04-6969601',R25:'טיילת חרמון'};
async function visit(browser, n) {
  const [port, cases] = checks[n];
  const origin = 'http://127.0.0.1:'+port;
  const url = origin+'/progress-timeline/';
  const context = await browser.newContext({locale:'he-IL'});
  const page = await context.newPage();
  const frame = page.frameLocator('main > iframe');
  const dropdown = frame.locator('#municipal-search-dropdown');
  const input = frame.locator('#ask-question');
  page.setDefaultTimeout(18000);
  const results=[];
  try {
    await page.goto(url, {waitUntil:'domcontentloaded'});
    for (const spec of cases) {
      const ref=refs[spec];
      const [question, required, number] = ref ? [ref.question,expected[spec]] : spec;
      console.log(question);
      const response = page.waitForResponse(r=>r.url()===origin+'/context-api/ask',{timeout:30000}).catch(()=>null);
      if (!results.length && port===31982) {
        await page.locator('#rh-query').fill(question);
        await page.locator('#rh-query').press('Enter');
        await page.getByText('חיפוש נוסף במסמכים ובמפה',{exact:true}).click();
        await input.waitFor({state:'visible'});
        await frame.locator('#municipal-search-dropdown:is([data-search-state=project],[data-search-state=ready],[data-search-state=local-results],[data-search-state=browse-results])').waitFor();
        assert.equal(await input.inputValue(),question);
        if(await dropdown.locator('.searchAskButton').isVisible()) await dropdown.locator('.searchAskButton').click();
      } else {
        await input.click();
        await input.fill(question);
        await input.press('Enter');
      }
      // Reader retains prepared project cards until the resident explicitly
      // requests the companion document search and opens its excerpts.
      if (await dropdown.getAttribute('data-search-state')==='project') {
        await dropdown.getByText('חיפוש נוסף במסמכים',{exact:true}).click();
      }
      const received=await response;
      assert(received,'No resident search submission');
      const data=await received.json();
      assert.equal(JSON.parse(received.request().postData()).query,question);
      console.log(received.status(),data.status, data.statements?.map(s=>s.text),data.access||'');
      assert(['answered','insufficient_evidence'].includes(data.status));
      await frame.locator('#municipal-search-dropdown[data-search-state="'+data.status+'"]').waitFor();
      const excerpts=dropdown.locator('.searchExcerpts:not([open]) > summary');
      if(await excerpts.isVisible()) await excerpts.click();
      const answers=await dropdown.locator('.municipalSearchAnswer p:visible').allInnerTexts();
      const record={url,question,status:data.status,answers,sources:[]};
      async function original(link) {
        await link.waitFor();
        const href=await link.evaluate(a=>a.href);
        assert.equal(new URL(href).origin,origin);
        const doc=new URL(href).pathname.split('/').pop();
        const notice=inventory.find(r=>r.doc===doc);
        if(ref)assert.equal(doc+'.html',ref.member);
        if(number)assert.equal(notice.fields.number,number);
        const result=await context.request.get(href);
        const sha=createHash('sha256').update(await result.body()).digest('hex');
        assert.equal(result.status(),200);
        assert.equal(sha,ref?.sha256||notice.sha);
        return {href,sha,code:result.status(),doc};
      }
      if(required) {
        assert(answers.join(' ').includes(required),answers.join(' '));
        const citation=dropdown.locator('.searchCitation').first();
        await citation.locator('summary').click();
        const source=await original(citation.locator('a').first());
        if(spec==='R26')assert(answers[0].includes('(AC)') && answers[0].includes('איטיות') && answers[0].includes('ומהירות'));
        if(spec==='R20')assert(answers[0].includes('מתוכנן') && answers[0].includes('במשרד החברה לפיתוח') && answers[0].includes('לפני תחנת פז'));
        if(spec==='R19')assert(!answers[0].includes('21/01/2026'));
        record.sources.push({...source,title:await citation.locator('summary').innerText(),quote:data.statements[0].quote});
      } else {
        assert.deepEqual(answers,[]);
        assert.equal(data.status,'insufficient_evidence');
        const cards=dropdown.locator('.nSearchResult:visible blockquote');
        record.excerpts=await cards.allInnerTexts();
        assert.equal(record.excerpts.length,number==='75/2025'?3:1);
        for(const card of await cards.all())record.sources.push(await original(card.locator('..')));
      }
      console.log(record.sources.map(r=>r.doc),record.excerpts||"");
      results.push(record);
    }
    fs.writeFileSync(path.join(process.argv[3],'browser-'+(n+1)+'.json'),JSON.stringify(results,null,2),{flag:'wx'});
    return results;
  } catch(err) {
    console.log(page.frames().map(f=>new URL(f.url()).pathname),(await page.locator('body').innerText()).slice(0,350));
    console.log((await dropdown.innerText({timeout:1500}).catch(()=>'' )).slice(0,550));
    throw err;
  } finally {await context.close()}
}
(async()=>{
  const browser=await chromium.launch();
  const results=[];
  try {
    for(const n of process.argv.slice(4)) results.push(...await visit(browser,Number(n)));
  }
  finally {await browser.close()}
})().catch(error=>{console.error(error);process.exitCode=1});
