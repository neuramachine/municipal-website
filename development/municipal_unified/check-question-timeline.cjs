// Use the account server's Python via MUNICIPAL_PYTHON or PATH.
// NODE_PATH="$(npm root -g)" node check-question-timeline.cjs /path/to/reviewed.json
// Supply the approved Katzrin Reader response as a local fixture. No login or account writes.
const {chromium,webkit}=require("playwright");
const assert=require("node:assert/strict");
const {readFileSync}=require("node:fs");
const {execFileSync}=require("node:child_process");
const {join}=require("node:path");
const base="http://127.0.0.1:31990/_account/reader/";

async function check(engine,width,height){
  const data=JSON.parse(readFileSync(process.argv[2],"utf8"));
  assert.equal(data.approved,true);
  // Use the same private mount as the account server, including its catalogue merge.
  const assets=JSON.parse(execFileSync(process.env.MUNICIPAL_PYTHON||"python3",["-B","-c",`
import accounts,json
class Response:
    def reply(self,status,body,headers):
        return dict(status=status,body=body.decode(),headers=dict(headers))
print(json.dumps({name:accounts.guide_asset(Response(),name)
                  for name in ('','catalog.js','resident-guide.js','resident-guide.css')}))
`],{cwd:join(__dirname,"../municipal_website/deployment/macos")}));
  const mobile=width<800,browser=await engine.launch();
  try{
    const p=await browser.newPage({viewport:{width,height},isMobile:mobile,hasTouch:mobile,locale:"he-IL",reducedMotion:"reduce"});
    const errors=[];
    p.on("pageerror",e=>errors.push(e.message));
    for(const [name,response] of Object.entries(assets))
      await p.route(url=>url.origin+url.pathname===base+name,r=>r.fulfill(response));
    await p.route("**/_account/session",r=>r.fulfill({json:{admin:true,authenticated:true,email:"test@example.invalid"}}));
    await p.route("**/_account/katzrin-reader",r=>r.fulfill({json:data}));
    await p.route("**/context-api/ask*",r=>r.abort());
    const first=s=>p.locator(s).first();
    const open=async params=>{
      await p.goto(base+"?"+new URLSearchParams(params),{waitUntil:"domcontentloaded"});
      await first("#story h1").waitFor();
      await p.evaluate(()=>document.fonts.ready);
    };
    const click=s=>first(s).click();
    let discoveryOrigin;
    const discover=async()=>{
      discoveryOrigin=p.url();
      await click("#top .discover");
      await first("#connections:visible").waitFor();
      const url=new URL(p.url());
      assert.equal(url.searchParams.get("browse"),"discover");
      assert.ok([...url.searchParams.keys()].every(key=>["browse","classic"].includes(key)));
      assert.ok(await first("#connections").evaluate(el=>
        el.closest("#page.explore")&&el.scrollWidth<=el.clientWidth+1));
      const keys=await p.locator("#connections [data-key]").evaluateAll(nodes=>nodes.map(node=>node.dataset.key));
      assert.equal(keys.length,new Set(keys).size);
    };
    const dismiss=async()=>{
      await click("#connections [data-do=dismiss-connections]");
      await first("#connections").waitFor({state:"hidden"});
      assert.equal(p.url(),discoveryOrigin);
    };
    const selected=".moment[aria-pressed=true]";
    const stage=async()=>{
      await first(selected).waitFor();
      const visible=await first(".overview").evaluate(el=>{
        const story=el.parentElement,stop=el.querySelector(".moment[aria-pressed=true]");
        const r=stop.getBoundingClientRect();
        return {width:story.scrollWidth-story.clientWidth,height:story.scrollHeight-story.clientHeight,
          horizontal:el.querySelector(".moments").getBoundingClientRect().width>r.width*1.5};
      });
      assert.equal(visible.width,0);
      if(!mobile){assert.ok(visible.horizontal);assert.equal(visible.height,0)}
      return [await first(".feature h1").innerText(),await first(selected).innerText(),
        await first(".moment-copy").innerText(),await first(".overview-sources").innerHTML];
    };
    // One permit covers both a test centre and a warehouse. Its stages
    // belong on the comparison question, not the count of test centres.
    const lot="katzrin/industrial-242";
    await open({question:lot+":test",published:1});
    const countTitle=await first(".brief h1").innerText();
    await click(".brief [data-do=wider]");
    await first(".overview .chapters").waitFor();
    assert.equal(await first(".overview h1").innerText(),countTitle);
    assert.ok((await first(".chapters").innerText()).trim());
    assert.equal(await p.locator(".moment").count(),0);
    assert.ok(await first(".overview-sources button,.overview-sources a").isVisible());
    await discover();
    assert.equal(await p.locator("#connections .connection-focus").count(),0);
    await dismiss();
    await open({question:lot+":phases",published:1,layer:2});
    assert.equal(await p.locator(".moment").count(),2);
    await open({"map-question":"kz-afek-measurement",published:1,layer:2});
    assert.equal(await p.locator(".moment").count(),0);
    assert.match(await first(".chapters").innerText(),/אפק/);
    // Compare against the same event in the full published project.
    const project="katzrin/gamla-access",id=project+":pupil-access";
    await open({project,layer:2});
    await click('.moment[data-index="0"]');
    const expected=await stage(),at=new URL(p.url()).searchParams.get("at");
    assert.ok(at);
    await open({question:id});
    const title=await first(".brief h1").innerText();
    if(!mobile){
      const body=first(".brief-body");
      const text=await body.textContent();
      for(const viewport of [{width:1024,height:640},{width,height}]){
        await p.setViewportSize(viewport);
        await p.evaluate(()=>new Promise(done=>requestAnimationFrame(()=>requestAnimationFrame(done))));
        assert.equal(await body.textContent(),text);
        assert.ok(await body.evaluate(el=>el.scrollHeight<=el.clientHeight&&el.scrollWidth<=el.clientWidth),
          "The short answer should fit at "+viewport.width+"x"+viewport.height);
        assert.ok(await first(".facts .gap dd").isVisible());
      }
    }
    await discover();
    assert.equal(await p.locator("#connections .guide-group").count(),2);
    await click('#connections [data-view="questions"]');
    assert.equal(await p.locator('#connections [data-key="question:'+id+'"]').count(),0);
    await click("#connections [data-return]");await dismiss();
    await click(".brief [data-do=wider]");
    const latest=await stage();
    await discover();
    assert.match(await first("#connections .connection-focus").innerText(),/26\.08\.2025/);
    const other=project+":installed";
    const suggestions=await p.locator("#connections [data-key]").evaluateAll(nodes=>nodes.map(node=>node.dataset.key));
    assert.ok(suggestions.includes("question:"+other));
    assert.ok(!suggestions.includes("question:"+id));
    assert.ok(suggestions.includes("record:intake-kz-gamla-gates"));
    assert.ok(suggestions.includes("project:katzrin/gamla"));
    assert.ok(suggestions.includes("map-question:kz-access-c1"));
    await click('#connections [data-key="question:'+other+'"]');
    await first(".brief h1").waitFor();
    assert.equal(new URL(p.url()).searchParams.get("investigation"),other);
    await p.goBack();assert.deepEqual(await stage(),latest);
    await click('.moment[data-index="0"]');
    assert.deepEqual(await stage(),expected);
    assert.equal(new URL(p.url()).searchParams.get("at"),at);
    await p.reload({waitUntil:"domcontentloaded"});
    assert.deepEqual(await stage(),expected);
    await discover();
    assert.match(await first("#connections .connection-focus").innerText(),/18\.01\.2025/);
    await dismiss();
    await click('#depth [data-depth="3"]');
    await first(".rq-ref").waitFor();
    assert.equal(await first(".rq h1").innerText(),title);
    assert.ok(await first(".rq").evaluate(e=>e.clientHeight>100));
    await discover();
    assert.ok(await first("#connections [data-doc]").isVisible());
    await dismiss();
    await p.goBack();
    assert.deepEqual(await stage(),expected);
    await click('#depth [data-depth="1"]');
    assert.equal(await first(".brief h1").innerText(),title);
    await open({browse:"discover",investigation:id,step:1,layer:2});
    await first(".rq-answer").waitFor();
    assert.equal(await p.locator(".moment").count(),0);
    assert.equal(await first(".rq-step[aria-pressed=true]").getAttribute("data-step"),"1");
    await discover();
    assert.equal(await p.locator("#connections [data-key]").count(),0);
    const original=data.projects.find(r=>r.id===project).questions.find(r=>r.id===id).versions[0];
    const sources=await p.locator("#connections [data-doc]").evaluateAll(bs=>bs.map(b=>b.dataset));
    assert.ok(sources.length&&sources.every(b=>original.proof.some(r=>r.doc===b.doc&&r.page===Number(b.page))));
    await dismiss();
    // Questions without a published project timeline use the answer pane at both depths.
    await open({browse:"discover",investigation:"local/4100/civic:f1",layer:1});
    const question=await first(".brief h1").innerText();
    for(const action of [".brief [data-do=wider]",'#depth [data-depth="3"]']){
      await click(action);
      await first(".rq-answer").waitFor();
      assert.equal(await first(".rq h1").innerText(),question);
      assert.equal(await p.locator(".moment").count(),0);
      assert.ok(await first(".rq").evaluate(pane=>{
        const box=pane.getBoundingClientRect(),answer=pane.querySelector(".rq-answer").getBoundingClientRect();
        return answer.top>=box.top&&answer.top<Math.min(box.bottom,innerHeight)&&pane.scrollWidth<=pane.clientWidth;
      }),"The answer must be visible inside the pane");
    }
    await first(".rq-ref").scrollIntoViewIfNeeded();
    await click('#depth [data-depth="1"]');
    assert.equal(await first(".brief h1").innerText(),question);
    assert.deepEqual(errors,[]);
    console.log(engine.name(),width,"question timeline, citation, reload, return and earlier answer passed");
  }finally{await browser.close()}
}
(async()=>{
  await check(chromium,1196,672);
  await check(webkit,390,844);
})().catch(e=>{console.error(e);process.exitCode=1});
