// Run only from check_search_capacity.py. Never send these requests to a live site.
const assert = require('node:assert/strict');
const fs = require('node:fs'), path = require('node:path'), crypto = require('node:crypto');
const {setTimeout: sleep} = require('node:timers/promises');
const {chromium} = require('playwright');
const {root, port, output, snapshot} = JSON.parse(fs.readFileSync(process.argv[2]));
const refs = require('./p0/controls.json');
const cases = require('./regression/cases-v2.json');
assert(Number.isInteger(port) && port >= 31000 && port < 64000 && fs.existsSync(root+'/private-test'));
assert.equal(snapshot, cases.edition);
const base = 'http://127.0.0.1:'+port, ask = base+'/context-api/ask', home = base+'/progress-timeline/';
const clock = path.resolve(root, '../../clock');
const queries = {...refs.queries, span: cases.claims.find(c => c.name === 'span')};
const results = [];
function record(row) {
  results.push(row);
  fs.writeFileSync(output+'/additional.json', JSON.stringify(results, null, 2));
  console.log(row.test, 'PASS', JSON.stringify(row));
}
function advance(seconds = 61) {
  fs.writeFileSync(clock+'.next', String(Number(fs.readFileSync(clock))+seconds));
  fs.renameSync(clock+'.next', clock);
}
async function balance(context) {
  const response = await context.request.get(base+'/_account/session');
  assert.equal(response.status(), 200);
  return (await response.json()).search.remaining;
}
async function post(context, id, token) {
  const response = await context.request.post(ask, {
    data:{municipality:refs.city, query:queries[id].query},
    headers:{Origin:base, 'X-Reader-Search':token}, timeout:15000, maxRedirects:0
  });
  assert.equal(response.status(), 200);
  assert.equal(response.headers()['x-municipal-edition'], snapshot);
  return response.json();
}
async function verify(context, id, answer) {
  const ref = queries[id];
  assert.equal(answer.status, 'answered');
  assert.deepEqual(answer.statements.map(s=>s.text), ref.answers || [ref.text]);
  const source = answer.results[answer.statements[0].reference-1];
  const pages = source.sources?.map(s=>s.page) || [source.page];
  for (const required of ref.pages || [ref.page]) assert(pages.includes(required));
  const url = new URL(source.href, base);
  assert.equal(url.origin, base);
  const original = await context.request.get(url.href, {maxRedirects:0});
  assert.equal(original.status(), 200);
  assert.equal(crypto.createHash('sha256').update(await original.body()).digest('hex'), ref.digest);
  await original.dispose();
  return pages;
}
async function groups(browser) {
  // Multi-page controls specify required pages. Context pages (such as
  // the meeting identity) must also stay identical under contention.
  advance();
  const solo = await browser.newContext();
  let spanPages;
  try {
    await balance(solo);
    spanPages = await verify(solo, 'span', await post(solo,'span',crypto.randomUUID()));
  } finally { await solo.close(); }
  for (const order of [['R17','R25','W05'], ['W05','R17','R25'], ['R25','span','R17']]) {
    advance();
    const contexts = await Promise.all(order.map(()=>browser.newContext()));
    try {
      assert.deepEqual(await Promise.all(contexts.map(balance)), [10,10,10]);
      // Same request identifier across users must never join unrelated requests.
      const token = crypto.randomUUID(), starts = [];
      const rows = await Promise.all(contexts.map(async (context, i) => {
        await sleep(i*25);
        const start = starts[i] = Date.now();
        const answer = await post(context, order[i], token);
        const ms = Date.now()-start;
        const pages = await verify(context, order[i], answer);
        assert.deepEqual(pages, order[i]==='span' ? spanPages : [queries[order[i]].page]);
        assert.equal(await balance(context), 9);
        return {id:order[i], ms, pages, query:queries[order[i]].query, remaining:9};
      }));
      const spread = Math.max(...starts)-Math.min(...starts);
      assert(spread <= 250);
      record({test:'ordered group', spread, rows});
    } finally { await Promise.all(contexts.map(c=>c.close())); }
  }
}
async function duplicates(browser) {
  advance();
  const c = await browser.newContext(), token = crypto.randomUUID();
  try {
    assert.equal(await balance(c), 10);
    const pair = await Promise.all([post(c,'R25',token),post(c,'R25',token)]);
    assert(pair.every(a=>['busy','answered'].includes(a.status)));
    const answer = pair.find(a=>a.status==='answered');
    await verify(c,'R25',answer);
    assert.deepEqual(await post(c,'R25',token), answer);
    assert.equal(await balance(c), 9);
    await verify(c,'R17',await post(c,'R17',token));
    assert.equal(await balance(c), 8);
    record({test:'duplicate and changed question', simultaneous:pair.map(a=>a.status), balances:[10,9,8]});
  } finally { await c.close(); }
}
async function tabs(browser) {
  // Put the private fixture clock just before local midnight in December.
  advance(86400*2 - (Number(fs.readFileSync(clock))+7200)%86400 - 2);
  const c = await browser.newContext({locale:'he-IL', serviceWorkers:'block'});
  c.setDefaultTimeout(8500);
  const errors = [], tokens = [];
  await c.route(u=>u.origin!==base, r=>r.abort());
  c.on('weberror', e=>errors.push(e.error().message));
  c.on('request', r=>{ if (r.url()===ask) tokens.push(r.headers()['x-reader-search']); });
  const pages = [await c.newPage(), await c.newPage()];
  const frames = pages.map(p=>p.frameLocator('main > iframe'));
  async function both(n) {
    for (const f of frames) {
      await f.locator('#account-search-counter').filter({hasText:new RegExp(' '+n+'$')}).waitFor({state:'attached'});
    }
    assert.equal(await balance(c), n);
  }
  try {
    await Promise.all(pages.map((p,i)=>p.goto(i ? home+'?view=records' : home,{waitUntil:'domcontentloaded'})));
    await both(10);
    const [p] = pages, [a,b] = frames;
    await p.locator('.rh-highlight a').first().waitFor();
    // Simulate losing the response after the gateway has already completed the debit.
    let lost;
    await p.route(ask, async route=>{
      lost = await (await route.fetch()).json();
      await route.abort('failed');
    }, {times:1});
    await p.locator('#rh-query').fill(queries.R17.query);
    await p.locator('#rh-query').press('Enter');
    const drop = a.locator('#municipal-search-dropdown');
    await a.locator('[data-search-state=error] .searchAskButton').waitFor();
    await verify(c,'R17',lost);
    await both(9);
    await drop.locator('.searchAskButton').click();
    await drop.locator('.municipalSearchAnswer p').first().waitFor();
    assert.equal(tokens.length, 2);
    assert(tokens[0] && tokens[0] === tokens[1]);
    await both(9);
    record({test:'lost reply, same-tab retry and second tab', balances:[10,9,9]});
    const email = 'private-tabs@example.invalid', password = crypto.randomBytes(24).toString('hex');
    async function login(register) {
      await b.locator('#site-account').click();
      if (register) await b.locator('#mode').click();
      await b.locator('#email').fill(email);
      await b.locator('#password').fill(password);
      await b.locator('#submit').click();
      await a.locator('#site-account.signed-in').waitFor();
    }
    await login(true);
    await both(20);
    await verify(c,'R17',await post(c,'R17',crypto.randomUUID()));
    // Both tabs are stationary. Renewal must use the server's timer, not a reload.
    await both(19);
    advance(3);
    await both(20);
    await b.locator('#site-account').click();
    await b.locator('#logout').click();
    await both(9);
    await login(false);
    await both(20);
    assert.deepEqual(errors, []);
    record({test:'two tabs, sign-in, timed renewal and logout', balances:[20,19,20,9,20], errors});
  } finally { await c.close(); }
}
(async()=>{
  const browser = await chromium.launch();
  try { await groups(browser); await duplicates(browser); await tabs(browser); }
  finally { await browser.close(); }
})().catch(err=>{console.error(err); process.exitCode=1;});
