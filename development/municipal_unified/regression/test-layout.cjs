// Additional layout contracts for variable data, alongside the approved pixels.
const {test}=require("node:test");
const assert=require("node:assert/strict");
const {chromium,webkit}=require("playwright");
const {base,guest}=require("./reader-fixture.cjs");
const briefURL=base+"?record=intake-kz-noam-wing-nov";
const short={title:"כותרת לבדיקה",what:"תיאור קצר לבדיקה של 12,345.67 ש״ח",where:"רחוב לדוגמה",when:"02.03.2026"};
const blue="קבוצת התושבים שמופיעה בהערה הכחולה.";
const amber="ההסתייגות האחרונה צריכה להיות נגישה במלואה.";
const cases={
  lead:short,
  blue:{...short,who:blue},
  amber:{...short,why:amber},
  both:{...short,who:blue,why:amber},
  dense:{...short,who:blue,why:amber,title:"כותרת ארוכה בעברית עם מספר תיק 1234/56 ותיאור של כמה חלקים שונים",
    where:"דרך שכונת הבדיקה ליד הכניסה המערבית, במקטע שבין שני הרחובות",
    what:short.what+". "+"פסקת בדיקה מתמשכת עם מספרים 12.5% ומזהה 123-456 שנשארים בסדר הקריאה. ".repeat(18)+"סוף הטקסט."}
};

// Test-only access like check-brief.cjs. Keep the real record, source, UI and
// layout code. Copy the input fields in memory without changing the catalogue.
async function renderCard(copy){
  const {current,refs,frontCard,fitStory,story}=window.layoutFixture;
  const source=refs.forEvent(current.entry).find(s=>s.doc);
  const info={...current,issue:{...current.issue,place:copy.where},entry:{...current.entry,display_date:copy.when},
    row:{...current.row,brief:{...copy,doc:source.doc,page:source.page}}};
  story.innerHTML=frontCard(info);
  fitStory();
  await new Promise(resolve=>requestAnimationFrame(()=>requestAnimationFrame(resolve)));
}

function layout(copy){
  const errors=[];
  const get=s=>document.querySelector(s);
  const box=el=>el.getBoundingClientRect();
  const body=get(".brief-body"),footer=get(".brief .actions"),card=get(".brief");
  const check=(value,message)=>{if(!value)errors.push(message);};
  check(document.documentElement.dir==="rtl"&&getComputedStyle(card).direction==="rtl","RTL");
  check(document.fonts.check("16px Assistant","בדיקה")&&getComputedStyle(card).fontFamily.startsWith("Assistant"),"font");
  check(get(".brief h1").textContent===copy.title,"title");
  check(get(".what bdi[dir=ltr]")?.textContent==="12,345.67","number isolation");
  check(get(".when bdi[dir=ltr]")?.textContent===copy.when,"date isolation");
  const fields={where:copy.where,what:copy.what,who:copy.who,gap:copy.why};
  for(const [name,value] of Object.entries(fields)){
    const field=get(".facts ."+name);
    check(!!field===!!value,name+" presence");
    if(!field)continue;
    const text=field.querySelector("dd"),style=getComputedStyle(text);
    check(text.textContent===value,name+" text changed");
    if(name==="where")continue;
    check(parseFloat(style.fontSize)>=16&&parseFloat(style.lineHeight)>=20,name+" readability");
    check(style.webkitLineClamp==="none"&&style.visibility==="visible"&&box(text).height>0,name+" hidden");
    if(name!=="what"){
      const color=name==="who"?"rgb(242, 246, 255)":"rgb(255, 248, 236)";
      check(getComputedStyle(field).backgroundColor===color&&field.querySelector("dt svg"),name+" note treatment");
    }
  }
  for(const el of document.querySelectorAll("html,#top .bar,#page,#story,.brief,.brief-body,.facts,.facts>div,.actions,.item-actions")){
    check(el.scrollWidth<=el.clientWidth+1,"width "+(el.id||el.className||el.tagName));
  }
  function separate(selector){
    const list=[...document.querySelectorAll(selector)].filter(e=>e.getClientRects().length);
    for(const [i,a] of list.entries())for(const b of list.slice(i+1)){
      const x=box(a),y=box(b);
      check(x.right<=y.left+1||y.right<=x.left+1||x.bottom<=y.top+1||y.bottom<=x.top+1,
        "overlap "+selector+" "+a.className+" / "+b.className);
    }
  }
  for(const group of [".facts>div",".brief .actions>*",".brief .item-actions>*","#top .tools>*","#top .bar> *"])separate(group);
  check(box(body).bottom<=box(footer).top+1&&box(footer).bottom<=innerHeight+1,"footer position");
  for(const selector of [".quick-source",".explain"]){
    const el=footer.querySelector(selector);
    if(!el){errors.push("missing "+selector);continue;}
    const r=box(el);
    check(r.width>0&&r.height>=33&&el.contains(document.elementFromPoint(r.x+r.width/2,r.y+r.height/2)),
      selector+" unreachable");
  }
  if(body.scrollHeight>body.clientHeight+1){
    check(["auto","scroll"].includes(getComputedStyle(body).overflowY),"trapped scrolling");
    body.scrollTop=body.scrollHeight;
  }
  const last=get(".facts>div:last-child dd"),range=document.createRange();
  range.selectNodeContents(last);
  const line=[...range.getClientRects()].at(-1);
  check(line&&line.bottom<=box(body).bottom+1&&line.top>=box(body).top-1&&
    last.contains(document.elementFromPoint(line.x+line.width/2,line.y+line.height/2)),"last line unreachable");
  if(copy.what.length>1000)check(body.scrollTop>0,"long copy did not exercise scrolling");
  return errors;
}

