import {normalize} from './menu-search.js?v=2';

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
  council.className='layoutQuestions';
  const heading=doc.createElement('summary');
  const panel=doc.createElement('div');
  panel.className='layoutQuestionMenu';
  council.append(heading,panel);
  group.append(resident,council);
  const toggle = doc.createElement('button');
  toggle.type='button'; toggle.className='r-questions'; toggle.textContent='שאלות';
  toggle.setAttribute('aria-expanded','false');
  toggle.setAttribute('aria-controls','pt-resident-questions pt-council-questions');
  group.prepend(toggle);
  const panels={};
  for(const [audience,menu] of [['resident',resident],['decision',council]]){
    menu.querySelector('summary').textContent=audienceLabels[audience];
    const box=menu.querySelector('.layoutQuestionMenu');
    const container=doc.createElement('div');
    container.id=audience==='resident'?'pt-city-questions':'pt-decision-questions';
    box.prepend(container);
    const tabs = doc.createElement('div');
    tabs.className='r-audience';
    for(const [item,scope] of [[resident,'resident'],[council,'decision']]) {
      const tab=doc.createElement('button');
      tab.type='button'; tab.textContent=audienceLabels[scope];
      tab.setAttribute('aria-pressed',String(item===menu));
      tab.onclick=()=>{ if(item!==menu) item.querySelector('summary').click(); };
      tabs.append(tab);
    }
    box.prepend(tabs);
    panels[audience]={container,menu,tabs,city:'',subject:null};
  }
  // Keep the native buttons with their original handlers for existing answers.
  // The visible menus use their ranks, including when a native answer belongs
  // under decisions. The search results dispatch to the same buttons.
  nativeList.hidden=true;
  council.hidden=true;
  const menus=new Map([['resident-questions',resident],['council-questions',council]]);
  const win=doc.defaultView;
  const compact=win.matchMedia('(max-width:900px), (max-width:1000px) and (max-height:500px) and (pointer:coarse)');
  function fitMenu() {
    const expanded=Boolean(currentMenu() || doc.querySelector('.layoutEmptyQuestions[open]'));
    toggle.setAttribute('aria-expanded',String(expanded));
    doc.querySelector('.r-mobile-questions')?.setAttribute('aria-expanded',String(expanded));
  }
  function toggleQuestions() {
    if(currentMenu())closeMenu();
    else ([resident,council].find(m=>!m.hidden)||doc.querySelector('.layoutEmptyQuestions'))?.querySelector('summary').click();
  }
  toggle.onclick=toggleQuestions;
  doc.querySelector('.layoutEmptyQuestions')?.addEventListener('toggle',fitMenu);
  doc.addEventListener('click',event=>{
    if(event.target.closest('.r-mobile-questions')) toggleQuestions();
  });
  const readingAnswer=()=>doc.querySelector('dialog.pt-docked-answer[open]');
  const currentMenu=()=>[...menus.values()].find(menu=>menu.open);
  function showMenu(selected) {
    for(const menu of menus.values())menu.open=menu===selected && !menu.hidden;
    if(selected?.open) {
      const box=selected.querySelector('.layoutQuestionMenu');
      box.scrollTop=0;
      box.querySelector('.r-audience:not([hidden]) [aria-pressed="true"], .pt-subject-choice')?.focus({preventScroll:true});
    }
    fitMenu();
  }
  function closeMenu() {
    if(currentMenu())showMenu(null);
    if([...menus.keys()].some(kind=>nav.detail().has(kind)))nav.open('','',true);
  }
  for(const [kind,menu] of menus){
    menu.querySelector('summary').addEventListener('click',event=>{
      event.preventDefault();
      if(menu.open)closeMenu();
      // A menu can be used while the selected answer is still on screen.
      else if(readingAnswer())showMenu(menu);
      else nav.open(kind,cityPicker.value);
    });
  }
  doc.addEventListener('pointerdown',event=>{
    if(!group.contains(event.target) && !event.target.closest('.r-mobile-questions'))closeMenu();
  });
  cityPicker.addEventListener('change',closeMenu);
  doc.addEventListener('keydown',event=>{
    if(event.key!=='Escape')return;
    const menu=currentMenu() || [...menus].find(([kind])=>nav.detail().has(kind))?.[1];
    if(!menu)return;
    closeMenu();
    (compact.matches?doc.querySelector('.r-mobile-questions'):toggle)?.focus({preventScroll:true});
  });
  function node(tag, className, text) {
    const item = doc.createElement(tag);
    if (className) item.className = className;
    if (text != null) item.textContent = text;
    return item;
  }

  function questionList(questions, audience, byImpact, makeLink) {
    const list = node('ul', 'layoutQuestionList');
    list.classList.toggle('pt-impact-order', audience === 'decision' && byImpact);
    for (const q of questions) {
      const row = node('li');
      const link = makeLink(q);
      const year = q.relevance_year ?? null;
      if (q.year_basis) link.title = [q.year_basis.role, q.year_basis.date].join(' · ');
      if (audience === 'decision') {
        row.dataset.relevanceYear = year ?? '';
        if (!byImpact) {
          const heading = node('span', 'pt-question-year', year ?? 'ללא שנה מתועדת');
          heading.setAttribute('role','heading');
          heading.setAttribute('aria-level','4');
          row.append(heading);
        }
      }
      row.append(link);
      if (audience === 'decision' && byImpact && year !== null) {
        const date = node('small', 'pt-item-year', year);
        if (link.title) date.title = link.title;
        row.append(date);
      }
      list.append(row);
    }
    const rows = [...list.children].map((row, i) => ({
      row, title: normalize(questions[i].title), year: questions[i].relevance_year ?? null,
      heading: row.querySelector('.pt-question-year'),
    }));
    function filter(query) {
      const words = normalize(query).split(' ').filter(Boolean);
      let count = 0, previousYear;
      for (const {row, title, year, heading} of rows) {
        row.hidden = !words.every(word => title.includes(word));
        if (row.hidden) continue;
        if (heading) heading.hidden = year === previousYear;
        previousYear = year;
        count++;
      }
      return count;
    }
    filter('');
    return {list, filter};
  }

  function fillPanel(audience, questions, makeLink, labels) {
    const panel = panels[audience];
    const {container, menu} = panel;
    if (panel.city !== cityPicker.value) panel.subject = null;
    panel.city = cityPicker.value;
    menu.hidden = !questions.length;
    const byImpact = questions.some(q => q.priority_order === 'impact');
    if (audience === 'decision' && !byImpact)
      questions.sort((a,b) => (b.relevance_year ?? -1) - (a.relevance_year ?? -1));

    const index = node('ul', 'pt-subject-index');
    index.setAttribute('aria-label','נושאים');
    const sections = new Map(), controls = new Map(), resetFilters = [];
    function selectSubject(subject, focus) {
      for (const reset of resetFilters) reset();
      panel.subject = sections.has(subject) ? subject : null;
      index.hidden = panel.subject !== null;
      for (const [key, section] of sections) section.hidden = key !== panel.subject;
      container.parentElement.scrollTop = 0;
      focus?.focus({preventScroll:true});
    }

    for (const [subject, label] of labels) {
      const members = questions.filter(q => q.subject === subject);
      if (!members.length) continue;
      const section = node('section','pt-subject-section');
      const sectionId = container.id + '-' + subject;
      section.id = sectionId;
      section.dataset.subject = subject;
      section.hidden = true;
      const heading = node('h3', 'pt-subject-title', label);
      heading.id = sectionId + '-title';
      section.setAttribute('aria-labelledby', heading.id);
      const back = node('button','pt-subject-back','כל הנושאים');
      back.type = 'button';
      const top = node('div','pt-subject-top');
      top.append(back, heading);
      const {list, filter} = questionList(members, audience, byImpact, makeLink);
      const siblings = node('div','pt-subject-tools');
      siblings.append(top);
      section.append(siblings, list);
      // Longer subjects in a city can contain several dozen questions.
      if (members.length > 10) {
        const input = node('input','pt-subject-filter');
        input.type = 'search';
        input.placeholder = 'סינון שאלות בנושא';
        input.setAttribute('aria-label', input.placeholder + ' ' + label);
        const status = node('p','pt-subject-status');
        status.setAttribute('role','status');
        status.hidden = true;
        siblings.append(input, status);
        function applyFilter() {
          const count = filter(input.value);
          status.hidden = !input.value.trim();
          status.textContent = count ? count + ' מתוך ' + members.length : 'לא נמצאו שאלות מתאימות';
        }
        input.addEventListener('input', applyFilter);
        resetFilters.push(() => {
          if (!input.value) return;
          input.value = '';
          applyFilter();
        });
      }

      const button = node('button','pt-subject-choice');
      button.type = 'button';
      button.dataset.subject = subject;
      button.setAttribute('aria-controls', sectionId);
      const count = node('span','pt-subject-count',members.length);
      button.setAttribute('aria-label', label + ', ' + (members.length === 1 ? 'שאלה אחת' : members.length + ' שאלות'));
      button.append(node('span','',label), count);
      const item = node('li');
      item.append(button);
      index.append(item);
      sections.set(subject, section);
      controls.set(subject, button);
      button.addEventListener('click', () => selectSubject(subject, back));
      back.addEventListener('click', () => selectSubject(null, button));
    }
    // A late native menu refresh can replace the controls while one has focus.
    const active = doc.activeElement;
    const activeSubject = active?.closest('[data-subject]')?.dataset.subject;
    const restoreFocus = container.contains(active);
    container.replaceChildren(index, ...sections.values());
    selectSubject(panel.subject, restoreFocus && (panel.subject
      ? sections.get(panel.subject)?.querySelector('button')
      : controls.get(activeSubject)) || null);
  }
  return {
    close: closeMenu,
    fill(rows, makeLink, labels) {
      for (const audience of Object.keys(panels))
        fillPanel(audience, rows.filter(q => q.audience === audience), makeLink, labels);
      for(const panel of Object.values(panels)) panel.tabs.hidden=resident.hidden||council.hidden;
    },
    restore(kind,id,city) {
      const requested=menus.get(kind);
      if(requested && city===id && requested!==currentMenu())showMenu(requested);
      else if(!requested && !readingAnswer() && currentMenu())showMenu(null);
      fitMenu();
    }
  };
}
