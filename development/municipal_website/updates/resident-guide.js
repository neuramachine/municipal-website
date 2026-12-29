// The private Reader only presents reviewed revisions. A bookmark and its read
// position stay in this browser. No address, draft or search history is stored.
const separate=document.documentElement.hasAttribute("data-transfer");
const viewModule=separate?await import("./resident-transfer.js"):null;
const {button,esc,ic,displayValue:text}=viewModule||await import("./catalog.js");
const {town,navigation}=viewModule||await import("./directory.js");
const {cite}=viewModule||await import("./sources.js");

const control=(action,label,cls="",attrs="")=>button("resident-guide",label,cls,
  `data-action="${action}" ${attrs}`);
const attr=(id,step)=>`data-id="${esc(id)}"${step?` data-step="${step}"`:""}`;
const open=(q,label,cls="",step,attrs="")=>control("open",label,cls,attr(q.id,step)+attrs);
const icon=name=>`<i class="tab-icon" data-icon="${esc(name)}" aria-hidden="true">${ic(name)}</i>`;
const key=q=>"question:"+q.id;
const linkTitle=title=>`<span>${text(title)}</span>${ic("arrow")}`;
const blurb=(label,value)=>value?`<section class="rq-part"><h3>${label}</h3><p>${text(value)}</p></section>`:"";

