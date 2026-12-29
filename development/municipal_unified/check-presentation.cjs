// Current unified Reader. Only Igor may approve reference images. See UI.md.
const {chromium,webkit}=require("playwright");
const fs=require("node:fs");
const path=require("node:path");
const os=require("node:os");
const {execFileSync}=require("node:child_process");
const base="http://127.0.0.1:31990/_account/reader/";
const approved=path.join(__dirname,"ui-approved");
let changes,failures=0;

// Keep the original Reader comparator's exact RGBA check, including alpha.
async function compare(page,name,png,expected){
  const data=fs.readFileSync(path.join(expected,name));
  if(png.equals(data))return;
  const diff=await page.evaluate(async images=>{
    const [before,after]=await Promise.all(images.map(async src=>{
      const img=new Image();
      img.src="data:image/png;base64,"+src;
      await img.decode();
      return img;
    }));
    if(before.width!==after.width||before.height!==after.height)return {changed:"size changed"};
    const canvas=document.createElement("canvas");
    canvas.width=before.width;canvas.height=before.height;
    const ctx=canvas.getContext("2d");
    const pixels=img=>{
      ctx.drawImage(img,0,0);
      return ctx.getImageData(0,0,img.width,img.height);
    };
    const old=pixels(before).data,overlay=pixels(after),now=overlay.data;
    let changed=0;
    for(let i=0;i<old.length;i+=4){
      if(old[i]!==now[i]||old[i+1]!==now[i+1]||old[i+2]!==now[i+2]||old[i+3]!==now[i+3]){
        changed++;
        now.set([216,21,81,255],i);
      }else now[i+3]=75;
    }
    if(!changed)return null;
    ctx.putImageData(overlay,0,0);
    return {changed,overlay:canvas.toDataURL().split(",")[1]};
  },[data.toString("base64"),png.toString("base64")]);
  if(!diff)return;
  changes??=fs.mkdtempSync(path.join(os.tmpdir(),"reader-diff-"));
  fs.writeFileSync(path.join(changes,"before-"+name),data);
  fs.writeFileSync(path.join(changes,"after-"+name),png);
  if(diff.overlay)fs.writeFileSync(path.join(changes,"diff-"+name),Buffer.from(diff.overlay,"base64"));
  console.error(name,diff.changed,"pixels");
  failures++;
}

// These invariants apply even when the screenshot set is still awaiting review.
function inspect(id){
  const bad=[],root=getComputedStyle(document.documentElement);
  const tokens={brand:"#5b4bac",heading:"#233452",text:"#445670",canvas:"#f1f4fa",
    paper:"#fff",blue:"#f2f6ff",sand:"#fff8ec",round:"14px"};
  for(const [token,value] of Object.entries(tokens)){
    if(root.getPropertyValue("--"+token).trim()!==value)bad.push("changed --"+token);
  }
  if(root.direction!=="rtl"||!getComputedStyle(document.body).fontFamily.startsWith("Assistant")||
    !document.fonts.check('16px Assistant',"שאלה"))bad.push("Hebrew typography");
  for(const el of document.querySelectorAll("html,#top .bar,#page,#story,.brief,.brief-body,.facts,.actions,#depth,dialog[open]")){
    if(el.clientWidth&&el.scrollWidth>el.clientWidth+1)bad.push("overflow "+(el.id||el.className||el.tagName));
  }
  if(id!=="brief"&&id!=="map-brief")return bad;
  const card=document.querySelector(".brief");
  const box=s=>card.querySelector(s).getBoundingClientRect();
  const body=box(".brief-body"),footer=box(".actions"),blue=box(".who"),amber=box(".gap");
  const heading=getComputedStyle(card.querySelector("h1"));
  if(parseFloat(heading.fontSize)<20||parseFloat(heading.fontWeight)<700||
    getComputedStyle(card).borderBottomRightRadius!==tokens.round)bad.push("brief typography or corners");
  const source=box(".quick-source"),wider=box(".explain");
  if(!source.width||!wider.width||wider.right>source.left+1||
    Math.min(source.height,wider.height)<40)bad.push("footer controls");
  for(const s of [".what",".who",".gap"]){
    const label=box(s+" dt"),answer=box(s+" dd");
    const style=getComputedStyle(card.querySelector(s+" dd"));
    if(!label.height||!answer.height||label.bottom>answer.top+1)bad.push("heading crowded "+s);
    if(parseFloat(style.fontSize)<16||parseFloat(style.lineHeight)<20)bad.push("small text "+s);
  }
  if(blue.top<box(".what").bottom||amber.top<blue.bottom||amber.bottom>body.bottom+1||
    body.bottom>footer.top||footer.bottom>innerHeight+1)bad.push("sections or footer overlap");
  if(footer.top-amber.bottom>body.height/6)bad.push("unused space above footer");
  if(innerWidth>800&&id==="map-brief"){
    const map=document.getElementById("near-figure").getBoundingClientRect();
    const panel=card.getBoundingClientRect();
    if(blue.top-box(".what").bottom<12||amber.top-blue.bottom<12)bad.push("tight map notes");
    if(map.right>panel.left||Math.abs(map.bottom-panel.bottom)>1)bad.push("map alignment");
  }
  return bad;
}

