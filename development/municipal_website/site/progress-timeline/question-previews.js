// The answer renderer names the cited document and its physical pages.
// Preview selection never infers evidence from the question wording.
export function markCitedPages(node, reference) {
  if (reference.pages?.length && (reference.sha || reference.localHref)) {
    node.dataset.questionPreview = JSON.stringify(reference);
  }
}

function numberedPages(values) {
  return [...new Set((values || []).map(Number).filter(page => Number.isSafeInteger(page) && page > 0))];
}

function previewSource(win, reference, verifiedCopy) {
  const cited = numberedPages(reference.pages);
  if (!cited.length) return null;
  // Page one is often a cover. Keep it for documents that cite it alone.
  const eligible = cited.length > 1 ? cited.filter(page => page !== 1) : cited;
  const matching = numberedPages(reference.eventPages).filter(page => eligible.includes(page));
  const ranked = matching.length ? matching : eligible;
  const page = reference.record ? ranked[Math.floor(ranked.length / 2)] : ranked[0];
  const pages = [page, ...eligible.filter(number => number !== page)];
  if (reference.localHref) {
    const url = new URL(reference.localHref,win.location.origin);
    if (url.origin !== win.location.origin || !/^\/(?:research-answer-source|question-answer-source)\//.test(url.pathname)) return null;
    url.hash = '';
    url.searchParams.delete('page');
    return {
      ...reference,pages,key:reference.sha || url.pathname,
      imageHref: number => {
        const image = new URL(url);
        image.searchParams.set('page',number);
        return image.href;
      },
      pageHref: number => url.href+'#page='+number,
    };
  }
  if (!/^[0-9a-f]{64}$/.test(reference.sha)) return null;
  return {
    ...reference,pages,key:reference.sha,
    imageHref: number => '/question-source-page?'+new URLSearchParams({sha:reference.sha,page:number}),
    pageHref: number => verifiedCopy(reference.sha,number),
  };
}

export function questionPagePreviews(groups, {doc,root,el,verifiedCopy,formats}) {
  if (!root.showSourceSnapshot) return null;
  const sourcesByGroup = groups.map(group => [...group.querySelectorAll('[data-question-preview]')]
    .map(node => previewSource(doc.defaultView,JSON.parse(node.dataset.questionPreview),verifiedCopy))
    .filter(Boolean));
  const selected = new Map();
  // Give different sections of the answer a preview before adding a second
  // document from the same section. Repeated citations share one preview.
  for (const sources of sourcesByGroup) {
    const next = sources.find(source => !selected.has(source.key));
    if (next) selected.set(next.key,next);
    if (selected.size === 3) break;
  }
  for (const source of sourcesByGroup.flat()) {
    if (selected.size === 3) break;
    if (!selected.has(source.key)) selected.set(source.key,source);
  }
  if (!selected.size) return null;
  const section = el('section','','pt-question-previews');
  section.append(el('h3','עמודים נבחרים מהמקורות'));
  for (const source of selected.values()) {
    let page = source.pages[0];
    let label = source.title+' · עמ׳ '+page;
    const figure = el('figure','','pt-question-preview');
    const caption=el('figcaption',label);
    figure.append(caption);
    const href=source.pageHref(page);
    if(!href)continue;
    const copy=new URL(href,doc.location.href);
    const resident=copy.origin===doc.location.origin && /^\/context-api\/corpus-source\/doc-[a-f0-9]{20}$/.test(copy.pathname);
    const alternative=(text,failed=false)=>{
      const a=el('a',text+' · '+source.title);
      a.href=source.pageHref(page);
      a.target='_blank';
      a.rel='noopener noreferrer';
      figure.replaceChildren(el('figcaption',failed?'התצוגה לא נטענה':source.title),a);
    };
    const raster = () => {
      const imageHref = source.imageHref(page);
      const image = el('img');
      image.alt = '';
      image.className = 'nEvidenceCrop';
      image.addEventListener('error',()=>alternative('פתיחת המקור',true),{once:true});
      const button = el('button','','layoutSnapshotZoom');
      button.type = 'button';
      button.setAttribute('aria-label','הגדלת מקור · '+label);
      button.setAttribute('aria-haspopup','dialog');
      button.setAttribute('aria-controls','source-snapshot-dialog');
      button.addEventListener('click',()=>root.showSourceSnapshot(button,{label,imageHref,sourceHref:source.pageHref(page)}));
      button.append(image);
      image.src = imageHref;
      return button;
    };
    function present(kind){
      if(kind==='text')return alternative('קריאת הטקסט');
      if(['capture','archive','image'].includes(kind)){
        if(!resident)return alternative('פתיחת המקור');
        const preview=copy.pathname.replace('/corpus-source/','/reader-source/');
        source.imageHref=()=>preview+'?page=1';
      }else if(kind!=='pdf')return alternative('פתיחת הקובץ המקורי');
      const reviewed=kind==='pdf' && source.record &&
        root.questionEvidenceSnapshot?.(source.record,source.sha,source.pages,source);
      if(reviewed){
        page=reviewed.page;
        caption.textContent=label=source.title+' · עמ׳ '+page;
        const image=reviewed.button.querySelector('img, svg image');
        image?.addEventListener('error',()=>reviewed.button.replaceWith(raster()),{once:true});
        figure.prepend(reviewed.button);
      }else figure.prepend(raster());
    }
    section.append(figure);
    if(!resident){
      // Local evidence routes have their own registry of reviewed page images.
      if(source.localHref)present('pdf');
      else doc.defaultView.fetch('/question-source-format?sha='+source.sha)
        .then(r=>r.json()).then(info=>{if(figure.isConnected)present(info.kind);})
        .catch(()=>alternative('פתיחת המקור',true));
    }else if(formats){
      const mime=formats[copy.pathname.split('/').pop()];
      present(({'application/pdf':'pdf','image/png':'image','image/jpeg':'image',
        'text/plain':'text','text/html':'archive'})[mime]);
    }else{
      // Older development snapshots have no type table. Ask for metadata,
      // never probe a file with an unsupported raster request.
      doc.defaultView.fetch(copy.pathname.replace('/corpus-source/','/reader-source/'))
        .then(r=>{if(!r.ok)throw Error();return r.json();})
        .then(info=>{if(figure.isConnected)present(info.kind);})
        .catch(()=>alternative('פתיחת המקור',true));
    }
  }
  return section.childElementCount>1?section:null;
}
