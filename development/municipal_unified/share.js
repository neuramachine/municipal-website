import {$,ic} from "./catalog.js";

// Pick public content explicitly. A shared image can show a pin, but no
// coordinates, drafts, account or tracked item names go into a link or text.
const text=node=>node?.textContent?.replace(/\s+/g," ").trim()||"";
const join=parts=>parts.filter(Boolean).join(" · ");
const citation=s=>s&&join([s.title||s.publisher,s.page&&s.meta?.kind!=="text"&&"עמ׳ "+s.page]);

// Nearby draws its numbered groups after the base map reports ready. Keep
// only confirmed marker anchors for the local copy, without regrouping sites.
const nearbyMarkers=new WeakMap();
export function trackMapMarkers(home){
  const open=home.openAreaMap;
  if(!open)return;
  home.openAreaMap=(frame,pack,selection,signal,options)=>open(frame,pack,selection,signal,{
    ...options,
    loading(){nearbyMarkers.delete(frame);options.loading();},
    ready(decisions,places,groups=[],...rest){
      nearbyMarkers.set(frame,groups.filter(item=>item.number).map(item=>{
        const {x,y}=item.sites[0];
        return {type:"point",wkts:[`POINT(${x} ${y})`],symbol:"address",style_key:"near-"+item.number,
          color:"#006c66",count:item.number,label_he:item.label};
      }));
      options.ready(decisions,places,groups,...rest);
    }
  });
}

function activeMap({t,popup},desk){
  if(t.doc||popup&&!popup.opener?.closest("#geo,#reader-home"))return;
  if(t.near?.vertices)return;
  if(desk)return desk.querySelector("#narrative-map:not([inert]) #layout-govmap");
  return $("#reader-home:not([hidden]) #near-map,#geo:not([hidden]) #map");
}

// OpenLayers can split the streets and selection into separate, scaled canvases.
function mapPixels(frame){
  const doc=frame.contentDocument,host=doc.getElementById("map");
  const layers=host.querySelectorAll(".ol-layer canvas");
  if(!layers.length)throw Error("No map canvas");
  const canvas=document.createElement("canvas"),ctx=canvas.getContext("2d");
  const width=frame.clientWidth,height=frame.clientHeight;
  const scale=Math.min(2,Math.max(1,1080/width));
  canvas.width=width*scale;canvas.height=height*scale;
  ctx.scale(scale,scale);
  ctx.fillStyle=host.style.backgroundColor||"#f1efe8";
  ctx.fillRect(0,0,width,height);
  for(const layer of layers){
    const r=layer.getBoundingClientRect();
    if(r.width&&r.height)ctx.drawImage(layer,r.left,r.top,r.width,r.height);
  }
  ctx.getImageData(0,0,1,1); // Keep an unreadable layer out of the export canvas.
  return canvas;
}

async function captureMap(frame,municipality,signal){
  const until=Date.now()+6500;
  async function ready(target,request){
    while(!signal.aborted&&Date.now()<until){
      const state=target.contentWindow?.municipalMapState;
      if(request&&state?.status==="ready"){
        target.contentWindow.postMessage(request,location.origin);
        request=null;
      }
      if(state?.status==="rendered"&&target.style.visibility!=="hidden"&&target.clientWidth&&target.clientHeight&&
        (state.provider!=="local"||target.contentDocument.querySelector(".ol-layer canvas")?.width)&&
        !(target.id==="near-map"&&$("#near-results").hasAttribute("aria-busy")))return state;
      if(state?.status==="unavailable")break;
      await new Promise(resolve=>setTimeout(resolve,60));
    }
    throw Error("Map unavailable");
  }
  const state=await ready(frame);
  if(state.provider==="local")return {image:mapPixels(frame)};

  // Only reached after the resident explicitly requests a local copy.
  // Keep the GovMap camera and selection intact.
  const {xmin,ymin,xmax,ymax}=state.extent;
  const focus={...state.focus,center:{...state.focus.center,crs:2039},
    shapes:[...state.focus.shapes,...(state.contextPoints||[]),...(nearbyMarkers.get(frame)||[])]};
  const request={type:"municipal-map-focus",requestId:1,local:true,supervised:true,city:municipality,
    focus,public_url:"https://www.govmap.gov.il/",layers:state.layers,
    restore:{x:(xmin+xmax)/2,y:(ymin+ymax)/2,level:state.level}};
  const wrapper=document.createElement("div"),copy=document.createElement("iframe");
  wrapper.inert=true;
  wrapper.style.cssText="position:fixed;inset:0;visibility:hidden;overflow:hidden";
  copy.style.cssText="border:0;width:"+frame.clientWidth+"px;height:"+frame.clientHeight+"px";
  copy.readerGeography=frame.readerGeography;
  copy.src="/govmap-focus.html";
  wrapper.append(copy);document.body.append(wrapper);
  try{
    await ready(copy,request);
    // The geometry acknowledgement precedes the renderer's next paint.
    await new Promise(resolve=>requestAnimationFrame(()=>requestAnimationFrame(resolve)));
    return {image:mapPixels(copy),localCopy:true};
  }finally{wrapper.remove();}
}

