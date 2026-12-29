import {esc,ic,keyOf} from "./catalog.js";
import {refresh as account,openAccount} from "./account.js";

const glyph=d=>`<svg viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="1.8" stroke-linecap="round" stroke-linejoin="round" aria-hidden="true"><path d="${d}"/></svg>`;
const bell=glyph("M18 9a6 6 0 0 0-12 0c0 6-3 6-3 8h18c0-2-3-2-3-8M10 21h4");
const mail=glyph("M3 5h18v14H3zM3 6l9 7 9-7");
const person=glyph("M22 12a10 10 0 1 1-20 0 10 10 0 0 1 20 0M15 9a3 3 0 1 1-6 0 3 3 0 0 1 6 0M5 19a8 7 0 0 1 14 0");
const trash=glyph("M4 6h16m-11 0V3h6v3m-9 0 1 15h10l1-15m-8 4v7m4-7v7");
const api="/_account/tracking/";
const errors={login:"כדי לנהל עדכונים יש להיכנס שוב לחשבון.",email:"בדקו את כתובת הדוא״ל.",code:"הקוד שגוי. נסו שוב.",
  expired:"פג התוקף. יש להתחיל מחדש.",limit:"יותר מדי ניסיונות. נסו שוב בעוד שעה.",
  stopped:"העדכונים הופסקו, אבל ההסרה מהדפדפן נכשלה. נסו להסיר את הפריט שוב.",
  storage:"לא ניתן לעדכן את המעקב. בדקו שהדפדפן מאפשר שמירת נתונים ונסו שוב.",
  item:"אין אפשרות להוסיף את הפריט לעדכונים.",unavailable:"העדכון לא נשמר. נסו שוב."};
const control=(action,title,extra="")=>`<button type="button" data-track="${action}" ${extra}>${title}</button>`;