async function scenes(width,height,review){
  const mobile=width<=800;
  const browser=await (mobile?webkit:chromium).launch(mobile?{}:{args:["--disable-partial-raster"]});
  try{
    const page=await browser.newPage({viewport:{width,height},locale:"he-IL",isMobile:mobile,hasTouch:mobile,
      deviceScaleFactor:1,reducedMotion:"reduce",timezoneId:"Asia/Jerusalem"});
    page.setDefaultTimeout(18000);
    const errors=[];
    page.on("pageerror",e=>errors.push(e.message));
    // Deterministic guest, local map and catalogue. Real GovMap is exercised in check-brief.cjs.
    await page.addInitScript(()=>{
      window.readerMapProvider="local";
      if(window===top)sessionStorage.clear();
    });
    await page.route("**/context-api/ask*",r=>r.abort());
    const get=s=>page.locator(s).first();
    const open=async(query,selector)=>{
      await page.goto(base+query,{waitUntil:"domcontentloaded"});
      await get(selector).waitFor();
    };
    const mapReady=selector=>page.waitForFunction(s=>{
      const frame=document.querySelector(s);
      return frame?.style.visibility!=="hidden"&&frame?.contentWindow?.municipalMapState?.status==="rendered";
    },selector);
    const shot=async id=>{
      const name=browser.browserType().name()+"-"+width+"x"+height+"-"+id+".png";
      await page.mouse.move(0,0);
      await page.evaluate(async()=>{
        await document.fonts.ready;
        await new Promise(done=>requestAnimationFrame(()=>requestAnimationFrame(done)));
      });
      const issues=await page.evaluate(inspect,id);
      if(issues.length)errors.push(name+" "+issues.join(", "));
      if(!review)return;
      const snap=()=>page.screenshot({animations:"disabled",caret:"hide"});
      let png=await snap();
      for(let i=0;i<4;i++){
        const next=await snap();
        if(png.equals(next))break;
        if(i===3)throw Error("Unstable screen "+name);
        png=next;
      }
      await review(page,name,png);
    };
    await open("","#near-latest .choice");
    await mapReady("#near-map");
    await shot("home");
    const query=get("#top textarea");
    await query.fill("בית ספר גמלא");
    await query.press("Enter");
    await get('#near-results:not([aria-busy]) .nearby-picks [data-key="question:katzrin/gamla-access:installed"]').click();
    await get("#near-layout .brief .gap").waitFor();
    await mapReady("#near-map");
    if(mobile)await get(".brief .actions").scrollIntoViewIfNeeded();
    await shot("map-brief");
    await open("?record=intake-kz-noam-wing-nov",".brief .who + .gap");
    if(!mobile)await mapReady("#map");
    await shot("brief");
    await get(".brief .quick-source").click();
    await get("#panel .page-image img").evaluate(img=>img.decode());
    await shot("source");
    await open("?project=katzrin%2Fnoam-wing&layer=2&at=katzrin%2Fnoam-wing%23jul",".stage-note");
    await shot("timeline");
    await open("?browse=discover",".discover-head");
    await shot("discovery");
    await open("?insight=schools&layer=3","#investigation.ready");
    const desk=page.frameLocator("#investigation");
    await desk.locator(".u-study:visible").first().waitFor();
    if(!mobile)await desk.locator("#preview-body .page-image img").first().evaluate(img=>img.decode());
    await shot("investigation");
    return errors;
  }finally{await browser.close()}
}

async function check(mode,dir,...extra){
  const capture=mode==="--capture";
  if(mode&&(!["--capture","--compare"].includes(mode)||!dir||extra.length))
    throw Error("Use check-presentation.cjs [--capture NEW_DIRECTORY | --compare EXISTING_DIRECTORY]");
  if(capture){
    const checkout=fs.realpathSync(path.join(__dirname,"../.."));
    const parent=fs.realpathSync(path.dirname(dir));
    if(parent===checkout||parent.startsWith(checkout+path.sep))
      throw Error("Capture review images outside the website checkout. References are read only.");
    fs.mkdirSync(dir);
  }else if(dir&&!fs.existsSync(dir))throw Error("Comparison directory missing");
  const pending=!mode&&!fs.existsSync(approved);
  if(pending&&execFileSync("git",["ls-tree","HEAD","--","ui-approved"],{cwd:__dirname}).length)
    throw Error("Missing approved Reader reference directory");
  const names=[];
  const review=async(page,name,png)=>{
    names.push(name);
    if(capture)fs.writeFileSync(path.join(dir,name),png,{flag:"wx"});
    else await compare(page,name,png,dir||approved);
  };
  const issues=[];
  for(const [w,h] of [[1196,672],[390,844],[320,640],[1376,832]]){
    issues.push(...await scenes(w,h,pending?null:review));
  }
  if(issues.length)throw Error(issues.join("\n"));
  console.log("Reader style and layout passed at four sizes");
  if(pending){
    const message="Pending Igor's review. No approved Reader screenshots.";
    if(require.main===module)throw Error(message);
    console.warn(message);
    return;
  }
  if(!capture){
    const extras=fs.readdirSync(dir||approved).filter(n=>n.endsWith(".png")&&!names.includes(n));
    if(extras.length)throw Error("Unexpected references "+extras.join(", "));
    if(failures)throw Error(failures+" changed views. Review "+changes);
  }
  console.log(names.length,capture?"review images saved":dir?"matched comparison images (unapproved)":"matched approved references");
}

module.exports=check;
if(require.main===module)check(...process.argv.slice(2)).catch(e=>{console.error(e);process.exitCode=1});