// Element Capture is opt-in. Never attach the stream to a video or read a
// frame until the browser has restricted it to this particular map element.
async function captureOriginal(frame,signal){
  const target=await frame.ownerDocument.defaultView.RestrictionTarget.fromElement(frame);
  const stream=await navigator.mediaDevices.getDisplayMedia({audio:false,video:{displaySurface:"browser"},
    preferCurrentTab:true,selfBrowserSurface:"include",surfaceSwitching:"exclude",monitorTypeSurfaces:"exclude"});
  const stop=()=>stream.getTracks().forEach(t=>t.stop());
  const timer=setTimeout(stop,6000);
  signal.addEventListener("abort",stop,{once:true});
  try{
    const [track]=stream.getVideoTracks();
    if(signal.aborted||track.getSettings().displaySurface!=="browser")throw Error("Choose this tab");
    await track.restrictTo(target);
    const video=document.createElement("video");
    video.muted=true;video.srcObject=stream;
    await video.play();
    if(!video.videoWidth||track.readyState!=="live")throw Error("Map capture stopped");
    const image=document.createElement("canvas");
    image.width=video.videoWidth;image.height=video.videoHeight;
    image.getContext("2d").drawImage(video,0,0);
    return {image,original:true};
  }finally{
    clearTimeout(timer);signal.removeEventListener("abort",stop);stop();
  }
}

// Read the foreground publication inside the Reader. The underlying decision,
// its dialogs and the inactive studies can all be mounted at the same time.
function researchCard(doc,card,add,t,info,brief,check){
  if(!doc){
    card.notice="עיון מעמיק עדיין לא זמין. נסו שוב אחרי טעינת התוכן.";
    return;
  }
  const shown=el=>el?.checkVisibility({visibilityProperty:true})&&el.getClientRects().length;
  const inView=el=>{
    if(!shown(el))return false;
    const box=el.getBoundingClientRect();
    return box.bottom>0&&box.top<doc.documentElement.clientHeight;
  };
  const value=(node,selector)=>text(node?.querySelector(selector));
  const dialog=doc.querySelector("#pt-question-details[open]")||doc.querySelector("#pt-dialog[open]");
  if(dialog){
    card.title=value(dialog,".pt-answer-header h2")||card.title;
    card.meta=join([value(dialog,".layoutEventDate"),value(dialog,".nDecisionType")]);
    const sections=[...dialog.querySelectorAll(".qaContent p,.qaContent blockquote")].filter(shown);
    for(const p of sections.slice(0,3))add(p.previousElementSibling?.matches("h3,h4")?text(p.previousElementSibling):"",text(p));
    if(!sections.length&&t.embedded)add("",brief.what);
    if(!t.embedded||dialog.id==="pt-question-details"){card.link=null;card.source="";}
    card.source=value(dialog,".pt-citation-title")||card.source;
    return;
  }
  const pane=doc.querySelector(".mainCivicWorkspace");
  const mode=pane.dataset.readerView;
  const map=doc.querySelector("#narrative-map:not([inert])");
  const heading=value(pane,".u-case h1,.pt-selected-decision .r-title");
  card.title=heading||info.entry?.heading||card.title;
  if(map){
    card.label="עיון מעמיק · מפה";
    const caption=value(map,".pt-map-caption strong,.rm-legend strong");
    if(caption&&!caption.includes(card.title))card.meta=caption;
    add("חשוב לדעת",value(map,".protocolMapDiscrepancies p"),"sand");
  }
  if(mode==="progress"||mode==="native"){
    const progress=mode==="progress";
    card.label=progress?"ציר התקדמות":"החלטות קשורות";
    const rows=[...pane.querySelectorAll(progress?".pt-stage[data-stage]":".nTimelineEvent[data-related-decision]")];
    const visible=rows.filter(inView);
    for(const row of (visible.length?visible:rows.filter(shown)).slice(0,4)){
      const title=value(row,progress?".pt-stage-title":":scope > span:not(.nDecisionType)");
      const date=value(row,".pt-date,.layoutEventDate");
      add(join([date,title!==card.title&&title]),value(row,".pt-excerpt,.nTimelineSummary,.nTimelineExcerpt"),
        row.matches('[aria-current=step],.active')?"blue":"");
    }
    if(card.lines.length)return;
  }
  const study=pane.querySelector(".u-study:not([hidden])");
  const parts=[...pane.querySelectorAll(".u-case .part[open],.u-case .event,.u-test[open]")];
  const part=parts.find(inView);
  if(check&&study&&(inView(study)||!part)){
    add(value(study,"h4"),value(study,".u-conclusion"));
    for(const fact of study.querySelectorAll(".u-observation")){
      add(value(fact,"strong"),value(fact,"p"),fact.querySelector("[aria-current=page]")?"blue":"");
    }
    add(value(study,".u-missing strong"),value(study,".u-missing p"),"sand");
    card.source=join(check.docs.map(citation));
    card.sourceLabel="מקורות";
    return;
  }
  const summary=pane.querySelector(".pt-selected-decision .pt-decision-summary");
  if(summary&&(!part||inView(summary))){
    add(value(summary,"h3"),value(summary,"p"));
    add("",value(summary,".r-limit,small"),"sand");
  }
  const section=part||parts.find(shown);
  if(section){
    add(value(section,"summary,h3"),value(section,".u-conclusion,blockquote,p:not(.u-origin)"),"blue");
    for(const pair of section.querySelectorAll(".u-comparison"))add(value(pair,"strong"),value(pair,"blockquote"));
  }
  if(!card.lines.length)add(brief.whatLabel,value(pane,".u-case .lead")||info.entry?.body||brief.what);
  if(!info.entry)add(brief.hook||"מה חשוב לדעת",brief.why,"sand");
  const supporting=pane.querySelectorAll(".pt-selected-decision .u-support .u-cite");
  if(supporting.length){
    card.sourceLabel="מקורות";
    card.source=join([card.source,...Array.from(supporting,text)]);
  }
  // The preview can still show another chapter after the reader scrolls.
  if(section){
    const pages=[...section.querySelectorAll(".reference")].map(ref=>{
      const title=value(ref,".reference-title strong");
      const numbers=[...ref.querySelectorAll("[data-doc][data-page]")].map(b=>b.dataset.page);
      return join([title,numbers.length&&"עמ׳ "+numbers.join(", ")]);
    }).filter(Boolean);
    if(pages.length){
      card.sourceLabel=pages.length>1?"מקורות":"מקור";
      card.source=join(pages);
    }
    if(t.preview&&!Array.from(section.querySelectorAll("[data-doc]")).some(b=>
      b.dataset.doc===t.preview.id&&Number(b.dataset.page)===t.preview.page))card.link=null;
  }
}

