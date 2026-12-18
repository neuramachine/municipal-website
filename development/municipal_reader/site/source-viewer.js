(() => {
  if (!document.getElementById('rag-dashboard')) return;
  // Only the local Reader can preview live catalog records. Public previews
  // use the approved snapshot, even when the shared dashboard links include live=1.
  const liveCatalog = document.currentScript?.hasAttribute('data-live-catalog');
  const dialog = document.createElement('dialog');
  dialog.id='archive-viewer';
  dialog.setAttribute('aria-labelledby','archive-title');
  dialog.innerHTML=`
    <header><div><small></small><h2 id="archive-title"></h2></div><button class="av-close" autofocus>סגירה</button></header>
    <div class="av-tools">
      <div class="av-pages" hidden>
        <button class="av-prev" aria-label="עמוד קודם">›</button>
        <select aria-label="בחירת עמוד"></select><span aria-live="polite"></span>
        <button class="av-next" aria-label="עמוד הבא">‹</button>
      </div>
      <div class="av-zoom" dir="ltr">
        <button class="av-out" aria-label="הקטנה">−</button>
        <button class="av-fit" aria-label="התאמה לרוחב">100%</button>
        <button class="av-in" aria-label="הגדלה">+</button>
      </div>
    </div>
    <div class="av-scroll" tabindex="0" aria-label="תצוגת המסמך"><p role="status"></p><img hidden></div>
    <footer><a class="av-original" target="_blank" rel="noopener noreferrer" hidden>לאתר המקור ↗</a>
      <a class="av-file" target="_blank" rel="noopener" hidden>פתיחת המסמך המקורי ↗</a>
    </footer>`;
  document.body.append(dialog);
  const get = sel=>dialog.querySelector(sel);
  const view=get('.av-scroll'), status=get('[role=status]'), pages=get('.av-pages');
  const file=get('.av-file'), original=get('.av-original'), close=get('.av-close');
  const labels={text:'מסמך טקסט',pdf:'מסמך PDF',image:'תמונה',capture:'צילום מאתר המקור',archive:'תצוגת עמוד שמור · ייתכן שחסרות תמונות',other:'מסמך'};
  let active, image=get('img'), zoom=100;
  function controls(){
    const {page,count}=active;
    pages.hidden=count<=1;
    get('.av-prev').disabled=page<=1;
    get('.av-next').disabled=page>=count;
    get('select').value=String(page);
    get('.av-pages span').textContent='מתוך '+count;
    get('.av-fit').textContent=zoom+'%';
    get('.av-out').disabled=image.hidden || zoom<=50;
    get('.av-in').disabled=image.hidden || zoom>=300;
    get('.av-fit').disabled=image.hidden;
  }
  function resize(value){
    if (image.hidden) return;
    const ratio=value/zoom, y=view.scrollTop, x=view.scrollLeft;
    zoom=value;
    image.style.width=zoom+'%';
    view.scrollTop=y*ratio;
    view.scrollLeft=x*ratio;
    controls();
  }
  function message(text){
    status.hidden=false;
    status.textContent=text;
    image.hidden=true;
    controls();
  }
  function display(page){
    const owner=active;
    if(page<1 || page>owner.count)return;
    owner.page=page;
    if(owner.kind==='pdf')file.hash='page='+page;
    message('טוען את המקור…');
    // Rapid page changes must never show a previous page under a new number.
    const next=new Image();
    next.alt=owner.title+' · עמוד '+page;
    next.onload=()=>{
      if(active!==owner || owner.pending!==next)return;
      status.hidden=true;
      next.style.width=zoom+'%';
      image.replaceWith(next);
      image=next;
      view.scrollTop=view.scrollLeft=0;
      controls();
    };
    next.onerror=()=>{
      if(active!==owner || owner.pending!==next)return;
      if(['capture','archive'].includes(owner.kind)){
        const raw=new URL(owner.link.href);
        raw.searchParams.set('raw','1');
        file.href=raw;
        file.download='';
        file.textContent='הורדת העותק המקורי';
        file.hidden=false;
      }
      message('לא ניתן להציג תמונה של המקור הזה. אפשר לפתוח את המסמך המקורי.');
    };
    owner.pending=next;
    const url=new URL(owner.url);
    url.searchParams.set('page',page);
    next.src=url;
  }
  async function openSource(link){
    const url=new URL(link.href);
    const page=Number(new URLSearchParams(url.hash.slice(1)).get('page'))||1;
    if(!liveCatalog)url.searchParams.delete('live');
    url.pathname=url.pathname.replace('/corpus-source/','/reader-source/');
    url.hash='';
    const title=link.querySelector('strong')?.textContent||link.title||'מקור';
    // showModal dismisses the mobile auto-popover. Keep its list position.
    const drawer=link.closest('#layout-compact-drawer:popover-open');
    const top=drawer?.querySelector('.layoutDrawerBody').scrollTop;
    const owner=active={link,url,title,drawer,top,page:1,count:1,controller:new AbortController()};
    zoom=100;
    get('small').textContent='ארכיון מסמכים';
    get('h2').textContent=title;
    original.hidden=true;
    original.removeAttribute('href');
    // The file link is independent of preview metadata and page rendering.
    file.removeAttribute('download');
    file.hidden=link.type!=='application/pdf';
    file.textContent='פתיחת המסמך המקורי ↗';
    file.href=link.href;
    message('טוען את המקור…');
    dialog.showModal();
    try{
      const response=await fetch(url,{signal:owner.controller.signal});
      if(!response.ok)throw Error();
      const info=await response.json();
      if(active!==owner)return;
      owner.count=info.pages;
      owner.kind=info.kind;
      get('select').replaceChildren(...Array.from({length:info.pages},(_,i)=>new Option(i+1,i+1)));
      get('small').textContent=labels[info.kind];
      if(info.original){
        original.href=info.original;
        original.hidden=false;
      }
      file.hidden=['capture','archive'].includes(info.kind);
      if(info.kind==='text'){
        file.textContent='קריאת הטקסט המלא ↗';
        message('הטקסט ייפתח בלשונית נפרדת לקריאה.');
      }else if(info.kind==='other')message('לתצוגה יש לפתוח את המסמך המקורי.');
      else display(Math.min(owner.count,Math.max(1,page)));
    }catch{
      if(active===owner){
        file.hidden=false;
        message('לא ניתן לטעון את התצוגה המקדימה. אפשר לפתוח את המסמך המקורי.');
      }
    }
  }
  close.onclick=()=>dialog.close();
  dialog.addEventListener('close',()=>{
    if(dialog.open || !active)return;
    const {link,controller,drawer,top}=active;
    active=null;
    controller.abort();
    image.removeAttribute('src');
    if(drawer?.contains(link)){
      if(!drawer.matches(':popover-open'))document.querySelector('[data-section=discovery]')?.click();
      drawer.querySelector('.layoutDrawerBody').scrollTop=top;
    }
    if(link.isConnected)link.focus({preventScroll:true});
  });
  dialog.addEventListener('click',e=>{
    if(e.target!==dialog)return;
    const b=dialog.getBoundingClientRect();
    if(e.clientX<b.left||e.clientX>b.right||e.clientY<b.top||e.clientY>b.bottom)dialog.close();
  });
  get('.av-prev').onclick=()=>display(active.page-1);
  get('.av-next').onclick=()=>display(active.page+1);
  get('select').onchange=e=>display(Number(e.target.value));
  get('.av-in').onclick=()=>resize(zoom+25);
  get('.av-out').onclick=()=>resize(zoom-25);
  get('.av-fit').onclick=()=>resize(100);
  document.addEventListener('click',e=>{
    const link=e.target.closest('a[data-document-id],a[data-corpus-document-id],#municipal-search-dropdown a[type="application/pdf"]');
    if(!link || link.origin!==location.origin || !link.pathname.startsWith('/context-api/corpus-source/') ||
       e.defaultPrevented || e.button || e.metaKey || e.ctrlKey || e.shiftKey || e.altKey)return;
    // A direct PDF tab can silently turn into a download on phones.
    if(link.closest('#municipal-search-dropdown') && navigator.pdfViewerEnabled !== false &&
       !matchMedia('(max-width: 900px), (pointer: coarse)').matches)return;
    e.preventDefault();
    openSource(link);
  });
})();
