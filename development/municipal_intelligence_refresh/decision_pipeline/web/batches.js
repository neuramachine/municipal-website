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
  const running = ['queued', 'running', 'pausing', 'stopping'],
    open = [...running, 'paused']
  const statuses = {
    queued: 'Queued',
    running: 'Running',
    paused: 'Paused',
    pausing: 'Pausing',
    stopping: 'Stopping',
    finished: 'Finished',
    review: 'Needs review',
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
          : ['paused', 'review', 'attention', 'failed'].includes(s)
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
  function markup() {
    return `<div id="batchError" class="notice" role="alert" hidden></div>
    <section class="bpanel runStrip">
      <div id="workerStatus" role="status">Reading run history…</div>
      <label class="slots">Parallel municipalities <select id="workers">${asOptions(Object.fromEntries(Array.from({ length: 8 }, (_, i) => [i + 1, i + 1])))}</select><small>Shared by all batches</small></label>
      <button type="button" id="pauseAll" data-cmd="pause_all">Pause all</button>
    </section>
    <div id="activeBatches"></div>
    <p class="pauseHelp"><b>Pause</b> to continue later. <b>Stop</b> ends the run permanently. Saved pages, decisions and history stay available.</p>
    <div class="runLayout">
     <form class="bpanel" id="runForm" autocomplete="off" novalidate>
      <div class="runBlock">
       <div class="spread"><h2>Municipalities</h2><span class="bcount" id="cityCount"></span></div>
       <div class="runGrid"><input id="citySearch" dir="auto" type="search" aria-label="Search municipalities" placeholder="Search by name or code">
       <select id="cityFilter" aria-label="Municipality filter">${asOptions({ all: 'All municipalities', selected: 'Selected only', priority: 'With priority documents', active: 'Active or paused' })}</select></div>
       <div class="spread">${button('all', 'Select all', 'id="selectAll"')}${button('clear', 'Clear selection', 'id="clearCities"')}</div>
       <div id="cityList" aria-label="Choose municipalities"></div>
       <div class="configRow"><select id="configs" aria-label="Load configuration"></select>${button('save', 'Save configuration')}${button('delete', 'Delete', 'id="delConfig"')}</div>
       <small>Settings apply to every selected municipality. This tab restores your selection after reload.</small>
      </div>
      <div class="runBlock">
       <div class="spread"><h2>Processing scope</h2>${button('reset', 'Reset')}</div>
       <label>Coverage target<select name="gap">${options('All eligible years', optionsData.archive.targets)}</select></label>
       <small id="targetCount" aria-live="polite"></small>
       <div id="legacyScope" hidden></div>
       <div class="runGrid">
       <label>Work priority<select name="band">${asOptions({ priority: 'Priority protocols', new: 'New arrivals', linked: 'Linked sources', archive: 'Earlier or undated', other: 'General', all: 'All unreviewed sources' })}</select></label>
       <label>File format<select name="format">${asOptions({ all: 'All formats', pdf: 'PDF', office: 'Office documents', web: 'HTML and text', image: 'Images' })}</select></label>
       </div>
       ${button('priorities', 'Include all priorities and page lengths')}
       <label>Topics or search phrases<input dir="auto" name="topics" maxlength="500" placeholder="e.g. finance, ועדת כספים, document ID"></label>
       <small>Separate phrases with commas. Search the title, document ID, publisher URL, topics or archive description.</small>
       <details id="moreScope"><summary>Year range and exclusions</summary><div class="runGrid">
       <label>From year<input type="number" min="1900" max="2100" name="start" placeholder="Any"></label>
       <label>Through<input type="number" min="1900" max="2100" name="end" placeholder="Any"></label></div>
       <label class="check"><input type="checkbox" name="undated" checked>Include sources without a catalogue year</label>
       <label>Exclude phrases<input name="exclude" dir="auto" maxlength="500" placeholder="Comma-separated phrases"></label></details>
      </div>
      <div class="runBlock">
       <div class="spread"><h2>Work to perform</h2><select id="modeSize" aria-label="Batch size"><option value="quick">Quick batch</option><option value="complete">All matching files</option></select></div>
       <div class="runGrid"><label id="limitLabel">Documents per municipality<input type="number" name="limit" min="1" max="10000" required></label>
       <label>Maximum pages per file<input type="number" name="maxPages" min="1" max="10000" placeholder="No limit"></label></div>
       <label>Processing stage<select name="mode">${asOptions(optionsData.modes)}</select></label>
       <p class="explain" id="modeHint"></p>
       <small>Only unlocked sources at eligible stages are included. Longer conversions, comparisons of editions and material needing original-file inspection wait for supervised review.</small>
      </div>
      <div class="runBlock" id="modelSection">
       <h2>Model settings</h2>
       <label>Drafting service<select name="service">${asOptions(serviceNames)}</select></label>
       <div id="modelFields"></div>
      </div>
      <div class="runBlock actionBar"><button class="primary" id="previewRun" type="submit">Preview scope</button><small>Preview makes no model calls.</small></div>
     </form>
     <aside><section class="bpanel preview" id="scopePreview"></section>
     <section class="bpanel historyBox">
       <div class="spread"><h2>Run history</h2><span class="bcount" id="historyCount">0</span></div>
       <div class="runGrid"><input id="batchSearch" type="search" placeholder="City or batch number" aria-label="Search run history">
       <select id="batchStatus" aria-label="Run status">${asOptions({ '': 'All statuses', ...statuses })}</select></div>
       <div id="historyList"></div>
     </section></aside>
    </div>`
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
    $('#cityCount').textContent =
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
    $('#configs').innerHTML = options(
      'Load configuration',
      Object.fromEntries(Object.keys(saved()).map((k) => [k, k])),
    )
    $('#configs').value = current
    $('#delConfig').disabled = !current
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
      limit: $('#modeSize').value === 'complete' ? 0 : Number(f.limit.value),
      maxPages: Number(f.maxPages.value),
      budget: Math.round(Number($('#budget')?.value || 10) * 1000000),
      roles: roles(),
    }
  }
  function refreshPreview() {
    preview = null
    serial++
    showCoverage()
    $('#scopePreview').innerHTML =
      `<h2>Scope preview</h2><p>Preview to count matching documents and check the selected stages. No sources are changed.</p>
    <div class="selection"><b>${selected.size} selected</b><small>${esc(optionsData.modes[fields().mode.value])} · ${esc(fields().limit.disabled ? 'All matches' : fields().limit.value + ' per municipality')}</small><small>${esc(serviceNames[fields().service.value])}</small></div>
    <div class="spread">${button('models', 'Model settings ↓')}${button('goPreview', 'Preview scope')}</div>`
  }
  let legacyScope = {}
  function showCoverage() {
    const f = fields(),
      gap = f.gap.value
    const { counts, total, assigned } = optionsData.archive
    const legacy = $('#legacyScope')
    const old = Object.values(legacyScope).filter(Boolean)
    legacy.hidden = !old.length
    legacy.innerHTML = old.length
      ? `<small>Saved filters · ${esc(old.join(' · '))}. Choosing a coverage target replaces these filters.</small>${button('clearLegacy', 'Clear old filters')}`
      : ''
    $('#targetCount').textContent = [
      gap
        ? counts[gap]
          ? quantity(counts[gap], 'source') +
            ' across all municipalities and stages. Preview applies your limits.'
          : 'No sources have this recorded target yet. Choose All eligible years to include sources without a target.'
        : num(assigned) +
          ' of ' +
          num(total) +
          ' sources have a recorded target. This selection includes sources without one.',
      info.last_sync.coverage_warning,
    ]
      .filter(Boolean)
      .join(' ')
    const wide = $('#batchDesk [data-cmd=priorities]')
    wide.hidden = !counts[gap] || (f.band.value === 'all' && !Number(f.maxPages.value))
    wide.textContent =
      (f.band.value === 'all'
        ? 'Include longer documents'
        : Number(f.maxPages.value)
          ? 'Include all priorities and page lengths'
          : 'Include all priorities') +
      (Number(f.maxPages.value) ? ' · current limit ' + quantity(Number(f.maxPages.value), 'page') : '')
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
    const raw = JSON.stringify(spec())
    if (!/sk-[A-Za-z0-9_-]{15,}/.test(raw)) sessionStorage.setItem(formKey, raw)
  }
  function renderModelFields(prefs = {}, budget = 10000000) {
    const f = fields(),
      service = f.service.value,
      mode = f.mode.value
    const needsCodex = service === 'codex' || ['translate', 'full'].includes(mode)
    const hints = {
      prepare: 'Render local pages and retain their hashes. No model is used.',
      draft:
        'Prepare files if needed and complete one initial translation packet or decision draft per file. Stop for an independent check.',
      translate:
        'Prepare and translate all pages. Independent Codex checks and dispute resolution come before extraction.',
      full: 'Start at each source’s current stage. Translate, check, extract and independently review outcomes. Only supported results enter the research register.',
    }
    $('#modeHint').textContent = hints[mode]
    let html = ''
    if (service === 'local')
      html = '<small>Choose Codex or the Responses API for model and reasoning controls.</small>'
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
      html += `<div class="roleRow"><div class="spread"><b>${roleNames[role]}</b><small>${provider === 'responses' ? 'Responses API' : 'Codex'}</small></div><div class="runGrid">
      <label>Model<select aria-label="${roleNames[role]} model" data-provider="${provider}" data-model="${role}" required>${Object.keys(choices).length ? asOptions(choices) : '<option value="">Check Codex access</option>'}</select></label>
      <label>Reasoning<select aria-label="${roleNames[role]} reasoning" required id="effort-${role}"></select></label></div></div>`
    }
    if (service === 'responses')
      html += `<label>Batch limit (USD)<input id="budget" type="number" min="0.01" max="100000" step="0.01" required value="${budget / 1000000}"></label>
    <small>Shared across all selected municipalities. The desk reserves an allowance per request and replaces it with reported usage. Estimates cannot enforce the provider’s invoice.</small>
    <details><summary>Check API access</summary><label>Project API key<input type="password" id="lookupKey" autocomplete="off" placeholder="Used only to list available models"></label>
    ${button('lookup', 'Check API models')}<small>${checkedApi ? 'Available · ' + esc(checkedApi.join(', ')) : 'Optional. Enter the batch key in the preview to start.'}</small></details>`
    if (needsCodex)
      html +=
        '<small>Each Codex step uses a fresh, read-only turn with tools disabled. Reviewers receive originals and the applicable rules. Earlier judgments are visible only during adjudication.</small>'
    $('#modelFields').innerHTML = html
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
  function restore(s) {
    legacyScope =
      s.archiveRole || s.family ? { archiveRole: s.archiveRole || '', family: s.family || '' } : {}
    selected.clear()
    for (const k of s.cities) if (optionsData.cities[k]) selected.add(k)
    const f = fields()
    for (const key of ['mode', 'service', 'band', 'format', 'topics', 'exclude', 'start', 'end', 'gap']) {
      f[key].value = s[key] ?? ''
    }
    f.undated.checked = s.undated
    f.limit.value = s.limit || 3
    f.maxPages.value = s.maxPages || ''
    $('#modeSize').value = s.limit ? 'quick' : 'complete'
    f.limit.disabled = !s.limit
    $('#moreScope').open = !!(s.start || s.end || s.exclude || !s.undated)
    $('#citySearch').value = ''
    $('#cityFilter').value = 'all'
    paintCities()
    renderModelFields(s.roles, s.budget)
    refreshPreview()
  }

  async function doPreview() {
    if (!selected.size) throw Error('Select at least one municipality.')
    if ($$('[data-provider="codex"]').some((el) => !models[el.value])) await discover()
    if (!visible) return
    if (!$('#runForm').reportValidity()) throw Error('Check the required settings and model selections.')
    const s = spec(),
      id = ++serial
    clearError()
    const p = await api('batch-preview', { spec: s }, true)
    if (id !== serial || !visible) return
    preview = { p, s }
    const cities = p.cities.filter((c) => c.selected).length
    const paid = s.service === 'responses',
      using = s.service !== 'local'
    const cost = paid
      ? Math.max(
          ...Object.values(s.roles)
            .filter((r) => r.provider === 'responses')
            .map((r) => optionsData.api[r.model].reserve),
        )
      : 0
    $('#scopePreview').innerHTML =
      `<div class="spread"><h2>Scope preview</h2><span class="bcount">${cities} ready</span></div>
    <div class="numbers"><div><strong>${num(p.total)}</strong>documents</div><div><strong>${num(p.pages)}</strong>pages*</div><div><strong>${num(p.eligible)}</strong>eligible</div></div>
    <p><b>${esc(optionsData.modes[s.mode])}</b> · ${s.limit ? 'Up to ' + num(s.limit) + ' per municipality' : 'All matching documents'} · ${s.maxPages ? num(s.maxPages) + ' pages maximum' : 'No page cap'}</p>
    <small>${esc(targetLabel(s))} · ${['band', 'format'].map((key) => esc(fields()[key].selectedOptions[0].textContent)).join(' · ')}</small>
    ${s.gap && !p.total ? `<p class="notice">${optionsData.archive.counts[s.gap] ? 'No matching sources are ready in this scope. Check the municipality, page limit, priority and processing stage.' : 'Collection Desk has no recorded matches in this queue. Choose All eligible years to include sources without a target.'}</p>` : ''}
    <small>* Uses catalogue counts when pages have not been prepared. The page limit is checked again after rendering.</small>
    ${p.supervised ? `<p><b>Supervised work · ${quantity(p.supervised, 'file')}</b><br>Converted and oversized sources stay outside this batch. Use Prepare pages and check the originals in Documents.</p>` : ''}
    <div class="previewCities">${p.cities
      .map(
        (
          c,
        ) => `<details><summary><span>${esc(name(c.city))}</span><b>${c.busy ? 'Busy · skipped' : c.selected ? num(c.selected) + ' of ' + num(c.available) : 'No matches'}</b></summary>
    <small>${quantity(c.pages, 'page')}${c.supervised ? ' · ' + num(c.supervised) + ' require supervision' : ''} · Up to three examples</small>${c.sample.map((x) => button('source', esc(x.title), 'data-key="' + esc(x.key) + '" dir="auto"')).join('')}</details>`,
      )
      .join('')}</div>
    <div class="selection"><b>${esc(serviceNames[s.service])}</b>${Object.entries(s.roles)
      .map(
        ([k, r]) =>
          `<small>${roleNames[k]} · ${esc(r.model)} · ${esc(r.effort)}${r.provider === 'responses' ? ' · ' + money(optionsData.api[r.model].reserve) + ' reserved per call' : ''}</small>`,
      )
      .join('')}</div>
    ${
      paid
        ? `<label>Project API key<input id="apiKey" type="password" autocomplete="off"></label><small>Held in server memory for this batch only. No saved keys from Collection Desk are used.</small>
      <p>Shared batch limit <b>${money(s.budget)}</b>. A reservation is an estimate, not the price per document. Several calls may be required.</p>
      ${s.budget < cost ? '<p class="notice">Raise the limit to at least ' + money(cost) + ' to cover one call.</p>' : ''}
      <label class="check"><input type="checkbox" id="chargeOK">I authorize API charges for this batch.</label>`
        : ''
    }
    ${using ? `<label class="check"><input id="modelsOK" type="checkbox">I authorize sending the selected municipal source pages and text to the listed services and running the indicated model steps.</label>` : ''}
    <div class="actionBar"><button type="button" class="primary" data-cmd="start" id="startBatch" ${!p.total || s.budget < cost ? 'disabled' : ''}>Start batch (${num(p.total)})</button></div>`
    $('#scopePreview').scrollIntoView({ block: 'nearest' })
  }

  function runControls(b, r) {
    const attrs = `data-id="${b.id}"` + (r ? ` data-run="${r.id}"` : '')
    const rows = r ? [r] : b.runs
    return `<div class="runButtons">${button('results', 'Results', attrs)}${button('decisions', 'Decisions (' + num(r ? r.outcomes : count(b, 'outcomes')) + ')', attrs)}${button('activity', r ? 'Activity' : 'Batch terminal', attrs)}
    ${!r ? button('cities', 'View cities', attrs) : ''}
    ${rows.some((x) => ['running', 'queued'].includes(x.state)) ? button('pause', r ? 'Pause' : 'Pause batch', attrs) : ''}
    ${rows.some((x) => x.state === 'paused') ? button('resume', r ? 'Resume' : 'Resume batch', attrs) : ''}
    ${rows.some((x) => ['running', 'queued', 'pausing', 'paused'].includes(x.state)) ? button('stop', r ? 'Stop' : 'Stop batch', attrs, 'danger') : ''}</div>`
  }
  function totals(b) {
    const n = count(b, 'total'),
      complete = count(b, 'done') + count(b, 'attention') + count(b, 'failed') + count(b, 'stopped')
    const api = b.spec.service === 'responses'
    return `<strong>${num(complete)} / ${quantity(n, 'file')} · ${quantity(count(b, 'outcomes'), 'outcome')}</strong><progress max="${n}" value="${complete}"></progress>
    <small>${count(b, 'done')} finished · ${count(b, 'attention')} need review · ${count(b, 'failed')} failed · ${count(b, 'stopped')} stopped</small>
    ${b.calls ? `<small>${num(b.calls)} calls · ${num(b.input)} input + ${num(b.output)} output tokens reported</small>` : ''}
    ${api ? `<strong>${money(b.budget - b.used - b.reserved)} available of ${money(b.budget)}</strong><small>${money(b.used)} estimated spend · ${money(b.reserved)} reserved or unconfirmed</small>${open.includes(statusOf(b)) ? button('budget', 'Edit batch budget', 'data-id="' + b.id + '"') : ''}` : ''}`
  }
  let historyLimit = 12
  function historyRows() {
    const q = $('#batchSearch').value.trim().toLowerCase()
    const status = $('#batchStatus').value
    const matches = state.batches
      .map((b) => [
        b,
        b.runs.filter(
          (r) =>
            (!status || status === r.state) &&
            (!q ||
              ('#' + b.id + ' ' + name(r.city) + ' ' + optionsData.cities[r.city]?.he)
                .toLowerCase()
                .includes(q)),
        ),
      ])
      .filter(([, runs]) => runs.length)
    $('#historyCount').textContent = num(matches.length)
    $('#historyList').innerHTML =
      matches
        .slice(0, historyLimit)
        .map(
          ([
            b,
            runs,
          ]) => `<article class="runHistory"><div class="spread"><h3>Batch #${b.id} · ${b.runs.length === 1 ? esc(name(b.runs[0].city)) : b.runs.length + ' municipalities'}</h3>${dot(statusOf(b))}</div>
       <small>${stamp(b.started)} · ${esc(optionsData.modes[b.spec.mode])} · ${esc(targetLabel(b.spec))}</small>
       ${totals(b)}
       <small>${esc(
         b.spec.service === 'local'
           ? 'Local only'
           : Object.values(b.spec.roles)
               .map((r) => r.model + ' · ' + r.effort)
               .filter((v, i, a) => a.indexOf(v) === i)
               .join(' / '),
       )}</small>
       ${runControls(b)}
       ${button('use', runs.length === b.runs.length ? 'Use settings' : 'Use settings for ' + runs.length + ' matched cities', 'data-id="' + b.id + '" data-matches="' + esc(runs.map((r) => r.city).join(',')) + '"')}
       </article>`,
        )
        .join('') ||
      `<div class="noRuns"><b>${state.batches.length ? 'No matching runs' : 'No runs yet'}</b><p>${state.batches.length ? 'Change the search or status filter.' : 'Start a batch to see activity, documents and outcomes here.'}</p></div>`
    if (matches.length > historyLimit)
      $('#historyList').insertAdjacentHTML('beforeend', button('more', 'Show more'))
  }
  function paintStatus() {
    const rows = state.batches.flatMap((b) => b.runs)
    const active = rows.filter((r) => ['running', 'pausing', 'stopping'].includes(r.state))
    const queued = rows.filter((r) => r.state === 'queued').length
    const paused = rows.filter((r) => r.state === 'paused').length
    const label = active.length
      ? active.length + ' active worker' + (active.length === 1 ? '' : 's')
      : queued
        ? 'Waiting for a worker'
        : 'No active workers'
    $('#connection').textContent = label
    $('#workerStatus').innerHTML =
      `<h3>${label}</h3><small>${paused && !active.length ? 'Resume a paused batch or municipality to continue.' : active.length ? 'Current steps finish before a pause or stop.' : 'Select municipalities and preview the scope to start work.'} Checked ${ts(state.checked)}</small><b>${active.length} running · ${queued} queued · ${paused} paused</b>`
    if (document.activeElement !== $('#workers')) $('#workers').value = state.workers
    $('#pauseAll').disabled = !active.length && !queued
    $('#activeBatches').innerHTML = state.batches
      .filter((b) => b.runs.some((r) => open.includes(r.state)))
      .map((b) => {
        const doing = b.runs.filter((r) => r.current)
        const reasons = [
          ...new Set(b.runs.filter((r) => r.note && open.includes(r.state)).map((r) => r.note)),
        ]
        return `<article class="groupCard"><div><h3>Batch #${b.id} · ${cityTotal(b.runs.length)}</h3>
      <small>${esc(optionsData.modes[b.spec.mode])} · ${esc(targetLabel(b.spec))} · ${esc(serviceNames[b.spec.service])} · ${stamp(b.started)}</small>
      <div class="liveProgress">${totals(b)}
      <small>${doing.map((r) => esc(name(r.city) + ' · ' + info.stages_map[r.task] + ' · ' + r.current)).join('<br>') || esc(statuses[statusOf(b)])}</small>
      ${reasons.length ? '<p>' + reasons.map(esc).join('<br>') + '</p>' : ''}</div>
      </div>${runControls(b)}</article>`
      })
      .join('')
    historyRows()
  }
  function dialog(title, inside) {
    tab().innerHTML = `<div class="spread batchHead"><h2 id="batchDialogTitle">${esc(title)}</h2><button type="button" aria-label="Close" data-cmd="dismiss">${icon('close')}</button></div><div id="batchModalError" role="alert" class="notice" hidden></div><div class="resultBody">${inside}</div>`
    if (!tab().open) {
      tab().showModal()
      tab().scrollTop = 0
    }
  }
  let criteria = { filter: '', search: '' }
  async function inspect(id, run, section, offset = 0, quiet = false) {
    const b = state.batches.find((v) => v.id === id)
    if (!b) return
    target = { id, run, section, offset }
    const n = ++loadId
    let title = 'Batch #' + id + (run ? ' · ' + name(b.runs.find((x) => x.id === run).city) : '')
    if (section === 'cities') {
      dialog(
        title + ' · Municipalities',
        b.runs
          .map(
            (
              r,
            ) => `<article class="runHistory"><div class="spread"><h3>${esc(name(r.city))}</h3>${dot(r.state)}</div>
         <b>${r.done} of ${r.total} finished · ${r.outcomes} outcomes</b>
         <small>${r.attention} need review · ${r.failed} failed · ${r.steps || 0} steps</small>
         <p>${esc(r.current || r.note)}</p>${runControls(b, r)}</article>`,
          )
          .join(''),
      )
      return
    }
    const res = await api('batch-results', { batch: id, run: run || '', tab: section, offset, ...criteria })
    if (n !== loadId || (quiet && !tab().open)) return
    const logs = section === 'activity'
    const decisions = section === 'decisions'
    const cards = res.rows
      .map((r, i) => {
        if (decisions)
          return `<article class="runHistory"><div class="spread"><h3>${esc(name(r.city))} · ${ts(r.updated)}</h3>${pill(prettify(r.code), 'blue')}</div>
        <h4 dir="auto">${esc(r.label)}</h4><p dir="auto">${esc(r.body)}</p>
        <small>${esc(r.doc)} · Item ${num(r.position)} · ${esc(r.day || 'Date unknown')}</small>
        ${button('decision', 'View decision and evidence', 'data-key="' + esc(r.key) + '" data-record="' + esc(r.id) + '"')}</article>`
        const attrs = 'data-index="' + i + '" data-key="' + esc(r.key) + '"'
        return `<article class="runHistory"><div class="spread"><h3>${esc(name(r.city))} · ${logs ? ts(r.started) : esc(r.format.toUpperCase())}</h3>${dot(r.state)}</div>
      <h4 dir="auto">${esc(r.title)}</h4>
      <small>${esc(r.doc)} · ${esc(info.stages_map[r.stage])}</small>
      ${
        logs
          ? `<small>${esc(r.model || 'Local preparation')} ${esc(r.effort)}${r.input !== null ? ' · ' + num(r.input) + ' input · ' + num(r.output) + ' output tokens' : ''}${r.charge ? ' · ' + money(r.charge) + (r.input === null ? ' reserved' : ' estimated') : ''}</small>`
          : `<small>${r.physical || r.indexed ? quantity(r.physical || r.indexed, 'page') : 'Unknown page count'} · ${quantity(r.outcomes, 'outcome')} · ${quantity(r.gaps, 'open issue')}</small><div class="code">${esc(r.path)}</div>`
      }
      <p>${esc(r.note || (r.state === 'running' ? 'In progress' : ''))}</p>
      <div class="runButtons">${button('source', 'Document', attrs)}${!logs && r.prepared ? button('text', 'Text', attrs) : ''}
        ${!logs && r.passes ? button('passes', 'Readings', 'data-file="' + r.id + '"') : ''}
        ${!logs && r.outcomes ? button('outcomes', 'Decisions (' + r.outcomes + ')', attrs) : ''}${!logs && r.gaps ? button('gaps', 'Issues (' + r.gaps + ')', attrs) : ''}
      </div></article>`
      })
      .join('')
    dialog(
      title + (logs ? ' · Live activity' : decisions ? ' · Reviewed decisions' : ' · Results'),
      `<form id="findResult" class="runButtons">
        <input type="search" id="resultSearch" aria-label="Search documents" dir="auto" value="${esc(criteria.search)}" placeholder="Title or document ID">
        ${logs || decisions ? '' : `<select aria-label="Result filter" id="resultFilter">${asOptions({ '': 'All files', outcomes: 'With decisions', gaps: 'Open issues', attention: 'Needs review', failed: 'Failed', done: 'Finished', queued: 'Queued', running: 'Running', stopped: 'Stopped' })}</select>`}
        <button type="submit">Filter</button>
      </form><div class="spread"><small>${quantity(res.total, logs ? 'step' : decisions ? 'outcome' : 'document')} · Updated ${ts(state.checked)}</small>
    <div class="runButtons">${button('prevResults', 'Previous', offset ? '' : 'disabled')}${button('nextResults', 'Next', offset + 30 < res.total ? '' : 'disabled')}</div></div>
    ${cards || (decisions && !criteria.search ? '<p>No reviewed decisions yet. Each document’s outcomes appear here once its independent review is complete. Preparations and drafts are in Results.</p>' : '<p>No matching results yet.</p>')}`,
    )
    if (!logs && !decisions) $('#resultFilter').value = criteria.filter
    $('#findResult').onsubmit = (e) => {
      e.preventDefault()
      criteria = { search: $('#resultSearch').value, filter: $('#resultFilter')?.value || '' }
      inspect(id, run, section).catch(error)
    }
    if (!quiet) tab().scrollTop = 0
  }

  let textSource = '',
    historyTimer = null
  async function passes(file) {
    const n = ++loadId
    target.section = 'passes'
    const r = await api('batch-passes', { file })
    if (n !== loadId) return
    dialog(
      'Saved readings',
      `${button('backResults', '← Results')}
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
    const n = ++loadId
    target.section = 'text'
    const r = await api('batch-text', { key, page })
    if (n !== loadId) return
    textSource = key
    dialog(
      'Document text',
      `<div class="spread">${button('backResults', '← Results')}
      <div class="runButtons">${button('readPage', 'Previous', 'data-n="' + (page - 1) + '" ' + (page > 1 ? '' : 'disabled'))}<b>Page ${page} / ${r.pages}</b>
      ${button('readPage', 'Next', 'data-n="' + (page + 1) + '" ' + (page < r.pages ? '' : 'disabled'))}</div></div>
      <h3 dir="auto">${esc(r.title)}</h3><h4>Rendered page text</h4><small>Check the page image for layout, tables and missing text.</small>
      <pre dir="auto">${esc(r.native || 'No machine-readable text on this page.')}</pre><h4>Validated English</h4><pre>${esc(r.english || 'Awaiting independent translation review.')}</pre>
      ${button('source', 'Open document', 'data-key="' + esc(key) + '"')}`,
    )
  }
  async function refresh() {
    if (!visible) return
    const n = ++txn
    const s = await api('batches')
    if (n !== txn || !visible) return
    state = s
    paintStatus()
    if (
      tab().open &&
      target &&
      ['cities', 'results', 'activity', 'decisions'].includes(target.section) &&
      !$('#findResult')?.matches(':focus-within') &&
      (!$('#findResult') ||
        ($('#resultSearch').value === criteria.search &&
          ($('#resultFilter')?.value || '') === criteria.filter)) &&
      !drawer.open &&
      !window.getSelection().toString()
    ) {
      await inspect(target.id, target.run, target.section, target.offset, true)
    }
  }
  async function poll() {
    if (!visible || polling || document.hidden) return
    polling = true
    try {
      if (!tab().open || target?.section !== 'form') await refresh()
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
          if (models[prior]) el.value = prior
          else if (models['gpt-6-luna']) el.value = 'gpt-6-luna'
          effort(el, prior === el.value ? level : null)
        }
        $('#discovery').textContent = Object.keys(models).length + ' available models'
        changed()
      })
      .catch((e) => {
        if (!visible || !$('#discovery')) return
        $('#discovery').textContent = 'Sign in to Codex and refresh the model list.'
        throw e
      })
      .finally(() => {
        discovery = null
      })
    return discovery
  }
  function promptForm(title, html, action, submit) {
    target = { section: 'form' }
    loadId++
    dialog(
      title,
      `<form id="configPrompt">${html}<div class="runButtons"><button type="submit" class="primary">${action}</button>${button('dismiss', 'Cancel')}</div></form>`,
    )
    $('#configPrompt').onsubmit = async (e) => {
      e.preventDefault()
      const b = e.submitter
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
    if (cmd === 'dismiss') {
      tab().close()
      return
    }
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
      fields().maxPages.value = ''
      changed()
      return
    }
    if (cmd === 'text') return readText(key, 1)
    if (cmd === 'passes') return passes(el.dataset.file)
    if (cmd === 'backResults') return inspect(target.id, target.run, 'results', target.offset)
    if (cmd === 'readPage') return readText(textSource, Number(el.dataset.n))
    if (cmd === 'all' || cmd === 'clear') {
      if (cmd === 'all') for (const [c] of cities()) selected.add(c)
      else selected.clear()
      paintCities()
      changed()
      return
    }
    if (cmd === 'models') return $('#modelSection').scrollIntoView({ block: 'center' })
    if (cmd === 'goPreview') return $('#runForm').requestSubmit()
    if (cmd === 'reset') {
      remembered = {}
      checkedApi = null
      restore(defaults())
      configOptions()
      changed()
      return
    }
    if (cmd === 'discover') return discover()
    if (cmd === 'lookup') {
      const key = $('#lookupKey').value
      $('#lookupKey').value = ''
      const s = spec(),
        result = await api('batch-models', { service: 'responses', key }, true)
      if (!result.models.length) throw Error('No compatible API models found for this project.')
      checkedApi = result.models
      renderModelFields(s.roles, s.budget)
      changed()
      tell('Available models · ' + checkedApi.join(', '))
      return
    }
    if (cmd === 'save') {
      promptForm(
        'Save configuration',
        `<label>Configuration name<input name="name" required maxlength="80" value="${esc($('#configs').value)}"></label><p>Saving under an existing name replaces its settings. Keys are never saved.</p>`,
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
      restore({ ...b.spec, cities: matches.split(','), budget: b.budget })
      configOptions()
      changed()
      $('#runForm').scrollIntoView({ block: 'start' })
      return
    }
    if (cmd === 'start') {
      if (!preview || JSON.stringify(preview.s) !== JSON.stringify(spec()))
        throw Error('Settings changed. Preview again.')
      const { p, s } = preview,
        auth = !!$('#modelsOK')?.checked,
        paid = !!$('#chargeOK')?.checked
      if (s.service !== 'local' && !auth) throw Error('Confirm the selected model calls in Scope preview.')
      const key = $('#apiKey')?.value
      if (s.service === 'responses' && (!paid || !key))
        throw Error('Enter a project key and authorize API charges.')
      if (
        !confirm(
          'Start ' +
            quantity(p.total, 'document') +
            ' across ' +
            cityTotal(p.cities.filter((c) => c.selected).length) +
            '?\n' +
            optionsData.modes[s.mode] +
            ' · ' +
            serviceNames[s.service] +
            (s.service === 'responses' ? '\nShared API limit ' + money(s.budget) : '') +
            (s.service !== 'local'
              ? '\nThis sends the selected evidence to the listed model services.'
              : '\nPages will be prepared locally.'),
        )
      )
        return
      const out = await api(
        'batch-start',
        {
          spec: s,
          fingerprint: p.fingerprint,
          confirmed: true,
          authorizeModels: auth,
          authorizeAPI: paid,
          key,
        },
        true,
      )
      if ($('#apiKey')) $('#apiKey').value = ''
      if (visible) {
        refreshPreview()
        await refresh()
        $('#workerStatus').scrollIntoView({ block: 'center' })
        tell('Batch #' + out.batch + ' started · ' + out.documents + ' documents')
      }
      return
    }
    if (['cities', 'results', 'activity', 'decisions'].includes(cmd)) {
      criteria = { search: '', filter: '' }
      return inspect(id, run, cmd)
    }
    if (['prevResults', 'nextResults'].includes(cmd))
      return inspect(
        target.id,
        target.run,
        target.section,
        Math.max(0, target.offset + (cmd === 'prevResults' ? -30 : 30)),
      )
    if (cmd === 'budget') {
      promptForm(
        'Batch #' + id + ' · API budget',
        `<label>New batch limit (USD)<input name="amount" value="${b.budget / 1000000}" type="number" min="0.01" step="0.01" max="100000" required></label><p>${money(b.used + b.reserved)} already spent or reserved. Paused runs still need Resume.</p>`,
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
    if (cmd === 'resume' && b.needsKey) {
      promptForm(
        'Resume batch #' + id,
        `<label>Project API key<input type="password" name="key" required autocomplete="off"></label><p>Remaining batch allowance · ${money(b.budget - b.used - b.reserved)}</p><label class="check"><input type="checkbox" required>Authorize API use for the remaining work.</label>`,
        'Resume',
        async (data) =>
          control({ action: 'resume', batch: id, run, key: data.get('key'), authorizeAPI: true }),
      )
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
    if (!el || el.disabled) return
    e.preventDefault()
    el.disabled = true
    try {
      await command(el)
    } catch (ex) {
      error(ex)
    } finally {
      el.disabled = false
      if (el.id === 'pauseAll' && state)
        el.disabled = !state.batches.some((b) =>
          b.runs.some((r) => ['running', 'queued'].includes(r.state)),
        )
    }
  }
  function wire() {
    $('#batchDesk').onclick = handle
    tab().onclick = handle
    tab().onclose = () => {
      target = null
      loadId++
      tab().replaceChildren()
    }
    $('#citySearch').oninput = paintCities
    $('#cityFilter').onchange = paintCities
    $('#batchSearch').oninput = historyRows
    $('#batchStatus').onchange = historyRows
    $('#workers').onchange = async (e) => {
      try {
        await control({ action: 'workers', workers: Number(e.target.value) })
      } catch (ex) {
        error(ex)
      }
    }
    const form = $('#runForm')
    form.onsubmit = async (e) => {
      e.preventDefault()
      const b = $('#previewRun')
      b.disabled = true
      b.textContent = 'Counting…'
      try {
        await doPreview()
      } catch (ex) {
        refreshPreview()
        error(ex)
      } finally {
        b.disabled = false
        b.textContent = 'Preview scope'
      }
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
      if (el.id === 'modeSize') f.limit.disabled = el.value === 'complete'
      changed()
    }
    $('#configs').onchange = () => {
      const k = $('#configs').value
      $('#delConfig').disabled = !k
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
      optionsData = await api('batch-options')
      lastSync = info.last_sync.at
      if (!visible) return
      $('#batchDesk').innerHTML = markup()
      wire()
      configOptions()
      let old
      try {
        old = JSON.parse(sessionStorage.getItem(formKey))
      } catch {}
      restore(old || defaults())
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
    if (tab().open) tab().close()
    $('#batchDesk').replaceChildren()
  }
  return { show, hide }
})()