function snapshot({t,info,level,city,title,brief,views,popup,source,compare,link,reviewed},desk){
  const label=["","בקצרה","התמונה הרחבה","עיון מעמיק"][level];
  const card={title,city,label,link,lines:[]};
  const add=(heading,value,tone="")=>{
    if(value&&value!==card.title&&!card.lines.some(x=>x.value===value))
      card.lines.push({heading,value,tone});
  };
  if(t.doc){
    card.label="מסמך מקור";
    card.title=t.doc.title||"מסמך מקור";
    const paged=t.doc.meta?.kind==="pdf";
    card.meta=paged?"עמוד "+t.doc.page:"";
    add("",info.title);
    const image=$("#panel .page-image img");
    if(image?.naturalWidth&&new URL(image.src).origin===location.origin)card.image=image;
    if(!info.row)card.link=null;
  }else if(popup){
    card.label=popup.label||"מידע במפה";
    card.title=popup.title||title;
    const rows=popup.body.querySelectorAll("h3,.choice>span,.reference-title strong");
    for(const row of [...rows].slice(0,3))add("",text(row));
    add("",text(popup.body.querySelector("p")));
    add("",info.title);
    card.link=null;
  }else if(reviewed){
    card.link=null;
    card.label=reviewed.previous?"תשובה קודמת":"תשובה שנבדקה במקורות";
    card.title=reviewed.title;
    card.meta=join([reviewed.date,"נבדק עד "+reviewed.asOf]);
    add("",reviewed.answer);
    add("מה זה אומר עבורי?",reviewed.effect,"blue");
    add("מה עדיין לא ידוע?",reviewed.missing,"sand");
    card.sourceLabel="מקורות";
    card.source=reviewed.sources;
  }else if(t.ask){
    card.label="חיפוש במקורות";
    card.title="מה עולה מהמקורות?";
    const pane=$(t.ask.onMap?"#near-answer":"#story");
    // Export only the answer and its qualifications. Exclude the question
    // heading, form, related suggestions and account details.
    const findings=[...pane.querySelectorAll(".answer-finding")];
    const notes=[...pane.querySelectorAll(".answer-part .note,.answer-part ~ p.note")].map(text);
    if(notes.length)add("חשוב לדעת",[...new Set(notes)].join(" "),"sand");
    for(const part of findings.slice(0,3)){
      const lines=[...part.querySelectorAll(":scope > strong,:scope > p:not(.note)")].map(text);
      const sources=[...part.querySelectorAll("[data-do=source]")].map(b=>citation(b.dataset));
      const label=join([...new Set(sources)])||text(part.querySelector(":scope > small,:scope > details > summary,:scope > .row a"));
      // Equal values may have different sources. Keep the attribution for each.
      if(lines.length)card.lines.push({heading:label,value:lines.join("\n")});
      for(const detail of part.querySelectorAll(".finding-conditions,.decision-context")){
        const value=[...detail.querySelectorAll("p")].map(text).join(" ");
        if(value)card.lines.push({heading:text(detail.querySelector("summary,strong")),value,tone:"sand"});
      }
    }
    if(findings.length>3)card.meta="מוצגים 3 מתוך "+findings.length+" חלקים בתשובה";
    if(!findings.length)add("",text(pane.querySelector(".ask-state p")));
    card.notice="השאלה שכתבתם אינה נכללת בשיתוף. בדקו את התוכן לפני השליחה.";
    card.link=null;
  }else if(t.browse==="saved"){
    card.label="מעקב";
    card.title="המעקב שלי";
    add("פריטים במעקב",String($("#story").querySelectorAll(".tracked-item").length));
    card.notice="שמות הפריטים שבמעקב נשארים פרטיים.";
    card.link=null;
  }else if(!info.row&&!t.browse&&!t.zone&&!t.topic){
    const selected=$("#reader-home").classList.contains("picked");
    card.label="בסביבה שלי";
    card.title="מה יש בסביבה ב"+city+"?";
    if(selected){
      const results=$("#near-results");
      card.title=t.near?.relation&&t.near.relation!=="within"?t.near.label||text($("#near-hint")):
        "ברדיוס של "+$("#radius").selectedOptions[0].text;
      card.link=null;
      if(results.hasAttribute("aria-busy")||!$("#near-retry").hidden)add("",text($("#near-status")));
      else if(t.mapView?.study){
        card.label=text(results.querySelector("#area-view option:checked"));
        add("",text(results.querySelector("h2")));
        add("",[...results.querySelectorAll("#area-filter option:checked,#area-topic option:checked,#area-year option:checked")]
          .filter(o=>o.value).map(text).join(" · "));
        add("",text(results.querySelector(".note")),"sand");
      }else{
        card.counts=[...results.querySelectorAll("[data-near=filter]")].map(node=>({
          label:text(node.firstChild),count:text(node.querySelector("b"))
        }));
        if(!card.counts.length)add("",text(results.querySelector(".near-list>p")));
        add("חשוב לדעת",text(results.querySelector(".all-nearby > .note")),"sand");
      }
      add("כיסוי המפה",text(results.querySelector(".check")),"sand");
    }else add("",text($("#near-hint")));
  }else if(!info.row){
    card.label=t.big?"מפה":"גילוי";
    card.title=text($("#story #heading"))||title;
    if(t.browse==="discover"){
      const cards=document.querySelectorAll(".discovery-body [data-do=go]");
      for(const node of [...cards].slice(0,3)){
        const date=text(node.querySelector(".story-date,.news-title small"));
        const answer=text(node.querySelector(".teaser"));
        add(text(node.querySelector("strong")),[answer,date].filter(Boolean).join("\n"));
      }
    }else{
      const list=document.querySelectorAll("#story .tile:not([hidden]) strong,#story .dir-pick:not([hidden]) span");
      for(const node of [...list].slice(0,3))add("",text(node));
    }
    if(t.big)add("",text($("#map-warning")));
    if(t.listQuery)card.link=null;
  }else{
    const b=brief(info),entry=info.entry;
    const stage=level===2?views.currentStage(info,t.moment):null;
    const check=level===3?views.currentCheck(info,t):null;
    card.meta=join([b.where!==city&&b.where,b.sourceLabel||b.when&&join([b.whenLabel,b.when])]);
    card.source=b.mapSource?.title||citation(source);
    if(level===1&&b.references){
      card.sourceLabel="מקורות";
      const groups=new Map();
      // Keep the primary citation first, then the remaining pages in reading order.
      if(source?.doc&&source.page&&b.references.some(r=>r.doc===source.doc&&r.page===source.page))
        groups.set(source.doc,{title:source.title,pages:new Set([source.page])});
      for(const ref of b.references){
        const key=ref.doc||ref.url;
        if(!groups.has(key))groups.set(key,{title:ref.title,pages:new Set()});
        if(ref.page)groups.get(key).pages.add(ref.page);
      }
      card.source=join([...groups.values()].map(({title,pages})=>join([
        title,pages.size&&"עמ׳ "+[...pages].join(", ")
      ])));
    }
    if(t.big){
      card.label="מפה";
      if(stage&&compare&&compare.issue===stage.issue&&compare.id!==stage.id){
        card.label="השוואת שלבים במפה";
        card.meta="";
        const pair=[compare,stage];
        pair.forEach((e,i)=>add((i?"ב׳":"א׳")+" · "+(e.undatedLabel||e.display_date||"ללא מועד"),e.heading));
        card.sourceLabel="מקורות";
        card.source=join(pair.map(e=>citation({title:e.source_title,page:e.pages?.[0]})));
      }else{
        add("",text($("#limits .legend strong"))||b.where);
        add("",stage?.heading||b.passage||b.what);
      }
      add("חשוב לדעת",text($("#map-warning"))||b.why,"sand");
    }else if(level===1){
      if(entry){
        card.title=b.headline||entry.heading;
        if(!b.headline&&entry.heading!==info.title)card.meta=join([info.title,card.meta]);
      }
      add(b.whatLabel,b.what);
      for(const n of b.notes)add(n.label,n.text,n.tone);
      const extra=$("#story .short-source[open],#near-layout .short-source[open]")&&b.moreFact;
      if(extra){
        add(extra.label,extra.text,"blue");
        card.sourceLabel="מקורות";
        card.source=join([...new Set([card.source,...(extra.documents||[extra.source]).map(s=>s.title)])]);
      }
      if(b.notes.some(n=>n.source)){
        card.sourceLabel="מקורות";
        card.source=join([...new Set([card.source,...b.notes.map(n=>citation(n.source))])]);
      }
      if(info.decision?.permit)add("",text($("#story .permit-notice")));
      add(b.impactLabel,b.impact);
    }else if(stage){
      card.meta=join([stage.undatedLabel||stage.display_date,stage.heading!==card.title&&stage.heading]);
      const note=$("#story .stage-note, #story .moment-copy .read-note");
      const related=note?.querySelector("[data-do=source]")?.dataset;
      card.source=join([citation({title:stage.source_title,page:stage.pages?.[0]}),related?.title]);
      if(related)card.sourceLabel="מקורות";
      add(stage.record?"מה נכתב בהחלטה?":"מה תועד?",stage.body);
      add(text(note?.querySelector("h3")),text(note?.querySelector("p")),"sand");
    }else if(level===2){
      card.meta=text($("#story .section-tag span"))||card.meta;
      add("",text($("#story .overview-lead"))||b.what);
      const section=$("#story .chapter-row[open]");
      const series=[...document.querySelectorAll("#story .comparison .measure")];
      if(series.length)add(text($("#story .comparison figcaption")),series.map(e=>[text(e.firstElementChild),text(e.lastElementChild)].join(" – ")).join(" · "),"blue");
      else if(section)add(text(section.querySelector("summary")),text(section.querySelector("p")),"blue");
      else add(text($("#story .read-note.bulb h3")),text($("#story .read-note.bulb p")),"blue");
      add(text($("#story .read-note.help h3")),text($("#story .read-note.help p")),"sand");
    }else{
      researchCard(desk,card,add,t,info,b,check);
    }
    if(info.row.kind==="service-question"&&!info.row.detail.awaiting_source_review&&!t.big&&level<=2){
      const sources=info.row.detail.sources||[];
      const labels=sources.map(s=>join([s.title,s.publisher,s.date])).filter(Boolean);
      if(labels.length){
        card.sourceLabel=labels.length>1?"מקורות":"מקור";
        card.source=[...new Set(labels)].join("\n");
      }
    }
    const warning=text($("#story .check p"))||info.step?.step.warning;
    if(warning)card.lines.unshift({heading:"יש לבדוק את המקורות",value:warning,tone:"sand"});
  }
  card.created="נוצר ב־"+new Date().toLocaleDateString("he-IL");
  card.brand="הרשות שלי · "+city;
  return card;
}

