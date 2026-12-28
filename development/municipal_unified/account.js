import {$,button,json} from "./catalog.js";

// Browsing doesn't need a session. Use the same Reader account and search
// allowance for every layer. Never store a password, address or account in tabs.
let session, pending, googleWindow;
const dialog=$("#identity");
const channel=window.BroadcastChannel && new BroadcastChannel("municipal-account");
const messages={
  invalid_email:"כתובת הדוא״ל אינה תקינה.",invalid_login:"כתובת הדוא״ל או הסיסמה שגויות.",
  short_password:"יש לבחור סיסמה באורך 15 תווים לפחות.",registration_failed:"לא ניתן ליצור את החשבון. אם כבר נרשמת, אפשר לעבור לכניסה.",
  google_unavailable:"הכניסה עם Google אינה מוגדרת כראוי באתר זה. אפשר להיכנס עם דוא״ל וסיסמה.",
  popup_blocked:"אפשרו חלון כניסה חדש בדפדפן או היכנסו עם דוא״ל וסיסמה.",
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
  if(!pending)pending=json("/_account/session").then(data=>{
    session=data;
    if(location.pathname==="/_account/reader/"&&!!session.admin!==!!window.localKatzrin)
      window.dispatchEvent(new Event("reader-account-change"));
    paint();return data;
  }).finally(()=>{pending=null});
  return pending;
}
export function syncIdentity(){
  if(!$("#top .account"))return;
  paint();
  if(!session)refresh().catch(()=>{});
}
function sync(){
  if(!$("#top .account")&&!dialog.open){session=null;return;}
  refresh().then(()=>{
    if(session.email&&googleWindow&&!googleWindow.closed)googleWindow.close();
    if(dialog.open&&session.email){
      if(dialog.dataset.from==="following")dialog.close();
      else contents(false);
    }
  }).catch(()=>{});
}
function sessionChanged(){
  sync();
  window.dispatchEvent(new Event("reader-account-change"));
}
if(channel)channel.onmessage=sessionChanged;
window.addEventListener("focus",sync);
const password=$("#password"),reveal=$("#reveal-password"),status=$("#account-error");
function visibility(visible){
  password.type=visible?"text":"password";
  reveal.setAttribute("aria-pressed",String(visible));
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
  password.autocomplete=register?"new-password":"current-password";
  password.minLength=register?15:1;
  $("#hint").hidden=!register;
  $("#submit").textContent=register?"יצירת חשבון":"כניסה";
  $("#mode-label").textContent=register?"כבר יש לך חשבון?":"עדיין אין לך חשבון?";
  $("#mode").textContent=register?"כניסה לחשבון":"הרשמה";
  $("#credentials").action=register?"/_account/register":"/_account/login";
  status.hidden=true;
  status.textContent="";
  dialog.scrollTop=0;
  const run=async (action,data)=>{
    const controls=dialog.querySelectorAll("form button,.logout,.switch,.oauth");
    controls.forEach(el=>el.disabled=true);
    status.hidden=true;
    status.textContent="";
    try{
      if(action==="google"){
        googleWindow=window.open("about:blank","_blank","popup,width=560,height=730");
        if(!googleWindow)throw Error("popup_blocked");
        googleWindow.opener=null;
      }
      const res=await fetch("/_account/"+action,{method:"POST",headers:{"Content-Type":"application/json"},
        body:JSON.stringify(data),signal:AbortSignal.timeout(15000)});
      const result=await res.json();
      if(!res.ok)throw Error(result.error);
      if(action==="google"){
        // The managed Reader owns Google's registered loopback callback.
        const url=new URL(result.url);
        if(url.origin!=="https://accounts.google.com"||
          !/^[a-zA-Z0-9_-]+\.apps\.googleusercontent\.com$/.test(url.searchParams.get("client_id")||"")||
          url.searchParams.get("redirect_uri")!=="http://127.0.0.1:31986/_account/google/callback")
          throw Error("google_unavailable");
        googleWindow.location.replace(url.href);
        return;
      }
      if(!result.ok)throw Error(result.error);
      session=null;
      channel?.postMessage("refresh");
      if(dialog.open)dialog.close();
      sessionChanged();
    }catch(e){
      if(action==="google")googleWindow?.close();
      status.textContent=messages[e.message]||"לא ניתן להשלים את הפעולה כעת. יש לנסות שוב.";
      status.hidden=false;
      dialog.scrollTop=0;
    }
    finally{controls.forEach(el=>el.disabled=false);}
  };
  if(member)dialog.querySelector(".logout").onclick=()=>run("logout",{});
  else {
    const google=dialog.querySelector(".oauth");
    if(google)google.onclick=()=>run("google",{});
    dialog.querySelector(".switch").onclick=()=>contents(!register);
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
  delete dialog.dataset.from;
  $("#credentials").reset();
  visibility(false);
  $("#account-info").textContent="";
  status.hidden=true;
};
export async function openAccount({following=false}={}){
  const panel=$("#panel");
  const valid=()=>following?panel.open&&panel.dataset.view==="following":!!$("#top .account")&&!panel.open;
  if(dialog.open||!valid())return;
  try{await refresh();}catch{session=null;}
  if(dialog.open||!valid()||following&&session?.email)return;
  if(following){
    dialog.dataset.from="following";
    panel.close();
  }
  contents(false);
  dialog.showModal();
  if(following){
    await new Promise(resolve=>dialog.addEventListener("close",resolve,{once:true}));
    if(!panel.open&&panel.querySelector(".follow-center"))panel.showModal();
  }
}
