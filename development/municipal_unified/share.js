import {$,ic} from "./catalog.js";

// Pick only public content. In particular, never serialize the workspace,
// search inputs, account, tracked item names or the coordinates of a pin.
const text=node=>node?.textContent?.replace(/\s+/g," ").trim()||"";
const join=parts=>parts.filter(Boolean).join(" · ");
const citation=s=>s&&join([s.title||s.publisher,s.page&&"עמ׳ "+s.page]);

function snapshot({t,info,level,city,title,brief,views,popup,source,link}){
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
    if(t.doc.meta?.kind==="text"){
      const excerpt=text($("#panel .text-source")).split(/(?<=[.!?])\s+/u)[0];
      if(excerpt)add("מתוך המסמך",excerpt.length>380?excerpt.slice(0,375)+"…":excerpt);
    }
    if(!info.row)card.link=null;
  }else if(popup){
    card.label=popup.label||"מידע במפה";
    card.title=popup.title||title;
    const rows=popup.body.querySelectorAll("h3,.choice>span,.reference-title strong");
    for(const row of [...rows].slice(0,3))add("",text(row));
    add("",text(popup.body.querySelector("p")));
    add("",info.title);
    card.link=null;
  }else if(t.ask){
    card.label="חיפוש במקורות";
    card.title="מה עולה מהמקורות?";
    const finding=$("#story .answer-finding");
    add("",text(finding?.querySelector("p"))||text($("#story .ask-state p")));
    card.source=text(finding?.querySelector("small,summary"));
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
      card.title="ברדיוס של "+$("#radius").selectedOptions[0].text;
      card.notice="המיקום המדויק של הסיכה נשאר פרטי.";
      card.link=null;
      if(results.hasAttribute("aria-busy")||!$("#near-retry").hidden)add("",text($("#near-status")));
      else{
        card.counts=[...results.querySelectorAll("[data-near=filter]")].map(node=>({
          label:text(node.firstChild),count:text(node.querySelector("b"))
        }));
        if(!card.counts.length)add("",text(results.querySelector(".near-list>p")));
      }
      add("כיסוי המפה",text(results.querySelector(".check")),"sand");
    }else add("",text($("#near-hint")));
  }else if(!info.row){
    card.label=t.big?"מפה":"לגלות";
    card.title=text($("#story #heading"))||title;
    const list=[...document.querySelectorAll("#story .tile strong,#story .dir-pick span,#story .news .choice span")];
    for(const node of list.slice(0,3))add(text(node.querySelector("small")),node.querySelector("small")?
      text(node).slice(text(node.querySelector("small")).length).trim():text(node));
    if(t.big)add("",text($("#limits")));
  }else{
    const b=brief(info),entry=info.entry;
    const stage=level===2?views.currentStage(info,t.moment):null;
    const check=level===3?views.currentCheck(info,t):null;
    card.meta=join([b.where!==city&&b.where,b.when&&join([b.whenLabel,b.when])]);
    card.source=b.mapSource?.title||citation(source);
    if(level===1&&b.references){
      card.sourceLabel="מקורות";
      card.source=join([...new Set(b.references.map(s=>s.title))]);
    }
    if(t.big){
      card.label="מפה";
      add("",text($("#limits"))||b.where);
      add("",b.what);
      add("חשוב לדעת",text($("#map-warning"))||b.why,"sand");
    }else if(t.embedded){
      const answer=$("#investigation")?.contentDocument.querySelector("#pt-dialog[open]");
      add(text(answer?.querySelector("h3")),text(answer?.querySelector("p"))||b.what);
      add(b.hook||"מה חשוב לדעת",b.why,"sand");
      card.source=text(answer?.querySelector(".pt-citation-title"))||card.source;
    }else if(level===1){
      if(entry){
        card.title=b.headline||entry.heading;
        if(!b.headline&&entry.heading!==info.title)card.meta=join([info.title,card.meta]);
      }
      add(b.whatLabel,b.what);
      for(const n of b.notes)add(n.label,n.text,n.tone);
      if(b.notes.some(n=>n.source)){
        card.sourceLabel="מקורות";
        card.source=join([...new Set([card.source,...b.notes.map(n=>citation(n.source))])]);
      }
      if(info.decision?.permit)add("",text($("#story .permit-notice")));
      add(b.impactLabel,b.impact);
    }else if(stage){
      card.meta=join([stage.undatedLabel||stage.display_date,stage.heading!==card.title&&stage.heading]);
      const note=$("#story .moment-copy .read-note");
      const related=note?.querySelector("[data-do=source]")?.dataset;
      card.source=join([citation({title:stage.source_title,page:stage.pages?.[0]}),related?.title]);
      if(related)card.sourceLabel="מקורות";
      add(stage.record?"מה נכתב בהחלטה?":"מה תועד?",stage.body);
      add(text(note?.querySelector("h3")),text(note?.querySelector("p")),"sand");
    }else if(level===2){
      card.meta=info.insight?.reviewed||card.meta;
      add("",text($("#story .feature-copy p"))||b.what);
      const section=$("#story .chapter-row[open]");
      const series=[...document.querySelectorAll("#story .comparison .measure")];
      if(series.length)add(text($("#story .comparison figcaption")),series.map(e=>[text(e.firstElementChild),text(e.lastElementChild)].join(" – ")).join(" · "),"blue");
      else if(section)add(text(section.querySelector("summary")),text(section.querySelector("p")),"blue");
      else add(text($("#story .read-note.bulb h3")),text($("#story .read-note.bulb p")),"blue");
      add(text($("#story .read-note.help h3")),text($("#story .read-note.help p")),"sand");
    }else if(check){
      card.meta=info.issue?.title||info.title;
      card.title=check.title;
      add("",check.study.finding);
      const selected=check.study.facts.find(([, ,id,page])=>id===t.preview?.id&&(page||1)===t.preview.page);
      if(selected)add(selected[0],selected[1],"blue");
      add("מה חסר להכרעה?",check.study.missing,"sand");
      card.source=join(check.docs.map(citation));
      card.sourceLabel="מקורות";
    }else{
      const doc=$("#investigation")?.contentDocument;
      const part=doc?.querySelector(".u-case .part[open],.u-case .event,.u-analysis .u-test[open]");
      const mode=entry&&t.desk?.mode;
      if(mode==="native"||mode==="progress"){
        card.label=mode==="progress"?"ציר התקדמות":"החלטות קשורות";
        const related=doc?.querySelectorAll(mode==="progress"?".pt-stage[data-stage]":".nTimelineEvent[data-related-decision]");
        add(entry.heading,entry.body);
        const others=[...related||[]].filter(n=>n.offsetWidth&&n.dataset.stage!==entry.id&&n.dataset.episodeId!==entry.record);
        const other=others.at(-1);
        if(other)add(card.label,text(other.querySelector("p")),"blue");
      }else{
        add(text(part?.querySelector("summary,h3"))||b.whatLabel,
          text(part?.querySelector(".u-conclusion,p"))||entry?.body||b.what);
      }
      if(entry&&mode!=="progress"&&mode!=="native"){
        card.title=entry.heading;
        const supporting=doc?.querySelectorAll(".pt-selected-decision .u-support .u-cite");
        if(supporting?.length){
          card.sourceLabel="מקורות";
          card.source=join([card.source,...Array.from(supporting,text)]);
        }
      }else if(!entry)add(b.hook||"מה חשוב לדעת",b.why,"sand");
      if(t.preview)card.source=citation(t.preview);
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
        const safe=s.replace(/\d+(?:[-–/.,_]\d+)+%?|\d+%/g,"\u2066$&\u2069");
        ctx.fillText(safe,width-margin-indent,top+size+i*step,space);
      }
    });
    y+=step*lines.length;
  }
  paragraph(card.title,55,750,navy,4);
  if(card.meta){y+=13;paragraph(card.meta,32,580,sub,3);}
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
  const card=snapshot(options),payload=asText(card);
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
      <p role="status"></p></div>`;
  const find=sel=>dialog.querySelector(sel);
  const img=find("img"),area=find("textarea"),send=find(".send"),download=find(".download"),status=find("[role=status]");
  const notice=card.notice||(local&&card.link?"הקישור זמין במחשב הזה בלבד. אפשר לשלוח את התמונה או את הטקסט.":"");
  status.textContent=notice;
  find(".close").onclick=()=>dialog.close();
  dialog.onclose=()=>{
    dialog.replaceChildren();
    if(options.t.embedded&&!options.t.doc)
      $("#investigation")?.contentDocument?.querySelector("#pt-dialog[open] #pt-dialog-title")?.focus({preventScroll:true});
  };
  dialog.showModal();
  async function copy(value,message){
    try{
      await navigator.clipboard.writeText(value);
      status.textContent=message;
    }catch{
      area.value=value;area.hidden=false;img.hidden=true;
      area.focus();area.select();area.setSelectionRange(0,value.length);
      status.textContent="אפשר להעתיק את הטקסט המסומן.";
    }
  }
  find(".copy").onclick=()=>copy(payload,"הטקסט הועתק");
  if(card.link)find(".link").onclick=()=>copy(card.link,local?"הקישור הועתק. הוא זמין במחשב הזה בלבד.":"הקישור הועתק");
  let file;
  try{
    await document.fonts.ready;
    if(!img.isConnected)return;
    const canvas=paint(card);
    const name="municipality-"+new Date().toISOString().slice(0,10)+".png";
    const png=canvas.toDataURL("image/png");
    if(!png.startsWith("data:image/png"))throw Error();
    img.src=png;img.alt=payload;img.hidden=!area.hidden;
    download.href=png;download.download=name;download.hidden=false;
    if(navigator.share&&navigator.canShare){
      const blob=await new Promise(resolve=>canvas.toBlob(resolve,"image/png"));
      if(blob)file=new File([blob],name,{type:"image/png"});
    }
  }catch{
    area.value=payload;area.hidden=false;
    status.textContent="התמונה אינה זמינה. אפשר להעתיק את הטקסט.";
  }
  let data={title:card.title,text:payload};
  if(file&&navigator.canShare({files:[file]}))data={files:[file],title:card.title};
  if(navigator.share&&(!navigator.canShare||navigator.canShare(data))){
    send.hidden=false;
    send.onclick=async()=>{
      try{await navigator.share(data);}
      catch(e){if(e.name!=="AbortError")status.textContent="השיתוף לא הושלם. אפשר לשמור את התמונה או להעתיק את הטקסט.";}
    };
  }else (download.hidden?find(".copy"):download).classList.add("primary");
}