function asText(card){
  return [join([card.brand,card.label]),card.title,card.meta,
    join((card.counts||[]).map(s=>s.label+" "+s.count)),
    ...card.lines.map(line=>[line.heading,line.value].filter(Boolean).join("\n")),
    card.source&&join([card.sourceLabel||"מקור",card.source]),card.created].filter(Boolean).join("\n\n");
}

// Build a readable RTL card at a fixed export width, independent of the
// viewport. Keep long excerpts marked, and keep qualifications separate.
function paint(card){
  const canvas=document.createElement("canvas");
  const ctx=canvas.getContext("2d");
  const width=1080, margin=58, inner=width-2*margin;
  const navy="#293b57",purple="#5b4aa4",sub="#52667e";
  const font=(size,weight)=>weight+" "+size+"px Assistant, Arial, sans-serif";
  const blocks=[];
  let y=146;
  function paragraph(value,size,weight,color,max,indent=0){
    if(!value)return;
    const face=font(size,weight),step=Math.ceil(size*1.32),space=inner-indent*2;
    ctx.font=face;
    const words=String(value).trim().split(/\s+/),lines=[];
    let line="";
    for(const word of words){
      const next=line?line+" "+word:word;
      if(line&&ctx.measureText(next).width>space){lines.push(line);line=word;}
      else line=next;
      if(lines.length===max)break;
    }
    if(lines.length<max&&line)lines.push(line);
    else if(lines.length)lines[max-1]+="…";
    const top=y;
    blocks.push(()=>{
      ctx.fillStyle=color;ctx.font=face;
      for(const [i,s] of lines.entries()){
        // WebKit canvas can ignore isolates around a neutral range separator.
        const safe=s.replace(/\d+(?:[-–/.,_]\d+)+%?|\d+%/g,number=>
          "\u2066"+number.replace(/–/g,"\u200e–\u200e")+"\u2069");
        ctx.fillText(safe,width-margin-indent,top+size+i*step,space);
      }
    });
    y+=step*lines.length;
  }
  paragraph(card.title,55,750,navy,4);
  if(card.meta){y+=13;paragraph(card.meta,32,580,sub,3);}
  if(card.map){
    const {image}=card.map;
    const h=Math.min(1200,inner*image.height/image.width),w=h*image.width/image.height;
    const top=y+28,x=(width-w)/2;
    blocks.push(()=>{
      ctx.save();
      ctx.beginPath();ctx.roundRect(x,top,w,h,20);ctx.clip();
      ctx.drawImage(image,x,top,w,h);
      ctx.restore();
    });
    y=top+h+10;
    const credit=card.map.original?"GovMap · המרכז למיפוי ישראל":"מפה מקומית";
    paragraph(card.map.original?credit:credit+" · \u2066© OpenStreetMap contributors · ODbL\u2069",26,540,sub,2);
  }
  if(card.counts?.length){
    const top=y+32,w=(inner+16)/card.counts.length;
    blocks.push(()=>card.counts.forEach(({label,count},i)=>{
      const x=width-margin-w*(i+1)+16;
      ctx.fillStyle="#e8edf9";
      ctx.beginPath();ctx.roundRect(x,top,w-16,168,24);ctx.fill();
      ctx.textAlign="center";ctx.fillStyle=purple;ctx.font=font(66,740);
      ctx.fillText(count,x+(w-16)/2,top+80);
      ctx.fillStyle=navy;ctx.font=font(39,620);ctx.fillText(label,x+(w-16)/2,top+136);
      ctx.textAlign="right";
    }));
    y+=200;
  }
  for(const {heading,value,tone} of card.lines){
    y+=30;
    const start=y,indent=tone?28:0;
    if(tone)y+=18;
    const spot=blocks.length;
    if(heading){paragraph(heading,36,720,tone==="sand"?"#815321":tone?"#465c91":purple,3,indent);y+=6;}
    paragraph(value,tone?35:39,500,navy,tone?6:8,indent);
    if(tone){
      y+=24;
      const height=y-start;
      blocks.splice(spot,0,()=>{ctx.fillStyle=tone==="sand"?"#f6efe4":"#e8edf9";
        ctx.beginPath();ctx.roundRect(margin,start,inner,height,24);ctx.fill();});
    }
  }
  if(card.image){
    const h=Math.min(1350,inner*card.image.naturalHeight/card.image.naturalWidth);
    const w=h*card.image.naturalWidth/card.image.naturalHeight,top=y+24;
    blocks.push(()=>ctx.drawImage(card.image,(width-w)/2,top,w,h));
    y=top+h;
  }
  y+=35;
  if(card.source){paragraph(join([card.sourceLabel||"מקור",card.source]),32,560,sub,4);y+=16;}
  paragraph(card.created,30,500,sub,1);
  canvas.width=width;canvas.height=y+39;
  ctx.direction="rtl";ctx.textAlign="right";
  ctx.fillStyle="#fff";ctx.fillRect(0,0,width,canvas.height);
  ctx.fillStyle="#eeebfc";ctx.fillRect(0,0,width,122);
  ctx.fillStyle=purple;ctx.font=font(37,750);
  ctx.save();
  ctx.translate(width-margin-64,29);ctx.scale(1.6,1.6);
  ctx.beginPath();ctx.roundRect(0,0,40,40,11);ctx.fill();
  ctx.lineWidth=2;ctx.strokeStyle="white";ctx.lineCap=ctx.lineJoin="round";
  ctx.stroke(new Path2D($("#top .logo path").getAttribute("d")));
  ctx.restore();
  ctx.fillText(card.brand,width-margin-82,74,510);
  ctx.textAlign="left";ctx.font=font(34,680);ctx.fillText(card.label,margin,74,360);
  ctx.textAlign="right";
  blocks.forEach(draw=>draw());
  return canvas;
}

