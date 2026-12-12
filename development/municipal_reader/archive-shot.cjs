// Render the saved file in a disposable, offline browser. Never serve archive
// markup in the reader origin or let it execute code or contact other sites.
const {chromium}=require('playwright');
const fs=require('node:fs');
(async()=>{
  const html=fs.readFileSync(0);
  const browser=await chromium.launch();
  try{
    const page=await browser.newPage({javaScriptEnabled:false,serviceWorkers:'block',
      viewport:{width:960,height:760},locale:'he-IL'});
    await page.route('**/*',route=>{
      if(route.request().url()!=='https://archive.invalid/' || !route.request().isNavigationRequest())
        return route.abort();
      return route.fulfill({body:html,contentType:'text/html; charset=utf-8',
        headers:{'Content-Security-Policy':"default-src 'none'; style-src 'unsafe-inline'; img-src data:; base-uri 'none'; form-action 'none'"}});
    });
    await page.goto('https://archive.invalid/',{timeout:8000});
    await page.evaluate(css=>{
      const style=document.createElement('style');
      style.textContent=css;
      document.head.append(style);
    },`
      body{font:20px/1.65 Arial,sans-serif;color:#26374b;margin:32px;overflow-wrap:anywhere}
      img,table{max-width:100%} img:not([src^="data:"]),iframe,video,nav,dialog,form{display:none!important}
      *{animation:none!important;transition:none!important}
    `);
    // Keep the publisher's article structure when available, without unrelated menus.
    const box=await page.evaluate(()=>{
      const candidates=Array.from(document.querySelectorAll('article,main,[role=main],[itemprop=articleBody],.entry-content,.elementor-widget-theme-post-content'));
      const usable=candidates.filter(n=>n.offsetWidth>300 && n.innerText.trim().length>180);
      const best=usable.sort((a,b)=>b.innerText.length-a.innerText.length)[0]||document.body;
      if(!best.innerText.trim()&&!best.querySelector('img[src^="data:"]'))return null;
      const r=best.getBoundingClientRect();
      return {x:Math.max(0,r.x-12),y:Math.max(0,r.y-12),width:Math.max(r.width,best.scrollWidth)+24,height:Math.max(r.height,best.scrollHeight)+24};
    });
    if(!box || box.height>30000 || box.width>2600 || box.height*box.width>30000000)throw Error('No usable snapshot');
    const png=await page.screenshot({fullPage:true,clip:box,timeout:9000});
    process.stdout.write(png);
  }finally{await browser.close()}
})().catch(()=>{process.exitCode=1});
