/* Use the isolated Reader described in ../README.md. The shared bookmark on
   31982 redirects to the unified site. Keep testing the classic UI separately. */
const assert = require('node:assert/strict');
const {execFileSync} = require('node:child_process');
const path = require('node:path');
const {chromium, webkit} = require(path.join(execFileSync('npm',['root','-g'],{encoding:'utf8'}).trim(),'playwright'));
process.env.MUNICIPAL_READER_PORT ||= '32042';
const {home,example}=require('./reader-url.cjs');
const unifiedOrigin='http://127.0.0.1:31990/';
const unified=unifiedOrigin+'_account/reader/';
const {monitorMap, verifiedWorkflow,nativeImage}=require('./map-retry.cjs');
const {observeExperience}=require('../../municipal_website/deployment/verification/journeys_v2/recovery.cjs');
async function check(browserType,phone,sizes){
  const browser = await browserType.launch({headless:true});
  try {
    const errors=[], cancellations=[];
    let page,frame,publishedLinks,verifyMap,lookup,overview;
    async function freshPage(){
      // Give a replay its own browser context, including an empty HTTP cache.
      if(page)await page.context().close();
      page=await browser.newPage({viewport:{width:sizes[0][0],height:sizes[0][1]},
        locale:'he-IL',timezoneId:'Asia/Jerusalem',isMobile:phone,hasTouch:phone});
      page.setDefaultTimeout(10000);
      lookup=await monitorMap(page,errors,cancellations);
      verifyMap=observeExperience(page,lookup);
      page.on('response',r=>{if((r.url().startsWith(home)||r.url().startsWith(unifiedOrigin))&&r.status()>=400)
        errors.push(r.status()+' '+new URL(r.url()).pathname);});
      page.on('request',req=>{
        const url=new URL(req.url());
        if(['localhost','127.0.0.1'].includes(url.hostname) && url.port==='8769')
          errors.push('Unexpected request to existing website');
      });
      const health = await page.request.get('http://127.0.0.1:31981/reader-health');
      const live=await health.json();
      assert.equal(live.app,'municipal-reader');
      assert.equal(live.connected,true);
      const response=await page.request.get(home+'api/presentation?research=1&progress_preview=1');
      assert.equal(response.status(),200);
      publishedLinks=(await response.json()).resident_decision_context;
      frame=page.frameLocator('main > iframe');
    }
    await freshPage();
    const checkFlow=(name,run)=>verifiedWorkflow(name,async()=>{
      overview=null;
      await run();
      verifyMap(errors,undefined,overview);
    },errors,cancellations,freshPage);
    const find=q=>frame.locator(q).first();
    const click=q=>find(q).click();
    const load=async()=>{
      await page.goto(example,{waitUntil:'domcontentloaded',timeout:45000});
      await find('#rag-dashboard[data-reader-ready=true]').waitFor({state:'attached',timeout:45000});
      await find('.r-title').waitFor();
      await page.locator('#reader-welcome').waitFor({state:'hidden'});
    };
    const current=()=>find('#narrative-timeline-detail').getAttribute('data-episode-id');
    // The published links, not the number painted on a button, are the
    // reference for the actual list that opens from either map layout.
    const linkedIds=id=>publishedLinks[id].links.map(link=>link.other);
    const mapButton=phone?'.r-mobile-map':'.r-open-map';
    const mapReturn=phone?'.rm-open-decision':'.rm-return';
    const rendered=async()=>{
      try{
        await find('#narrative-map[data-map-render="rendered"]').waitFor({state:'attached',timeout:32000});
      } catch(e){
        const state=await find('#layout-govmap').evaluate(frame=>{
          const map=frame.contentWindow.municipalMapState;
          return {state:map?.status,focus:map?.focus?.kind,reason:map?.fallback_reason,box:[frame.clientWidth,frame.clientHeight],
            host:frame.parentElement.dataset.mapRender,level:map?.level,geometries:map?.geometries?.length};
        });
        console.error('Map did not render',state,errors);
        throw e;
      }
    };
    const waitMap=async()=>{
      await find('body.map-expanded #layout-govmap').waitFor();
      await find('.pt-decision-map:not([hidden]) .pt-map-why:visible').waitFor();
      await find('.protocolLayerMenu .rm-filter-input').waitFor({state:'attached'});
      await rendered();
    };
    const openMap=async (which=mapButton)=>{await click(which);await waitMap();};
    let initialId;
    await checkFlow('decision and linked places',async()=>{
      await load();
      const initial=await find('.r-title').innerText();
      initialId=await current();
      assert.ok(initialId && initial.length>4);
      assert.ok((await page.title()).includes(initial));
      console.log(browserType.name(), 'initial record',initialId);
      for(const [width,height] of sizes){
        // Let WebKit finish the previous layout before changing orientation.
        await page.evaluate(()=>new Promise(resolve=>requestAnimationFrame(()=>requestAnimationFrame(()=>resolve()))));
        await page.setViewportSize({width,height});
        await page.waitForTimeout(250);
        const result=await find('#rag-dashboard').evaluate(root=>{
          const q=sel=>root.querySelector(sel);
          const rect=sel=>q(sel).getBoundingClientRect();
          const overflow=Array.from(root.querySelectorAll('.SearchHeader,.dashboardGrid,.mainCivicWorkspace,.pt-bar,.pt-modes,.pt-selected-decision,.pt-section p,.r-title,.layoutSectionNav'))
            .filter(n=>n.clientWidth>0 && n.scrollWidth>n.clientWidth+2).map(n=>n.className);
          const trigger=q('.r-open-map'), button=rect('.r-open-map'), guide=rect('#pt-record-guidance');
          return {width:root.ownerDocument.documentElement.scrollWidth,overflow,
            contextual:root.querySelectorAll('.r-open-map').length===1 &&
              trigger.parentNode===q('#pt-record-guidance').parentNode && !!trigger.closest('.pt-bar') &&
              button.width>0 && button.left>=guide.right && button.left-guide.right<=12 &&
              Math.abs(button.y-guide.y)<=2 && trigger.getAttribute('aria-controls')==='narrative-map',
            buttonHeight:button.height,barHeight:rect('.pt-bar').height,
            mapHidden:q('#narrative-map').inert && rect('#layout-govmap').height>0 &&
              root.ownerDocument.defaultView.getComputedStyle(q('#layout-govmap')).visibility==='hidden',
            titleY:rect('.r-title').top,headerY:rect('.SearchHeader').bottom,
            nav:rect('.layoutSectionNav').height>0,
            buttons:[...root.querySelectorAll('.layoutSectionNav button')].map(n=>n.getBoundingClientRect().height).filter(Boolean)};
        });
        assert.ok(result.width<=width+1 && result.titleY>=result.headerY && result.titleY<height,JSON.stringify(result));
        assert.deepEqual(result.overflow,[]);
        assert.equal(result.nav,phone);
        assert.ok(result.contextual && result.mapHidden && result.barHeight<=100,JSON.stringify(result));
        if(phone)assert.ok(result.buttonHeight>=44 && result.buttons.length===3 && result.buttons.every(h=>h>=44));
        console.log(width+'x'+height,'title and controls fit');
      }
      await page.setViewportSize({width:sizes[0][0],height:sizes[0][1]});
      const published=await linkedIds(initialId);
      assert.equal(published.length,2);
      assert.equal(await find('.r-related-count').textContent(),String(published.length));
      await openMap();
      await page.waitForTimeout(650);
      for(const [width,height] of sizes) {
        // Let WebKit finish the previous layout before changing orientation.
        await page.evaluate(()=>new Promise(resolve=>requestAnimationFrame(()=>requestAnimationFrame(()=>resolve()))));
        await page.setViewportSize({width,height});
        await page.waitForTimeout(280);
        const result=await find('#rag-dashboard').evaluate(root=>{
          const box=q=>root.querySelector(q).getBoundingClientRect();
          const frame=box('#layout-govmap'),tools=root.querySelector('.protocolMapActions');
          const view=root.ownerDocument.defaultView;
          const reachable=selector=>{
            const b=box(selector);
            return b.width>0 && b.x>=0 && b.right<=view.innerWidth+1 && b.top>=0 && b.bottom<=view.innerHeight+1 &&
              !!root.ownerDocument.elementFromPoint(b.x+b.width/2,b.y+b.height/2)?.closest(selector);
          };
          // Only the density selector may move to a second row.
          const primary=[...tools.children].filter(n=>n.clientWidth && !n.matches('.mapDensity')).map(n=>n.getBoundingClientRect());
          const bottom=Math.max(...primary.map(b=>b.bottom)),top=Math.min(...primary.map(b=>b.top));
          const density=box('.protocolMapActions .mapDensity');
          const rows=density.top>=bottom-1?2:1;
          const clipped=[...root.querySelectorAll('.protocolMapActions,.rm-tabbar,.rm-summary,.SearchHeader,.rm-quick,.rm-details,.layoutSectionNav')]
            .filter(n=>n.clientWidth>0 && n.scrollWidth>n.clientWidth+2).map(n=>n.className);
          return {height:Math.round(frame.height),width:Math.round(frame.width),toolbar:tools.clientHeight,
            primary:bottom-top,density:density.height,rows,clipped,
            viewport:view.innerWidth,scroll:root.ownerDocument.documentElement.scrollWidth,
            inView:frame.top>=0 && frame.bottom<=view.innerHeight+1 && frame.left>=0 && frame.right<=view.innerWidth+1,
            reachable:reachable('.rm-related') && reachable(box('.rm-return').width?'.rm-return':'.rm-open-decision')};
        });
        assert.equal(result.scroll,result.viewport);
        assert.deepEqual(result.clipped,[],JSON.stringify(result));
        assert.ok(result.primary>0 && result.primary<=52 && result.density>0 && result.density<=52 &&
          result.toolbar<=52*result.rows,JSON.stringify(result));
        assert.ok(result.height>height*.40 && result.width>=width*.50 && result.inView && result.reachable,JSON.stringify(result));
        if(phone && width>height){
          assert.ok(result.height>=height-1,JSON.stringify(result));
        }
        console.log(width+'x'+height,'map',result.width+'x'+result.height,'related button reachable');
      }
      await page.setViewportSize({width:sizes[0][0],height:sizes[0][1]});
      assert.match(await find('.rm-related').textContent(),/החלטות קשורות \(2\)/);
      await page.waitForTimeout(600);
      await rendered();
      await click('.rm-related');
      await find('.r-related[aria-pressed=true]').waitFor();
      const ids=await frame.locator('.nTimelineEvent:visible').evaluateAll(rows=>rows.map(row=>row.dataset.episodeId));
      assert.deepEqual(ids.sort(),[initialId,...published].sort());
      await click('.nTimelineEvent[data-episode-id="'+published[1]+'"]:visible');
      await find('.nTimelineEvent.active[data-episode-id="'+published[1]+'"]').waitFor();
      await openMap();
      const relatedMap='.pt-decision-map[data-mode=native]';
      await find(relatedMap+' .rm-legend>span:not(.rm-hint):visible').waitFor();
      assert.equal(await frame.locator(relatedMap+' select').count(),0);
      // The three linked decisions in this fixture describe the same street.
      assert.equal(await find('#layout-govmap').evaluate(el=>
        el.contentWindow.municipalMapState.focus.shapes.filter(s=>!s.background).length),1);
      await click('.pt-map-why');
      await find('.pt-map-sources[open] article').waitFor();
      assert.equal(await frame.locator('.pt-map-sources[open] article').count(),2);
      await click('.pt-map-sources[open] header button');
      await click(mapReturn);
      await click('.nTimelineEvent[data-episode-id="'+initialId+'"]:visible');
      await click('.pt-selected-mode');
      assert.equal(await current(),initialId);
      if(!phone){
        await openMap();
        await click('.rm-source');
        await find('#narrative-reading:visible').waitFor();
        assert.equal(await frame.locator('body.map-expanded').count(),0);
      }
      console.log('Map selected the published links, compared two decisions and returned to the reader');
      await page.locator('a.skip-link').focus();
      await page.keyboard.press('Enter');
      await find('.r-title:focus').waitFor();
      await click('.r-progress');
      await find('.pt-stage:visible').waitFor();
      assert.ok(await frame.locator('.pt-stage:visible').count()>=2);
      await find('.timelineResearchControls:has(#pt-guidance) .r-open-map').waitFor();
      await click('#pt-guidance summary');
      await click('#pt-guidance[open] .rq-menu-close');
      await find('#pt-guidance:not([open]) summary:focus').waitFor();
      await page.setViewportSize(phone?{width:375,height:667}:{width:1024,height:675});
      await page.waitForTimeout(300);
      const position=()=>find('.mainCivicWorkspace').evaluate(n=>n.scrollTop+window.scrollY);
      await find('.mainCivicWorkspace').evaluate(n=>{n.scrollTop=n.scrollHeight;window.scrollTo(0,document.documentElement.scrollHeight);});
      await page.waitForTimeout(150);
      const y=await position();
      assert.ok(y>50,'The timeline should scroll on a short screen');
      // Click the visible sticky control without implicitly scrolling it into view.
      const rect=await find(mapButton).boundingBox();
      await page.mouse.click(rect.x+rect.width/2,rect.y+rect.height/2);
      await waitMap();
      await find('.pt-decision-map[data-mode=progress] select:visible').waitFor();
      assert.match(await find(mapReturn).innerText(),/ציר ההתקדמות/);
      assert.equal(await find('.rm-loading').isVisible(),false);
      await click(mapReturn);
      await find(mapButton+':focus').waitFor();
      await find('.r-progress[aria-pressed=true]').waitFor();
      await page.waitForTimeout(150);
      assert.ok(Math.abs(await position()-y)<=1,'Map return should restore the timeline scroll position');
      console.log('Timeline questions and map return restored focus and scroll',y);
      await page.setViewportSize({width:sizes[0][0],height:sizes[0][1]});
      await click('.r-related');
      await find('.nTimelineEvent:not(.active):visible').waitFor();
      await click('.nTimelineEvent:not(.active):visible');
      await click('.pt-selected-mode');
      await find('.r-title').waitFor();
      assert.notEqual(await current(),initialId);
      console.log('Timeline, related selection and skip link OK');
    });
    await checkFlow('sources, questions and archive',async()=>{
      await load();
      if(phone)await click('#layout-decision-sources');
      await click('.layoutSnapshotZoom:visible');
      await find('#source-snapshot-dialog[open] img').waitFor();
      await click('.r-zoom button');
      assert.ok(await find('.layoutSourcePreviewBody').evaluate(e=>e.scrollWidth>e.clientWidth));
      await click('#source-snapshot-dialog>header button');
      if(phone && await find('#layout-compact-drawer').isVisible())await click('#layout-compact-drawer>header button');
      if(!phone){
        await click('button.nSourceButton:visible');
        const href=await find('#narrative-source a').getAttribute('href');
        const response=await page.request.get(new URL(href,home).href);
        assert.equal(response.status(),200);
        assert.match(response.headers()['content-type'],/pdf/);
        await response.dispose();
        await click('#narrative-evidence-close');
      }
      await click(mapButton);
      await find('#layout-govmap:visible').waitFor();
      assert.equal(await find(mapButton).getAttribute('aria-expanded'),'true');
      await waitMap();
      await click('.protocolLayerMenu summary');
      await find('.protocolLayerMenu[open] label').waitFor();
      await click('.protocolLayerMenu summary');
      console.log('Source preview, zoom and map layer controls OK');
      if(phone)await click(mapReturn);
      await click(phone?'.r-mobile-questions':'.r-questions');
      // The docked answer belongs to ordinary questions. Reviewed questions
      // use the search dropdown and have a separate citation workflow.
      await click('.pt-subject-choice:not([data-subject="reviewed"]):visible');
      await click('.layoutQuestions[open] .layoutQuestion:visible');
      await find('.pt-docked-answer[open] .qaContent').waitFor();
      const offset=await find('.pt-docked-answer[open]').evaluate(n=>n.getBoundingClientRect().top-n.parentElement.getBoundingClientRect().top);
      assert.ok(offset>=0 && offset<=5,'Answer must start at the top of the panel');
      // The active search match must appear once, with a working map return.
      const question=await find('.pt-docked-answer[open] h2').innerText();
      assert.ok(await find('#ask-playground-form').evaluate(form=>{
        const style=node=>node.ownerDocument.defaultView.getComputedStyle(node);
        const overlay=form.querySelector('.searchMatchText');
        return !overlay.offsetHeight ||
          (style(form.querySelector('input')).color==='rgba(0, 0, 0, 0)' && style(overlay).whiteSpace==='nowrap');
      }));
      await click(mapButton);
      await find('body.map-expanded #layout-govmap').waitFor();
      await rendered();
      await page.waitForTimeout(550);
      await click(mapReturn);
      assert.equal(await find('.pt-docked-answer[open] h2').innerText(),question);
      await click('dialog[open] .qaClose');
      await find('.r-title').waitFor();
      assert.equal(await current(),initialId);
      await find('#ask-question').fill('ארנונה');
      await find('#municipal-menu-matches [data-group]').waitFor();
      await click('#municipal-menu-matches a[data-kind=decision]');
      await find('#municipal-search-dropdown').waitFor({state:'hidden'});
      await find('.r-title').waitFor();
      await page.waitForTimeout(350);
      const taxId=await current();
      assert.notEqual(taxId,initialId);
      if(phone)await click('[data-section=discovery]');
      else if(await find('#narrative-toggle-discovery').getAttribute('aria-expanded')==='false')
        await click('#narrative-toggle-discovery');
      // The panel can be visible while its All decisions list is collapsed.
      const allDecisions=find('.rm-all-decisions:not([open]) > summary');
      if(await allDecisions.isVisible())await allDecisions.click();
      await click('.nStoryChoice[data-item-kind=record]:visible strong');
      await page.waitForTimeout(350);
      assert.notEqual(await current(),taxId);
      assert.equal(await find('#ask-question').inputValue(),'');
      if(phone) {
        await click('.r-previous');
        await page.waitForTimeout(450);
        assert.equal(await current(),taxId);
      }
      console.log('Question return, grouped search, selection and search clearing OK');
      await find('#narrative-municipality').selectOption('municipality-afula');
      // This crosses to the separate live archive, with its own full page load.
      await page.waitForURL(url=>url.port==='31981'&&url.searchParams.get('municipality')==='municipality-afula',
        {waitUntil:'domcontentloaded',timeout:45000});
      await find('[data-progress-view=uncovered] .nTimelineEvent:visible').waitFor({timeout:45000});
      await find('.timelineHeader .r-open-map:visible').waitFor();
      const ratio=await find('.nTimelineEvent:visible').evaluate(n=>n.clientWidth/n.closest('.timelinePanel').clientWidth);
      assert.ok(ratio>.80,'Fallback decisions should be full-width');
      const afula=await find('.nTimelineEvent:visible').innerText();
      await click(mapButton);
      await find('#narrative-map[data-map-render=rendered][data-map-provider=govmap]').waitFor();
      await click(mapReturn);
      assert.equal(await find('.nTimelineEvent:visible').innerText(),afula);
      await find('#narrative-municipality').selectOption('municipality-akko');
      await find('.r-archive:visible').waitFor();
      await page.waitForURL(u=>u.searchParams.get('municipality')==='municipality-akko');
      await page.goBack({waitUntil:'domcontentloaded'});
      await find('#rag-dashboard[data-municipality-id=municipality-afula]').waitFor({state:'attached'});
      await find('.nTimelineEvent:visible').waitFor();
      await page.goForward({waitUntil:'domcontentloaded'});
      await find('#rag-dashboard[data-municipality-id=municipality-akko]').waitFor({state:'attached'});
      await find('.r-archive:visible').waitFor();
      await find('.r-empty .r-open-map:visible').waitFor();
      // In the archive, a municipality without decision locations opens
      // the public orientation map. No decision polygon is expected here.
      await click(mapButton);
      const hint=find('.rm-context:not([hidden]) .rm-hint:visible');
      await hint.waitFor();
      assert.match(await hint.innerText(),/לא נקבע מיקום מדויק/);
      await find('#narrative-map[data-map-render=fallback][data-map-focus=default][data-map-scope=municipality-overview]').waitFor();
      const embedded=frame.frameLocator('#layout-govmap').locator('#fallback');
      await embedded.waitFor({state:'visible'});
      const provider=await (await embedded.elementHandle()).contentFrame();
      await provider.waitForURL(url=>url.origin==='https://www.govmap.gov.il',{waitUntil:'commit'});
      // History can leave an earlier overview finishing in another frame.
      // Use completed requests from the visible document, including cached tiles.
      const loaded=map=>map?.images.has(0)&&map.catalogue.some(c=>c.valid&&c.done&&c.status===200);
      const deadline=Date.now()+10000;
      while(!loaded(lookup.instance(provider))&&Date.now()<deadline)await page.waitForTimeout(70);
      overview=lookup.instance(provider);
      assert(loaded(overview),
        'Missing street imagery or catalogue in archive overview');
      const archiveMap=await find('#layout-govmap').boundingBox();
      assert.ok(archiveMap.width>sizes[0][0]*.9,'Archive map uses the available width');
      await click('.rm-open-decision');
      await click('.r-archive');
      await find('.layoutCollectionOverview[open] .layoutDocumentLink').waitFor();
      assert.ok(await find('#municipal-document-search').isVisible());
      const search=find('#municipal-document-search'),term='עירייה';
      const response=page.waitForResponse(r=>{
        const url=new URL(r.url());
        return url.pathname==='/context-api/corpus'&&url.searchParams.get('q')===term;
      });
      await search.fill(term);await search.press('Enter');
      const {results}=await (await response).json();
      const links=frame.locator('#municipal-document-results[data-corpus-state=ready] a.layoutDocumentLink');
      await links.first().waitFor();
      assert.deepEqual(await links.evaluateAll(ns=>ns.map(n=>n.dataset.documentId)),results.map(r=>r.id));
      // The public-facing local Reader consumes the municipality parameter
      // and normalizes the home URL once the selected city has loaded.
      const [arrival]=await Promise.all([
        page.waitForResponse(r=>r.request().isNavigationRequest()&&r.frame()===page.mainFrame()&&
          r.url()===unified+'?municipality=municipality-katzrin'),
        find('#narrative-municipality').selectOption('municipality-katzrin')
      ]);
      assert.equal(arrival.status(),200);
      await page.waitForURL(unified);
      await page.locator('#reader-home:visible #near-latest .choice').first().waitFor();
      await page.locator('#reader-home:visible #near-search').waitFor();
      assert.equal(page.url(),unified);
      console.log('Afula full-width records, archive history, Akko documents and return to Katzrin OK');
    });
    // Exercise a record with a municipal boundary only, then one published
    // in the catalogue without a corresponding stage in the timeline file.
    const direct=async id=>{
      const params=new URLSearchParams({research:'1',municipality:'municipality-katzrin',view:'records',
        scope:'record:'+id,event:'record-'+id,record:id});
      await page.goto(home+'progress-timeline/?'+params,{waitUntil:'domcontentloaded',timeout:45000});
      await find('#rag-dashboard[data-reader-ready=true]').waitFor({state:'attached',timeout:45000});
      await find('.r-title').waitFor();
      await page.locator('#reader-welcome').waitFor({state:'hidden'});
      assert.equal(await current(),id);
    };
    await checkFlow('boundary and layers',async()=>{
      const single='intake-kz-jubilee-tax-arrears';
      await direct(single);
      assert.deepEqual(await linkedIds(single),[]);
      assert.equal(await find('.r-related').isVisible(),false);
      const type=await find('.pt-selected-decision').evaluate(panel=>{
        const styles=q=>panel.ownerDocument.defaultView.getComputedStyle(panel.querySelector(q));
        return {title:parseFloat(styles('.r-title').fontSize),text:parseFloat(styles('.pt-decision-summary p').fontSize),
          color:styles('.pt-decision-summary p').color,paper:styles('.r-title').getPropertyValue('--paper').trim()};
      });
      assert.ok(type.title>=20 && type.title<=23 && type.text===(phone?15.5:16),JSON.stringify(type));
      assert.equal(type.color,'rgb(73, 92, 116)');
      assert.equal(type.paper,'#f7f9fc');
      await openMap();
      assert.equal(await find('.rm-related').isVisible(),false);
      await rendered();
      const mapSize=await find('#layout-govmap').boundingBox();
      console.log('Tax decision',type.title+'px heading',type.text+'px body','map',mapSize.width+'x'+mapSize.height);
      await click('.protocolLayerMenu summary');
      const filter=find('.rm-filter-input');
      await filter.fill('xyz987');
      await find('.rm-clear:visible').waitFor();
      assert.equal(await frame.locator('.protocolMapPopover label:visible').count(),0);
      const geometryCount=()=>find('#layout-govmap').evaluate(n=>n.contentWindow.municipalMapState.geometries.length);
      const baseline=await geometryCount();
      assert.ok(baseline>0);
      await filter.fill('שכונות');
      const matching='.protocolMapPopover label:visible';
      assert.equal(await frame.locator(matching).count(),1);
      const check=find(matching+' input');
      const layerSize=Number(await find(matching+' .rm-count').textContent());
      const before=await check.isChecked();
      await click(matching);
      assert.equal(await check.isChecked(),!before);
      await rendered();
      const after=await geometryCount();
      assert.ok(layerSize>0 && Math.abs(after-baseline)===layerSize,'GovMap displays the chosen layer');
      console.log('GovMap geometries before and after selecting the layer',baseline,after);
      await filter.fill('');
      await page.keyboard.press('Escape');
      await find('body.map-expanded .protocolLayerMenu:not([open])').waitFor();
      if(!phone){
        const shortcut=find('.rm-quick button:has-text("שכונות")');
        assert.equal(await shortcut.getAttribute('aria-pressed'),String(!before));
        await shortcut.click();
        await find('.rm-quick button[aria-pressed="'+before+'"]:has-text("שכונות")').waitFor();
      }
      const aerial=find('.protocolAerial');
      const prior=await aerial.getAttribute('aria-pressed');
      const owner=await (await find('#layout-govmap').elementHandle()).contentFrame();
      const expected=prior==='true'?'street':'aerial';
      const [image]=await Promise.all([
        page.waitForResponse(res=>nativeImage(res)===expected&&res.request().frame().parentFrame()===owner),
        aerial.click()
      ]);
      assert.equal(await image.finished(),null);
      assert.notEqual(await aerial.getAttribute('aria-pressed'),prior);
      await rendered();
      const verifyBackground=async active=>{
        assert.deepEqual(await owner.evaluate(()=>{
          const {provider,status,background}=window.municipalMapState;
          return [provider,status,background];
        }),['govmap','rendered',active?1:0]);
      };
      await verifyBackground(prior!=='true');
      await aerial.click();
      assert.equal(await aerial.getAttribute('aria-pressed'),prior);
      await rendered();
      await verifyBackground(prior==='true');
      await click('.protocolMapActions>button.protocolMapIcon');
      await find('#protocol-map-info[open]').waitFor();
      await click('#protocol-map-info .protocolMapInfoHeader button');
      await click(mapReturn);
      assert.equal(await current(),single);
      assert.equal(await find('#layout-govmap').isVisible(),false);
      if(phone){
        await openMap();
        await click('.rm-search');
        await find('#ask-question:focus').waitFor();
      }
      console.log('Zero linked decisions, layer search, neighborhood toggle, aerial view and map information OK');
    });
    await checkFlow('new decision',async()=>{
      const newer='intake-kz-noam-wing-nov';
      await direct(newer);
      const date=await find('.r-date').textContent(), title=await find('.r-title').textContent();
      await openMap();
      await page.waitForTimeout(500);
      await click('.pt-map-why');
      const caption=await find('.pt-map-sources[open] article h3').textContent();
      assert.ok(caption.includes(date) && caption.includes(title),caption);
      assert.equal((await linkedIds(newer)).length,1);
      await click('.pt-map-sources[open] header button');
      await click('.rm-related');
      await find('.nTimelineEvent:not(.active):visible').waitFor();
      assert.equal(await frame.locator('.nTimelineEvent:visible').count(),2);
      console.log('Newer record kept its own date, title and one linked decision');
    });
    // Opening additional details must not replace the answer or its sources.
    const loan='אושרה הלוואה של כ־5.37 מיליון ש״ח לגגות. מה מממן את שאר הפרויקט?';
    const answer='dialog.pt-docked-answer[open]';
    const action=answer+' .pt-details-button';
    const popup='#pt-question-details:modal';
    const closePopup=popup+' .qaClose';
    const readingPosition=()=>find(answer).evaluate(node=>{
      const sources=document.querySelector('.pt-question-sources');
      return {
        y:window.scrollY, workspace:document.querySelector('.mainCivicWorkspace').scrollTop,
        sources:sources.scrollTop, expanded:sources.classList.contains('r-unfold'),
        heading:node.querySelector('h2').textContent, search:document.querySelector('#ask-question').value,
        title:document.title, record:document.querySelector('#narrative-timeline-detail').dataset.episodeId
      };
    });
    await checkFlow('question navigation',async()=>{
      await load();
      await find('#ask-question').fill(loan);
      await click('#municipal-menu-matches a[data-kind=question]');
      await find(action).waitFor();
      await page.waitForTimeout(400);
      const url=page.url();
      const originalText=await find(answer+' .qaContent .pt-section').elementHandle();
      const originalSource=await find('.pt-question-sources .pt-source-group').elementHandle();
      if(phone)await click('.pt-question-sources .r-source-toggle');
      await find(action).evaluate((n,compact)=>{
        // Measure the visible header. Its action moved above the title, so a
        // fixed 42px scroll hides the button and Playwright scrolls BEFORE click.
        const workspace=document.querySelector('.mainCivicWorkspace');
        const edge=compact ? document.querySelector('.SearchHeader').getBoundingClientRect().bottom :
          workspace.getBoundingClientRect().top + (parseFloat(getComputedStyle(workspace).scrollPaddingTop)||0);
        const room=Math.floor(n.getBoundingClientRect().top-edge)-2;
        if(compact)window.scrollTo(0,window.scrollY+Math.min(57,room));
        else {
          workspace.scrollTop+=Math.min(42,room);
          document.querySelector('.pt-question-sources').scrollTop=310;
        }
      },phone);
      const beforeDetails=await readingPosition();
      assert.equal(beforeDetails.heading,loan);
      assert.equal(beforeDetails.search,loan);
      assert.ok(phone ? beforeDetails.y>0 && beforeDetails.expanded : beforeDetails.workspace>0 && beforeDetails.sources>0);
      async function unchanged(){
        assert.deepEqual(await readingPosition(),beforeDetails);
        // Check the same live elements, even if a rebuild would look identical.
        for(const handle of [originalText,originalSource])assert.ok(await handle.evaluate(n=>n.isConnected));
      }
      async function returned(){
        await find(popup).waitFor({state:'hidden'});
        await find(action+':focus').waitFor();
        await page.waitForTimeout(150);
        assert.equal(page.url(),url);
        await unchanged();
      }
      for(const exit of ['close','escape','back','outside',...(phone ? ['touch'] : [])]){
        // Wait for the browser to paint the scrolled position, then compare
        // the visible answer both before and after each interaction.
        await find(action).evaluate(()=>new Promise(resolve=>requestAnimationFrame(()=>requestAnimationFrame(()=>resolve()))));
        await unchanged();
        if(exit==='touch')await find(action).tap();
        else await click(action);
        await find(closePopup).waitFor();
        await unchanged();
        const rect=await find(popup).boundingBox();
        assert.ok(rect.height<page.viewportSize().height*.75 && rect.x>0);
        if(exit==='close'){
          const detailsUrl=page.url();
          for(const fragment of ['summary','stage']){
            const link=popup+' a[href*="#'+fragment+'="]';
            await click(link);
            await page.waitForURL(u=>u.hash.startsWith('#'+fragment+'='));
            await unchanged();
            await click(closePopup);
            await find(link+':focus').waitFor();
            assert.equal(page.url(),detailsUrl);
          }
          await click(closePopup);
        }else if(exit==='touch')await find(closePopup).tap();
        else if(exit==='escape')await page.keyboard.press('Escape');
        else if(exit==='outside')await page.mouse.click(5,18);
        else await page.goBack();
        await returned();
      }
      await page.goForward();
      await find(closePopup).waitFor();
      await unchanged();
      await click(closePopup);
      await returned();
      if(!phone){
        // A question has a return-to-answer control instead of the decision's
        // map explanation. Verify the rendered map in this context.
        await click(mapButton);
        await find('body.map-expanded #layout-govmap').waitFor();
        await rendered();
        assert.equal(await find('.rm-return').innerText(),'חזרה לתשובה');
        await click(action);
        await click(closePopup);
        await find(action+':focus').waitFor();
        assert.ok(await find('body.map-expanded #layout-govmap').isVisible());
        assert.equal((await readingPosition()).heading,loan);
      }
      console.log('Question search, nested links, Close, Escape, Back, Forward, backdrop and reading positions OK');
    });
    await checkFlow('menu return',async()=>{
      // A menu answer also has a separate return to the previous decision.
      await load();
      await click(phone?'.r-mobile-questions':'.r-questions');
      await click('.layoutQuestions[open] button:text-is("שאלות על החלטות")');
      await click('.layoutQuestions[open] .pt-subject-choice[data-subject="environment"]');
      await find('.pt-subject-filter:visible').fill('5.37');
      await frame.locator('.layoutQuestion:visible').filter({hasText:loan}).click();
      await click(action);
      await click(closePopup);
      await find(action+':focus').waitFor();
      assert.equal((await readingPosition()).heading,loan);
      await click(answer+' .qaClose');
      await find('.r-title').waitFor();
      assert.equal(await current(),initialId);
      // The returned decision can still be loading its map. Exercise that
      // same viewer before assessing any provider response from this journey.
      await openMap();
      assert.equal(await current(),initialId);
      console.log('Menu question and prior decision restored at the correct steps');
    });
    console.log(browserType.name(),'all workflow assertions passed');
    assert.deepEqual(errors,[]);
    console.log('All workflows completed cleanly. GovMap catalogue cancellations recorded:',cancellations.length);
  } finally {
    await browser.close();
  }
}
(async()=>{
  let desktopFailure;
  try {await check(chromium,false,[[1440,900],[1366,768],[1280,720],[1024,768],[901,720],[1920,1080]]);} catch(err){desktopFailure=err;console.error('Desktop check failed:',err.message);}
  await check(webkit,true,[[390,844],[320,568],[320,640],[350,720],[360,740],[430,932],[768,1024],[568,320],[844,390]]);
  if(desktopFailure)throw desktopFailure;
})().catch(e=>{console.error(e);process.exitCode=1;});
