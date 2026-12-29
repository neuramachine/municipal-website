import {$,button,ic,watchSourceLinks} from "./catalog.js";
import {cite,resultSource,zoomPage} from "./sources.js";
import {permitNotice} from "./context.js";

// Expand in place so the map keeps its camera, layers and selected point.
export function bindMapSize(container,toggle){
  const doc=container.ownerDocument;
  function size(wide){
    container.classList.toggle("map-wide",wide);
    if(doc!==document)doc.defaultView.frameElement?.classList.toggle("map-wide",wide);
    toggle.innerHTML=ic(wide?"back":"open");
    toggle.title=wide?"חזרה":"הגדלת המפה";
    toggle.setAttribute("aria-label",toggle.title);
    toggle.setAttribute("aria-expanded",String(wide));
  }
  toggle.onclick=()=>size(!container.classList.contains("map-wide"));
  doc.defaultView.addEventListener("keydown",event=>{
    if(event.key!=="Escape"||!container.classList.contains("map-wide")||
       doc.querySelector("dialog[open],.protocolLayerMenu[open],.layoutQuestions[open]"))return;
    event.preventDefault();
    size(false);
    toggle.focus({preventScroll:true});
  },true);
  size(false);
  return ()=>{if(container.classList.contains("map-wide"))size(false);};
}

function bindMapTools({doc,root}){
  const map=doc.querySelector("#narrative-map"),frame=map?.querySelector("#layout-govmap");
  const aerial=map?.querySelector(".protocolAerial"),info=map?.querySelector('[aria-controls="protocol-map-info"]');
  if(!frame||!info||!aerial){
    doc.defaultView.addEventListener("resident-geography-map-ready",()=>bindMapTools({doc,root}),{once:true});
    return;
  }
  // Keep the Reader's own actions and their live provider/layer state. The
  // external GovMap link belongs with the other map sources, as in layer one.
  const full=map.querySelector(".protocolFullMapLink");
  if(full){
    full.className="u-govmap-link";
    full.innerHTML=ic("areas")+"פתיחת האזור ב־GovMap";
    doc.querySelector("#protocol-map-info .protocolMapInfoBody").append(full);
  }
  const slot=doc.createElement("div");
  slot.className="u-map-slot";
  slot.innerHTML='<div class="u-map-actions" role="group" aria-label="תצוגת המפה"><button type="button" aria-controls="narrative-map"></button></div>';
  info.innerHTML=ic("info");
  slot.firstElementChild.append(aerial,info);
  frame.before(slot);
  const reset=bindMapSize(map,slot.querySelector("button"));
  root.addEventListener("reader-map-layout",reset);
}

