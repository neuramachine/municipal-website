import {$,ic,esc,button,json} from "./catalog.js";

// Browsing doesn't need a session. Use the same Reader account and search
// allowance for every layer. Never store a password, address or account in tabs.
let session, pending, googleWindow;
const dialog=$("#identity");
const channel=window.BroadcastChannel && new BroadcastChannel("municipal-account");
const messages={
  invalid_email:"בדקו את כתובת הדוא״ל.",invalid_login:"כתובת הדוא״ל או הסיסמה שגויות.",
  short_password:"בחרו סיסמה של 15 תווים לפחות.",registration_failed:"לא ניתן ליצור חשבון. אם כבר נרשמתם, עברו לכניסה.",
  google_unavailable:"לא ניתן להיכנס עם Google כרגע. אפשר להיכנס עם דוא״ל וסיסמה.",
  popup_blocked:"אפשרו חלון כניסה חדש בדפדפן או היכנסו עם דוא״ל וסיסמה.",
  try_later:"נסו שוב בעוד חמש דקות."
};

export function identityButton(){
  return button("account",ic("person")+"<span></span>","account",'aria-haspopup="dialog" aria-controls="identity"');
}
function paint(){
  const entry=$("#top .account");
  if(!entry)return;
  const label=session?.email?"החשבון שלי":"כניסה";
  entry.querySelector("span").textContent=label;
  entry.setAttribute("aria-label",label);
  entry.title=label;
}
export function refresh(){
  if(!pending)pending=json("/_account/session").then(data=>{
    session=data;paint();return data;
  }).finally(()=>{pending=null});
  return pending;
}
export function syncIdentity(){
  if(!$("#top .account"))return;
  paint();
  if(!session)refresh().catch(()=>{});
}
function sync(){
  if(!$("#top .account")){session=null;return;}
  refresh().then(()=>{
    if(session.email&&googleWindow&&!googleWindow.closed)googleWindow.close();
    if(dialog.open&&session.email)contents(false);
  }).catch(()=>{});
}
if(channel)channel.onmessage=sync;
window.addEventListener("focus",sync);
function contents(register){
  const member=!!session?.email;
  const title=member?"החשבון שלי":register?"יצירת חשבון":"כניסה לחשבון";
  const left=session?.search?.remaining;
  dialog.innerHTML=`<header><h2 id="identity-title">${title}</h2>
    <button class="close" aria-label="סגירה" type="button">${ic("close")}</button></header>
    ${member?`<p dir="auto">${esc(session.email)}</p>
      ${Number.isInteger(left)?`<p>נותרו לך ${left} חיפושים במקורות היום.</p>`:""}
      <p>המעקב והלשוניות נשמרים בדפדפן הזה.</p>
      <button type="button" class="outline logout">יציאה מהחשבון</button>`:
    `<p>אפשר לעיין בכל המידע ובמסמכים גם ללא חשבון.</p>
      <form method="post" action="/_account/${register?"register":"login"}">
        <label>דוא״ל<input type="email" dir="ltr" name="email" autocomplete="username" maxlength="254" required></label>
        <label>סיסמה<input type="password" dir="ltr" name="password" minlength="${register?15:1}" maxlength="256"
          autocomplete="${register?"new":"current"}-password" required></label>
        ${register?"<small>15 תווים לפחות</small>":""}
        <button type="submit" class="solid">${register?title:"כניסה"}</button>
      </form>
      <button class="switch" type="button">${register?"יש לי חשבון":"יצירת חשבון חדש"}</button>
      ${session?.google?'<button class="oauth" type="button">כניסה עם Google ↗</button>':""}`}
    <p role="alert"></p>`;
  dialog.querySelector(".close").onclick=()=>dialog.close();
  const run=async (action,data)=>{
    const controls=dialog.querySelectorAll("form button,.logout,.switch,.oauth");
    controls.forEach(el=>el.disabled=true);
    const status=dialog.querySelector("[role=alert]");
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
      if(status.isConnected)dialog.close();
      sync();
    }catch(e){
      if(action==="google")googleWindow?.close();
      status.textContent=messages[e.message]||"לא הצלחנו להתחבר לשירות. נסו שוב.";}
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
dialog.onclose=()=>dialog.replaceChildren();
export async function openAccount(){
  if(!$("#top .account")||$("#panel").open)return;
  try{await refresh();}catch{}
  if(!$("#top .account"))return;
  contents(false);
  dialog.showModal();
}