for(const [engine,sizes] of [
  [chromium,[[1376,832],[1180,687],[1024,600],[921,716],[920,715],[801,600],[800,600],[1376,832]]],
  [webkit,[[390,844],[320,640],[365,700],[370,780],[580,780],[581,780],[800,640],[390,844]]]
]){
  test(engine.name()+" brief variants across breakpoints and back",async t=>{
    const page=await guest(t,engine,...sizes[0],{local:true});
    await page.route(url=>url.origin+url.pathname===base+"app.js",async route=>{
      const response=await route.fetch();
      const hook="\nwindow.layoutFixture={get current(){return infoOf(active)},get refs(){return refs},get data(){return c},story,frontCard,fitStory};";
      await route.fulfill({response,body:await response.text()+hook});
    });
    await page.goto(briefURL,{waitUntil:"domcontentloaded"});
    await page.locator(".brief .quick-source").waitFor();
    await page.evaluate(async()=>{await layoutFixture.data.sourcesReady;await document.fonts.ready;});
    const issues=[];
    for(const [width,height] of sizes){
      await page.setViewportSize({width,height});
      for(const [id,copy] of Object.entries(cases)){
        await page.evaluate(renderCard,copy);
        for(const error of await page.evaluate(layout,copy))issues.push([width,height,id,error]);
      }
    }
    assert.deepEqual(issues,[]);
    t.diagnostic(sizes.length*Object.keys(cases).length+" layouts");
    // Negative control in a disposable page. Prove the detector catches
    // lost scrolling and a type-size regression even when the text survives.
    const style=await page.addStyleTag({content:
      ".brief .brief-body{overflow:hidden!important}.facts .who dd{font-size:12px!important}"});
    const broken=await page.evaluate(layout,cases.dense);
    assert.ok(broken.includes("who readability")&&broken.includes("trapped scrolling"),broken.join(", "));
    await style.evaluate(el=>el.remove());
    assert.deepEqual(await page.evaluate(layout,cases.dense),[]);
  });
}

for(const [engine,width,height] of [[chromium,1196,672],[webkit,320,640]]){
  test(engine.name()+" source failure, keyboard retry, Escape and focus return",async t=>{
    const page=await guest(t,engine,width,height,{local:true});
    const reads=[];
    await page.route("**/context-api/reader-source/doc-*",route=>{
      if(route.request().resourceType()!=="fetch")return route.fallback();
      reads.push(route.request().url());
      if(reads.length===1)return route.fulfill({status:503});
      return route.fallback();
    });
    await page.goto(briefURL,{waitUntil:"domcontentloaded"});
    const source=page.locator(".brief .quick-source");
    await source.waitFor();
    const title=await page.locator(".brief h1").innerText();
    const original=page.url();
    await source.press("Enter");
    const retry=page.locator("#panel [data-do=retry-doc]");
    await retry.waitFor();
    assert.equal(await page.locator("#panel .page-image").count(),0);
    assert.ok(await retry.evaluate(el=>el.closest("[role=status]")&&el.closest("dialog").open));
    await retry.press("Enter");
    await page.locator("#panel .page-image img").first().evaluate(img=>img.decode());
    assert.equal(reads.length,2);assert.equal(reads[1],reads[0]);
    assert.ok(await page.locator("#panel").evaluate(el=>el.scrollWidth<=el.clientWidth+1));
    await page.keyboard.press("Escape");
    await page.locator("#panel").waitFor({state:"hidden"});
    assert.equal(page.url(),original);
    assert.equal(await page.locator(".brief h1").innerText(),title);
    assert.ok(await source.evaluate(el=>el===document.activeElement&&el.matches(":focus-visible")&&
      parseFloat(getComputedStyle(el).outlineWidth)>=2));
  });
}
