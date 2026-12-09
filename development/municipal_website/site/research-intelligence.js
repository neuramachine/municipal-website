/* Research-mode content only. Existing decisions, map geometry and controls
   are left to their original renderers. Source matches never become facts. */
(()=>{
  if(new URL(location).searchParams.get('research')!=='1')return;
  const root=document.getElementById('rag-dashboard');if(!root)return;
  // The decision renderer lists only cities with admitted decision records.
  // Preserve a requested source-only city for this research panel as well.
  let requestedCity=new URL(location).searchParams.get('municipality')||'';
  const create=(tag,text)=>{const e=document.createElement(tag);if(text!==undefined)e.textContent=text;return e;};
  const link=(text,url)=>{const a=create('a',text);a.href=url;a.target='_blank';a.rel='noopener';return a;};
  // The existing archive class is intentionally hidden by the site's layout.
  // Keep research disclosures scoped to this add-on so they remain accessible.
  const disclosure=()=>{const e=create('details');e.className='intelligenceDisclosure';e.style.cssText='border-top:1px solid #dde5ef;margin-top:12px;padding-top:10px;overflow-wrap:anywhere';return e;};
  const panel=create('details');panel.id='research-intelligence';panel.className='layoutResearchIntelligence';panel.setAttribute('aria-label','מחקר הקשרי מעודכן');
  // Keep the disclosure beside the mode control without moving its data or
  // changing its existing source-search handlers.
  const group=create('div');group.className='layoutResearchControls';
  const toggle=document.getElementById('contextual-research-toggle');
  toggle.before(group);group.append(toggle,panel);root.classList.add('hasResearchSources');
  const content=create('div');content.className='layoutResearchContent';
  document.addEventListener('click',event=>{if(!group.contains(event.target))panel.open=false;});
  document.addEventListener('keydown',event=>{if(event.key==='Escape'&&panel.open){panel.open=false;panel.querySelector('summary').focus();}});
  let previous='',timer;
  async function refresh(){
    if(root.dataset.loaded!=='true')return;
    const data=JSON.parse(document.getElementById('decision-collection').textContent);
    const city=document.getElementById('narrative-municipality').value||requestedCity;
    const selected=new URL(location).searchParams.get('citizen_question')||'';
    const key=city+'|'+selected;if(key===previous)return;previous=key;
    const research=data.research_intelligence;if(!research)return;
    panel.replaceChildren(create('summary','מחקר הקשרי — מקורות וקשרים'),content);content.replaceChildren();
    const corpus=research.corpus;
    const municipality=data.municipalities.find(m=>m.id===city);
    if(municipality)content.append(create('p','רשות למחקר: '+(data.hebrew_presentation.municipalities[city]||municipality.name)));
    content.append(create('p',`${corpus.documents.toLocaleString('he-IL')} מקורות זמינים · ${corpus.authorities} רשויות · ${research.reviewed_connections} קשרים שעברו בדיקת מקורות נפרדת של Codex.`));
    content.append(create('p','המחקר שלהלן הוא הקשר עירוני רחב, ולא קביעה שכל ממצא נוגע להחלטה הנבחרת. טקסט חדש שנוסף למאגר אינו ממצא מאומת.'));
    content.append(link('פתיחת גרף הקשרים','http://127.0.0.1:8785/'),document.createTextNode(' · '),link('עיון בכל מסמכי המאגר','http://127.0.0.1:8770/'));
    const cards=research.cards.filter(c=>!city||c.municipality_id===city);
    for(const card of cards){
      const details=disclosure();details.dataset.intelligenceId=card.id;
      details.append(create('summary',(city?'':card.municipality+' · ')+card.title_he));details.append(create('p',card.body_he));
      const limit=create('p',card.limit_he);limit.className='nMuted';details.append(limit);
      const qs=create('ul');for(const q of card.questions_he)qs.append(create('li',q));details.append(qs);
      details.append(link('הקשר בגרף, המקור והבדיקה',card.graph_href));
      for(const source of card.sources||[])details.append(create('br'),link(source.label,source.href));
      if(selected.startsWith('intelligence:'+card.id+':'))details.open=true;
      content.append(details);
    }
    if(!cards.length)content.append(create('p','אין תוספות מחקר חדשות לרשות זו בחבילה הנוכחית. המחקר השמור ממשיך להופיע בתצוגה הקיימת. אפשר לחפש במקורות החדשים; התאמה בחיפוש אינה קשר מאומת.'));
    const sources=disclosure();sources.append(create('summary','חיפוש באוסף המעודכן לרשות'));
    const form=create('form'),input=create('input');input.type='search';input.placeholder='נושא, כתובת או מספר תכנית';input.setAttribute('aria-label','חיפוש באוסף המעודכן');
    form.style.cssText='display:grid;gap:8px;margin-top:10px';input.style.cssText='min-width:0;width:100%;box-sizing:border-box';
    const sourceCity=create('select');sourceCity.setAttribute('aria-label','רשות במאגר המקורות');sourceCity.style.cssText='min-width:0;width:100%';
    const anyCity=create('option','כל הרשויות במאגר');anyCity.value='';sourceCity.append(anyCity);
    for(const [name,count]of corpus.municipalities){const option=create('option',name+' ('+count.toLocaleString('he-IL')+')');option.value=name;sourceCity.append(option);}
    if(city){const name=municipality?.name==='תל אביב'?'Tel Aviv-Yafo':(municipality?.name||city);if(![...sourceCity.options].some(o=>o.value===name)){const option=create('option',name+' (0)');option.value=name;sourceCity.append(option);}sourceCity.value=name;}
    const group=create('select');group.setAttribute('aria-label','קבוצת מקורות');const all=create('option','כל קבוצות המקורות');all.value='';group.append(all);
    group.style.cssText='min-width:0;width:100%';
    for(const g of corpus.groups){const option=create('option',g.label);option.value=g.key;group.append(option);}
    const submit=create('button','חיפוש');submit.type='submit';form.append(input,sourceCity,group,submit);sources.append(form);
    const results=create('div');results.id='research-corpus-results';results.setAttribute('aria-live','polite');sources.append(results);content.append(sources);
    let page=1,request=0;
    async function search(next=1){
      page=next;const thisRequest=++request;submit.disabled=true;results.textContent='טוען מקורות…';
      try{
        const q=new URLSearchParams({research:'1',municipality:sourceCity.value,q:input.value,group:group.value,page:String(page)});
        const response=await fetch('/context-api/corpus?'+q);if(!response.ok)throw Error('המקורות אינם זמינים כעת.');const value=await response.json();if(thisRequest!==request)return;
        results.replaceChildren(create('p',`${value.total} מסמכים · עמוד ${value.page} מתוך ${value.pages||1}. תיאורי הקטלוג והטקסט טרם נבדקו סמנטית.`));
        for(const row of value.results){const article=create('article');article.append(link(row.title,'/context-api/corpus-source/'+encodeURIComponent(row.id)+'?research=1#page='+(row.match_page||1)));
          article.append(create('p',row.municipality+' · '+row.format+' · '+row.text_state),create('p',row.snippet||'אין טקסט זמין לחיפוש; ניתן לפתוח את המקור.'));
          article.append(link('צפייה במועמדים לקשרים בגרף','http://127.0.0.1:8785/?entity='+encodeURIComponent(row.id)+'&candidates=1'));results.append(article);}
        if(page>1){const b=create('button','הקודם');b.onclick=()=>search(page-1);results.append(b);}
        if(page<value.pages){const b=create('button','הבא');b.onclick=()=>search(page+1);results.append(b);}
      }catch(error){if(thisRequest===request)results.textContent=error.message;}finally{if(thisRequest===request)submit.disabled=false;}
    }
    form.onsubmit=e=>{e.preventDefault();search();};
    // A selected research question may prepare its nested card, but only the
    // reader opens this supplemental section. Saved links must start closed.
  }
  function schedule(){clearTimeout(timer);timer=setTimeout(refresh,80);}
  new MutationObserver(schedule).observe(root,{attributes:true,attributeFilter:['data-loaded']});
  new MutationObserver(schedule).observe(document.getElementById('narrative-account'),{subtree:true,childList:true});
  document.getElementById('narrative-municipality').addEventListener('change',()=>{requestedCity='';schedule();});window.addEventListener('popstate',schedule);schedule();
})();
