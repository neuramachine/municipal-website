'use strict'
const $ = id => document.getElementById(id)
const all = selector => [...document.querySelectorAll(selector)]
const esc = value => String(value ?? '').replace(/[&<>"']/g, c =>
  ({'&':'&amp;', '<':'&lt;', '>':'&gt;', '"':'&quot;', "'":'&#39;'})[c])
const n = value => value.toLocaleString('en-US')
const usd = value => '$' + value.toLocaleString('en-US',{minimumFractionDigits:2, maximumFractionDigits:9})
const sourceName = name => ({site:'Council decision', desk:'Decision desk', official_web:'Official page'})[name]
const tag = state => {
  const color = ({Approved:'ok', Reused:'ok', Review:'violet', Processing:'blue', Waiting:'blue'})[state] || 'warn'
  return `<span class="tag ${color}">${esc(state)}</span>`
}
const original = (doc,page) => `<a href="/context-api/corpus-source/${encodeURIComponent(doc)}#page=${Number(page)}" target="_blank" rel="noopener">Original ↗</a>`
const versionName = id => state.versions.find(item => item.id === id)?.label
let state, plan, selected, messageTimer, loading = false, offset = 0
const pageSize = 15

function tell(text) {
  clearTimeout(messageTimer)
  $('toast').textContent = text
  $('toast').hidden = false
  messageTimer = setTimeout(() => { $('toast').hidden = true }, 5000)
}
async function api(action, data) {
  const response = await fetch(action, data ? {
    method: 'POST', headers: {'Content-Type':'application/json'}, body: JSON.stringify(data)
  } : {})
  if ([401,403].includes(response.status)) {
    location.replace('../#desk')
    throw Error('Please sign in again.')
  }
  const result = await response.json()
  if (!response.ok) throw Error(result.error || 'The desk is unavailable. Try refreshing.')
  return result
}
function fail(error) {
  $('warning').hidden = false
  $('warning').textContent = error.message || 'Operation failed.'
  $('warning').scrollIntoView({block:'nearest'})
}
async function run(task) {
  if (loading) return tell('Please wait for the current operation to finish.')
  $('warning').hidden = true
  loading = true
  $('workspace').setAttribute('aria-busy','true')
  const button = document.activeElement
  if (button?.matches('button')) button.setAttribute('aria-busy', 'true')
  try { await task() }
  catch (error) { fail(error) }
  finally {
    loading = false
    $('workspace').removeAttribute('aria-busy')
    button?.removeAttribute('aria-busy')
  }
}
function show(name) {
  for (const tab of all('[data-panel]')) {
    const on = tab.dataset.panel === name
    tab.setAttribute('aria-pressed', String(on))
    $(tab.dataset.panel).hidden = !on
  }
}
for (const tab of all('[data-panel]')) tab.onclick = () => show(tab.dataset.panel)
function resetPlan() {
  plan = null
  $('authorize').hidden = $('batch-preview').hidden = true
  $('start').disabled = true
  $('paid').checked = false
}
function matching() {
  const term = $('term').value.trim().toLowerCase(), filter = $('filter').value, origin = $('origin').value
  return state.records.filter(r =>
    (!filter || (filter === 'Pilot' ? r.pilot : r.state === filter)) &&
    (!origin || (origin === 'decision' ? r.source !== 'official_web' : r.source === origin)) &&
    [r.id,r.doc,r.subject].some(s => s.toLowerCase().includes(term)))
}
function list(reset = false) {
  if (reset) offset = 0
  const rows = matching()
  if (offset >= rows.length) offset = 0
  const visible = rows.slice(offset,offset+pageSize)
  $('total').textContent = `${n(rows.length)} records · ${n(new Set(rows.map(r => r.doc)).size)} documents`
  $('listing').innerHTML = visible.map(r => `<button class="record" data-key="${esc(r.key)}">
    <span class="spread">${sourceName(r.source)}${r.pilot ? ' · Pilot' : ''} ${tag(r.state)}</span>
    <strong dir="auto">${esc(r.subject)}</strong><small>${esc(r.doc)} · p. ${esc(r.pages.join(', '))}</small>
    </button>`).join('') || '<div class="empty">No matching records.</div>'
  $('listing').scrollTop = 0
  $('prev').disabled = !offset
  $('next').disabled = offset + pageSize >= rows.length
  $('range').textContent = `${rows.length ? offset+1 : 0}–${offset+visible.length} of ${rows.length}`
  if (!visible.some(r => r.key===selected)) selected = visible[0]?.key
  return inspect(selected)
}
async function inspect(key, scroll = false) {
  selected = key
  for (const b of all('[data-key]')) b.setAttribute('aria-pressed', String(b.dataset.key === key))
  $('detail').textContent = key ? 'Loading source passages…' : 'Choose a record to inspect the source.'
  if (!key) return
  const row = state.records.find(r => r.key === key)
  const d = await api('detail', {id:key})
  if (selected !== key) return
  const lines = entries => entries.map(q => `<div class="question-line" dir="auto">${esc(q)}</div>`).join('')
  const generated = d.attempts.map(t => {
    const wording = t.wording
    return `<div class="meta">Job ${t.job} · ${esc(t.stage)} · ${esc(t.problem ?? 'Processing')}</div>
      ${wording ? lines(wording.questions) : ''}
      ${wording?.aliases.length ? `<p dir="auto">${esc(wording.aliases.join(' · '))}</p>` : ''}`
  }).join('')
  $('detail').innerHTML = `<div class="spread"><span class="subhead">${sourceName(row.source)}</span>${tag(row.state)}</div>
    <h2 dir="auto">${esc(row.subject)}</h2>
    <div class="meta">${esc(row.doc)} · p. ${esc(row.pages.join(', '))} ${original(row.doc,row.pages[0])}</div>
    <small>Record · ${esc(row.id)}</small>
    ${d.existing.length ? '<h3>Existing questions</h3>'+lines(d.existing) : ''}
    <h3>Generated questions</h3>
    ${generated || `<p>${d.existing.length ? 'This record already has questions. No upload is needed.' : 'No wording has been generated yet.'}</p>`}
    ${d.review ? `<p>${esc(d.review.reviewer)} · ${esc(d.review.reason)} · ${esc(d.review.reference)}</p>`
                : row.state==='Review' ? '<p>Pending independent source review. Excluded from search builds.</p>' : ''}
    <h3>Original passages · ${d.passages.length}</h3>
    <div class="passages">${d.passages.map(p => `<small>p. ${esc(p.pages.join(', '))} · Passage ${p.row}</small>
      <div class="passage" dir="auto">${esc(p.text)}</div>`).join('')}</div>`
  if (scroll && matchMedia('(max-width:900px)').matches) $('detail').scrollIntoView({block:'start'})
}
$('listing').onclick = event => {
  const button = event.target.closest('[data-key]')
  if (button) inspect(button.dataset.key, true).catch(fail)
}
for (const id of ['filter','origin','term']) $(id).oninput = () => list(true).catch(fail)
$('next').onclick = () => { offset += pageSize; list().catch(fail) }
$('prev').onclick = () => { offset -= pageSize; list().catch(fail) }

function jobs() {
  const {inventory: inv, ledger} = state
  $('spending').innerHTML = [
    ['Estimated from reported usage', ledger.estimated], ['Pending reservation', ledger.reserved],
    ['Usage unknown', ledger.unknown], ['Spent or reserved', inv.reserved_or_spent_usd]
  ].map(([label,value]) => `<div><dt>${label}</dt><dd>${usd(value)}</dd></div>`).join('')
  $('api-key').hidden = state.configured
  $('group').options[1].disabled = !state.expanded
  if (!state.expanded) $('group').value = 'pilot'
  $('pilot-note').textContent = state.expanded ? 'Pilot approved. You can now select the full queue.'
    : `The first ${inv.pilot.length} records need independent approval before the full queue is available.`
  $('jobs').innerHTML = [...inv.jobs].reverse().map(j => {
    const c = j.progress?.counts
    const action = (key,label) => `<button class="mini" data-action="${key}" data-job="${j.id}">${label}</button>`
    const open = j.status === 'submitted'
    const uncertain = ['creating','uploading'].includes(j.status)
    return `<div class="job"><b>Job ${j.id} · ${esc(j.stage)} · ${esc(j.outcome || j.progress?.status || j.status)}</b>
      ${c && c.total ? `<p>${c.completed} of ${c.total} completed · ${c.failed} failed</p>` : ''}
      <code>${esc(j.remote || j.upload)}</code>
      ${open ? action('collect','Check status & collect') : ''}
      ${open && !['cancelling','cancelled','completed','expired','failed'].includes(j.progress?.status) ? action('cancel','Stop batch') : ''}
      ${j.retry ? action('retry','Requeue failures') : ''}
      ${uncertain ? '<p>Submission interrupted. Check the provider for the input file before proceeding.</p>' +
        (j.upload ? action('recover','Attach batch') : '') + action('unsent','Confirm never sent') : ''}</div>`
  }).join('') || '<p>No jobs submitted.</p>'
}
function versions(preferred) {
  const {selection, versions} = state
  const available = versions.filter(v => !v.missing)
  const values = available.map(v => v.id)
  for (const id of ['before','after']) {
    const saved = $(id).value
    $(id).replaceChildren(...available.map(v => new Option(v.label + (v.id===selection.current?' · active':''), v.id)))
    $(id).value = saved && values.includes(Number(saved)) ? saved :
      id === 'before' ? 0 : selection.current || 1
  }
  if (preferred) $('after').value = preferred
  $('versions').innerHTML = versions.map(v => `<div class="version">
    <div><strong>${esc(v.label)}</strong><small>${v.created ? esc(v.created)+' UTC · '+v.approved+' approved records with new wording'
      : v.id ? 'Original reviewed companion index' : 'Original research index without enrichment'}</small></div>
    <div>${v.missing ? tag('Missing file') : v.id===selection.current ? '<span class="tag ok">Active</span>' : `<button data-activate="${v.id}">Activate</button>`}</div>
    </div>`).join('')
  const prior = selection.previous
  $('revert').disabled = prior === null
  $('selection').textContent = prior === null ? 'There is no earlier selection to restore.'
    : 'Revert will restore ' + versionName(prior) + ' for both local website views.'
}
async function refresh(preferred) {
  state = await api('status')
  resetPlan()
  const inv = state.inventory
  const count = status => state.records.filter(r => r.state === status).length
  $('intro').textContent = `${inv.city.replace('municipality-','').replace(/^./, c=>c.toUpperCase())} · ${n(state.records.length)} records · ${n(inv.source_passages)} indexed passages`
  $('waiting').textContent = n(count('Waiting'))
  $('reused').textContent = n(count('Reused'))
  $('pending').textContent = n(count('Review'))
  $('cost').textContent = usd(state.ledger.estimated)
  $('active').textContent = versionName(state.selection.current)
  if (state.warning) fail(Error(state.warning))
  const filter = $('filter').options.length ? $('filter').value : 'Waiting'
  const filters = ['Waiting','Pilot','Reused','Processing','Review','Approved','Rejected','Resolve','Unresolved']
  $('filter').replaceChildren(new Option('All records',''), ...filters.map(k =>
    new Option(k+' ('+(k==='Pilot' ? inv.pilot.length : count(k))+')',k)))
  $('filter').value = filter === 'Waiting' && !count('Waiting') ? '' : filter
  versions(preferred)
  jobs()
  $('workspace').hidden = false
  await list()
}
$('refresh').onclick = () => run(() => refresh())
const options = () => ({stage:$('stage').value, limit:Number($('limit').value),
                         budget:$('budget').value, expand:$('group').value==='all'})
const key = () => $('key').value.trim()
for (const id of ['stage','group','limit','budget']) $(id).oninput = resetPlan
$('forget').onclick = () => { $('key').value = ''; enableStart() }
function enableStart() {
  $('start').disabled = !plan || !$('paid').checked || !(state.configured || key())
}
$('paid').onchange = $('key').oninput = enableStart
function preview() {
  if (!state) return
  show('processing')
  run(async () => {
    resetPlan()
    const config = options()
    const value = await api('plan',config)
    if (JSON.stringify(config) !== JSON.stringify(options())) return
    const open = state.inventory.jobs.some(j => j.status !== 'closed')
    $('batch-preview').innerHTML = `<h3>${n(value.requests)} requests · ${usd(value.reserved)} estimated</h3>
      <p>${esc(value.model)} · Estimate at configured rates</p>
      ${open ? '<p>Collect or reconcile the open job first.</p>' : ''}
      ${value.requests ? `<details><summary>Review exact upload contents</summary><ol>${value.items.map(raw => {
        const item = JSON.parse(raw)
        return `<li dir="auto">${esc(item.subject)}${item.question ? '<br>'+esc(item.question) : ''}</li>`
      }).join('')}</ol></details>` : '<p>No eligible records within this budget and group.</p>'}`
    $('batch-preview').hidden = false
    if (!open && value.requests) {
      plan = {...config, plan:value.plan}
      $('authorize').hidden = false
    }
  })
}
$('pilot').onclick = $('plan').onclick = preview
$('start').onclick = () => run(async () => {
  if (!plan || !$('paid').checked || !(state.configured || key())) return
  const data = {...plan, key:key(), paid:true}
  resetPlan()
  tell('Submitting this batch once. The job will appear after the provider responds.')
  try {
    const result = await api('submit',data)
    tell(`Job ${result.job} submitted · ${result.requests} requests`)
  } finally { await refresh() }
})
$('jobs').onclick = event => {
  const b = event.target.closest('[data-job]')
  if (!b) return
  run(async () => {
    const action = b.dataset.action
    if (['collect','cancel','recover'].includes(action) && !(state.configured || key()))
      throw Error('Enter your API key in Batch settings to contact the provider.')
    const data = {job:Number(b.dataset.job), key:key()}
    if (action==='cancel' && !(data.confirm=confirm('Request cancellation? Completed work may still be billed.'))) return
    if (action==='recover' && !(data.remote=prompt('Enter the provider batch ID for this input file.'))) return
    if (action==='unsent' && !(data.unsent=confirm('I checked the provider and confirmed that this job was never submitted. Release its reservation?'))) return
    const result = await api(action==='unsent'?'recover':action, data)
    tell(result.status || (result.requeued ? 'Requeued. Preview a new batch to submit.' : 'Job updated.'))
    await refresh()
  })
}
$('export').onclick = () => run(async () => {
  const packet = await api('packet',{})
  const a = document.createElement('a')
  a.download = 'wording-review.jsonl'
  a.href = URL.createObjectURL(new Blob([packet.text], {type:'application/x-ndjson'}))
  a.click()
  setTimeout(() => URL.revokeObjectURL(a.href), 3000)
})
$('import').onclick = () => run(async () => {
  const file = $('review-file').files[0]
  if (!file || file.size > 1900000) throw Error('Select a review file smaller than 1.9 MB.')
  if (!confirm('Import the completed independent review? Recorded decisions cannot be replaced.')) return
  const result = await api('review',{text:await file.text()})
  $('review-file').value = ''
  tell(`${result.checked} reviewed · ${result.approved} approved`)
  await refresh()
})
$('build').onclick = () => run(async () => {
  const result = await api('build',{})
  await refresh(result.version)
  tell(versionName(result.version)+(result.reused ? ' already exists.' : ' is ready to compare.'))
  $('results').replaceChildren()
})
function changeIndex(action, version) {
  run(async () => {
    if (!confirm(`Switch both local views to ${versionName(version)}? The public website will stay unchanged.`)) return
    await api(action,{version, current:state.selection.current, confirm:true})
    await refresh()
    tell('Active index · '+versionName(version))
  })
}
$('versions').onclick = event => {
  const b = event.target.closest('[data-activate]')
  if (b) changeIndex('activate', Number(b.dataset.activate))
}
$('revert').onclick = () => changeIndex('revert',state.selection.previous)
const searchData = () => ({query:$('query').value, before:Number($('before').value), after:Number($('after').value)})
$('compare').oninput = () => $('results').replaceChildren()
$('compare').onsubmit = event => {
  event.preventDefault()
  run(async () => {
    const data = searchData()
    $('results').textContent = 'Searching both indexes…'
    let result
    try { result = await api('compare',data) }
    finally { $('results').replaceChildren() }
    if (JSON.stringify(data)!==JSON.stringify(searchData())) return
    $('results').innerHTML = ['before','after'].map(side => `<div><h3>${esc(versionName(data[side]))}</h3>${result[side].map((r,i) =>
      `<article class="result"><div class="spread"><b>#${i+1} · p. ${esc(r.page)}</b>${original(r.ident,r.page)}</div><strong dir="auto">${esc(r.title)}</strong><div dir="auto">${esc(r.body)}</div><small>${esc(r.ident)}</small></article>`
    ).join('') || '<p>No eligible sources.</p>'}</div>`).join('')
  })
}
async function checkSession() {
  const response = await fetch('../session')
  if (!response.ok || !(await response.json()).admin) location.replace('../#desk')
}
window.addEventListener('pagehide', () => { $('key').value = ''; $('workspace').hidden = true })
window.addEventListener('pageshow', e => { if (e.persisted) location.reload() })
document.addEventListener('visibilitychange', () => { if (!document.hidden) checkSession().catch(fail) })
setInterval(() => { if (!document.hidden) checkSession().catch(fail) }, 60000)
run(() => refresh())
