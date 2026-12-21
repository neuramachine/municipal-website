'use strict'
// Kept separate from the source drawer so opening a document never loses a preview.
window.processDesk = (() => {
  let visible = false,
    optionsData = null,
    state = null,
    preview = null,
    models = {},
    polling = false,
    serial = 0
  let target = null,
    loadId = 0,
    txn = 0,
    checkedApi = null
  const selected = new Set()
  const configKey = 'municipal.decision.configs.1',
    formKey = 'municipal.decision.form.1'
  const serviceNames = {
    local: 'Local only · No model usage',
    codex: 'Codex · Codex allowance',
    responses: 'OpenAI Responses API · API credits',
  }
  const roleNames = {
    translation: 'Translation',
    extraction: 'Decision extraction',
    review: 'Independent review',
    adjudication: 'Adjudication',
  }
  const candidate = (mode) => optionsData.candidateServices?.[mode]
  const research = () => state?.candidates || []
  const running = ['running', 'queued', 'pausing', 'stopping'],
    open = [...running, 'paused']
  const statuses = {
    queued: 'Queued',
    running: 'Running',
    paused: 'Paused',
    pausing: 'Pausing',
    stopping: 'Stopping',
    finished: 'Finished',
    review: 'Needs review',
    hold: 'On hold',
    stopped: 'Stopped',
    failed: 'Failed',
  }
  const money = (x) =>
    '$' + (x / 1e6).toLocaleString('en-US', { minimumFractionDigits: 2, maximumFractionDigits: 6 })
  const name = (id) => optionsData.cities[id]?.name || id
  const quantity = (n, noun, plural = noun + 's') => num(n) + ' ' + (n === 1 ? noun : plural)
  const cityTotal = (n) => quantity(n, 'municipality', 'municipalities')
  const ts = (t) => new Date(t * 1000).toLocaleTimeString('en-GB', { hour12: false })
  const dot = (s) =>
    pill(
      statuses[s] || prettify(s),
      ['done', 'finished'].includes(s)
        ? 'ok'
        : ['running', 'queued'].includes(s)
          ? 'blue'
          : ['paused', 'review', 'attention', 'failed', 'hold'].includes(s)
            ? 'warn'
            : '',
    )
  function saved() {
    try {
      return JSON.parse(localStorage.getItem(configKey) || '{}')
    } catch {
      return {}
    }
  }
  const defaults = () => ({
    cities: [],
    mode: 'prepare',
    gap: '',
    band: 'all',
    format: 'all',
    limit: 3,
    maxPages: 8,
    topics: '',
    exclude: '',
    start: null,
    end: null,
    undated: true,
    service: 'local',
    roles: {},
    budget: 10000000,
  })
  const roleList = (mode) =>
    mode === 'prepare'
      ? []
      : mode === 'draft'
        ? ['translation', 'extraction']
        : mode === 'translate'
          ? ['translation', 'review', 'adjudication']
          : Object.keys(roleNames)
  const providerFor = (role, service) => (['review', 'adjudication'].includes(role) ? 'codex' : service)
  const count = (b, k) => b.runs.reduce((n, r) => n + (r[k] || 0), 0)
  const statusOf = (b) =>
    b.runs.some((r) => running.includes(r.state))
      ? 'running'
      : b.runs.some((r) => r.state === 'paused')
        ? 'paused'
        : b.runs.some((r) => r.state === 'failed')
          ? 'failed'
          : b.runs.some((r) => r.state === 'review')
            ? 'review'
            : b.runs.every((r) => r.state === 'stopped')
              ? 'stopped'
              : 'finished'
  const button = (cmd, title, attrs = '', cls = '') =>
    `<button type="button" class="textButton ${cls}" data-cmd="${cmd}" ${attrs}>${title}</button>`
  const tab = () => $('#batchDialog')
  function error(e) {
    const dest = tab().open ? $('#batchModalError') : $('#batchError')
    if (dest) {
      dest.textContent = e.message || String(e)
      dest.hidden = false
      dest.scrollIntoView({ block: 'nearest' })
    } else fail(e)
  }
  function clearError() {
    for (const el of $$('#batchError,#batchModalError')) {
      el.hidden = true
      el.textContent = ''
    }
  }
  const paneKey = 'municipal.decision.page'
  let pane
  function markup() {
    const modes = Object.entries(optionsData.modes)
    const choicesFor = (hebrew) => asOptions(Object.fromEntries(modes.filter(([id]) => !!candidate(id) === hebrew)))
    return `<div id="batchError" class="notice" role="alert" hidden></div>
    <form id="runForm" autocomplete="off" novalidate hidden>
      <section class="bpanel taskOptions">
        <div id="selectedSource" hidden></div>
        <div class="taskRow">
          <label>Task<select name="mode">
            <optgroup label="Extract decisions in Hebrew">${choicesFor(true)}</optgroup>
            <optgroup label="Preparation and register">${choicesFor(false)}</optgroup>
          </select></label>
          <div class="taskHelp"><p id="modeHint"></p>
            ${button('extract', 'Extract Hebrew decisions with the API ' + icon('right'), 'id="chooseApi"')}
          </div>
          <div id="candidateOptions" hidden></div>
        </div>
        <details id="modelSection" hidden>
          <summary>Models &amp; reasoning · <span id="modelCount"></span></summary>
          <div class="subform">
            <label>Drafting service<select name="service">${asOptions(serviceNames)}</select></label>
            <div class="subform" id="modelFields"></div>
          </div>
        </details>
      </section>
      <div class="runLayout">
        <section class="bpanel" id="cityPicker">
          <div class="panelHead"><h2><span class="stepNo">1</span>Municipalities</h2><span id="selectedCount" role="status"></span></div>
          <div class="runGrid"><input id="citySearch" dir="auto" type="search" aria-label="Search municipalities" placeholder="Name or code">
            <select id="cityFilter" aria-label="Municipality filter">${asOptions({ all: 'All municipalities', selected: 'Selected only', priority: 'With priority files', active: 'Active or paused' })}</select>
          </div>
          <div class="spread">${button('all', 'Select all', 'id="selectAll"')}${button('clear', 'Clear selection', 'id="clearCities"')}</div>
          <div id="cityList" role="group" aria-label="Choose municipalities"></div>
          <details id="savedTools"><summary>Save or reuse settings</summary>
            <div class="configRow" hidden>
              <select id="configs" aria-label="Load saved settings"></select>${button('delete', 'Delete', 'id="delConfig" hidden', 'danger')}
            </div>
            <div class="runButtons">${button('save', 'Save settings')}${button('reset', 'Reset settings')}</div>
            <small>This tab remembers your setup. Named settings stay in this browser.</small>
          </details>
        </section>
        <section class="bpanel" id="documentSetup">
          <div class="panelHead"><h2><span class="stepNo">2</span>Documents</h2></div>
          <div class="documentFilters">
            <label>From year<input type="number" min="1900" max="2100" name="start" placeholder="Any"></label>
            <label>Through<input type="number" min="1900" max="2100" name="end" placeholder="Any"></label>
            <label>Topics <span>Optional</span><input dir="auto" name="topics" maxlength="500" placeholder="Comma-separated phrases"></label>
          </div>
          <details class="fold" id="typeScope">
            <summary>Coverage · <span id="typeLabel"></span></summary>
            <div class="subform">
              <label>Coverage target<select name="gap">${options('All eligible years', optionsData.archive.targets)}</select></label>
              <small id="targetCount"></small>
              <div id="legacyScope" hidden></div>
            </div>
          </details>
          <details class="fold" id="moreScope">
            <summary>File type and other filters<span id="filterCount"></span></summary>
            <div class="subform">
              <div class="runGrid">
                <label>Work priority<select name="band">${asOptions({ all: 'All priorities', priority: 'Priority protocols', new: 'New arrivals', linked: 'Linked sources', archive: 'Earlier or undated', other: 'General' })}</select></label>
                <label>File format<select name="format">${asOptions({ all: 'All formats', pdf: 'PDF', office: 'Office documents', web: 'HTML and text', image: 'Images' })}</select></label>
              </div>
              <label class="check"><input type="checkbox" name="undated" checked>Include sources without a catalogue year</label>
              <label>Exclude phrases<input dir="auto" name="exclude" maxlength="500" placeholder="None"></label>
              <small>Separate topics and exclusions with commas. Matches titles, IDs, links, topics and archive descriptions.</small>
            </div>
          </details>
            <details class="fold" id="limits"><summary>Limits · <span id="limitLabel"></span></summary>
              <div class="runGrid caps">
                <div><label for="fileLimit">Files per municipality</label><div class="numeric">
                  <input type="number" id="fileLimit" name="limit" min="1" max="10000" required>
                  <label class="check"><input type="checkbox" id="allFiles" aria-label="All matching files"> All</label>
                </div></div>
                <div><label for="pageLimit">Pages per file</label><div class="numeric">
                  <input type="number" id="pageLimit" name="maxPages" min="1" max="10000" required>
                  <label class="check"><input type="checkbox" id="allPages" aria-label="All page lengths"> All</label>
                </div></div>
              </div>
            </details>
        </section>
      </div>
      <section id="scopePreview">
        <div><div id="countMessage" role="status"></div>
          ${button('priorities', 'Include all priorities and page lengths', 'hidden')}
          ${button('retry', 'Refresh count', 'hidden')}
        </div>
        <button class="primary" id="previewRun" type="submit" disabled>Preview batch</button>
      </section>
    </form>
    <section id="workDesk" hidden>
      <h2>Current work</h2>
      <div id="batchList" class="bpanel"></div>
      <details id="workSettings"><summary>Usage &amp; settings</summary>
        <div class="bpanel usageGrid">
          <div><strong id="queueCounts"></strong><small id="workTotals"></small></div>
          <div><strong>Model usage</strong><p id="usageTotals"></p><small id="usageCost"></small></div>
          <label>Parallel municipalities<select id="workers">${asOptions(Object.fromEntries(Array.from({ length: 8 }, (_, i) => [i + 1, i + 1])))}</select><small>Shared by all batches</small></label>
        </div>
      </details>
    </section>
    <section id="resultsDesk" hidden>
      <section id="candidateHistory" class="bpanel" hidden></section>
      <section id="candidateDetail" class="bpanel" hidden></section>
      <section id="historyPanel" class="bpanel" hidden>
        <div class="panelHead"><h2>Register batches</h2>${button('register', 'Decision register ' + icon('right'))}</div>
        <div class="historySearch">
          <select id="historyBatch" aria-label="Filter by batch"></select>
          <select id="batchStatus" aria-label="Filter by status">${asOptions({ '': 'All statuses', ...statuses })}</select>
          <input id="batchSearch" type="search" dir="auto" placeholder="Find a city, status or batch #" aria-label="Search run history">
        </div>
        <div class="runButtons historyCount"><small id="historyCount" role="status"></small>${button('clearHistory', 'Show all runs')}${button('use', '', 'id="reuseMatches" hidden')}</div>
        <details id="pastCosts"><summary>Completed batch costs</summary><div id="costRows"></div></details>
        <div id="historyList"></div>
        <button type="button" data-cmd="more" hidden>Show 20 more</button>
      </section>
      <section class="bpanel" id="resultsPanel" aria-label="Results" hidden>
        <div class="panelHead">
          <h2 id="resultTitle">Results</h2>
          <div class="runButtons" id="resultActions"></div>
        </div>
        <div id="batchSummary"></div>
        <div id="resultTools"></div>
        <div id="resultFeed">Loading results…</div>
        <div id="resultPager" class="spread"></div>
      </section>
    </section>
    <div class="deskFoot"><span id="deskUpdated"></span>${button('help', 'How this works')}</div>`
  }

  // Keep the form mounted so inspecting work never changes or submits the selection.
  function switchPane(view, scroll = true) {
    pane = view
    const results = view === 'results' || view === 'detail' || view === 'candidate'
    $('#runForm').hidden = view !== 'setup'
    $('#workDesk').hidden = view !== 'work'
    $('#resultsDesk').hidden = !results
    $('#historyPanel').hidden = view !== 'results' || !state.batches.length
    $('#resultsPanel').hidden = view !== 'detail'
    $('#candidateDetail').hidden = view !== 'candidate'
    $('#candidateHistory').hidden = view !== 'results'
    if (view === 'results') paint($('#candidateHistory'), hebrewDesk.history(research(), optionsData.modes))
    if (view !== 'candidate') hebrewDesk.leave()
    $('#showSetup').setAttribute('aria-pressed', String(view === 'setup'))
    const route = results ? 'results' : 'process'
    markView(route)
    $('#title').textContent = results ? 'Results' : 'Process documents'
    history.replaceState(null, '', view === 'candidate' ? '#results' : '/#' + route)
    $('#autoBar').hidden = results
    $('#showWork').setAttribute('aria-pressed', String(view === 'work'))
    sessionStorage.setItem(paneKey, results ? 'results' : view)
    if (scroll) window.scrollTo(0, 0)
    if (view !== 'detail') {
      target = null
      loadId++
    }
    if (view === 'work') paintWork()
    if (view === 'results' && state.batches.length) historyRows()
  }
  function cities() {
    const q = $('#citySearch').value.trim().toLowerCase(),
      which = $('#cityFilter').value
    const busy = new Set(
      (state?.batches || []).flatMap((b) =>
        b.runs.filter((r) => open.includes(r.state)).map((r) => r.city),
      ),
    )
    return Object.entries(optionsData.cities).filter(
      ([k, c]) =>
        (which === 'all' ||
          (which === 'selected' && selected.has(k)) ||
          (which === 'priority' && c.priority) ||
          (which === 'active' && busy.has(k))) &&
        [k, c.name, c.he, String(c.code)].some((v) => v.toLowerCase().includes(q)),
    )
  }
  function cityCount() {
    $('#selectedCount').textContent =
      selected.size + ' of ' + Object.keys(optionsData.cities).length + ' selected'
    $('#clearCities').disabled = !selected.size
  }
  function paintCities() {
    const matches = cities()
    $('#cityList').innerHTML =
      matches
        .map(
          ([k, c]) =>
            `<label title="${num(c.pending)} pending · ${num(c.priority)} priority"><input type="checkbox" data-city="${esc(k)}" ${selected.has(k) ? 'checked' : ''}><span>${esc(c.name)}<small>${esc(c.code)} · <bdi>${esc(c.he)}</bdi></small></span></label>`,
        )
        .join('') || '<small class="nothing">No matching municipalities.</small>'
    $('#selectAll').textContent = 'Select all ' + matches.length
    $('#selectAll').disabled = !matches.length
    cityCount()
  }
  function configOptions(current = '') {
    const savedNames = Object.keys(saved())
    $('.configRow').hidden = !savedNames.length
    $('#configs').innerHTML = options(
      'Load saved settings',
      Object.fromEntries(savedNames.map((k) => [k, k])),
    )
    $('#configs').value = current
    $('#delConfig').hidden = !current
  }
  function fields() {
    return $('#runForm').elements
  }
  let remembered = {}
  function roles() {
    const r = {}
    for (const el of $$('[data-model]')) {
      const k = el.dataset.model
      r[k] = { model: el.value, effort: $('#effort-' + k).value, provider: el.dataset.provider }
    }
    return r
  }
  function spec() {
    const f = fields(),
      date = (k) => (f[k].value ? Number(f[k].value) : null)
    return {
      cities: [...selected].sort(),
      mode: f.mode.value,
      ...(f.apiFirst?.checked ? { apiFirst: true } : {}),
      service: f.service.value,
      band: f.band.value,
      gap: f.gap.value,
      ...legacyScope,
      format: f.format.value,
      topics: f.topics.value.trim(),
      exclude: f.exclude.value.trim(),
      start: date('start'),
      end: date('end'),
      undated: f.undated.checked,
      limit: f.limit.disabled ? 0 : Number(f.limit.value),
      maxPages: f.maxPages.disabled ? 0 : Number(f.maxPages.value),
      budget: Math.round(Number($('#budget')?.value || 10) * 1000000),
      roles: roles(),
    }
  }
  let previewTimer,
    legacyScope = {}
  function filterLabels(s) {
    const f = fields()
    return [
      s.band !== 'all' && f.band.selectedOptions[0].textContent,
      s.format !== 'all' && f.format.selectedOptions[0].textContent,
      (s.start || s.end) &&
        `${s.start || 'Any'} – ${s.end || 'Any'}${s.undated && !s.gap ? ' and undated' : ''}`,
      !s.undated && !s.gap && 'Dated only',
      s.topics && 'Include “' + s.topics + '”',
      s.exclude && 'Exclude “' + s.exclude + '”',
      s.archiveRole,
      s.family,
    ].filter(Boolean)
  }
  function showScope(s) {
    const { counts } = optionsData.archive
    const old = Object.values(legacyScope).filter(Boolean)
    const legacy = $('#legacyScope')
    legacy.hidden = !old.length
    legacy.innerHTML = old.length
      ? `<small>Saved filters · ${esc(old.join(' · '))}. A coverage target replaces these filters.</small>${button('clearLegacy', 'Clear old filters')}`
      : ''
    $('#targetCount').textContent = [
      s.gap &&
        (counts[s.gap]
          ? quantity(counts[s.gap], 'source') + ' across all municipalities and stages.'
          : 'No sources have this target. Choose All eligible years to include unassigned sources.'),
      info.last_sync.coverage_warning,
    ]
      .filter(Boolean)
      .join(' ')
    fields().undated.closest('label').hidden = !!s.gap
    $('#typeLabel').textContent = s.gap || s.archiveRole || s.family ? targetLabel(s) : 'All eligible years'
    const filters = filterLabels({ ...s, start: null, end: null, topics: '' })
    $('#filterCount').textContent = filters.length ? ' · ' + filters.join(' · ') : ''
    $('#limitLabel').textContent = [
      fields().limit.disabled ? 'All matches' : quantity(s.limit, 'file') + ' per municipality',
      fields().maxPages.disabled ? 'All page lengths' : quantity(s.maxPages, 'page') + ' per file',
    ].join(' · ')
    if (candidate(s.mode)) {
      $('#modelCount').textContent = 'GPT-6.2 Sol · Low' + (s.service === 'responses' ? ' · ' + money(s.budget) : '')
      return
    }
    const picks = [
      ...new Set(
        Object.values(s.roles)
          .map((r) => r.model)
          .filter(Boolean),
      ),
    ]
    $('#modelCount').textContent =
      s.service === 'responses'
        ? 'API · ' + money(s.budget) + ' limit'
        : 'Codex' +
          (picks.length > 1
            ? ' · ' + quantity(picks.length, 'model')
            : models[picks[0]]
              ? ' · ' + models[picks[0]].label
              : '')
  }
  function refreshPreview() {
    clearTimeout(previewTimer)
    const id = ++serial
    preview = null
    $('#previewRun').disabled = true
    const msg = $('#countMessage'),
      retry = $('[data-cmd=retry]'),
      wide = $('[data-cmd=priorities]')
    retry.hidden = wide.hidden = true
    const s = spec()
    showScope(s)
    if (!selected.size) {
      msg.textContent = singleSource ? 'This municipality is unavailable.' : 'Choose at least one municipality to preview the files.'
      return
    }
    if (Object.values(s.roles).some((r) => r.provider === 'codex' && !models[r.model])) {
      msg.textContent = $('#discovery')?.textContent.includes('Loading')
        ? 'Loading Codex models…'
        : 'Check Codex access in Models & reasoning.'
      return
    }
    const invalid = $('#runForm :invalid')
    if (invalid || (s.start && s.end && s.start > s.end)) {
      const label = invalid?.getAttribute('aria-label') || invalid?.labels?.[0]?.textContent
      msg.textContent = invalid
        ? 'Check ' + (label || 'settings') + '. ' + invalid.validationMessage
        : 'From year must be no later than Through year.'
      return
    }
    if (/sk-[A-Za-z0-9_-]{15,}/.test(JSON.stringify(s))) {
      msg.textContent = 'Remove private keys from public filters.'
      return
    }
    msg.textContent = 'Counting matching files…'
    // Only the latest valid form can enable start. A slow reply must not revive an old scope.
    previewTimer = setTimeout(async () => {
      try {
        const p = await api('batch-preview', { spec: s }, true)
        if (id !== serial || !visible) return
        const cities = p.cities.filter((c) => c.selected).length
        const busy = p.cities.filter((c) => c.busy).length
        const skipped = [
          busy && cityTotal(busy) + ' busy',
          p.excluded?.length && quantity(p.excluded.length, 'source') + ' excluded',
          p.supervised && quantity(p.supervised, 'file') + ' need manual review',
        ].filter(Boolean)
        if (!p.total) {
          msg.innerHTML =
            '<b>No eligible files</b><small>' +
            esc(
              skipped.join(' · ') ||
                (s.gap && !optionsData.archive.counts[s.gap]
                  ? 'Try a different coverage target.'
                  : singleSource ? 'This source is unavailable for extraction.' : 'Check the selected stage, limits and filters.'),
            ) +
            '</small>'
          if (p.excluded?.length) msg.innerHTML += hebrewDesk.exclusions(p.excluded)
          if (
            !singleSource && (!s.gap || optionsData.archive.counts[s.gap]) &&
            busy < s.cities.length &&
            (s.maxPages || s.band !== 'all')
          ) {
            wide.hidden = false
            wide.textContent =
              s.band === 'all'
                ? 'Remove page limit'
                : s.maxPages
                  ? 'Include all priorities and page lengths'
                  : 'Include all priorities'
          }
          return
        }
        // The topic filter can also match references in other documents. Never offer a substitute.
        if (singleSource) {
          const matches = p.cities.flatMap(c => c.sample)
          if (p.total !== 1 || matches.length !== 1 || matches[0].key !== singleSource.key ||
              matches[0].doc !== singleSource.doc) {
            msg.textContent = 'This original is unavailable. No other document will be selected.'
            if (p.excluded?.length) msg.innerHTML += hebrewDesk.exclusions(p.excluded)
            return
          }
        }
        const cost = Math.max(
          p.minimum || 0,
          ...Object.values(s.roles)
            .filter((r) => r.provider === 'responses')
            .map((r) => optionsData.api[r.model].reserve),
        )
        if (s.service === 'responses' && s.budget < cost) {
          msg.textContent =
            'Increase the API limit to at least ' +
            money(Math.ceil(cost / 10000) * 10000) +
            ' for one call.'
          return
        }
        preview = { p, s }
        msg.innerHTML = `<b>${quantity(p.total, 'file')} · ${quantity(p.pages, 'page')}${candidate(s.mode) ? '' : ' estimated'}${cities > 1 ? ' · ' + cityTotal(cities) : ''}</b>${skipped.length ? '<small>' + esc(skipped.join(' · ')) + '</small>' : ''}`
        if (candidate(s.mode)) msg.innerHTML += '<small>' +
          (s.service === 'responses' ? 'Estimate ' + hebrewDesk.usd(p.estimateNano) + ' · Limit ' + money(s.budget) : 'Codex allowance only') + '</small>'
        $('#previewRun').disabled = false
      } catch (e) {
        if (id !== serial || !visible) return
        msg.textContent = e.message
        retry.hidden = false
      }
    }, 320)
  }
  // Same Keychain entry as Collection Desk. The two loopback ports have
  // separate browser storage, so the desktop launcher pairs this origin once.
  const refKey = 'desk-mac-key-v1'
  let pairing = location.hash.match(/^#link-key=([A-Za-z0-9_-]{43})$/)?.[1]
  if (pairing) history.replaceState(null, '', '#process')
  let displayedRef
  function keyField(id) {
    return `<div class="projectKey">
      <label>Project API key<input type="password" autocomplete="off" id="${id}"></label>
      <small class="keyStatus"></small>${button('unlinkKey', 'Disconnect this browser', 'hidden')}
    </div>`
  }
  function showKeys() {
    const ref = localStorage.getItem(refKey)
    displayedRef = ref
    for (const el of $$('.projectKey')) {
      const input = el.querySelector('input')
      input.disabled = !!ref
      input.value = ''
      input.placeholder = ref ? 'Collection Desk · Mac Keychain' : 'sk-…'
      el.querySelector('small').textContent = ref
        ? 'Uses the shared key. Disconnecting leaves it in Keychain.'
        : 'Use a key once or link the saved Collection Desk key with the desktop launcher.'
      el.querySelector('button').hidden = !ref
    }
  }
  function credential(id) {
    const field = $(id)
    const ref = localStorage.getItem(refKey)
    if (field.disabled !== !!ref || ref !== displayedRef) {
      showKeys()
      throw Error('Saved key changed. Check the key and confirm again.')
    }
    return ref ? { tabRef: ref } : { key: field.value.trim() }
  }
  function reviewBatch() {
    if (!preview || JSON.stringify(spec()) !== JSON.stringify(preview.s)) return refreshPreview()
    const { p, s } = preview
    const using = s.service !== 'local',
      paid = s.service === 'responses'
    const count = p.cities.filter((c) => c.selected).length
    const names = p.cities.filter((c) => c.selected).map((c) => name(c.city))
    const filters = singleSource ? [] : filterLabels(s)
    const startLabel = singleSource ? 'Start extraction' : 'Start batch (' + num(p.total) + ')'
    dialog(
      singleSource ? 'Review extraction' : 'Review batch',
      `<div class="reviewBody">
      <div><h3>${esc(optionsData.modes[s.mode])}</h3>
        <p>${esc(names.length <= 3 ? names.join(', ') : cityTotal(count))} · ${singleSource ? `<bdi>${esc(singleSource.title)}</bdi>` : esc(targetLabel(s))}</p>
        ${singleSource ? `<small>${esc(singleSource.doc)}</small>` : `<small>${s.limit ? 'Up to ' + quantity(s.limit, 'file') + ' per municipality' : 'All matches'} · ${s.maxPages ? 'Up to ' + quantity(s.maxPages, 'page') + ' per file' : 'No page limit'}</small>`}
        ${filters.length ? `<small>${esc(filters.join(' · '))}</small>` : ''}
      </div>
      <div class="numbers">
        <div><strong>${num(p.total)}</strong>${p.total === 1 ? 'File' : 'Files'} to process</div>
        <div><strong>${num(p.pages)}</strong>${candidate(s.mode) ? 'Original' : 'Est.'} ${p.pages === 1 ? 'page' : 'pages'}</div>
        ${candidate(s.mode) && paid
          ? `<div><strong>${hebrewDesk.usd(p.estimateNano)}</strong>Estimated API spend</div>`
          : `<div><strong>${num(p.eligible)}</strong>Eligible files</div>`}
      </div>
      ${candidate(s.mode) ? hebrewDesk.preview(s, p) : ''}
      ${p.apiFirst ? '<p>Source reference → Responses API → Direct Codex → Blinded evaluation</p>' :
        s.mode === 'hebrew_pair' && p.total === 1 ? '<p>Source reference → Direct Codex → Responses API → Blinded evaluation</p>' : ''}
      <details class="previewCities"><summary>${singleSource ? 'Inspect original' : 'Included files by municipality'}</summary>
        <small>${candidate(s.mode) ? 'All selected originals with physical page counts.' : 'Up to three examples per municipality.'}</small>
        ${p.cities
          .map(
            (
              c,
            ) => `<div><b>${esc(name(c.city))}</b> · ${c.busy ? 'Busy, skipped' : c.selected ? num(c.selected) + ' of ' + num(c.available) : 'No matches'}
          ${c.sample.map((x) => button('source', '<bdi>' + esc(x.title) + '</bdi>' + (candidate(s.mode) ? ' · <bdi dir="ltr">' + x.physical + ' pp · ' + esc(x.doc) + '</bdi>' : ''), 'data-key="' + esc(x.key) + '"')).join('')}</div>`,
          )
          .join('')}
      </details>
      ${count < s.cities.length ? `<p class="notice">${cityTotal(s.cities.length - count)} excluded. Check the file list for busy municipalities or empty selections.</p>` : ''}
      ${p.supervised ? `<small>Excluded for manual review · ${quantity(p.supervised, 'file')}</small>` : ''}
      ${
        candidate(s.mode) ? '' : using
          ? `<div class="modelSummary"><b>${esc(serviceNames[s.service])}</b>
        ${Object.entries(s.roles)
          .map(
            ([k, r]) =>
              `<small>${roleNames[k]} · ${esc(r.model)} · ${esc(r.effort)}${r.provider === 'responses' ? ' · ' + money(optionsData.api[r.model].reserve) + ' reserved per call' : paid ? ' · Codex' : ''}</small>`,
          )
          .join('')}</div>`
          : '<p>Pages will be prepared locally. No model calls or decision extraction.</p>'
      }
      ${
        paid
          ? `<div>${keyField('apiKey')}
        ${candidate(s.mode) ? '' : `<small>The ${money(s.budget)} limit covers all selected municipalities. Reservations are estimates. A file can require multiple calls.</small>`}</div>
        <label class="check"><input type="checkbox" id="chargeOK">I authorize API charges${candidate(s.mode) ? ' and token counting (provider storage off)' : ''} for this batch.</label>`
          : ''
      }
      ${using ? '<label class="check"><input type="checkbox" id="modelsOK">I authorize sending these municipal pages and text to the listed services for the selected model steps.</label>' : ''}
      <div class="runButtons confirmRow">${button('dismiss', 'Cancel')}<button class="primary" id="startBatch" type="button" data-cmd="start">${icon('process')} ${startLabel}</button></div>
    </div>`,
      'review',
    )
    if (paid) showKeys()
  }
  function targetLabel(s) {
    return s.gap
      ? optionsData.archive.targets[s.gap]
      : s.archiveRole || s.family
        ? 'Older archive filters'
        : 'All eligible years'
  }
  function changed() {
    refreshPreview()
    clearError()
    if (singleSource) return
    const raw = JSON.stringify(spec())
    // A temporarily blank numeric field must never turn into "all" after reload.
    if (!$('#runForm :invalid') && !/sk-[A-Za-z0-9_-]{15,}/.test(raw)) sessionStorage.setItem(formKey, raw)
  }
  function renderModelFields(prefs = {}, budget = 10000000) {
    const f = fields(),
      service = f.service.value,
      mode = f.mode.value
    $('#chooseApi').hidden = mode !== 'prepare'
    $('#candidateOptions').hidden = candidate(mode) !== 'responses'
    f.service.closest('label').hidden = Boolean(candidate(mode))
    if (candidate(mode)) {
      f.service.value = candidate(mode)
      const paid = f.service.value === 'responses'
      $('#modelSection').hidden = true
      $('#modelFields').replaceChildren()
      $('#modeHint').textContent = hebrewDesk.hint(mode)
      $('#candidateOptions').innerHTML =
        (paid ? `<label>Spending limit (USD)<input id="budget" type="number" min="0.01" max="100000" step="0.01" required value="${(budget || 10000000) / 1000000}"></label>` : '') +
        (mode === 'hebrew_pair' ? '<label class="check"><input name="apiFirst" type="checkbox">Run API first</label>' : '')
      return
    }
    $('#candidateOptions').replaceChildren()
    const needsCodex = service === 'codex' || ['translate', 'full'].includes(mode)
    const local = service === 'local'
    const hints = {
      prepare: 'Prepares pages locally for free. No decisions are extracted.',
      draft: 'One translation or extraction draft per file, pending review.',
      translate: 'Translate all pages and independently check the translation.',
      full: 'Translate, extract and independently review decisions.',
    }
    $('#modeHint').textContent = hints[mode]
    $('#modelSection').hidden = local
    f.service.querySelector('option[value="local"]').hidden = !local
    let html = ''
    if (needsCodex)
      html += `<div class="spread">${button('discover', 'Refresh Codex models')}<small id="discovery" role="status">${Object.keys(models).length ? Object.keys(models).length + ' available models' : 'Loading available models…'}</small></div>`
    if (needsCodex && service === 'responses')
      html +=
        '<small>API models draft the text. Independent review and adjudication use your Codex sign-in.</small>'
    for (const role of roleList(mode)) {
      const provider = providerFor(role, service)
      const choices =
        provider === 'codex'
          ? Object.fromEntries(Object.entries(models).map(([m, x]) => [m, x.label]))
          : Object.fromEntries((checkedApi || Object.keys(optionsData.api)).map((m) => [m, m]))
      const savedRole = prefs[role]?.provider === provider ? prefs[role] : remembered[provider + role]
      if (savedRole?.model && !choices[savedRole.model] && provider === 'codex')
        choices[savedRole.model] = savedRole.model + ' · check access'
      html += `<div class="roleRow"><div>${roleNames[role]}${service === 'responses' ? '<small>' + (provider === 'responses' ? 'API' : 'Codex') + '</small>' : ''}</div>
 <select aria-label="${roleNames[role]} model" data-provider="${provider}" data-model="${role}" required>${Object.keys(choices).length ? asOptions(choices) : '<option value="">Check access</option>'}</select>
 <select aria-label="${roleNames[role]} reasoning" required id="effort-${role}"></select></div>`
    }
    if (service === 'responses')
      html += `<label>Batch limit (USD)<input id="budget" type="number" min="0.01" max="100000" step="0.01" required value="${budget / 1000000}"></label>
    <small>Shared across all selected municipalities. The desk reserves an allowance per request and replaces it with reported usage. Estimates cannot enforce the provider’s invoice.</small>
    <details><summary>Check API access</summary>${keyField('lookupKey')}
    ${button('lookup', 'Check API models')}<small>${checkedApi ? 'Available · ' + esc(checkedApi.join(', ')) : 'Optional. You can also confirm API access in the batch preview.'}</small></details>`
    $('#modelFields').innerHTML = html
    if (service === 'responses') showKeys()
    for (const el of $$('[data-model]')) {
      const provider = el.dataset.provider,
        k = el.dataset.model
      const prior = prefs[k]?.provider === provider ? prefs[k] : remembered[provider + k]
      const pick = prior?.model || (provider === 'codex' ? 'gpt-6-luna' : 'gpt-5.4-mini')
      if ([...el.options].some((x) => x.value === pick)) el.value = pick
      effort(el, prior?.effort)
    }
    if (needsCodex && !Object.keys(models).length) discover().catch(error)
  }
  function effort(el, preferred) {
    const k = el.dataset.model,
      m = el.value
    const list =
      el.dataset.provider === 'codex'
        ? models[m]?.efforts || (preferred ? [preferred] : [])
        : optionsData.efforts
    const sel = $('#effort-' + k)
    sel.innerHTML = asOptions(Object.fromEntries(list.map((x) => [x, prettify(x)])))
    const pick = preferred || (['review', 'adjudication'].includes(k) ? 'high' : 'low')
    if (list.includes(pick)) sel.value = pick
  }
  function capControl(el, unlimited, fallback) {
    if (unlimited && !el.disabled) el.dataset.limit = el.value
    el.disabled = unlimited
    el.value = unlimited ? '' : el.dataset.limit || fallback
  }
  // A single-document preview is temporary. Keep the user's regular batch settings separate.
  let singleSource = null, nextPane = null
  function savedSetup() {
    try {
      return JSON.parse(sessionStorage.getItem(formKey)) || defaults()
    } catch {
      return defaults()
    }
  }
  function navigate(page, source = null) {
    if (!state) {
      nextPane = { page, source }
      return
    }
    if (source) {
      restore({
        ...defaults(),
        mode: 'hebrew_api',
        service: 'responses',
        cities: [source.city],
        topics: source.doc,
        limit: 1,
        maxPages: 0,
        budget: savedSetup().budget,
      }, source)
    } else if (singleSource && page === 'setup') restore(savedSetup())
    switchPane(page)
  }
  function restore(s, source = null) {
    singleSource = source
    $('#selectedSource').hidden = !source
    $('#selectedSource').innerHTML = source ? `<div><small>${esc(name(source.city))} · ${esc(source.doc)}</small>
      <h2 dir="auto">${esc(source.title)}</h2></div>${button('batchSetup', 'Choose other files')}` : ''
    $('#runForm .runLayout').hidden = !!source
    fields().mode.closest('label').hidden = !!source
    $('#previewRun').textContent = source ? 'Preview extraction' : 'Preview batch'
    legacyScope =
      s.archiveRole || s.family ? { archiveRole: s.archiveRole || '', family: s.family || '' } : {}
    selected.clear()
    for (const k of s.cities) if (optionsData.cities[k]) selected.add(k)
    const f = fields()
    for (const key of ['mode', 'service', 'band', 'format', 'topics', 'exclude', 'start', 'end', 'gap']) {
      f[key].value = s[key] ?? ''
    }
    f.undated.checked = s.undated
    f.limit.dataset.limit = s.limit || 3
    f.maxPages.dataset.limit = s.maxPages || 8
    f.limit.disabled = f.maxPages.disabled = true
    $('#allFiles').checked = !s.limit
    $('#allPages').checked = !s.maxPages
    capControl(f.limit, !s.limit, 3)
    capControl(f.maxPages, !s.maxPages, 8)
    $('#moreScope').open = false
    $('#modelSection').open = false
    $('#typeScope').open = $('#limits').open = false
    $('#citySearch').value = ''
    $('#cityFilter').value = 'all'
    paintCities()
    renderModelFields(s.roles, s.budget)
    if (f.apiFirst) f.apiFirst.checked = !!s.apiFirst
    refreshPreview()
  }

  function dialog(title, inside, kind = 'form') {
    const modal = tab()
    modal.dataset.kind = kind
    modal.innerHTML = `<div class="spread batchHead"><h2 id="batchDialogTitle">${esc(title)}</h2><button type="button" aria-label="Close" data-cmd="dismiss">${icon('close')}</button></div><div id="batchModalError" role="alert" class="notice" hidden></div><div class="resultBody">${inside}</div>`
    if (!modal.open) modal.showModal()
    modal.scrollTop = 0
  }
  const ongoing = (b) => b.runs.some((r) => open.includes(r.state))
  function controls(b, r) {
    const attrs = `data-id="${b.id}"` + (r ? ` data-run="${r.id}"` : '')
    const rows = r ? [r] : b.runs
    return [
      rows.some((x) => ['queued', 'running'].includes(x.state)) && button('pause', 'Pause', attrs),
      rows.some((x) => x.state === 'paused') && button('resume', 'Resume', attrs),
      rows.some((x) => ['queued', 'running', 'pausing', 'paused'].includes(x.state)) &&
        button('stop', 'Stop', attrs, 'danger'),
    ]
      .filter(Boolean)
      .join('')
  }
  function reuse(b, runs = b.runs) {
    return button(
      'use',
      runs.length === b.runs.length ? 'Use settings' : 'Use settings for ' + cityTotal(runs.length),
      `data-id="${b.id}" data-matches="${esc(runs.map((r) => r.city).join(','))}"`,
    )
  }
  function place(b) {
    return b.runs.length === 1 ? name(b.runs[0].city) : cityTotal(b.runs.length)
  }
  const unresolvedLabel = (n) => quantity(n, 'unresolved agenda item')
  function progress(b) {
    const total = count(b, 'total'),
      done = count(b, 'done')
    const closed = done + count(b, 'attention') + count(b, 'failed') + count(b, 'stopped')
    const notes = ['attention', 'failed', 'stopped']
      .filter((k) => count(b, k))
      .map((k) => num(count(b, k)) + ' ' + (k === 'attention' ? 'need review' : k))
    if (count(b, 'unresolved')) notes.push(unresolvedLabel(count(b, 'unresolved')))
    if (count(b, 'supporting')) notes.push(quantity(count(b, 'supporting'), 'supporting document'))
    return `<div class="progressText"><b>${num(done)} of ${num(total)} finished</b>${notes.length ? ' · ' + notes.join(' · ') : ''}</div>
      <progress aria-label="Files processed or closed" max="${total}" value="${closed}"></progress>`
  }
  function runCounts(runs) {
    return open
      .map((k) => {
        const n = runs.filter((r) => r.state === k).length
        return n ? num(n) + ' ' + k : ''
      })
      .filter(Boolean)
      .join(' · ')
  }

  // Reconcile changing summaries without collapsing an operator's open rows.
  function paintRows(el, html) {
    const expanded = new Set([...el.querySelectorAll('details[open]')].map((d) => d.id))
    paint(el, html)
    for (const d of el.querySelectorAll('details')) if (expanded.has(d.id)) d.open = true
  }
  function paintWork() {
    const active = state.batches.filter(ongoing)
    paintRows(
      $('#batchList'),
      hebrewDesk.work(research(), optionsData.modes) + active
        .map((b) => {
          const current = b.runs.find((r) => r.current)
          const paused = !b.runs.some((r) => ['queued', 'running'].includes(r.state))
          const action = !paused ? 'pause' : b.runs.some((r) => r.state === 'paused') ? 'resume' : ''
          const hint = current
            ? [name(current.city), info.stages_map[current.task], current.current]
                .filter(Boolean)
                .join(' · ')
            : b.runs.find((r) => r.note && open.includes(r.state))?.note
          const attrs = `data-id="${b.id}"`
          return `<article class="workCard">
        <div class="workLine">
          <div class="workTitle"><h3>${esc(optionsData.modes[b.spec.mode])}</h3>${pill(runCounts(b.runs), paused ? 'warn' : 'blue')}
            <small>${esc(place(b))} · #${b.id}</small></div>
          <div class="workSteps">${num(count(b, 'done'))} of ${num(count(b, 'total'))} finished · ${quantity(count(b, 'outcomes'), 'decision')}
            <small dir="auto">${esc(hint || targetLabel(b.spec))}</small>
          </div>
          ${action ? `<button data-cmd="${action}" ${attrs}>${prettify(action)}</button>` : ''}
        </div>
        <div class="runButtons workActions">${button('openBatch', 'View results', attrs)}${button('activity', 'Activity', attrs)}</div>
        <details id="work-${b.id}"><summary>Details</summary>
          <small>${stamp(b.started)} · ${esc(targetLabel(b.spec))} · ${esc(serviceNames[b.spec.service])}</small>
          ${progress(b)}
          ${b.spec.service === 'responses' ? `<small>${money(b.budget - b.used - b.reserved)} left of ${money(b.budget)}</small>` : ''}
          <div class="runButtons">${b.runs.length > 1 ? button('cities', 'Municipalities', attrs) : ''}${reuse(b)}
          ${b.spec.service === 'responses' ? button('budget', 'Edit batch budget', attrs) : ''}
          ${!paused && b.runs.some((r) => r.state === 'paused') ? button('resume', 'Resume paused', attrs) : ''}
          ${b.runs.some((r) => ['queued', 'running', 'paused', 'pausing'].includes(r.state)) ? button('stop', 'Stop', attrs, 'danger') : ''}</div>
        </details>
      </article>`
        })
        .join('') ||
        `<div class="nothing">No work in progress. ${button('resultsPane', 'View previous results')}</div>`,
    )
    const total = (key) => state.batches.reduce((v, b) => v + (b[key] || 0), 0)
    $('#workTotals').textContent = 'Register workflows · ' + quantity(state.batches.length, 'batch', 'batches')
    $('#usageTotals').textContent =
      `${quantity(total('calls'), 'call')} · ${num(total('input'))} input + ${num(total('output'))} output tokens`
    $('#usageCost').textContent =
      `API estimate ${money(total('used'))} · ${money(total('reserved'))} reserved or unconfirmed`
  }

  let historyLimit = 20
  function historyRows() {
    const batches = $('#historyBatch')
    const value = batches.value
    paint(
      batches,
      '<option value="">All batches</option>' +
        state.batches.map((b) => `<option value="${b.id}">#${b.id} · ${esc(place(b))}</option>`).join(''),
    )
    batches.value = value
    const q = $('#batchSearch').value.trim().toLowerCase(),
      status = $('#batchStatus').value
    const matches = state.batches
      .filter((b) => !value || String(b.id) === value)
      .flatMap((b) => b.runs.map((r) => ({ b, r })))
      .filter(
        ({ b, r }) =>
          (!status || status === r.state) &&
          (!q ||
            [
              name(r.city),
              optionsData.cities[r.city]?.he,
              optionsData.cities[r.city]?.code,
              '#' + b.id,
              statuses[r.state],
            ]
              .join(' ')
              .toLowerCase()
              .includes(q)),
      )
    $('#historyCount').textContent =
      `${num(Math.min(historyLimit, matches.length))} of ${quantity(matches.length, 'run')}`
    $('[data-cmd=clearHistory]').hidden = !value && !status && !q
    const reuseBtn = $('#reuseMatches')
    reuseBtn.hidden = !value || !matches.length
    if (!reuseBtn.hidden) {
      reuseBtn.dataset.id = value
      reuseBtn.dataset.matches = matches.map(({ r }) => r.city).join(',')
      reuseBtn.textContent = 'Use settings for ' + cityTotal(matches.length)
    }
    const completed = state.batches.filter((b) => !ongoing(b) && (!value || value === String(b.id)))
    $('#pastCosts').hidden = !completed.length
    if (completed.length)
      paint(
        $('#costRows'),
        completed
          .map(
            (b) =>
              `<small>#${b.id} · ${esc(place(b))} · ${quantity(b.calls || 0, 'call')} · API estimate ${money(b.used)} · ${money(b.reserved)} reserved or unconfirmed</small>`,
          )
          .join(''),
      )
    paintRows(
      $('#historyList'),
      matches
        .slice(0, historyLimit)
        .map(({ b, r }) => {
          const attrs = `data-id="${b.id}" data-run="${r.id}"`
          const notes = [
            r.attention && num(r.attention) + ' need review',
            r.failed && num(r.failed) + ' failed',
            r.stopped && num(r.stopped) + ' stopped',
            r.unresolved && unresolvedLabel(r.unresolved),
            r.supporting && quantity(r.supporting, 'supporting document'),
          ].filter(Boolean)
          return `<article class="runCard">
        <div><h3>${esc(name(r.city))}</h3>${button('openBatch', esc(optionsData.modes[b.spec.mode]), `data-id="${b.id}" title="View entire batch"`)}
          <small>#${r.id} · Batch #${b.id} · ${stamp(b.started)}</small></div>
        <div><div class="runButtons">${dot(r.state)}<span>${num(r.done)} of ${num(r.total)} finished${notes.length ? ' · ' + notes.join(' · ') : ''}</span></div>
          <details id="run-${r.id}"><summary>Details</summary>
            <small>${esc(targetLabel(b.spec))} · ${esc(serviceNames[b.spec.service])}</small>
            <small dir="auto">${esc(r.current || r.note)}</small>
            <div class="runButtons">${button('activity', 'Activity', attrs)}${reuse(b, [r])}${controls(b, r)}</div>
          </details>
        </div>
        <div class="runButtons runLinks">${b.spec.mode === 'full' || r.outcomes ? button('decisions', 'Decisions (' + num(r.outcomes) + ')', attrs) : ''}${button('results', 'Documents', attrs)}</div>
      </article>`
        })
        .join('') || '<p class="nothing">No matching runs.</p>',
    )
    $('[data-cmd=more]').hidden = matches.length <= historyLimit
  }
  function paintStatus() {
    const runs = state.batches.flatMap((b) => b.runs)
    const status = runCounts(runs)
    const n = [...runs, ...research()].filter((r) => open.includes(r.state)).length
    const pending = info.groups.Review.reduce((sum, k) => sum + (info.stages[k] || 0), 0)
    $('#liveCount').textContent = n ? ' (' + num(n) + ')' : ''
    $('#reviewCount').textContent = pending ? ' (' + num(pending) + ')' : ''
    $('#queueCounts').textContent = status || 'No active register jobs'
    if (!info.watch.error) $('#connection').textContent = status.split(' · ')[0] || 'Local database'
    $('#pauseAll').hidden = ![...runs, ...research()].some((r) => ['queued', 'running'].includes(r.state))
    if (document.activeElement !== $('#workers')) $('#workers').value = state.workers
    $('#deskUpdated').textContent = 'Local database · Updated ' + ts(state.checked)
  }

  function reviewQueue() {
    dialog(
      'Awaiting review',
      `<div class="runGrid">
      <select id="reviewGroup" aria-label="Queue">${asOptions({ Review: 'Awaiting review', 'On hold': 'On hold', issues: 'With open issues' })}</select>
      <select id="reviewCity" aria-label="Municipality">${options('All municipalities', info.cities)}</select>
    </div>
    <div id="reviewRows"></div><div class="spread" id="reviewPages"></div>`,
      'reviewQueue',
    )
    $('#reviewCity').onchange = $('#reviewGroup').onchange = () => reviewPage(0).catch(error)
    return reviewPage(0)
  }
  async function reviewPage(offset) {
    const request = ++readerId
    const group = $('#reviewGroup').value
    const issues = group === 'issues'
    const label = $('#reviewGroup').selectedOptions[0].textContent
    $('#batchDialogTitle').textContent = label
    $('#reviewRows').textContent = 'Loading documents…'
    $('#reviewPages').replaceChildren()
    const { rows, total, limit } = await api('list', {
      view: 'queue',
      city: $('#reviewCity').value,
      offset,
      ...(issues ? { only: 'issues' } : { group }),
    })
    if (request !== readerId || !tab().open) return
    $('#batchDialogTitle').textContent = label + ' (' + num(total) + ')'
    $('#reviewRows').innerHTML =
      rows
        .map(
          (r) => `<article class="runHistory">
      <small>${esc(name(r.city))} · ${esc(info.stages_map[r.stage])}${r.gaps ? ' · ' + quantity(r.gaps, 'open issue') : ''}</small>
      ${button(issues ? 'gaps' : 'source', esc(r.title || r.doc), `data-key="${esc(r.key)}" dir="auto"`)}
    </article>`,
        )
        .join('') || '<p class="nothing">No documents in this queue.</p>'
    if (total > limit)
      $('#reviewPages').innerHTML =
        button('reviewPage', 'Previous', `data-offset="${offset - limit}" ${!offset ? 'disabled' : ''}`) +
        `<small>${num(offset + 1)}–${num(offset + rows.length)} of ${num(total)}</small>` +
        button(
          'reviewPage',
          'Next',
          `data-offset="${offset + limit}" ${offset + limit >= total ? 'disabled' : ''}`,
        )
    tab().scrollTop = 0
  }
  function help() {
    dialog(
      'How this works',
      `<div class="subform">
      <div><h3>New batch</h3><p>Choose Hebrew decisions for extraction, or Prepare pages for local preparation. Select municipalities, then preview the files and costs. For one original, open it in Documents and choose Extract decisions.</p></div>
      <div><h3>Activity</h3><p>See active and paused batches. Pause finishes the current step. Stop keeps saved results. Set the number of parallel municipalities under Usage &amp; settings.</p></div>
      <div><h3>Results</h3><p>Open a batch for Hebrew decisions, supporting pages and costs. Register holds reviewed decisions from the separate register workflow.</p></div>
      <div><h3>Review queue</h3><p>Inspect sources awaiting checks or adjudication, documents on hold and open issues. Opening a source leaves its review status unchanged.</p></div>
    </div>`,
    )
  }

  function decisionRow(r, showSummary = false) {
    return `<button type="button" class="decisionRow" data-cmd="decision" data-key="${esc(r.key)}" data-record="${esc(r.id)}">
      <span class="decisionInfo"><span class="decisionMeta">${esc(name(r.city))} · ${esc(r.day || 'Undated')}${r.legacy ? ' · Prior research' : ''}</span>
      <b dir="auto">${esc(r.label)}</b>${showSummary && r.body ? '<span class="outcomeText" dir="auto">' + esc(r.body) + '</span>' : ''}</span>
      ${pill(prettify(r.code), r.code === 'approved' ? 'ok' : 'blue')}${icon('right')}
    </button>`
  }
  // Preserve keyboard focus, expanded details and text selection between polls.
  const lastHTML = new WeakMap()
  function paint(el, html) {
    if (lastHTML.get(el) === html) return
    lastHTML.set(el, html)
    el.innerHTML = html
  }
  function summary(b, run) {
    const r = run && b.runs.find((x) => x.id === run)
    const records = r ? [r] : b.runs
    const active = records.filter((x) => x.current)
    const notes = [
      ...new Set(
        records
          .filter((x) => x.note && (open.includes(x.state) || ['failed', 'review'].includes(x.state)))
          .map((x) => x.note),
      ),
    ]
    const paid = b.spec.service === 'responses'
    const service = serviceNames[b.spec.service]
    const modelList = Object.entries(b.spec.roles)
      .map(([k, v]) => `<small>${roleNames[k]} · ${esc(v.model)} · ${esc(v.effort)}</small>`)
      .join('')
    const title = `Batch #${b.id} · ${r ? name(r.city) : place(b)}`
    if ($('#resultTitle').textContent !== title) $('#resultTitle').textContent = title
    const expanded = $('#batchInfo')?.open
    paint(
      $('#batchSummary'),
      `<div class="spread">
        <div class="runButtons">${dot(r ? r.state : statusOf(b))}${r ? button('cities', 'All municipalities', 'data-id="' + b.id + '"') : ''}
        <small>${esc(optionsData.modes[b.spec.mode])}</small></div>
        <div class="runButtons">${controls(b, r)}${reuse(b, records)}</div>
      </div>
      ${progress({ runs: records })}
      ${active.length ? `<small class="currentTask">${esc(active.map((x) => name(x.city) + ' · ' + info.stages_map[x.task] + ' · ' + x.current).join(' / '))}</small>` : ''}
      ${notes.length ? '<p class="notice">' + notes.map(esc).join('<br>') + '</p>' : ''}
      ${paid ? `<div class="spread"><strong>${money(b.budget - b.used - b.reserved)} left of ${money(b.budget)}</strong>${ongoing(b) ? button('budget', 'Edit batch budget', 'data-id="' + b.id + '"') : ''}</div>` : ''}
      <details id="batchInfo"><summary>Batch details · ${stamp(b.started)}</summary>
        <small>${esc(targetLabel(b.spec))} · ${esc(service)}</small>
        ${modelList}
        ${b.calls ? `<small>${num(b.calls)} calls · ${num(b.input)} input + ${num(b.output)} output tokens reported</small>` : ''}
        ${paid ? `<small>${money(b.used)} estimated spend · ${money(b.reserved)} reserved or unconfirmed</small>` : ''}
      </details>`,
    )
    $('#batchInfo').open = !!expanded
    const tabs = { results: 'Documents', activity: 'Activity' }
    if (!r && b.runs.length > 1) tabs.cities = 'Municipalities'
    if (b.spec.mode === 'full' || count(b, 'outcomes')) {
      const outcomes = r ? r.outcomes : count(b, 'outcomes')
      const names = { decisions: 'Decisions (' + num(outcomes) + ')', ...tabs }
      paintTabs(names, b.id, run)
    } else paintTabs(tabs, b.id, run)
  }
  function paintTabs(sections, id, run) {
    paint(
      $('#batchTabs'),
      Object.entries(sections)
        .map(([k, label]) =>
          button(
            k,
            label,
            `data-id="${id}" data-run="${run || ''}" aria-pressed="${target.section === k}"`,
          ),
        )
        .join(''),
    )
  }
  const criteriaDefault = () => ({ search: '', filter: '' })
  let criteria = criteriaDefault()
  function selectBatch(b, run = null, section = null) {
    switchPane('detail', pane !== 'detail')
    $('#resultActions').innerHTML = button('resultsPane', 'All results')
    target = {
      id: b.id,
      run,
      section: section || (b.spec.mode === 'full' ? 'decisions' : 'results'),
      offset: 0,
    }
    criteria = criteriaDefault()
    $('#resultFeed').scrollTop = 0
    $('#resultFeed').textContent = 'Loading results…'
    lastHTML.delete($('#resultFeed'))
    $('#resultPager').innerHTML = ''
    const files = target.section === 'results'
    $('#resultTools').innerHTML = `<div id="batchTabs" role="group" aria-label="View batch results"></div>
      ${
        target.section === 'cities'
          ? ''
          : `<form id="findResult">
      <input type="search" id="resultSearch" aria-label="Search results" dir="auto" placeholder="${target.section === 'decisions' ? 'Search decisions' : 'Title or ID'}">
      ${files ? `<select aria-label="Result filter" id="resultFilter">${asOptions({ '': 'All files', outcomes: 'With decisions', gaps: 'Open issues', attention: 'Needs review', failed: 'Failed', done: 'Finished', queued: 'Queued', running: 'Running', stopped: 'Stopped' })}</select>` : ''}
      <button type="submit" aria-label="Search" title="Search">${icon('search')}</button></form>`
      }`
    const form = $('#findResult')
    if (form) {
      form.onsubmit = (e) => {
        e.preventDefault()
        criteria = { search: $('#resultSearch').value, filter: $('#resultFilter')?.value || '' }
        inspect(0).catch(error)
      }
      $('#resultSearch').oninput = (e) => {
        if (!e.target.value) form.requestSubmit()
      }
      if (files) $('#resultFilter').onchange = () => form.requestSubmit()
    }
    summary(b, run)
    return inspect(0)
  }
  function resultRow(r, logs) {
    const attrs = 'data-key="' + esc(r.key) + '"'
    if (logs)
      return `<article class="runHistory">
      <div class="spread"><b>${esc(info.stages_map[r.stage])} · ${ts(r.started)}</b>${dot(r.state)}</div>
      <small>${esc(name(r.city))} · ${esc(r.model || 'Local preparation')} ${esc(r.effort)}${r.input !== null ? ' · ' + num(r.input) + ' input · ' + num(r.output) + ' output tokens' : ''}${r.charge ? ' · ' + money(r.charge) + (r.input === null ? ' reserved' : ' estimated') : ''}</small>
      ${button('source', esc(r.title), attrs + ' dir="auto"')}<p>${esc(r.note)}</p></article>`
    const pages = r.physical || r.indexed
    const held = r.blocker || r.current === 'hold'
    return `<article class="runHistory">
      <div class="spread"><small>${esc(name(r.city))} · ${esc(r.format.toUpperCase())} ${pages ? ' · ' + quantity(pages, 'page') : ''}</small>${dot(held ? 'hold' : r.state)}</div>
      <button class="sourceLink" type="button" data-cmd="source" ${attrs} dir="auto">${esc(r.title)}</button>
      <small title="${esc(r.path)}">${esc(r.doc)} · ${esc(info.stages_map[held ? 'hold' : r.stage])}</small>
      ${r.blocker ? `<p class="notice">On hold · ${esc(r.blocker)}</p>` : r.note ? `<p>${esc(r.note)}</p>` : ''}
      ${r.unresolved ? `<p class="notice">${unresolvedLabel(r.unresolved)} · See Readings and Issues.</p>` : ''}
      <div class="runButtons">
        ${r.outcomes ? button('outcomes', 'Decisions (' + r.outcomes + ')', attrs) : ''}
        ${r.prepared ? button('text', 'Text', attrs) : ''}
        ${r.passes ? button('passes', 'Readings', 'data-file="' + r.id + '"') : ''}
        ${r.recheck ? button('recheck', 'Recheck saved reply', 'data-file="' + r.id + '" title="Run local checks only. No new model call."') : ''}
        ${r.gaps ? button('gaps', 'Issues (' + r.gaps + ')', attrs) : ''}
      </div></article>`
  }
  async function inspect(offset, quiet = false) {
    const { id, run, section } = target
    const n = ++loadId
    const feed = $('#resultFeed')
    if (!quiet) feed.scrollTop = 0
    if (section === 'cities') {
      const b = state.batches.find((v) => v.id === id)
      paint(
        feed,
        b.runs
          .map(
            (r) => `<article class="runHistory">
      <div class="spread"><h3>${esc(name(r.city))}</h3>${dot(r.state)}</div>
      <small>${r.done} of ${r.total} finished · ${quantity(r.outcomes, 'decision')} · ${r.attention} need review · ${r.failed} failed</small>
      <p>${esc(r.current || r.note)}</p><div class="runButtons">${button('openBatch', 'View results', `data-id="${id}" data-run="${r.id}"`)}${controls(b, r)}</div>
      </article>`,
          )
          .join(''),
      )
      return
    }
    const res = await api('batch-results', { batch: id, run: run || '', tab: section, offset, ...criteria })
    if (n !== loadId || !visible) return
    if (offset && !res.rows.length) return inspect(0)
    target.offset = offset
    const logs = section === 'activity',
      decisions = section === 'decisions'
    const runs = (state.batches.find((b) => b.id === id)?.runs || []).filter((r) => !run || r.id === run)
    const pending = count({ runs }, 'unresolved')
    const message = runs.some((r) => open.includes(r.state))
      ? 'Reviewed decisions appear here as each document clears review.'
      : runs.some((r) => r.failed || r.attention)
        ? 'No reviewed decisions were saved. Check Documents and Activity for the reason.'
        : pending
          ? `${unresolvedLabel(pending)}. Open Documents to see the evidence gaps and readings.`
          : runs.length && runs.every((r) => r.supporting === r.total)
            ? 'Supporting material only. No meeting decisions were admitted.'
            : 'This run produced no reviewed decisions.'
    const empty =
      decisions && !criteria.search
        ? `<p>${message}</p>${button('results', 'See document progress', 'data-id="' + id + '" data-run="' + (run || '') + '"')}`
        : `<p>${logs && !criteria.search ? 'Waiting for the first step.' : 'No matching results.'}</p>`
    paint(
      feed,
      res.rows.map((r) => (decisions ? decisionRow(r, true) : resultRow(r, logs))).join('') ||
        `<div class="nothing">${empty}</div>`,
    )
    $('#resultPager').innerHTML =
      `<small>${res.total > 30 ? num(offset + 1) + '–' + num(offset + res.rows.length) + ' of ' : ''}${quantity(res.total, logs ? 'step' : decisions ? 'decision' : 'document')} · Updated ${ts(state.checked)}</small>
      ${res.total > 30 ? `<div class="runButtons">${button('prevResults', 'Previous', offset ? '' : 'disabled')}${button('nextResults', 'Next', offset + 30 < res.total ? '' : 'disabled')}</div>` : ''}`
  }

  let readerId = 0,
    textSource = '',
    historyTimer = null
  async function passes(file) {
    const n = ++readerId
    const r = await api('batch-passes', { file })
    if (n !== readerId || !visible) return
    dialog(
      'Saved readings',
      `${button('dismiss', '← Results')}
      <p>Each step preserves its own judgment. Initial readings are provisional. Use Decisions for reviewed outcomes.</p>
      ${r.rows
        .map(
          (
            row,
          ) => `<details class="runHistory"><summary><b>${esc(info.stages_map[row.stage])}</b> · ${esc(row.model)} · ${esc(row.effort)}</summary>
      <p>${esc(row.note)}</p>
      ${
        row.data
          ? `<h4>Saved response</h4><pre dir="auto">${esc(JSON.stringify(row.data, null, 2))}</pre>
      ${row.checks.length ? `<h4>Page observations</h4>${row.checks.map((c) => `<p>${c.page} · ${esc(c.observation)}</p>`).join('')}` : ''}`
          : `<h4>No accepted submission</h4><pre dir="auto">${esc(row.unaccepted || 'No saved reply.')}</pre>${row.unaccepted?.length === 10000 ? '<small>Showing the first 10,000 characters.</small>' : ''}`
      }</details>`,
        )
        .join('')}`,
    )
  }
  async function readText(key, page) {
    const n = ++readerId
    const r = await api('batch-text', { key, page })
    if (n !== readerId || !visible) return
    textSource = key
    dialog(
      'Document text',
      `<div class="spread">${button('dismiss', '← Results')}
      <div class="runButtons">${button('readPage', 'Previous', 'data-n="' + (page - 1) + '" ' + (page > 1 ? '' : 'disabled'))}<b>Page ${page} / ${r.pages}</b>
      ${button('readPage', 'Next', 'data-n="' + (page + 1) + '" ' + (page < r.pages ? '' : 'disabled'))}</div></div>
      <h3 dir="auto">${esc(r.title)}</h3><h4>Rendered page text</h4><small>Check the page image for layout, tables and missing text.</small>
      <pre dir="auto">${esc(r.native || 'No machine-readable text on this page.')}</pre><h4>Validated English</h4><pre>${esc(r.english || 'Awaiting independent translation review.')}</pre>
      ${button('source', 'Open document', 'data-key="' + esc(key) + '"')}`,
    )
  }
  // Keep a running batch in view without replacing the operator's filters or dialogs.
  let feedDue = false,
    starting = false
  const busyKey = (s) =>
    s?.batches.flatMap((b) => b.runs.filter((r) => open.includes(r.state)).map((r) => r.id)).join(',')
  async function refresh(focus = null) {
    if (!visible) return
    const n = ++txn
    const s = await api('batches')
    if (n !== txn || !visible) return
    const first = !state,
      hadBatches = Boolean(state?.batches.length)
    const previous = state?.batches.find((b) => b.id === target?.id)
    const busyChanged = !first && busyKey(state) !== busyKey(s)
    state = s
    paintStatus()
    if (first) {
      if (nextPane) {
        const { page, source } = nextPane
        nextPane = null
        return navigate(page, source)
      }
      const prior = sessionStorage.getItem(paneKey)
      const saved = research().filter(r => r.id !== 'pilot')
      const requested = new URLSearchParams(location.search).get('result')
      const single = location.hash !== '#results' && !prior && !s.batches.length && !info.decisions && saved.length === 1 &&
        ['finished', 'review'].includes(saved[0].state) && saved[0].mode !== 'hebrew_pair'
      const result = requested ? research().find(r => r.id === requested) : single && saved[0]
      if (result) {
        switchPane('candidate', false)
        return hebrewDesk.open(result.id, 'documents', optionsData.modes, dialog)
      }
      if (location.hash === '#results') return switchPane('results', false)
      switchPane(
        ['work', 'setup'].includes(prior) ? prior : (s.batches.some(ongoing) || research().some(r => open.includes(r.state))) ? 'work' : 'setup',
        false,
      )
    } else if (pane === 'work') paintWork()
    else if (pane === 'results') {
      if (Boolean(s.batches.length) !== hadBatches) switchPane('results', false)
      else if (s.batches.length) historyRows()
    }
    if (busyChanged && $('#cityFilter').value === 'active') paintCities()
    if (busyChanged && !(tab().open && tab().dataset.kind === 'review')) refreshPreview()
    if (pane === 'results') {
      paint($('#candidateHistory'), hebrewDesk.history(research(), optionsData.modes))
    }
    if (pane === 'candidate') await hebrewDesk.refresh(research())
    const b = s.batches.find((v) => v.id === (focus || target?.id))
    if (focus && b) return selectBatch(b)
    if (!target) return
    if (!b) return switchPane('results')
    summary(b, target.run)
    if (ongoing(b) || !previous || ongoing(previous) || JSON.stringify(previous) !== JSON.stringify(b))
      feedDue = true
    if (feedDue && !drawer.open && !tab().open && !window.getSelection().toString()) {
      feedDue = false
      await inspect(target.offset, true)
    }
  }
  async function poll() {
    if (!visible || polling || document.hidden || starting) return
    polling = true
    try {
      await refresh()
    } catch (e) {
      error(e)
    } finally {
      polling = false
    }
  }
  async function control(body) {
    await api('batch-control', body, true)
    await refresh()
  }
  let discovery = null
  function discover() {
    if ($('#discovery')) $('#discovery').textContent = 'Loading available models…'
    if (discovery) return discovery
    // Only refresh the Codex controls. The operator may be editing the API
    // settings, budget or municipality scope during the account lookup.
    discovery = api('batch-models', { service: 'codex' }, true)
      .then((result) => {
        models = result.models
        if (!visible || !$('#discovery')) return
        const choices = Object.fromEntries(Object.entries(models).map(([id, m]) => [id, m.label]))
        if (!Object.keys(choices).length) throw Error('No compatible Codex models found.')
        for (const el of $$('[data-provider="codex"]')) {
          const prior = el.value,
            level = $('#effort-' + el.dataset.model).value
          el.innerHTML = asOptions(choices)
          if (prior && !models[prior]) {
            el.add(new Option(prior + ' · unavailable', prior))
            $('#modelSection').open = true
          }
          if (prior) el.value = prior
          else if (models['gpt-6-luna']) el.value = 'gpt-6-luna'
          effort(el, prior === el.value ? level : null)
        }
        $('#discovery').textContent = Object.keys(models).length + ' available models'
        changed()
      })
      .catch((e) => {
        if (!visible || !$('#discovery')) return
        $('#discovery').textContent = 'Sign in to Codex and refresh the model list.'
        $('#modelSection').open = true
        refreshPreview()
        throw e
      })
      .finally(() => {
        discovery = null
      })
    return discovery
  }
  function promptForm(title, html, action, submit) {
    dialog(
      title,
      `<form id="configPrompt">${html}<div class="runButtons"><button type="submit" class="primary">${action}</button>${button('dismiss', 'Cancel')}</div></form>`,
    )
    $('#configPrompt').onsubmit = async (e) => {
      e.preventDefault()
      const b = e.submitter || e.target.querySelector('button[type=submit]')
      b.disabled = true
      try {
        await submit(new FormData(e.target))
        tab().close()
      } catch (err) {
        error(err)
      } finally {
        b.disabled = false
      }
    }
    $('#configPrompt input')?.focus()
  }
  async function command(el) {
    clearError()
    const { cmd, key, matches } = el.dataset
    const id = Number(el.dataset.id),
      run = Number(el.dataset.run) || null
    const b = state?.batches.find((x) => x.id === id)
    if (cmd === 'candidate') {
      switchPane('candidate')
      history.replaceState(null, '', '?result=' + encodeURIComponent(el.dataset.batch) + '#results')
      return hebrewDesk.open(el.dataset.batch, el.dataset.section, optionsData.modes, dialog)
    }
    if (cmd === 'candidateControl') {
      const item = research().find(x => x.id === el.dataset.batch)
      const action = el.dataset.action
      if (!item) throw Error('Refresh the work list.')
      if (action === 'stop' && !confirm('Permanently stop this candidate batch after the current call?')) return
      if (action === 'resume') {
        dialog('Resume candidate batch', `<div class="reviewBody">
          <b>${esc(optionsData.modes[item.mode])} · GPT-6.2 Sol Low</b>
          <p>${num(item.done)} of ${num(item.total)} completed · ${esc(item.cities.join(', '))}</p>
          ${item.budget ? keyField('resumeKey') + '<p>API limit ' + money(item.budget) + ' · Spent ' + hebrewDesk.usd(item.costs.api.receipts) + '</p><label class="check"><input type="checkbox" id="chargeOK">Authorize API charges and token counting within the original limit</label>' : ''}
          <label class="check"><input type="checkbox" id="modelsOK">Authorize sending the remaining evidence to the selected providers</label>
          ${button('candidateResume', 'Resume', 'data-batch="' + item.id + '"')}</div>`)
        if (item.budget) showKeys()
        return
      }
      await api('candidate-control', {id:item.id, action, confirmed:action==='stop'}, true)
      return refresh()
    }
    if (cmd === 'candidateResume') {
      const paid = Boolean($('#resumeKey'))
      if (!$('#modelsOK').checked || (paid && !$('#chargeOK').checked)) throw Error('Confirm the remaining work first.')
      await api('candidate-control', {action:'resume', id:el.dataset.batch, confirmed:true,
        authorizeModels:true, authorizeAPI:paid, ...(paid ? credential('#resumeKey') : {})}, true)
      tab().close()
      return refresh()
    }
    if (cmd === 'dismiss') {
      tab().close()
      return
    }
    if (cmd === 'extract') {
      fields().mode.value = 'hebrew_api'
      fields().mode.dispatchEvent(new Event('input', { bubbles: true }))
      if (!selected.size) $('#citySearch').focus()
      return
    }
    if (cmd === 'batchSetup') {
      restore(savedSetup())
      fields().mode.focus()
      return
    }
    if (cmd === 'register') return $('nav [data-view=decisions]').click()
    if (cmd === 'setupPane') return navigate('setup')
    if (cmd === 'workPane') return switchPane('work')
    if (cmd === 'resultsPane') return switchPane('results')
    if (cmd === 'reviewQueue') return reviewQueue()
    if (cmd === 'reviewPage') return reviewPage(Number(el.dataset.offset))
    if (cmd === 'help') return help()
    if (cmd === 'clearHistory') {
      $('#batchSearch').value = $('#batchStatus').value = $('#historyBatch').value = ''
      historyLimit = 20
      return historyRows()
    }
    if (cmd === 'more') {
      historyLimit += 20
      return historyRows()
    }
    if (cmd === 'retry') return refreshPreview()
    if (cmd === 'openBatch' || ['results', 'cities', 'decisions', 'activity'].includes(cmd)) {
      if (tab().open) tab().close()
      return selectBatch(b, run, cmd === 'openBatch' ? null : cmd)
    }
    if (['prevResults', 'nextResults'].includes(cmd))
      return inspect(Math.max(0, target.offset + (cmd === 'prevResults' ? -30 : 30)))
    if (cmd === 'decision') return openSource(key, 'decisions-' + el.dataset.record)
    if (cmd === 'source' || cmd === 'gaps' || cmd === 'outcomes') {
      await openSource(key)
      const part = cmd === 'gaps' ? $('#issues') : cmd === 'outcomes' ? $('#items') : null
      if (part) {
        part.open = true
        part.scrollIntoView({ block: 'center' })
      }
      return
    }
    if (cmd === 'clearLegacy') {
      legacyScope = {}
      changed()
      return
    }
    if (cmd === 'priorities') {
      fields().band.value = 'all'
      $('#allPages').checked = true
      capControl(fields().maxPages, true, 8)
      changed()
      return
    }
    if (cmd === 'text') return readText(key, 1)
    if (cmd === 'recheck') {
      const result = await api('batch-recheck', { file: Number(el.dataset.file) }, true)
      await refresh()
      tell('Saved reply accepted · ' + info.stages_map[result.next] + ' · No new model call')
      return
    }
    if (cmd === 'passes') return passes(el.dataset.file)
    if (cmd === 'readPage') return readText(textSource, Number(el.dataset.n))
    if (cmd === 'all' || cmd === 'clear') {
      if (cmd === 'all') for (const [c] of cities()) selected.add(c)
      else selected.clear()
      paintCities()
      changed()
      return
    }
    if (cmd === 'reset') {
      remembered = {}
      checkedApi = null
      restore(defaults())
      configOptions()
      changed()
      return
    }
    if (cmd === 'discover') return discover()
    if (cmd === 'unlinkKey') {
      localStorage.removeItem(refKey)
      checkedApi = null
      showKeys()
      return
    }
    if (cmd === 'lookup') {
      const auth = credential('#lookupKey')
      $('#lookupKey').value = ''
      const s = spec(),
        result = await api('batch-models', { service: 'responses', ...auth }, true)
      if (!result.models.length) throw Error('No compatible API models found for this project.')
      checkedApi = result.models
      renderModelFields(s.roles, s.budget)
      changed()
      tell('Available models · ' + checkedApi.join(', '))
      return
    }
    if (cmd === 'save') {
      const invalid = $('#runForm :invalid')
      if (invalid) {
        const fold = invalid.closest('details')
        if (fold) fold.open = true
        invalid.reportValidity()
        return
      }
      promptForm(
        'Save settings',
        `<label>Settings name<input name="name" required maxlength="80" value="${esc($('#configs').value)}"></label><p>Saved in this browser. Reuse a name to replace its settings. API keys are never saved.</p>`,
        'Save',
        async (data) => {
          const n = data.get('name').trim()
          if (
            !n ||
            n.startsWith('sk-') ||
            n === '__proto__' ||
            /sk-[A-Za-z0-9_-]{15,}/.test(n + JSON.stringify(spec()))
          )
            throw Error('Use only public text in configuration names and filters.')
          localStorage.setItem(configKey, JSON.stringify({ ...saved(), [n]: spec() }))
          configOptions(n)
          tell('Saved “' + n + '”')
        },
      )
      return
    }
    if (cmd === 'delete') {
      const n = $('#configs').value
      if (!n || !confirm('Delete configuration “' + n + '”? Existing runs stay available.')) return
      const all = saved()
      delete all[n]
      localStorage.setItem(configKey, JSON.stringify(all))
      configOptions()
      return
    }
    if (cmd === 'use') {
      if (tab().open) tab().close()
      switchPane('setup')
      restore({ ...b.spec, cities: matches.split(','), budget: b.budget || 10000000 })
      configOptions()
      changed()
      return
    }
    if (cmd === 'start') {
      if (!preview || JSON.stringify(preview.s) !== JSON.stringify(spec())) {
        tab().close()
        refreshPreview()
        return tell('Settings changed. Check the updated count and review again.')
      }
      const { p, s } = preview
      const auth = !!$('#modelsOK')?.checked,
        paid = !!$('#chargeOK')?.checked,
        project = s.service === 'responses' ? credential('#apiKey') : {}
      if (s.service !== 'local' && !auth) throw Error('Confirm the selected model calls.')
      if (s.service === 'responses' && (!paid || !(project.key || project.tabRef)))
        throw Error('Enter a project key and authorize API charges.')
      const startLabel = el.innerHTML
      const closeButtons = $$('#batchDialog [data-cmd=dismiss]')
      closeButtons.forEach((x) => (x.disabled = true))
      tab().oncancel = (e) => e.preventDefault()
      let out
      try {
        el.textContent = 'Starting…'
        out = await api(
          'batch-start',
          {
            spec: s,
            fingerprint: p.fingerprint,
            confirmed: true,
            authorizeModels: auth,
            authorizeAPI: paid,
            ...project,
          },
          true,
        )
      } catch (e) {
        if (/scope or source state changed/i.test(e.message)) {
          tab().close()
          refreshPreview()
          return tell('The queue changed. Review the new file count before starting.')
        }
        throw e
      } finally {
        el.innerHTML = startLabel
        closeButtons.forEach((x) => (x.disabled = false))
        tab().oncancel = null
      }
      if (!visible) return
      tab().close()
      $('#moreScope').open = $('#modelSection').open = false
      if (singleSource) restore(savedSetup())
      else refreshPreview()
      tell('Batch #' + out.batch + ' started · ' + quantity(out.documents, 'file'))
      if (candidate(s.mode)) {
        switchPane('work')
        return refresh()
      }
      await refresh(out.batch)
      return
    }
    // Check the next pending step before asking for credentials. A city can
    // resume independently when another city needs a larger reservation.
    const pausedCosts = b?.runs
      .filter((r) => r.state === 'paused' && (!run || r.id === run))
      .map((r) => r.nextReserve || 0)
    const reserve = pausedCosts?.length ? Math.min(...pausedCosts) : 0
    const minimum = reserve && Math.ceil((b.used + b.reserved + reserve) / 10000) / 100
    const short = reserve && b.used + b.reserved + reserve > b.budget
    if (cmd === 'budget' || (cmd === 'resume' && short)) {
      const guidance = short
        ? `<p>The next call reserves ${money(reserve)}. At current usage the batch limit must be at least <b>$${minimum.toFixed(2)}</b> to resume.${b.reserved ? ' Outstanding reservations may change as calls finish.' : ''}</p>`
        : ''
      promptForm(
        'Batch #' + id + ' · API budget',
        `${guidance}<label>New batch limit (USD)<input name="amount" value="${b.budget / 1000000}" type="number" min="${cmd === 'resume' ? minimum : 0.01}" step="0.01" max="100000" required></label><p>${money(b.used + b.reserved)} already spent or reserved. Paused runs still need Resume.</p>`,
        'Save limit',
        async (data) =>
          control({
            action: 'budget',
            batch: id,
            budget: Math.round(Number(data.get('amount')) * 1000000),
          }),
      )
      return
    }
    if (
      cmd === 'resume' &&
      b.needsKey &&
      b.runs.some((r) => r.state === 'paused' && (!run || r.id === run) && r.pendingApi !== false)
    ) {
      promptForm(
        'Resume batch #' + id,
        `${keyField('resumeKey')}<p>Remaining batch allowance · ${money(b.budget - b.used - b.reserved)}</p><label class="check"><input type="checkbox" required>Authorize API use for the remaining work.</label>`,
        'Resume',
        async () =>
          control({ action: 'resume', batch: id, run, ...credential('#resumeKey'), authorizeAPI: true }),
      )
      showKeys()
      return
    }
    if (['pause', 'stop', 'resume', 'pause_all'].includes(cmd)) {
      if (
        cmd === 'stop' &&
        !confirm(
          'Permanently stop ' +
            (run ? 'this municipality' : 'batch #' + id) +
            '? Completed results will stay available.',
        )
      )
        return
      if (
        cmd === 'resume' &&
        b.spec.service !== 'local' &&
        !confirm('Resume the authorized model work for ' + (run ? 'this city' : 'batch #' + id) + '?')
      )
        return
      return control({ action: cmd, batch: id || null, run, confirmed: cmd === 'stop' })
    }
  }
  async function handle(e) {
    const el = e.target.closest('[data-cmd]')
    if (!el || el.disabled || !state) return
    e.preventDefault()
    el.disabled = true
    if (el.dataset.cmd === 'start') starting = true
    try {
      await command(el)
    } catch (ex) {
      error(ex)
    } finally {
      if (el.dataset.cmd === 'start') starting = false
      el.disabled = el.id === 'clearCities' && !selected.size
    }
  }
  function wire() {
    $('#batchDesk').onclick = handle
    const tools = $('#processTools')
    tools.hidden = false
    tools.innerHTML = `<div class="deskViews" role="group" aria-label="Batch workspace">
      <button id="showSetup" data-cmd="setupPane" aria-controls="runForm">New batch</button>
      <button id="showWork" data-cmd="workPane" aria-controls="workDesk">Activity<span id="liveCount"></span></button>
      <button id="showReview" data-cmd="reviewQueue" aria-haspopup="dialog">Review queue<span id="reviewCount"></span></button>
    </div>
    <button type="button" id="pauseAll" data-cmd="pause_all" hidden>Pause all</button>`
    tools.onclick = handle
    $('#citySearch').onkeydown = (e) => {
      if (e.key === 'Enter') {
        e.preventDefault()
        if (cities().length === 1) $('#selectAll').click()
      }
    }
    const filterHistory = () => {
      historyLimit = 20
      historyRows()
    }
    $('#batchSearch').oninput = $('#historyBatch').onchange = $('#batchStatus').onchange = filterHistory
    tab().onclick = handle
    tab().onclose = () => {
      if (tab().open) return
      readerId++
      tab().replaceChildren()
      if (visible && target) inspect(target.offset, true).catch(error)
    }
    $('#citySearch').oninput = paintCities
    $('#cityFilter').onchange = paintCities
    $('#workers').onchange = async (e) => {
      try {
        await control({ action: 'workers', workers: Number(e.target.value) })
      } catch (ex) {
        error(ex)
      }
    }
    const form = $('#runForm')
    form.onsubmit = (e) => {
      e.preventDefault()
      if (preview && !tab().open) reviewBatch()
    }
    form.oninput = (e) => {
      const el = e.target
      if (el.type === 'password' || ['citySearch', 'configs', 'cityFilter'].includes(el.id)) return
      if (el.dataset.city) {
        el.checked ? selected.add(el.dataset.city) : selected.delete(el.dataset.city)
        cityCount()
        if ($('#cityFilter').value === 'selected') paintCities()
      }
      const f = fields()
      if (el === f.gap) legacyScope = {}
      if (el === f.mode || el === f.service) {
        const old = roles()
        for (const [k, r] of Object.entries(old)) remembered[r.provider + k] = r
        if (el === f.mode) {
          if (el.value === 'prepare') f.service.value = 'local'
          else if (f.service.value === 'local') f.service.value = 'codex'
        } else if (el.value === 'local') f.mode.value = 'prepare'
        else if (f.mode.value === 'prepare') f.mode.value = 'full'
        renderModelFields(old, spec().budget)
      }
      if (el.dataset.model) effort(el)
      if (el.id === 'allFiles') capControl(f.limit, el.checked, 3)
      if (el.id === 'allPages') capControl(f.maxPages, el.checked, 8)
      changed()
    }
    $('#configs').onchange = () => {
      const k = $('#configs').value
      $('#delConfig').hidden = !k
      if (k) {
        restore(saved()[k])
        changed()
      }
    }
  }
  let lastSync
  async function show() {
    if (visible) {
      if (state) paintStatus()
      if (state && lastSync !== info.last_sync.at && $('#runForm')) {
        try {
          const data = await api('batch-options')
          if (!visible) return
          optionsData = data
          lastSync = info.last_sync.at
          refreshPreview()
          paintCities()
        } catch (e) {
          error(e)
        }
      }
      return
    }
    visible = true
    try {
      if (pairing) {
        const code = pairing
        pairing = null
        try {
          const { tabRef } = await api('link-key', { code }, true)
          if (!/^mac-[A-Za-z0-9_-]{43}$/.test(tabRef)) throw Error('Invalid Keychain reference.')
          localStorage.setItem(refKey, tabRef)
          tell('Collection Desk key linked through Mac Keychain.')
        } catch (e) {
          fail(e)
        }
      }
      optionsData = await api('batch-options')
      lastSync = info.last_sync.at
      if (!visible) return
      $('#batchDesk').innerHTML = markup()
      wire()
      configOptions()
      restore(savedSetup())
      await refresh()
      clearInterval(historyTimer)
      historyTimer = setInterval(poll, 3500)
    } catch (e) {
      error(e)
      visible = false
    }
  }
  function hide() {
    if (!visible) return
    visible = false
    serial++
    txn++
    clearInterval(historyTimer)
    clearTimeout(previewTimer)
    $('#processTools').hidden = true
    $('#processTools').replaceChildren()
    hebrewDesk.leave()
    pane = null
    singleSource = nextPane = null
    historyLimit = 20
    state = target = preview = null
    readerId++
    loadId++
    if (tab().open) tab().close()
    $('#batchDesk').replaceChildren()
  }
  return { show, hide, navigate }
})()
