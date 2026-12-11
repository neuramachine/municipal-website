const assert = require('node:assert/strict');
const {chromium, webkit} = require('playwright');
const openMenuQuestion = require('../question-subjects/open-menu-question.cjs');

const base = 'http://127.0.0.1:8769/progress-timeline/';
const recruitment = {
  city: 'municipality-katzrin',
  record: 'intake-kz-development-company-recruitment',
  question: 'katzrin/company-recruitment:hired-director',
  title: 'האם כבר נבחר מנכ״ל לחברה הכלכלית בהחלטת דצמבר?',
  dates: ['25.12.2025'],
};
const audits = {
  city: 'municipality-katzrin',
  record: 'intake-kz-audited-accounts-2022',
  question: 'katzrin/annual-audits:reserve',
  title: 'איזה פער של יותר ממיליון ש״ח בקרנות הפיתוח חזר בשתי ביקורות?',
  dates: ['01.05.2022','07.04.2024'],
};

function recordUrl(city, record) {
  return base + '?' + new URLSearchParams({research:'1',municipality:city,view:'records',
    scope:'record:'+record,event:'record-'+record,record});
}

async function checkTimeline(frame, scenario) {
  const progress = frame.getByRole('button',{name:'ציר התקדמות',exact:true});
  const timeline = frame.locator('.pt-progress-panel');
  await timeline.waitFor();
  assert.equal(await progress.getAttribute('aria-pressed'),'true');
  assert.ok(await progress.isEnabled());
  const steps = timeline.locator('.pt-stage');
  assert.deepEqual(await steps.locator('.pt-date').allTextContents(),scenario.dates);
  const active = steps.locator('xpath=self::*[@aria-current="step"]');
  assert.ok(await active.isVisible());
  const sidebar = frame.locator('#narrative-story-picker');
  assert.equal(await sidebar.locator('[data-item-id="'+scenario.record+'"][aria-pressed="true"]').count(),1);
  assert.equal(await frame.locator('#pt-dialog[open]').count(),0);
}

async function check(browser, scenario, phone = false) {
  const start = phone ? 'intake-kz-rehab-planning' : scenario.record;
  const context = await browser.newContext(phone
    ? {viewport:{width:390,height:844},hasTouch:true,isMobile:true}
    : {viewport:{width:1440,height:960}});
  try {
    await context.route(url => url.hostname !== '127.0.0.1', route => route.abort());
    const page = await context.newPage();
    page.setDefaultTimeout(20000);
    const errors = [], documents = [];
    page.on('pageerror', error => errors.push(error.message));
    page.on('request', request => {
      if (request.isNavigationRequest() && /\/municipalities\/ask|\/progress-timeline\//.test(request.url())) {
        documents.push(request.url());
      }
    });
    await page.goto(recordUrl(scenario.city,start),{waitUntil:'domcontentloaded'});
    const frame = page.frameLocator('main > iframe');
    const progress = frame.getByRole('button',{name:'ציר התקדמות',exact:true});
    await progress.waitFor();
    if (!phone && scenario.dates.length === 1) assert.ok(await progress.isDisabled());
    if (phone) {
      const search = frame.locator('#ask-question');
      await search.fill(scenario.title);
      await frame.locator('#municipal-menu-matches [data-menu-id="'+scenario.question+'"]').waitFor();
      await search.press('Enter');
    } else {
      await openMenuQuestion(frame.locator('#pt-council-questions'),scenario.question);
    }
    const dialog = frame.locator('#pt-dialog[open]');
    await dialog.getByRole('heading',{name:scenario.title,exact:true}).waitFor();
    const link = dialog.getByRole('link',{name:/^ציר ההתקדמות ·/});
    const target = new URL(await link.getAttribute('href'));
    assert.equal(target.searchParams.get('record'),scenario.record);
    console.log(browser.browserType().name(), phone ? 'search' : 'question menu',
      scenario.title, '›', await link.innerText());

    const requestCount = documents.length;
    if (phone) await link.tap();
    else await link.click();
    await dialog.waitFor({state:'hidden'});
    await checkTimeline(frame,scenario);
    assert.equal(documents.length,requestCount);
    assert.deepEqual(errors,[]);

    if (!phone && scenario.dates.length === 1) {
      const direct = await context.newPage();
      await direct.goto(target.href,{waitUntil:'domcontentloaded'});
      await checkTimeline(direct.frameLocator('main > iframe'),scenario);
      await direct.close();
      await page.reload({waitUntil:'domcontentloaded'});
      await checkTimeline(frame,scenario);
      await frame.getByRole('button',{name:/^(ההחלטה שנבחרה|החלטות קשורות)$/}).click();
      await frame.locator('.pt-progress-panel').waitFor({state:'hidden'});
      await progress.click();
      await checkTimeline(frame,scenario);
    }
    console.log('Visible timeline with '+scenario.dates.length+' dated decision(s) on the linked record.');
  } finally {
    await context.close();
  }
}

(async () => {
  const desktop = await chromium.launch();
  try {
    await check(desktop,recruitment);
    const phone = await webkit.launch();
    try {
      await check(phone,recruitment,true);
    } finally {
      await phone.close();
    }
    await check(desktop,audits);
  } finally {
    await desktop.close();
  }
})().catch(error => {console.error(error);process.exitCode=1;});