// Mount the Reader's actual dashboard and timeline inside the existing tab.
// Only public identifiers cross the frame boundary. Search and sign-in live here.
export function investigation(c,views,{action,visit,save,current,openDoc,pickPoint}){
  const host=$("#desk");
  let state;
  const selected=s=>s===state&&s.t===current()&&!host.hidden;
  const frameDoc=()=>state?.frame.contentDocument;
  const preview=()=>frameDoc()?.querySelector("#preview-body");
  function sections(s){
    return s.analysis?s.analysis.querySelectorAll("details"):s.doc.querySelectorAll(".u-case details");
  }
  function snapshot(){
    if(!state?.ready)return;
    const {doc,t}=state;
    const pane=doc.querySelector(".mainCivicWorkspace");
    const content=state.analysis||doc;
    t.desk={...t.desk,study:content.querySelector('.u-switch [aria-pressed=true]')?.dataset.index,
      y:pane.scrollTop||doc.documentElement.scrollTop,
      mode:pane.dataset.readerView,map:!!doc.querySelector("#narrative-map:not([inert]) #layout-govmap"),
      open:[...sections(state)].flatMap((d,i)=>d.open?[i]:[]),
      sides:["reading","discovery"].map(id=>doc.getElementById("narrative-toggle-"+id)?.getAttribute("aria-expanded")!=="false")};
  }
  function stop(){
    if(state){snapshot();clearTimeout(state.timer);state.abort.abort();state=null;}
    host.replaceChildren();
  }
  function error(s){
    if(s!==state)return;
    clearTimeout(s.timer);
    host.innerHTML=`<div class="wait" role="alert"><h2>לא ניתן לטעון את הלוח</h2>
      <p>אפשר לחזור לסקירה או לנסות לטעון שוב.</p>
      ${button("retry-desk","ניסיון נוסף","solid")}${button("wider","לתמונה הרחבה","outline")}</div>`;
  }
  function chooseStudy(doc,index){
    const controls=doc.querySelectorAll(".u-switch button");
    const sections=doc.querySelectorAll(".u-studies .u-study");
    if(!controls[index]||!sections[index])return;
    controls.forEach((b,i)=>b.setAttribute("aria-pressed",String(i===index)));
    sections.forEach((el,i)=>el.hidden=i!==index);
  }
  function reveal(s){
    if(s!==state||s.ready||!s.surface||!s.root?.dataset.readerReady||!s.styled)return;
    clearTimeout(s.timer);
    const {doc,t,info}=s;
    s.ready=true;
    if(!info.record)document.title=info.title+" · הרשות שלי";
    const saved=t.desk;
    if(saved){
      chooseStudy(s.analysis||doc,Number(saved.study));
      if(saved.open)sections(s).forEach((d,i)=>d.open=saved.open.includes(i));
      ["reading","discovery"].forEach((id,i)=>{
        const b=doc.getElementById("narrative-toggle-"+id);
        if(b&&saved.sides?.[i]===false&&b.getAttribute("aria-expanded")==="true"&&b.offsetWidth)b.click();
      });
    }
    host.querySelector(".wait")?.remove();
    s.frame.classList.add("ready");
    s.frame.inert=false;
    $("#top .share").disabled=false;
    syncQuestions();
    s.frame.contentWindow.requestAnimationFrame(()=>{
      if(!s.frame.isConnected)return;
      const pane=doc.querySelector(".mainCivicWorkspace");
      if(saved?.y){pane.scrollTop=saved.y;if(!pane.scrollTop)doc.documentElement.scrollTop=saved.y;}
      if(saved?.map&&doc.querySelector("#narrative-map[inert]"))
        [...doc.querySelectorAll(".r-open-map")].find(b=>b.offsetWidth)?.click();
    });
  }
  function openRecord(s,id,mode){
    if(!selected(s)||!c.records.has(id))return false;
    if(s.info.record?.id===id){
      if(mode)s.navigation.open(mode,id);
      return true;
    }
    visit("record:"+id);
    return true;
  }
  function fragment(kind,id,centered,place){
    const q=new URLSearchParams();
    if(kind)q.set(kind==="stage-preview"?"stage":kind,id);
    if(kind==="stage-preview")q.set("preview","1");
    if(centered)q.set("answer-layout","center");
    if(place)q.set("place",place);
    return q;
  }
  function routes(s){
    // The timeline can still be waiting for its data when reader-ready fires.
    // Supply the saved view as its initial route instead of clicking an unready control.
    const saved=s.t.desk?.mode,record=s.info.record;
    const mode=saved==="progress"?"progress":saved==="native"?"related-view":"";
    let detail=record&&mode?fragment(mode,record.id):new URLSearchParams(),parents=[],menu=false;
    function open(kind,id,replace=false,fromMenu=false,centered=false,parent,place){
      if(parent)parents.push({...parent,fragment:detail.toString(),questionMenuAnswer:menu});
      else if(!replace||!kind)parents=[];
      detail=fragment(kind,id,centered,place);
      menu=fromMenu;
      s.surface?.restoreLocation();
    }
    const navigateRecord=(query,kind)=>{
      const id=query.get("record")||query.get("event")?.replace(/^record-/,"");
      return openRecord(s,id,kind);
    };
    s.root.navigateSearchResult=s.root.navigatePreviousItem=query=>navigateRecord(query);
    return {
      detail:()=>detail,detailParents:()=>parents,fromQuestionMenu:()=>menu,
      fromDecision:()=>!!s.info.record,onGeographySettled(){},navigateRecord,open,
      closeNestedDetail(){
        const parent=parents.pop();
        if(!parent)return false;
        detail=new URLSearchParams(parent.fragment);menu=parent.questionMenuAnswer;
        s.surface.restoreLocation(parent);return true;
      },
      href(query,kind,id,centered,place){
        const url=new URL("/",location.origin);
        const record=query.get("record");
        if(record)url.searchParams.set("record",record);
        if(kind)url.hash=fragment(kind,id,centered,place).toString();
        url.searchParams.set("layer",3);
        return url.href;
      }
    };
  }
  // A subject spanning several records has no implicit decision. Supply its own
  // evidence to the same centre and source panes, leaving the archive available.
  function subject(s){
    const {doc,info,t}=s;
    doc.body.classList.add("subject-mode");
    // The dashboard normally selects its first record on startup. In the
    // subject view only an explicit selection from the catalogue opens a record.
    const picker=doc.getElementById("narrative-story-picker");
    const clearDefault=()=>picker.querySelectorAll('.nStoryChoice[aria-pressed=true]').forEach(b=>b.setAttribute("aria-pressed","false"));
    const watch=new MutationObserver(clearDefault);
    watch.observe(picker,{childList:true,subtree:true,attributes:true,attributeFilter:["aria-pressed"]});
    // The original page also mirrors its decision title onto the outer page.
    const title=new MutationObserver(()=>{
      if(selected(s))document.title=info.title+" · הרשות שלי";
    });
    title.observe(doc.head,{childList:true,subtree:true,characterData:true});
    s.abort.signal.addEventListener("abort",()=>{watch.disconnect();title.disconnect();});
    clearDefault();
    const {main,side}=views.layout(info,3,t.moment);
    const center=doc.createElement("section");
    center.className="u-case";
    center.innerHTML=main;
    const linked=views.related(info);
    if(linked)center.insertAdjacentHTML("beforeend",linked);
    const reading=doc.createElement("section");
    reading.className="u-sources";
    reading.innerHTML=side||'<p>אין מסמך ישיר לפריט הזה. אפשר לעיין בהחלטות הקשורות.</p>';
    const workspace=doc.querySelector(".mainCivicWorkspace");
    workspace.prepend(center);
    const rail=doc.querySelector(".layoutReading");
    rail.append(reading);
    const tools=doc.createElement("div");
    tools.className="u-subject-tools";
    tools.innerHTML=button("evidence",ic("book")+"מקורות")+button("map",ic("areas")+"מפה");
    center.querySelector(".sheet-meta").append(tools);
    const root=reading.querySelector("#preview-body");
    if(root)views.drawPreview(t,info,root);
    doc.addEventListener("change",e=>{
      if(e.target.matches(".u-sources [data-pages]"))changePage(Number(e.target.value));
    });
  }
  // The Reader rebuilds the selected decision after switching modes. Move
  // the same comparison into it so source links and expanded checks survive.
  function decision(s){
    const {doc,info}=s;
    const {html}=views.examine(info);
    const area=doc.createElement("section");
    if(html)s.analysis=area;
    area.className="u-analysis";
    area.innerHTML=html;
    const timeline=doc.getElementById("narrative-timeline");
    // Keep the Reader's project-wide notes in the topic overview. The
    // selected card has its own evidence or an active investigation.
    const studies=area.querySelector(".u-studies");
    const context=views.decisionContext(info);
    const dialog=doc.getElementById("pt-dialog");
    function scope(panel,notes){
      if(panel.dataset.scoped)return;
      panel.dataset.scoped="true";
      let aside=panel.querySelector(".pt-decision-context");
      if(!notes){aside?.remove();return;}
      if(!aside){
        aside=doc.createElement("div");
        aside.className="pt-decision-context";
        panel.querySelector(".pt-decision-summary").after(aside);
      }
      aside.hidden=false;
      aside.innerHTML=notes;
      // Let the Reader recognize the existing icon when it decorates the card.
      aside.querySelectorAll("h3 > svg").forEach(icon=>icon.classList.add("r-icon"));
      const warning=panel.querySelector(".pt-decision-summary > small");
      if(warning&&aside.querySelector("[data-permit]"))warning.textContent=permitNotice;
    }
    const place=()=>{
      // In a nested question the jump menu also contains a project
      // summary. Keep only requests explicitly tied to the open question.
      const inherited=dialog?.querySelector(".rq-overview > .rq-overview");
      if(inherited){
        const row=c.items.get(dialog.dataset.questionKey?.replace("~",":"));
        const question=row&&c.describe(row).answer;
        const request=question&&c.issues.get(question.issue)?.council_questions?.find(r=>r.context_question===question.id)?.request;
        if(request){
          const line=doc.createElement("p");
          line.textContent="מה אפשר לבקש? "+request;
          inherited.replaceWith(line);
        }else inherited.remove();
      }
      const panel=timeline.querySelector(".pt-selected-decision");
      if(!panel)return;
      const current=panel.previousElementSibling?.dataset.episodeId;
      if(current&&current!==info.record.id){
        const row=c.items.get("record:"+current);
        scope(panel,row?views.decisionContext(c.describe(row)):"");
        return;
      }
      scope(panel,studies?"":context);
      if(!html)return;
      const summary=!studies&&(panel.querySelector(".pt-decision-context")||panel.querySelector(".pt-decision-summary"));
      const anchor=summary||panel.querySelector(".r-title");
      if(anchor&&anchor.nextElementSibling!==area)anchor.after(area);
    };
    const watch=new MutationObserver(place);
    for(const node of [timeline,dialog])if(node)watch.observe(node,{childList:true,subtree:true});
    s.abort.signal.addEventListener("abort",()=>watch.disconnect());
    place();
  }
  function changePage(page,control="[data-pages]"){
    const p=state?.t.preview;
    if(!p||!Number.isInteger(page)||page<1||page>p.meta?.pages)return;
    p.page=page;
    views.drawPreview(state.t,state.info,preview(),control);save();
  }
  function syncQuestions(){
    const button=$("#depth .all-questions");
    if(!button)return;
    button.disabled=!state?.ready||!state.questions;
    button.setAttribute("aria-expanded",state?.questions?.getAttribute("aria-expanded")||"false");
  }
  function toggleQuestions(){
    if(state?.ready)state.questions?.click();
  }
  function bindQuestions(s){
    const toggle=s.questions=s.doc.querySelector(".pt-question-header .r-questions");
    if(!toggle)return;
    // The bottom navigation links to the full Discovery list.
    const directory=s.doc.querySelector(".r-mobile-questions");
    if(directory){
      directory.querySelector("svg").replaceWith(s.root.readerIcon("list"));
      directory.querySelector("span").textContent="רשימת שאלות";
    }
    const watch=new MutationObserver(syncQuestions);
    watch.observe(toggle,{attributes:true,attributeFilter:["aria-expanded"]});
    s.abort.signal.addEventListener("abort",()=>watch.disconnect());
    // Events in the outer header don't reach the Reader's dismissal handlers.
    const outside=e=>{
      if(!e.target.closest(".all-questions,#investigation")&&toggle.getAttribute("aria-expanded")==="true")toggle.click();
    };
    for(const name of ["pointerdown","focusin"])document.addEventListener(name,outside,{signal:s.abort.signal});
    s.doc.addEventListener("keydown",e=>{
      if(e.key==="Escape"&&toggle.getAttribute("aria-expanded")==="true")
        $("#depth .all-questions")?.focus({preventScroll:true});
    },true);
  }
  function bind(s){
    const {doc,info,root}=s;
    bindQuestions(s);
    bindMapTools(s);
    const run=b=>{
      const a=b.dataset.do, p=s.t.preview;
      if(a==="study"){
        chooseStudy(doc,Number(b.dataset.index));
        const first=doc.querySelector(".u-study:not([hidden]) .u-cite");
        if(first&&preview())views.preview(s.t,info,first.dataset,preview());
        snapshot();save();return;
      }
      if(a==="evidence"){
        root.readerEvidence();
        doc.getElementById("layout-drawer-title").textContent="מקורות";
        doc.getElementById("layout-drawer-subject").textContent=info.title;
        return;
      }
      if(a==="source"&&preview()&&doc.documentElement.clientWidth>900&&views.documents(info,s.t.moment).some(l=>l.doc===b.dataset.doc)){
        doc.querySelector('#narrative-toggle-reading[aria-expanded="false"]')?.click();
        views.preview(s.t,info,b.dataset,preview());save();return;
      }
      if(b.closest("#preview-body")&&p){
        if(a==="prev"||a==="next")return changePage(p.page+(a==="prev"?-1:1),`[data-do=${a}]:enabled`);
        if(a==="first-page")return changePage(p.openedPage);
        if(a==="zoom"){zoomPage(preview(),p);save();return;}
        if(a==="retry-doc"){p.error=false;p.meta=null;}
        views.drawPreview(s.t,info,preview(),"[data-pages]");return;
      }
      action(b);
    };
    doc.addEventListener("click",e=>{
      if(!selected(s))return;
      if(e.target.closest('[aria-controls="protocol-map-info"]')){
        const body=doc.querySelector("#protocol-map-info .protocolMapInfoBody");
        const credit=doc.querySelector("#narrative-map .map-attribution");
        body.querySelector(".map-attribution")?.remove();
        if(credit?.querySelector("a:not([hidden])"))body.append(credit.cloneNode(true));
      }
      // A subject has no decision panel to host a docked answer.
      const link=!info.record&&e.target.closest(".pt-question-header [data-menu-kind]");
      if(link&&!e.ctrlKey&&!e.metaKey&&!e.shiftKey&&!e.altKey){
        const key=link.dataset.menuKind+":"+link.dataset.menuId;
        if(c.items.has(key)){
          e.stopImmediatePropagation();e.preventDefault();toggleQuestions();visit(key);return;
        }
      }
      const nav=e.target.closest('[data-section="search"],.municipalityBrand,.r-mobile-questions');
      if(nav){
        e.stopImmediatePropagation();e.preventDefault();
        action({dataset:{do:nav.matches(".r-mobile-questions")?"questions":"home"}});
        return;
      }
      const b=e.target.closest(".u-case [data-do],.u-analysis [data-do],.u-sources [data-do],.u-note [data-do],.u-read");
      if(b){e.stopImmediatePropagation();e.preventDefault();run(b);return;}
      // Archive results use native links. Open their checked document in
      // the same page viewer as the citations in the decision itself.
      const archive=e.target.closest("a.layoutDocumentLink,a[data-document-id],a[data-corpus-document-id]");
      if(archive&&!e.defaultPrevented&&!e.button&&!e.metaKey&&!e.ctrlKey&&!e.shiftKey&&!e.altKey){
        const title=archive.querySelector("strong")?.textContent||archive.title||archive.textContent.trim();
        const source=resultSource({href:archive.href,title});
        if(source?.doc){
          e.stopImmediatePropagation();e.preventDefault();openDoc(source,archive);return;
        }
      }
      const card=e.target.closest('.nStoryChoice[data-item-kind="record"]');
      // Reader also clicks cards internally to preview a question's decision.
      if(card&&e.isTrusted&&c.records.has(card.dataset.itemId)&&card.dataset.itemId!==info.record?.id){
        e.stopImmediatePropagation();e.preventDefault();openRecord(s,card.dataset.itemId);
      }
    },true);
    doc.addEventListener("click",e=>{
      const a=e.target.closest("a[href]");
      if(!a||e.defaultPrevented||e.metaKey||e.ctrlKey||e.shiftKey||a.origin!==location.origin)return;
      const url=new URL(a.href);
      if(!["/","/progress-timeline/","/municipalities/ask"].includes(url.pathname))return;
      e.preventDefault();
      const q=url.searchParams,hash=new URLSearchParams(url.hash.slice(1));
      for(const [kind,id] of [...hash,...q])if(c.items.has(kind+":"+id)){
        if(kind==="record")openRecord(s,id,hash.has("progress")?"progress":"");
        else visit(kind+":"+id);
        return;
      }
      if(q.get("section")?.startsWith("insights-"))return visit("insight:"+q.get("section").slice(9));
      action({dataset:{do:"directory"}});
    });
    if(info.record){
      decision(s);
      const source=views.firstSource(info);
      if(source?.doc){
        const div=doc.createElement("div");
        div.className="u-document";
        div.innerHTML=cite(source,"u-read","מסמך מלא");
        doc.querySelector(".layoutReading .layoutPanelToggle").after(div);
      }
    }else subject(s);
  }
  async function attach(s){
    if(s!==state||s.doc)return;
    const doc=s.frame.contentDocument,root=doc?.getElementById("rag-dashboard");
    if(!root?.readerIcon||!doc.querySelector(".layoutTimelineStrip"))return;
    s.doc=doc;s.root=root;
    if(pickPoint)root.pickResidentPoint=(point,level)=>{
      if(selected(s))pickPoint(s.t,point,level,doc.querySelector("#layout-govmap"));
    };
    try{
      watchSourceLinks(doc,s.abort.signal);
      if(location.pathname!=="/"){
        const sheet=doc.createElement("link");
        sheet.rel="stylesheet";sheet.href=new URL("./desk.css",location.href).href;
        doc.head.append(sheet);
      }
      const css=doc.createElement("link");
      css.rel="stylesheet";css.href="/progress-timeline/timeline.css?v=48";
      css.onload=()=>{s.styled=true;reveal(s);};css.onerror=()=>error(s);
      doc.head.insertBefore(css,doc.querySelector('link[href^="/reader.css"]'));
      const {mountTimeline}=await s.module;
      if(s!==state)return;
      s.navigation=routes(s);
      s.surface=mountTimeline(doc,c.data,s.navigation);
      s.surface.restoreLocation();
      bind(s);reveal(s);
    }catch(e){console.error(e);error(s);}
  }
  function show(t,info){
    $("#top .share").disabled=!state?.ready||state.t!==t;
    if(state?.t===t&&state.frame.isConnected)return syncQuestions();
    stop();
    const frame=document.createElement("iframe");
    const s=state={t,info,frame,module:import("/progress-timeline/timeline.js?v=119"),abort:new AbortController()};
    const query=new URLSearchParams({research:"1",progress_preview:"1",municipality:c.city,view:"records"});
    const id=info.record?.id;
    if(id){query.set("scope","record:"+id);query.set("event","record-"+id);query.set("record",id);}
    frame.title="עיון מעמיק · "+info.title;
    frame.id="investigation";frame.inert=true;
    frame.src="/municipalities/ask?"+query;
    const options={signal:s.abort.signal};
    frame.addEventListener("load",()=>attach(s),options);
    window.addEventListener("reader-controls-ready",()=>attach(s),options);
    window.addEventListener("reader-ready",()=>reveal(s),options);
    window.addEventListener("message",e=>{
      if(!selected(s)||e.source!==frame.contentWindow||e.origin!==location.origin||e.data?.type!=="municipal-route")return;
      if(e.data.href!==frame.contentWindow.location.href)return;
      attach(s);
      s.surface?.refresh();
      const record=new URL(e.data.href).searchParams.get("record");
      // A menu answer temporarily selects its supporting decision inside the Reader.
      // Let Close restore the original record without replacing the whole frame.
      if(s.ready&&id&&record&&id!==record&&!s.navigation.fromQuestionMenu()&&
          !s.doc.querySelector("#question-answer-dialog[open]"))openRecord(s,record);
    },options);
    s.timer=setTimeout(()=>error(s),20000);
    host.innerHTML=`<div class="wait" role="status">${ic("book")}טוענים את ההחלטות והמסמכים…</div>`;
    host.append(frame);
  }
  // The Reader can open an answer over a decision without changing the
  // parent tab. Header actions should address that answer while it is open.
  function inspected(t,sharing=false){
    if(!state?.ready||state.t!==t)return t;
    snapshot();
    const id=state.doc.querySelector("#pt-dialog[open][data-question-key]")?.dataset.questionKey;
    const stage=sharing&&id?.startsWith("stage~")&&c.data.events[id.slice(6)];
    const key=stage?.record?"record:"+stage.record:id?.replace("~",":");
    if(!c.items.has(key))return t;
    return {...t,key,desk:null,preview:null,moment:undefined,embedded:true};
  }
  return {show,stop,snapshot,inspected,toggleQuestions};
}
