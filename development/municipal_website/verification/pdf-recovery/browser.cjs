// Run with globally installed Playwright. Each case uses the visible resident UI.
const { chromium } = require('playwright');
const assert = require('node:assert/strict');
const { createHash } = require('node:crypto');
const fs = require('node:fs');
const path = require('node:path');
const refs = JSON.parse(fs.readFileSync(process.argv[2])).items;
// Each extra check uses the same approved source identity as the named reference.
// The last argument is the physical page for the new question.
const checks=[
  [31981,['R10','R13','R14']],
  [31981,['R15','R12',['האם מותר להתחיל בעבודות לפי היתר 5980?', 'אינו מהווה אישור','R10',1]]],
  [31982,[['כמה הוקצה לרווחה בתקציב 2026?', '13,772,000','R13',3],
          ['כמה תקבולים ממשרד החינוך בתקציב 2026?', '16,978,000','R13',2],'R22']],
  [31982,['R07','R17','R25']],
];
const expected={R10:'אינו מהווה אישור',R13:'108,407,000',R14:'49,405,000',R15:'115,114,000',R12:null,
  R07:'04-6969601',R17:'500 ₪',R22:'קורות חיים',R25:'טיילת חרמון'};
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
      const ref=refs[spec]||refs[spec[2]];
      const [question, required, label, physical] = refs[spec] ? [ref.question,expected[spec]] : spec;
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
      const record={id:refs[spec]?spec:question,url,question,status:data.status,answers,sources:[]};
      async function original(link) {
        await link.waitFor();
        const href=await link.evaluate(a=>a.href);
        assert.equal(new URL(href).origin,origin);
        const doc=new URL(href).pathname.split('/').pop();
        assert.equal(doc,ref.member.split('.')[0]);
        const target=physical||ref.page;
        assert.equal(new URL(href).hash,'#page='+target);
        const result=await context.request.get(href);
        const sha=createHash('sha256').update(await result.body()).digest('hex');
        assert.equal(result.status(),200);
        assert.equal(sha,ref.sha256);
        let opened;
        if(ref.member.endsWith('.pdf')) {
          assert.match(result.headers()['content-type'],/application\/pdf/);
          const [viewer]=await Promise.all([context.waitForEvent('page'),link.click()]);
          try {
            await viewer.waitForURL(href,{waitUntil:'commit'});
            opened=viewer.url();
            assert.equal(opened,href);
            // Chromium renders the PDF inside its viewer frame. Read the actual
            // toolbar value so an ignored #page fragment fails verification.
            const isViewer=f=>f.url().startsWith('chrome-extension:');
            const pdf=viewer.frames().find(isViewer)||await viewer.waitForEvent('framenavigated',{predicate:isViewer});
            const selector=pdf.locator('input#pageSelector');
            await selector.waitFor();
            for(let attempt=0;attempt<50 && await selector.inputValue()!==String(target);attempt++)
              await viewer.waitForTimeout(100);
            const shown=Number(await selector.inputValue());
            assert.equal(shown,target);
            record.viewerPage=shown;
            console.log('PDF viewer',shown,href);
          } finally { await viewer.close() }
        }
        return {href,opened,sha,code:result.status(),doc,page:target};
      }
      if(required) {
        assert(answers.join(' ').includes(required),answers.join(' '));
        const citation=dropdown.locator('.searchCitation').first();
        await citation.locator('summary').click();
        const title=await citation.locator('summary').innerText();
        const source=await original(citation.locator('a').first());
        if(spec==='R15') assert(answers[0].includes('2025') && answers[0].includes('עדכון'));
        if(spec==='R14') assert(answers[0].includes('חינוך') && answers[0].includes('המאושר'));
        assert(!answers.join(' ').match(/doc-|sha256|metadata_only/));
        if(spec==='R22') assert(answers[0].includes('תיווך') && answers[0].includes('קורסים מקצועיים'));
        record.sources.push({...source,title,quote:data.statements[0].quote});
      } else {
        assert.deepEqual(answers,[]);
        assert.equal(data.status,'insufficient_evidence');
        const cards=dropdown.locator('.nSearchResult:visible blockquote');
        record.excerpts=await cards.allInnerTexts();
        assert.equal(record.excerpts.length,1);
        for(const card of await cards.all())record.sources.push(await original(card.locator('..')));
      }
      console.log(record.sources.map(r=>r.doc),record.excerpts||"");
      results.push(record);
      fs.appendFileSync(path.join(process.argv[3],'browser.jsonl'), JSON.stringify(record)+'\n');
    }

    return results;
  } catch(err) {
    console.log(page.frames().map(f=>new URL(f.url()).pathname),(await page.locator('body').innerText()).slice(0,350));
    console.log((await dropdown.innerText({timeout:1500}).catch(()=>'' )).slice(0,550));
    throw err;
  } finally {await context.close()}
}
(async()=>{
  const browser=await chromium.launch({channel:'chromium'});
  const results=[];
  try {
    for(const n of process.argv.slice(4)) results.push(...await visit(browser,Number(n)));

  }
  finally {await browser.close()}
})().catch(error=>{console.error(error);process.exitCode=1});
