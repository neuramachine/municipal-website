import {esc,button,ic,reader,json,keyOf} from "./catalog.js";
import {localSearch} from "/local-geography.js";
import {normalize} from "/progress-timeline/menu-search.js?v=5";
import {readerQuestion} from "/progress-timeline/question-header.js";
import {cite,external,resultSource} from "./sources.js";

export function controls(t,city,record,name,modal,home) {
  const wide=!record||(modal&&t.doc?t.doc.wide:t.wide);
  const scope=record?`<select aria-label="בחירת היקף השאלה" title="${esc(name)}">
    <option value="here" ${wide?"":"selected"}>ההחלטה הזו</option><option value="city" ${wide?"selected":""}>כל ${esc(city)}</option>
  </select>`:`<span class="area">${esc(city)}</span>`;
  const field=modal?(t.doc?"sourceDraft":"infoDraft"):"draft";
  const draft=t[field]||"";
  return `<form class="search" role="search" autocomplete="off" data-field="${field}">
    ${scope}<input dir="rtl" type="search" aria-label="שאלה או חיפוש" value="${esc(draft)}"
       maxlength="250" enterkeyhint="search" placeholder="${modal&&record?"שאלו כאן":home&&!modal?"שאלה, כתובת או מקום":wide?"מה מעניין אותך?":"מה תרצו לדעת?"}">
    <button type="submit" class="solid" aria-label="שליחת שאלה">${ic("arrow")}</button>
    <section class="suggestions" hidden></section></form>`;
}

