/* Presentation only. Reuse the existing panel buttons and their listeners;
   saved questions link to the existing case routes without running inference. */
(() => {
  'use strict';
  const root = document.getElementById('rag-dashboard');
  if (!root) return;
  document.body.classList.add('juneLayout');

  // Isolate GovMap's native drawing SDK in a local frame. The map controller
  // supplies only admitted places and temporary user navigation points.
  const mapPanel = document.getElementById('narrative-map');
  const mapFrame = document.createElement('iframe');
  mapFrame.className = 'layoutGovMapFrame';
  mapFrame.id = 'layout-govmap';
  mapFrame.title = 'GovMap — המפה הממשלתית';
  mapFrame.referrerPolicy = 'strict-origin-when-cross-origin';
  mapFrame.allowFullscreen = true;
  const mapURL = '/govmap-focus.html?v=33&layout=inline';
  if (window.frameElement?.parentElement.inert) {
    // Home already has its own map. Avoid starting a second provider while
    // the search view is hidden. The controller replays its focus on load.
    window.addEventListener('reader-activated', () => mapFrame.contentWindow.location.replace(mapURL), {once:true});
  } else mapFrame.src = mapURL;
  mapPanel.setAttribute('aria-label', 'GovMap — מפה כללית');
  mapPanel.setAttribute('aria-busy', 'true');
  mapPanel.querySelector('.nEmptyMap').replaceWith(mapFrame);
  const mapHeading = mapPanel.querySelector('.nMapHeading');
  mapHeading.firstElementChild.textContent = 'GovMap · מפה כללית';
  const fullMap = document.createElement('a');
  fullMap.href = 'https://www.govmap.gov.il/';
  fullMap.target = '_blank';
  fullMap.rel = 'noopener noreferrer';
  fullMap.textContent = 'פתיחת מפה מלאה';
  mapHeading.append(fullMap);

  const panelIcon = '<svg viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="1.6" aria-hidden="true"><rect x="3" y="4" width="18" height="16" rx="2"/><path d="M9 4v16"/></svg>';
  for (const [name, headingSelector, title] of [
    ['reading', '.nReadingTop', 'מקורות ותימוכין'],
    ['discovery', ':scope > .nEyebrow', 'החלטות ומסמכים']
  ]) {
    const panel = document.getElementById('narrative-' + name);
    const toggle = document.getElementById('narrative-toggle-' + name);
    const heading = panel.querySelector(headingSelector);
    const label = heading.matches('.nEyebrow') ? heading : heading.querySelector('.nEyebrow');
    label.textContent = title;
    const shell = document.createElement('div');
    shell.className = 'layoutSidePanel panelCard layout' + (name === 'reading' ? 'Reading' : 'Discovery');
    panel.before(shell);
    // Move, rather than clone, controls so the original UI keeps its state,
    // keyboard support, automatic reopening, and accessibility attributes.
    toggle.classList.add('layoutPanelToggle');
    toggle.innerHTML = panelIcon;
    toggle.append(heading);
    shell.append(toggle, panel);
    panel.classList.remove('panelCard');
    // Keep the renamed heading available on the collapsed rail as well.
    // The original application still owns the expanded/collapsed state.
    const describePanel = () => {
      const action = toggle.getAttribute('aria-expanded') === 'false' ? 'הצגת הלוח' : 'הסתרת הלוח';
      toggle.title = action + ': ' + title;
      toggle.setAttribute('aria-label', toggle.title);
    };
    new MutationObserver(describePanel).observe(toggle, {attributes: true, attributeFilter: ['aria-expanded']});
    describePanel();
  }

  const header = root.querySelector('.SearchHeader');
  // Rename the visible brand while retaining its original link and subtitle.
  header.querySelector('.municipalityBrand strong').firstChild.textContent = 'הרשות שלי';

  const readingPanel = root.querySelector('.layoutReading');
  const discoveryPanel = root.querySelector('.layoutDiscovery');
  const readingToggle = document.getElementById('narrative-toggle-reading');
  const discoveryToggle = document.getElementById('narrative-toggle-discovery');
  const citySelect = document.getElementById('narrative-municipality');
  const panel = root.querySelector('.timelinePanel');
  const compactLayout = matchMedia('(max-width: 900px), (max-width: 1000px) and (max-height: 500px) and (pointer: coarse)');
  const searchGlyph = '<circle cx="10.5" cy="10.5" r="5.5"/><path d="m15 15 4 4"/>';
  const shortcutIcon = glyph => '<svg viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="1.7" stroke-linecap="round" stroke-linejoin="round" aria-hidden="true">' + glyph + '</svg>';
  const sectionNav = document.createElement('nav');
  sectionNav.className = 'layoutSectionNav';
  sectionNav.setAttribute('aria-label', 'ניווט בעמוד');
  const drawer = document.createElement('div');
  drawer.className = 'layoutCompactDrawer';
  drawer.id = 'layout-compact-drawer';
  drawer.popover = 'auto';
  drawer.setAttribute('role', 'dialog');
  drawer.setAttribute('aria-labelledby', 'layout-drawer-title');
  drawer.innerHTML = '<header><div><h2 id="layout-drawer-title"></h2><p id="layout-drawer-subject" hidden></p></div><button type="button" aria-label="סגירת חלונית">×</button></header><div class="layoutDrawerBody"></div>';
  const drawerTitle = drawer.querySelector('h2');
  const drawerBody = drawer.querySelector('.layoutDrawerBody');
  const drawerSubject = drawer.querySelector('#layout-drawer-subject');
  const drawerClose = drawer.querySelector('header button');
  const sidePanels = [discoveryPanel, readingPanel].map(section => {
    const home = document.createComment('Desktop side panel position');
    section.before(home);
    return {section, home};
  });
  const reader = document.getElementById('narrative-timeline-detail');
  let listCity, listScroll = 0, drawerTrigger;
  const itemHistoryKey = 'municipal-recent-items';
  let recentItems = [];
  try {
    const saved = JSON.parse(sessionStorage.getItem(itemHistoryKey));
    if (Array.isArray(saved)) recentItems = saved.filter(item =>
      typeof item?.city === 'string' && typeof item.record === 'string' && item.city && item.record).slice(0, 2);
  } catch {
    // The shortcut still works in the open page if session storage is unavailable.
  }

  function viewedItem() {
    const {episodeId:record, municipalityId:city} = reader.dataset;
    return !reader.hidden && record && city && city === citySelect.value ? {record, city} : null;
  }
  function sameItem(a, b) {
    return Boolean(a && b && a.record === b.record && a.city === b.city);
  }
  function previousItem() {
    const [latest, earlier] = recentItems;
    // A new search can cover the last item without changing the selected record.
    const searching = document.querySelector('#municipal-search-dropdown:not([hidden])') &&
      document.getElementById('ask-question').value.trim();
    if (searching || !sameItem(latest, viewedItem())) return latest;
    return earlier || (panel.querySelector('dialog.pt-docked-answer[open]') ? latest : null);
  }
  root.rememberViewedItem = record => {
    const item = viewedItem();
    if (!compactLayout.matches || !item || item.record !== record || sameItem(item, recentItems[0])) return;
    // Retain only the two different items the reader last opened in this tab.
    recentItems = [item, ...recentItems.filter(saved => !sameItem(saved, item))].slice(0, 2);
    try { sessionStorage.setItem(itemHistoryKey, JSON.stringify(recentItems)); } catch {}
    updatePreviousShortcut();
  };
  function reopenPreviousItem() {
    const item = previousItem();
    if (!item) return;
    const query = new URLSearchParams({
      research: new URLSearchParams(location.search).get('research') || '1',
      municipality: item.city, view: 'records', record: item.record,
      scope: 'record:' + item.record, event: 'record-' + item.record
    });
    if (!root.navigatePreviousItem?.(query)) {
      if (!root.applySearchRoute) return;
      root.applySearchRoute(query, {push:true});
    }
    if (drawer.matches(':popover-open')) drawer.hidePopover();
    requestAnimationFrame(() => {
      panel.focus({preventScroll:true});
      panel.scrollIntoView({block:'start'});
    });
  }

  const sourceAction = document.createElement('button');
  sourceAction.type = 'button';
  sourceAction.id = 'layout-decision-sources';
  sourceAction.textContent = 'מקורות';
  sourceAction.title = 'מקורות ההחלטה';
  sourceAction.setAttribute('aria-label', sourceAction.title);
  sourceAction.hidden = true;
  panel.querySelector('.timelineHeader').append(sourceAction);
  function rememberListPosition() {
    if (drawer.matches(':popover-open') && !discoveryPanel.hidden) listScroll = drawerBody.scrollTop;
  }
  function bindDrawerButton(button, section, toggle) {
    button.setAttribute('aria-haspopup', 'dialog');
    button.setAttribute('aria-controls', drawer.id);
    button.setAttribute('aria-expanded', 'false');
    button.addEventListener('click', () => {
      if (!compactLayout.matches || root.dataset.hasCity !== 'true' || button.hidden) return;
      rememberListPosition();
      if (listCity !== citySelect.value) { listCity = citySelect.value; listScroll = 0; }
      drawerTrigger?.setAttribute('aria-expanded', 'false');
      drawerTrigger = button;
      const browsing = section === discoveryPanel;
      drawerTitle.textContent = browsing ? 'החלטות · ' + citySelect.selectedOptions[0].textContent :
        sourceAction.title;
      drawerSubject.textContent = browsing ? '' : root.timelineDecisionPreview?.(reader.dataset.eventId)?.title ||
        discoveryPanel.querySelector('.nStoryChoice[aria-pressed="true"] strong')?.textContent || '';
      drawerSubject.hidden = !drawerSubject.textContent;
      if (drawerSubject.hidden) drawer.removeAttribute('aria-describedby');
      else drawer.setAttribute('aria-describedby', drawerSubject.id);
      discoveryPanel.hidden = !browsing;
      readingPanel.hidden = browsing;
      if (toggle.getAttribute('aria-expanded') === 'false') toggle.click();
      drawer.showPopover({source:button});
      button.setAttribute('aria-expanded', 'true');
      drawerBody.scrollTop = browsing ? listScroll : 0;
      drawerClose.focus({preventScroll:true});
    });
  }
  bindDrawerButton(sourceAction, readingPanel, readingToggle);
  drawer.addEventListener('beforetoggle', event => {
    if (event.newState === 'closed') {
      rememberListPosition();
      drawerTrigger?.setAttribute('aria-expanded', 'false');
    }
  });
  drawerClose.addEventListener('click', () => {
    drawer.hidePopover();
    drawerTrigger?.focus({preventScroll:true});
  });
  root.append(drawer);
  header.addEventListener('focusin', () => {
    if (drawer.matches(':popover-open')) drawer.hidePopover();
  });

  // Even an automatically featured decision has inspectable sources.
  function syncDecisionSource() {
    const available = Boolean(reader.dataset.episodeId && !reader.hidden && reader.dataset.municipalityId === citySelect.value);
    sourceAction.hidden = !available;
    // The timeline moves the action between headers. Keep the compact
    // header in sync without re-matching its descendants during layout.
    root.toggleAttribute('data-decision-sources', available);
    if (!available && drawerTrigger === sourceAction && drawer.matches(':popover-open')) drawer.hidePopover();
    if (available) root.rememberViewedItem(reader.dataset.episodeId);
    updatePreviousShortcut();
  }
  document.addEventListener('click', event => {
    if (!event.isTrusted || event.button || event.metaKey || event.ctrlKey || event.shiftKey || event.altKey) return;
    const target = event.target.closest('.nStoryChoice[data-item-kind="record"], button.nTimelineEvent, a[data-record-id], a[data-decision-target], .pt-selected-mode');
    if (target && !target.closest('.layoutQuestions')) {
      if (target.closest('.layoutDiscovery, .layoutTimelineStrip') && (completedQuery !== null || searchInput.value)) clearSearch();
      queueMicrotask(syncDecisionSource);
      if (discoveryPanel.contains(target) && drawer.matches(':popover-open')) drawer.hidePopover();
    } else if (event.target.closest('#timeline-earlier, #timeline-later, .nConnectionRow button')) {
      // These native actions resolve the destination as part of their click.
      queueMicrotask(syncDecisionSource);
    } else if (event.target.closest('#narrative-tree button, #narrative-all-topics, #narrative-unresolved, #narrative-reset')) {
      syncDecisionSource();
    }
  }, true);
  citySelect.addEventListener('change', () => {
    syncDecisionSource();
    if (drawer.matches(':popover-open')) drawer.hidePopover();
  });
  const shortcuts = [
    ['search', 'ראשי', header, '<path d="m3 10 9-7 9 7v11h-6v-7H9v7H3z"/>'],
    ['discovery', 'החלטות', drawer, '<path d="M9 6h11M9 12h11M9 18h11M4 6h1M4 12h1M4 18h1"/>'],
    ['previous', 'פריט קודם', panel, '<path d="m14 4 6 6-6 6m6-6H9a5 5 0 0 0 0 10h2"/>']
  ].map(([key, label, section, glyph]) => {
    const sectionKey = section === panel ? 'timeline' : key;
    section.id ||= 'layout-section-' + sectionKey;
    if (section !== drawer) {
      section.dataset.layoutSection = sectionKey;
      section.tabIndex = -1;
    }
    const button = document.createElement('button');
    button.type = 'button';
    button.dataset.section = key;
    button.setAttribute('aria-controls', section.id);
    button.innerHTML = shortcutIcon(glyph);
    const caption = document.createElement('span');
    caption.textContent = label;
    button.append(caption);
    if (section === drawer) bindDrawerButton(button, discoveryPanel, discoveryToggle);
    else if (section === panel) button.addEventListener('click', reopenPreviousItem);
    else button.addEventListener('click', () => {
      header.focus({preventScroll:true});
      window.scrollTo({top:0});
      updateSectionShortcut();
    });
    sectionNav.append(button);
    return {section, button};
  });
  function updateSectionShortcut() {
    if (!compactLayout.matches || root.dataset.hasCity !== 'true') return;
    const boundary = header.getBoundingClientRect().bottom + 12;
    const topShortcut = sectionNav.querySelector('[data-section="search"]');
    if (panel.getBoundingClientRect().top > boundary) topShortcut.setAttribute('aria-current', 'location');
    else topShortcut.removeAttribute('aria-current');
  }
  const previousShortcut = sectionNav.querySelector('[data-section="previous"]');
  function updatePreviousShortcut() {
    previousShortcut.disabled = root.dataset.loaded !== 'true' || !previousItem();
  }
  header.after(sectionNav);
  // The shortcut depends on the header and scroll position, not on the
  // height of cards loading below the top edge of the timeline.
  new ResizeObserver(updateSectionShortcut).observe(header);
  window.addEventListener('scroll', updateSectionShortcut, {passive: true});
  const itemObserver = new MutationObserver(syncDecisionSource);
  itemObserver.observe(reader, {attributes:true, attributeFilter:['data-episode-id','data-municipality-id','hidden']});
  itemObserver.observe(root, {attributes:true, attributeFilter:['data-loaded']});
  new MutationObserver(updatePreviousShortcut).observe(panel, {subtree:true, attributes:true, attributeFilter:['open']});
  compactLayout.addEventListener('change', syncDecisionSource);
  syncDecisionSource();

  // Keep the source-rendered overview and its date controls together. Moving
  // their container preserves the original renderer and every event binding.
  const overview = document.createElement('details');
  overview.className = 'nTopicSection layoutCollectionOverview';
  const overviewTitle = document.createElement('summary');
  overviewTitle.textContent = 'מידע על הרשות';
  const collectionContext = document.getElementById('narrative-context');
  collectionContext.before(overview);
  overview.append(overviewTitle, collectionContext);
  const discovery = document.getElementById('narrative-discovery');
  discovery.tabIndex = 0; // Enable native keyboard scrolling of the whole panel.
  discovery.addEventListener('click', event => {
    // Keep the map in view if the timeline heading is already visible.
    if (sectionNav.offsetWidth && event.isTrusted && event.target.closest('.nStoryChoice[data-item-kind="record"]')) {
      requestAnimationFrame(() => {
        const top = panel.getBoundingClientRect().top;
        if (top < header.getBoundingClientRect().bottom || top >= sectionNav.getBoundingClientRect().top) {
          panel.scrollIntoView({block: 'start', inline: 'nearest'});
        }
      });
    }
  });
  const discoveryControls = document.createElement('div');
  discoveryControls.className = 'layoutDiscoveryControls';
  overview.before(discoveryControls);
  discoveryControls.append(overview, document.getElementById('narrative-topics-panel'));
  document.getElementById('narrative-topics-panel').open = true;
  document.getElementById('narrative-breadcrumbs').setAttribute('role', 'group');
  // Stored dashboards put a topic button inside its disclosure. Preserve both
  // native controls and the topic listener when search rebuilds the tree.
  const topicTree = document.getElementById('narrative-tree');
  topicTree.setAttribute('role', 'group');
  function separateTopicControls() {
    for (const button of topicTree.querySelectorAll('.nTreeBranch > summary > button.nTreeButton')) {
      const summary = button.parentElement;
      const branch = summary.parentElement;
      const row = document.createElement('div');
      row.className = 'r-topic-row';
      summary.setAttribute('aria-label', 'תתי נושאים · ' + button.querySelector('span').textContent);
      branch.before(row);
      row.append(button, branch);
    }
  }
  new MutationObserver(separateTopicControls).observe(topicTree, {childList: true});
  separateTopicControls();
  document.querySelector('#narrative-topics-panel > summary').textContent = 'החלטות לפי נושאים';
  const outcomeFilters = document.createElement('details');
  outcomeFilters.className = 'layoutDocumentOutcomes';
  outcomeFilters.open = Boolean(new URL(location.href).searchParams.get('outcome'));
  const outcomeTitle = document.createElement('summary');
  outcomeTitle.textContent = 'סינון לפי תוצאת ההחלטה';
  outcomeFilters.append(outcomeTitle);
  function groupMunicipalityInformation() {
    // Some controls arrive after the research payload. Keep their handlers.
    for (const node of discovery.querySelectorAll(':scope > #municipal-source-browser, :scope > .nResearchNote, :scope > .protocolArchive'))
      overview.append(node);
    const sourceBrowser = document.getElementById('municipal-source-browser');
    if (sourceBrowser && !outcomeFilters.isConnected) {
      // Move the original outcome buttons into a disclosure, so rerenders
      // preserve both the filtering behavior and the user's open/closed choice.
      sourceBrowser.querySelector('form').after(outcomeFilters);
      outcomeFilters.append(document.getElementById('narrative-modes'));
    }
  }
  new MutationObserver(groupMunicipalityInformation).observe(discovery, {childList: true});
  groupMunicipalityInformation();

  // Apply the initial layout once, including when research loads asynchronously.
  // Later manual collapses remain the user's choice.
  const discoveryReady = new MutationObserver(openDiscoveryInitially);
  function openDiscoveryInitially() {
    if (root.dataset.loaded !== 'true') return;
    discoveryReady.disconnect();
    if (discoveryToggle.getAttribute('aria-expanded') === 'false') discoveryToggle.click();
  }
  discoveryReady.observe(root, {attributes: true, attributeFilter: ['data-loaded']});
  openDiscoveryInitially();

  const searchForm = document.getElementById('ask-playground-form');
  const searchInput = document.getElementById('ask-question');
  searchInput.setAttribute('enterkeyhint', 'search');
  const searchSubmit = document.createElement('button');
  searchSubmit.className = 'layoutMobileSearchSubmit';
  searchSubmit.type = 'submit';
  searchSubmit.setAttribute('aria-label', 'חפשו במאגר');
  searchSubmit.innerHTML = shortcutIcon(searchGlyph);
  searchForm.append(searchSubmit);
  const searchNode = (tag, text, cls) => {
    const el = document.createElement(tag);
    if (text) el.textContent = text;
    if (cls) el.className = cls;
    return el;
  };
  searchInput.placeholder = 'שאלה חופשית, כתובת, אדם או נושא…';
  searchInput.setAttribute('aria-label', 'שאלה על המאגר או חיפוש כתובת במפה');
  searchInput.maxLength = 500;
  searchForm.querySelector('[type="submit"]')?.remove();
  searchInput.enterKeyHint = 'search';
  // A native search input stays single-line. Its completed value can wrap
  // visually while the input keeps the same accessible name, value and focus.
  const matchText = searchNode('span', '', 'searchMatchText');
  matchText.dir = 'auto';
  matchText.setAttribute('aria-hidden', 'true');
  searchInput.after(matchText);
  const dropdown = searchNode('section', '', 'layoutSearchDropdown');
  dropdown.id = 'municipal-search-dropdown';
  dropdown.setAttribute('aria-label', 'תשובה ותוצאות חיפוש');
  dropdown.hidden = true;
  const feedback = searchNode('div', '', 'searchFeedback');
  feedback.setAttribute('role', 'status');
  const answerBox = searchNode('div', '', 'municipalSearchAnswer');
  const projectBox = searchNode('div', '', 'searchProject');
  projectBox.id='municipal-search-project';
  const resultList = searchNode('div', '', 'municipalSearchLinks');
  resultList.id = 'municipal-search-links';
  resultList.setAttribute('role', 'listbox');
  resultList.setAttribute('aria-label', 'קישורים במאגר');
  const mapResults = searchNode('div', '', 'layoutPlaceResults');
  mapResults.hidden = true;
  const askButton = searchNode('button', 'קבלת תשובה', 'searchAskButton');
  askButton.type = 'submit';
  askButton.hidden = true;
  const resultHeading = searchNode('div', '', 'r-result-heading');
  const resultTitle = searchNode('h1', '');
  const returnHome = searchNode('button', 'חזרה לדף הבית');
  returnHome.type = 'button';
  returnHome.onclick = () => parent.history.back();
  resultHeading.append(searchNode('strong', 'תוצאות החיפוש'), returnHome, resultTitle);
  resultHeading.hidden = true;
  dropdown.append(resultHeading, projectBox, feedback, askButton, answerBox, mapResults, resultList);
  searchForm.append(dropdown);
  searchInput.setAttribute('role', 'combobox');
  searchInput.setAttribute('aria-autocomplete', 'list');
  searchInput.setAttribute('aria-controls', resultList.id);
  searchInput.setAttribute('aria-expanded', 'false');
  const kinds = {decision:'החלטה', question:'שאלות לדוגמא', address:'כתובת או מקום', person:'אדם',
    topic:'נושא', document:'מסמך', story:'סיפור', entity:'פריט במאגר', connection:'קשר', municipality:'רשות'};
  const bases = {catalog:'פרטי קטלוג', page_text:'טקסט מקור לחיפוש', open_question:'שאלה פתוחה'};
  const answerTimeoutMs = 15000;
  const retryMessages = {
    timed_out:'זמן ההמתנה לתשובה הסתיים. אפשר לנסות שוב.',
    busy:'המערכת עונה כרגע לשאלה אחרת. אפשר לנסות שוב בעוד כמה רגעים.',
    rate_limited:'נשלחו יותר מדי שאלות. אפשר לנסות שוב בעוד דקה.',
    model_unavailable:'המודל המקומי אינו זמין כרגע. אפשר לנסות שוב מאוחר יותר.',
    error:'לא ניתן לקבל תשובה כרגע. אפשר לנסות שוב.'
  };
  let controller, placeSearch, previewTimer, activeResult = -1, composing = false, key = '', stage = '';
  // The progress timeline supplies its published city catalogue.
  const localPageSize = 20;
  let localSearch, localBox, localCount, moreLocal, moreSearch, localHits = [], localDecisionSearch = false;
  let completedQuery = null, fromHome=false;
  const broader = searchNode('button', '', 'pt-more-search r-broader');
  broader.type = 'button';
  broader.hidden = true;
  answerBox.after(broader);
  function expandMatches(open) {
    broader.setAttribute('aria-expanded', String(open));
    broader.textContent = open ? 'הסתרת תוצאות נוספות' : 'הצגת תוצאות נוספות מהמאגר';
    dropdown.classList.toggle('r-focus-answer', !open);
    setActive(-1);
  }
  broader.onclick = () => expandMatches(broader.getAttribute('aria-expanded') !== 'true');
  const resume = searchNode('button', 'חזרה לתוצאות החיפוש', 'r-resume-search');
  resume.type = 'button';
  resume.hidden = true;
  header.after(resume);
  resume.onclick = () => {
    if (!queryNow()) return returnHome.click();
    showSearchDropdown(true);
    searchInput.focus({preventScroll:true});
  };
  function cityResults(active) {
    const changed = root.hasAttribute('data-city-results') !== active;
    root.toggleAttribute('data-city-results', active);
    resultHeading.hidden = !active;
    resultTitle.textContent = active ? queryNow() : '';
    returnHome.textContent='חזרה לדף הבית';
    resume.textContent = active && !queryNow() ? returnHome.textContent : 'חזרה לתוצאות החיפוש';
    resume.hidden = !active || !dropdown.hidden;
    if (changed) document.dispatchEvent(new Event('reader-results'));
  }
  const questionRouteKeys = ['citizen_question', 'answer', 'search_place', 'search_label'];
  let linkedLabel = new URLSearchParams(location.search).get('search_label');
  // GovMap and pending requests compare the original query even after the
  // input shows the provider's full spelling.
  const queryNow = () => completedQuery ?? searchInput.value.trim();
  // The search box is available before the dashboard finishes loading its city picker.
  const searchCity = () => citySelect.value || (root.dataset.loaded !== 'true'
    ? new URLSearchParams(location.search).get('municipality') || '' : '');
  const currentKey = () => JSON.stringify([searchCity(), queryNow()]);
  function showMatch(label) {
    if (!label) return;
    completedQuery = queryNow();
    searchInput.value = label;
    matchText.textContent = label;
    searchForm.classList.add('hasSearchMatch');
  }
  function forgetLinkedLabel() {
    if (linkedLabel === null) return;
    linkedLabel = null;
    const url = new URL(location.href);
    url.searchParams.delete('search_label');
    history.replaceState(history.state, '', url);
  }
  function showSearchDropdown(open) {
    dropdown.hidden = !open;
    resume.hidden = open || !root.hasAttribute('data-city-results');
    searchInput.setAttribute('aria-expanded', String(open));
    if (!open) {
      clearTimeout(previewTimer);
      setActive(-1);
    }
    updatePreviousShortcut();
  }
  function options() {
    return [...dropdown.querySelectorAll('.protocolPlaceOptions button, #municipal-menu-matches button, [data-reviewed-choice], a')].filter(n => n.getClientRects().length);
  }
  function setActive(index) {
    const links = options();
    dropdown.querySelector('.isSearchActive')?.classList.remove('isSearchActive');
    activeResult = index;
    searchInput.removeAttribute('aria-activedescendant');
    if (links[index]) {
      const link = links[index];
      if (!link.id) link.id = 'municipal-search-choice-' + index;
      link.classList.add('isSearchActive');
      searchInput.setAttribute('aria-activedescendant', link.id);
      link.scrollIntoView({block:'nearest'});
    }
  }
  function searchStatus(state, message, busy = false) {
    askButton.textContent = stage === 'retry' ? 'ניסיון נוסף' : 'קבלת תשובה';
    askButton.hidden = !['ready','local-results','browse-results'].includes(state) && stage !== 'retry';
    dropdown.dataset.searchState = state;
    feedback.textContent = message;
    resultList.setAttribute('aria-busy', String(busy));
    feedback.classList.toggle('isProcessing', busy);
  }
  function clearLocalResults() {
    projectBox.replaceChildren();
    localHits = [];
    localDecisionSearch = false;
    localBox?.replaceChildren();
    if (localCount) localCount.textContent = '';
    if (moreLocal) moreLocal.hidden = true;
    if (moreSearch) moreSearch.hidden = true;
  }
  function appendLocalPage() {
    const from = localBox.childElementCount;
    const compact = !from && !localHits[0]?.exact && isPilotQuestion(queryNow());
    const page = localHits.slice(from, from + (compact ? 3 : localPageSize));
    const groups = {decision:'החלטות',record:'רשומות',subject:'תחומים',topic:'נושאים',category:'קטגוריות',question:'שאלות'};
    // Keep the best match first, grouping the remainder within this page.
    const sections = new Map();
    for (const hit of page) {
      const link = hit.createLink(), kind = link.dataset.kind;
      if (!sections.has(kind)) sections.set(kind,[]);
      sections.get(kind).push(link);
    }
    for (const [kind, links] of sections) {
      if (localBox.lastElementChild?.dataset.kind !== kind) links[0].dataset.group = groups[kind] || 'תוצאות';
      localBox.append(...links);
    }
    const shown = localBox.childElementCount;
    moreLocal.hidden = shown >= localHits.length;
    localCount.textContent = moreLocal.hidden ? (shown===1?'תוצאה אחת ברשות':`${shown} תוצאות ברשות`) :
      `${shown} מתוך ${localHits.length} תוצאות ברשות`;
    return localBox.children[from];
  }
  function resetSearch() {
    // Editing a city-wide query must keep the default decision hidden.
    completedQuery = null;
    cityResults(fromHome && root.hasAttribute('data-city-results'));
    broader.hidden = true;
    dropdown.classList.remove('r-focus-answer', 'r-source-results');
    searchForm.classList.remove('hasSearchMatch');
    matchText.textContent = '';
    clearTimeout(previewTimer);
    clearTimeout(reviewedTimer);
    retryChoice = null;
    controller?.abort();
    controller = new AbortController();
    placeSearch?.clear();
    clearLocalResults();
    mapResults.hidden = true;
    searchInput.setAttribute('aria-controls', resultList.id);
    key = currentKey();
    stage = '';
    searchStatus('idle', '');
    resultList.replaceChildren();
    dropdown.append(resultList); // Restore the normal suggestion order after a source-only result.
    dropdown.scrollTop = 0;
    answerBox.replaceChildren();
    setActive(-1);
  }
  function current(request) {
    return request === controller && !request.signal.aborted && key === currentKey();
  }
  function selectMatch(label) {
    fromHome=false;
    if (label !== linkedLabel) forgetLinkedLabel();
    searchInput.value = label;
    resetSearch();
    showMatch(label);
    stage = 'selected';
    showSearchDropdown(false);
  }
  function isPilotQuestion(query) {
    return (/[?？]/u.test(query) ||
      /^(?:מי|מה|מתי|איפה|היכן|מדוע|למה|איך|כיצד|כמה|האם|איזה|אילו|באיזה|באיזו)(?:\s|$)/u.test(query) ||
      /^(?:who|what|when|where|why|how|which|does|is|are)\b/i.test(query));
  }
  // A short street name plus a house number can be checked directly with
  // GovMap. Only a provider-confirmed match is allowed to move the map.
  function numberedAddress(query) {
    return !isPilotQuestion(query) && /^(?:[\p{L}״"'׳’.-]+[\s,]+){1,6}\d{1,4}[\p{L}]?(?:[\s,]+[\p{L}״"'׳’.–־-]+){0,5}$/u.test(query);
  }
  function addressLookupText(query) {
    // A locality following the house number is an explicit destination.
    if (!citySelect.value || !/\d[\p{L}]?$/u.test(query)) return query;
    const city = citySelect.selectedOptions[0]?.textContent.trim();
    return city ? query + ' ' + city : query;
  }
  async function submitAddress(request) {
    stage = 'address-submit';
    clearTimeout(previewTimer);
    searchStatus('locating', 'מחפש כתובת במפה…', true);
    if (!placeSearch) return;
    const label = await placeSearch.navigate(queryNow(), citySelect.value, addressLookupText(queryNow()), null, true);
    if (!current(request)) return;
    if (label) {
      showMatch(label);
      root.readerMap?.();
      stage = 'selected';
      searchStatus('selected', '');
      showSearchDropdown(false);
    } else {
      stage = 'map-results';
      searchStatus('map-results', '');
      // Numbered document titles can resemble addresses. Keep text search
      // available when there is no confirmed unique address.
      const docs = searchNode('button', 'חיפוש במסמכים');
      docs.type = 'button';
      docs.onclick = () => { mapResults.hidden = true; stage = 'pending'; answer(request); };
      feedback.append(docs);
    }
  }
  async function showMap(request) {
    const query = queryNow();
    stage = 'map';
    searchStatus('locating', query ? 'מחפש כתובת או מקום במפה…' : 'טוען מקומות במפה…', true);
    if (!placeSearch) return; // registerPlaces resumes this lookup when the map is ready.
    mapResults.hidden = false;
    searchInput.setAttribute('aria-controls', resultList.id + ' ' + placeSearch.results.id);
    try {
      const uniqueMatch = await placeSearch.search(query, citySelect.value);
      if (!current(request)) return;
      stage = 'map-results';
      if (query) showMatch(uniqueMatch || query);
      if (uniqueMatch) root.readerMap?.();
      // The map provider displays its own matches, empty state or error.
      searchStatus('map-results', '');
    } catch {
      if (!current(request)) return;
      stage = 'map-retry';
      searchStatus('error', 'חיפוש המפה אינו זמין כרגע. אפשר לנסות שוב בלחיצה על Enter.');
    }
  }
  root.layoutSearch = {
    getQuery: queryNow, bindMatchLink,
    resumeReaderQuery(){ showSearchDropdown(Boolean(queryNow())); },
    selectReviewed(row) {
      if (reviewedMenu?.city !== searchCity()) return;
      clearSearch();
      searchInput.focus({preventScroll:true});
      searchInput.value = row.question;
      schedule();
      stage = 'pending';
      answer(controller,row);
    },
    openReaderQuery(query,address,choice){
      clearSearch();
      // The dashboard may select a default record during startup. It was
      // never chosen by the person asking this city-wide question.
      fromHome=true;
      searchInput.focus({preventScroll:true});
      searchInput.value=query;
      schedule();
      if(address){
        root.dataset.homeAddress='true';
        clearTimeout(previewTimer);
        if(numberedAddress(query))submitAddress(controller);
        else showMap(controller);
      }else{
        // The home form already received an explicit submit. Keep its local
        // matches and use the same quota, retry and citation UI as Enter.
        stage='pending';
        answer(controller,choice);
      }
    },
    showMatch, selectMatch,
    selectResidentQuestion(label) {
      const url = new URL(location.href);
      for (const name of questionRouteKeys) url.searchParams.delete(name);
      linkedLabel = label;
      url.searchParams.set('search_label', label);
      history.replaceState(history.state, '', url);
      selectMatch(label);
    },
    captureQuestionSearch() {
      const previous = new URLSearchParams(location.search);
      const value = searchInput.value, label = linkedLabel, match = matchText.textContent, query = completedQuery;
      return () => {
        const url = new URL(location.href);
        for (const name of questionRouteKeys) {
          if (previous.has(name)) url.searchParams.set(name, previous.get(name));
          else url.searchParams.delete(name);
        }
        if (location.href !== url.href) history.replaceState(history.state, '', url);
        if (value === searchInput.value && label === linkedLabel && match === matchText.textContent && query === completedQuery) return;
        linkedLabel = label;
        searchInput.value = value;
        resetSearch();
        if (match) {
          showMatch(match);
          stage = 'selected';
        }
        completedQuery = query;
        key = currentKey();
      };
    },
    registerLocalResults(provider) {
      localSearch = provider;
      searchInput.placeholder = 'חיפוש החלטה, נושא, שאלה או כתובת';
      searchInput.setAttribute('aria-label', 'חיפוש החלטות, נושאים, שאלות וכתובות ברשות');
      localBox = searchNode('div', '', 'municipalSearchLinks');
      localBox.id = 'municipal-menu-matches';
      localBox.setAttribute('role', 'listbox');
      localBox.setAttribute('aria-label', 'החלטות, נושאים ושאלות ברשות');
      localCount = searchNode('div', '', 'searchFeedback');
      localCount.setAttribute('role', 'status');
      moreLocal = searchNode('button', 'הצגת תוצאות נוספות', 'pt-more-search');
      moreLocal.type = 'button';
      moreLocal.hidden = true;
      moreLocal.setAttribute('aria-controls', localBox.id);
      moreLocal.addEventListener('click', () => appendLocalPage()?.focus());
      moreSearch = searchNode('button', 'חיפוש נוסף במסמכים ובמפה', 'pt-more-search');
      moreSearch.type = 'button';
      moreSearch.hidden = true;
      moreSearch.addEventListener('click', () => {
        const address = numberedAddress(queryNow()) && !localDecisionSearch && !localHits[0]?.numberMatch;
        // Keep reviewed matches while the remote answer is pending or unavailable.
        searchInput.setAttribute('aria-controls', localBox.id+' '+resultList.id);
        setActive(-1);
        if (address) { submitAddress(controller); return; }
        stage = 'pending';
        answer(controller);
      });
      // A late menu registration must not reset a submitted question.
      mapResults.before(localCount, localBox, moreLocal, moreSearch);
      if (!dropdown.hidden && queryNow() && ['pending','address'].includes(stage)) schedule();
    },
    registerPlaces(provider) {
      placeSearch = provider;
      provider.results.hidden = false;
      mapResults.append(provider.results);
      if (stage === 'address-submit') submitAddress(controller);
      else if (stage === 'map') showMap(controller);
    },
    showPlaces() {
      mapResults.hidden = false;
      showSearchDropdown(true);
      searchInput.focus({preventScroll:true});
    }
  };
  dropdown.addEventListener('click',event=>{
    const trigger=event.target.closest('a,button[data-kind]');
    if(!trigger || trigger.target==='_blank' || event.button || event.ctrlKey || event.metaKey ||
       event.shiftKey || event.altKey || stage!=='done' || !root.rememberReaderResults)return;
    const query=queryNow(), value=searchInput.value, city=searchCity(), home=fromHome;
    const decisionSearch=localDecisionSearch;
    const nodes=[answerBox,resultList,localBox,projectBox].filter(Boolean).map(box=>[box,[...box.childNodes]]);
    const top=dropdown.scrollTop, hits=localHits, count=localCount?.textContent, status=dropdown.dataset.searchState;
    const message=feedback.textContent, hidden=broader.hidden, expanded=broader.getAttribute('aria-expanded')==='true';
    const sourcesOnly=dropdown.classList.contains('r-source-results'), controls=searchInput.getAttribute('aria-controls');
    root.rememberReaderResults(()=>{
      if(searchCity()!==city)return false;
      fromHome=home;
      searchInput.value=query;
      resetSearch();
      showMatch(value);
      stage='done';
      cityResults(home);
      for(const [box,children] of nodes)box.replaceChildren(...children);
      localHits=hits;
      localDecisionSearch=decisionSearch;
      if(localCount){
        localCount.textContent=count;
        moreLocal.hidden=localBox.childElementCount>=hits.length;
      }
      searchInput.setAttribute('aria-controls',controls);
      if(sourcesOnly)answerBox.after(resultList);
      dropdown.classList.toggle('r-source-results',sourcesOnly);
      broader.hidden=hidden;
      if(!hidden)expandMatches(expanded);
      searchStatus(status,message);
      showSearchDropdown(true);
      dropdown.scrollTop=top;
      (trigger.isConnected?trigger:searchInput).focus({preventScroll:true});
      return true;
    });
  },true);
  function bindMatchLink(link, label) {
    const url = new URL(link.href);
    // Question routes already identify their wording. Other destinations can
    // be shared by several results, so carry the label across navigation.
    const questionRoute = url.searchParams.has('answer') || url.searchParams.has('citizen_question');
    const inDashboard = url.origin === location.origin && url.pathname === location.pathname;
    const inTimeline = url.origin === location.origin && url.pathname === '/progress-timeline/';
    // Opening evidence (including a document returned as the primary hit)
    // is not a new selection. Only Reader routes own the search label.
    if (!inDashboard && !inTimeline) return;
    if (inDashboard && !questionRoute) {
      url.searchParams.set('search_label', label);
      link.href = url.pathname + url.search + url.hash;
    }
    link.addEventListener('click', event => {
      if (event.defaultPrevented || event.button || event.ctrlKey || event.metaKey || event.shiftKey || event.altKey) return;
      if ((inDashboard || inTimeline) && root.dataset.loaded === 'true') {
        if (root.navigateSearchResult?.(url.searchParams)) {
          event.preventDefault();
          return;
        }
        if (inDashboard && root.applySearchRoute) {
          root.applySearchRoute(url.searchParams, {push:true, fromSearch:true});
          event.preventDefault();
          return;
        }
      }
      selectMatch(label);
    });
  }
  function linkTo(row, label, source = false) {
    const a = searchNode('a', label);
    a.href = source ? row.source : row.href;
    if (!source) bindMatchLink(a, row.title);
    const url = new URL(a.href);
    if (row.media_type === 'application/pdf') {
      a.type = row.media_type;
      if (row.title) a.title = row.title;
    }
    if (source || url.origin !== location.origin || ![location.pathname,'/progress-timeline/'].includes(url.pathname)) {
      a.target = '_blank';
      a.rel = 'noopener noreferrer';
    }
    return a;
  }
  function passageText(value){
    // Strip the index's page prefix and the archived-copy header only.
    // The linked original stays byte-for-byte intact.
    return String(value||'').replace(/^\[(?:טבלה, )?עמוד(?:ים)? [\d, –-]+\]\s*/u,'')
      .replace(/^.{0,360}?מובאה מתוך העותק השמור\s*·\s*[a-f0-9]{64}\s*/isu,'').trim();
  }
  function renderHits(rows) {
    resultList.replaceChildren();
    for (const r of rows) {
      const link = linkTo(r, '', r.source_only === true);
      link.className = 'nSearchResult';
      link.dataset.kind = r.kind;
      link.setAttribute('role','option');
      const kindLabel = localSearch && r.kind === 'question' ? 'שאלה מהמאגר' : kinds[r.kind];
      link.append(searchNode('small',[kindLabel,r.municipality,bases[r.status],r.page && 'עמוד ' + r.page].filter(Boolean).join(' · ')),
                  searchNode('strong',r.title));
      const raw = (r.status === 'catalog' || r.status === 'graph_field') && r.matched ? r.matched : (r.body || r.matched);
      // Index rows can contain serialized field lists and internal ids.
      // Retain full source passages. Never turn an index field into a quote.
      const fields=['graph_field','catalog'].includes(r.status);
      const excerpt = fields&&(r.status==='graph_field'||/\b[a-z][\w -]*\s*=/i.test(raw))?'':passageText(raw);
      if (r.source_only) link.dataset.sourceOnly = '';
      if (r.source_only && !fields && excerpt) {
        const quote = searchNode('blockquote', excerpt);
        quote.dir = 'auto';
        link.append(quote, searchNode('small', 'פתיחת המקור'));
      } else if (excerpt && excerpt !== r.title) link.append(searchNode('span',excerpt));
      resultList.append(link);
    }
    setActive(-1);
  }
  function renderAnswer(data) {
    answerBox.replaceChildren();
    const sources=new Map();
    for (const claim of data.statements || []) {
      const row = data.results[claim.reference - 1];
      if (!row) continue;
      if(!sources.has(row))sources.set(row,{texts:new Map(),quotes:new Set()});
      const {texts,quotes}=sources.get(row);
      const text=passageText(claim.text),quote=passageText(claim.quote);
      const original=String(claim.quote||'').trim();
      const header=quote&&original.endsWith(quote)?original.slice(0,-quote.length):'';
      if(text&&text!==row.title&&!header.includes(text))texts.set(text,claim.actions||[]);
      if(quote)quotes.add(quote);
    }
    let target=answerBox;
    if(projectBox.childElementCount&&sources.size){
      target=searchNode('details','','searchExcerpts');
      target.append(searchNode('summary','קטעים נוספים מהמסמכים'));
      answerBox.append(target);
    }
    for(const [row,{texts,quotes}] of sources){
      const group=searchNode('article','','searchPassage');
      for(const [text,actions] of texts){
        const p=searchNode('p',text);
        p.dir='auto';
        group.append(p);
        for(const action of actions){
          if(!action.label || !/^(?:https:\/\/|mailto:|tel:)/i.test(action.href))continue;
          const link=linkTo({source:action.href},action.label,true);
          link.className='reader-action';
          group.append(link);
        }
      }
      const details = searchNode('details', '', 'searchCitation');
      const sourceDate = /^\d{4}-\d{2}-\d{2}$/.test(row.date) ? row.date.split('-').reverse().join('.') : '';
      const pages=row.sources?.map(s=>s.page).filter(Boolean)||[];
      const pageLabel=pages.length>1?'עמודים '+pages.join(', '):row.page&&'עמוד '+row.page;
      details.append(searchNode('summary',[row.title,sourceDate,pageLabel].filter(Boolean).join(' · ')||'פרטי המקור'));
      for(const quote of quotes){
        if(!data.reviewed && texts.has(quote))continue;
        const block=searchNode('blockquote',quote);
        block.dir='auto';
        details.append(block);
      }
      if(row.href&&(!row.sources?.length||row.source!==row.href))details.append(linkTo(row, 'פתיחת ' + (kinds[row.kind] || 'הפריט')));
      if (row.sources?.length) {
        for (const source of row.sources) {
          const link = linkTo({source:source.href, media_type:row.media_type, title:row.title},
            source.page ? 'עמוד ' + source.page : 'המקור', true);
          if (source.title) link.title = source.title;
          details.append(link);
        }
      } else if (row.source && row.source !== row.href) details.append(linkTo(row, 'פתיחת המקור', true));
      group.append(details);
      target.append(group);
    }
    return sources;
  }
  // One ID per submitted search, retained for a deliberate retry after
  // a timeout. Editing the question replaces its controller and identity.
  const searchIds = new WeakMap();
  const reviewedMenu = JSON.parse(document.querySelector('meta[name="reviewed-questions"]')?.content || 'null');
  const wording = text => text.trim().replace(/\?$/, '').trim().replace(/\s+/g,' ');
  function exactReviewed() {
    if (reviewedMenu?.city !== searchCity()) return;
    const query = wording(queryNow());
    for (const row of reviewedMenu.rows) {
      const question = row.questions.find(q => wording(q) === query);
      if (question) return {...row,question};
    }
  }
  let reviewedTimer, retryChoice;
  function fetchSearch(endpoint, signal, reviewed, version = reviewedMenu?.version) {
    const params = new URL(location.href).searchParams;
    const headers={'Content-Type':'application/json'};
    if(endpoint==='ask' && crypto.randomUUID){
      if(!searchIds.has(controller))searchIds.set(controller,crypto.randomUUID());
      headers['X-Reader-Search']=searchIds.get(controller);
    }
    return fetch('/context-api/' + endpoint, {
      method:'POST', headers, signal,
      body:JSON.stringify({query:queryNow(), municipality:searchCity(), reviewed,
        catalogue:reviewed===undefined ? undefined : version,
        record:fromHome?'':params.get('record') || (params.get('event') || '').replace(/^record-/,'')})
    }).then(response => {
      if (endpoint === 'ask' && [401,403,429].includes(response.status)) {
        if (response.headers.get('content-type')?.includes('application/json')) return response.json();
        if (response.status === 429) return {status:'rate_limited'};
      }
      if (endpoint === 'ask' && [408,504].includes(response.status)) return {status:'timed_out'};
      if (!response.ok) throw Error('Search unavailable');
      return response.json();
    }).finally(()=>{
      // Includes denials, retryable failures and stale results from a previous
      // selection. The account module reads the balance from the server.
      if(endpoint==='ask')document.dispatchEvent(new Event('municipal-search-settled'));
    });
  }
  async function preview(request) {
    try {
      const data = await fetchSearch('search-suggestions', request.signal);
      if (current(request) && (stage === 'pending' || stage === 'asking' ||
          (stage==='retry' && dropdown.dataset.searchState!=='access' &&
            !resultList.childElementCount && data.results.length))) renderHits(data.results);
    } catch {
      // Suggestions are optional. The full search owns the final status.
    }
  }
  async function suggestReviewed(request) {
    const exact = exactReviewed();
    if (!exact && !reviewedMenu.approximate) return;
    let rows;
    try {
      rows = exact ? [exact]
        : (await fetchSearch('search-suggestions',request.signal,'')).questions;
    } catch { return; } // Optional navigation must never own the search state.
    if (!current(request) || dropdown.hidden || activeResult >= 0 || !rows?.length ||
        !['pending','local-results','browse-results'].includes(stage)) return;
    const list = searchNode('div', '', 'municipalSearchLinks');
    list.id = 'reviewed-choices';
    list.append(searchNode('small','שאלות עם תשובה ומקור'));
    for (const row of rows) {
      const button = searchNode('button', '', 'nSearchResult');
      button.type = 'button';
      button.dataset.reviewedChoice = row.id;
      const label = [row.subject, row.historical && 'מידע היסטורי', row.date || (row.historical && 'תאריך לא ידוע')].filter(Boolean).join(' · ');
      button.append(searchNode('small',label), searchNode('strong',row.question));
      button.onclick = () => answer(request,row);
      list.append(button);
    }
    answerBox.replaceChildren(list);
    searchInput.setAttribute('aria-controls',list.id+' '+searchInput.getAttribute('aria-controls'));
  }
  async function answer(request, choice = retryChoice) {
    if (!current(request) || !['pending','retry','local-results','browse-results','unavailable'].includes(stage)) return;
    clearTimeout(reviewedTimer);
    retryChoice = null;
    const expected = choice || (stage !== 'unavailable' && exactReviewed());
    if (expected) clearTimeout(previewTimer);
    if (answerBox.querySelector('#reviewed-choices')) {
      answerBox.replaceChildren();
      searchInput.setAttribute('aria-controls',resultList.id);
    }
    stage = 'asking';
    if (fromHome) cityResults(true);
    // These are optional links, never the answer to the submitted question.
    // Start the normal search immediately and discard late or superseded links.
    if(!expected&&root.reviewedQuestions&&!projectBox.childElementCount){
      const query=queryNow(),city=searchCity();
      root.reviewedQuestions(query,city).then(section=>{
        if(section&&current(request)&&queryNow()===query&&searchCity()===city&&!projectBox.childElementCount)
          projectBox.append(section);
      }).catch(()=>{}); // A private edition may be updating. Keep the ordinary results usable.
    }
    if (moreSearch) moreSearch.hidden = true;
    setActive(-1);
    dropdown.scrollTop = 0;
    searchStatus('answering', 'מחפש תשובה במקורות… ההמתנה עשויה להימשך עד 15 שניות.', true);
    const attempt = new AbortController();
    const cancel = () => attempt.abort();
    request.signal.addEventListener('abort', cancel, {once:true});
    const deadline = performance.now() + answerTimeoutMs;
    function stillAsking() {
      if (request !== controller || attempt.signal.aborted) return false;
      if (current(request)) return true;
      // The city picker may finish initializing without an input event.
      resetSearch();
      showSearchDropdown(false);
      return false;
    }
    function retry(status) {
      retryChoice = choice;
      stage = 'retry';
      searchStatus(status, retryMessages[status]+(localHits.length?' אפשר להמשיך בתוצאות מהמאגר.':''));
      dropdown.scrollTop = 0;
    }
    // Stop the spinner at the deadline even if the browser is still reading
    // the response. A late response cannot finish a subsequent retry.
    function expire() {
      if (!stillAsking()) return;
      cancel();
      retry('timed_out');
    }
    const timer = setTimeout(expire, answerTimeoutMs);
    try {
      let data;
      // Only an explicit choice or a known exact formulation can take this route.
      // Never wait for, or act on, approximate suggestions during submission.
      if (expected) {
        data = await fetchSearch('search-suggestions', attempt.signal, expected.id, expected.version);
        if (!stillAsking()) return;
        if (data.reviewed !== expected.id || data.question !== expected.question) {
          // Only another deliberate submission may spend an ordinary search.
          stage = 'unavailable';
          searchStatus('ready','התשובה אינה זמינה עוד. חיפוש רגיל ייספר במכסת החיפושים.');
          askButton.textContent = 'חיפוש במסמכי הרשות';
          return;
        }
      } else data = await fetchSearch('ask', attempt.signal);
      clearTimeout(timer);
      if (!stillAsking()) return;
      if (performance.now() >= deadline) return expire();
      if (data.access) {
        // Keep this question editable and retryable. Only a deliberate submit
        // after sign-in or upgrade should use another search.
        stage = 'retry';
        searchStatus('access', '');
        document.dispatchEvent(new CustomEvent('municipal-access', {detail:data.access}));
        return;
      }
      if (data.map_lookup) {
        cityResults(false);
        renderHits([]);
        await showMap(request);
        return;
      }
      if (Object.hasOwn(retryMessages, data.status)) {
        if(data.results?.length&&!resultList.childElementCount)renderHits(data.results);
        return retry(data.status);
      }
      if (!['answered','insufficient_evidence'].includes(data.status)) return retry('error');
      if (data.reviewed) {
        // A selected question has its own answer, even alongside a project overview.
        projectBox.replaceChildren();
        searchInput.setAttribute('aria-controls',resultList.id);
      }
      const cited=renderAnswer(data);
      renderHits(data.results.filter(row=>!cited.has(row)));
      const sourcesOnly = data.status === 'insufficient_evidence' && data.results.some(r => r.source_only);
      // Keep cited answers and source-only evidence visible. The existing
      // local matches and uncited links remain available without a new query.
      if (sourcesOnly) answerBox.after(resultList);
      dropdown.classList.toggle('r-source-results', sourcesOnly);
      broader.hidden = !localHits.length && !(sourcesOnly
        ? resultList.querySelector('a:not([data-source-only])') : resultList.childElementCount);
      if (!broader.hidden) expandMatches(false);
      stage = 'done';
      showMatch(choice?.question || queryNow());
      if (choice && fromHome) {
        resultTitle.textContent = choice.question;
        returnHome.textContent = 'חזרה לשאלות';
      }
      const reviewedLabel = [data.historical ? 'מידע היסטורי' : 'לפי הפרסום השמור',
        data.date?.split('-').reverse().join('.') || (data.historical && 'תאריך לא ידוע'),
        !data.historical && 'ייתכנו שינויים מאז הפרסום'].filter(Boolean).join(' · ');
      searchStatus(data.status, data.reviewed ? reviewedLabel : sourcesOnly
        ? 'תוצאות חיפוש בלבד. לא נמצאה תשובה מאומתת. להלן קטעים מהמקורות.'
        : cited.size ? (projectBox.childElementCount?'':'קטעים שנבחרו אוטומטית מהמקורות') : 'לא נמצא במקורות שנשלפו מידע מספיק לתשובה.');
      if (data.warnings?.includes('pages_unavailable')) feedback.append(' חיפוש בעמודי המסמכים הושלם חלקית.');
      dropdown.scrollTop = 0;
    } catch {
      if (stillAsking()) retry('error');
    } finally {
      clearTimeout(timer);
      request.signal.removeEventListener('abort', cancel);
    }
  }
  function schedule() {
    forgetLinkedLabel();
    resetSearch();
    if (!queryNow() || composing) { showSearchDropdown(false); return; }
    showSearchDropdown(true);
    stage = 'pending';
    searchStatus('searching', 'מחפש…', true);
    const request = controller;
    if (reviewedMenu?.city === searchCity() && (reviewedMenu.approximate || exactReviewed())) {
      reviewedTimer = setTimeout(() => suggestReviewed(request), 240);
    }
    const address = numberedAddress(queryNow());
    if (localSearch) {
      const {hits, decisionOnly, browse, overview} = localSearch(queryNow(), searchCity());
      localHits = hits;
      localDecisionSearch = decisionOnly;
      // Lead with the reviewed project. Enter keeps it in view. A broader
      // document search remains an explicit, separate action.
      moreSearch.textContent=overview?'חיפוש נוסף במסמכים':'חיפוש נוסף במסמכים ובמפה';
      if(overview){
        projectBox.append(overview);
        if(localHits.length)appendLocalPage();
        stage='project';
        moreSearch.hidden=false;
        searchStatus(stage,'');
        searchInput.setAttribute('aria-controls',projectBox.id+' '+localBox.id+' '+resultList.id);
        return;
      }
      if (localHits.length || decisionOnly) {
        appendLocalPage();
        searchInput.setAttribute('aria-controls', localBox.id + ' ' + resultList.id);
        // A verified number in a decision match takes priority over address syntax.
        const lead = localHits[0];
        if (decisionOnly || lead?.exact || (!isPilotQuestion(queryNow()) && (!address || lead?.numberMatch))) {
          stage = browse ? 'browse-results' : 'local-results';
          moreSearch.hidden = false;
          searchStatus(stage, '');
          return;
        }
      }
    }
    if (address) {
      stage = 'address';
      searchStatus('address', localHits.length
        ? 'בחרו תוצאה או לחצו Enter לחיפוש במפה.'
        : 'לחצו Enter להצגת הכתובת במפה.');
      previewTimer = setTimeout(() => placeSearch?.warmAddress(addressLookupText(queryNow())), 200);
      return;
    }
    if(!localHits.length)previewTimer = setTimeout(() => preview(request), 300);
    searchStatus('ready', '');
  }
  function submitQuery() {
    if (!queryNow() || composing) return;
    if (key !== currentKey() || !stage || stage === 'selected') schedule();
    showSearchDropdown(true);
    // The search stage already accounts for numbered decision matches.
    if (exactReviewed() && ['project','address'].includes(stage)) stage = 'pending';
    if (stage === 'project') dropdown.scrollTop=0;
    else if (stage === 'address') submitAddress(controller);
    else if (stage === 'map-results' || stage === 'map-retry') {
      if (numberedAddress(queryNow())) submitAddress(controller);
      else showMap(controller);
    } else answer(controller);
  }
  searchInput.addEventListener('input', schedule);
  searchInput.addEventListener('beforeinput', () => { if (!fromHome && completedQuery !== null) clearSearch(); });
  searchInput.addEventListener('compositionstart', () => {
    composing = true;
    if (!fromHome && completedQuery !== null) clearSearch();
    else { resetSearch(); showSearchDropdown(false); }
  });
  searchInput.addEventListener('compositionend', () => { composing = false; schedule(); });
  searchInput.addEventListener('focus', () => {
    if (completedQuery !== null) return; // Closing a dialog can restore focus.
    if (queryNow()) {
      if (key !== currentKey() || !stage || stage === 'pending') schedule();
      else showSearchDropdown(true);
    }
  });
  searchInput.addEventListener('click', () => {
    if (!fromHome && completedQuery !== null && stage!=='done') clearSearch();
    else if (queryNow() && dropdown.hidden && stage === 'pending') schedule();
    else if (queryNow()) showSearchDropdown(true);
  });
  searchForm.addEventListener('submit', e => {
    e.preventDefault(); e.stopImmediatePropagation();
    submitQuery();
  }, {capture:true});
  searchInput.addEventListener('keydown', e => {
    if (e.isComposing) return;
    if (e.key === 'Escape') {
      showSearchDropdown(false); e.preventDefault();
    } else if (e.key === 'ArrowDown' || e.key === 'ArrowUp') {
      if (dropdown.hidden && (stage === 'pending' || stage === 'selected')) schedule();
      else showSearchDropdown(true);
      const size = options().length;
      if (size) {
        e.preventDefault();
        setActive(activeResult < 0 ? (e.key === 'ArrowDown' ? 0 : size-1) :
          Math.max(0,Math.min(size-1,activeResult+(e.key==='ArrowDown'?1:-1))));
      }
    } else if (e.key === 'Enter') {
      e.preventDefault();
      if (!dropdown.hidden && activeResult >= 0) options()[activeResult]?.click();
      else submitQuery();
    }
  });
  dropdown.addEventListener('click', e => {
    const link=e.target.closest('a');
    if(link && (link.target==='_blank'||e.metaKey||e.ctrlKey||e.shiftKey||e.altKey)){
      if(link.target==='_blank')link.focus({preventScroll:true});
      return;
    }
    if(link || e.target.closest('.protocolPlaceOptions button'))showSearchDropdown(false);
  });
  for (const type of ['pointerdown','focusin']) document.addEventListener(type, event => {
    // WebKit can focus the header when pressing a result, before its click.
    if (type === 'focusin' && event.target === header) return;
    // A document can also be opened from suggestions before submission.
    const dialog = event.target.closest('dialog[open]');
    if (dialog && (stage==='done' || dialog.id==='archive-viewer')) return;
    if (!searchForm.contains(event.target) && !previousShortcut.contains(event.target)) showSearchDropdown(false);
  });
  function clearSearch() { fromHome=false; forgetLinkedLabel(); searchInput.value = ''; resetSearch(); showSearchDropdown(false); }
  citySelect.addEventListener('change', clearSearch);
  document.getElementById('narrative-reset').addEventListener('click', clearSearch);
  resetSearch();

  // Group the rendered connection rows under their existing heading. Moving
  // the original nodes preserves every connection and its click handler.
  const related = document.getElementById('narrative-related');
  function collapseRelatedConnections() {
    relatedObserver.disconnect();
    const first = related.querySelector(':scope > .nConnectionRow');
    const heading = first?.previousElementSibling;
    if (heading?.tagName === 'H3') {
      const content = [];
      for (let node = first; node && node.tagName !== 'H3'; node = node.nextElementSibling) content.push(node);
      const disclosure = document.createElement('details');
      disclosure.className = 'layoutRelatedConnections';
      const summary = document.createElement('summary');
      const count = document.createElement('span');
      count.className = 'layoutRelatedCount';
      count.textContent = related.querySelectorAll('.nConnectionRow').length;
      count.setAttribute('aria-hidden', 'true');
      heading.before(disclosure);
      summary.append(heading, count);
      disclosure.append(summary, ...content);
    }
    relatedObserver.observe(related, {childList: true});
  }
  const relatedObserver = new MutationObserver(collapseRelatedConnections);
  collapseRelatedConnections();

  const questions = document.createElement('details');
  questions.className = 'layoutQuestions';
  const questionSummary = searchNode('summary', 'שאלות לדוגמא');
  const questionMenu = searchNode('div', '', 'layoutQuestionMenu');
  const questionList = searchNode('ul', '', 'layoutQuestionList');
  questionList.setAttribute('aria-label', 'שאלות לדוגמא');
  questionMenu.append(questionList);
  questions.append(questionSummary, questionMenu);
  questions.hidden = true;
  header.insertBefore(questions, document.getElementById('narrative-reset'));
  // A municipality with no published examples still supports free questions.
  const emptyQuestions = document.createElement('details');
  emptyQuestions.className = 'layoutQuestions layoutEmptyQuestions';
  const emptyMenu = searchNode('div', '', 'layoutQuestionMenu');
  const emptyHelp = searchNode('p');
  const askHere = searchNode('button', '', 'layoutQuestion');
  askHere.type = 'button';
  emptyMenu.append(emptyHelp, askHere);
  emptyQuestions.append(searchNode('summary','שאלות'), emptyMenu);
  questions.after(emptyQuestions);
  emptyQuestions.addEventListener('toggle', () => {
    if (!emptyQuestions.open) return;
    emptyHelp.textContent = citySelect.value ? 'אין שאלות לדוגמה לרשות זו.' : 'בחרו רשות כדי לראות את השאלות שלה.';
    askHere.textContent = citySelect.value ? 'כתיבת שאלה בחיפוש' : 'בחירת רשות';
  });
  askHere.addEventListener('click', () => {
    emptyQuestions.open = false;
    (citySelect.value ? searchInput : citySelect).focus({preventScroll:true});
  });
  function placeCompactSections() {
    const focus = document.activeElement;
    const compact = compactLayout.matches && root.dataset.hasCity === 'true';
    if (!compact && drawer.matches(':popover-open')) drawer.hidePopover();
    // Keep the questions at their original header position. Moving only the
    // two side panels leaves the map iframe and its selected layers intact.
    for (const {section, home} of sidePanels) {
      if (compact && section.parentElement !== drawerBody) drawerBody.append(section);
      else if (!compact && section.parentElement === drawerBody) {
        section.hidden = false;
        home.after(section);
      }
    }
    if (focus !== document.body && focus !== document.activeElement) focus?.focus({preventScroll:true});
    updateSectionShortcut();
  }
  compactLayout.addEventListener('change', placeCompactSections);
  new MutationObserver(placeCompactSections).observe(root, {attributes:true, attributeFilter:['data-has-city']});
  placeCompactSections();
  document.addEventListener('pointerdown', event => {
    if (!emptyQuestions.contains(event.target) && !event.target.closest('.r-questions,.r-mobile-questions')) emptyQuestions.open = false;
    if (!questions.contains(event.target) && !event.target.closest('#question-answer-dialog[open]')) questions.open = false;
  });
  document.addEventListener('keydown', event => {
    if (event.key === 'Escape' && emptyQuestions.open) {
      emptyQuestions.open = false;
      emptyQuestions.querySelector('summary').focus({preventScroll:true});
    }
    if (event.key === 'Escape' && questions.open) {
      questions.open = false;
      questions.querySelector('summary').focus();
    }
  });

  let questionMenuKey = '';
  function showSavedQuestions() {
    if (root.dataset.loaded !== 'true') return;
    const collection = JSON.parse(document.getElementById('decision-collection').textContent);
    const research = collection?.context_research;
    const citizen = collection?.citizen_questions?.length ? collection.citizen_questions : null;
    let saved = [...(citizen || [])];
    // Reuse source-reviewed questions verbatim. The two questions already in
    // both collections appear once; matching wording never creates a link.
    for (const q of research?.questions || []) {
      if (!saved.some(x => x.municipality_id === q.municipality_id && x.question_he === q.question_he))
        saved.push({...q, route: research.case_routes?.[q.case_id]});
    }
    const cityId = document.getElementById('narrative-municipality').value;
    saved = saved.filter(q => q.municipality_id === cityId);
    const featured = collection.resident_city_questions?.[cityId] || [];
    const featuredText = new Set(featured.map(q => q.question_he));
    saved = saved.filter(q => !featuredText.has(q.question_he));
    const items = [...featured, ...saved];
    const reviewedScope = collection.resident_question_research?.cities.includes(cityId);
    const signature = q => [q.id, q.question_he, q.answer_entry, q.record_ids, q.source_record_ids, q.route?.record, q.primary_record_id, q.resident_route_kind];
    const menuKey = JSON.stringify([cityId, Boolean(research), items.map(signature)]);
    if (menuKey === questionMenuKey) return;
    questionMenuKey = menuKey;
    const cityRecords = new Set(collection.episodes.filter(r => r.municipality_id === cityId).map(r => r.id));
    const prefix = location.pathname.replace(/\/(?:ui\/)?ask\/?$/, '');
    function questionRow(question) {
      // Use the published order, even when a question covers several decisions.
      const ids = question.record_ids?.length ? question.record_ids : question.source_record_ids || [];
      const choices = [...new Set([...ids, question.route?.record, question.primary_record_id].filter(id => cityRecords.has(id)))];
      const record = reviewedScope && choices.includes(question.primary_record_id) ? question.primary_record_id : choices[0];
      const control = searchNode(record ? 'a' : 'button', question.question_he, 'layoutQuestion');
      control.dataset.questionId = question.id;
      control.dataset.municipalityId = cityId;
      control.dataset.guidanceId = question.answer_entry || (record ? 'record:' + record : question.id);
      if (reviewedScope) {
        control.dataset.recordChoices = JSON.stringify(choices);
        if (question.resident_route_kind) control.dataset.residentRouteKind = question.resident_route_kind;
      }
      control.setAttribute('aria-haspopup', 'dialog');
      control.setAttribute('aria-controls', 'question-answer-dialog');
      if (record) {
        control.dataset.recordId = record;
        // Opening a new tab or leaving a filter must also open the same answer.
        const params = new URLSearchParams({municipality:cityId, research:research ? '1' : '0',
          view:'records', record, answer:question.id, search_label:question.question_he});
        control.href = prefix + '/ask?' + params;
      } else {
        control.type = 'button';
        const card = collection.research_intelligence?.cards?.find(c => c.id === question.intelligence_card_id);
        if (card?.graph_href) control.dataset.sourceHref = card.graph_href;
      }
      const row = document.createElement('li');
      row.append(control);
      return row;
    }
    questions.open = false;
    questions.dataset.municipalityId = cityId;
    questionList.replaceChildren(...items.map(questionRow));
    questions.hidden = items.length === 0;
  }

  // City selection re-renders the original page without reloading it. Keep the
  // question menu tied to that selection, including empty municipalities.
  document.getElementById('narrative-municipality').addEventListener('change', () => queueMicrotask(showSavedQuestions));
  new MutationObserver(showSavedQuestions).observe(document.getElementById('narrative-intro'), {childList: true});

  // The research page loads its existing collection asynchronously. Observe
  // only readiness, never replace or modify that collection or its renderer.
  function collectionReady() {
    showSavedQuestions();
    if (stage) return;
    const id = new URLSearchParams(location.search).get('citizen_question');
    if (id) {
      const collection = JSON.parse(document.getElementById('decision-collection').textContent);
      const question = collection?.citizen_questions?.find(q => q.id === id && q.municipality_id === citySelect.value)
        || collection?.context_research?.questions?.find(q => q.id === id && q.municipality_id === citySelect.value);
      if (question) { selectMatch(question.question_he); return; }
    }
    if (linkedLabel) selectMatch(linkedLabel);
  }
  window.addEventListener('municipal-search-route', ({detail:{query, fromSearch}}) => {
    const route = new URLSearchParams(location.search);
    fromHome=false;
    linkedLabel = route.get('search_label');
    searchInput.value = route.get('q') || '';
    resetSearch();
    showSearchDropdown(false);
    collectionReady();
    syncDecisionSource();
    if (query.has('search_place')) root.readerMap?.();
    if (!fromSearch || query.has('answer') || query.has('search_place')) return;
    if (query.has('record')) {
      root.revealDecisionCard?.(query.get('record'));
      requestAnimationFrame(() => panel.scrollIntoView({block:'nearest'}));
    } else if ((query.has('topic') || query.has('q')) && !compactLayout.matches &&
        discoveryToggle.getAttribute('aria-expanded') === 'false') {
      discoveryToggle.click();
    }
  });
  if (root.dataset.loaded === 'true') collectionReady();
  else {
    const ready = new MutationObserver(() => {
      if (root.dataset.loaded === 'true') {
        ready.disconnect();
        collectionReady();
      }
    });
    ready.observe(root, {attributes: true, attributeFilter: ['data-loaded']});
  }

  // Reflow the existing timeline buttons, preserving their event listeners,
  // source order, IDs, and selection behavior.
  const area = document.getElementById('narrative-timeline');
  let pendingDecisionReveal, revealFrame;
  function revealDecisionCard(id) {
    pendingDecisionReveal = id;
    cancelAnimationFrame(revealFrame);
    revealFrame = requestAnimationFrame(() => {
      const card = discovery.querySelector(`.nStoryChoice[data-item-kind="record"][data-item-id="${CSS.escape(id)}"][aria-pressed="true"]`);
      if (card && discoveryToggle.getAttribute('aria-expanded') === 'false') return;
      pendingDecisionReveal = null;
      if (!card?.getClientRects().length) return;
      if (compactLayout.matches) return;
      // Keep a linked selection visible within the list without moving the page.
      const viewport = discovery.getBoundingClientRect();
      const bounds = card.getBoundingClientRect();
      if (bounds.top < viewport.top || bounds.bottom > viewport.bottom) {
        discovery.scrollTop += bounds.top - viewport.top - (discovery.clientHeight - bounds.height) / 2;
      }
    });
  }
  root.revealDecisionCard = revealDecisionCard;
  area.addEventListener('click', event => {
    const card = event.target.closest('button.nTimelineEvent');
    if (card) revealDecisionCard(card.dataset.episodeId);
  });
  discoveryToggle.addEventListener('click', () => {
    if (pendingDecisionReveal) revealDecisionCard(pendingDecisionReveal);
  });
  const timelineHeader = panel.querySelector('.timelineHeader');
  // Retain the source renderer's metadata nodes without the old disclosure.
  // The citizen-guidance adapter now owns this position in the header.
  const timelineMetadata = document.createElement('div');
  timelineMetadata.id = 'layout-timeline-metadata'; timelineMetadata.hidden = true;
  timelineMetadata.append(document.getElementById('timeline-story-summary'), document.getElementById('timeline-note'));
  timelineHeader.after(timelineMetadata);
  timelineHeader.append(document.getElementById('narrative-timeline-modes'));

  const strip = document.createElement('div');
  strip.className = 'layoutTimelineStrip';
  const timelineArrow = (direction, label) => {
    const button = document.createElement('button');
    button.type = 'button';
    button.className = 'layoutTimelineArrow';
    button.dataset.direction = direction;
    button.setAttribute('aria-label', label);
    button.setAttribute('aria-controls', area.id);
    button.setAttribute('aria-disabled', 'true');
    button.title = label;
    button.hidden = true;
    return button;
  };
  const previous = timelineArrow('previous', 'הצגת החלטות קודמות');
  const nextArrow = timelineArrow('next', 'הצגת החלטות נוספות');
  area.before(strip);
  strip.append(previous, area, nextArrow);
  const status = document.createElement('span');
  status.className = 'layoutTimelineStatus';
  status.setAttribute('role', 'status');
  strip.after(status);

  let cards = [], firstVisible = 0, visibleLimit = 1, activeId = '', scope = '', scheduled = false;
  let timelineCollection;
  function describeTimeline() {
    const modes = document.getElementById('narrative-timeline-modes');
    const select = modes.querySelector('select');
    // The unified page chooses matters and research branches in the side
    // panel. Keep the renderer's binding without a second timeline selector.
    const single = location.pathname.startsWith('/municipalities/') || !select || select.options.length <= 1;
    modes.hidden = single;
    modes.inert = single;
    modes.setAttribute('aria-hidden', String(single));
    if (!timelineCollection) timelineCollection = JSON.parse(document.getElementById('decision-collection').textContent);
    // Research fetches its collection after the first resize callback. Keep
    // the existing heading until data arrives and the timeline renders again.
    if (!timelineCollection) return;
    const key = select?.value || '';
    const he = timelineCollection.hebrew_presentation || {};
    const label = key.startsWith('history:') ? he.stories?.[key.slice(8)]?.label :
      key.startsWith('record:') ? he.records?.[key.slice(7)]?.subject : null;
    const fallback = select?.selectedOptions[0]?.textContent.split(' · ')[0] || '';
    const decision=key.startsWith('record:')?timelineCollection.resident_decision_context?.[key.slice(7)]:null;
    const singleDecision = new URL(location.href).searchParams.get('timeline') === 'single';
    const heading = singleDecision ? 'ההחלטה שנבחרה' :
      decision ? (decision.links.length ? 'החלטות קשורות' : 'ההחלטה שנבחרה') : 'החלטות ודיונים';
    document.getElementById('timeline-title').textContent = heading + ((label || fallback) ? ' · ' + (label || fallback) : '');
  }
  const observer = new MutationObserver(scheduleTimeline);
  const observeTimeline = () => {
    // Pages have a fixed capacity. Recompute when records or modes change,
    // never in response to the height of the cards we just rendered.
    observer.observe(area, {
      childList: true, subtree: true, attributes: true, attributeFilter: ['class','data-scope']
    });
    observer.observe(panel, {attributes:true, attributeFilter:['class']});
  };

  function layoutTimeline() {
    scheduled = false;
    describeTimeline();
    // Disconnect while adding copied date labels so our own DOM additions do
    // not create a render loop. Never rebuild the original record buttons.
    observer.disconnect();
    const next = [...area.querySelectorAll('.nTimelineEvent')];
    const nextScope = area.dataset.scope || '';
    const changed = nextScope !== scope || next.length !== cards.length ||
      next.some((card, i) => card.dataset.eventId !== cards[i].dataset.eventId);
    const wasActiveVisible = activeId && cards.slice(firstVisible, firstVisible + visibleLimit)
      .some(card => card.dataset.eventId === activeId);
    cards = next;
    scope = nextScope;
    // Multiple timeline items share the centre's available space. Keep the
    // original selected decision text readable in the left panel as well.
    root.classList.toggle('layoutMultipleDecisions', cards.length > 1);
    for (const card of cards) {
      if (!card.querySelector('.layoutEventDate')) {
        const date = document.createElement('span');
        date.className = 'layoutEventDate';
        date.textContent = card.closest('.nTimelineChapter')?.querySelector('h3')?.textContent || '';
        date.title = date.textContent;
        if (card.tagName === 'BUTTON') date.setAttribute('aria-hidden', 'true');
        card.prepend(date);
      }
      if (!card.querySelector('.layoutEventMeta')) {
        const meta = document.createElement('div');
        meta.className = 'layoutEventMeta';
        card.prepend(meta);
        // Put date and outcome on one row where they fit. Narrow cards wrap
        // naturally, while a single wide card gives that space to its text.
        meta.append(card.querySelector('.layoutEventDate'));
        const outcome = card.querySelector('small');
        if (outcome) meta.append(outcome);
      }
    }
    // Full-width reading rows keep page boundaries stable at every width.
    const compact = panel.classList.contains('pt-installed') && scope.startsWith('record:') && cards.length > 1;
    const columns = 1, rows = 5;
    const capacity = columns * rows;
    const selected = cards.findIndex(card => card.classList.contains('active'));
    const selectedId = selected >= 0 ? cards[selected].dataset.eventId : '';
    if (changed) firstVisible = Math.max(0, selected);
    else if (selected >= 0 && (selectedId !== activeId || (capacity !== visibleLimit && wasActiveVisible))) {
      firstVisible = selected;
    }
    visibleLimit = capacity;
    activeId = selectedId;
    // Align each view to a full group. The last group can be shorter, so
    // forwarding to the end and going back never repeats or skips decisions.
    const lastStart = Math.floor(Math.max(0, cards.length - 1) / capacity) * capacity;
    firstVisible = Math.max(0, Math.min(Math.floor(firstVisible / capacity) * capacity, lastStart));
    const start = firstVisible, end = Math.min(cards.length, start + capacity);
    strip.classList.toggle('layoutCompactDecisions', compact);
    strip.classList.remove('layoutPairedDecisions');
    strip.classList.toggle('hasTimelineArrows', lastStart > 0);
    previous.hidden = nextArrow.hidden = lastStart === 0;
    previous.setAttribute('aria-disabled', String(start === 0));
    nextArrow.setAttribute('aria-disabled', String(start === lastStart));
    cards.forEach((card, i) => {
      const hidden = i < start || i >= end;
      if (card.hidden !== hidden) card.hidden = hidden;
    });
    area.style.setProperty('--timeline-columns', columns);
    area.style.setProperty('--timeline-rows', rows);
    area.scrollLeft = 0;
    area.scrollTop = 0;
    const message = cards.length ? `מוצגות החלטות ${start + 1} עד ${end} מתוך ${cards.length}` : 'אין פריטים בציר הזמן';
    status.classList.toggle('isEmpty', cards.length === 0);
    if (status.textContent !== message) status.textContent = message;
    observeTimeline();
  }
  function scheduleTimeline() {
    if (!scheduled) {
      scheduled = true;
      requestAnimationFrame(layoutTimeline);
    }
  }
  for (const [button, step] of [[previous, -1], [nextArrow, 1]]) {
    button.addEventListener('click', () => {
      if (button.getAttribute('aria-disabled') === 'true') return;
      firstVisible += step * visibleLimit;
      layoutTimeline();
      panel.scrollIntoView({block:'start'});
      cards[firstVisible]?.focus({preventScroll:true});
    });
  }
  observeTimeline();
  scheduleTimeline();

  // Phone layouts stack the secondary panels below the primary workspace.
  // Its available height depends on the toolbar, never on sidebar widths.
  new ResizeObserver(() => {
    const bounds = header.getBoundingClientRect();
    root.style.setProperty('--toolbar-height', bounds.height + 'px');
    // Both suggestion lists open below the controls, even if a search wraps.
    header.style.setProperty('--search-to-header-end', Math.max(0, bounds.bottom - searchForm.getBoundingClientRect().bottom) + 'px');
  }).observe(header);

  // Pointer events inside the cross-origin map do not reach this document.
  // Treat focus entering it like an outside click on the page's dropdowns.
  window.addEventListener('blur', () => requestAnimationFrame(() => {
    if (document.activeElement === mapFrame) {
      showSearchDropdown(false);
      questions.open = false;
    }
  }));
})();
