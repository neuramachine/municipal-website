// Run with globally installed Playwright. Each case uses the visible resident UI.
const { chromium } = require('playwright');
const assert = require('node:assert/strict');
const { createHash } = require('node:crypto');
const fs = require('node:fs');
const path = require('node:path');
const refs = JSON.parse(fs.readFileSync(process.argv[2])).items;
const pages = require('./pages.json');
const checks = [
  [31981, ['R05','R06','R07']],
  [31981, ['R08','R27','R25']],
  [31982, [['מי ראש המועצה?', 'יהודה דואה'], ['מה המייל של מנהלת מחלקת החינוך?', 'Chinuch@Qatzrin.muni.il'], ['מי סגן ראש המועצה?', null]]],
  [31982, [['מה הטלפון של יעל שרביט?', '04-6969601'], ['מה הטלפון של יעל שרביט גזבר המועצה?', null], ['מה הטלפון של מפקח בניה?', null, true]]],
];
const expected = { R05:'יהודה דואה', R06:'ישי ליבשטיין', R07:'04-6969601', R08:'שוורצמן ורוניקה', R27:'04-9999883', R25:'טיילת חרמון' };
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
      const [question, required, ambiguous] = ref ? [ref.question,expected[spec]] : spec;
      console.log(question);
      const response = page.waitForResponse(r=>r.url()===origin+'/context-api/ask',{timeout:30000}).catch(()=>null);
      if (!results.length && port===31982) {
        await page.locator('#rh-query').fill(question);
        await page.locator('#rh-query').press('Enter');
        await page.getByText('חיפוש נוסף במסמכים ובמפה',{exact:true}).click();
        await input.waitFor({state:'visible'});
        await input.press('Enter');
      } else {
        await input.click();
        await input.fill(question);
        await input.press('Enter');
      }
      const received=await response;
      assert(received,'No resident search submission');
      const data=await received.json();
      assert.equal(JSON.parse(received.request().postData()).query,question);
      console.log(received.status(),data.status, data.statements?.map(s=>s.text),data.access||'');
      assert(['answered','insufficient_evidence'].includes(data.status));
      await frame.locator('#municipal-search-dropdown[data-search-state="'+data.status+'"]').waitFor();
      const answers=await dropdown.locator('.municipalSearchAnswer p:visible').allInnerTexts();
      const record={url,question,status:data.status,answers,sources:[]};
      if(required) {
        assert(answers.join(' ').includes(required),answers.join(' '));
        const citation=dropdown.locator('.searchCitation').first();
        await citation.locator('summary').click();
        const link=citation.locator('a').first();
        await link.waitFor();
        const href=await link.evaluate(a=>a.href);
        const doc=new URL(href).pathname.split('/').pop();
        if(ref)assert.equal(doc+'.html',ref.member);
        const result=await context.request.get(href);
        const sha=createHash('sha256').update(await result.body()).digest('hex');
        assert.equal(result.status(),200);
        assert.equal(sha,ref?.sha256||pages[doc].sha);
        record.sources.push({href,sha,code:result.status(),title:await citation.locator('summary').innerText(),quote:data.statements[0].quote});
      } else {
        assert.deepEqual(answers,[]);
        assert.equal(data.status,'insufficient_evidence');
        if(ambiguous){
          const cards=dropdown.locator('.nSearchResult:visible blockquote');
          record.excerpts=await cards.allInnerTexts();
          assert.equal(record.excerpts.length,2);
          for(const name of ['גולן דהן','נדים דאהר']) assert(record.excerpts.some(line=>line.includes(name)));
        }
      }
      console.log(record);
      results.push(record);
    }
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
    for(const n of [0,1,2,3]) results.push(...await visit(browser,n));
    fs.writeFileSync(process.argv[3]||path.join(__dirname,'browser.json'),JSON.stringify(results,null,2),{flag:'wx'});
  }
  finally {await browser.close()}
})().catch(error=>{console.error(error);process.exitCode=1});
