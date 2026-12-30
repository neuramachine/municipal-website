'use strict'
const $ = (s) => document.querySelector(s)
const $$ = (s) => [...document.querySelectorAll(s)]
const esc = (x) =>
  String(x ?? '').replace(
    /[&<>"']/g,
    (c) => ({ '&': '&amp;', '<': '&lt;', '>': '&gt;', '"': '&quot;', "'": '&#39;' })[c],
  )
const icons = {
  queue: 'M4 4h16v16H4z M4 9h16M9 9v11',
  results: 'M4 4h16v16H4z M8 9h8m-8 5h5',
  process: 'M5 4l14 8-14 8z',
  decisions: 'M9 5H5v16h14V5h-4M9 3h6v4H9zM8 14l3 3 5-6',
  issues: 'M12 9v4m0 3v.2M10.5 4L2 19a1 1 0 0 0 1 1h18a1 1 0 0 0 1-1L13.5 4a1.8 1.8 0 0 0-3 0Z',
  search: 'M18 10.5a7.5 7.5 0 1 1-15 0 7.5 7.5 0 1 1 15 0M16 16l5 5',
  sync: 'M20 10a8 8 0 0 0-14-4l-3 3m0-5v5h5M4 14a8 8 0 0 0 14 4l3-3m0 5v-5h-5',
  Incoming: 'M3 13l4-9h10l4 9v7H3zM3 13h5l1.5 3h5l1.5-3h5',
  Translation: 'M2 6h12M8 3v3m3 0Q10 14 3 17m2-8q1 4 6 7m0 5 5-12h1l5 12m-9-4h7',
  Extraction: 'M4 9V4h5m6 0h5v5m0 6v5h-5m-6 0H4v-5m4-5h8m-8 4h5',
  Review: 'M2 12Q12-3 22 12 12 27 2 12Zm13 0a3 3 0 1 1-6 0 3 3 0 0 1 6 0',
  'On hold': 'M21 12a9 9 0 1 1-18 0 9 9 0 1 1 18 0M9.5 9v6m5-6v6',
  Reviewed: 'M21 12a9 9 0 1 1-18 0 9 9 0 1 1 18 0M8 12l3 3 5-6',
  Discovery: 'M3 4h18v5H3zM5 9v11h14V9m-9 5h4',
  file: 'M5 3h9l5 5v13H5zM14 3v6h5M9 13h6m-6 4h5',
  right: 'M9 6l6 6-6 6',
  close: 'M6 6l12 12M18 6 6 18',
  tune: 'M3 7h5m5 0h8M3 17h9m5 0h4M8 4v6h5V4zM12 14v6h5v-6z',
  clock: 'M21 12a9 9 0 1 1-18 0 9 9 0 1 1 18 0M12 7v5l3 2',
  down: 'M6 9l6 6 6-6',
  save: 'M5 3h14v18l-7-5-7 5z',
  add: 'M5 12h14M12 5v14',
  copy: 'M9 9h11v12H9zM5 15H3V3h11v2',
  open: 'M14 3h7v7m0-7L10 14m0-9H4v15h15v-6',
}
const icon = (n) => '<svg aria-hidden="true" viewBox="0 0 24 24"><path d="' + icons[n] + '"/></svg>'
const num = (n) => Number(n || 0).toLocaleString('en-US')
const stamp = (t) =>
  new Date(t * 1000).toLocaleString('en-GB', {
    month: 'short',
    day: 'numeric',
    hour: '2-digit',
    minute: '2-digit',
  })
const pill = (s, c = '') => '<span class="pill ' + c + '"><i class="dot"></i>' + esc(s) + '</span>'
const prettify = (s) => (s ? s.charAt(0).toUpperCase() + s.slice(1).replaceAll('_', ' ') : '—')
const bands = { new: 'New', priority: 'Priority', linked: 'Linked', archive: 'Archive', other: 'General' }
const tones = {
  done: 'ok',
  context: 'ok',
  hold: 'warn',
  read: 'blue',
  extract: 'violet',
  screened: '',
  inbox: '',
}
const asOptions = (obj) =>
  Object.entries(obj)
    .map(([k, v]) => '<option value="' + esc(k) + '">' + esc(v) + '</option>')
    .join('')
const options = (name, obj) => '<option value="">' + name + '</option>' + asOptions(obj)
const choices = (arr) => Object.fromEntries(arr.map((k) => [k, prettify(k)]))
const select = (id, name, obj) =>
  '<select aria-label="' + name + '" id="' + id + '">' + options(name, obj) + '</select>'
const json = (data) => '<pre>' + esc(JSON.stringify(data, null, 2)) + '</pre>'
const drawer = $('#drawer')
let info,
  view = location.hash === '#results' ? 'process' : route(),
  group = '',
  offset = 0,
  current,
  page = 1,
  seq = 0,
  requestSeq = 0,
  timer,
  msgTimer,
  result,
  filtersVersion = ''
async function api(path, params = {}, post = false) {
  const r = await fetch(
    '/api/' + path + (post ? '' : '?' + new URLSearchParams(params)),
    post
      ? { method: 'POST', headers: { 'Content-Type': 'application/json' }, body: JSON.stringify(params) }
      : {},
  )
  const v = await r.json()
  if (!r.ok) throw Error(v.error || 'Request failed')
  return v
}
function tell(msg) {
  clearTimeout(msgTimer)
  const out = drawer.open ? $('#drawer .toast') : $('#toast')
  out.hidden = false
  out.textContent = msg
  msgTimer = setTimeout(() => {
    out.hidden = true
  }, 5500)
}
function fail(e) {
  tell(e.message || String(e))
}
async function busy(el, task) {
  const before = el.innerHTML
  el.disabled = true
  el.textContent = 'Working…'
  try {
    await task()
  } catch (e) {
    fail(e)
  } finally {
    el.innerHTML = before
    el.disabled = false
  }
}
function route() {
  return ['#decisions', '#issues', '#process', '#results'].includes(location.hash)
    ? location.hash.slice(1) : 'queue'
}
function navigate(tab, source = null) {
  if (!info) return
  view = tab === 'results' ? 'process' : tab
  history.replaceState(null, '', tab === 'queue' ? '/' : '/#' + tab)
  if (view === 'process') window.processDesk.navigate(tab === 'results' ? 'results' : 'setup', source)
  group = ''
  $('#q').value = ''
  $('#city').value = ''
  $('#filterToggle').setAttribute('aria-expanded', 'false')
  filtersVersion = ''
  redraw()
  load(true)
  window.scrollTo(0, 0)
}
for (const b of $$('nav button')) {
  b.insertAdjacentHTML('afterbegin', icon(b.dataset.view))
  b.onclick = () => navigate(b.dataset.view)
}
$('#filterToggle').onclick = () => {
  const toggle = $('#filterToggle')
  toggle.setAttribute('aria-expanded', String(toggle.getAttribute('aria-expanded') !== 'true'))
  showFilters()
}
function showFilters() {
  const toggle = $('#filterToggle')
  const expanded = toggle.getAttribute('aria-expanded') === 'true'
  toggle.hidden = view !== 'queue'
  $('#stages').hidden = view !== 'queue' || !expanded
  $('#filters').hidden = view === 'queue' && !expanded
  const active = $$('#filters select').filter(el => el.value).length + Number(!!group)
  toggle.textContent = 'Filters' + (active ? ' (' + active + ')' : '')
}
function markView(tab) {
  for (const b of $$('nav button')) b.setAttribute('aria-current', String(b.dataset.view === tab))
  $('#showResults').setAttribute('aria-pressed', String(tab === 'results'))
  $('title').textContent = 'Decision desk · ' + $('nav [data-view="' + tab + '"]').textContent.trim()
}
$('#search').insertAdjacentHTML('afterbegin', icon('search'))
$('#sync').insertAdjacentHTML('afterbegin', icon('sync'))
function redraw() {
  const cnt = Object.values(info.issues).reduce((a, b) => a + b, 0)
  $('#issuesCount').textContent = num(cnt)
  const results = view === 'process' && location.hash === '#results'
  markView(results ? 'results' : view)
  $('#title').textContent = {
    queue: 'Documents',
    issues: 'Issues & gaps',
    decisions: 'Decision register',
    process: results ? 'Results' : 'Process documents',
  }[view]
  $('#intro').textContent = {
    queue:
      num(info.last_sync.sources) +
      ' sources across ' +
      Object.keys(info.cities).length +
      ' municipalities',
    decisions:
      num(info.fresh) +
      ' from this workflow · ' +
      num(info.decisions - info.fresh) +
      ' from prior research',
    issues: num(cnt) + ' open issues · Source uncertainties and research leads',
    process: '',
  }[view]
  $('#stamp').textContent = 'Last sync ' + stamp(info.last_sync.at)
  $('#stamp').title = 'Last checked ' + stamp(info.watch.checked || info.last_sync.at)
  $('#autoBar').hidden = results || !['queue', 'process'].includes(view)
  const a = info.automation
  const minutes = info.watch.interval / 60
  const cadence = minutes ? 'Checks every ' + (minutes === 1 ? 'minute' : minutes + ' min') : 'Manual sync'
  $('#autoStatus').textContent = a ? cadence + ' · ' +
    (a.enabled ? (a.armed ? 'Automatic processing on' : 'Processing paused') + ' · ' + a.note : 'Auto processing off')
    : 'Restart the Desk server to configure automation.'
  $('#jobs').textContent =
    info.open_jobs.length +
    ' open assignments · ' +
    info.open_jobs.filter((j) => j.expired).length +
    ' overdue'
  $('#connection').textContent = info.watch.error ? 'Sync needs attention' : 'Local database'
  $('.live').classList.toggle('offline', !!info.watch.error)
  $('#warning').hidden = !info.watch.error
  $('#warning').textContent = info.watch.error
  const isProcess=view==='process'
  $('#includeCollection').hidden = view !== 'queue' || info.collectionScope
  document.body.classList.toggle('processing',isProcess)
  $('#batchDesk').hidden=!isProcess
  $('.sheet').hidden=isProcess
  $('#stages').hidden = true
  if(isProcess){window.processDesk.show();return}
  window.processDesk.hide()
  const stageBar = $('#stages')
  const left = stageBar.scrollLeft
  stageBar.innerHTML =
    view === 'queue'
      ? Object.entries(info.groups)
          .map(([label, stages]) => {
            const total = stages.reduce((n, k) => n + (info.stages[k] || 0), 0)
            const title = stages.map((k) => info.stages_map[k] + ' ' + num(info.stages[k])).join(' · ')
            return (
              '<button data-group="' +
              label +
              '" title="' +
              esc(title) +
              '" aria-pressed="' +
              (group === label) +
              '"><span>' +
              icon(label) +
              label +
              '</span><strong>' +
              num(total) +
              '</strong></button>'
            )
          })
          .join('')
      : ''
  stageBar.scrollLeft = left
  for (const b of $$('#stages button'))
    b.onclick = () => {
      group = group === b.dataset.group ? '' : b.dataset.group
      $('#stage').value = ''
      redraw()
      load(true)
    }
  const signature = view + info.categories.join() + JSON.stringify(info.cities)
  if (signature !== filtersVersion) {
    const prev = Object.fromEntries($$('#filters select').map((s) => [s.id, s.value]))
    const filter = $('#filters')
    const city = $('#city').value
    $('#city').innerHTML = options('All municipalities', info.cities)
    if (Object.hasOwn(info.cities, city)) $('#city').value = city
    if (view === 'queue')
      filter.innerHTML =
        '<select aria-label="Coverage target" id="gap">' + options('All eligible years', info.targets) + '</select>' +
        select('band', 'All queues', bands) +
        select('stage', 'All stages', info.stages_map) +
        select('only', 'All sources', {
          issues: 'Open issues',
          blocked: 'Blocking issues',
          workers: 'Assigned',
          images: 'No indexed text',
        })
    if (view === 'decisions')
      filter.innerHTML =
        select('code', 'All outcomes', choices(info.codes)) +
        select('generation', 'All reviews', { new: 'New workflow', legacy: 'Prior research' })
    if (view === 'issues')
      filter.innerHTML =
        select('category', 'All categories', choices(info.categories)) +
        select('status', 'Open issues', {
          blocked: 'Blocking issues',
          closed: 'Resolved',
          all: 'All issues',
        })
    $('#q').placeholder = {
      queue: 'Search titles or document IDs',
      issues: 'Search issues or document IDs',
      decisions: 'Search decisions, topics or identifiers',
    }[view]
    for (const s of $$('#filters select')) {
      if (prev[s.id]) s.value = prev[s.id]
      s.onchange = () => {
        if (s.id === 'stage') {
          group = ''
          redraw()
        }
        load(true)
      }
    }
    filtersVersion = signature
  }
}
function cells(r) {
  const city = '<span class="truncate">' + esc(info.cities[r.city] || 'Unlinked') + '</span>'
  const title = (a, b) =>
    '<div><b class="truncate" dir="auto">' +
    esc(a) +
    '</b><span dir="auto" class="sub truncate">' +
    esc(b) +
    '</span></div>'
  if (view === 'decisions')
    return (
      title(r.label, r.body) +
      city +
      '<span>' +
      esc(r.day || 'Undated') +
      '</span><span>' +
      pill(prettify(r.code), r.code === 'approved' ? 'ok' : 'blue') +
      '</span><span class="sub">' +
      (r.blocked ? 'Blocked' : r.legacy ? 'Prior research' : 'New workflow') +
      '</span>'
    )
  if (view === 'issues')
    return (
      title(r.note, r.title) +
      city +
      '<span>' +
      esc(r.category) +
      '</span><span>' +
      pill(r.closed ? 'Resolved' : r.blocking ? 'Blocking' : 'Open', r.closed ? 'ok' : 'warn') +
      '</span><span>' +
      esc(prettify(r.origin)) +
      '</span>'
    )
  return (
    '<div class="cell"><span class="file ' +
    esc(r.format) +
    '">' +
    icon('file') +
    esc(r.format.toUpperCase()) +
    '</span><div><b class="truncate" dir="auto">' +
    esc(r.title) +
    '</b><span class="code sub truncate">' +
    esc(r.doc) +
    '</span></div></div>' +
    city +
    '<span title="' +
    (r.physical ? 'Rendered pages' : 'Catalogue count') +
    '">' +
    esc(r.physical || r.indexed || '—') +
    '</span><span class="' +
    esc(r.band) +
    '">' +
    bands[r.band] +
    '</span><span>' +
    pill(
      r.blocked ? 'Blocked' : info.stages_map[r.stage],
      r.blocked ? 'warn' : (tones[r.stage] ?? 'violet'),
    ) +
    (r.worker ? '<small class="truncate">' + esc(r.worker) + '</small>' : '') +
    '</span><span>' +
    (r.gaps ? pill(r.gaps, 'warn') : '<span class="muted">—</span>') +
    '</span>'
  )
}
async function load(reset = false) {
  if(view==='process'){seq++;return}
  showFilters()
  if (reset) offset = 0
  const n = ++seq,
    query = { view, offset, q: $('#q').value, city: $('#city').value, group }
  for (const s of $$('#filters select')) query[s.id] = s.value
  try {
    const r = await api('list', query)
    if (n !== seq) return
    result = r
    if (offset && !r.rows.length) return load(true)
    const name = { queue: 'sources', decisions: 'outcomes', issues: 'issues' }[view]
    $('#count').textContent = num(r.total) + ' ' + name + (group ? ' · ' + group : '')
    $('#hint').textContent = {
      queue:
        num(info.progress.priority_pending) +
        ' priority sources pending · ' +
        num(info.progress.indexed_pages) +
        ' indexed pages',
      decisions: 'Outcomes include referrals, discussion and reports',
      issues: 'A reference is a lead until confirmed',
    }[view]
    const labels = {
      queue: ['Document', 'Municipality', 'Pages', 'Queue', 'Stage', 'Issues'],
      issues: ['Issue', 'Municipality', 'Category', 'Status', 'Origin'],
      decisions: ['Decision or item', 'Municipality', 'Meeting', 'Outcome', 'Review'],
    }[view]
    $('#rows').innerHTML =
      '<div class="line labels ' +
      view +
      '">' +
      labels.map((x) => '<span>' + x + '</span>').join('') +
      '<span></span></div>' +
      (r.rows
        .map(
          (row, index) =>
            '<button class="line ' +
            view +
            '" data-row="' +
            index +
            '" ' +
            (row.key ? '' : 'disabled') +
            '>' +
            cells(row) +
            '<span class="chev">' +
            icon('right') +
            '</span></button>',
        )
        .join('') ||
        '<div class="empty"><h3>No matching ' +
          name +
          '</h3>Try another stage or reset your filters.</div>')
    $('#range').textContent = r.total
      ? num(offset + 1) + '–' + num(offset + r.rows.length) + ' of ' + num(r.total)
      : '0 results'
    $('#prev').disabled = !offset
    $('#next').disabled = offset + r.rows.length >= r.total
  } catch (e) {
    fail(e)
  }
}
async function update() {
  try {
    info = await api('info')
    redraw()
    await load()
  } catch (e) {
    $('#warning').hidden = false
    $('#warning').textContent = 'Local desk unavailable. ' + e.message
  }
}
$('#q').oninput = () => {
  clearTimeout(timer)
  timer = setTimeout(() => load(true), 240)
}
$('#city').onchange = () => load(true)
$('#clear').onclick = () => {
  group = ''
  for (const el of $$('.tools select, #q')) el.value = ''
  redraw()
  load(true)
}
for (const k of ['next', 'prev'])
  $('#' + k).onclick = () => {
    offset += result.limit * (k === 'next' ? 1 : -1)
    load()
    $('.sheet').scrollIntoView()
  }
const autoDialog = $('#automation')
let autoRef
function autoFields() {
  const enabled = $('#autoRun').checked
  const timed = enabled && $('#autoSchedule').value === 'hours'
  $('#autoOptions').hidden = !enabled
  $('#autoWindow').hidden = !timed
  $('#autoLimit').required = $('#autoConsent').required = enabled
  $('#autoLimit').disabled = !enabled
  $('#autoKey').required = enabled && !autoRef
  $('#autoStart').required = $('#autoEnd').required = timed
  $('#autoSave').textContent = enabled ? 'Enable automation' : 'Save settings'
  $('#autoNote').textContent = !enabled && info.automation.enabled
    ? 'Saving pauses automatic work at the next safe step. Turning it back on starts with new arrivals only.'
    : info.automation.enabled ? 'Includes pending originals since the last activation.'
    : 'Only originals added after activation qualify. Existing files stay available for manual batches.'
}
$('#openAutomation').onclick = () => {
  const s = info.automation
  if (!s) return tell('Restart the Desk server to load Automation.')
  $('#monitor').value = s.interval
  $('#autoCities').checked = s.expand
  $('#autoRun').checked = s.enabled
  $('#autoLimit').value = s.daily ? s.daily / 1e6 : ''
  $('#autoSchedule').value = s.start ? 'hours' : 'now'
  $('#autoStart').value = s.start || '22:00'
  $('#autoEnd').value = s.end || '06:00'
  autoRef = localStorage.getItem('desk-mac-key-v1')
  $('#autoKey').disabled = !!autoRef
  $('#autoKey').placeholder = autoRef ? 'Collection Desk · Mac Keychain' : 'sk-…'
  $('#autoConsent').checked = false
  $('#autoUsage').textContent = 'Automatic runs today · $' + (s.used / 1e9).toFixed(4) +
    ' spent · $' + (s.reserved / 1e9).toFixed(4) + ' reserved'
  $('#autoError').hidden = true
  autoFields()
  autoDialog.showModal()
  autoDialog.scrollTop = 0
}
$('#autoRun').onchange = $('#autoSchedule').onchange = autoFields
$('#autoCancel').onclick = $('#closeAutomation').onclick = () => autoDialog.close()
autoDialog.oncancel = (e) => { if ($('#autoSave').disabled) e.preventDefault() }
autoDialog.onclose = () => { $('#autoKey').value = ''; autoRef = null }
$('#autoForm').onsubmit = async (event) => {
  event.preventDefault()
  const enabled = $('#autoRun').checked
  const timed = enabled && $('#autoSchedule').value === 'hours'
  const consent = enabled && $('#autoConsent').checked
  const body = {
    interval: Number($('#monitor').value), expand: $('#autoCities').checked, enabled,
    daily: enabled ? Math.round(Number($('#autoLimit').value) * 1e6) : info.automation.daily,
    start: enabled ? (timed ? $('#autoStart').value : '') : info.automation.start,
    end: enabled ? (timed ? $('#autoEnd').value : '') : info.automation.end,
    confirmed: consent, authorizeModels: consent, authorizeAPI: consent,
  }
  $('#autoSave').disabled = $('#autoCancel').disabled = $('#closeAutomation').disabled = true
  try {
    if (enabled) {
      if (autoRef !== localStorage.getItem('desk-mac-key-v1')) throw Error('Key changed. Reopen Automation.')
      if (autoRef) body.tabRef = autoRef
      else body.key = $('#autoKey').value.trim()
    }
    await api('automation', body, true)
    autoDialog.close()
    await update()
    tell('Automation settings saved.')
  } catch (e) {
    $('#autoError').hidden = false
    $('#autoError').textContent = e.message
    $('#autoError').scrollIntoView({block: 'nearest'})
  } finally {
    $('#autoSave').disabled = $('#autoCancel').disabled = $('#closeAutomation').disabled = false
  }
}
function syncQueue(button, collectionAuthorities) {
  return busy(button, async () => {
    const v = await api('sync', {collectionAuthorities}, true)
    await update()
    tell('Sync complete. ' + v.added + ' added, ' + v.changed + ' changed, ' + v.retired + ' retired.')
  })
}
$('#sync').onclick = () => syncQueue($('#sync'), false)
$('#includeCollection').onclick = () => {
  if (confirm('Include all approved Collection Desk municipalities in this work queue and future syncs?' +
      (info.automation?.armed ? ' New eligible documents can start paid automatic runs.' : ' This starts no extraction.')))
    syncQueue($('#includeCollection'), true)
}
$('#rows').onclick = (e) => {
  const b = e.target.closest('[data-row]')
  if (!b) return
  const row = result.rows[Number(b.dataset.row)]
  openSource(row.key, view === 'queue' ? '' : view + '-' + row.id, row.page || 1)
}

function record(row) {
  const v = row.data
  const evidence = (v.proof || [])
    .map(
      (p) =>
        '<blockquote><button class="link" data-page="' +
        esc(p.page) +
        '">Page ' +
        esc(p.page) +
        '</button><br>' +
        esc(p.quote) +
        '</blockquote>',
    )
    .join('')
  const pages = (v.pages || [])
    .map((p) => '<button class="link" data-page="' + esc(p) + '">Page ' + esc(p) + '</button>')
    .join(' ')
  const alt = v.edition_evidence
  return (
    '<section class="entry" id="decisions-' +
    esc(row.id) +
    '">' +
    pill(prettify(row.code), 'ok') +
    '<h4 dir="auto">' +
    esc(row.title) +
    '</h4><p dir="auto">' +
    esc(v.summary || v.summary_he || '') +
    '</p>' +
    (v.warning ? '<p class="notice">' + esc(v.warning) + '</p>' : '') +
    (alt && alt.key
      ? '<button class="link" data-source="' +
        esc(alt.key) +
        '">Compare other edition · Page ' +
        esc(alt.page) +
        '</button><blockquote dir="auto">' +
        esc(alt.excerpt) +
        '</blockquote>'
      : '') +
    (v.question ? '<p class="sub">' + esc(v.question) + '</p>' : '') +
    '<div class="sub">' +
    esc((v.topics || v.topic_ids || []).map(prettify).join(' · ')) +
    '</div>' +
    (v.source_text_he ? '<blockquote dir="auto">' + esc(v.source_text_he) + '</blockquote>' : '') +
    pages +
    evidence +
    (v.gaps || []).map((g) => '<p class="sub">' + esc(g) + '</p>').join('') +
    '<details><summary>Evidence and fields</summary>' +
    json(v) +
    '</details></section>'
  )
}
function gap(i) {
  return (
    '<section class="entry" id="issues-' +
    i.id +
    '"><div class="spread"><b>' +
    esc(i.category) +
    '</b>' +
    pill(i.closed ? 'Resolved' : i.blocking ? 'Blocking' : 'Open', i.closed ? 'ok' : 'warn') +
    '</div><p dir="auto">' +
    esc(i.note) +
    '</p>' +
    '<div class="sub">#' +
    i.id +
    ' · ' +
    esc(prettify(i.origin)) +
    (i.page ? ' · Page ' + i.page : '') +
    (i.item ? ' · ' + esc(i.item) : '') +
    '</div>' +
    (i.target
      ? '<button class="link" data-source="' +
        esc(i.target) +
        '">Inspect linked source ' +
        icon('open') +
        '</button>'
      : '') +
    (i.closed
      ? '<p>Resolution · ' + esc(i.resolution) + '</p>'
      : i.origin === 'manual'
        ? '<form data-close="' +
          i.id +
          '"><div class="flex"><input required maxlength="2000" aria-label="Resolution" placeholder="How was this resolved?"><button class="mini">Resolve</button></div></form>'
        : '') +
    '</section>'
  )
}
function worker(d) {
  const blocking = d.issues.find((i) => i.blocking && !i.closed)
  if (!d.active)
    return '<div class="notice">This version is no longer in the catalogue. Its history has been retained.</div>'
  let action = ''
  if (d.batch?.length)
    action='<p>Assigned to batch #'+num(d.batch[0].batch)+' · '+esc(prettify(d.batch[0].state))+'</p>'
  else if (d.can_prepare)
    action =
      '<div class="actions"><button id="prepare" class="primary">' +
      icon('file') +
      (d.stage === 'hold' ? 'Retry preparation' : 'Prepare pages') +
      '</button><small>Creates local review files</small></div>'
  else if (d.command)
    action =
      '<details id="manualClaim"><summary>Manual assignment</summary><p>Use a unique worker ID. Independent reviewers must work in a separate, blind context.</p><div class="flex"><input id="actor" aria-label="Worker ID" placeholder="Worker ID" maxlength="64"><button id="copy" class="primary">' +
      icon('copy') +
      'Copy claim</button></div><pre id="command">' +
      esc(d.command) +
      ' WORKER_ID</pre></details>'
  else if (d.jobs.length)
    action =
      '<p>Assigned to ' +
      esc(d.jobs[0].actor) +
      ' · ' +
      (Date.now() > d.jobs[0].expires * 1000 ? 'Overdue since ' : 'Due ') +
      stamp(d.jobs[0].expires) +
      '</p>'
  else if (d.stage === 'screened')
    action = '<p>Previously screened for discovery. No decision extracted here.</p>'
  return (
    (blocking ? '<div class="notice">Blocked · ' + esc(blocking.note) + '</div>' : '') +
    '<section class="card"><div class="spread"><h3>' +
    esc(info.stages_map[d.stage]) +
    '</h3><small>' +
    esc(
      d.rules === 'revision-29' ? 'Prior research' : d.kind ? prettify(d.kind) : bands[d.band] + ' queue',
    ) +
    '</small></div>' +
    (d.meeting
      ? '<p dir="auto">' +
        esc([d.meeting.authority, d.meeting.number, d.meeting.date].filter(Boolean).join(' · ')) +
        '</p>'
      : '') +
    (d.summary ? '<p class="sub" dir="auto">' + esc(d.summary) + '</p>' : '') +
    action +
    '</section>'
  )
}
const maxPage = () => current.physical || current.indexed || 1
function showPage(n, focus = true) {
  const box = $('#evidence')
  if (!box) {
    tell('No local preview for this source. Check the original or prepare the document first.')
    return
  }
  if (!Number.isInteger(n) || n < 1 || n > maxPage()) {
    tell('Invalid page number')
    return
  }
  box.open = true
  page = n
  $('#page').value = n
  $('#pagePrev').disabled = n === 1
  $('#pageNext').disabled = n === maxPage()
  const img = $('#preview')
  img.hidden = false
  $('#previewError').hidden = true
  img.onerror = () => {
    img.hidden = true
    $('#previewError').hidden = false
  }
  img.src = '/api/page?' + new URLSearchParams({ key: current.key, page: n })
  $('#full').href = img.src
  if (focus) box.scrollIntoView({ block: 'start' })
}
async function openSource(key, focus = '', n = 1) {
  const id = ++requestSeq
  try {
    const d = await api('source', { key })
    if (id !== requestSeq) return
    current = d
    // New arrivals have no classification yet. The batch preview checks the live permissions.
    const canExtract = view === 'queue' && d.active && d.doc && !d.sealed && d.kind !== 'archive_context' &&
      !d.batch?.length && !d.jobs.length && !d.issues.some(i => i.blocking && !i.closed) &&
      ['pdf', 'png', 'jpg', 'jpeg', 'tif', 'tiff', 'bmp'].includes(d.format)
    const canPreview = d.active && !d.sealed && (d.manifest || d.format === 'pdf')
    const link = /^https?:\/\//i.test(d.url)
      ? '<a target="_blank" rel="noopener noreferrer" href="' +
        esc(d.url) +
        '">Original source ' +
        icon('open') +
        '</a>'
      : ''
    const evidence = canPreview
      ? '<details id="evidence"><summary>Source pages</summary><div class="body"><div class="flex previewbar"><button id="pagePrev" aria-label="Previous page">−</button><input id="page" aria-label="Page" type="number" value="1" min="1" max="' +
        maxPage() +
        '"><span>of ' +
        maxPage() +
        '</span><button id="pageNext" aria-label="Next page">+</button><a id="full" target="_blank" rel="noopener">Full size ' +
        icon('open') +
        '</a></div><a id="imgLink"><img id="preview" alt="Original page"></a><p class="notice" id="previewError" hidden>Page unavailable. Check the local source and its recorded hash.</p></div></details>'
      : ''
    drawer.innerHTML =
      '<div class="top spread"><div class="flex"><strong>' +
      esc(info.cities[d.city]) +
      '</strong>' +
      pill(info.stages_map[d.stage], tones[d.stage] ?? 'violet') +
      '</div><button id="dismiss" aria-label="Close document">' +
      icon('close') +
      '</button></div>' +
      '<div class="inside"><h2 dir="auto" id="docTitle">' +
      esc(d.title) +
      '</h2><div class="sub">' +
      esc(d.doc) +
      ' · ' +
      esc(d.format.toUpperCase()) +
      ' · ' +
      (d.physical || d.indexed || 'Unknown') +
      ' ' +
      (d.physical ? 'rendered' : 'indexed') +
      ' page' +
      ((d.physical || d.indexed) === 1 ? '' : 's') +
      (d.physical && d.physical !== d.indexed ? ' · ' + num(d.indexed) + ' indexed' : '') +
      '</div>' +
      (d.coverage.length ? '<div class="sub">Collection Desk coverage · ' +
        d.coverage.map(c => esc(c.label + ' · ' + c.years.join(', ') + ' · ' + c.source)).join('<br>') + '</div>'
        : d.sealed ? '<div class="notice">Sealed original</div>' : '') +
      (d.archiveRole ? '<div class="sub">Archive description · ' + esc(d.archiveRole) + '</div>' : '') +
      (d.collectionObservations?.length
        ? '<details id="collectionNotes"><summary>Collection Desk observations</summary><div class="body">' +
          '<p>These observations are unverified. Check the original before using any detail.</p>' +
          d.collectionObservations.map(v => '<p dir="auto">' + esc(v.reason) +
            '</p><small>' + esc(v.sources.join(', ')) + '</small>').join('') + '</div></details>'
        : '') +
      '<div class="actions">' +
      (canExtract ? '<button id="extractOne" class="primary">Extract decisions</button>' : '') +
      (canPreview ? '<button id="jump">' + icon('file') + 'View pages</button>' : '') +
      (d.active ? '<button id="log">' + icon('add') + 'Log issue</button>' : '') +
      (d.active &&
      d.records.some((r) => r.data.facts?.some((f) => ['identifier', 'reference'].includes(f.kind)))
        ? '<button id="autoFind">' + icon('search') + 'Find references</button>'
        : '') +
      link +
      '</div>' +
      worker(d) +
      evidence +
      (d.active
        ? '<details id="newNote"><summary>Log an issue or link a source</summary><form id="note" class="body">' +
          '<div class="fields"><label>Category<select name="category">' +
          asOptions(choices(info.note_choices)) +
          '</select></label><label>Page<input name="page" type="number" min="1" ' +
          (d.physical ? 'max="' + d.physical + '"' : '') +
          '></label><label>Item ID or reference<input name="item" maxlength="200"></label></div>' +
          '<label>Problem or missing evidence<textarea name="note" required rows="3" dir="auto" maxlength="20000" placeholder="Describe the gap and what could resolve it"></textarea></label>' +
          '<label>Related document ID or key<input name="target" maxlength="100" placeholder="Optional"></label>' +
          '<details id="lookup"><summary>Find related pages in ' +
          esc(info.cities[d.city]) +
          '</summary><p class="sub">Search within the municipal text index. Inspect the original before relying on a match.</p><div class="flex"><input aria-label="Reference search" placeholder="Number, entity or place" dir="auto" id="term"><button type="button" id="find">Find</button></div><div id="hits"></div></details>' +
          '<div class="actions spread"><label class="check"><input type="checkbox" name="block"> Block work and export</label><button class="primary">Save issue</button></div></form></details>'
        : '') +
      (d.records.length
        ? '<details id="items" open><summary>Outcomes · ' +
          d.records.length +
          '</summary><div class="body">' +
          d.records.map(record).join('') +
          '</div></details>'
        : '') +
      '<details id="issues" ' +
      (d.issues.length && !d.records.length ? 'open' : '') +
      '><summary>Issues · ' +
      d.issues.filter((i) => !i.closed).length +
      ' open</summary><div class="body">' +
      (d.issues.map(gap).join('') || 'No recorded issues.') +
      '</div></details>' +
      (d.incoming.length
        ? '<details><summary>Referenced by · ' +
          d.incoming.length +
          '</summary>' +
          d.incoming
            .map(
              (a) =>
                '<p><button class="link" data-source="' +
                esc(a.key) +
                '">' +
                esc(a.title) +
                '</button> ' +
                esc(a.note) +
                '</p>',
            )
            .join('') +
          '</details>'
        : '') +
      '<details><summary>Review history & provenance</summary><div class="body"><small>Source SHA-256</small><p class="code">' +
      esc(d.sha) +
      '</p>' +
      (d.meeting ? json(d.meeting) : '') +
      d.outcomes
        .map(
          (x) =>
            '<div class="entry"><b>' +
            esc(prettify(x.phase)) +
            ' ' +
            (x.unit || '') +
            ' · ' +
            esc(prettify(x.result)) +
            '</b><p>' +
            esc(x.reason) +
            '</p></div>',
        )
        .join('') +
      d.events
        .map(
          (x) =>
            '<div class="entry"><b>' +
            esc(x.event) +
            '</b><small> · ' +
            stamp(x.at) +
            '</small><p>' +
            esc(x.detail) +
            '</p></div>',
        )
        .join('') +
      '</div></details></div><div class="toast" role="status" hidden></div>'
    if (!drawer.open) drawer.showModal()
    drawer.scrollTop = 0
    $('#dismiss').onclick = () => drawer.close()
    if (canExtract) $('#extractOne').onclick = () => {
      drawer.close()
      navigate('process', d)
    }
    if (canPreview) {
      $('#jump').onclick = () => showPage(n)
      $('#evidence').ontoggle = () => {
        if ($('#evidence').open && !$('#preview').getAttribute('src')) showPage(n, false)
      }
      $('#pagePrev').onclick = () => showPage(page - 1, false)
      $('#pageNext').onclick = () => showPage(page + 1, false)
      $('#page').onchange = (e) => showPage(Number(e.target.value), false)
    }
    if ($('#prepare'))
      $('#prepare').onclick = () =>
        busy($('#prepare'), async () => {
          try {
            await api('prepare', { key }, true)
          } finally {
            await update()
            if (drawer.open && current.key === key) await openSource(key)
          }
        })
    if ($('#copy')) {
      $('#actor').oninput = () => {
        $('#command').textContent = d.command + ' ' + ($('#actor').value || 'WORKER_ID')
      }
      $('#copy').onclick = async () => {
        if (!/^[a-zA-Z0-9_.-]{1,64}$/.test($('#actor').value))
          return tell('Use letters, numbers, hyphens, periods or underscores for the ID.')
        try {
          await navigator.clipboard.writeText($('#command').textContent)
          tell('Claim command copied')
        } catch {
          tell('Select and copy the command below.')
        }
      }
    }
    if (d.active) wireNotes(d)
    for (const b of $$('[data-source]')) b.onclick = () => openSource(b.dataset.source)
    for (const b of $$('[data-page]')) b.onclick = () => showPage(Number(b.dataset.page))
    const target = focus && document.getElementById(focus)
    if (target) {
      target.closest('details').open = true
      target.classList.add('focus')
      target.scrollIntoView({ block: 'center' })
    }
  } catch (e) {
    fail(e)
  }
}
function wireNotes(d) {
  const form = $('#note')
  $('#log').onclick = () => {
    $('#newNote').open = true
    $('#newNote').scrollIntoView({ block: 'center' })
    form.elements.note.focus()
  }
  form.onsubmit = (e) => {
    e.preventDefault()
    busy(e.submitter, async () => {
      const result = await api(
        'issue',
        { key: d.key, ...Object.fromEntries(new FormData(form)), block: form.elements.block.checked },
        true,
      )
      await update()
      if (drawer.open) await openSource(d.key, 'issues-' + result.id)
      tell('Issue #' + result.id + ' saved')
    })
  }
  for (const f of $$('[data-close]'))
    f.onsubmit = (e) => {
      e.preventDefault()
      busy(e.submitter, async () => {
        await api('close', { id: f.dataset.close, resolution: f.querySelector('input').value }, true)
        await update()
        if (drawer.open) await openSource(d.key, 'issues-' + f.dataset.close)
        tell('Resolution saved')
      })
    }
  $('#term').onkeydown = (e) => {
    if (e.key === 'Enter') {
      e.preventDefault()
      $('#find').click()
    }
  }
  const listHits = (hits) => {
    if (!drawer.open || current.key !== d.key) return
    $('#hits').innerHTML =
      hits
        .map(
          (x, i) =>
            '<button type="button" data-hit="' +
            i +
            '"><b dir="auto">' +
            esc(x.title) +
            '</b><div class="sub">' +
            esc(x.term) +
            ' · ' +
            esc(x.document_id) +
            ' · Page ' +
            x.page +
            '</div><p dir="auto">' +
            esc(x.snippet) +
            '</p><strong>Use as lead</strong></button>',
        )
        .join('') || '<p>No other sources found in this set of matches.</p>'
    for (const b of $$('[data-hit]'))
      b.onclick = () => {
        const h = hits[b.dataset.hit]
        form.elements.target.value = h.document_id
        form.elements.category.value = 'Reference'
        $('#lookup').open = false
        if (!form.elements.note.value)
          form.elements.note.value =
            'Check ' + h.term + ' against ' + h.document_id + ', indexed page ' + h.page + '.'
        if (!form.elements.item.value && h.items?.length) form.elements.item.value = h.items.join(', ')
        form.elements.note.focus()
      }
  }
  $('#find').onclick = () =>
    busy($('#find'), async () => {
      const term = $('#term').value
      listHits(
        (await api('find', { city: d.city, q: term }))
          .filter((h) => h.key !== d.key)
          .map((h) => ({ ...h, term })),
      )
    })
  if ($('#autoFind'))
    $('#autoFind').onclick = () =>
      busy($('#autoFind'), async () => {
        const leads = await api('leads', { key: d.key })
        if (!drawer.open || current.key !== d.key) return
        $('#newNote').open = true
        $('#lookup').open = true
        listHits(
          leads.flatMap((row) =>
            row.candidates.map((hit) => ({ ...hit, term: row.term, items: row.items })),
          ),
        )
        $('#lookup').scrollIntoView({ block: 'center' })
      })
}
drawer.onclose = () => {
  requestSeq++
  current = null
}
window.addEventListener('hashchange', () => {
  if (info) navigate(route())
})
update()
setInterval(() => {
  if (!document.hidden && !drawer.open && !document.activeElement.matches('input,select,textarea')) update()
}, 30000)
