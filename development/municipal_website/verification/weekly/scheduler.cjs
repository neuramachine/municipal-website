const {chromium}=require('playwright');
const assert=require('node:assert/strict');
const fs=require('node:fs');
const path=require('node:path');
const output=process.argv[2];
const origin='http://127.0.0.1:32139';
(async()=>{
 const browser=await chromium.launch({channel:'chromium'});
 const context=await browser.newContext({viewport:{width:1280,height:960},timezoneId:'Asia/Jerusalem'});
 const page=await context.newPage();
 page.setDefaultTimeout(10000);
 const state=async()=>await (await context.request.get(origin+'/state')).json();
 let armed=false;
 try{
  const before=await state();
  assert.deepEqual(before.timer,{});
  assert(!before.busy && before.collected && before.tests.questions.length>0);
  await page.goto('http://127.0.0.1:8817/');
  const link=page.getByRole('link',{name:'Weekly release'});
  assert.equal(await link.getAttribute('href'),origin+'/');
  await page.goto(await link.getAttribute('href'));
  await page.locator('#case-N5').waitFor();
  assert(await page.locator('#prepare').isDisabled());
  assert.equal(await page.locator('#timer').innerText(),'Off');
  assert.equal(await page.locator('#answers details').count(),before.tests.questions.length);
  assert(await page.locator('#old').isVisible() && await page.locator('#new').isVisible());
  await page.locator('#limit').fill('8');
  await page.locator('#arm').click();
  await page.getByText('Scheduled',{exact:true}).waitFor();
  armed=true;
  const timer=(await state()).timer;
  assert.equal(timer.limit,8);
  await page.reload();
  await page.getByText('Scheduled',{exact:true}).waitFor();
  assert.equal(await page.locator('#limit').inputValue(),'8');
  await page.locator('#cancel').click();
  await page.getByText('Off',{exact:true}).waitFor();
  assert.deepEqual((await state()).timer,{});armed=false;
  const forbidden=await context.request.post(origin+'/action',{headers:{Origin:'https://example.org','X-Desk-Token':before.token},data:{action:'prepare'}});
  assert.equal(forbidden.status(),403);
  const replay=await context.request.post(origin+'/action',{headers:{Origin:origin,'X-Desk-Token':before.token},data:{action:'prepare',limit:10}});
  assert.equal(replay.status(),400);
  if(process.env.SCREEN)await page.screenshot({path:process.env.SCREEN});
  await page.locator('#case-N5 summary').click();
  assert(await page.locator('#case-N5 .warning').isVisible());
  await page.setViewportSize({width:390,height:844});
  const width=await page.evaluate(()=>document.documentElement.scrollWidth);
  assert(width<=390,'Mobile width '+width);
  const final=await state();
  assert.deepEqual(final.timer,{});assert.equal(final.checked,before.checked);
  fs.writeFileSync(output,JSON.stringify({schedule:'armed for future week, persisted on reload, then cancelled',off:true,
   duplicate_week:replay.status(),foreign_origin:forbidden.status(),collection_link:true,preview_links:final.ready,
   diff:final.tests.questions.length,warning:'N5',mobileWidth:width},null,2));
  console.log('Browser scheduling checks passed');
 }finally{
  if(armed)await context.request.post(origin+'/action',{headers:{Origin:origin,'X-Desk-Token':(await state()).token},data:{action:'cancel'}});
  await browser.close();
 }
})().catch(e=>{console.error(e);process.exitCode=1});