export function connectQuestions({c,choice,visit,openDoc,context,current,home,local,related,source,command,openDirectory,submit,update}) {
  let open, selected=-1, balance, timer, lookup, exactPlace;
  function refreshAccount() {
    const task=json("/_account/session").then(data=>{
      balance=data.search;
      if(open)showBalance(open);
    }).catch(()=>{balance=null;});
    return task;
  }
  let session=refreshAccount();
  function showBalance(box) {
    const label=box.querySelector(".balance");
    if(label)label.textContent=Number.isInteger(balance?.remaining)?
      `נותרו ${balance.remaining} חיפושים חופשיים היום. בחירה מהרשימה לא מנצלת חיפוש.`:"";
  }
  function dismiss() {
    clearTimeout(timer);
    lookup?.abort();exactPlace=null;
    if(open) {
      open.hidden=true;
      open.replaceChildren();
      open=null;
    }
    selected=-1;
  }
  const scopeOwner=()=>current().doc||current();
  const here=()=>scopeOwner().wide?"":context();
  function commands(form) {
    const t=current(), doc=form.dataset.field==="sourceDraft";
    const actions=[];
    if(home()||t.browse==="saved"||(!t.key&&!t.ask&&!t.topic&&!t.browse&&!t.zone))return [];
    if(!t.ask&&!t.big) actions.push(["map","הראו לי במפה","pin"]);
    if(t.key&&!t.details)actions.push(["details",c.items.get(t.key)?.kind==="record"?"מה קרה ומתי?":"איך יודעים?","list"]);
    if(t.details)actions.push(["summary","חזרה לתקציר","back"]);
    if(!doc&&source()?.doc)actions.push(["source","פתחו את המקור","doc"]);
    return actions;
  }
  function run(action) {
    dismiss();
    if(action==="source")return openDoc(source());
    command(action);
  }
  function matches(query) {
    if(!normalize(query))return [];
    const id=here();
    return c.search(query).hits.map(h=>h.row).filter(row=>!row.detail?.awaiting_source_review &&
      (!id||row.id===id||row.records?.includes(id)));
  }
  // Navigation uses the visible catalogue labels, without guessing a resident's intent.
  function directory(query) {
    const text=normalize(query);
    if(here()||text.length<2)return [];
    return [...[...c.zones].map(([id,z])=>["zone",id,z.label]),
      ...[...c.categories].map(([id,label])=>["topic",id,label])]
      .filter(([, ,name])=>normalize(name).includes(text))
      .sort((a,b)=>a[2].length-b[2].length);
  }
  const numbered=value=>!readerQuestion(value)&&/^(?:[\p{L}״"'׳’.\-־–]+\s+){1,6}\d{1,4}[\p{L}]?$/u.test(value);
  function setPlace(input,place) {
    current()[input.form.dataset.field]=input.value="";
    input.blur();dismiss();
    local.select(place);
  }
  // Typing stays local. Only an explicit address lookup contacts GovMap.
  async function locations(input,query,box,online=false) {
    lookup?.abort();
    const request=lookup=new AbortController();
    const currentBox=()=>!request.signal.aborted&&box.isConnected&&home()&&input.value.trim()===query;
    const inside=(x,y,rings)=>rings&&window.MunicipalMapFocus.insideRings(x,y,rings);
    const atlas=c.geo?.local_map;
    if(!atlas)return;
    const offer=(label,click)=>{
      const el=document.createElement("button");
      el.type="button";el.className="place-hit";el.innerHTML=ic("pin")+esc(label);
      el.onclick=()=>click();box.append(el);
    };
    try{
      if(online) {
        box.textContent="מחפשים כתובת…";
        const response=await fetch("https://www.govmap.gov.il/api/search-service/autocomplete",{
          method:"POST",headers:{"Content-Type":"application/json"},
          body:JSON.stringify({searchText:query+" "+c.name,language:"he",isAccurate:false,maxResults:10}),
          signal:AbortSignal.any([request.signal,AbortSignal.timeout(3500)])
        });
        if(!response.ok)throw Error();
        const result=await response.json();
        if(!currentBox())return;
        box.textContent="";
        for(const hit of result.results||[]) {
          const point=/^POINT\s*\(\s*([-+\d.e]+)\s+([-+\d.e]+)\s*\)$/i.exec(hit.shape||"");
          if(!point||hit.type!=="address"||!hit.text)continue;
          const x=Number(point[1]),y=Number(point[2]);
          if(!inside(x,y,atlas.search_bounds)&&!inside(x,y,atlas.national_search_bounds))continue;
          offer(hit.text,async()=>{
            if(!currentBox())return;
            try{
              const pin=await json("/context-api/map-center?"+new URLSearchParams({
                x:x/6378137*180/Math.PI,y:Math.atan(Math.sinh(y/6378137))*180/Math.PI}));
              if(!currentBox())return;
              if(!inside(pin.x,pin.y,atlas.itm_bounds)&&!inside(pin.x,pin.y,atlas.national_bounds))throw Error();
              setPlace(input,{label:hit.text,pin});
            }catch{if(currentBox())box.textContent="לא ניתן לאמת את המיקום. אפשר לסמן נקודה במפה.";}
          });
        }
        if(box.childElementCount)return;
      }
      const found=await localSearch(query,c.city,c.geo);
      if(!currentBox())return;
      box.textContent=online?"לא אומת מספר הבית. אפשר לסמן נקודה במפה.":"";
      for(const match of found.suggestions.slice(0,3)){
        const label=match.label+(match.type==="street"?" · רחוב בלבד":match.type==="facility"?" · מיקום המוסד":"");
        offer(label,()=>setPlace(input,{...match,label}));
      }
      const exact=found.suggestions.filter(hit=>normalize(hit.label)===normalize(query));
      if(exact.length===1&&!numbered(query)){
        const hit=exact[0];
        exactPlace={query,...hit,label:hit.label+(hit.type==="street"?" · רחוב בלבד":"")};
      }
      if(!online&&numbered(query)&&!window.MunicipalMapFocus.activeLocalMap())
        offer("חיפוש הכתובת ב־GovMap",()=>locations(input,query,box,true));
    }catch{
      if(!currentBox())return;
      if(online)box.textContent="בדיקת הכתובת לא הצליחה. אפשר לסמן נקודה במפה.";
    }
  }
  function suggestions(input) {
    const form=input.form;
    if(!form)return;
    dismiss();
    open=form.querySelector(".suggestions");
    const dialog=form.closest("dialog");
    if(dialog)open.style.setProperty("--available",Math.max(100,
      dialog.getBoundingClientRect().bottom-form.getBoundingClientRect().bottom-16)+"px");
    const query=input.value.trim();
    const city=here()?"":c.name;
    const modal=form.dataset.field==="sourceDraft";
    const scope=city?"חיפוש בכל "+city:"חיפוש בהקשר של "+form.querySelector("select").title;
    const intro=modal?scope+" · החיפוש אינו מוגבל לעמוד המוצג":form.querySelector("select")?scope:"";
    const actions=commands(form).filter(([,text])=>!query||normalize(text).includes(normalize(query)));
    const items=query?matches(query):related();
    const shortcuts=directory(query).slice(0,2);
    const rows=items.filter(row=>keyOf(row)!==current().key).slice(0,3);
    const discover=home()&&!query;
    open.innerHTML=`<div class="place-hits"></div>${intro?`<p class="note">${esc(intro)}</p>`:""}
      <div class="row">${actions.map(([a,text,icon])=>button("command",ic(icon)+text,"tiny outline",`data-command="${a}"`)).join("")}</div>
      ${shortcuts.map(([kind,id,name])=>button(kind,ic(kind==="zone"?"pin":"list")+
        esc(name),"tiny outline",`data-key="${esc(id)}"`)).join("")}
      ${rows.map(row=>`<div class="line">${choice(row,row.kind==="insight"?row.card?.who||row.entry.topic:"",row.kind==="record"?"doc":"talk")}</div>`).join("")}
      ${query?button("submit",ic("arrow")+"חיפוש במקורות","tiny","data-submit"):""}
      ${discover?`<div class="row browse-more">${button("insights","עוד שאלות מהיישוב"+ic("arrow"),"tiny")}</div>`:'<div class="balance"></div>'}`;
    if(home()&&query.length>=2&&query.length<55&&!readerQuestion(query)){
      const box=open.querySelector(".place-hits");
      timer=setTimeout(()=>locations(input,query,box),190);
    }
    showBalance(open);
    open.hidden=false;
  }
  function send(form,askOnly=false) {
    const input=form.querySelector("input"), query=input.value.trim();
    if(!query) {input.focus();suggestions(input);return;}
    if(!askOnly&&home()&&/^\d+$/.test(query)&&local.stop(query)){input.value=current().draft="";dismiss();return;}
    if(!askOnly&&home()&&numbered(query)&&!matches(query).some(r=>normalize(r.title)===normalize(query))){
      if(!open)suggestions(input);
      const box=open.querySelector(".place-hits");
      clearTimeout(timer);
      box.textContent="מחפשים במפה…";
      locations(input,query,box).then(()=>{
        if(box.isConnected&&!box.childElementCount)box.textContent="הכתובת לא נמצאה במפה המקומית. אפשר לסמן נקודה במפה.";
      });
      return;
    }
    const direct=commands(form).find(([,text])=>normalize(text)===normalize(query));
    const exact=matches(query).filter(r=>[r.title,...(r.aliases||[])].some(label=>normalize(label)===normalize(query)));
    const record=here();
    if(!askOnly&&!exact.length&&home()&&exactPlace?.query===query)return setPlace(input,exactPlace);
    current()[form.dataset.field]="";
    input.value="";
    dismiss();
    if(!askOnly&&direct)return run(direct[0]);
    if(!askOnly&&exact.length===1)return visit(keyOf(exact[0]));
    const options=directory(query).filter(([, ,name])=>normalize(name)===normalize(query));
    if(!askOnly&&!exact.length&&options.length===1)return openDirectory(options[0][0],options[0][1]);
    const ask={query,record,id:crypto.randomUUID(),state:"loading"};
    submit(ask);
    request(current());
  }

  async function request(t) {
    const ask=t.ask;
    if(ask.controller)return;
    ask.controller=new AbortController();
    ask.state="loading";update(t);
    const timer=setTimeout(()=>ask.controller?.abort(),24000);
    try {
      await session;
      ask.controller.signal.throwIfAborted();
      const res=await fetch("/context-api/ask",{
        method:"POST",headers:{"Content-Type":"application/json","X-Reader-Search":ask.id},
        body:JSON.stringify({query:ask.query,municipality:c.city,record:ask.record||"",
          scope:ask.record?"decision":"city"}),
        signal:ask.controller.signal
      });
      const data=await res.json().catch(()=>({}));
      ask.data=data;
      if(data.access||[401,403].includes(res.status))ask.state="access";
      else if(res.status===429)ask.state="rate_limited";
      else if([408,504].includes(res.status))ask.state="timed_out";
      else if(!res.ok)ask.state="unavailable";
      else if(data.map_lookup)ask.state="map";
      else ask.state=data.status||"unavailable";
    } catch(error) {
      ask.state=error.name==="AbortError"?"timed_out":"unavailable";
    } finally {
      clearTimeout(timer);delete ask.controller;session=refreshAccount();
      update(t);
    }
  }

  document.addEventListener("focusin",e=>{
    if(e.target.matches(".search input"))suggestions(e.target);
    else if(!e.target.closest(".search")&&e.target.matches(":focus-visible"))dismiss();
  });
  window.addEventListener("blur",dismiss);
  document.addEventListener("input",e=>{
    if(!e.target.matches(".search input"))return;
    current()[e.target.form.dataset.field]=e.target.value;
    suggestions(e.target);
  });
  document.addEventListener("change",e=>{
    if(!e.target.matches(".search select"))return;
    scopeOwner().wide=e.target.value==="city";
    const input=e.target.form.querySelector("input");
    const prompt=scopeOwner().wide?"מה מעניין אותך?":"מה תרצו לדעת?";
    input.placeholder=e.target.form.dataset.field==="draft"?prompt:"שאלו כאן";
    if(e.target.form.dataset.field==="infoDraft"){
      const main=document.querySelector("#top .search");
      main.querySelector("select").value=e.target.value;
      main.querySelector("input").placeholder=prompt;
    }
    input.focus();suggestions(input);
  });
  document.addEventListener("submit",e=>{
    if(!e.target.matches(".search"))return;
    e.preventDefault(); send(e.target);
  });
  document.addEventListener("click",e=>{if(!e.target.closest(".search"))dismiss();});
  document.addEventListener("click",e=>{
    const b=e.target.closest("button");
    if(b?.hasAttribute("data-do"))dismiss();
    if(b?.dataset.command)run(b.dataset.command);
    else if(b?.hasAttribute("data-submit"))send(b.form,true);
    else if(e.target.matches(".search input")&&!open)suggestions(e.target);
  });
  document.addEventListener("keydown",e=>{
    if(e.key==="Escape"&&open) {
      e.preventDefault();dismiss();return;
    }
    if(!e.target.matches(".search input")||e.isComposing)return;
    if(["ArrowDown","ArrowUp"].includes(e.key)){
      if(!open)suggestions(e.target);
      const buttons=[...open.querySelectorAll("button")];
      if(!buttons.length)return;
      e.preventDefault();
      selected=selected===-1?(e.key==="ArrowDown"?0:buttons.length-1):
        (selected+(e.key==="ArrowDown"?1:-1)+buttons.length)%buttons.length;
      buttons.forEach((b,i)=>b.classList.toggle("focused",i===selected));
      buttons[selected].scrollIntoView({block:"nearest"});
    }
    if(e.key==="Enter"&&selected>=0&&open){
      e.preventDefault();open.querySelectorAll("button")[selected].click();
    }
  });
  return {dismiss,retry:request};
}

// Keep arbitrary prose URLs apart from the surrounding RTL text. Only the
// gateway's validated actions become clickable links.
function passage(value) {
  return String(value||"").split(/(https?:\/\/[^\s]+)/g).map((part,i)=>
    i%2?"<bdi dir='ltr'>"+esc(part)+"</bdi>":esc(part)).join("");
}
function actions(links) {
  return (links||[]).filter(a=>a.label&&/^(?:https:\/\/|mailto:|tel:)/i.test(a.href))
    .map(a=>`<a href="${esc(a.href)}" target="_blank" rel="noopener noreferrer">${esc(a.label)} ↗</a>`).join(" ");
}
function cited(row) {
  const entries=row.sources?.length?row.sources:[row];
  return entries.map(link=>{
    const source=resultSource({...row,...link});
    if(source?.doc&&row.record)source.record=row.record;
    return cite(source,"outline tiny");
  }).join("");
}
// A published follow-up can explain a discrepancy missing from a short
// decision summary. Do not borrow context from another vote on the page.
function decisionContext(c,row) {
  const event=row.record&&c.event(row.record);
  const doc=resultSource(row)?.doc;
  if(!event||!doc||event.record!==row.record||c.data.source_copies[event.source?.sha]!==doc)return "";
  const pages=(row.sources?.length?row.sources:[row]).map(s=>s.page);
  const samePages=pp=>pp?.length===pages.length&&pages.every(p=>pp.includes(p));
  if(!samePages(event.pages))return "";
  const matches=c.questions.filter(q=>q.kind==="question"&&q.audience==="decision"&&
    !q.detail?.awaiting_source_review&&q.records?.length===1&&q.records[0]===row.record)
    .map(q=>c.answers.get(q.id)).filter(a=>a?.records?.length===1&&a.records[0]===row.record&&
      a.parts.length>1&&a.parts.every(p=>p.kind==="source_update"&&p.review?.length&&
        p.refs?.length===1&&p.refs[0]===event.id&&p.sources?.length===1&&
        p.sources[0].sha===event.source.sha&&samePages(p.sources[0].pages)));
  if(matches.length!==1)return "";
  return matches[0].parts.slice(1).map(part=>
    `<details open class="decision-context"><summary>${esc(part.basis)}</summary><p dir="auto">${passage(part.text)}</p></details>`
  ).join("");
}
export function reply(t,c,tile) {
  const {query,state,data,record}=t.ask;
  const scope=record?[c.describe(c.items.get("record:"+record)).title,c.event(record)?.display_date]
    .filter(Boolean).join(" · "):"כל "+c.name;
  const start=`<article class="details">${button("previous",ic("back")+"חזרה למקום הקודם","return")}
    <p class="search-info">חיפוש במקורות · ${esc(scope)}</p><h1 class="headline" id="heading" dir="auto">${esc(query)}</h1>`;
  const messages={
    loading:"מחפשים במקורות…",access:"אין כרגע אפשרות לחיפוש נוסף בחשבון הזה. אפשר להמשיך לקרוא שאלות שפורסמו.",
    rate_limited:"הגעתם למגבלת החיפושים. אפשר לנסות שוב מאוחר יותר.",
    busy:"החיפוש עמוס כרגע.",timed_out:"החיפוש ארך יותר מדי זמן.",
    unavailable:"לא ניתן להשלים את החיפוש כרגע.",map:"אפשר לבחור אזור כדי לראות את ההחלטות הקשורות אליו.",
    insufficient_evidence:record?"לא נמצא מענה מבוסס בהחלטה הזו. אפשר לבחור בחיפוש בכל היישוב ולשאול שוב.":
      "לא נמצא מספיק מידע במקורות כדי לתת תשובה מבוססת."
  };
  let body="";
  const rows=data?.results||[], used=new Set();
  if(state==="answered") {
    const parts=[];
    for(const claim of data.statements||[]) {
      if(!Number.isInteger(claim.reference)||claim.reference<1)continue;
      const row=rows[claim.reference-1];
      const links=row&&cited(row);
      if(!links||!(claim.text||claim.quote)||record&&row.record!==record)continue;
      used.add(row);
      const quote=claim.text&&claim.quote&&claim.quote!==claim.text;
      const lines=row.record&&claim.text?claim.text.split("\n"):[claim.text||claim.quote];
      const heading=lines.length>1?`<strong>${passage(lines.shift())}</strong>`:"";
      parts.push(`<div class="answer-finding">${heading}${lines.map(s=>`<p dir="auto">${passage(s)}</p>`).join("")}
        ${decisionContext(c,row)}
        ${quote?`<details><summary>${esc(row.title)} · קטע מהמקור</summary><blockquote dir="auto">${passage(claim.quote)}</blockquote></details>`:
          `<small>${esc(row.title)}</small>`}
        <div class="row">${links}${actions(claim.actions)}</div></div>`);
    }
    if(parts.length)body=`<section class="answer-part"><span class="kicker">${parts.length>1?"מה עולה מהמקורות?":"מה עולה מהמקור?"}</span>${parts.join("")}</section>`;
  }
  if(!body) {
    const message=state==="answered"?messages.insufficient_evidence:messages[state]||messages.unavailable;
    body=`<section class="ask-state" role="status"><p>${message}</p><div class="row answer-actions">
      ${state==="access"?external(reader,"ניהול החשבון באתר הקיים"):""}
      ${state==="map"?button("areas",ic("pin")+"חיפוש לפי אזור","outline"):""}
      ${["answered","loading","insufficient_evidence","map"].includes(state)?"":button("retry-ask","ניסיון נוסף","outline")}</div></section>`;
  }
  for(const row of rows.filter(r=>!used.has(r))) {
    if(row.kind==="decision") {
      const id=new URL(row.href,location.href).searchParams.get("record");
      if(record&&id!==record)continue;
      body+=tile(c.items.get("record:"+id));
    } else if((!record||row.record===record)&&cited(row)) {
      const excerpt=["catalog","graph_field"].includes(row.status)?"":row.body||row.matched;
      body+=`<section class="answer-part"><strong>${esc(row.title)}</strong>
        ${excerpt?`<details><summary>קטע מהמסמך</summary><blockquote dir="auto">${passage(excerpt)}</blockquote></details>`:""}<div class="row">${cited(row)}</div></section>`;
    }
  }
  const local=c.search(query).hits.filter(({row})=>!record||row.records?.includes(record)).slice(0,3);
  if(state!=="loading"&&local.length)body+='<h2>עוד בנושא</h2><div class="tiles">'+local.map(h=>tile(h.row)).join("")+"</div>";
  return start+body+"</article>";
}
