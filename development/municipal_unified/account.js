import {$,button,json} from "./catalog.js";

// Browsing doesn't need a session. Use the same Reader account and search
// allowance for every layer. Never store a password, address or account in tabs.
let session, pending, opening=0;
const dialog=$("#identity");
const channel=window.BroadcastChannel && new BroadcastChannel("municipal-account");
const messages={
  invalid_email:"כתובת הדוא״ל אינה תקינה.",invalid_login:"כתובת הדוא״ל או הסיסמה שגויות.",
  short_password:"יש לבחור סיסמה באורך 15 תווים לפחות.",registration_failed:"לא ניתן ליצור את החשבון. אם כבר נרשמת, אפשר לעבור לכניסה.",
  google_unavailable:"הכניסה עם Google אינה מוגדרת כראוי באתר זה. אפשר להיכנס עם דוא״ל וסיסמה.",
  try_later:"בוצעו ניסיונות רבים. אפשר לנסות שוב בעוד חמש דקות."
};

export function identityButton(){
  return button("account",`<svg viewBox="0 0 24 24" aria-hidden="true">
    <circle cx="12" cy="12" r="9.4"/><circle cx="12" cy="9.5" r="3.1"/>
    <path d="M5.5 18.7c1.8-5 11.2-5 13 0"/></svg><b aria-hidden="true"></b>`,
    "account",'aria-haspopup="dialog" aria-controls="identity"');
}
function paint(){
  const entry=$("#top .account");
  if(!entry)return;
  const label=session?.email?"החשבון שלי":"כניסה";
  entry.querySelector("b").textContent=(session?.email||"").slice(0,1).toUpperCase();
  entry.classList.toggle("signed-in",!!session?.email);
  entry.setAttribute("aria-label",label);
  entry.title=label;
}
export function refresh(){
  if(pending)return pending;
  const request=pending=json("/_account/session").then(data=>{
    if(pending!==request)return session;
    session=data;
    if(location.pathname==="/_account/reader/"&&!!session.admin!==!!window.localKatzrin)
      window.dispatchEvent(new Event("reader-account-change"));
    paint();return data;
  }).finally(()=>{if(pending===request)pending=null;});
  return request;
}
export function syncIdentity(){
  if(!$("#top .account"))return;
  paint();
  if(!session)refresh().catch(()=>{});
}
function sync(){
  if(!$("#top .account")&&!dialog.open){session=null;return;}
  const before=session?.email;
  refresh().then(()=>{
    if(dialog.open&&(session?.email||before)&&!dialog.hasAttribute("aria-busy")){
      if(session?.email&&dialog.dataset.from==="following")dialog.close();
      else contents(false);
    }
  }).catch(()=>{});
}
function sessionChanged(){
  // An earlier lookup may still have the old account's status.
  pending=null;
  // The managed Reader reloads the authorised catalogue on this event.
  if(location.pathname!=="/_account/reader/")sync();
  window.dispatchEvent(new Event("reader-account-change"));
}
if(channel)channel.onmessage=sessionChanged;
window.addEventListener("focus",sync);
const password=$("#password"),email=$("#email"),reveal=$("#reveal-password"),status=$("#account-error");
const progress=$("#account-progress"),retry=$("#account-retry"),credentials=$("#credentials");
function clearError(){
  status.hidden=true;
  status.textContent="";
  for(const input of [email,password]){
    input.removeAttribute("aria-invalid");
    input.removeAttribute("aria-describedby");
  }
  if(!$("#hint").hidden)password.setAttribute("aria-describedby","hint");
}
function showError(message,fields=[]){
  status.textContent=message;
  status.hidden=false;
  for(const input of fields){
    input.setAttribute("aria-invalid","true");
    input.setAttribute("aria-describedby","account-error");
  }
  fields[0]?.focus();
  status.scrollIntoView({block:"nearest"});
}
credentials.oninput=clearError;
credentials.addEventListener("invalid",event=>{
  event.preventDefault();
  const field=event.target;
  if(field!==credentials.querySelector("input:invalid"))return;
  showError(field===email?messages.invalid_email:field.validity.tooShort?messages.short_password:"יש להזין סיסמה.",[field]);
},true);
function busy(message=""){
  if(message)dialog.setAttribute("aria-busy","true");
  else dialog.removeAttribute("aria-busy");
  progress.hidden=!message;
  progress.textContent=message;
  for(const el of dialog.querySelectorAll("form button,.logout,.switch,.oauth"))el.disabled=!!message;
  email.readOnly=password.readOnly=!!message;
}
function visibility(visible){
  password.type=visible?"text":"password";
  reveal.setAttribute("aria-pressed",String(visible));
  reveal.title=visible?"הסתרת סיסמה":"הצגת סיסמה";
  reveal.setAttribute("aria-label",reveal.title);
}
function contents(register){
  const member=!!session?.email, left=session?.search?.remaining;
  const balance=Number.isInteger(left)?`חיפושי AI שנותרו${member?" היום":""}: ${left}`:"";
  $("#account-title").textContent=member?"החשבון שלי":register?"יצירת חשבון":"כניסה לחשבון";
  $("#account-info").textContent=member?session.email:dialog.dataset.from==="following"?
    "אחרי הכניסה נחזור למעקב כדי לבחור על מה לקבל עדכונים.":balance;
  $("#guest").hidden=member;
  $("#member").hidden=!member;
  $("#account-google").hidden=!session?.google;
  $("#account-plan").hidden=!member||!balance;
  if(member&&balance){
    $("#account-tier").textContent=session.tier==="paid"?"חברות בעמותה":"חשבון רגיל";
    $("#account-balance").textContent=balance;
    $("#account-meter").max=session.search.limit||left||1;
    $("#account-meter").value=left;
  }
  password.value="";
  visibility(false);
  password.autocomplete=register?"new-password":"current-password";
  password.minLength=register?15:1;
  $("#hint").hidden=!register;
  $("#submit").textContent=register?"יצירת חשבון":"כניסה";
  $("#mode-label").textContent=register?"כבר יש לך חשבון?":"עדיין אין לך חשבון?";
  $("#mode").textContent=register?"כניסה לחשבון":"הרשמה";
  $("#credentials").action=register?"/_account/register":"/_account/login";
  clearError();
  dialog.scrollTop=0;
  const run=async (action,data)=>{
    if(dialog.hasAttribute("aria-busy"))return;
    const view=opening;
    clearError();
    busy(action==="logout"?"יוצאים מהחשבון…":action==="register"?"יוצרים חשבון…":"מתחברים…");
    try{
      const res=await fetch("/_account/"+action,{method:"POST",headers:{"Content-Type":"application/json"},
        body:JSON.stringify(data),signal:AbortSignal.timeout(15000)});
      const result=await res.json();
      if(!res.ok)throw Error(result.error);
      if(action==="google"){
        // The preview has a separate account listener. HTTPS always returns to this origin.
        const callback=location.protocol==="https:"?location.origin:
          location.hostname==="127.0.0.1"?"http://127.0.0.1:31986":null;
        const url=new URL(result.url);
        if(url.origin!=="https://accounts.google.com"||
          !/^[a-zA-Z0-9_-]+\.apps\.googleusercontent\.com$/.test(url.searchParams.get("client_id")||"")||
          !callback||url.searchParams.getAll("redirect_uri").length!==1||
          url.searchParams.get("redirect_uri")!==callback+"/_account/google/callback")
          throw Error("google_unavailable");
        if(view!==opening||!dialog.open)return;
        try{
          sessionStorage.setItem("reader.google",JSON.stringify({
            until:Date.now()+600000,following:dialog.dataset.from==="following"
          }));
        }catch{}
        location.assign(url.href);
        return;
      }
      if(!result.ok)throw Error(result.error);
      session=null;
      channel?.postMessage("refresh");
      if(dialog.open)dialog.close();
      sessionChanged();
    }catch(e){
      if(view!==opening||!dialog.open)return;
      const fields={invalid_email:[email],invalid_login:[password,email],short_password:[password]};
      showError(messages[e.message]||"לא ניתן להשלים את הפעולה כעת. יש לנסות שוב.",fields[e.message]);
    }
    finally{if(view===opening)busy();}
  };
  if(member)dialog.querySelector(".logout").onclick=()=>run("logout",{});
  else {
    const google=dialog.querySelector(".oauth");
    if(google)google.onclick=()=>run("google",{});
    dialog.querySelector(".switch").onclick=()=>{
      contents(!register);
      (email.value&&email.validity.valid?password:email).focus();
    };
    dialog.querySelector("form").onsubmit=e=>{
      e.preventDefault();
      run(register?"register":"login",Object.fromEntries(new FormData(e.target)));
    };
  }
}
$("#account-close").onclick=()=>dialog.close();
reveal.onclick=()=>visibility(password.type==="password");
dialog.onclick=e=>{
  if(e.target!==dialog)return;
  const box=dialog.getBoundingClientRect();
  if(e.clientX<box.left||e.clientX>box.right||e.clientY<box.top||e.clientY>box.bottom)dialog.close();
};
dialog.onclose=()=>{
  ++opening;
  if(!dialog.dataset.from)$("#top .account")?.focus({preventScroll:true});
  delete dialog.dataset.from;
  busy();
  credentials.reset();
  visibility(false);
  $("#account-info").textContent="";
  status.hidden=true;
};
async function loadAccount(){
  const view=++opening;
  $("#account-title").textContent="החשבון שלי";
  $("#guest").hidden=$("#member").hidden=retry.hidden=true;
  clearError();
  busy("בודקים את מצב החשבון…");
  try{
    await refresh();
    if(!dialog.open||opening!==view)return;
    if(dialog.dataset.from==="following"&&session?.email)dialog.close();
    else contents(false);
  }catch{
    if(!dialog.open||opening!==view)return;
    retry.hidden=false;
    showError("לא הצלחנו לבדוק אם אתם מחוברים. אפשר לנסות שוב או לסגור ולהמשיך לקרוא.");
  }finally{
    if(opening===view)busy();
  }
}
retry.onclick=loadAccount;
export async function openAccount({following=false}={}){
  const panel=$("#panel");
  const valid=()=>following?panel.open&&panel.dataset.view==="following":!!$("#top .account")&&!panel.open;
  if(dialog.open||!valid())return;
  if(following){
    dialog.dataset.from="following";
    panel.close();
  }
  loadAccount();
  dialog.showModal();
  if(following){
    await new Promise(resolve=>dialog.addEventListener("close",resolve,{once:true}));
    if(!panel.open&&panel.querySelector(".follow-center"))panel.showModal();
  }
}
