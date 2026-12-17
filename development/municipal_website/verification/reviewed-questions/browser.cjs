const {chromium,devices}=require('playwright');
const fs=require('node:fs'),path=require('node:path'),assert=require('node:assert/strict');
const sha=b=>require('node:crypto').createHash('sha256').update(b).digest('hex');
const work=process.env.rt, rt=JSON.parse(fs.readFileSync(path.join(work,'ready.json')));
const base=new URL(rt.url).origin;
const data=JSON.parse(fs.readFileSync(path.join(__dirname,'catalogue.json')));
const question=(id,n=0)=>data.cards.find(c=>c.id===id).questions[n];
// One historical navigation regression fixture. No assessment file needed.
const irrelevant={"id": "N02/S15", "request": "הבת שלי תעלה לכיתה א' בשנה הבאה ואנחנו שוקלים לעבור לקצרין. אילו בתי ספר יסודיים ממלכתיים יש ביישוב?"};
const unknownDate='מידע היסטורי · תאריך לא ידוע';
const menuLabel='שאלות עם תשובה ומקור';
async function run(){
 const browser=await chromium.launch({channel:'chromium'});
 try{
 for(const mobile of [false,true]){
  const ctx=await browser.newContext({...(mobile?devices['iPhone 13']:{viewport:{width:1370,height:930}}),deviceScaleFactor:1,locale:'he-IL'});
  const calls=[],errors=[];
  let conflict=false,failOnce=false,hold;
  const privateQuery='האם קיבלתי אישור תושב?';
  await ctx.route('**/*',async route=>{
    const req=route.request(),url=new URL(req.url());
    if(url.origin!==base)return route.abort();
    if(req.method()==='POST'){
      const body=req.postDataJSON();
      calls.push({path:url.pathname,...body});
      if(failOnce && body.reviewed==='S09'){
        failOnce=false;
        return route.abort();
      }
      if(hold && body.query===privateQuery && body.reviewed===''){
        await hold;
        return route.fulfill({json:{status:'choose',questions:[{id:'S09',question:question('S09')}] }});
      }
      // Only stub generative requests. The specialist and private case use the real endpoint.
      if(url.pathname==='/context-api/ask' && body.query===irrelevant.request)
        return route.fulfill({json:{status:'insufficient_evidence',results:[],statements:[]}});
      // The same refusal returned on a source conflict in checks.py.
      if(conflict && body.reviewed==='F51')
        return route.fulfill({json:{status:'unavailable',results:[],statements:[],questions:[]}});
    }
    return route.continue();
  });
  const p=await ctx.newPage();
  p.on('pageerror',e=>errors.push(e.message));
  p.setDefaultTimeout(9500);
  const f=p.frameLocator('main > iframe'),drop=f.locator('#municipal-search-dropdown'), tap=el=>mobile?el.tap():el.click();
  const field=p.locator('#rh-query'),input=f.locator('#ask-question');
  const state=status=>f.locator('#municipal-search-dropdown[data-search-state="'+status+'"]').waitFor();
  const asks=()=>calls.filter(c=>c.path==='/context-api/ask');
  const open=async(detail=false)=>{
    const resp=await p.goto(rt.url,{waitUntil:'domcontentloaded'});
    assert.equal(resp.headers()['x-municipal-edition'],rt.snapshot);
    await p.locator('.rh-row').first().waitFor();
    if(detail){
      await tap(p.locator('.rh-row a').first());
      await input.waitFor();
    }
    calls.length=0;
  };
  const shot=name=>p.screenshot({path:path.join(work,'integration-'+name+'-'+mobile+'.png')});
  const check=async(id,expected,originals=false)=>{
    await state('answered');
    assert.equal(await input.inputValue(),expected);
    assert.equal(asks().length,0);
    assert(await drop.evaluate(el=>el.scrollWidth<=el.clientWidth+1));
    const card=data.cards.find(c=>c.id===id);
    assert.deepEqual(await drop.locator('.searchPassage p:visible').allTextContents(),card.spans.map(s=>s.answer));
    const citations=drop.locator('.searchCitation');
    assert.equal(await citations.count(),card.spans.length);
    if(originals){
      for(let i=0;i<card.spans.length;i++){
       const c=citations.nth(i);
       await tap(c.locator('summary'));
       const link=c.locator('a').first();
       const href=await link.evaluate(e=>e.href),s=card.spans[i];
       assert.equal(await c.locator('blockquote:visible').textContent(),s.quote);
       assert.equal(href,base+'/context-api/corpus-source/'+s.doc+'#page='+s.page);
       const original=await ctx.request.get(href);
       assert.equal(sha(await original.body()),s.sha);await original.dispose();
       const popup=ctx.waitForEvent('page',{timeout:6500});
       await tap(link);
       const page=await popup;await page.waitForLoadState('domcontentloaded');
       assert(page.url().includes('/context-api/corpus-source/'+s.doc));
       if(s.format==='html'){
         await page.waitForFunction(()=>document.querySelector('main img')?.naturalWidth>0,null,{timeout:12000});
       }else if(s.format!=='pdf')assert((await page.locator('main').innerText()).length>30);
       await page.close();
      }
    }
    console.log({mobile,id,expected,originals});
  };
  try{
    await open();
    const remaining=async()=>rt.accounts?(await (await ctx.request.get(base+'/_account/session')).json()).search.remaining:null;
    const initial=await remaining();
    if(!rt.answers){
      assert.equal(await p.locator('meta[name="reviewed-questions"]').count(),0);
      assert(!await p.locator('.rh-reviewed').isVisible());
      await field.fill(privateQuery);
      await field.press('Enter');
      await state('insufficient_evidence');
      assert.equal(asks().length,1);
      assert(!calls.some(c=>'reviewed' in c));
      if(rt.accounts)assert.equal(await remaining(),initial-1);
      assert.deepEqual(errors,[]);
      console.log({mobile,ordinary:true,pass:true});
      continue;
    }
    await shot('entry');
    const meta=await p.locator('meta[name="reviewed-questions"]').evaluate(el=>JSON.parse(el.content));
    assert.equal(meta.rows.length,71);
    assert.equal(meta.rows.flatMap(r=>r.questions).length,144);
    assert.equal(new Set(meta.rows.map(r=>r.id)).size,71);
    await tap(p.getByRole('button',{name:menuLabel,exact:true}));
    await p.locator('[data-reviewed-id]').first().waitFor();
    await shot('home');
    assert.equal(meta.approximate,rt.approximate);
    assert.equal(meta.version,rt.catalogue);
    assert(await p.locator('#reader-home').evaluate(e=>e.scrollWidth<=e.clientWidth+1));
    const subjects=p.locator('#rh-content select.rh-filter');
    await subjects.selectOption({label:'גינת כלבים'});
    await p.locator('[data-reviewed-id="F51"]').waitFor();
    assert.equal(await p.locator('[data-reviewed-id="S09"]').count(),0);
    await subjects.selectOption('');
    await field.fill(question('F29'));
    await p.locator('[data-reviewed-id="F29"]').getByText(unknownDate).waitFor();
    await field.fill('zzzzzzzzzz');
    await p.locator('#rh-content .rh-empty').waitFor();
    assert.equal(await p.locator('[data-reviewed-id]').count(),0);
    await field.fill(question('S09',1));
    const alternate=p.locator('[data-reviewed-id="S09"]').filter({hasText:question('S09',1)});
    await tap(alternate);
    await check('S09',question('S09',1),true);
    await tap(drop.getByRole('button',{name:'חזרה לשאלות'}));
    await alternate.waitFor();
    await tap(p.locator('#rh-content .rh-back'));
    await p.locator('.rh-row').first().waitFor();
    await tap(p.locator('.rh-row a').first());
    await input.waitFor();
    calls.length=0;
    const menu=f.locator('#pt-city-questions');
    const toggle=f.locator(mobile?'.r-mobile-questions':'.r-questions');
    await tap(toggle);
    await tap(menu.locator('button[data-subject=reviewed]'));
    const section=menu.locator('section[data-subject=reviewed]');
    assert.equal(await section.locator('[data-reviewed-id]').count(),71);
    assert((await section.locator('[data-reviewed-id="F29"] + small').innerText()).includes(unknownDate));
    await section.locator('input').fill('מספר המפגשים');
    const found=section.locator('[data-reviewed-id="F10"]');
    assert.equal(await found.innerText(),question('F10',1));
    await shot('filter');
    await tap(section.locator('.pt-subject-back'));
    await menu.locator('.rq-all').fill(question('F10',1));
    const global=menu.locator('.rq-matches [data-reviewed-id="F10"]');
    assert.equal(await global.innerText(),question('F10',1));
    await global.press('Enter');
    await check('F10',question('F10',1),true);
    await input.press('Escape');
    const suggestion=id=>drop.locator('[data-reviewed-choice="'+id+'"]');
    if(rt.approximate){
      await input.fill('מישהו יודע איך לבטל ארוחות בגן?');
      assert.equal(await suggestion('S09').locator('strong').innerText(),question('S09',1));
      await shot('choices');
      await input.press('ArrowDown');
      assert.equal(await suggestion('S09').getAttribute('id'),await input.getAttribute('aria-activedescendant'));
      failOnce=true;
      await input.press('Enter');
      await state('error');
      await tap(drop.locator('.searchAskButton'));
      await check('S09',question('S09',1));
      await shot('answer');
      await input.fill('כמה כלבים מותר לי להכניס לגינת הכלבים ביחד');
      await suggestion('F51').waitFor();
      conflict=true;
      await tap(suggestion('F51'));
      await drop.getByText(/התשובה אינה זמינה עוד/).waitFor();
      assert.equal(await drop.locator('.searchCitation').count(),0);
      assert.equal(asks().length,0);
      conflict=false;
      await input.fill(irrelevant.request);
      await suggestion(irrelevant.id.split('/')[1]).waitFor();
      await input.press('Enter');
      await state('insufficient_evidence');
      assert.deepEqual(asks().map(r=>r.query),[irrelevant.request]);
      assert.equal(await drop.locator('[data-reviewed-choice]').count(),0);
      // Stall an optional suggestion until the real ordinary endpoint has finished.
      let release;
      hold=new Promise(resolve=>{release=resolve;});
      const pending=p.waitForRequest(r=>r.url().endsWith('/search-suggestions')&&r.postDataJSON().reviewed==='');
      await input.fill(privateQuery);
      await pending;
      const actual=p.waitForResponse(r=>r.url()===base+'/context-api/ask');
      await input.press('Enter');
      assert.equal((await (await actual).json()).status,'insufficient_evidence');
      await state('insufficient_evidence');
      const late=p.waitForResponse(r=>r.url().endsWith('/search-suggestions')&&r.request().postDataJSON().reviewed==='');
      release();
      await (await late).finished();
      assert.equal(await drop.locator('[data-reviewed-choice]').count(),0);
    }else{
      await input.fill(question('F51'));
      conflict=true;
      await input.press('Enter');
      await drop.getByText(/התשובה אינה זמינה עוד/).waitFor();
      await drop.getByRole('button',{name:'חיפוש במסמכי הרשות'}).waitFor();
      assert.equal(await drop.locator('.searchCitation').count(),0);
      assert.equal(asks().length,0);
      conflict=false;
      calls.length=0;
      await input.fill(irrelevant.request);
      await p.waitForTimeout(420);
      assert.equal(await drop.locator('[data-reviewed-choice]').count(),0);
      await input.press('Enter');
      await state('insufficient_evidence');
      assert.deepEqual(asks().map(r=>r.query),[irrelevant.request]);
      assert(!calls.some(c=>'reviewed' in c));
      if(rt.accounts)assert.equal(await remaining(),initial);
    }
    await input.fill(question('S09',1));
    await suggestion('S09').waitFor();
    // The approved package contains one city and the empty picker state.
    const picker=f.locator('#narrative-municipality');
    await picker.evaluate(el=>{el.value='';el.dispatchEvent(new Event('change',{bubbles:true}));});
    assert.equal(await input.inputValue(),'');
    assert.equal(await drop.locator('[data-reviewed-choice]').count(),0);
    await picker.evaluate((el,city)=>{el.value=city;el.dispatchEvent(new Event('change',{bubbles:true}));},meta.city);
    const other=await ctx.request.post(base+'/context-api/search-suggestions',{headers:{Origin:base},
      data:{municipality:'another-city',query:question('S09',1),reviewed:'S09',catalogue:rt.catalogue}});
    assert.equal(other.status(),400);
    calls.length=0;
    await input.fill(question('F29'));
    await suggestion('F29').getByText(unknownDate).waitFor();
    await input.press('Enter');
    await check('F29',question('F29'));
    assert((await drop.innerText()).includes(unknownDate));
    await shot('undated');
    await input.fill(question('S09',1).slice(0,-1));
    await suggestion('S09').waitFor();
    await input.press('Escape');
    for(const [id,n] of [['D01',0],['F10',1],['F14',0]]){
      await open();
      await field.fill(question(id,n));
      await field.press('Enter');
      await check(id,question(id,n),id!=='F10');
      if(id==='D01')assert.match(await drop.innerText(),/מידע היסטורי.*13.06.2021/);
      assert(!(await drop.innerText()).includes('תאריך לא ידוע'));
      if(id==='F14')await shot('long');
    }
    if(!rt.approximate){
      await open();
      await tap(p.getByRole('button',{name:menuLabel,exact:true}));
      await field.fill(irrelevant.request);
      await field.press('Enter');
      await state('insufficient_evidence');
      assert.deepEqual(asks().map(r=>r.query),[irrelevant.request]);
      assert(!calls.some(c=>'reviewed' in c));
    }
    const afterReviews=await remaining();
    if(rt.accounts)assert.equal(afterReviews,initial-Number(rt.approximate));
    for(const [query,status] of [['האם קיבלתי אישור תושב?','insufficient_evidence'],['איך מגישים קורות חיים למשרה במועצה?','answered']]){
      await open();
      await field.fill(query);
      const received=p.waitForResponse(r=>r.url()===base+'/context-api/ask');
      await field.press('Enter');
      const result=await received;
      assert.equal(result.status(),200);
      assert.equal((await result.json()).status,status);
      await state(status);
      assert.deepEqual(asks().map(r=>r.query),[query]);
      assert(!calls.some(c=>'reviewed' in c));
      assert.equal(await drop.locator('.searchPassage p:visible').count()>0,status==='answered');
    }
    assert.deepEqual(errors,[]);
    const afterOrdinary=await remaining();
    if(rt.accounts)assert.equal(afterOrdinary,afterReviews-2);
    console.log({mobile,initial,afterReviews,afterOrdinary,pass:true});
  }catch(e){
    console.error({mobile,calls,errors,url:p.url(),dropdown:(await drop.innerText({timeout:1200}).catch(()=>'' )).slice(0,300)});
    await shot('error');
    throw e;
  }finally{await ctx.close();}
 }
 }finally{await browser.close()}
}
run().catch(e=>{console.error(e);process.exitCode=1});
