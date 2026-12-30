const assert=require("node:assert/strict");
const {mockGovMap}=require("./govmap-fixture.cjs");
const base="http://127.0.0.1:31990/_account/reader/";

async function guest(t,engine,width,height,{live=false,local=false,provider}={}){
  const browser=await engine.launch();
  const errors=[];
  t.after(async()=>{await browser.close();assert.deepEqual(errors,[]);});
  const mobile=width<=800;
  const page=await browser.newPage({viewport:{width,height},isMobile:mobile,hasTouch:mobile,
    locale:"he-IL",reducedMotion:"reduce",timezoneId:"Asia/Jerusalem",serviceWorkers:live?"allow":"block"});
  page.setDefaultTimeout(live?35000:12000);
  page.on("pageerror",e=>errors.push(e.message));
  page.on("crash",()=>errors.push("page crashed"));
  const origin=new URL(base).origin;
  if(live){
    // Routing can change provider behaviour in WebKit. Observe the normal
    // guest session without intercepting or modifying any SDK traffic.
    page.on("request",req=>{
      const url=new URL(req.url());
      if(url.origin===origin&&(req.method()!=="GET"||url.pathname==="/context-api/ask"))
        errors.push("Unexpected "+req.method()+" "+url.pathname);
    });
    return page;
  }
  await page.route("**/*",route=>{
    const req=route.request(),url=new URL(req.url());
    if(url.origin===origin&&req.method()==="GET"&&url.pathname!=="/context-api/ask")return route.continue();
    errors.push("Unexpected "+req.method()+" "+url.origin+url.pathname);
    return route.abort();
  });
  if(local)await page.addInitScript(()=>{window.readerMapProvider="local";});
  else await mockGovMap(page,provider);
  return page;
}

async function ready(page,provider="govmap"){
  await page.waitForFunction(provider=>{
    const frame=document.querySelector("#near-map"),s=frame?.contentWindow?.municipalMapState;
    return frame?.clientWidth&&frame.style.visibility!=="hidden"&&s?.provider===provider&&
      s.status==="rendered"&&!document.querySelector("#near-results").hasAttribute("aria-busy");
  },provider);
}

// The menu clears before the iframe receives the request. A generic
// "rendered" status may still describe the previous layer selection.
async function layersCleared(page){
  await page.waitForFunction(()=>{
    const s=document.querySelector("#near-map").contentWindow.municipalMapState;
    return s.status==="rendered"&&!s.layers.length&&!s.layer_statuses.length;
  },null,{timeout:10000});
}

module.exports={base,guest,ready,layersCleared};