export async function openShare(options){
  const dialog=$("#share");
  if(dialog.open)return;
  const desk=$("#desk:not([hidden]) #investigation.ready")?.contentDocument;
  const frame=options.reviewed?null:activeMap(options,desk);
  const card=snapshot(options,desk),payload=asText(card),controller=new AbortController();
  const local=["localhost","127.0.0.1","[::1]"].includes(location.hostname);
  dialog.innerHTML=`<div class="share-head"><h2 id="share-title">${ic("share")}שיתוף תמונת מצב</h2>
    <button type="button" class="close" aria-label="סגירה" autofocus>${ic("close")}</button></div>
    <div class="share-preview"><img alt="" hidden><textarea readonly hidden aria-label="טקסט להעתקה"></textarea></div>
    <div class="share-footer">
      <div class="share-actions">
        <button type="button" class="solid send" hidden>${ic("share")}שיתוף</button>
        <a class="download" hidden>${ic("download")}שמירת תמונה</a>
        <button type="button" class="copy">${ic("doc")}העתקת טקסט</button>
        ${card.link?`<button type="button" class="link">${ic("link")}${local?"קישור מקומי":"העתקת קישור"}</button>`:""}
      </div>
      <button type="button" class="back-image" hidden>חזרה לתמונה</button>
      <p role="status"></p>
      <button type="button" class="capture-original" hidden>צילום GovMap מהכרטיסייה הזו</button></div>`;
  const find=sel=>dialog.querySelector(sel);
  const img=find("img"),area=find("textarea"),send=find(".send"),download=find(".download"),status=find("[role=status]");
  const notice=card.notice||(local&&card.link?"הקישור זמין במחשב הזה בלבד. אפשר לשלוח את התמונה או את הטקסט.":"");
  let detail="",manual=false;
  const back=find(".back-image");
  const report=message=>{status.textContent=[message,detail,notice].filter(Boolean).join(" ");};
  report(frame?"מכינים תמונה עם המפה…":"");
  find(".close").onclick=()=>dialog.close();
  dialog.onclose=()=>{
    controller.abort();
    dialog.replaceChildren();
    const heading=!options.t.doc&&desk?.querySelector("#pt-dialog[open] #pt-dialog-title");
    (heading||options.opener)?.focus({preventScroll:true});
  };
  dialog.showModal();
  if(options.reviewed){
    // Approval for this local Reader does not grant public distribution.
    find(".share-actions").hidden=true;
    area.value=payload;area.hidden=false;
    status.textContent="תצוגה מקדימה בלבד · התשובה זמינה במהדורה הפרטית ולא פורסמה לציבור.";
    return;
  }
  back.onclick=()=>{
    manual=false;back.hidden=area.hidden=true;img.hidden=false;
    find(".copy").focus({preventScroll:true});report();
  };
  async function copy(value,message){
    try{
      await navigator.clipboard.writeText(value);
      if(!controller.signal.aborted)report(message);
    }catch{
      if(controller.signal.aborted)return;
      const link=value===card.link;
      manual=true;
      area.dir=link?"ltr":"auto";
      area.setAttribute("aria-label",link?"קישור להעתקה":"טקסט להעתקה");
      area.value=value;area.hidden=false;img.hidden=true;
      back.hidden=download.hidden;
      area.focus();area.select();area.setSelectionRange(0,value.length);
      report(link?"אפשר להעתיק את הקישור המסומן.":"אפשר להעתיק את הטקסט המסומן.");
    }
  }
  find(".copy").onclick=()=>copy(payload,"הטקסט הועתק");
  if(card.link)find(".link").onclick=()=>copy(card.link,"הקישור הועתק.");
  const original=find(".capture-original");
  const pin=frame?.id==="near-map"&&$("#reader-home").classList.contains("picked")?"התמונה כוללת את הסיכה שסימנתם.":"";
  function prepareSend(file){
    if(controller.signal.aborted)return;
    const supports=data=>{
      try{return !navigator.canShare||navigator.canShare(data);}catch{return false;}
    };
    const data=file&&supports({files:[file],title:card.title})?{files:[file],title:card.title}:{title:card.title,text:payload};
    send.hidden=!navigator.share||!supports(data);
    if(!send.hidden){
      send.lastChild.textContent=data.files?"שיתוף תמונה":"שיתוף טקסט";
      send.onclick=async()=>{
        send.disabled=true;
        try{await navigator.share(data);}
        catch(e){if(e.name!=="AbortError")report("השיתוף לא הושלם. אפשר להעתיק את הטקסט.");}
        finally{send.disabled=false;}
      };
    }else (download.hidden?find(".copy"):download).classList.add("primary");
  }
  async function showImage(){
    await document.fonts.ready;
    if(!img.isConnected)return;
    let file;
    const canvas=paint(card);
    const item=options.info.row&&!options.t.ask&&!options.popup?card.title.replace(/[^\p{L}\p{N}]+/gu,"-").slice(0,50):"";
    const name=["municipality",new Date().toISOString().slice(0,10),item,item&&options.t.doc?.page].filter(Boolean).join("-")+".png";
    const png=canvas.toDataURL("image/png");
    if(!png.startsWith("data:image/png"))throw Error();
    area.hidden=back.hidden=!manual;img.src=png;img.alt=payload;img.hidden=manual;
    if(!manual)img.parentElement.scrollTop=0;
    download.href=png;download.download=name;download.hidden=false;
    if(navigator.share&&navigator.canShare){
      try{
        const blob=await new Promise(resolve=>canvas.toBlob(resolve,"image/png"));
        if(blob)file=new File([blob],name,{type:"image/png"});
      }catch{} // Text sharing and the image download remain usable.
    }
    prepareSend(file);
  }
  const govmap=frame&&frame.dataset.provider!=="local";
  async function localImage(){
    card.map=await captureMap(frame,options.municipality,controller.signal);
    const credit=card.map.localCopy?"בתמונה מוצגת מפה מקומית, ללא תצלומי אוויר ושכבות ייחודיות ל־GovMap.":"";
    detail=[pin,credit].filter(Boolean).join(" ");
    report();
  }
  if(govmap){
    // An embedded GovMap cannot be read from the parent canvas. Keep the
    // offer to add a fallback separate from the opt-in browser capture.
    detail="התמונה כוללת את המידע בלבד. הוספת מפה לבחירתכם.";
    report();
    const fallback=original.cloneNode(false);
    fallback.classList.add("capture-local");
    fallback.textContent="הוספת מפה מקומית במקום GovMap";
    fallback.hidden=false;
    original.after(fallback);
    fallback.onclick=async()=>{
      fallback.disabled=original.disabled=true;
      try{
        await localImage();
        await showImage();
        fallback.remove();
      }catch{report("המפה המקומית אינה זמינה כרגע.");}
      finally{fallback.disabled=original.disabled=false;}
    };
  }else if(frame){
    try{await localImage();}
    catch{detail="המפה אינה זמינה כרגע. התמונה כוללת את המידע בלבד.";report();}
  }
  try{await showImage();}
  catch{
    if(!manual){area.value=payload;area.hidden=false;}
    detail="";
    report("התמונה אינה זמינה. אפשר להעתיק את הטקסט.");
    prepareSend();
  }
  if(frame?.dataset.provider==="govmap"&&frame.ownerDocument.defaultView?.RestrictionTarget?.fromElement&&
    window.BrowserCaptureMediaStreamTrack?.prototype.restrictTo&&navigator.mediaDevices?.getDisplayMedia){
    original.hidden=false;
    original.onclick=async()=>{
      if(frame.contentWindow?.municipalMapState?.status!=="rendered"){
        report("ממתינים ל־GovMap. נסו לצלם אחרי טעינת המפה.");
        return;
      }
      const fallback=find(".capture-local");
      if(fallback)fallback.disabled=true;
      original.disabled=true;
      report("בחרו בכרטיסייה הנוכחית. רק המפה תיכלל בתמונה.");
      try{
        card.map=await captureOriginal(frame,controller.signal);
        await showImage();
        original.hidden=true;fallback?.remove();
        detail=pin||"המפה המוצגת נוספה לתמונה.";report();
      }catch{
        report("הצילום לא הושלם. התצוגה הקודמת נשמרה.");
      }finally{original.disabled=false;if(fallback)fallback.disabled=false;}
    };
  }
}
