// Run against the loopback Reader with NODE_PATH=$(npm root -g).
// Fresh guest profile. Real catalogue, map and sources. Intercept searches
// immediately before transport to check scope without using a quota.
const {chromium,webkit}=require('playwright');
const assert=require('node:assert/strict');
const previous='http://127.0.0.1:31986',origin='http://127.0.0.1:31990',base=origin+'/_account/reader/';

async function test(browserType,width,height){
  const browser=await browserType.launch();
  try{
    const p=await browser.newPage({locale:'he-IL',viewport:{width,height},isMobile:width<800,hasTouch:width<800});
    const errors=[],sent=[];
    const get=s=>p.locator(s).first(),click=s=>get(s).click(),query=get('#top textarea');
    p.on('pageerror',e=>errors.push(e.message));
    p.setDefaultTimeout(23000);
    await p.route('**/context-api/ask',r=>{
      sent.push(r.request().postDataJSON());
      return r.fulfill({json:{status:'insufficient_evidence',results:[]}});
    });
    async function layout(){
      await p.evaluate(()=>document.fonts.ready);
      const problems=await p.evaluate(()=>{
        const bad=[];
        if(document.documentElement.scrollWidth>innerWidth+1)bad.push('page');
        for(const el of document.querySelectorAll('#near-layout,.nearby-picks,.news-copy,.suggestions,.brief,.facts,.brief button,#depth,#top .bar,.search,#heading')){
          if(el.clientWidth&&el.scrollWidth>el.clientWidth+3)bad.push([el.className||el.id,el.clientWidth,el.scrollWidth]);
        }
        const rects=[...document.querySelectorAll('#depth button,#depth .crumbs strong')]
          .map(el=>el.getBoundingClientRect()).filter(rect=>rect.width);
        rects.forEach((r,i)=>{
          if(r.right>innerWidth+1||r.left<-1)bad.push('offscreen');
          if(rects.slice(i+1).some(t=>Math.min(r.right,t.right)>Math.max(r.left,t.left)+1&&
            Math.min(r.bottom,t.bottom)>Math.max(r.top,t.top)+1))bad.push('overlap');
        });
        return bad;
      });
      assert.deepEqual(problems,[]);
    }

    await p.goto(origin+'/',{waitUntil:'domcontentloaded'});
    await get('#near-latest .choice').waitFor();
    assert.equal(p.url(),base);
    assert.equal(await p.evaluate(()=>!!window.localKatzrin),false);
    assert.equal((await p.request.get(base+'resident-guide.js')).status(),404);
    assert.equal((await p.request.get(previous+'/_account/guide/current/')).status(),403);
    assert.equal((await p.request.get(origin+'/_account/guide/current/')).status(),404);
    assert.equal(await p.locator('#near-latest .choice:visible').count(),width<800?1:3);
    if(width>800){
      const sidebar=get('#near-latest');
      await p.evaluate(()=>document.fonts.ready);
      const original=await sidebar.innerText();
      for(const viewport of [{width:1196,height:672},{width:1024,height:640},{width,height}]){
        await p.setViewportSize(viewport);
        await p.evaluate(()=>new Promise(resolve=>requestAnimationFrame(()=>requestAnimationFrame(resolve))));
        assert.equal(await sidebar.innerText(),original);
        assert.equal(await p.locator('#near-latest .choice:visible').count(),3);
        assert.ok(await sidebar.evaluate(el=>el.scrollHeight<=el.clientHeight&&el.scrollWidth<=el.clientWidth),
          'Home questions must fit beside the map at '+viewport.width+'x'+viewport.height);
      }
    }
    assert.equal(await get('.radius').isVisible(),false);
    const map=await get('#near-map').boundingBox();
    assert.ok(map.height>height*.35);
    await layout();
    assert.equal(await query.getAttribute('placeholder'),'מה תרצו לדעת?');
    assert.match(await get('#near-latest').innerText(),/מה כדאי לדעת בקצרין/);
    const latestBox=await get('#near-latest').boundingBox();
    await query.fill('ג');
    await get('#top .suggestions .line').waitFor();
    assert.ok(await get('#near-latest').isVisible());
    assert.deepEqual(await get('#near-latest').boundingBox(),latestBox);
    assert.deepEqual(await get('#near-map').boundingBox(),map);
    await query.fill('מעון');
    await get('.suggestions .line').waitFor();
    assert.match(await get('.suggestions').innerText(),/מתי ייפתח המעון/);
    assert.doesNotMatch(await get('.suggestions').innerText(),/סטודנט|תוצאות במאגר/);
    await query.fill('יובל');
    await get('[data-do=find-zone][data-key="zone-24424"]').waitFor();
    assert.equal(await p.locator('[data-do=find-zone]').count(),1);
    assert.ok(await p.locator('.suggestions .line').count()<=2);
    await layout();
    assert.doesNotMatch(await get('.suggestions').innerText(),/ארנונה|מגרש|תוצאות במאגר/);
    await click('[data-do=find-zone]');
    await get('#near-results .nearby-picks .choice').waitFor();
    assert.equal(await get('.all-nearby').getAttribute('open'),null);
    assert.match(await get('[data-clear-area]').innerText(),/יובל/);
    assert.match(await get('.nearby-picks').innerText(),/אין.*מועד מאומת/);
    assert.ok(await p.locator('.nearby-picks .choice').count()<=3);
    assert.equal(await get('#near-stories').isVisible(),false);
    assert.equal(await query.inputValue(),'');
    await layout();
    const inView=selector=>get(selector).evaluate(el=>{
      const {top,bottom}=el.getBoundingClientRect();
      return top>=0&&bottom<=innerHeight&&scrollY===0;
    });
    assert.ok(await inView('.all-nearby summary'));
    assert.ok(await inView('[data-near=refine]'));
    await click('.all-nearby summary');
    await get('.result-types button').waitFor();
    assert.ok(await inView('.result-types'));
    assert.ok(await get('.all-nearby .near-list > *').evaluate(el=>el.getBoundingClientRect().top<innerHeight));
    assert.equal(await get('.near-overview').isVisible(),false);
    assert.ok(await get('#near-results').evaluate(el=>!el.scrollTop&&!el.parentElement.scrollTop));
    await get('#near-stories').waitFor();
    await click('.all-nearby summary');
    await click('#near-results .item-actions .save');
    await get('#near-results .save[aria-pressed=true]').waitFor();
    await click('#near-results .item-actions .save');
    const mapBox=await get('#near-map').boundingBox();
    const panelBox=await get('#near-results').boundingBox();
    await query.fill('מה ידוע על הבנייה?');
    await get('.suggestions [data-do=scope]').waitFor();
    assert.match(await get('.suggestions [data-do=scope]').innerText(),/יובל/);
    assert.ok(await get('#near-results').isVisible());
    assert.deepEqual(await get('#near-results').boundingBox(),panelBox);
    assert.deepEqual(await get('#near-map').boundingBox(),mapBox);
    assert.deepEqual(sent,[]);
    const answer=p.waitForResponse(origin+'/context-api/ask');
    await query.press('Enter');
    await answer;
    await get('#near-answer .details .ask-state').waitFor();
    assert.ok(await get('#near-map').isVisible());
    assert.ok(await inView('#near-answer .headline'));
    assert.equal(await get('#story').isVisible(),false);
    assert.equal(sent.length,1);
    assert.equal(sent[0].scope,'context');
    assert.ok(sent[0].context.records.length);
    assert.ok(!JSON.stringify(sent[0]).includes('24424'));
    assert.deepEqual(Object.keys(sent[0].context).sort(),['directory','records']);
    await click('#near-answer [data-do=previous]');
    await get('#near-results .nearby-picks').waitFor();
    await click('[data-near=refine]');
    await get('.study-filters[open] #area-region').waitFor();
    assert.ok(await inView('#area-region'));
    assert.equal(await get('#area-region').inputValue(),'zone-24424');
    await get('#near-clear').waitFor();
    await click('#near-clear');
    await get('#near-latest .choice').waitFor();
    await click('#near-search');
    await get('#panel [aria-label="בחירת שכונה במפה"]').selectOption('zone-24427');
    await get('#near-results:not([aria-busy]) h2').waitFor();
    assert.match(await get('[data-clear-area]').innerText(),/גמלא/);
    assert.doesNotMatch(await get('#near-results').innerText(),/הארנונה|מעלית/);
    assert.match(await get('#near-results').innerText(),/תשריט/);
    assert.match(await get('.nearby-picks').innerText(),/16 דירות קיימות/);
    await query.fill('מה מתוכנן כאן?');
    await click('[data-clear-area]');
    assert.equal(await query.inputValue(),'מה מתוכנן כאן?');
    await get('#near-latest .choice').waitFor({state:'attached'});
    for(const [term,match] of [['בית ספר גמלא',/מעלית/],['מגרש 513',/513/],['יובל',/רישום ילדים/]]){
      await query.fill(term);
      await query.press('Enter');
      await get('#near-results:not([aria-busy]) .nearby-picks').waitFor();
      assert.match(await get('.nearby-picks').innerText(),match);
      await layout();
      await click('[data-clear-area]');
      await get('#near-latest .choice').waitFor();
    }
    await query.fill('מתי ייפתח המעון ביובל?');
    await click('.suggestions [data-key="question:katzrin/yovel-daycare:opening"]');
    await get('.brief .facts').waitFor();
    assert.equal(new URL(p.url()).searchParams.get('question'),'katzrin/yovel-daycare:opening');
    assert.equal(sent.length,1);
    await click('#top [data-do=home]');
    await get('#near-latest .choice').waitFor();
    await query.fill('מתי ייפתח המעון המתוכנן ברובע היובל?');
    await click('.suggestions [data-key="question:katzrin/yovel-daycare:opening"]');
    await get('.brief .facts').waitFor();
    assert.match(await get('.brief .kicker').innerText(),/בקצרה/);
    assert.match(await get('.brief .facts .what').innerText(),/אין.*מועד מאומת/);
    assert.equal(await get('.brief .actions [data-do=source]').getAttribute('data-page'),'13');
    assert.equal(sent.length,1);
    await layout();
    await click('.short-source summary');
    assert.match(await get('.short-source').innerText(),/צו התחלה מתוארך/);
    await p.waitForFunction(()=>{
      const body=document.querySelector('.brief-body').getBoundingClientRect();
      const link=document.querySelector('.short-source [data-do=source]').getBoundingClientRect();
      return link.top>=body.top-1&&link.bottom<=body.bottom+1;
    });
    await click('.short-source [data-do=source]');
    await p.waitForFunction(()=>document.querySelector('#panel[open] .page-image img')?.naturalWidth>100);
    await click('#panel [data-do=close]');
    await p.locator('#panel').waitFor({state:'hidden'});
    await click('.brief [data-do=save]');
    await click('#top [data-do=saved]');
    await get('#panel .tracked-item [data-do=published]').waitFor();
    assert.equal(await p.locator('#panel [data-track=bell]').count(),1);
    await click('#panel [data-do=published]');
    await get('.brief [data-do=save][aria-pressed=true]').waitFor();
    await click('.brief [data-do=save]');
    await click('.brief [data-do=wider]');
    await get('#depth .go-deep').waitFor();
    await layout();
    await click('#depth .go-deep');
    await get('#investigation.ready').waitFor();
    assert.match(await get('#depth .crumbs').innerText(),/עיון מעמיק/);
    await layout();
    await click('#depth [data-depth="1"]');
    await get('.brief .facts').waitFor();
    await click('#top [data-do=home]');
    await click('#top [data-do=discover]');
    await click('[data-do=archive]');
    await get('.discovery-links select').waitFor();
    assert.ok(await p.locator('.discovery-links optgroup option').count()>0);
    assert.equal(await p.locator('.discovery-links option[value="municipality-katzrin"]').count(),0);
    await layout();
    assert.equal(sent.length,1);
    // Adjacent planning polygons can both intersect the selected boundary.
    // A follow-up about "here" must use only the named area's plan pages.
    for(const [zone,doc,lead] of [['גמלא','doc-e159757a1049d140079c',/534.+550/],['נווה','doc-996264896feb52c5cbe2',/579.+576/]]){
      await p.goto(base,{waitUntil:'domcontentloaded'});
      await get('#near-latest .choice').waitFor();
      await query.fill(zone);
      await get('[data-do=find-zone]').waitFor();
      await query.press('Enter');
      await get('#near-results:not([aria-busy]) .nearby-picks').waitFor();
      assert.match(await get('.nearby-picks .teaser').innerText(),lead);
      await query.fill('מה מתוכנן כאן?');
      const response=p.waitForResponse(origin+'/context-api/ask');
      await query.press('Enter');
      const request=(await response).request().postDataJSON();
      assert.equal(request.scope,'context');
      assert.deepEqual(request.context.links,[[doc,1],[doc,2]]);
      await get('#near-answer .ask-state').waitFor();
      assert.ok(await get('#near-map').isVisible());
      assert.ok(await inView('#near-answer .headline'));
      assert.equal(p.url(),base);
    }
    // Use the real public maps on both entry points. A new pin must leave
    // the changes view, without another search or a manual reset.
    for(const address of [previous+'/_account/reader/',base]){
      await p.goto(address,{waitUntil:'domcontentloaded'});
      assert.equal(p.url(),base);
      await p.waitForFunction(()=>document.querySelector('#near-map')?.contentWindow?.municipalMapState?.status==='rendered');
      await layout();
      const hint=get('#query-hint'),stories=get('#near-stories'),map=get('#near-map');
      assert.equal(await hint.innerText(),'שאלו שאלה, הקלידו כתובת או בחרו מקום במפה');
      assert.ok(await hint.evaluate(el=>el.offsetHeight<=parseFloat(getComputedStyle(el).lineHeight)+1));
      assert.equal(await get('#near-latest h2').innerText(),'מה כדאי לדעת בקצרין?');
      await query.fill('יובל');
      assert.ok(await hint.isHidden());
      await get('[data-do=find-zone][data-key="zone-24424"]').waitFor();
      assert.deepEqual(await p.locator('.suggestions .line .choice').evaluateAll(items=>items.map(b=>b.dataset.key)),
        ['question:katzrin/yovel-daycare:opening','question:katzrin/yovel-daycare:money']);
      await query.press('Enter');
      await get('#near-results .nearby-picks .choice').waitFor();
      assert.match(await get('#near-results').innerText(),/מועד מאומת/);
      await click('#near-clear');
      await get('#near-latest h2').waitFor();
      await p.waitForFunction(()=>document.querySelector('#near-map').contentWindow.municipalMapState.status==='rendered');
      const pin=async(x,y)=>{
        const box=await map.boundingBox();
        const opts={position:{x:box.width*x,y:box.height*y}};
        if(width<800)await map.tap(opts);else await map.click(opts);
        await get('#near-results:not([aria-busy]) .result-types').waitFor({state:'attached'});
        await stories.waitFor();
        assert.equal(await stories.getAttribute('aria-expanded'),'false');
        assert.equal(await stories.innerText(),'מה משתנה כאן?');
        assert.ok(await stories.evaluate(el=>el.classList.contains('suggested')&&
          getComputedStyle(el).backgroundColor!==getComputedStyle(document.querySelector('#near-clear')).backgroundColor));
        assert.equal(await p.locator('.study-controls').count(),0);
        assert.ok(await get('#near-results').evaluate(el=>!el.scrollTop&&!el.parentElement.scrollTop));
      };
      await pin(.44,.52);
      const viewport=()=>map.evaluate(f=>{
        const {level,extent}=f.contentWindow.municipalMapState;
        const {x,y,width,height}=f.getBoundingClientRect();
        return {level,extent,x,y,width,height};
      });
      if(width>800){
        const {level}=await viewport();
        await map.hover({position:{x:300,y:215}});
        await p.mouse.wheel(0,-180);
        await p.waitForFunction(z=>document.querySelector('#near-map').contentWindow.municipalMapState.level>z,level);
      }
      const beforeStudy=await viewport();
      await stories.click();
      await get('#near-results:not([aria-busy]) .study-controls').waitFor({state:'attached'});
      assert.deepEqual(await viewport(),beforeStudy,'opening findings must keep the visible map');
      assert.equal(await stories.getAttribute('aria-expanded'),'true');
      await pin(.73,.27);
      const circle=await map.evaluate(f=>{
        const {extent:e,focus}=f.contentWindow.municipalMapState;
        const {x,y,radius_m:r}=focus.orientation_ring;
        return {r,edge:Math.min(x-e.xmin,e.xmax-x,y-e.ymin,e.ymax-y)};
      });
      assert.ok(circle.r>0&&circle.r<circle.edge,'the new search circle must fit at the chosen zoom');
      assert.equal(Number(await get('#radius').inputValue()),circle.r);
      assert.match(await get('#near-results .pin-range').innerText(),new RegExp(String(circle.r)));
      await click('#near-clear');
      assert.equal(await p.locator('#near-stories.suggested').count(),0);
      assert.equal(sent.length,3);
      // A suggestion next to the neighbourhood opens just that site. Both
      // controls must return to the same pin, radius and camera on close.
      await get('#near-latest .choice').waitFor();
      const view=()=>map.evaluate(f=>{
        const {level,extent:e,focus}=f.contentWindow.municipalMapState;
        return {level,x:(e.xmin+e.xmax)/2,y:(e.ymin+e.ymax)/2,ring:focus.orientation_ring,shapes:focus.shapes};
      });
      await p.waitForFunction(()=>{
        const state=document.querySelector('#near-map').contentWindow.municipalMapState;
        return state.status==='rendered'&&state.focus.camera_key?.startsWith('town-')
          &&!document.querySelector('#near-results').hasAttribute('aria-busy');
      });
      // Use a point inside Ohalo with room for touch rounding on both sides
      // of the adjoining parcel boundaries.
      const position=await map.evaluate((f,{x,y})=>{
        const {extent:e}=f.contentWindow.municipalMapState;
        return {x:f.clientWidth*(x-e.xmin)/(e.xmax-e.xmin),y:f.clientHeight*(e.ymax-y)/(e.ymax-e.ymin)};
      },{x:265464,y:766308});
      if(width>800)await map.click({position});else await map.tap({position});
      await get('#near-results:not([aria-busy]) [data-near=site]').waitFor();
      assert.match(await get('#near-results [data-near=site]').innerText(),/פסג/);
      assert.match(await get('#near-results [data-near=preview]').innerText(),/אוהלו/);
      const original=await view(),camera=await viewport();
      assert.ok(original.ring);
      assert.equal(await p.locator('#near-results .map-matches,[data-near=individuals],[data-near=marker]').count(),0);
      assert.ok(await p.locator('.near-list [data-marker]').count()>0);
      const numbers=await p.locator('.near-list [data-marker] .number').allTextContents();
      assert.ok(numbers.every(n=>Number(n)>1),"only clusters get numbers");
      assert.ok(await p.locator('#near-results .nearby-picks .choice').count()>3);
      for(const [button,type] of [['site','point'],['preview','polygon']]){
        await click('#near-results [data-near='+button+']');
        await get('#panel.map-detail .place-preview').waitFor();
        await p.waitForFunction(()=>{
          const s=document.querySelector('#near-map').contentWindow.municipalMapState;
          return s.status==='rendered'&&!s.focus.orientation_ring&&s.focus.shapes.length===1;
        });
        assert.equal((await view()).shapes[0].type,type);
        assert.deepEqual(await viewport(),camera,'isolating a place must preserve the viewport');
        if(button==='site')await click('#modal-top .close');else await p.keyboard.press('Escape');
        await p.waitForFunction(()=>{
          const s=document.querySelector('#near-map').contentWindow.municipalMapState;
          return s.status==='rendered'&&!!s.focus.orientation_ring;
        });
        const back=await view();
        assert.equal(back.level,original.level);
        assert.deepEqual(back.ring,original.ring);
        assert.deepEqual(back.shapes,original.shapes);
        assert.ok(Math.hypot(back.x-original.x,back.y-original.y)<3);
      }
      if(width>800)assert.ok(await get('#near-results').evaluate(r=>r.scrollHeight<=r.clientHeight+1));
      if(width>800&&address===base){
        // Delay just one camera move so the next click starts at the old scale.
        await map.evaluate(f=>{
          const sdk=f.contentWindow.govmap,move=sdk.zoomToXY;
          sdk.zoomToXY=function(...args){
            sdk.zoomToXY=move;
            setTimeout(()=>move.apply(sdk,args),380);
          };
        });
        // Click coordinates and the GovMap extent use the frame interior.
        // Choose the upper quarter so the old circle would cross the new edge.
        const inner=await map.evaluate(f=>({width:f.clientWidth,height:f.clientHeight}));
        await map.hover({position:{x:inner.width/2+100,y:inner.height/4}});
        await p.mouse.wheel(0,-180);
        await map.click({position:{x:inner.width/2+110,y:inner.height/4+10}});
        await p.waitForFunction(x=>{
          const s=document.querySelector('#near-map').contentWindow.municipalMapState;
          return s.status==='rendered'&&s.focus.orientation_ring?.x!==x&&
            !document.querySelector('#near-results').hasAttribute('aria-busy');
        },original.ring.x);
        const moved=await view();
        assert.equal(moved.level,original.level+1);
        const scale=(camera.extent.xmax-camera.extent.xmin)/inner.width;
        assert.ok(Math.abs(moved.ring.x-original.x-105*scale)<4,'use the zoomed extent for the new pin');
        const edge=(await viewport()).extent.ymax-moved.ring.y;
        assert.ok(moved.ring.radius_m<edge&&edge<original.ring.radius_m,'the new circle fits the upper edge');
        assert.ok(moved.ring.radius_m<original.ring.radius_m,'fit the new radius to the zoomed view');
        assert.equal(Number(await get('#radius').inputValue()),moved.ring.radius_m);
      }
    }
    // Hover is passive even after a pause. Details require an explicit action
    // on both mouse and touch, so the second zoom click reaches the same map.
    async function openPlace(label,x,y,tap=false){
      await p.goto(base,{waitUntil:'domcontentloaded'});
      await p.waitForFunction(()=>document.querySelector('#near-map')?.contentWindow?.municipalMapState?.status==='rendered');
      await get('#near-latest .choice').waitFor();
      if(width>=800||tap){
        const frame=get('#near-map');
        if(!tap){
          await query.fill(label);await query.press('Enter');
          await get('#near-results:not([aria-busy]) h2').waitFor();
        }
        const position=await frame.evaluate((f,[x,y])=>{
          const {extent:e,focus}=f.contentWindow.municipalMapState;
          if(focus.shapes.some(s=>s.type==='point'))({x,y}=focus.center);
          return {x:f.clientWidth*(x-e.xmin)/(e.xmax-e.xmin),y:f.clientHeight*(e.ymax-y)/(e.ymax-e.ymin)};
        },[x,y]);
        if(tap){
          if(width>=800)await frame.click({position});
          else await frame.tap({position});
          await click('#near-results:not([aria-busy]) [data-near=preview]');
        }else{
          await frame.hover({position});
          await get('#near-hint[data-preview]').waitFor({timeout:600});
          assert.equal(await get('#panel').isVisible(),false);
          if(label==='גמלא'){
            const level=await frame.evaluate(f=>f.contentWindow.municipalMapState.level);
            await frame.dblclick({position});
            await p.waitForFunction(level=>{
              const state=document.querySelector('#near-map').contentWindow.municipalMapState;
              return state.status==='rendered'&&state.level>level;
            },level);
            assert.match(await get('[data-clear-area]').innerText(),/גמלא/);
            assert.equal(await get('#panel').isVisible(),false);
          }
          await click('#near-results:not([aria-busy]) [data-near=preview]');
        }
      }else{
        await query.fill(label);await query.press('Enter');
        await get('#near-results:not([aria-busy]) [data-near=preview]').tap();
      }
      await get('#panel[open] .place-preview').waitFor();
      await layout();
      const panel=await get('#panel').boundingBox(),map=await get('#near-map').boundingBox();
      if(width>=800){
        assert.ok(panel.x>=map.x+map.width-1);
        assert.ok(await get('#near-zoom-hint').isVisible());
      }else assert.ok(panel.y>=map.y+map.height-1);
      assert.ok(panel.y+panel.height<=height+1);
      assert.ok(await p.locator('.place-preview .choice').count()<=3);
      return get('#info-body').innerText();
    }
    const first=sent.length;
    const area=['גמלא',264620,766520],school=['בית ספר גמלא',265131.702,766201.696];
    if(width>=800){
      await get('#near-map').hover({position:{x:290,y:300}});
      await p.waitForTimeout(850);
      assert.equal(await get('#panel').isVisible(),false);
      assert.equal(await get('#near-hint[data-preview]').count(),0);
      const empty=await openPlace("רובע 6",265784,766582,true);
      assert.match(empty,/רובע 6[\s\S]+לא נמצאה תשובה מאומתת/);
      assert.equal(await p.locator('.place-preview .choice').count(),0);
      assert.match(await openPlace("מגרש 513",264535,765450),/מגרש 513[\s\S]+אושרו בתנאים/);
    }
    assert.match(await openPlace(...area,width<800),/534.*550.*16[\s\S]*מה המשמעות למגרש/);
    await p.keyboard.press('Escape');
    await get('#panel').waitFor({state:'hidden'});
    assert.match(await openPlace('יובל',264011,766057),/מתי ייפתח.*יובל/);
    assert.doesNotMatch(await get('#info-body').innerText(),/ארנונה/);
    await click('.place-preview [data-near=all]');
    await get('#near-results:not([aria-busy]) .all-nearby[open] .result-types').waitFor();
    assert.match(await get('[data-clear-area]').innerText(),/יובל/);
    await click('#near-clear');
    assert.match(await openPlace(...school),/מעלית[\s\S]+אין אישור[\s\S]+מה עוד אפשר לבדוק/);
    await click('.place-preview .choice');
    await get('.brief .facts').waitFor();
    assert.equal(await get('#panel').isVisible(),false);
    assert.match(await get('.brief').innerText(),/מעלית/);
    assert.equal(sent.length,first);
    for(const [target,doc,page] of [[area,'doc-e159757a1049d140079c',2],[school,'doc-066d2395d2faefa0eed7',3]]){
      await openPlace(...target);
      await click('.place-preview [data-near=ask]');
      const follow=get('#modal-top textarea');
      assert.ok(await follow.evaluate(el=>el===document.activeElement));
      await follow.fill('מה עוד מתוכנן כאן?');
      const response=p.waitForResponse(origin+'/context-api/ask');
      await follow.press('Enter');
      const payload=(await response).request().postDataJSON();
      await get('#near-answer .ask-state').waitFor();
      assert.equal(await get('#panel').isVisible(),false);
      assert.ok(await get('#near-map').isVisible());
      assert.equal(payload.scope,'context');
      assert.ok(payload.context.links.some(([id,n])=>id===doc&&n===page));
      assert.ok(payload.context.links.every(([id])=>id===doc));
      assert.doesNotMatch(JSON.stringify(payload),/264620|766520|265131|766201|zone-24427|schools-213389/);
    }
    assert.equal(sent.length,first+2);
    // Even when the catalogue has an exact title or alias, submit the original text.
    for(const [text,enter] of [['מתי ייפתח המעון ביובל?',true],['מתי ייפתח המעון המתוכנן ברובע היובל?',false],['מעון',true]]){
      await p.goto(base);
      await get('#near-latest .choice').waitFor();
      await query.fill(text);
      await get('.suggestions .line').waitFor();
      const count=sent.length;
      const response=p.waitForResponse(origin+'/context-api/ask');
      if(enter)await query.press('Enter');
      else await click('#top button[type=submit]');
      await response;
      await get('.details .ask-state').waitFor();
      assert.equal(sent.length,count+1);
      assert.equal(sent.at(-1).query,text);
      assert.equal(sent.at(-1).scope,'city');
      assert.equal(await get('.details .headline').innerText(),text);
    }
    for(const port of [31982,31985,31986]){
      const old='http://127.0.0.1:'+port+'/progress-timeline/';
      await p.goto(old+'?record=intake-kz-noam-wing-nov&layer=2',{waitUntil:'domcontentloaded'});
      await get('#depth .go-deep').waitFor();
      assert.equal(new URL(p.url()).origin,origin);
      assert.equal(new URL(p.url()).searchParams.get('record'),'intake-kz-noam-wing-nov');
      await p.goto(old+'?archive=1',{waitUntil:'domcontentloaded'});
      await get('[data-do=archive]').waitFor();
      assert.equal(new URL(p.url()).origin,origin);
    }
    assert.deepEqual(errors,[]);
    console.log(browserType.name(),width,height,'passed');
  }finally{await browser.close();}
}
(async()=>{
  for(const [engine,width,height] of [[chromium,1366,900],[webkit,390,844],[webkit,320,640]])
    await test(engine,width,height);
})().catch(e=>{console.error(e);process.exitCode=1});
