/* Research-only adapter inside the existing renderer closure. Catalog rows
   are original documents for discovery, never new decisions or graph facts. */
  function clearForeignCitizenQuestion(url) {
    const id = url.searchParams.get('citizen_question');
    if (!id) return;
    const question = data.citizen_questions.find(question => question.id === id);
    if (question?.municipality_id !== state.city) url.searchParams.delete('citizen_question');
  }
  const reviewedDecisionPicker = renderDecisionPicker;
  renderDecisionPicker = function(items) {
    reviewedDecisionPicker(items);
    const city = municipalities.get(state.city);
    if (!city || cityRows().length) return;
    decisionHint.textContent = 'טרם נוספו החלטות שנבדקו לרשות זו';
    const picker = $('narrative-story-picker');
    picker.replaceChildren();
    if (city.source_count) {
      picker.append(button('עיון במסמכי הרשות', () => {
        const overview = sourceBrowser.closest('details.layoutCollectionOverview');
        if (overview) overview.open = true;
        sourceInput.focus();
      }));
    }
  };
  const reviewedDocuments = renderSourceDocuments;
  let corpusKey='', corpusPage=1, corpusRequest=0;
  renderSourceDocuments = function() {
    reviewedDocuments();
    const city=municipalities.get(state.city);
    const label=sourceBrowser.querySelector('label[for="municipal-document-search"]');
    label.textContent='חיפוש בכל מסמכי הרשות במאגר';
    sourceFrom.closest('details').querySelector('summary').textContent=documentFilters.outcome?'סינון לפי מועד המקור שנבדק':'סינון לפי תאריך הקטלוג';
    const outcome=sourceBrowser.querySelector('.layoutDocumentOutcomes > summary');
    if(outcome)outcome.textContent='סינון לפי תוצאות החלטות שנבדקו';
    const key=JSON.stringify([state.city,documentFilters.q,documentFilters.from,documentFilters.to,documentFilters.outcome]);
    if(key!==corpusKey){corpusKey=key;corpusPage=1;}
    const request=++corpusRequest;
    // A decision-outcome filter is meaningful only for the reviewed records.
    if(documentFilters.outcome){
      sourceResults.prepend(el('p','מוצגים מקורות של החלטות שנבדקו לפי התוצאה שנבחרה. לבדיקת כל מסמכי המאגר יש לבחור הכול.','nMuted'));
      sourceResults.dataset.corpusState='reviewed';
      return;
    }
    sourceResults.replaceChildren(el('p','טוען את מסמכי הרשות מהמאגר המעודכן…','nMuted'));
    sourceResults.dataset.corpusState='loading';
    const sourceParams={research:'1',live:'1',municipality:city.corpus_municipality||state.city};
    const sourceQuery=new URLSearchParams(sourceParams);
    const query=new URLSearchParams({...sourceParams,q:documentFilters.q,
      date_from:documentFilters.from,date_to:documentFilters.to,page:String(corpusPage)});
    fetch('/context-api/corpus?'+query).then(r=>{if(!r.ok)throw Error('source collection');return r.json();}).then(result=>{
      if(request!==corpusRequest||key!==corpusKey)return;
      sourceResults.replaceChildren();
      if(result.pages>1)sourceResults.append(el('p',`עמוד ${result.page} מתוך ${result.pages}`,'nMuted'));
      if(documentFilters.from||documentFilters.to)sourceResults.append(el('p','הסינון משתמש בתאריך השמור בקטלוג, שטרם אומת. מסמכים ללא תאריך קטלוג מלא אינם נכללים.','nMuted'));
      if(!result.total)sourceResults.append(el('p','לא נמצאו מסמכים בסינון זה. אפשר לנקות את החיפוש או את טווח התאריכים.','nMuted'));
      for(const row of result.results){
        const link=el('a',null,'layoutDocumentLink');link.href='/context-api/corpus-source/'+encodeURIComponent(row.id)+'?'+sourceQuery+'#page='+(row.match_page||1);
        link.target='_blank';link.rel='noopener';link.dataset.documentId=row.id;
        if(row.format==='PDF')link.type='application/pdf';
        // The catalog returns excerpts only for matches in the document body.
        const description=row.snippet || (Number(row.text_pages)>0
          ? 'ניתן לחפש בטקסט של המסמך.' : 'טקסט לחיפוש אינו זמין. ניתן לפתוח את המקור.');
        link.append(el('strong',row.title),el('span',description),
          el('small',`${row.format} · ${row.text_pages} עמודים עם טקסט מתוך ${row.pages} · פתיחת המקור ↗`));sourceResults.append(link);
      }
      if(result.page>1)sourceResults.append(button('העמוד הקודם',()=>{corpusPage--;renderSourceDocuments();}));
      if(result.page<result.pages)sourceResults.append(button('מסמכים נוספים',()=>{corpusPage++;renderSourceDocuments();}));
      sourceResults.dataset.corpusState='ready';sourceResults.dataset.corpusCity=state.city;
    }).catch(()=>{
      if(request!==corpusRequest)return;
      sourceResults.replaceChildren(el('p','מסמכי המאגר לא נטענו. ניתן לנסות שוב.','nNotice'),button('ניסיון נוסף',()=>renderSourceDocuments()));
      sourceResults.dataset.corpusState='error';
    });
  };
  const publisherLabels={
    municipal:'הרשות המקומית',
    affiliate:'תאגידים וגופים של הרשות',
    public:'גופים ציבוריים אחרים',
    external:'מקורות חיצוניים לא ממשלתיים',
    unclassified:'מקור לא מסווג'
  };
  const publisherCounts=el('div',null,'layoutPublisherCounts');
  publisherCounts.setAttribute('aria-live','polite');
  let publisherRequest=0;
  function renderPublisherCounts(overview,city) {
    const request=++publisherRequest;
    const summary=overview.querySelector(':scope > summary');
    summary.textContent='מידע על הרשות';
    summary.after(publisherCounts);
    publisherCounts.replaceChildren(el('p','טוען את ספירת המסמכים…','nMuted'));
    const query=new URLSearchParams({research:'1',municipality:city.corpus_municipality||city.id});
    fetch('/context-api/municipality-document-counts?'+query).then(response=>{
      if(!response.ok)throw Error('Municipal document counts');
      return response.json();
    }).then(({total,by_publisher})=>{
      if(request!==publisherRequest)return;
      const format=value=>value.toLocaleString('he-IL');
      summary.textContent=`מידע על הרשות · ${format(total)} מסמכים`;
      const list=el('dl');
      for(const [key,label] of Object.entries(publisherLabels)){
        if(!by_publisher[key])continue;
        const row=el('div');
        row.append(el('dt',label),el('dd',format(by_publisher[key])));
        list.append(row);
      }
      publisherCounts.replaceChildren();
      if(list.childElementCount)publisherCounts.append(list);
    }).catch(()=>{
      if(request!==publisherRequest)return;
      publisherCounts.replaceChildren(el('p','ספירת המסמכים העדכנית לא נטענה.','nMuted'));
    });
  }
  const reviewedContext=renderContext;
  renderContext=function(rows,sets){
    reviewedContext(rows,sets);
    for(const node of $('narrative-context').querySelectorAll(':scope > .nCounts, :scope > .nCounts + p'))node.remove();
    const city=municipalities.get(state.city),all=cityRows(),docs=new Set(all.map(e=>e.document_id));
    $('narrative-collection-note').textContent=`${all.length} רישומים שנבדקו מתוך ${docs.size} מסמכים משמשים כיום לסיפורים ולהחלטות.`;
    if(!all.length&&city.source_count){
      $('narrative-intro').replaceChildren(el('h1',city.name+' — מסמכי מקור למחקר'),
        el('p',`${city.source_count.toLocaleString('he-IL')} מסמכי מקור זמינים ברשימת המסמכים ובחיפוש. טרם נוספו לרשות זו החלטות וסיפורים שעברו בדיקת מקורות.`, 'nNotice'));
      $('narrative-context').querySelector('p.nMuted').textContent='אוסף מקורות לחיפוש; החלטות שנבדקו יוצגו בנפרד.';
    }
    const overview=document.querySelector('.layoutCollectionOverview');
    // Load the live total independently of filters in the document browser.
    if(overview && overview.dataset.corpusCity!==state.city){
      overview.open=false;
      overview.dataset.corpusCity=state.city;
      renderPublisherCounts(overview,city);
    }
  };
  const reviewedArchiveResults=appendArchiveResults;
  appendArchiveResults=function(result){
    reviewedArchiveResults(result);
    const target=$('narrative-search-results');target.querySelector('[data-corpus-results]')?.remove();
    if(!result.corpusRows?.length)return;
    const section=el('details',null,'nMore');section.dataset.corpusResults='true';section.open=true;
    section.append(el('summary',`${result.corpusTotal} מסמכים במאגר המקורות`),el('p','התאמות לחיפוש בלבד; לא ממצאים שנבדקו.','nMuted'));
    const list=el('div',null,'nSearchLinks');
    for(const row of result.corpusRows){
      const link=el('a',null,'nSearchResult');link.dataset.corpusDocumentId=row.id;
      link.href='/context-api/corpus-source/'+encodeURIComponent(row.id)+'?research=1#page='+(row.match_page||1);link.target='_blank';link.rel='noopener';
      link.append(el('strong',row.title),el('small',row.municipality+' · מקור מהמאגר, טרם נבדק'));list.append(link);
    }
    section.append(list);target.append(section);
  };
