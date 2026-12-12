/* Runs inside the original renderer. Document filters are independent of the
   topic-filtered decision list. Existing Hebrew text and labels stay intact. */
  const documentFilters = {
    q: params.get('document_q') || '',
    from: validDate(params.get('document_from') || params.get('from')),
    to: validDate(params.get('document_to') || params.get('to')),
    outcome: params.get('outcome') || ''
  };
  // Date controls now belong to source browsing, including older date links.
  state.from = ''; state.to = '';
  const decisionOutcomeLabel = record => he.statuses[record.procedural_status] || 'לא צוין';
  if (!data.episodes.some(e => decisionOutcomeLabel(e) === documentFilters.outcome)) documentFilters.outcome = '';
  let documentCity = null, documentCandidates = [], documentLimit = 8;
  let sourceBrowser, sourceResults, sourceInput, sourceFrom, sourceTo, sourceTimer;
  function saveDocumentFilters() {
    const url = new URL(location.href);
    for (const [key, value] of Object.entries({document_q: documentFilters.q, document_from: documentFilters.from,
      document_to: documentFilters.to, outcome: documentFilters.outcome})) {
      if (value) url.searchParams.set(key, value); else url.searchParams.delete(key);
    }
    history.replaceState(null, '', url);
  }
  function createDocumentBrowser() {
    if (sourceBrowser) return;
    sourceBrowser = el('section', null, 'layoutDocumentBrowser'); sourceBrowser.id = 'municipal-source-browser';
    const form = el('form'), label = el('label', 'חיפוש במסמכי המקור של ההחלטות');
    sourceInput = el('input'); sourceInput.type = 'search'; sourceInput.id = 'municipal-document-search';
    sourceInput.placeholder = 'נושא, מקום, אדם או מספר החלטה'; sourceInput.autocomplete = 'off'; label.htmlFor = sourceInput.id;
    const dates = el('details', null, 'layoutDocumentDates'); dates.append(el('summary', 'סינון לפי מועד הישיבה'));
    for (const [field, text] of [['from', 'מתאריך'], ['to', 'עד תאריך']]) {
      const row = el('label', text), input = el('input'); input.type = 'date'; input.id = 'municipal-document-' + field;
      row.htmlFor = input.id; row.append(input); dates.append(row);
      if (field === 'from') sourceFrom = input; else sourceTo = input;
      input.addEventListener('change', () => {documentFilters[field] = input.value; documentLimit = 8; updateDocumentBrowser();});
    }
    form.append(label, sourceInput, dates);
    const clear = button('ניקוי סינון המסמכים', () => {
      clearTimeout(sourceTimer); Object.assign(documentFilters, {q: '', from: '', to: '', outcome: ''}); documentLimit = 8; updateDocumentBrowser();
    });
    clear.id = 'municipal-document-clear';
    sourceResults = el('div', null, 'layoutDocumentResults'); sourceResults.id = 'municipal-document-results'; sourceResults.setAttribute('aria-live', 'polite');
    sourceBrowser.append(form, $('narrative-modes'), clear,
      el('small', 'החיפוש מתייחס לרישומים ולקטעי המקור שנבדקו. מסמך עשוי לכלול כמה תוצאות החלטה.', 'layoutDocumentHelp'), sourceResults);
    $('narrative-context').after(sourceBrowser);
    const search = () => {clearTimeout(sourceTimer); documentFilters.q = sourceInput.value.trim(); documentLimit = 8; updateDocumentBrowser();};
    form.addEventListener('submit', event => {event.preventDefault(); search();});
    sourceInput.addEventListener('input', event => {clearTimeout(sourceTimer); if (!event.isComposing) sourceTimer = setTimeout(search, 180);});
    sourceInput.addEventListener('compositionend', search);
  }
  function renderSourceDocuments() {
    createDocumentBrowser();
    if (documentCity !== null && documentCity !== state.city) {
      clearTimeout(sourceTimer); Object.assign(documentFilters, {q: '', from: '', to: '', outcome: ''}); documentLimit = 8;
    }
    documentCity = state.city;
    sourceInput.value = documentFilters.q; sourceFrom.value = documentFilters.from; sourceTo.value = documentFilters.to;
    sourceFrom.closest('details').open = Boolean(documentFilters.from || documentFilters.to);
    const words = normalize(documentFilters.q).split(/\s+/).filter(Boolean);
    // Query and outcome must match the same reviewed record; unrelated agenda
    // items in a document cannot qualify each other.
    documentCandidates = cityRows().filter(e => (!documentFilters.from || e.date >= documentFilters.from) &&
      (!documentFilters.to || e.date <= documentFilters.to) && words.every(word => projection.get(e.id).includes(word)));
    const rows = documentCandidates.filter(e => !documentFilters.outcome || decisionOutcomeLabel(e) === documentFilters.outcome);
    const documents = new Map();
    for (const record of rows) {
      if (!documents.has(record.document_id)) documents.set(record.document_id, []);
      documents.get(record.document_id).push(record);
    }
    const ordered = [...documents].sort((a, b) => b[1][0].date.localeCompare(a[1][0].date) || a[0].localeCompare(b[0]));
    sourceResults.replaceChildren(el('p', `${ordered.length} מסמכי מקור · ${rows.length} רישומים תואמים`, 'layoutDocumentCount'));
    if (documentFilters.from && documentFilters.to && documentFilters.from > documentFilters.to)
      sourceResults.append(el('p', 'תאריך הסיום מוקדם מתאריך ההתחלה. יש לתקן את טווח התאריכים.', 'nMuted'));
    else if (!ordered.length) sourceResults.append(el('p', 'לא נמצאו מסמכים בסינון זה. אפשר לשנות את החיפוש או לנקות את סינון המסמכים.', 'nMuted'));
    for (const [id, records] of ordered.slice(0, documentLimit)) {
      const record = records[0], ref = record.evidence_ids.map(id => evidence.get(id)).find(e => e?.document_id === id);
      if (!ref) continue;
      const link = el('a', null, 'layoutDocumentLink'); link.href = sourceUrl(ref.id); link.target = '_blank'; link.rel = 'noopener';
      link.dataset.documentId = id; link.dataset.recordIds = records.map(e => e.id).join(' ');
      link.append(el('strong', 'מסמך מקור · ' + formatDate(record.date)), el('span', records.slice(0, 3).map(e => e.subject).join(' · ')),
        el('small', `${records.length} רישומים תואמים · פתיחת המסמך המקורי ↗`)); sourceResults.append(link);
    }
    if (ordered.length > documentLimit) sourceResults.append(button('מסמכים נוספים', () => {documentLimit += 8; renderSourceDocuments();}));
    saveDocumentFilters();
  }
  function renderDecisionOutcomes() {
    const modes = $('narrative-modes'); modes.replaceChildren();
    modes.setAttribute('aria-label', 'סינון מסמכי מקור לפי תוצאת ההחלטה'); modes.setAttribute('role', 'group');
    modes.append(el('span', 'סינון לפי תוצאת ההחלטה', 'layoutOutcomeLabel'));
    const counts = new Map();
    for (const record of documentCandidates) {const label = decisionOutcomeLabel(record); counts.set(label, (counts.get(label) || 0) + 1);}
    if (documentFilters.outcome && !counts.has(documentFilters.outcome)) counts.set(documentFilters.outcome, 0);
    for (const [value, label, count] of [['', 'הכול', documentCandidates.length], ...[...counts].map(([label, count]) => [label, label, count])]) {
      const tab = button(`${label} · ${count}`, () => {
        documentFilters.outcome = value; documentLimit = 8; updateDocumentBrowser();
      }, 'nTopicChip' + (documentFilters.outcome === value ? ' active' : ''));
      tab.dataset.outcome = value; tab.setAttribute('aria-pressed', String(documentFilters.outcome === value)); modes.append(tab);
    }
  }
  function updateDocumentBrowser() {renderSourceDocuments(); renderDecisionOutcomes();}

  // Rank by the automatic story actually displayed when this record opens.
  // Reuse its existing scope choices without inferring new links. Count distinct
  // events, including a documented earlier decision reported in a later source.
  const storyById = new Map(graph.scenarios.map(story => [story.id, story]));
  const relatedDecisionLabel = 'החלטות קשורות';
  let singleDecisionId = params.get('timeline') === 'single' && state.selected.kind === 'record' ? state.selected.id : '';
  $('rag-dashboard').applySearchRoute = (query, {push = false, fromSearch = false} = {}) => {
    const url = new URL(location.href);
    url.search = query.toString();
    url.hash = '';
    if (params.has('progress_preview')) url.searchParams.set('progress_preview', params.get('progress_preview'));
    if (url.href !== location.href) history[push ? 'pushState' : 'replaceState'](null, '', url);
    Object.assign(state, stateFromRoute(query), {from:'',to:''});
    singleDecisionId = query.get('timeline') === 'single' && state.selected.kind === 'record' ? state.selected.id : '';
    render();
    window.dispatchEvent(new CustomEvent('municipal-search-route', {detail:{query, fromSearch}}));
  };
  // The timeline shell manages Back for its embedded dashboard.
  if (window === parent) window.addEventListener('popstate', () => {
    $('rag-dashboard').applySearchRoute(new URLSearchParams(location.search));
  });
  function singleDecisionView() {
    return state.selected.kind === 'record' && state.selected.id === singleDecisionId;
  }
  $('rag-dashboard').expandRelatedTimeline = id => {
    if (!singleDecisionView() || state.selected.id !== id) return false;
    singleDecisionId = '';
    render();
    return true;
  };
  function chooseDecisionCard(card, kind, id) {
    const single = kind === 'record' && card.dataset.timelineView !== 'related';
    if (kind === 'record' && !single && timelineEntries.length > 1) {
      const position = timelineEntries.findIndex(({event}) =>
        event.source_episode_id === id && event.record_kind !== 'reported_prior_event');
      if (position >= 0) {
        activateTimeline(position);
        return;
      }
    }
    choose(kind, id, single);
  }
  $('rag-dashboard').selectQuestionDecision = id => {
    if (!inCity(episodes.get(id))) return false;
    const card = $('narrative-story-picker').querySelector(`[data-item-kind="record"][data-item-id="${CSS.escape(id)}"]`);
    const selected = timelineEntries[timelinePosition]?.event;
    if (card && selected?.id === state.focus && selected.source_episode_id === id &&
        selected.record_kind !== 'reported_prior_event') {
      focusAnswer();
    } else if (card) {
      card.click();
    } else {
      // Open a decision outside the active filter in the city's decision list.
      state.topic = '';
      state.q = '';
      choose('record', id);
    }
    $('rag-dashboard').rememberViewedItem?.(id);
    return true;
  };
  $('rag-dashboard').captureQuestionDecision = () => {
    // A question can change both the selected scope and the focused event within it.
    const previous = {...state};
    const single = singleDecisionId;
    const readingOpen = panelState.reading;
    return () => {
      if (state.city !== previous.city) return;
      if (singleDecisionId !== single || Object.keys(previous).some(key => state[key] !== previous[key])) {
        Object.assign(state, previous);
        singleDecisionId = single;
        render();
      }
      setPanel('reading', readingOpen);
    };
  };
  function decisionTimelineCard(scope, count, position) {
    const related = params.get('progress_preview') === '1' && scope.kind === 'record' && count > 1;
    const card = button('',()=>{
      if (related && state.focus === timelineEntries[position]?.event.id) return;
      activateTimeline(position,!related);
    },'nTimelineEvent');
    card.toggleAttribute('data-related-decision',related);
    return card;
  }
  $('rag-dashboard').selectTimelineEvent = eventId => {
    const position = timelineEntries.findIndex(({event}) => event.id === eventId);
    if (position < 0) return false;
    const {event} = timelineEntries[position];
    activateTimeline(position);
    $('rag-dashboard').rememberViewedItem?.(event.source_episode_id);
    $('rag-dashboard').revealDecisionCard?.(event.source_episode_id);
    return true;
  };
  function syncDecisionSelection(selectedEvent) {
    for (const {event, node} of timelineEntries) {
      node.setAttribute('aria-pressed', String(event.id === selectedEvent.id));
    }
    // The scope still owns the card order. The selected event owns the highlight.
    for (const card of $('narrative-story-picker').querySelectorAll('.nStoryChoice[data-item-kind="record"]')) {
      card.setAttribute('aria-pressed', String(card.dataset.itemId === selectedEvent.source_episode_id));
    }
  }
  function additionalVoteLabel(record) {
    // Approval already appears as the procedural badge. Keep a distinct
    // recorded outcome, for example a successful vote on a ratification.
    if (record.decision_type?.code === record.procedural_status?.replace(/^protocol:/,'')) return '';
    return record.procedural_label;
  }
  function previewEvent(eventId) {
    const active = timelineEntries.find(entry => entry.event.id === eventId)?.event;
    if (active) return active;
    const record = eventId?.startsWith('record-') && episodes.get(eventId.slice(7));
    if (inCity(record)) return eventFor(record);
  }
  $('rag-dashboard').timelineDecisionPreview = eventId => {
    const event = previewEvent(eventId);
    const record = event && episodes.get(event.source_episode_id);
    if (!inCity(record)) return null;
    const prior = event.record_kind === 'reported_prior_event';
    const viewId = sourceViewId(record.id, event);
    const view = data.item_source_passages?.views?.[viewId];
    const pages = new Map();
    // Use the same reviewed item view and fallback sources as the source button.
    if (view?.episode_id === record.id && view.passages?.length) {
      for (const passage of view.passages) {
        if (!pages.has(passage.evidence_id)) pages.set(passage.evidence_id, new Set());
        pages.get(passage.evidence_id).add(passage.page);
      }
    } else {
      for (const id of event.evidence_ids || record.evidence_ids) {
        const source = evidence.get(id);
        if (source) pages.set(id, new Set(source.physical_pages));
      }
    }
    const researchSourceUrl = (id, page) => {
      const url = new URL(sourceUrl(id, page), location.href);
      url.searchParams.set('research', '1');
      return url.href;
    };
    return {
      recordId: record.id, eventId: event.id,
      title: prior ? event.meeting_reference || record.subject : record.subject,
      text: prior ? event.text : record.summary,
      date: formatDate(event.date), label: prior ? 'שלב קודם המדווח בפרוטוקול מאוחר' : additionalVoteLabel(record),
      type: prior ? undefined : record.decision_type,
      isDecision: !prior && Boolean(record.is_protocol_decision),
      repeatsSummaryInEvidence: Boolean(view?.text_he && view.text_he.trim() === (prior ? event.text : record.summary)?.trim()),
      limitation: data.item_source_passages?.presentation_corrections?.[viewId]?.source_limitation_he,
      sources: [...pages].map(([id, numbers]) => ({
        href: researchSourceUrl(id), pages: [...numbers].map(page => ({page, href: researchSourceUrl(id, page)}))
      }))
    };
  };
  let storyCity = null, storyRecords = new Set(), decisionContextLabels = new Map();
  function decisionContextLabel(scope) {
    const events = scope.events || scope.ids.map(id => eventFor(episodes.get(id)));
    if (new Set(events.map(event => event.id)).size < 2) return 'רישום';
    // Display the saved relation kind, never infer a common matter from
    // matching words, topic ancestry, shared entities, or dates alone.
    const sameMatter = scope.kind === 'history' && ['explicit_follow_up', 'reviewed_matter'].includes(scope.item.kind);
    const dates = new Set(events.map(event => event.date).filter(Boolean));
    return sameMatter && dates.size > 1 ? 'כרונולוגיה' : relatedDecisionLabel;
  }
  function updateStoryRecords() {
    if (storyCity === state.city) return;
    storyCity = state.city;
    decisionContextLabels = new Map();
    storyRecords = new Set(cityRows().filter(record => {
      let scope;
      if (params.get('research') === '1') {
        // The research renderer uses its existing ranked scope choices. A
        // card click clears the previous scope and selects the first full one.
        scope = scopeChoices([record.id]).find(candidate => candidate.ids.includes(record.id));
      } else {
        const story = storyById.get(data.automatic_context?.record_routes?.[record.id]);
        if (story) scope = makeScope('history', story);
      }
      if (!scope || scope.item.municipality_id !== record.municipality_id) return false;
      const eventIds = scope.events ? scope.events.map(event => event.id) : scope.ids;
      const connected = new Set(eventIds).size > 1 &&
        scope.ids.every(id => episodes.get(id)?.municipality_id === record.municipality_id);
      if (connected) decisionContextLabels.set(record.id, decisionContextLabel(scope));
      return connected;
    }).map(record => record.id));
  }
  // Retain the earlier follow-up preference and recency within each group.
  const followUpRecords = new Set(graph.scenarios.filter(story => story.kind === 'explicit_follow_up' &&
    ['codex_source_reviewed', 'independent_codex_source_reviewed', 'reused_saved_research'].includes(story.review_status) &&
    new Set(story.events.map(event => event.date).filter(Boolean)).size > 1 &&
    story.events.every(event => episodes.get(event.source_episode_id)?.municipality_id === story.municipality_id)
  ).flatMap(story => story.events.map(event => event.source_episode_id)));
  function compareDecisionContext(a, b) {
    return Number(storyRecords.has(b.id)) - Number(storyRecords.has(a.id)) ||
      Number(followUpRecords.has(b.id)) - Number(followUpRecords.has(a.id));
  }
  $('rag-dashboard').timelineProtocolDecisions = eventId => {
    const event = previewEvent(eventId);
    if (!event || event.record_kind === 'reported_prior_event') return [];
    const selected = episodes.get(event.source_episode_id);
    if (!inCity(selected) || !selected.document_id) return [];
    updateStoryRecords();
    // Match both identifiers so each meeting in a bundled document keeps
    // its own list of decisions.
    return cityRows().filter(record => record.id !== selected.id && record.document_id === selected.document_id &&
      record.meeting_id === selected.meeting_id).sort(compareDecisionContext)
      .map(record => ({id: record.id, title: record.subject, isDecision: Boolean(record.is_protocol_decision)}));
  };
  let decisionBrowser, decisionHeading, decisionHint, decisionCity = null;
  function createDecisionBrowser() {
    if (decisionBrowser) return;
    const picker = $('narrative-story-picker'); picker.classList.add('layoutDecisionCards');
    decisionBrowser = el('section', null, 'layoutDecisionBrowser'); decisionBrowser.id = 'municipal-decision-browser';
    const heading = el('header'); decisionHeading = el('h3'); decisionHint = el('small'); heading.append(decisionHeading, decisionHint);
    picker.before(decisionBrowser); decisionBrowser.append(heading, picker);
  }
  function renderDecisionPicker(items) {
    createDecisionBrowser();
    updateStoryRecords();
    const isDefault = !state.topic && !state.q;
    const ordered = isDefault ? [...items].sort((a, b) => compareDecisionContext(a.item,b.item) ||
      b.item.date.localeCompare(a.item.date) || a.item.id.localeCompare(b.item.id)) : items;
    decisionHeading.textContent = isDefault ? 'החלטות בולטות' : state.topic ? 'החלטות לפי הנושא שנבחר' : 'החלטות לפי החיפוש';
    decisionHint.hidden = isDefault;
    decisionHint.textContent = isDefault ? '' : `${ordered.length} רישומים מתאימים`;
    // Render every matching card into the existing whole-panel scroll area.
    // Keep the original selection/evidence handlers.
    const limit = state.limit; state.limit = ordered.length;
    try {renderPicker(ordered);} finally {state.limit = limit;}
    for (const card of $('narrative-story-picker').querySelectorAll('.nStoryChoice')) {
      card.title = card.querySelector('strong').textContent;
      const badge = card.querySelector('.nBadge');
      const record = episodes.get(card.dataset.itemId);
      if (record?.is_protocol_decision || record?.is_protocol_item) {
        // The type describes the vote. The separate hint opens the reviewed
        // links for this item, even when the current URL shows just one decision.
        const type = record.decision_type;
        if (type) {
          badge.dataset.decisionType = type.code;
          badge.textContent = type.label_he;
          badge.title = 'סוג ההחלטה · ' + type.label_he;
          card.querySelector('small').textContent=[formatDate(record.date),additionalVoteLabel(record)].filter(Boolean).join(' · ');
        }
        const linked = (data.resident_decision_context?.[record.id]?.links || [])
          .filter(link => inCity(episodes.get(link.other))).slice(0, 9);
        card.dataset.timelineView = linked.length ? 'related' : 'single';
        if (linked.length) {
          const hint = el('span', relatedDecisionLabel + ' (' + linked.length + ')', 'nDecisionLinkHint');
          const labels = el('span', null, 'nDecisionLabels');
          badge.before(labels);
          labels.append(badge, hint);
          card.setAttribute('aria-controls', 'narrative-timeline');
        }
        if (!type) badge.remove();
        continue;
      }
      let contextLabel;
      if (isDefault && storyRecords.has(card.dataset.itemId)) {
        const selectedScope = !singleDecisionView() && state.selected.kind === 'record' && state.selected.id === card.dataset.itemId ? activeTimelineScope : null;
        contextLabel = selectedScope ? decisionContextLabel(selectedScope) : decisionContextLabels.get(card.dataset.itemId);
        badge.textContent = contextLabel;
      } else if (isDefault && followUpRecords.has(card.dataset.itemId)) {
        badge.textContent = 'המשך טיפול מתועד';
      }
      card.dataset.timelineView = contextLabel === relatedDecisionLabel ? 'related' : 'single';
    }
    // Start a different municipality at the top; selecting another card in
    // the same list must preserve the reader's scroll position.
    if (decisionCity !== state.city) $('narrative-discovery').scrollTop = 0;
    decisionCity = state.city;
  }
  $('narrative-reset').addEventListener('click', () => {clearTimeout(sourceTimer); Object.assign(documentFilters, {q: '', from: '', to: '', outcome: ''});});
