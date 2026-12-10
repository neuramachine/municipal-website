// Collect candidates for a source review. This command never publishes a marker.
// NODE_PATH=$(npm root -g) node find-place.cjs 'short place or address' 'city' > candidates.json
const {chromium}=require('playwright');

async function lookup(place,city) {
  const query=place+' '+city;
  const report={query,govmap:[],google:[]};
  const normalize=s=>s.normalize('NFKC').replace(/["״׳']/gu,'').replace(/[^\p{L}\d]+/gu,' ').trim();
  try{
    const response=await fetch('https://www.govmap.gov.il/api/search-service/autocomplete',{
      method:'POST',headers:{'Content-Type':'application/json'},signal:AbortSignal.timeout(18000),
      body:JSON.stringify({searchText:query,language:'he',isAccurate:false,maxResults:12})
    });
    if(!response.ok)throw Error('HTTP '+response.status);
    const body=await response.json();
    report.govmap=[...(body.results||[]),...(body.suggestions||[])].map(({id,text,type,shape})=>({id,text,type,shape}));
  }catch(error){report.govmap_error=error.message;}
  // A municipality name in a suggestion is insufficient for a numbered address.
  if(report.govmap.some(p=>p.shape && normalize(p.text)===normalize(query)))return report;
  const url='https://www.google.com/maps/search/?'+new URLSearchParams({api:1,query});
  report.google_query=url;
  const browser=await chromium.launch();
  try{
    const page=await browser.newPage({locale:'he-IL'});
    await page.goto(url,{waitUntil:'domcontentloaded',timeout:25000});
    // A Google map viewport (@lat,lon) is not a place's location.
    await page.waitForFunction(()=>location.href.includes('/maps/place/') ||
      [...document.querySelectorAll('a[href*="/maps/place/"]')].some(a=>a.getAttribute('aria-label')),
      null,{timeout:16000});
    const links=await page.locator('a[href*="/maps/place/"][aria-label]').evaluateAll(nodes=>
      nodes.map(a=>({name:a.getAttribute('aria-label'),url:a.href})));
    if(page.url().includes('/maps/place/')){
      const title=page.locator('h1').first();
      await title.waitFor({timeout:5000});
      links.unshift({name:await title.innerText(),url:page.url()});
    }
    const seen=new Set();
    for(const item of links){
      const coords=item.url.match(/!3d(-?[\d.]+)!4d(-?[\d.]+)/);
      if(!coords||!item.name||seen.has(item.url))continue;
      seen.add(item.url);
      report.google.push({...item,longitude:+coords[2],latitude:+coords[1]});
    }
  }catch(error){report.google_error=error.message.split('\n')[0];}
  finally{await browser.close();}
  return report;
}

if(process.argv.length!==4){console.error('Expected place and municipality as separate arguments');process.exitCode=2;}
else lookup(...process.argv.slice(2)).then(data=>console.log(JSON.stringify(data,null,2))).catch(error=>{
  console.error(error.message);process.exitCode=1;
});