export function tracking(c,{watched,watchTile,toggle,openItem,changed,updatesPanel}){
  const localOnly=!!c.data.resident_questions||location.port!=="31990"&&location.pathname==="/_account/reader/";
  const storageKey=()=>"reader.alerts.v2."+c.city+"."+state.scope;
  const body=document.createElement("div");
  body.className="follow-center";
  let state={keys:[],updates:[]},view,mode,pending,code,stopToken,error="",busy=false,available,revision=0;
  let addressDraft="",confirmKey,undo,feedback="";
  const local=()=>{
    try{
      const data=JSON.parse(localStorage.getItem(storageKey()));
      if(data&&typeof data==="object"&&!Array.isArray(data)){
        if(!Array.isArray(data.read))delete data.read;
        return data;
      }
    }catch{}
    return {};
  };
  const save=data=>{try{localStorage.setItem(storageKey(),JSON.stringify(data));}catch{}};
  // Bookmarks stay local. Only a deliberate click on a bell sends its ID.
  function baseline(key,adding){
    if(!state.scope)return;
    const data=local();
    if(adding&&available)data[key]=state.head;else delete data[key];
    save(data);
  }
  function updates(){
    if(!state.scope)return [];
    const seen=local();
    return state.updates.flatMap(event=>{
      const keys=event.match.filter(k=>c.subscriptions.has(k)&&Number.isInteger(seen[k])&&event.seq>seen[k]);
      const targetKey=keys.find(k=>c.items.has(event.routes[k]));
      return targetKey&&!seen.read?.includes(event.seq)?[{...event,keys,target:event.routes[targetKey]}]:[];
    });
  }
  function notice(key,seq){
    const item=state.updates.find(e=>e.seq===seq&&Object.values(e.routes).includes(key));
    if(!item)return "";
    const data=local();
    if(!data.read?.includes(seq)){
      data.read=[...(data.read||[]),seq];
      save(data);
    }
    return item;
  }
  function read(key){
    if(!state.scope)return;
    const data=local();
    if(c.subscriptions.has(key))data[key]=state.head;
    save(data);
    changed();
  }
  async function refresh(){
    if(localOnly)return;
    const id=++revision;
    let next;
    try{
      const res=await fetch(api+"state",{signal:AbortSignal.timeout(5000)});
      next=await res.json();
      if(!res.ok||next?.city!==c.city||!Array.isArray(next.updates)||!Array.isArray(next.keys))next=null;
    }catch{next=null;}
    if(id!==revision)return;
    if(state.scope!==next?.scope&&!stopToken){
      mode=pending=code=view=confirmKey=undo=null;
      addressDraft=feedback=error="";
    }
    available=!!next;
    state=next||{keys:[],updates:[]};
    if(state.scope){
      const data=local(),entries=c.subscriptions.entries();
      for(const [key] of entries)if(!Number.isInteger(data[key])||data[key]>state.head)data[key]=state.head;
      if(entries.length)save(data);
    }
    changed();
  }
  async function send(action,fields={}){
    const scope=state.scope;
    const res=await fetch(api+"preferences",{method:"POST",headers:{"Content-Type":"application/json"},
      body:JSON.stringify({action,scope,...fields}),signal:AbortSignal.timeout(8000)});
    const result=await res.json();
    if(res.status===401||scope!==state.scope)throw Error("login");
    if(!res.ok||result.error)throw Error(result.error||"unavailable");
    ++revision;
    if(action==="start")code=result.code;
    else state={updates:state.updates,...result};
  }
  function itemTitle(row){
    return row?.kind==="record"?c.event(row.id)?.heading||row.title:row?.title;
  }
  function mailPane(){
    if(localOnly)return '<p>המעקב נשמר בדפדפן הזה בלבד. לא נשלחות הודעות.</p>';
    if(!stopToken){
      if(available===undefined)return '<div class="watch-loading" role="status">טוענים את המעקב…</div>';
      if(!available)return `<p role="status">העדכונים אינם זמינים כרגע. הפריטים השמורים נשארו בדפדפן. ${control("refresh","ניסיון נוסף")}</p>`;
      if(!state.scope)return `<section class="watch-signin">
        <span class="watch-illustration">${bell}</span>
        <div><h3>רוצים לדעת מה השתנה?</h3><p>היכנסו כדי לנסות סיכום יומי בהדמיה. לא יישלח דוא״ל אמיתי.</p></div>
        ${control("login",person+"כניסה לחשבון",'class="solid" aria-haspopup="dialog" aria-controls="identity"')}
      </section>`;
    }
    const address=state.address;
    if(mode==="stop")return `<div class="email-settings"><strong>להפסיק את עדכוני הדוא״ל${address&&!stopToken?` לכתובת <bdi>${esc(address)}</bdi>`:""}?</strong>
      <p>הפריטים במעקב יישארו בדפדפן הזה.</p>
      ${control("unsubscribe","הסרה מהדוא״ל",'class="solid"')} ${control("cancel","ביטול")}</div>`;
    let content="";
    if(mode==="email"||mode==="code"){
      const title=pending&&itemTitle(watched(pending));
      content=`<p>${title?"עדכונים על ״"+esc(title)+"״":"אחרי האימות בוחרים פריטים באמצעות הפעמון."}</p>
        ${address?'<p class="simulation">הדמיה מקומית בלבד · לא יישלח דוא״ל אמיתי</p>':""}
        ${mode==="email"?`<form data-alert="start"><label for="notify-email">כתובת דוא״ל</label>
          <input dir="ltr" id="notify-email" type="email" name="email" required maxlength="254" autocomplete="email" placeholder="name@example.com">
          <button class="solid" type="submit">קבלת קוד אימות</button></form>`:
          `<p>האימות עבור <bdi>${esc(addressDraft.slice(0,1)+"***@"+addressDraft.split("@").at(-1))}</bdi></p>
          <p>קוד האימות להדמיה <bdi class="demo-code">${esc(code)}</bdi> · תקף לעשר דקות</p>
          <form data-alert="verify"><label for="notify-code">קוד אימות בן 6 ספרות</label>
          <input id="notify-code" dir="ltr" name="code" required autocomplete="one-time-code" maxlength="6" inputmode="numeric" pattern="[0-9]{6}">
          <button class="solid" type="submit">${pending?"אימות והפעלת עדכונים":"אימות הכתובת"}</button></form>
          ${control("email","חזרה לכתובת ולקבלת קוד חדש")}`}
        ${control("cancel","ביטול")}`;
    }else if(mode==="manage"&&address){
      content=`<p>הדמיה מקומית · סיכום יומי אחד, רק כשיש מידע חדש. לא נשלח דוא״ל אמיתי.</p>
        <div class="settings-actions">
        ${control("pause",state.paused?"חידוש עדכונים":"השהיית עדכונים")}
        ${control("email","שינוי כתובת")}
        ${state.keys.length&&!state.paused?'<a href="/_account/tracking/preview" target="_blank" rel="noopener">תצוגה מקדימה</a>':""}
        ${control("stop","הסרה מהדוא״ל")}</div>
        ${state.keys.filter(k=>!c.subscriptions.has(k)).map(k=>control("bell","הפסקת עדכונים · "+esc(itemTitle(watched(k))||k),`data-key="${esc(k)}"`)).join("")}`;
    }
    const status=address?`<bdi>${esc(address)}</bdi> · ${state.paused?"מושהה":state.keys.length?"סיכום יומי בהדמיה":"בחרו פריטים בעזרת הפעמון"}`:
      "הדמיה בלבד · לא יישלח דוא״ל אמיתי";
    return `<section class="email-settings">
      ${control("settings",`${mail}<span><strong>עדכונים בדוא״ל</strong><small>${status}</small></span>${ic("down")}`,
        `class="mail-toggle" aria-expanded="${!!content}"`)}
      ${content?`<div class="mail-details">${content}</div>`:""}</section>`;
  }
  function render(){
    const list=c.subscriptions.entries().reverse().map(([k])=>watched(k)).filter(Boolean);
    const news=updates(), hot=new Set(news.flatMap(e=>e.keys));
    const selected=view??(news.length?"news":"all");
    const tabs=!state.scope?`<h3 class="saved-label">פריטים שמורים <b>${list.length}</b></h3>`:`<div class="watch-tabs">
      ${control("news",`עדכונים חדשים <b>${news.length}</b>`,`aria-pressed="${selected==="news"}"`)}
      ${control("all",`כל הפריטים <b>${list.length}</b>`,`aria-pressed="${selected==="all"}"`)}
    </div>`;
    const cards=list.sort((a,b)=>Number(hot.has(keyOf(b)))-Number(hot.has(keyOf(a)))).map(row=>{
      const key=keyOf(row),attrs=`data-key="${esc(key)}"`,enabled=state.keys.includes(key);
      const label=available===undefined?"טוענים את מצב העדכונים":!state.scope?"כניסה להדמיית עדכונים":state.paused?
        (enabled?"הסרה מהסיכום המושהה":"הוספה לסיכום המושהה"):enabled?"כיבוי עדכונים בדוא״ל":"הפעלת עדכונים בדוא״ל";
      return `<div class="tracked-item">${watchTile(row,hot.has(key))}
        <div class="watch-tools">
        ${localOnly||available===false?"":control("bell",bell,`${attrs} ${available?"":"disabled"} title="${label}" aria-label="${label} · ${esc(itemTitle(row))}" aria-pressed="${enabled}"`)}
        ${control("remove",trash,`${attrs} title="הסרה מהמעקב" aria-label="הסרה מהמעקב · ${esc(itemTitle(row))}"`)}
        </div></div>`;
    }).join("");
    const messages=news.map(e=>`<article class="watch-update">
        ${e.subject?`<small>${esc(e.subject)}</small>`:""}<h3>${esc(e.title)}</h3><strong>מה השתנה?</strong><p>${esc(e.text)}</p>
        ${e.meaning?`<strong>מה זה אומר עבורי?</strong><p>${esc(e.meaning)}</p>`:""}
        ${control("read","לצפייה בעדכון "+ic("arrow"),`data-seq="${e.seq}"`)}
      </article>`).join("");
    const confirming=confirmKey&&c.subscriptions.has(confirmKey)&&state.keys.includes(confirmKey)&&watched(confirmKey);
    const removal=confirming?`<div class="email-settings" role="group" aria-labelledby="remove-title">
      <strong id="remove-title">להסיר את ״${esc(itemTitle(confirming))}״?</strong>
      <p>הפריט יוסר מהדפדפן וגם העדכונים עליו יופסקו.</p>
      ${control("keep","ביטול")} ${control("confirm-remove","הסרה והפסקת עדכונים",`data-key="${esc(confirmKey)}"`)}</div>`:"";
    body.innerHTML=`${updatesPanel?.()||""}${mailPane()}${removal}
      <p id="follow-error" role="alert" ${error?"":"hidden"}>${esc(error)}</p>
      ${feedback?`<div class="notice-summary" role="status">${esc(feedback)}
        ${undo?control("undo","ביטול ההסרה"):""}</div>`:""}
      ${list.length?tabs+`<div class="follow-list">${selected==="all"?cards:messages||'<div class="watch-empty">'+ic("check")+'<strong>קראתם את כל העדכונים</strong></div>'}</div>`:
        `<div class="watch-empty">${ic("bookmark")}<strong>עדיין אין פריטים במעקב</strong>
          <p>לחצו על ״+ למעקב״ ליד שאלה, החלטה או אזור שמעניינים אתכם.</p>
          ${control("browse","למפה ולחיפוש "+ic("arrow"))}</div>`}
      ${!localOnly&&list.length&&selected==="all"?`<small class="watch-hint">${state.scope?"הפריטים נשמרים בדפדפן הזה. הפעמון בוחר מה ייכלל בסיכום.":"הפריטים נשמרים בדפדפן הזה גם בלי כניסה לחשבון."}</small>`:""}`;
  }

  async function remove(key){
    const subscribed=state.keys.includes(key);
    if(subscribed)await send("select",{key,enabled:false});
    if(c.subscriptions.has(key)&&!toggle(key))throw Error(subscribed?"stopped":"storage");
    if(key===pending){pending=mode=code=null;addressDraft="";}
  }
  async function run(action,target){
    if(busy)return;
    const key=target.dataset.key;
    const next=target.closest(".tracked-item")?.nextElementSibling?.querySelector("[data-track=remove]")?.dataset.key;
    error=feedback="";
    if(action!=="undo")undo=null;
    if(action!=="confirm-remove")confirmKey=null;
    busy=true;
    body.setAttribute("aria-busy","true");
    try{
      switch(action){
        case "all":case "news":view=action;break;
        case "browse":return openItem();
        case "read":{
          const item=updates().find(e=>e.seq===Number(target.dataset.seq));
          if(item){
            return openItem(item.target,item.seq);
          }
          break;
        }
        case "refresh":await refresh();break;
        case "keep":break;
        case "remove":{
          if(state.keys.includes(key)){confirmKey=key;break;}
          const entry=!watched(key)?.maintained&&c.subscriptions.entries().find(([id])=>id===key);
          const seen=state.scope&&local()[key];
          await remove(key);
          if(entry)undo={entry,seen};
          feedback="הפריט הוסר מהמעקב בדפדפן הזה.";
          break;
        }
        case "confirm-remove":{
          if(!key||confirmKey!==key||!state.keys.includes(key))break;
          await remove(key);
          confirmKey=null;
          feedback="הפריט הוסר והעדכונים עליו הופסקו.";
          break;
        }
        case "undo":{
          if(!undo)break;
          const {entry:[id,version],seen}=undo;
          if(!c.subscriptions.has(id)&&!c.subscriptions.save(id,version))throw Error("storage");
          if(state.scope&&Number.isInteger(seen))save({...local(),[id]:seen});
          undo=null;
          feedback="הפריט הוחזר למעקב.";
          changed();
          break;
        }
        case "login":case "bell":
          if(!state.scope){
            await openAccount({following:true});
            if(!body.isConnected)return;
            await refresh();
            if(!state.scope)break;
            // Signing in never toggles a subscription by itself.
            if(!key||state.address){
              mode=state.address?"manage":c.subscriptions.entries().length?"email":null;
              break;
            }
          }
          if(!state.address){mode="email";pending=key;}
          else if(key){
            const enabled=!state.keys.includes(key);
            await send("select",{key,enabled});
            if(enabled&&state.paused){
              mode="manage";
              feedback="הפריט נבחר. העדכונים עדיין מושהים ואפשר לחדש אותם בהגדרות.";
            }else feedback=enabled?"הפריט נוסף לסיכום בהדמיה.":"הפריט הוסר מהסיכום בהדמיה.";
          }
          break;
        case "start":
          addressDraft=target.elements.email.value.trim();
          await send("start",{email:addressDraft});
          mode="code";break;
        case "verify":
          await send("verify",{code:target.elements.code.value});
          mode="manage";code=null;addressDraft="";
          if(pending&&c.subscriptions.has(pending)){
            const item=pending;
            pending=null;
            try{await send("select",{key:item,enabled:true});}
            catch(e){
              if(e.message==="login")throw e;
              error="הכתובת אומתה, אבל הפריט לא נוסף לעדכונים. אפשר לנסות שוב באמצעות הפעמון.";
              break;
            }
          }
          feedback="הכתובת אומתה בהדמיה.";
          pending=null;
          break;
        case "settings":mode=mode?null:state.address?"manage":"email";pending=code=null;addressDraft="";break;
        case "email":mode="email";break;
        case "pause":await send("pause",{paused:!state.paused});break;
        case "stop":mode="stop";break;
        case "unsubscribe":
          await send("unsubscribe",stopToken?{token:stopToken}:{});
          mode=stopToken=null;
          feedback="עדכוני הדוא״ל הופסקו. הפריטים השמורים נשארו בדפדפן.";
          break;
        case "cancel":mode=pending=code=stopToken=null;addressDraft="";break;
      }
    }catch(e){
      if(e.message==="login")await refresh();
      error=errors[e.message]||errors.unavailable;
      if(e.message==="expired"){
        if(action==="verify"){mode="email";code=null;}
        else {mode=null;pending=stopToken=null;}
      }
    }finally{
      busy=false;body.removeAttribute("aria-busy");
    }
    if(!body.isConnected)return;
    render();
    const restore=action==="remove"?next:key;
    const input=body.querySelector("input");
    if(mode==="email"&&input)input.value=addressDraft;
    if(input&&error&&["start","verify"].includes(action)){
      input.setAttribute("aria-invalid","true");
      input.setAttribute("aria-describedby","follow-error");
    }
    const focus=body.querySelector('[data-track=keep]')||input||body.querySelector('[data-track=undo]')||[...body.querySelectorAll("[data-track]")].find(b=>
      b.dataset.track===action&&b.dataset.key===restore)||body.querySelector("button");
    focus?.focus({preventScroll:true});
    if(mode||error||feedback||action==="login"||confirmKey)body.scrollTop=0;
    if(error)body.querySelector("#follow-error").scrollIntoView({block:"nearest"});
    else focus?.scrollIntoView({block:"nearest"});
    if(mode==="email"&&!error&&!addressDraft){
      const profile=await account().catch(()=>null);
      if(input?.isConnected&&!input.value&&profile?.email)input.value=profile.email;
    }
  }
  body.addEventListener("input",e=>{
    if(!error)return;
    error="";
    body.querySelector("#follow-error").hidden=true;
    e.target.removeAttribute("aria-invalid");
    e.target.removeAttribute("aria-describedby");
  });
  body.addEventListener("click",e=>{
    const b=e.target.closest("[data-track]");
    if(b)run(b.dataset.track,b);
  });
  body.addEventListener("submit",e=>{e.preventDefault();run(e.target.dataset.alert,e.target);});
  function open(token,removal){
    view=removal?"all":null;
    confirmKey=removal;
    undo=code=pending=null;
    addressDraft=error=feedback="";
    stopToken=token;mode=token?"stop":null;
    render();
    refresh();
    return body;
  }
  function close(){
    pending=mode=code=stopToken=confirmKey=undo=null;
    addressDraft=feedback=error="";
    body.replaceChildren();
  }
  return {open,close,refresh,baseline,read,notice,updates,get storageKey(){return storageKey();},
    subscribed:key=>state.keys.includes(key),sync:()=>{if(body.isConnected&&!mode&&!busy)render();}};
}
