// Two perspectives for the same reader. Bookmarks retain their original keys.
export const audienceLabels={resident:'שאלות לתושב',decision:'שאלות על החלטות'};
export function questionHeader(doc,nav,resident,cityPicker) {
  const group=doc.createElement('div');
  group.className='pt-question-header';
  resident.before(group);
  resident.id='pt-resident-questions';
  const nativeList=resident.querySelector('.layoutQuestionList');
  const council=doc.createElement('details');
  council.id='pt-council-questions';
  council.className='layoutStoryQuestions';
  const heading=doc.createElement('summary');
  const panel=doc.createElement('div');
  panel.className='layoutQuestionMenu';
  council.append(heading,panel);
  group.append(resident,council);
  const lists={};
  for(const [audience,menu] of [['resident',resident],['decision',council]]){
    menu.querySelector('summary').textContent=audienceLabels[audience];
    const box=menu.querySelector('.layoutQuestionMenu');
    const list=doc.createElement('ul');
    list.className='layoutQuestionList';
    list.id=audience==='resident'?'pt-city-questions':'pt-decision-questions';
    list.setAttribute('aria-label',audienceLabels[audience]);
    box.prepend(list);
    lists[audience]=list;
  }
  // Keep the native buttons with their original handlers for existing answers.
  // The visible menus use their ranks, including when a native answer belongs
  // under decisions. The search results dispatch to the same buttons.
  nativeList.hidden=true;
  council.hidden=true;
  const menus=new Map([['resident-questions',resident],['council-questions',council]]);
  for(const [kind,menu] of menus){
    menu.querySelector('summary').addEventListener('click',event=>{
      event.preventDefault();
      if(nav.detail().get(kind)===cityPicker.value)nav.open('','',true);
      else nav.open(kind,cityPicker.value);
    });
  }
  function currentMenu() {
    const [kind,city]=[...nav.detail()][0]||[];
    return city===cityPicker.value && menus.get(kind);
  }
  doc.addEventListener('pointerdown',event=>{
    if(currentMenu() && !group.contains(event.target))nav.open('','',true);
  });
  doc.addEventListener('keydown',event=>{
    const menu=currentMenu();
    if(event.key==='Escape' && menu){
      nav.open('','',true);
      menu.querySelector('summary').focus();
    }
  });
  return {
    fill(rows,makeLink) {
      for(const [audience,list] of Object.entries(lists)){
        const questions=rows.filter(q=>q.audience===audience);
        const byImpact=questions.some(q=>q.priority_order==='impact');
        if(audience==='decision'){
          list.classList.toggle('pt-impact-order',byImpact);
          if(!byImpact) questions.sort((a,b)=>(b.relevance_year ?? -1)-(a.relevance_year ?? -1));
        }
        let lastYear;
        const items=questions.map(q=>{
          const row=doc.createElement('li');
          if(audience==='decision'){
            const year=q.relevance_year ?? null;
            row.dataset.relevanceYear=year ?? '';
            if(byImpact && year!==null){
              const date=doc.createElement('small');
              date.className='pt-item-year';
              date.textContent=String(year);
              if(q.year_basis) date.title=[q.year_basis.role,q.year_basis.date].join(' · ');
              row.append(date);
            } else if(!byImpact && year!==lastYear){
              const heading=doc.createElement('span');
              heading.className='pt-question-year';
              heading.setAttribute('role','heading');heading.setAttribute('aria-level','3');
              heading.textContent=year===null?'ללא שנה מתועדת':String(year);
              row.append(heading);lastYear=year;
            }
          }
          const link=makeLink(q);
          if(q.year_basis) link.title=[q.year_basis.role,q.year_basis.date].join(' · ');
          if(audience==='decision' && byImpact)row.prepend(link);
          else row.append(link);
          return row;
        });
        list.replaceChildren(...items);
        list.closest('details').hidden=!items.length;
      }
    },
    restore(kind,id,city) {
      for(const [key,menu] of menus){
        const open=kind===key && city===id && !menu.hidden;
        if(menu.open===open)continue;
        menu.open=open;
        if(open)menu.querySelector('summary').scrollIntoView({block:'nearest'});
      }
    }
  };
}