export function residentGuide(c,{navigate,updateFollows,brief,refs}){
  const data=c.data.resident_questions, questions=new Map(), owners=new Map();
  const extra=data.continuing;
  const managed=extra&&window.localKatzrin?.current&&data.approved&&
    window.localKatzrin.investigations(data,c.city,c.subscriptions);
  // Only isolated review and transfer pages require the offline map.
  // Signing in to the regular Reader leaves the map choice unchanged.
  if(location.pathname!=="/_account/reader/"){
    window.readerMapProvider="local";
    const provider=document.querySelector("#provider");
    if(provider)provider.hidden=true;
  }
  const style=document.createElement("link");
  style.rel="stylesheet";style.href=window.localKatzrin?"./resident-guide.css":"/resident-guide.css";document.head.append(style);
  for(const project of data.projects)for(const q of project.questions){
    questions.set(q.id,q); owners.set(q.id,project);
  }
  const storage="reader.resident.v1."+c.city;
  const read=()=>{
    try{
      const saved=JSON.parse(localStorage.getItem(storage));
      if(saved?.at&&typeof saved.at==="object"&&Array.isArray(saved.read))return saved;
    }catch{}
    return {at:{},read:[]};
  };
  const write=state=>{try{localStorage.setItem(storage,JSON.stringify(state));return true;}catch{return false;}};
  const followed=q=>c.subscriptions.has(key(q));
  const follows=()=>[...questions.values()].filter(followed);
  const layered=managed&&location.pathname==="/_account/reader/";
  const home=(extra={})=>navigate({browse:"discover",layer:layered&&extra.investigation?1:2,...extra});
  const current=t=>t.browse==="discover"&&questions.get(t.investigation);
  function state(t){
    if(t.browse!=="discover")return {};
    const q=current(t);
    if(q)return {investigation:q.id,step:q.versions[t.step-1]?t.step:q.versions.length};
    if(extra&&panels().some(p=>p.id===t.lens)){
      const value={lens:t.lens};
      const place=extra.places.find(p=>p.id===t.place);
      if(t.lens==="places"&&place){
        value.place=place.id;
        if(place.points.some(p=>p.id===t.feature)||place.projects.some(p=>p.feature.id===t.feature))
          value.feature=t.feature;
      }
      if(t.lens==="money"&&extra.collections.some(g=>g.id===t.group))value.group=t.group;
      return value;
    }
    return t.classic?{classic:true}:t.journal?{journal:true}:{};
  }
  function parse(p){
    return state({browse:"discover",investigation:p.get("investigation"),
      step:Number(p.get("step")),classic:!separate&&p.has("classic"),journal:p.has("journal"),
      lens:p.get("lens"),place:p.get("place"),group:p.get("group"),feature:p.get("feature")});
  }
  function route(t,p){
    for(const [name,v] of Object.entries(state(t)))p.set(name,v===true?"1":String(v));
  }
  // An explicit next-arrival click advances the simulation, never the clock.
  // Announcements were grouped by development and approved on the server.
  const noticeStep=(n,id)=>n.steps?.[id]??n.step;
  function news(){
    if(managed)return managed.unread();
    const seen=read();
    return data.notices.flatMap(n=>{
      if(seen.read.includes(n.id))return [];
      const match=n.questions.filter(id=>{
        const at=seen.at[id], q=questions.get(id);
        const step=noticeStep(n,id);
        if(!q||!followed(q)||!at||step<=at.since)return false;
        const arrived=extra&&at.available&&step>at.available&&
          q.versions[at.available-1]?.revision===at.head;
        return step<=at.through||arrived;
      });
      return match.length?[{...n,match}]:[];
    });
  }
  function advance(q,step){
    const s=read();
    for(const item of owners.get(q.id).questions){
      const row=s.at[item.id];
      const position=item===q?step:item.versions.findIndex(v=>v.development===q.versions[step-1]?.development)+1;
      if(followed(item)&&row&&position)row.through=Math.max(row.through,position);
    }
    return write(s);
  }
  function follow(q){
    const saved=followed(q);
    return control("follow",ic("bookmark")+(layered?`<span>${saved?"במעקב":"+ למעקב"}</span>`:saved?"במעקב":"מעקב אחר השאלה"),
      layered?"outline save tiny":"outline save",`${attr(q.id)} aria-pressed="${saved}" aria-label="${saved?"הסרה מהמעקב":"מעקב אחר השאלה"} · ${esc(q.title)}"`);
  }
  function tracking(){
    if(managed)return control("tracking",ic("bookmark")+"המעקב שלי"+(news().length?" · "+news().length:""),"outline tiny");
    const count=follows().length, alerts=news().length;
    return control("journal",ic("bookmark")+`השאלות שלי (${count})`+
      (alerts?` <span class="new-info">${alerts===1?"עדכון אחד":alerts+" עדכונים"}</span>`:""),"outline tiny");
  }
  function journal(){
    const alerts=news(), rows=follows();
    if(managed)return `<section class="rq-sheet"><h1 id="heading">שאלות במעקב</h1>${tracking()}</section>`;
    return `<div class="rq-tools">${control("home",ic("back")+"לכל השאלות","return")}</div>
      <section class="rq-sheet"><h1 id="heading">שאלות במעקב</h1>
      <p class="rq-meta">המעקב פרטי בדפדפן הזה. הודעות ההדגמה אינן נשלחות.</p>
      ${alerts.length?`<h2>מה השתנה?</h2>${alerts.map(n=>{
        const q=questions.get(n.match[0]);
        return control("notice",`<strong>${text(n.heading)}</strong><span>${text(n.text)}</span>
          <small>${n.match.map(k=>text(questions.get(k).title)).join(" · ")}</small>`,
          "rq-message",`data-notice="${esc(n.id)}" ${attr(q.id,noticeStep(n,q.id))}`);
      }).join("")}`:`<p class="rq-empty">אין עדכונים חדשים לשאלות שבמעקב.</p>`}
      <h2>שאלות ששמרתי</h2>${rows.map(q=>`<div class="rq-saved">
        ${open(q,linkTitle(q.title),"rq-link")}${control("remove","הסרה","tiny",attr(q.id))}</div>`).join("")||
       '<p>פותחים שאלה ולוחצים על ״מעקב אחר השאלה״.</p>'}</section>`;
  }
  function tile(q,why){
    const p=owners.get(q.id);
    const latest=q.versions.at(-1);
    const change=extra&&["inform","correct"].includes(latest.notice)?latest.message:null;
    return open(q,`<span class="tile-top"><span>${icon(p.icon)}${esc(p.label)}</span>
       ${followed(q)?ic("bookmark"):""}</span><strong>${text(q.title)}</strong>
       <span class="teaser">${text(change||q.teaser)}</span>
       ${why?`<span class="rq-why">${text(why)}</span>`:""}
       <span class="story-date"><span>${text(q.versions.at(-1).when)}</span>${ic("arrow")}</span>`,"tile");
  }
  function panels(){
    return [
      ...(extra.places.length?[{id:"places",label:"בסביבה שלי",icon:"pin"}]:[]),
      ...(extra.collections.length?[{id:"money",label:"מה הובטח ומה בוצע",icon:"chart"}]:[]),
      ...(extra.windows.length?[{id:"takepart",label:"איך אפשר להשתתף",icon:"calendar"}]:[]),
      ...(extra.checks.length?[{id:"check",label:"בדיקת טענות",icon:"talk"}]:[]),
      {id:"find",label:"חיפוש בתשובות",icon:"search"}
    ];
  }
  function showPanel(id,label,params={},cls="outline tiny",active){
    return control("panel",label,cls,`data-lens="${id}" `+
      Object.entries(params).map(([k,v])=>`data-${k}="${esc(v)}"`).join(" ")+
      (active===undefined?"":` aria-pressed="${!!active}"`));
  }
  function panelLinks(current){
    return `<nav class="rq-panels" aria-label="דרכים לגלות מידע">${panels().map(p=>showPanel(p.id,
      ic(p.icon)+esc(p.label),{},"outline",p.id===current)).join("")}</nav>`;
  }
  function chosen(s,name){
    return new Set(Array.isArray(s[name])?s[name]:name==="interests"&&s.interest?[s.interest]:[]);
  }
  function pick(s,field,id,label,cls="outline tiny"){
    const active=chosen(s,field).has(id);
    return control("pick",esc(label),cls,`data-field="${field}" data-pick="${esc(id)}" aria-pressed="${active}"`);
  }
  function personal(){
    const s=read(), interests=chosen(s,"interests"),areas=chosen(s,"places"),projects=chosen(s,"projects");
    const picks=new Map(),events=news();
    // Use the reviewer's assessment for a project's highlighted development.
    // This does not enroll the resident for notifications about its siblings.
    const highlight=p=>p.questions.find(q=>["inform","correct"].includes(q.versions.at(-1).notice))||p.questions[0];
    // Combine only explicit choices and reviewed relationships. Never use a search or a draft.
    function add(id,why){
      const q=questions.get(id),owner=owners.get(id);
      if(!q)return;
      const row=picks.get(owner.id);
      if(row){
        if(!row.why.includes(why)&&row.question===q)row.why.push(why);
        if(row.question!==q)row.more.set(id,why);
      }else picks.set(owner.id,{question:q,why:[why],more:new Map()});
    }
    const updated=new Set(events.flatMap(n=>n.match));
    for(const id of updated)add(id,"עדכון שטרם קראתם לשאלה שבמעקב.");
    for(const q of follows())if(!updated.has(q.id))add(q.id,"הוספתם את השאלה למעקב.");
    for(const place of extra.places)if(areas.has(place.id))for(const loc of place.projects){
      const p=data.projects.find(p=>p.id===loc.project);
      add(highlight(p).id,`בחרתם באזור ${place.name}. ${loc.limit}`);
    }
    for(const p of data.projects){
      for(const match of p.matches)if(c.subscriptions.has(match.key))
        add(match.question||highlight(p).id,match.why);
      if(projects.has(p.id))add(highlight(p).id,`בחרתם בנושא ${p.label}.`);
    }
    for(const id of interests)for(const x of data.interests.find(f=>f.id===id)?.picks||[])add(x.question,x.why);
    const selected=!!(interests.size||areas.size||projects.size||follows().length||picks.size);
    const chosenRows=[...picks.values()];
    const first=managed&&!selected?managed.recommended().slice(0,3).map(({entry,why})=>({question:entry.q,why:[why]})):
      selected?chosenRows.slice(0,3):data.projects.slice(0,3).map(p=>({question:highlight(p),why:[]}));
    const visible=new Set(first.map(a=>a.question.id));
    const candidates=chosenRows.flatMap(row=>[row,...Array.from(row.more,([id,why])=>({question:questions.get(id),why:[why]}))]);
    const more=candidates.filter(a=>!visible.has(a.question.id));
    const all=data.projects.filter(p=>p.questions.some(q=>!visible.has(q.id)&&!candidates.some(x=>x.question.id===q.id)));
    const listRow=(q,note)=>open(q,`<span class="news-copy"><span class="news-title"><strong>${text(q.title)}</strong></span>
      <span class="teaser">${text(note)}</span></span>${ic("chevron")}`,"choice");
    return `<header class="discover-head"><div><p>${esc(extra.name)} · בדיקה במקורות עד ${esc(data.as_of)}</p>
      <h1 id="heading">${separate?"שאלות לתושבים":"מה כדאי לי לדעת?"}</h1>
      ${separate?"":control("classic","לסקירה הכללית"+ic("arrow"),"local-link")}</div>${town}</header>
      <div class="rq-tools">${panelLinks()}${tracking()}</div>
      ${separate?"":`<details class="rq-personal"${matchMedia("(min-width: 861px)").matches?" open":""}>
        <summary>התאמה אישית · תחומי עניין, אזורים ונושאים${areas.size+projects.size+interests.size?" ("+(areas.size+projects.size+interests.size)+")":""}</summary>
        <div class="rq-select" role="group" aria-label="בחירת תחומי עניין">
          <b>מעניין אותי</b>${data.interests.map(x=>pick(s,"interests",x.id,x.label)).join("")}
          ${areas.size||projects.size||interests.size?control("clear","ניקוי הבחירות","local-link tiny"):""}</div>
        <details class="rq-more-picks"${s.expand?" open":""}><summary>בחירת אזורים ונושאים${projects.size+areas.size?" · "+(projects.size+areas.size):""}</summary>
          <div class="rq-select"><b>אזורים</b>${extra.places.map(x=>pick(s,"places",x.id,x.name)).join("")}</div>
          <div class="rq-select"><b>נושאים</b>${data.projects.map(x=>pick(s,"projects",x.id,x.label)).join("")}</div></details>
      </details>`}
      ${selected?`<div class="rq-line"><h2>לפי הבחירות שלך</h2><span class="rq-meta">הבחירות נשמרות בדפדפן הזה בלבד.</span></div>`:""}
      ${first.length?`<section class="featured tiles" aria-label="שאלות שכדאי להכיר">${first.map(row=>
        tile(row.question,row.why.slice(0,2).join(" "))).join("")}</section>`:
        `<p class="rq-empty">אין כרגע עדכון מאומת לבחירות האלה. אפשר לעיין בכל השאלות למטה.</p>`}
      ${[...areas].map(id=>extra.places.find(p=>p.id===id)).filter(Boolean).map(p=>
        showPanel("places",linkTitle("מה מופיע במפה באזור "+p.name),{place:p.id},"rq-link")).join("")}
      <div class="news-grid">
        ${more.length?`<section class="news"><h2>${ic("bookmark")}עוד לפי הבחירות שלך</h2>${more.map(r=>listRow(r.question,r.why[0])).join("")}</section>`:""}
        ${all.length?`<section class="news"><h2>${ic("talk")}עוד שאלות ב${esc(extra.name)}</h2>
        ${all.flatMap(p=>p.questions.filter(q=>!visible.has(q.id)&&!candidates.some(x=>x.question.id===q.id))
          .map(q=>listRow(q,p.label))).join("")}</section>`:""}
        <section class="news"><h2>${ic("time")}מה חדש מאז הבדיקה הקודמת?</h2>
          <p class="rq-help">פתחו תשובה קודמת, שמרו את השאלה ובחרו ״למסמך הבא״. שינוי מהותי יופיע ב״השאלות שלי״. המעקב מקומי בלבד.</p>
          ${data.notices.slice(-1).map(n=>open(questions.get(n.questions[0]),linkTitle("לנסות מעקב · "+n.heading),"rq-link",n.step-1)).join("")}
          <p class="rq-meta">הדגמה פרטית של סדר הגעת מקורות. התשובות נבדקו בנפרד באמצעות בינה מלאכותית, ללא אישור אנושי.</p>
        </section>
      </div>`;
  }
  function connections(q,p){
    const extras=extra.related.filter(ids=>ids.includes(q.id))
      .map(ids=>questions.get(ids.find(id=>id!==q.id))).filter(Boolean);
    const area=extra.places.find(x=>x.projects.some(m=>m.project===p.id));
    const group=extra.collections.find(g=>g.steps.some(s=>s.question===q.id));
    return extras.map(item=>open(item,linkTitle(item.title),"rq-link")).join("")+
      (group?showPanel("money",linkTitle("שלבי המעקב · "+group.title),{group:group.id},"rq-link"):"")+
      (area?showPanel("places",linkTitle("עוד באזור "+area.name),{place:area.id},"rq-link"):"")+
      (extra.windows.some(w=>w.question===q.id)?showPanel("takepart",linkTitle("מועדים והשתתפות"),{},"rq-link"):"");
  }
  function selectedPlace(t){
    return extra.places.find(p=>p.id===t.place)||extra.places.find(p=>chosen(read(),"places").has(p.id))||
      extra.places.find(p=>p.projects.length)||extra.places[0];
  }
  function places(t){
    const area=selectedPlace(t),s=read();
    if(!area)return `<p>לא נמצאו גבולות מאומתים בגרסה הזו.</p>`;
    const info=f=>`${esc(f.source)}${f.as_of?" · "+esc(f.as_of.split("-").reverse().join(".")):" · ללא תאריך במקור"}`;
    const selected=t.feature||area.id;
    const mapLink=(id,label)=>showPanel("places",ic("pin")+esc(label),{place:area.id,feature:id},"tiny outline",id===selected);
    const pickLabel=chosen(s,"places").has(area.id)?"נבחר לגילוי אישי":"הוספה לגילוי אישי";
    return `<p class="rq-help">בחרו אזור כדי להפריד בין מה שמסומן במפה לבין תכניות ודיווחים. אין צורך להזין כתובת.</p>
      <div class="rq-select" role="group" aria-label="בחירת אזור">${extra.places.map(p=>showPanel("places",
        esc(p.name),{place:p.id},"tiny outline",area.id===p.id)).join("")}</div>
      <div class="rq-line"><h2>${ic("pin")}${esc(area.name)}</h2>
        <div class="rq-tools">${pick(s,"places",area.id,pickLabel)}${button("map",ic("pin")+"למפה","outline tiny")}</div>
      </div>
      <p class="rq-meta">גבולות האזור · ${info(area)}. ${mapLink(area.id,"הצגת האזור")}</p>
      <div class="rq-duo"><section class="rq-group"><h2>מה בתכנון או במעקב?</h2>
        ${area.projects.map(entry=>{
          const p=data.projects.find(p=>p.id===entry.project);
          const linked=entry.question?p.questions.find(q=>q.id===entry.question):p.questions[0];
          if(!linked)return "";
          const status=entry.same?"גבול האזור משמש להתמצאות":
            entry.share!==null?`כ־${entry.share}% משטח התכנית המסומן חופף לאזור שבחרתם`:"נקודת המוסד נמצאת באזור שבחרתם";
          return `<div class="rq-block"><h3>${text(p.label)}</h3><p>${text(linked.versions.at(-1).answer)}</p>
            <p class="rq-why">${text(status)}.</p><p>${text(entry.limit)}</p>
            <p class="rq-meta">${info(entry.feature)}</p>${mapLink(entry.feature.id,entry.feature.name)}
            ${p.questions.map(q=>open(q,linkTitle(q.title),"rq-link")).join("")}</div>`;
        }).join("")||"<p>אין בבדיקה הזו תכנית או שינוי שנקשרו לאזור. ייתכנו שינויים נוספים.</p>"}
      </section><section class="rq-group"><h2>מה מופיע בשכבות המפה?</h2>
        <p class="rq-meta">נקודות מתוך המקורות שנבדקו. אין בכך אימות של פעילות היום, מקום פנוי, אזור רישום או מרחק הליכה.</p>
        ${area.points.map(f=>`<div class="rq-point">${mapLink(f.id,f.name)}<small>${info(f)}</small></div>`).join("")||
          "<p>לא נמצאו כאן נקודות מתוך השכבות שנבדקו. אין להסיק שאין שירותים באזור.</p>"}
      </section></div><p class="rq-meta">החישוב נעשה מול גבולות שמורים. כשמוצג אחוז, הוא מתייחס לשטח התכנית במפה, ולא לאחוז השכונה שתשתנה.</p>`;
  }
  function money(t){
    const group=extra.collections.find(g=>g.id===t.group)||extra.collections[0];
    return `<div class="rq-select" role="group" aria-label="נושא למעקב">${extra.collections.map(g=>
      showPanel("money",`<span>${text(g.title)}</span>`,{group:g.id},"outline",group===g)).join("")}</div>`+groupDetails(group);
  }
  function groupDetails(group){
    const amount=v=>`<bdi dir="ltr">${Number(v).toLocaleString("en-US")} ₪</bdi>`;
    const link=(step,label)=>open(questions.get(step.question),linkTitle(label),"rq-link",step.step);
    return `<h2><span>${text(group.subtitle)}</span></h2><p class="rq-help">${text(group.intro)}</p>
      ${group.numbers?`<div class="rq-duo"><section class="rq-group"><h3>נתוני המקור בשקלים</h3>
      ${group.numbers.map(x=>open(questions.get(group.steps[x.step-1].question),
        `<span>${text(x.name)}</span><strong>${amount(x.amount)}</strong>`,"rq-value",group.steps[x.step-1].step)).join("")}
      <p class="rq-meta">לחיצה על שורת סכום פותחת את השלב והמסמכים שעליהם הוא מבוסס.</p></section>
      <section class="rq-group"><h3>איך חושב ההפרש?</h3>${group.calculations.map(x=>
        `<details class="rq-calc"><summary><span>${text(x.title)}</span><strong>${amount(x.result)}</strong></summary>
         <p class="rq-meta">${text(group.numbers[x.left].name)} פחות ${text(group.numbers[x.right].name)}</p>
         <div dir="ltr">${amount(group.numbers[x.left].amount)} − ${amount(group.numbers[x.right].amount)} = ${amount(x.result)}</div></details>`).join("")}</section></div>`:""}
      <ol class="rq-flow">${group.steps.map((s,i)=>{
        const q=questions.get(s.question),v=q.versions[s.step-1];
        return `<li class="rq-block"><span class="rq-num">${i+1}</span><div>
          <p class="rq-meta">${text(v.when)}</p><h3>${text(s.label)}</h3>
          <p>${text(v[s.field])}</p>${link(s,"לתשובה ולמקורות")}</div></li>`;
      }).join("")}</ol>`;
  }
  function actionsPanel(){
    return `<p class="rq-help">לפי החומר שנבדק עד ${text(data.as_of)}. מועדי הגשה אינם מועדי ביצוע. אין כאן אישור שהרשמה פתוחה כעת.</p>
      <div class="rq-duo">${extra.windows.map(w=>{
        const q=questions.get(w.question),v=q.versions[w.step-1];
        const status={ended:"המועד חלף",unconfirmed:"נדרש בירור לפני פעולה",disputed:"המועד בפועל לא אומת"}[w.status];
        return `<section class="rq-group"><div class="rq-line"><h3>${text(w.kind)}</h3>
          <span class="rq-state">${status}</span></div><p class="rq-meta">${text(w.subject)}${w.display?" · "+text(w.display):""}</p>
          ${w.replaced?`<p class="rq-meta">מועדים שהוחלפו · ${w.replaced.map(text).join(" · ")}</p>`:""}
          <p>${text(w.conflict||v.answer)}</p><p><b>מה אפשר לעשות כעת?</b> ${text(v.action)}</p>
          ${open(q,linkTitle("לפרטים, למקורות ולניסוח פנייה"),"rq-link",w.step)}</section>`;
      }).join("")}</div>`;
  }
  function factChecks(){
    return `<p class="rq-help">בחרו טענה כדי לראות מה נמצא במקורות, מה חסר ואיך אפשר לבדוק. הטענות מנוסחות כדוגמאות.</p>
      ${extra.checks.map(x=>{
        const q=questions.get(x.question),v=q.versions[x.step-1];
        return `<details class="rq-fact"><summary><strong>״${text(x.claim)}״</strong>
          <span class="rq-why">${text(x.summary)}</span></summary>
          <p>${text(v.answer)}</p>${blurb("מה אי אפשר להסיק?",v.missing)}
          ${open(q,linkTitle("לתשובה המלאה ולמקורות"),"rq-link",x.step)}</details>`;
      }).join("")}${showPanel("find",linkTitle("חיפוש נושא נוסף בתשובות"),{},"rq-link")}`;
  }
  function find(){
    return `<p class="rq-help">חיפוש בשאלות ובתשובות שנבדקו ב${esc(extra.name)}. התאמה במילים עוזרת למצוא מקור. היא אינה אישור לטענה חדשה.</p>
      <div class="rq-search"><label>נושא או שאלה<textarea rows="1" role="searchbox" enterkeyhint="search" maxlength="200" autocomplete="off" dir="auto"></textarea></label>
        ${control("lookup",ic("search")+"חיפוש","primary")}</div>
      <div class="rq-results" role="status"></div>`;
  }
  function panel(t){
    const current=panels().find(p=>p.id===t.lens);
    if(!current)return personal();
    const show={places,money,takepart:actionsPanel,check:factChecks,find};
    return `<div class="rq-tools">${control("home",ic("back")+"לכל השאלות","return")}${tracking()}</div>
      ${panelLinks(current.id)}
      <article class="rq-sheet"><div class="rq-line"><h1 id="heading">${text(current.label)}</h1>
        <span class="rq-meta">${esc(extra.name)} · עד ${esc(data.as_of)}</span></div>
        ${show[current.id](t)}<p class="rq-meta rq-disclosure">הדגמה פרטית · בדיקה עצמאית בסיוע בינה מלאכותית, ללא אישור אנושי.</p></article>`;
  }
  async function toolsAction(action,b,t,s){
    const d=b.dataset;
    if(action==="panel"){
      home(state({browse:"discover",lens:d.lens,place:d.place,group:d.group,feature:d.feature}));
      if(d.lens==="places"&&d.feature)
        document.querySelector('.rq [data-do="map"]')?.click();
      return true;
    }
    if(action==="pick"||action==="clear"){
      if(action==="clear"){
        delete s.projects;delete s.interests;delete s.interest;delete s.places;delete s.expand;
      }else{
        const list={interests:data.interests,places:extra.places,projects:data.projects}[d.field];
        if(!list?.some(p=>p.id===d.pick))return true;
        const values=chosen(s,d.field);
        if(values.has(d.pick))values.delete(d.pick);else values.add(d.pick);
        s[d.field]=[...values];delete s.interest;
        s.expand=!!b.closest(".rq-more-picks");
      }
      if(!write(s)){b.textContent="השמירה לא זמינה";return true;}
      const pane=b.closest(".rq"),offset=pane.scrollTop;
      home(state(t));
      const frame=document.querySelector(".rq");
      if(frame){
        const options=frame.querySelector(".rq-personal");
        if(options&&d.pick)options.open=true;
        frame.scrollTop=offset;
        [...frame.querySelectorAll("[data-pick]")].find(btn=>btn.dataset.field===d.field&&btn.dataset.pick===d.pick)?.focus({preventScroll:true});
      }
      return true;
    }
    if(action!=="lookup")return false;
    const field=b.closest(".rq-search").querySelector("textarea");
    const slot=b.closest(".rq-sheet").querySelector(".rq-results");
    const query=field.value.trim();
    if(!query){slot.textContent="כדי לחפש, כתבו מילה או שאלה.";return true;}
    slot.textContent="מחפשים בתשובות שנבדקו…";b.disabled=true;
    try{
      const response=window.localKatzrin?await window.localKatzrin.lookup(query):await fetch("/context-api/ask",{method:"POST",credentials:"omit",
        headers:{"Content-Type":"application/json"},body:JSON.stringify({resident_search:query})});
      if(!response.ok)throw Error();
      const body=await response.json();
      if(body.code!==extra.code||managed&&body.edition!==data.edition||!body.results.every(r=>r.revision===questions.get(r.id)?.versions.at(-1).revision))throw Error();
      slot.innerHTML=body.results.length?`<h2>תשובות שעשויות להתאים</h2>${body.results.map(r=>{
        const q=questions.get(r.id);
        return `<div class="rq-block"><h3>${text(q.title)}</h3><p>${text(r.answer)}</p>
           ${managed&&q.versions.at(-1).effect?`<p>${text(q.versions.at(-1).effect)}</p>`:""}
           <p class="rq-meta">${text(r.unknown)}</p>${open(q,linkTitle("להמשך הבדיקה ולמקורות"),"rq-link")}</div>`;
      }).join("")}`:"לא נמצאה תשובה מתאימה בבדיקה הזו. אפשר לנסות ניסוח אחר.";
    }catch{slot.textContent="לא ניתן לאמת את הגרסה כרגע. רעננו את הדף כדי להמשיך.";}
    finally{b.disabled=false;}
    return true;
  }
  if(extra)document.addEventListener("keydown",e=>{
    if(e.key==="Enter"&&e.target.matches?.(".rq-search textarea")&&!e.isComposing&&!e.shiftKey){
      e.preventDefault();e.target.closest(".rq-search").querySelector("button").click();
    }
  });
  function discovery(){
    if(extra)return personal();
    const {interest:setting,read:seen}=read();
    const profile=data.interests.find(p=>p.id===setting);
    const related=new Map();
    for(const p of data.projects){
      const saved=p.questions.find(followed);
      const match=p.matches.find(m=>c.subscriptions.has(m.key));
      if(saved||match)related.set(p.id,{question:saved?.id||match?.question||p.questions[0].id,
        why:saved?"בחרתם לעקוב אחרי השאלה הזו.":match.why});
    }
    const picks=profile?.picks?.slice()||[...related.values()];
    if(!profile)for(const p of data.projects){
      if(!related.has(p.id))picks.push({question:p.questions[0].id});
    }
    const featured=picks.slice(0,3);
    const visible=new Set(featured.map(v=>owners.get(v.question).id));
    const others=data.projects.filter(p=>!visible.has(p.id));
    // Offer the step before a reviewed change. Opening it never subscribes the reader.
    const example=data.notices.find(n=>visible.has(n.project)&&!seen.includes(n.id)&&
      n.questions.some(id=>!followed(questions.get(id))));
    const sample=example?.questions.map(id=>questions.get(id)).find(q=>!followed(q));
    return `<header class="discover-head"><div><p>${esc(c.name)} · בדיקה במקורות</p>
      <h1 id="heading">מה כדאי לי לדעת?</h1>
      ${control("classic","לסקירה הכללית"+ic("arrow"),"local-link")}</div>${town}</header>
      <div class="rq-tools"><div class="rq-prefs" role="group" aria-label="תחומי עניין לבחירה">
        ${[{id:"",label:"הכול"},...data.interests].map(p=>control("interest",esc(p.label),"",
           `data-interest="${esc(p.id)}" aria-pressed="${p.id===(profile?.id||"")}"`)).join("")}</div>${tracking()}</div>
      <section class="featured tiles" aria-label="שאלות שכדאי להכיר">
        ${featured.map(p=>tile(questions.get(p.question),p.why)).join("")}</section>
      <div class="news-grid"><section class="news"><h2>${ic("talk")}עוד שאלות בקצרין</h2>
      ${others.map(p=>open(p.questions[0],`<span class="news-copy"><span class="news-title">
        <strong>${text(p.questions[0].title)}</strong></span><span class="teaser">${text(p.label)}</span>
        </span>${ic("chevron")}`,"choice")).join("")}</section>
      <section class="news"><h2>${ic("time")}איך המעקב עובד?</h2>
        <p class="rq-help">פתחו תשובה קודמת ולחצו על ״מעקב אחר השאלה״. ברשימת השלבים בחרו ״למסמך הבא״. עדכון משמעותי יופיע ב״השאלות שלי״.</p>
        ${sample?open(sample,`<span>לנסות מעקב · ${esc(owners.get(sample.id).label)}</span>${ic("arrow")}`,"rq-link rq-example",example.step-1):""}
        <p class="rq-meta">הדגמה פרטית ממסמכים אמיתיים · ${text(data.as_of)}. הבחירה נשמרת רק כאן.</p>
      </section></div>`;
  }
  function evidence(v,current){
    return `<section class="rq-evidence"><h2>${ic("doc")}על מה מבוססת התשובה?</h2>
      ${v.proof.map(r=>`<div class="rq-ref">
        ${r.section?`<details class="rq-web" data-doc="${esc(r.doc)}" data-section="${r.section}">
          <summary>${ic("doc")}${esc(r.title)} · קטע ${r.section}</summary>
          <p class="rq-meta">טקסט מקורי מהעותק השמור${r.captured?" · נשמר ב־"+esc(r.captured):""}</p>
          <blockquote>${esc(r.sectionText)}</blockquote>
          ${r.url?`<a href="${esc(r.url)}" target="_blank" rel="noopener noreferrer">לדף באתר המועצה כיום</a>`:""}
        </details>`:cite({...r,record:""},"tiny outline",r.title)}
        <span>${text(r.note)}</span>
        </div>`).join("")}
      <p class="rq-meta">אלה המקורות שעליהם מבוססת התשובה. ייתכנו מסמכים נוספים.</p>
      ${current&&v.decisions.length?`<h3>החלטות קשורות</h3>${v.decisions.map(d=>
        button("go",linkTitle(d.title),"rq-link",`data-key="record:${esc(d.id)}"`)).join("")}`:""}</section>`;
  }
  function timeline(q,step){
    if(q.versions.length<2)return "";
    return `<section class="rq-time"><h2>${ic("time")}איך התשובה השתנתה?</h2>
      <p class="rq-meta">${managed?"השלבים מוצגים לפי סדר הבדיקה. מקור מוקדם עשוי להתגלות מאוחר יותר.":"סדר הגעת המקורות בהדגמה."} בחרו שלב כדי לקרוא מה היה ידוע אז.</p>
      <ol>${q.versions.map((v,i)=>`<li>${control("open",`<span>${text(v.when)}</span>
        <strong>${text(v.heading)}</strong>`,"rq-step",attr(q.id,i+1)+
        ` aria-pressed="${step===i+1}"`)}</li>`).join("")}</ol>
      ${step<q.versions.length?control("next","למסמך הבא"+ic("arrow"),"primary",attr(q.id,step+1)):
        control("open","חזרה לתשובה הראשונה","outline tiny",attr(q.id,1))}</section>`;
  }
  // Carry the selected revision by reference. Only the cited, page-addressable
  // evidence enters the regular scoped search. A web section is not a PDF page.
  function selection(t){
    if(!managed)return;
    const q=current(t);
    if(!q)return;
    const step=state(t).step,v=q.versions[step-1],pages=new Map();
    for(const ref of v.proof)if(!ref.section&&Number.isInteger(ref.page)&&ref.page>0&&
        c.data.source_copies[ref.sha]===ref.doc)
      pages.set(ref.doc+":"+ref.page,[ref.doc,ref.page]);
    return {records:[],pages:[...pages.values()],kind:"מקורות השאלה",label:q.title,
      investigation:q.id,revision:v.revision,step,web:v.proof.some(r=>r.section)};
  }
  function followUp(ask){
    const scope=ask?.selection;
    if(layered&&ask&&!scope&&ask.related?.length){
      // A loose word match in one index is not enough to offer another
      // project's answer underneath a city question.
      const links=c.search(ask.query).hits.filter(({row})=>row.kind==="question"&&ask.related.includes(row.id))
        .map(({row})=>questions.get(row.id)).filter(Boolean);
      if(!links.length)return "";
      return `<section class="answer-part"><span class="kicker">שאלות קשורות שנבדקו במקורות</span>
        ${links.slice(0,2).map(q=>open(q,linkTitle(q.title),"rq-link")).join("")}</section>`;
    }
    if(!scope?.investigation||ask.state==="loading"||ask.state==="unavailable")return "";
    const q=questions.get(scope.investigation),v=q?.versions[scope.step-1];
    if(v?.revision!==scope.revision)return "";
    const latest=scope.step===q.versions.length;
    const siblings=latest?owners.get(q.id).questions.filter(item=>item!==q):[];
    const matches=ask.related||[];
    const related=siblings.find(item=>matches[0]===item.id);
    const reference=related?.versions.at(-1);
    return `<section class="answer-part">
      ${reference?`<span class="kicker">שאלה קשורה שנבדקה במקורות</span>
        ${open(related,linkTitle(related.title),"rq-link")}
        <p>${text(reference.answer)}</p><p>${text(reference.effect)}</p><p class="note">${text(reference.missing)}</p>`:""}
      <span class="kicker">${latest?"מה ידוע על השאלה המקורית?":"מה היה ידוע בשלב הזה?"}</span>
      <h3>${text(q.title)}</h3>
      <p>${text(v.answer)}</p>
      ${v.effect?`<p>${text(v.effect)}</p>`:""}
      ${v.missing?`<p class="note">${text(v.missing)}</p>`:""}
      ${v.lead?blurb("מה יוכל לשנות את התשובה?",v.lead):""}
      ${open(q,linkTitle("לשאלה ולמקורות"),"rq-link",scope.step)}
      ${scope.web?'<p class="note">החיפוש הנוסף בעמודי המסמכים בלבד. קטעי האתר מצורפים לשאלה המקורית.</p>':""}
      ${latest?follow(q):""}<p class="rq-feedback" role="status"></p>
      ${siblings.some(item=>item!==related)?"<h3>עוד באותו נושא</h3>":""}
      ${siblings.filter(item=>item!==related).map(item=>open(item,linkTitle(item.title),"rq-link")).join("")}
      </section>`;
  }
  function share(t){
    const q=current(t);
    if(!managed||!q)return;
    const step=state(t).step,v=q.versions[step-1];
    const references=new Map();
    for(const r of v.proof){
      const pages=references.get(r.doc)||{title:r.title,parts:new Set()};
      pages.parts.add(r.section?"קטע "+r.section:"עמ׳ "+r.page);
      references.set(r.doc,pages);
    }
    return {title:q.title,date:v.when,asOf:data.as_of,previous:step!==q.versions.length,
      answer:v.answer,effect:v.effect,missing:v.missing,
      sources:[...references.values()].map(r=>r.title+" · "+[...r.parts].join(", ")).join("\n")};
  }
  // Project events are dated by the municipality. Revisions below them
  // are ordered by review and may include much older documents.
  function projectHistory(p){
    const stages=(c.stages.get(p.id)||[]).filter(e=>refs.forEvent(e).length);
    if(!stages.length)return "";
    return `<section class="rq-part rq-project"><h2>${ic("time")}איך התפתח הפרויקט?</h2>
      ${stages.map(e=>`<details class="rq-related">
        <summary><bdi>${esc(e.display_date||e.undatedLabel||"ללא תאריך")}</bdi> · ${text(e.heading)}</summary>
        <p>${text(e.body)}</p>${refs.forEvent(e).map(s=>cite(s,"outline tiny","למקור")).join("")}
      </details>`).join("")}</section>`;
  }
  function deeper(q,v){
    const {check,group}=managed.entries.get(q.id);
    const related=group?.steps.every(s=>questions.get(s.question)?.versions[s.step-1]?.revision===s.revision);
    return (check?`<section class="rq-part"><h2>בדיקת טענה מול המקורות</h2>
      <p>${text(check.claim)}</p><strong>${text(check.summary)}</strong></section>`:"")+
      (v.more?blurb(text(v.more.question),v.more.answer):"")+
      (related?`<details class="rq-related rq-comparison"><summary>${ic("chart")} ${text(group.title)} · ${group.numbers?"סכומים וחישובים":"מה הובטח ומה בוצע"}</summary>
        ${groupDetails(group)}</details>`:"");
  }
  function detail(t,q){
    const p=owners.get(q.id),step=state(t).step,v=q.versions[step-1];
    const previous=q.versions[step-2];
    const current=step===q.versions.length;
    const status={inform:"יש סיבה לעדכן",correct:"תיקון לתשובה",silent:"בלי התרעה",hold:"העדכון ממתין לאימות",baseline:"נקודת ההתחלה"};
    const alert=news().find(n=>n.match.includes(q.id)&&noticeStep(n,q.id)===step);
    const more=p.questions.filter(item=>item!==q);
    const related=current&&extra?connections(q,p):"";
    const full=current&&!separate&&c.issues.has(p.id);
    const tools=layered?"":`<div class="rq-tools">${control("home",ic("back")+"לכל השאלות","return")}${tracking()}</div>`;
    return `${tools}
      <div class="rq-grid">
      <article class="rq-sheet">
        <div class="rq-line"><span class="rq-topic">${separate?esc(extra.name)+" · ":icon(p.icon)}${esc(p.label)}</span>
          <span class="rq-meta">${current?"לפי המקורות שנבדקו":managed?"תשובה קודמת":"תשובה קודמת בהדגמה"} · ${text(v.when)}</span></div>
        <h1 id="heading">${text(q.title)}</h1>
        <p class="rq-answer">${text(v.answer)}</p>
        ${layered&&t.layer===3?evidence(v,current)+(current?deeper(q,v):""):""}
        ${layered&&t.layer===2&&current?projectHistory(p):""}
        ${managed&&current?blurb("מה זה אומר עבורי?",v.effect):""}
        ${layered?"":`<div class="rq-actions">${managed&&!current?open(q,"לתשובה העדכנית","primary"):follow(q)}
          ${p.map&&current?button("map",ic("pin")+"מיקום במפה","outline"):""}
          ${control("evidence",ic("doc")+"מקורות","outline")}
          ${q.versions.length>1?control("history",ic("time")+"שלבים","outline rq-mobile"):""}
        </div>`}
        <p class="rq-feedback" role="status">${followed(q)?"במעקב בדפדפן הזה בלבד. לא יישלחו הודעות.":""}</p>
        ${previous&&(!layered||t.layer===3||v.notice==="correct")?`<section class="rq-change">
          <h2>${managed?"מה התברר בבדיקה הזו?":"מה השתנה?"}</h2><p>${text(v.delta)}</p>
          <details><summary>מה ידענו קודם?</summary><p>${text(previous.answer)}</p></details>
          <div class="rq-decision"><b>${managed?(alert?"עדכון שטרם נקרא":"משמעות העדכון"):alert?"עדכון בהדגמה":status[v.notice]}</b> · ${text(v.why)}</div>
          ${v.resolution?`<details><summary>${extra?"איך נבדקה המסקנה?":"מדוע השתנתה ההחלטה על ההתרעה?"}</summary><p>${text(separate?"המקורות נקראו בנפרד. לאחר שהקוראים חלקו ביניהם, בדיקה נוספת מול המסמכים הכריעה מה אפשר להסיק. פירוט המקורות מופיע בהמשך.":v.resolution)}</p></details>`:""}</section>`:""}
        ${!managed||!current?blurb("מה זה אומר עבורי?",v.effect):""}
        ${blurb("מה עדיין לא ידוע?",v.missing)}
        ${blurb("מה אפשר לעשות?",v.action)}
        <details class="rq-draft"><summary>${ic("doc")}ניסוח פנייה למועצה</summary>
          <label>טיוטה לעריכה במכשיר הזה בלבד
            <textarea rows="5" dir="rtl" spellcheck="false">${esc(v.inquiry)}</textarea></label>
          ${control("copy","העתקה","outline tiny")} <small role="status">הפנייה לא נשלחה</small>
        </details>
        ${p.map&&current?`<p class="rq-meta rq-map-note">${text(p.map.note)} · ${text(p.map.source)}</p>`:""}
        ${!layered?evidence(v,current):t.layer===2?control("proof",ic("book")+"למקורות","outline tiny"):""}
        <p class="rq-meta">${layered?"תצוגה מקומית":"הדגמה פרטית"} · ${text(data.as_of)} · ${text(v.coverage)} · בדיקה עצמאית בסיוע בינה מלאכותית, ללא אישור אנושי.</p>
      </article>
      <aside class="rq-side">
        ${!layered||t.layer===3?timeline(q,step):""}
        ${more.length||v.more||related||full?`<section><h2>${ic("talk")}מה עוד אפשר לשאול?</h2>
          ${more.map(item=>open(item,linkTitle(item.title),"rq-link",current?item.versions.length:
            item.versions.findIndex(x=>x.development===v.development)+1||Math.min(step,item.versions.length))).join("")}
          ${v.more&&(!layered||t.layer!==3||!current)?`<details class="rq-related"><summary>${text(v.more.question)}</summary><p>${text(v.more.answer)}</p></details>`:""}
          ${related}
          ${full?button("go","לציר הזמן המלא"+ic("arrow"),"outline tiny",`data-key="project:${esc(p.id)}"`):""}
        </section>`:""}
        <section class="rq-lead"><h2>${ic("bulb")}מה יוכל לשנות את התשובה?</h2><p>${text(v.lead)}</p></section>
        ${layered&&t.layer===2?timeline(q,step):""}
      </aside></div>`;
  }
  function view(t){
    const q=current(t);
    const body=q?detail(t,q):t.journal?journal():extra&&t.lens?panel(t):discovery();
    return `${navigation(t)}<div class="discovery-body rq${extra?" rq-plus":""}" role="region" aria-labelledby="heading" tabindex="0">${body}</div>`;
  }
  function mapInfo(t,info){
    if(extra&&t.lens==="places"){
      const place=selectedPlace(t),key=state(t).feature||place?.id;
      if(!place)return;
      const feature=place.points.find(p=>p.id===key);
      const project=place.projects.find(p=>p.feature.id===key);
      return {...info,title:feature?.name||project?.feature.name||place.name,
        mapped:{id:key,features:[key],limit:project?.limit||"מיקום לפי השכבה שנבדקה. אין כאן קביעה של זכאות או שיוך מגרש."}};
    }
    const q=current(t),m=q&&owners.get(q.id)?.map;
    if(!m||state(t).step!==q.versions.length)return;
    return {...info,title:q.title,mapped:{id:q.id,features:[m.id],limit:m.note}};
  }
  async function act(t,b){
    const {id,step,interest,notice,action}=b.dataset,q=questions.get(id);
    const s=read();
    if(layered&&action==="seen"){
      if(managed.seen(b.dataset.notice))updateFollows();
      return;
    }
    if(extra&&await toolsAction(action,b,t,s))return;
    switch(action){
      case "tracking":if(layered)document.querySelector("#top [data-do=saved]").click();
        else if(managed)location.assign(window.localKatzrin.following);return;
      case "home":return home();
      case "classic":return home({classic:true});
      case "journal":return home({journal:true});
      case "interest":{
        s.interest=interest;
        if(!write(s)){b.textContent="השמירה לא זמינה";return;}
        return home();
      }
      case "copy":{
        const pane=b.closest(".rq-draft"), box=pane.querySelector("textarea");
        try{await navigator.clipboard.writeText(box.value);pane.querySelector("small").textContent="הטיוטה הועתקה. לא נשלח דבר.";}
        catch{box.focus();box.select();pane.querySelector("small").textContent="אפשר להעתיק את הטקסט המסומן.";}
        return;
      }
      case "history":
      case "evidence":{
        const node=document.querySelector(action==="history"?".rq-time":".rq-evidence");
        node.scrollIntoView({block:"start"});
        node.querySelector("button,summary")?.focus({preventScroll:true});
        return;
      }
    }
    if(!q)return;
    if(action==="follow"||action==="remove"){
      const saved=followed(q),row=c.items.get(key(q));
      const v=managed?q.versions.length:state(t).step||q.versions.length;
      if(!c.subscriptions.save(key(q),saved?null:row?c.version(row):q.versions[v-1].revision)){
        b.textContent="השמירה לא זמינה";return;
      }
      if(saved)delete s.at[id];else s.at[id]={since:v,through:v,
        available:q.versions.length,head:q.versions.at(-1).revision};
      if(!write(s)){
        c.subscriptions.save(key(q),saved?(row?c.version(row):q.versions[v-1].revision):null);
        b.textContent="השמירה לא זמינה";return;
      }
      updateFollows();
      if(action==="remove")return home({journal:true});
      b.outerHTML=follow(q);
      const button=document.querySelector('[data-do="resident-guide"][data-action="follow"]');
      button.focus({preventScroll:true});
      document.querySelector(".rq-feedback").textContent=saved?"השאלה הוסרה מהמעקב.":
        managed?"השאלה נוספה למעקב שלי בדפדפן הזה. עדכונים יופיעו בביקור הבא לאחר שינוי מהותי.":"השאלה נשמרה בדפדפן הזה. המעקב הוא הדגמה בלבד.";
      if(managed)return;
      document.querySelector('.rq [data-action="journal"]').outerHTML=tracking();
      return;
    }
    if(action==="notice"&&news().some(n=>n.id===notice&&n.match.includes(id))){
      s.read.push(notice);write(s);
    }
    if(action==="next"&&!managed&&!advance(q,Number(step))){b.textContent="השמירה לא זמינה";return;}
    if(["open","next","notice"].includes(action)){
      const chosen=Number(step)||q.versions.length;
      home({investigation:id,step:chosen,...(layered&&t.investigation===id&&step?{layer:t.layer}:{})});
    }
  }
  // The public catalogue and a maintained answer may share an ID. Never
  // splice one person's question, timeline or citations into the other.
  function reading(t){
    const q=current(t);
    if(!layered||!q)return;
    const entry=managed.entries.get(q.id),step=state(t).step,v=q.versions[step-1];
    const latest=step===q.versions.length;
    const watch=latest?follow(q):open(q,ic("time")+"<span>לתשובה העדכנית</span>","tiny outline",q.versions.length,' aria-label="לתשובה העדכנית"');
    const tools=`<div class="item-actions">${entry.p.map&&latest?
      button("map",ic("pin")+"<span>מפה</span>","tiny map-link",'aria-label="הצגה במפה" title="מפה"'):""}${watch}</div>`;
    return {q,step,v,latest,entry,tools};
  }
  function readLayer(t,{q,step,v,latest,entry,tools},fact,title){
    const feedback='<p class="rq-feedback" role="status"></p>';
    const p=entry.p;
    if(t.layer===1){
      // Reuse the public primary page only if this exact maintained
      // revision also cites it. Previous answers keep their own proof.
      const info=latest&&c.describe(c.items.get(key(q)));
      const source=info?.card&&brief(info).primary;
      const direct=source&&v.proof.find(r=>r.doc===source.doc&&r.page===source.page&&!r.section);
      const proof=direct?cite({...direct,record:""},"tiny quick-source","למקור"):
        control("proof",ic("book")+"למקורות","tiny quick-source");
      return `<article class="brief"><div class="row eyebrow"><span class="kicker">בקצרה · ${latest?"בדיקה מקומית":"תשובה קודמת"}</span>${tools}</div>
        <div class="brief-body" tabindex="0" role="region" aria-labelledby="heading">
        ${title(q.title)}
        <dl class="facts">
        ${fact("where","נושא",p.label,"pin")}
        ${fact("when",latest?"נבדק עד":"מועד המקור",latest?data.as_of:v.when,"calendar")}
        ${fact("what","מה ידוע?",v.answer)}
        ${fact("who","מה זה אומר עבורי?",v.effect,"talk")}
        ${fact("gap","מה עדיין לא ידוע?",v.missing,"bulb")}
        </dl>${feedback}</div>
        <div class="row actions">${proof}${button("wider","לתמונה הרחבה"+ic("arrow"),"explain",'data-depth="2"')}</div></article>`;
    }
    return `<div class="discovery-body rq rq-plus" tabindex="0" role="region" aria-labelledby="heading">
      ${detail(t,q)}</div>`;
  }
  function updates(){
    return news().map(n=>`<article class="watch-update"><h3>${text(n.heading)}</h3><p>${text(n.text)}</p>
      ${n.match.map(id=>{
        const q=questions.get(id),step=noticeStep(n,id),v=q.versions[step-1];
        const correction=v.notice==="correct"?blurb("מה תוקן?",v.delta)+blurb("למה?",v.why):"";
        return correction+open(q,linkTitle(q.title),"rq-link",step);
      }).join("")}
      ${control("seen","סימון כנקרא","tiny outline",`data-notice="${esc(n.id)}"`)}</article>`).join("");
  }
  return {view,act,state,parse,write:route,mapInfo,selection,followUp,share,reading,readLayer,
    entries:layered?managed.entries:undefined,updates,recommended:()=>managed.recommended(),
    forget:id=>managed.forget(id),
    pick:(q,label,cls="choice")=>open(q,label,cls),
    jump:id=>{if(layered&&questions.has(id)){home({investigation:id});return true;}},
    exact(query){
      if(!managed)return false;
      const hits=[...questions.values()].filter(q=>q.title.trim()===query);
      if(hits.length!==1)return false;
      home({investigation:hits[0].id});return true;
    },
    unread:()=>news().length,
    search:extra?query=>{
      home({lens:"find"});
      const field=document.querySelector(".rq-search textarea");
      if(!field)return;
      field.value=query;
      field.closest(".rq-search").querySelector("button").click();
    }:null,
    openTracking(){
      if(layered)return false;
      if(managed){location.assign(window.localKatzrin.following);return true;}
      const keys=c.subscriptions.entries().map(([k])=>k);
      if(!keys.length||keys.some(k=>!k.startsWith("question:")||!questions.has(k.slice(9))))return false;
      home({journal:true});return true;
    },
    saved:()=>`<div class="rq-access">${tracking()}</div>`,
    caption:t=>current(t)?.title||(t.browse==="discover"&&!t.classic?(t.journal?"שאלות במעקב":
      (extra&&panels().find(p=>p.id===t.lens)?.label)||"מה כדאי לי לדעת?"):"")};
}
