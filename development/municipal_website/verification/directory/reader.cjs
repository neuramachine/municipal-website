// Existing prepared material, navigation and map must stay outside the answer route.
const { chromium } = require('playwright');
const assert = require('node:assert/strict');
(async()=>{
  const browser=await chromium.launch();
  try {
    const page=await browser.newPage({locale:'he-IL',viewport:{width:1390,height:900}});
    const requests=[];
    page.on('request',r=>{if(r.url().endsWith('/context-api/ask')) requests.push(r.url())});
    const frame=page.frameLocator('main > iframe');
    const start=async()=>{
      await page.goto('http://127.0.0.1:31982/progress-timeline/',{waitUntil:'domcontentloaded'});
      await page.locator('.rh-row').first().waitFor();
    };
    const submit=async query=>{
      console.log(query);
      const input=page.locator('#rh-query');
      await input.fill(query);
      await input.press('Enter');
    };
    await start();
    await submit('האם שביל האופניים בדליות כבר פתוח?');
    await page.locator('.rh-question').filter({hasText:'אופניים'}).first().click();
    const dialog=frame.locator('#pt-dialog[open]');
    await dialog.waitFor();
    assert.match(await dialog.innerText(),/אופניים/);
    console.log((await dialog.innerText()).slice(0,320));
    await dialog.locator('.qaClose').click();
    await page.locator('[data-tab=projects]').click();
    const district=page.locator('.rh-feature').filter({hasText:'רובע 12'}).first();
    await district.waitFor();
    const milestone=await district.locator('.rh-milestone').innerText();
    console.log('רובע 12',milestone);
    assert.match(milestone,/תחזית אכלוס/);
    await start();
    await submit('דליות 6 קצרין');
    await page.locator('.rh-nearby article>.rh-link').first().waitFor({timeout:35000});
    const label=await page.locator('.rh-map-tools h2').innerText();
    assert.match(label,/דליות 6/);
    console.log(label,await page.locator('.rh-nearby article>.rh-link').first().innerText());
    assert.deepEqual(requests,[]);
    console.log('Prepared answer, return navigation, project and nearby-address search passed without a model request.');
  } finally {await browser.close()}
})().catch(e=>{console.error(e);process.exitCode=1});
