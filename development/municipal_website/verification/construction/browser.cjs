// Run with globally installed Playwright. Each case uses the visible resident UI.
const { chromium } = require('playwright');
const assert = require('node:assert/strict');
const { createHash } = require('node:crypto');
const fs = require('node:fs');
const path = require('node:path');
const refs = JSON.parse(fs.readFileSync(process.argv[2])).items;
const pages=JSON.parse(fs.readFileSync(path.join(__dirname,'validation.json'))).items;
function source(permit,kind) {
  const matches=Object.values(pages).filter(r=>r.final.permit===permit && r.final.kind===kind);
  assert.equal(matches.length,1);
  const {evidence:e,final}=matches[0];
  return {member:e.member,page:e.physical_page,sha256:e.sha,final};
}
const checks=[
  [31981,[['האם יש אישור תחילת עבודות להיתר 5842 במגרש 167?', 'היתר בנייה בתוקף',source('5842','permit'),source('5842','start')],
          ['מה כולל היתר הבנייה 5768?', 'דו משפחתי',source('5768','permit')],
          ['מה התאריך המודפס על אישור תחילת עבודות להיתר 5821?', '23/07/2025',source('5821','start')]]],
  [31981,[['מה כולל היתר 5740 במגרש 507?',null],
          ['האם הבנייה לפי היתר 5874 כבר הסתיימה?',null,source('5874','permit')],
          ['האם כבר אכלסו את הדירות לפי היתר 5845?',null,source('5845','permit')]]],
  [31982,[['מה הכתובת של היתר 5758?', 'ירדן 8,10',source('5758','permit')],'R10','R12']],
  [31982,[['מה מאשר מסמך תחילת העבודות להיתר 5816?', '4 בנייני מגורים',source('5816','start')],'R13','R14']],
  [31981,['R15','R22','R07']],
  [31982,['R17','R25']],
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
      const output=path.join(process.argv[3],'browser.jsonl');
      if(fs.existsSync(output) && fs.readFileSync(output,'utf8').trim().split('\n').some(line=>
          JSON.parse(line).id===(refs[spec]?spec:spec[0]))) continue;
      const ref=refs[spec]||spec[2];
      const [question, required, label, second] = refs[spec] ? [ref.question,expected[spec]] : spec;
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
      async function original(link,ref,click=true) {
        await link.waitFor();
        const href=await link.evaluate(a=>a.href);
        assert.equal(new URL(href).origin,origin);
        const doc=new URL(href).pathname.split('/').pop();
        assert.equal(doc,ref.member.split('.')[0]);
        const target=ref.page;
        assert.equal(new URL(href).hash,'#page='+target);
        const result=await context.request.get(href);
        const sha=createHash('sha256').update(await result.body()).digest('hex');
        assert.equal(result.status(),200);
        assert.equal(sha,ref.sha256);
        let opened;
        if(ref.member.endsWith('.pdf')) {
          assert.match(result.headers()['content-type'],/application\/pdf/);
          const viewer=click ? (await Promise.all([context.waitForEvent('page'),link.click()]))[0] : await context.newPage();
          if(!click) await viewer.goto(href,{waitUntil:'commit'});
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
        assert.deepEqual(answers,data.statements.map(s=>s.text));
        const originals=second?[ref,second]:[ref];
        assert.equal(await dropdown.locator('.searchCitation').count(),originals.length);
        for(const [i,src] of originals.entries()){
          const citation=dropdown.locator('.searchCitation').nth(i);
          await citation.locator('summary').click();
          const title=await citation.locator('summary').innerText();
          const quote=await citation.locator('blockquote').innerText();
          const raw=data.statements[i].quote;
          // Reader moves the page tag to the citation heading. Verify both pieces.
          const prefix='[עמודים '+src.page+'] ';
          if(port===31982 && raw.startsWith(prefix)){
            assert(title.includes('עמוד '+src.page));
            assert.equal(quote,raw.slice(prefix.length));
          }else assert.equal(quote,raw);
          if(!refs[spec]) assert(quote.includes(src.final.scope) && quote.includes(src.final.permit));
          const checked=await original(citation.locator('a').first(),src,i===originals.length-1);
          record.sources.push({...checked,title,quote});
        }
        if(second) assert(answers[0].includes('אינו מהווה') && answers[1].includes('אינו מעיד'));
        if(spec==='R15') assert(answers[0].includes('2025') && answers[0].includes('עדכון'));
        if(spec==='R14') assert(answers[0].includes('חינוך') && answers[0].includes('המאושר'));
        assert(!answers.join(' ').match(/doc-|sha256|metadata_only/));
        if(spec==='R22') assert(answers[0].includes('תיווך') && answers[0].includes('קורסים מקצועיים'));

      } else {
        assert.deepEqual(answers,[]);
        assert.equal(data.status,'insufficient_evidence');
        const cards=dropdown.locator('.nSearchResult:visible blockquote');
        record.excerpts=await cards.allInnerTexts();
        if(ref) {
          assert.equal(record.excerpts.length,1);
          for(const card of await cards.all())record.sources.push(await original(card.locator('..'),ref));
        } else {
          assert.equal(record.excerpts.length,0);
          record.navigation=data.results.map(r=>r.title);
        }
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
    for(const n of process.argv.slice(4)) {
      try {results.push(...await visit(browser,Number(n)))}
      catch (e) {console.error('Group',n,e);process.exitCode=1}
    }

  }
  finally {await browser.close()}
})().catch(error=>{console.error(error);process.exitCode=1});
