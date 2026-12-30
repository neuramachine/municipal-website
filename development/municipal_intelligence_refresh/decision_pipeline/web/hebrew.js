'use strict'
// Keep Hebrew results separate from the register.
window.hebrewDesk = (() => {
  const names = { direct: 'Direct Codex', api: 'Responses API', evaluation: 'Independent evaluation' }
  const labels = {
    incomplete: 'Validation incomplete',
    unrun: 'Not run',
    excluded: 'Excluded from scoring',
    review: 'Needs review',
    finished: 'Completed',
    partial: 'Partial',
    scored: 'Scored',
  }
  const active = ['running', 'queued', 'pausing', 'stopping']
  const label = (x) => labels[x] || prettify(x)
  const badge = (x) =>
    pill(
      label(x),
      ['scored', 'finished', 'completed', 'complete', 'context'].includes(x)
        ? 'ok'
        : active.includes(x)
          ? 'blue'
          : x === 'unrun'
            ? ''
            : 'warn',
    )
  const usd = (n) =>
    '$' + (n / 1e9).toLocaleString('en-US', { minimumFractionDigits: 2, maximumFractionDigits: 9 })
  const duration = (s) => Math.floor(s / 60) + 'm ' + Math.floor(s % 60) + 's'
  const hint = (mode) =>
    ({
      hebrew_api:
        'Responses API reads and independently reviews the Hebrew originals. No Codex sign-in required.',
      hebrew_direct:
        'A signed-in Codex agent investigates the originals directly, with independent review.',
      hebrew_pair:
        'Codex and the API inspect the same originals. Separate Codex reviewers assess anonymous answers.',
    })[mode]
  const exclusions = (rows) =>
    rows.length
      ? `<details><summary>Excluded sources (${num(rows.length)})</summary>
    ${rows.map((d) => `<small><bdi>${esc(d.title)}</bdi> · ${esc(d.reason)}</small>`).join('')}</details>`
      : ''
  function preview(s, p) {
    return `<div class="modelSummary"><b>GPT-6.2 Sol · Low · Standard</b><p>${hint(s.mode)}</p>
      <small>Original pages and enlargements go to reviewers. Results stay separate from the register.</small>
      ${p.sourceReviews ? '<p>Hebrew source review · ' + num(p.sourceReviews) +
        (p.sourceReviews === 1 ? ' Collection original requires' : ' Collection originals require') +
        ' an independent issuer and date check before extraction.</p>' : ''}
      ${
        p.minimum
          ? `<strong>Batch limit ${usd(s.budget * 1000)} · $1 maximum per request</strong>
      <details><summary>How the estimate works</summary><small>Three requests per page group and one per required source review, at 20k input and 8k output tokens each. Extra checks can cost more. Reservations are estimates. Local OCR helps locate evidence.</small></details>
      ${p.estimateNano > s.budget * 1000 ? '<p class="notice">The estimate exceeds the limit. The batch may stop early.</p>' : ''}`
          : ''
      }
      ${
        s.mode !== 'hebrew_api'
          ? '<small>Estimated credit stops · ' + num(p.creditStops.direct) + ' for direct work' +
            (s.mode === 'hebrew_pair' ? ' · ' + num(p.creditStops.evaluation) + ' for evaluation' : '') +
            '. Usage updates can arrive after a limit is exceeded.</small>'
          : ''
      }
      ${exclusions(p.excluded)}</div>`
  }

  const link = (job, text, section = 'documents') =>
    `<button class="textButton" data-cmd="candidate" data-section="${section}" data-batch="${esc(job.id)}">${text}</button>`
  const service = (k, c) =>
    (k === 'api' ? usd(c.receipts) + ' API' : c.credits.toFixed(2) + ' credits') +
    (c.unknown ? ' · Usage incomplete' : '')
  const progress = (r) =>
    `${r.done} of ${r.total} ${r.mode === 'hebrew_pair' ? 'scored' : 'finished'} · ${r.attempted} attempted`
  const usage = (r) =>
    Object.entries(r.costs)
      .filter(([, c]) => c.calls)
      .map(([k, c]) => `${names[k]} · ${service(k, c)} · ${num(c.input + c.output)} tokens`)
      .join(' / ')
  const funds = (r) =>
    r.budget
      ? `${usd(r.costs.api.receipts)} spent · ${usd(r.costs.api.reserved)} reserved · ${usd(r.budget * 1000)} limit`
      : ''
  const title = (r, modes) => (r.id === 'pilot' ? 'Saved Hebrew pilot' : (r.automatic ? 'Automatic · ' : '') + modes[r.mode])
  const readable = (r) => ['hebrew_api', 'hebrew_direct'].includes(r.mode) && ['finished', 'review'].includes(r.state)
  function history(runs, modes) {
    const current = runs.filter(r => r.id !== 'pilot')
    const card = (r) => {
      const city = esc(r.cities.join(' · '))
      const mode = esc(title(r, modes))
      const count = r.counts?.[r.mode === 'hebrew_api' ? 'api' : 'direct']
      const result = readable(r) && count != null
        ? (count ? num(count) + (count === 1 ? ' saved item' : ' saved items') : 'No saved decisions')
        : progress(r)
      return `<article class="runCard">
        <div><h3>${city}</h3><small>${mode}${r.started ? ' · ' + stamp(r.started) : ''}</small></div>
        <div>${badge(r.state)}<small>${result}${r.total === 1 && r.current ? ' · ' + he(r.current) : ''}</small>
        ${r.note ? '<small>' + esc(r.note) + '</small>' : ''}</div>
        <div class="runButtons">${link(r, 'View results ' + icon('right'))}${link(r, 'Costs and activity', 'activity')}</div></article>`
    }
    const pilot = runs.find(r => r.id === 'pilot')
    return `<div class="panelHead"><h2>Hebrew results</h2>
      <button class="textButton" data-cmd="register">Open decision register ${icon('right')}</button></div>` +
      (current.length ? current.map(card).join('') :
        '<div class="nothing">No Hebrew extractions in this workspace. <button class="textButton" data-cmd="setupPane">Set up a batch</button></div>') +
      (pilot ? `<div class="pilotLink">Earlier comparison · ${link(pilot, 'Saved Hebrew pilot ' + icon('right'))}</div>` : '')
  }
  function work(runs, modes) {
    const current = runs.filter((r) => [...active, 'paused'].includes(r.state))
    const recent = runs.find((r) => r.id !== 'pilot')
    if (!current.length && recent)
      return `<article class="workCard">
      <div class="spread"><h3>Latest batch · ${esc(title(recent, modes))}</h3>${badge(recent.state)}</div>
      <small>${progress(recent)} · ${duration(recent.elapsed)} · ${funds(recent)}</small>
      <small>${esc(recent.note)}</small><div class="runButtons">${link(recent, 'View results')}${link(recent, 'Activity', 'activity')}</div>
      </article>`
    return current
      .map((r) => {
        const action = (k) =>
          `<button data-cmd="candidateControl" data-batch="${esc(r.id)}" data-action="${k}">${prettify(k)}</button>`
        return `<article class="workCard"><div class="workLine">
        <div class="workTitle"><h3>${esc(title(r, modes))}</h3>${badge(r.state)}<small>${esc(r.cities.join(', '))}</small></div>
        <div class="workSteps"><b>${esc(r.stage)}</b> · ${duration(r.elapsed)}<small>${progress(r)} · ${
          Object.entries(r.counts)
            .map(([k, n]) => names[k] + ' ' + n)
            .join(' / ') || '0'
        } decisions</small>
        <small dir="auto">${esc(r.current)}</small></div>
        <div class="runButtons">${r.state === 'paused' ? action('resume') : ['running', 'queued'].includes(r.state) ? action('pause') : ''}${r.state !== 'stopping' ? action('stop') : ''}</div></div>
        <progress max="${r.total}" value="${r.done}"></progress><small>${usage(r)}</small><small>${funds(r)}</small>
        <small>${esc(r.note || 'Pause and stop take effect at the next safe request boundary.')}</small>
        <div class="runButtons workActions">${link(r, 'View results')}${link(r, 'Activity', 'activity')}</div></article>`
      })
      .join('')
  }

  let batch,
    selected,
    section,
    modal,
    modes,
    version = 0
  const he = (v) => `<bdi lang="he" dir="rtl">${esc(v)}</bdi>`
  const value = (v) => (/[א-ת]/.test(String(v)) ? he(v) : `<bdi dir="ltr">${esc(v)}</bdi>`)
  const text = (v) => (v ? `<p lang="he" dir="rtl">${esc(v)}</p>` : '')
  const original = (doc, page, region) =>
    '/api/candidate-source?' +
    new URLSearchParams({ id: batch.id, doc: doc.doc, ...(page ? { page } : {}), ...region })
  const detail = (v, label) => v?.box?.length
    ? `<button class="textButton" data-h-box="${esc(v.box.join(','))}" data-h-view="${esc(v.sha256)}" data-h-page="${Number(v.page)}">${esc(label)}</button>`
    : ''
  const cite = (p) =>
    p?.page
      ? `<button class="textButton" data-page="${Number(p.page)}">${icon('file')} Page ${num(p.page)}</button>${detail(p.view, 'Enlarge')}`
      : ''
  const proofs = (ps) =>
    (Array.isArray(ps) ? ps : [ps])
      .map(p => p?.evidence || p)
      .filter((p) => p?.quote || (p?.page && p.source === 'visual'))
      .map(
        (p) =>
          `<blockquote>${cite(p)}<small>${p.source === 'visual' ? (p.quote ? 'Visual transcription' : 'Original image') : 'Source text'}</small>${text(p.quote)}</blockquote>`,
      )
      .join('')
  const fold = (heading, body, open = false, history = false) =>
    body ? `<details${open ? ' open' : ''}${history ? ' class="hHistory"' : ''}><summary>${heading}</summary>${body}</details>` : ''
  const list = (v) => (v || []).map(text).join('')
  // The two stored decimal strings can exceed Number's precision. Multiply their
  // integer digits exactly, then restore the decimal point. Never parse a quote.
  function amountValue(f) {
    if (f?.kind !== 'amount') return null
    const parts = [f.number, f.scale]
    if (!parts.every(v => typeof v === 'string' && /^[+-]?\d{1,24}(?:\.\d{1,12})?$/.test(v))) return null
    const [n, scale] = parts.map(v => BigInt(v.replace('.', '')))
    if (scale <= 0n) return null
    const places = parts.reduce((total, v) => total + (v.split('.')[1] || '').length, 0)
    const digits = ((n < 0n ? -n : n) * scale).toString().padStart(places + 1, '0')
    const point = digits.length - places
    const fraction = digits.slice(point).replace(/0+$/, '')
    return (n < 0n ? '-' : '') + digits.slice(0, point) + (fraction ? '.' + fraction : '')
  }
  function formattedAmount(amount) {
    const [whole, fraction] = amount.split('.')
    return whole.replace(/\B(?=(\d{3})+(?!\d))/g, ',') + (fraction ? '.' + fraction : '')
  }
  function fact(f, quotes, warnings = []) {
    const amount = amountValue(f)
    if (amount !== null) {
      const index = f.citation || f.basis?.citation
      const conflicts = warnings.filter(w => w.stored === f.number)
      const sign = amount.startsWith('-') ? 'Negative' : amount === '0' ? 'Zero' : 'Positive'
      const context = (f.basis?.context || []).map(n => quotes?.[n - 1]).filter(Boolean)
      return `<div class="hFact" data-h-amount="${amount}">
        <div class="spread"><strong class="hAmount" dir="ltr">${formattedAmount(amount)} ${value(f.currency || '')}</strong>
          ${cite(index ? quotes?.[index - 1] : quotes?.[f.proof])}</div>
        <small>Owner · ${value(f.owner || 'Unspecified')} · Stage · ${value(f.stage || f.role || 'Unspecified')}</small>
        <small>${conflicts.length ? 'Saved field' : f.form && f.form !== 'digits' ? 'Interpreted amount' : 'Printed amount'} · <bdi dir="ltr">${esc(f.printed || f.value)}</bdi> · ${sign}</small>
        ${conflicts.map(w => '<div class="hBlocker"><strong>Check the sign before use</strong><br>' +
          'The evidence also shows <bdi dir="ltr">' + esc(w.printed) + '</bdi>. Verify the row. ' + cite(w) + '</div>').join('')}
        ${fold('Amount details', '<small>Normalized · <bdi dir="ltr">' + esc(f.number) + ' × ' + esc(f.scale) +
          ' = ' + formattedAmount(amount) + '</bdi></small>' +
          ['at','period','vat','group','part'].filter(k => f[k]).map(k => '<small>' + esc(k === 'at' ? 'Source' : prettify(k)) +
            ' · ' + value(f[k]) + '</small>').join('') + proofs(context) +
          (f.interpretation ? text(f.interpretation.normalized) + text(f.interpretation.reason) + text(f.interpretation.uncertainty) : '') +
          (f.transfer ? text(f.transfer.lender) + text(f.transfer.recipient) : ''))}
      </div>`
    }
    const details = Object.entries(f).filter(
      ([k, v]) => !['value', 'proof', 'role', 'kind', 'interpretation', 'transfer', 'support'].includes(k) && v != null,
    )
    const id = ['amount','identifier'].includes(f.kind) ? ' data-h-identifier="' + esc(f.value) + '"' : ''
    const cited = f.kind === 'component' && Number.isInteger(f.proof) ? quotes?.[f.proof] : null
    return `<div class="hFact"${id}><div class="spread"><strong>${esc(prettify(f.kind))}</strong>${cite(quotes?.[f.proof])}</div>
      ${f.value ? `<div dir="rtl" lang="he">${f.role ? he(f.role) + ' · ' : ''}<strong>${value(f.value)}</strong></div>` : ''}
      ${cited?.source === 'text' ? fold('View source text', text(cited.quote?.trim())) : ''}
      ${f.transfer ? '<small>Lender · ' + value(f.transfer.lender) + '</small><small>Recipient · ' +
        value(f.transfer.recipient) + '</small>' : ''}
      ${f.interpretation ? '<small>Interpretation · ' + value(f.interpretation.normalized) + '</small>' +
        text(f.interpretation.reason) + text(f.interpretation.uncertainty) : ''}
      ${f.support ? fold('Supporting quotations', text(f.support.reason) +
        proofs(f.support.citations.map(n => quotes?.[n - 1]).filter(Boolean))) : ''}
      ${details.map(([k, v]) => `<small>${esc(prettify(k))} · <bdi dir="auto">${esc(typeof v === 'boolean' ? (v ? 'Yes' : 'No') : v)}</bdi></small>`).join('')}</div>`
  }
  function item(i, summaryShown = false) {
    if (!i) return ''
    return `<div class="hAnswer" data-h-identifier="${esc(i.ref || '')}">${summaryShown ? '' : text(i.summary || i.operative)}
      ${i.operative && i.summary && i.summary !== i.operative ? text(i.operative) : ''}
      <small>${he(i.authority)} · ${esc(prettify(i.type))} · ${esc(prettify(i.date_role))} ${esc(i.day || i.action_date?.value || (i.id ? 'date unconfirmed' : ''))} ${i.ref ? ' · ' + value(i.ref) : ''}</small>
      ${i.depends_on?.length ? '<small>Depends on items ' + i.depends_on.map(num).join(', ') + '</small>' : ''}
      ${i.presence ? '<small>' + Object.entries(i.presence).map(([k,v]) => esc(prettify(k)) + ' · ' + esc(prettify(v))).join(' / ') + '</small>' : ''}
      ${text(i.reason)}${!summaryShown && i.gaps?.length ? '<small>Missing or uncertain details</small>' + list(i.gaps) : ''}
      ${summaryShown ? '' : text(i.uncertainty)}${i.scope_note ? '<small>Source clarification</small>' + text(i.scope_note) : ''}${text(i.question)}
      ${(i.background || []).map((v) => text(v.value) + proofs(v.proof)).join('')}
      ${(i.facts || []).map((f) => fact(f, i.proof, i.sign_warnings)).join('')}
      ${i.calculations?.length ? fold('Arithmetic checks', i.calculations.map(eq => {
        const valueAt = n => formattedAmount(amountValue(i.facts[n - 1]))
        return '<small dir="ltr">' + eq.add.map(valueAt).join(' + ') + eq.subtract.map(n => ' − ' + valueAt(n)).join('') +
          ' = ' + valueAt(eq.equals) + '</small>'
      }).join('')) : ''}
      ${proofs(i.proof)}${proofs(i.action_date_evidence?.proof || i.action_date?.proof)}</div>`
  }
  function reading(v) {
    const m = v.meeting
    if (!m) return ''
    return (
      text(m.issuer) +
      text(m.authority) +
      Object.entries(m.interpretations || {}).map(([field, interpretation]) =>
        fold(esc(prettify(field)) + ' derived from headings',
          proofs(interpretation.citations.map(n => m.proof[n - 1])))).join('') +
      text(m.reason) +
      text(m.uncertainty) + text(m.scope_note) +
      (m.dates || []).map((d) => '<small>' + (d.role === 'document' ? 'Document issue date' : esc(prettify(d.role)) + ' date') +
        ' · ' + esc(d.value || 'Unresolved') + '</small>' + text(d.printed) + proofs(d.proof)).join('') +
      proofs(m.proof) +
      (v.participants || [])
        .map((p) => text([p.name, p.role, p.attendance].join(' · ')) + proofs(p.proof))
        .join('') +
      (v.agenda || []).map((a) => text(a.subject) + text(a.reason) + proofs(a.proof)).join('') +
      (v.items || []).map((i) => fold(he(i.title || i.subject), item(i))).join('')
    )
  }
  function review(k, row, blocked, linked = '') {
    const a = row.initial,
      b = row.independent,
      f = row.final,
      first = a?.value
    const subject = f || (row.adjudication?.choose === 'b' && b?.value) || first || b?.value || {}
    const title = subject.title || subject.subject || subject.name || subject.issuer
    const verdict = row.redundant ? 'Extra heading removed' : row.unsupported ? 'Unsupported claim' :
      row.result === 'unable_to_judge' ? 'Needs review' :
      row.result === 'validation_incomplete' ? 'Validation incomplete' :
      blocked ? 'Rejected / held' : prettify(row.result)
    const unit = k.replace(/^items:/, blocked && readable(batch) ? 'Item ' : 'Decision ').replace(':', ' ')
    const heading = `${subject.kind === 'context' ? 'Supporting document' : esc(prettify(unit))} · ${esc(verdict)}`
    const changed =
      f && first
        ? Object.keys(first).filter((field) => JSON.stringify(first[field]) !== JSON.stringify(f[field]))
        : []
    const side = (v) =>
      v?.dates ? reading({meeting:v}) : v?.facts ? item(v) : v ? text(v.subject || v.name || v.issuer) + text(v.reason) + proofs(v.proof) : ''
    const quotations = row.adjudication?.citation_issues || []
    return fold(
      heading + (title ? ' · ' + he(title) : ''),
      (blocked && k.startsWith('items:') ? '<small>Withheld from verified decisions</small>' : '') +
        (blocked ? '<p dir="auto">' + esc(blocked) + '</p>' : text(row.reason)) +
        (row.affects?.length ? '<small>Affects decisions · ' +
          row.affects.map(s => esc(s.split(':')[1])).join(', ') + '</small>' : '') +
        fold('Quotations to check (' + quotations.length + ')', quotations.map(q =>
          '<blockquote>' + (q.code === 'page' ? 'Invalid page' : cite(q)) + (q.path ? '<small dir="ltr">' + esc(q.path) + '</small>' : '') + text(q.quote) +
          text(q.repair) + '</blockquote>').join('')) +
        linked +
        (changed.length
          ? '<small>Changed fields · ' + changed.map((x) => esc(prettify(x))).join(', ') + '</small>'
          : '') +
        (a?.error ? '<b>Initial validation failed</b>' + text(a.error) : '') +
        (b?.error ? '<b>Independent validation failed</b>' + text(b.error) : '') +
        [a, b].map((v, i) => fold((i ? 'Independent' : 'Initial') + ' evidence gaps',
          (v?.gaps || []).map((g) => (g.field ? '<small>' + esc(prettify(g.field)) + '</small>' : '') +
            text(g.reason) + text(g.date?.printed) + proofs(g.proof || g.date?.proof || g.background?.proof)).join(''))).join('') +
        (row.date_gaps || []).map((g) => text(g.reason) + text(g.date.printed) + proofs(g.date.proof)).join('') +
        fold('Checked candidate · withheld', side(row.candidate)) +
        fold('Original answer', side(first)) +
        fold('Independent answer', side(b?.value)) +
        (row.members ? fold('All readings in the group', ['initial', 'independent'].map(role =>
          fold(prettify(role), row.members[role].map(m => side(m.value)).join(''))).join(''), false, true) : '') +
        fold('Adjudication', text(row.adjudication?.reason) + text(row.adjudication?.scope_note) + proofs(row.adjudication?.proof) +
          (row.adjudication?.proof || []).filter(p => p.replace).map(p =>
            '<small>Evidence correction · ' + esc(p.replace) + '</small>').join('')) +
        (f ? fold('Verified answer', side(f)) : ''),
    )
  }
  function heldReviews(holds, blocked, showSubjects = false) {
    const decisions = holds.filter(([key]) => key.startsWith('items:'))
    const related = new Map()
    let other = ''
    for (const [key, row] of holds) {
      if (key.startsWith('items:')) {
        if (!row.affects?.length) continue
      } else if (!key.startsWith('agenda:')) {
        other += '<div data-h-held="' + esc(key) + '">' + review(key, row, blocked[key]) + '</div>'
        continue
      }
      const parents = decisions.filter(([id, d]) => {
        if (row.affects) return row.affects.includes(id)
        const roles = ['initial', 'independent'].filter(role => row[role]?.position && d[role]?.value?.positions)
        return roles.length && roles.every(role => d[role].value.positions.includes(row[role].position))
      })
      if (!parents.length && !key.startsWith('items:')) other += review(key, row, blocked[key])
      for (const [id] of parents) {
        const ruling = row.adjudication
        const label = key.startsWith('items:') ? 'Decision ' : 'Agenda '
        const detail = '<div class="hBlocker"><strong>Blocked by ' + label + esc(key.split(':')[1]) +
          '</strong>' + text(blocked[key]) + (ruling?.citation_issues || []).map(q =>
            '<small>' + esc(q.path || 'Quotation') + '</small>' + (q.code === 'page' ? '' : cite(q)) +
            text(q.quote) + text(q.repair)).join('') +
          (ruling?.proof?.length ? fold('Attempted correction', text(ruling.reason) + proofs(ruling.proof)) : '') +
          review(key, row, blocked[key]) + '</div>'
        related.set(id, (related.get(id) || '') + detail)
      }
    }
    const items = decisions.map(([key, row]) =>
      '<div data-h-held="' + esc(key) + '">' + review(key, row, blocked[key], related.get(key)) + '</div>').join('')
    return (showSubjects ? items : fold('Rejected or held decisions (' + decisions.length + ')', items)) +
      fold(decisions.length ? 'Other review issues' : showSubjects ? 'Details needing review' : 'Rejected or held entries', other)
  }
  function rate(n) {
    return n == null ? '—' : (100 * n).toFixed(1).replace(/\.0$/, '') + '%'
  }
  function observations(measured) {
    if (!measured) return ''
    return ['initial', 'final'].map((stage) => {
      const m = measured[stage]
      if (!m?.output_present) return '<small>' + prettify(stage) + ' · No output</small>'
      const classification = m.kind ? prettify(m.kind) : 'No classification'
      const match = m.classification_agreement == null ? '' : m.classification_agreement ? ' · Matches reference' : ' · Differs from reference'
      const count = m.actions == null ? 'Inventory unavailable' : m.actions === 1 ? '1 decision' : num(m.actions) + ' decisions'
      return '<small>' + prettify(stage) + ' · ' + esc(classification) + match + ' · ' + count +
        (m.context_false_positives ? ' · ' + num(m.context_false_positives) + ' false positives' : '') + '</small>'
    }).join('')
  }
  function grade(score, referenceKind) {
    if (!score) return ''
    const t = score.verification
    const omissions = ['initial', 'final'].map((stage) => {
      const v = score[stage]
      if (v.withheld) return '<p>' + prettify(stage) + ' scores withheld · ' + esc(v.withheld) + '</p>'
      return fold(prettify(stage) + ' exclusions', Object.entries(v.omissions || {}).map(([key, reason]) =>
        '<small>' + esc(prettify(key.replaceAll('/', ' · '))) + '</small><p dir="auto">' + esc(reason) + '</p>').join(''))
    }).join('')
    const row = (name, fn) =>
      `<tr><th>${name}</th>${[score.initial, score.final].map((v) => '<td>' + (v.withheld ? '—' : (fn(v) ?? '—')) + '</td>').join('')}</tr>`
    const changes = (values) =>
      values.map((x) => esc(prettify(x.replaceAll('/', ' · ')))).join(', ') || 'None'
    const context = referenceKind === 'context' || [score.initial,score.final].some((v) => v.action_metrics_applicable === false)
    const documentOnly = [score.initial,score.final].some((v) => v.action_assessment === 'no_eligible_reference')
    const actions = documentOnly ? row('Participant checks', (v) => v.counts.participants_total) :
      context ? row('False positives', (v) => v.counts.context_false_positives) : `
      ${row('Usable', (v) => v.counts.usable_references === 0 || v.counts.usable == null ? '—' : v.counts.usable + ' / ' + (v.counts.usable_references ?? v.counts.references))}
      ${!t ? row('Eligible actions', (v) => v.counts.references) +
        row('Participant checks', (v) => v.counts.participants_total || 0) +
        row('Complete document checks', (v) => v.counts.complete_document_total) : ''}
      ${row('Precision', (v) => rate(v.rates.precision))}${row('Recall', (v) => rate(v.rates.recall))}${row('F1', (v) => rate(v.rates.f1))}
      ${row('Missing', (v) => v.counts.missing)}${row('Merged', (v) => v.counts.merges)}
      ${row('Unsafe admissions', (v) => v.counts.unsafe_admissions)}`
    const quality = `${documentOnly ? '<p>Document checks only · No eligible action reference.</p>' :
      context ? '<p>Supporting document · Action metrics do not apply.</p>' : ''}
      <table><thead><tr><th>Quality</th><th>Initial</th><th>Final</th></tr></thead><tbody>
      ${actions}
      ${row('Issuer', (v) => rate(v.rates.issuer))}
      ${row(context ? 'Issue date' : 'Governing date', (v) => rate(v.rates.governing_date))}
      ${documentOnly ? '' : row('Unnecessary holds', (v) => v.counts.unnecessary_holds)}
      ${row('Valid citations', (v) => rate(v.rates.citation_validity))}</tbody></table>`
    if (!t) return '<p class="notice">Incomplete assessment · Eligible units only. Review changes withheld.</p>' +
      quality + omissions
    return quality + fold(
        'Review changes · ' + t.lost_count + ' checks lost · ' + t.introduced_count + ' new errors',
        '<small>Lost · ' +
          changes(t.lost_correct) +
          '</small><small>Introduced · ' +
          changes(t.introduced_errors) +
          '</small>' +
          ['initial', 'final']
            .map((stage) =>
              fold(
                prettify(stage) + ' errors',
                score[stage].errors
                  .map(
                    (e) =>
                      '<small>' +
                      esc([e.unit, prettify(e.field), e.verdict].filter(Boolean).join(' · ')) +
                      '</small>' +
                      text(e.reason) +
                      proofs(e.proof),
                  )
                  .join(''),
              ),
            )
            .join(''),
      )
  }
  function correctionSteps(r) {
    return (r.history || []).map(c => {
      const issues = Object.entries(c.problems || {})
      const entries = (c.edits || []).map(e =>
        fold(esc(e.unit) + ' · ' + esc(e.field), text(e.value) + proofs(e.evidence) || '<small>Updated</small>')).join('')
      return fold('Check ' + num(c.revision) + (c.tool === 'revise_draft' ? ' · Targeted revision' : '') +
        ' · ' + issues.length + ' flagged', text(c.rejected) +
        (c.changed?.length ? '<small>Changed · ' + c.changed.map(esc).join(', ') + '</small>' : '') +
        entries + issues.map(([k, reason]) => '<small>' + esc(k) + '</small>' + text(reason)).join('') +
        (c.findings || []).map(k => {
          const f = r.findings[k]
          return '<small>' + esc(k) + ' · ' + esc(prettify(f.outcome)) + '</small>' + text(f.reason) + proofs(f.proof)
        }).join('') || '<small>No outstanding problems</small>')
    }).join('')
  }
  function investigationHistory(roles) {
    return fold('Draft checks and corrections', Object.entries(roles || {}).filter(([, r]) => r)
      .map(([role, r]) => '<b>' + esc(prettify(role)) + '</b><small>' + num(r.checks) +
        (r.checks === 1 ? ' check · ' : ' checks · ') + num(r.corrections) +
        (r.corrections === 1 ? ' revision · ' : ' revisions · ') +
        (r.initial_field_issues ? num(r.initial_field_issues) + ' initial field issues' :
          num(r.initial_blocks.length) + ' initially flagged') +
        ' · ' + num(r.unresolved.length) + ' still open' +
        (r.checked_sha256 ? ' · Decisions in first preview ' + num(r.first_survivors.length) +
          ' · Checked final ' + num(r.survivors.length) : '') + '</small>' +
          (r.redirects ? '<small>Premature submissions returned · ' + num(r.redirects) + '</small>' : '') +
          (r.stop ? '<small>' + esc(prettify(r.stop)) + '</small>' : '') + text(r.audit) + correctionSteps(r))
      .join(''))
  }
  function submissionChecks(checks) {
    if (!checks?.some(c => c.issues.length)) return ''
    const label = { type: 'Wrong type', missing: 'Missing field', unexpected: 'Unexpected field',
      enum: 'Unsupported value', empty: 'Empty field' }
    return '<div class="hBlocker"><strong>Submission failed validation</strong>' +
      '<small>Stored drafts checked against their original schema. Paths start at 0. Brackets show inclusive ranges.</small>' +
      checks.map(({role, issues}, i) => fold(esc(prettify(role)) + ' draft ' + (i+1) + ' · ' +
        num(issues.reduce((n, e) => n + e.count, 0)) + ' field errors', issues.map(e =>
          '<div class="hFact"><strong>' + esc(label[e.code]) + '</strong><small>Expected · ' + esc(e.expected) +
          ' · Received · ' + esc(e.received) + '</small><code dir="ltr">' +
          e.paths.map(esc).join('<br>') + '</code></div>').join(''))).join('') + '</div>'
  }
  function diagnosis(final) {
    const rows = final.review || {}
    const verified = final.records?.length || 0
    const held = Object.keys(final.blocked || {}).filter(k => k.startsWith('items:') && rows[k]).length
    const roles = Object.values(final.investigations || {}).filter(Boolean)
    const attempts = roles.reduce((n, r) => n + r.corrections, 0)
    const corrected = roles.reduce((n, r) => n + r.initial_blocks.filter(k => !r.unresolved.includes(k)).length, 0)
    const cause = ({unit, reason, affected}) => {
      const row = rows[unit] || {}
      const section = unit.split(':')[0]
      const authority = section === 'meeting' && /\bauthority\b/.test(reason)
      const choice = row.adjudication?.choose === 'b' ? row.independent : row.initial
      const facts = row.adjudication?.items?.[0]?.facts || choice?.value?.facts || []
      const factIndex = /\bfacts\/(\d+)/.exec(reason)?.[1]
      const field = facts[factIndex]
      const missingLines = facts.some(t => t.part === 'total' &&
        !facts.some(f => f.part === 'line' && f.group === t.group))
      const issue = field?.kind === 'amount' ? (/basis\.citation/.test(reason) ? 'Amount attribution' : 'Printed amount') :
        field ? prettify(field.kind) + ' evidence' : missingLines ? 'Missing arithmetic rows' :
        /\btype ·/.test(reason) ? 'Decision type' : 'Decision evidence'
      const name = authority ? 'Meeting authority' : section === 'meeting' ? 'Meeting identity' :
        section === 'participants' ? 'Participant' : section === 'agenda' ? 'Agenda evidence' : 'Decision'
      const label = name + (unit.includes(':') ? ' ' + esc(unit.split(':')[1]) : '') +
        (section === 'items' ? ' · ' + esc(issue) : '')
      const ids = [...affected].sort((a,b) => Number(a.split(':')[1]) - Number(b.split(':')[1])).map(k => '<button class="textButton" data-h-jump="' + esc(k) +
        '" aria-label="Inspect held decision ' + esc(k.split(':')[1]) + '">' + esc(k.split(':')[1]) + '</button>').join('')
      const evidence = row.adjudication?.proof || row.initial?.value?.proof
      return fold(label + ' · ' + num(affected.length) + (affected.length === 1 ? ' decision' : ' decisions'),
        (authority ? '<p>The governing body could not be verified from the cited headings. This holds every decision from the meeting.</p>' : '') +
        text(reason.replace(/^disputes\/\S+ · /, '')) + (ids ? '<div class="hLinks">Affected decisions ' + ids + '</div>' : '') +
        fold('Supporting quotations', proofs(evidence)), section === 'meeting')
    }
    const absent = (final.no_decision || []).map(k => {
      const r = rows[k]
      const v = r?.final || r?.initial?.value || r?.independent?.value
      return '<small>Agenda ' + esc(k.split(':')[1]) + ' · ' + he(v?.subject || '') + '</small>' + proofs(v?.proof)
    }).join('')
    const causes = final.causes || []
    const shared = causes.find(c => c.unit === 'meeting')
    const local = new Set(causes.filter(c => c.unit !== 'meeting').flatMap(c => c.affected)).size
    if (!held && !causes.length && !attempts && !absent) return ''
    return '<div class="hDiagnosis">' +
      (final.verification_only ? '<strong>' + (final.verification_only === 'unchanged' ?
        'Unchanged answers' : 'Controlled replay') + ' · Offline checks only</strong>' : '') +
      '<div class="hCounts">' + [[verified + held,'Identified'],[verified,'Verified'],[held,'Held']].map(([n,label]) =>
        '<div><strong>' + num(n) + '</strong> ' + label + '</div>').join('') + '</div>' +
      (causes.length ? '<b>Needs review · ' + num(causes.length) + (causes.length === 1 ? ' cause' : ' causes') +
          '</b>' + (shared && local ? '<small>' + num(local) + ' decisions also have local blockers.</small>' : '') +
          causes.map(cause).join('') : '') +
      (roles.length ? '<p>Autonomous correction attempts · ' + num(attempts) +
        '<small>' + num(corrected) + ' flagged units cleared across reader and adjudicator checks</small></p>' : '') +
      fold('No recorded decision (' + num(final.no_decision?.length || 0) + ')', absent) + '</div>'
  }
  function stageProgress(final) {
    const names = {source_review:'Hebrew source review', background_review:'Independent background check',
      initial:'Reading document', independent:'Independent review', revision_review:'Independent check of new evidence',
      adjudication:'Resolving findings'}
    if (!final.stages) return ''
    return '<div class="hDiagnosis">' +
      (final.verification_only ? '<strong>Offline check · Scripted responses and usage</strong>' : '') +
      Object.entries(final.stages).map(([role, r]) =>
      '<small><strong>' + esc(names[role] || prettify(role)) + '</strong> · ' + (r.complete ? 'Complete' : 'Incomplete') +
      ' · ' + num(r.pages) + (r.pages === 1 ? ' page · ' : ' pages · ') +
      num(r.findings) + (role === 'adjudication' ? ' ruling' : ' finding') + (r.findings === 1 ? '' : 's') +
      ' · ' + num(r.requests) + (r.requests === 1 ? ' completed request' : ' completed requests') + '</small>').join('') +
      (final.status?.startsWith('validation_') ? '<small>Provisional findings remain private until review finishes.</small>' : '') + '</div>'
  }
  function savedOutcomes(records) {
    return records.length ? '<small data-h-tally>Saved outcomes · ' + outcomeSummary(records) + '</small>' : ''
  }
  function sourceReview(check) {
    if (!check) return ''
    const date = check.date
    return fold('Collection source · ' + (check.confirmed ? 'Confirmed' : 'Needs review') +
      (date ? ' · ' + (date.role === 'meeting' ? 'Meeting' : date.role === 'scheduled' ? 'Scheduled meeting' : 'Issued') + ' <time>' + esc(date.value) + '</time>' : ''),
      text(check.issuer) + text(check.reason) + proofs(date?.proof) +
      (check.confirmed ? '' : '<p>Extraction skipped for this original. Check its issuer and date in Collection Desk.</p>'),
      !check.confirmed)
  }
  function scanHistory(scan) {
    if (!scan) return ''
    const sources = {collection:'Collection Desk', desk:'Saved OCR', local:'Local OCR', catalogue:'Catalogue', unavailable:'Search unavailable'}
    const rows = scan.pages.map(p => `<small>Page ${num(p.page)} · ${sources[p.via]} · ${num(p.lines)} searchable lines</small>`).join('')
    const views = Object.values(scan.views)
    const usage = scan.usage
    const summary = usage && rows ? `<small>OCR pages · ${num(usage.reused)} reused · ${num(usage.processed)} newly processed · ${num(usage.unavailable)} unavailable · Additional OCR API cost $${usage.incremental_api_cost.toFixed(2)}</small>` : ''
    return summary + fold('Scan evidence', '<p>OCR locates passages. Only the original can support a decision.</p>' +
      (rows || '<small>Scan search unavailable. Review used original pages.</small>') +
      `<small>Requested searches ${num(scan.requested)} · Automatic lookups ${num(scan.searches - scan.requested)} · No match ${num(scan.misses)}</small>` +
      (views.length ? '<div class="hScanLinks">' +
        views.map((v, i) => detail(v, 'Page ' + num(v.page) + ' · Detail ' + num(i + 1))).join('') + '</div>' : ''))
  }
  function pageLinks(proof) {
    const pages = new Set((proof || []).map(p => p.page).filter(Boolean))
    return [...pages].sort((a,b) => a - b).map(page => cite({page})).join('')
  }
  function outcomeSummary(records) {
    const nouns = {approved:'approval', discussed:'discussion', reported:'report', rejected:'rejection',
      recommended:'recommendation', referred:'referral', deferred:'deferral'}
    const counts = new Map()
    for (const {type} of records) counts.set(type, (counts.get(type) || 0) + 1)
    return [...counts].map(([type, n]) => {
      const noun = nouns[type]
      return num(n) + ' ' + (noun ? noun + (n === 1 ? '' : 's') : esc(prettify(type || 'unspecified').toLowerCase()))
    }).join(' · ')
  }
  function decisionCard(i, review, simple = false) {
    const row = review?.[i.id?.split('/').pop()]
    const proof = (i.proof || []).map(p => ({...p}))
    for (const site of Object.values(row?.locations || {})) {
      const p = proof[site.index - 1]
      if (p?.page === site.page && site.view?.box?.length) p.view = site.view
    }
    const views = (row?.adjudication?.locations || []).map(s => detail(s.view, 'Checked detail · Page ' + s.page)).join(' ')
    if (simple) {
      const outcome = {discussed:'Discussion', reported:'Report'}[i.type] || prettify(i.type || 'unspecified')
      const risk = text(i.uncertainty) + list(i.gaps) +
        (i.sign_warnings?.length ? '<p>Check the amount sign in the original before use.</p>' : '')
      return `<article class="hOutcome">
        <div class="hOutcomeTop">${pill(outcome, i.type === 'approved' ? 'ok' : 'blue')}
          <div class="runButtons">${pageLinks(proof)}</div></div>
        <h3 lang="he" dir="rtl">${esc(i.title || i.subject)}</h3>
        ${text(i.summary || i.operative)}
        ${risk ? '<div class="hBlocker"><strong>Check before use</strong>' + risk + '</div>' : ''}
        ${fold('Details and evidence', item({...i, proof}, true) + views)}
      </article>`
    }
    return fold(he(i.title || i.subject), item({...i, proof}) + views)
  }
  function arm(k, value, doc) {
    const { initial, final } = value,
      records = final.records || [],
      blocked = final.blocked || {},
      reviews = Object.entries(final.review || {})
    if (!final.stages && active.includes(doc.status) && final.status === 'validation_incomplete' && !final.failure)
      return `<section class="hArm"><h3>${names[k]}</h3><p>Review in progress. Decisions will appear when the review finishes.</p></section>`
    const holds = reviews.filter(([key]) => blocked[key])
    const failures = reviews.flatMap(([key, v]) =>
      ['initial', 'independent']
        .filter((s) => v[s]?.error)
        .map((s) => '<small>' + esc(prettify(key)) + ' · ' + prettify(s) + '</small>' + text(v[s].error)),
    )
    const checks = `${stageProgress(final)}
      ${sourceReview(final.source_review)}
      ${scanHistory(final.scan_search)}
      ${diagnosis(final)}
      ${submissionChecks(final.failed_checks)}`
    const failure = final.failure ? '<div class="notice">' + esc(final.failure) + '</div>' : ''
    const coverage = fold('Source coverage and limitations', (final.source_coverage || []).map(c =>
        '<small>' + esc(prettify(c.status)) + '</small>' + list(c.questions) +
        fold('Original AI review note', text(c.reason)) + proofs(c.proof)).join(''))
    const history = `${fold('Validation details', list(final.issues))}
      ${fold('Validation failures (' + failures.length + ')', failures.join(''))}
      ${investigationHistory(final.investigations)}
      ${fold((final.investigations?.initial?.first_checked_revision ?
        'First checked reading · revision ' + num(final.investigations.initial.first_checked_revision) :
        'Original reading') + ' (' + (initial.items?.length || 0) + ' items)', reading(initial), false, true)}
      ${fold(
        'Verified units and review history',
        reviews
          .filter(([key, row]) => !blocked[key] && !row.coverage_only)
          .map(([key, v]) => review(key, v))
          .join(''),
        false, true,
      )}`
    const meeting = final.meeting
    const context = meeting?.kind === 'context'
    if (readable(batch) && !doc.blind) {
      const documentDates = [...new Set((meeting?.dates || []).filter(d => d.role === 'document').map(d => d.value))]
      const scheduled = context && final.source_review?.confirmed && final.source_review.date?.role === 'scheduled'
        ? final.source_review.date.value : null
      const date = meeting?.date ? 'Meeting ' + meeting.date :
        documentDates.length === 1 ? (context ? 'Issued ' : 'Document date ') + documentDates[0] : ''
      const held = holds.filter(([key]) => key.startsWith('items:')).length
      const needsReview = holds.length || !['complete', 'context'].includes(final.status)
      const participantsOnly = holds.length && holds.every(([key]) => key.startsWith('participants:'))
      const reviewLabel = held ? num(held) + (held === 1 ? ' item needs review' : ' items need review') :
        participantsOnly ? num(holds.length) + (holds.length === 1 ? ' participant needs review' : ' participants need review') : 'Needs review'
      const firstHold = holds.find(([key]) => key.startsWith('items:')) || holds.find(([key]) => !key.startsWith('agenda:'))
      const outcome = records.length ? outcomeSummary(records) : needsReview ? reviewLabel :
        context ? 'Background document' : 'No decisions recorded'
      return `<section class="hArm hReader">
        <div class="hDocHead"><div>
          <h2>${esc(doc.city)} · <span data-h-tally class="${needsReview && !records.length ? 'hPending' : ''}">${outcome}</span></h2>
          <small>${date ? esc(date) + ' · ' : ''}${scheduled ? 'Scheduled meeting ' + esc(scheduled) + ' · ' : ''}${he(doc.title)}</small>
        </div><a href="${original(doc)}" target="_blank" rel="noopener">Open original ${icon('open')}</a></div>
        ${needsReview && records.length ? `<div class="notice hReviewNote">${reviewLabel}
          ${firstHold ? `<button class="textButton" data-h-jump="${esc(firstHold[0])}">See why ${icon('right')}</button>` : ''}</div>` : ''}
        ${failure}
        ${final.verification_only ? '<div class="notice">Offline check only</div>' : ''}
        ${final.source_review?.confirmed === false ? sourceReview(final.source_review) : ''}
        ${meeting?.uncertainty ? '<div class="hBlocker">' + text(meeting.uncertainty) + '</div>' : ''}
        ${context ? `<article class="hOutcome">
          <div class="hOutcomeTop"><strong>No meeting decision</strong><div class="runButtons">${pageLinks(meeting.proof)}</div></div>
          ${text(meeting.reason)}${fold('Document details and evidence', reading({meeting}))}</article>` : ''}
        ${records.map(i => decisionCard(i, final.review, true)).join('')}
        ${held ? '<p class="hPending">Withheld from results. Open an item to see why.</p>' : ''}
        ${heldReviews(holds, blocked, true)}
        ${coverage}
        ${fold('Review and processing details', `<small>${names[k]} · ${esc(doc.doc)} · ${service(k, doc.costs[k])} · ${duration(doc.costs[k].elapsed)}</small>` +
          checks + history, false, true)}
        <small class="hFootnote">AI review only · Saved separately from the decision register</small>
      </section>`
    }
    return `<section class="hArm"><div class="spread"><h3>${names[k]}</h3>${badge(final.status)}</div>
      <small>${service(k, doc.costs[k])} · ${duration(doc.costs[k].elapsed)} · ${num(records.length)} admitted by extraction</small>
      ${savedOutcomes(records)}
      ${observations(doc.measurements?.[k])}
      ${grade(doc.scores?.[k], doc.measurements?.[k]?.initial.reference_kind)}
      ${checks}${failure}
      ${context ? fold('Supporting document details', reading({meeting}),true) :
        records.length ? records.map((i) => decisionCard(i, final.review)).join('') : '<p>No verified decisions</p>'}
      ${heldReviews(holds, blocked)}
      ${coverage}${history}
    </section>`
  }
  function documentView(doc) {
    const reference = (doc.reference || [])
      .map((r) =>
        fold(
          esc(r.id) + ' · ' + he(r.subject) + ' · ' +
            (r.withhold?.includes('disposition') ? 'Disposition withheld' : esc(prettify(r.disposition))),
          (r.withhold?.length ? '<small>Withheld fields · ' + r.withhold.map((k) => esc(prettify(k))).join(', ') + '</small>' : '') +
            text(r.operative) + text(r.reason) + proofs(r.proof) +
            fold('Joint components', proofs(r.components)) +
            fold('Retained details', (r.details || []).map((d) =>
              '<small>' + esc(prettify(d.field)) + (d.component ? ' · ' + value(d.component) : '') +
              '</small>' + value(d.value) + proofs(d.proof)).join('')),
        ),
      )
      .join('')
    const issues = doc.issues
      .map(
        (i) => '<strong>' + esc(prettify(i.phase)) + ' review' + (i.field ? ' · ' + esc(prettify(i.field)) : '') + '</strong>' + text(i.reason) + proofs(i.proof),
      )
      .join('')
    if (readable(batch) && !doc.blind && Object.keys(doc.arms).length === 1) {
      const [k, v] = Object.entries(doc.arms)[0]
      return (doc.warning ? '<p class="notice">' + esc(doc.warning) + '</p>' : '') +
        fold('Unresolved judgments (' + doc.issues.length + ')', issues) + arm(k, v, doc)
    }
    return `<div class="hDocHead"><div><strong>${esc(doc.city)}</strong> · ${he(doc.title)}
      <small>${esc(doc.doc)} · ${doc.pages} physical page${doc.pages === 1 ? '' : 's'}</small></div>
      <div class="runButtons">${badge(doc.status)}${cite({ page: 1 })}
      <a href="${original(doc)}" target="_blank" rel="noopener">Open original ${icon('open')}</a></div></div>
      ${doc.warning ? '<p class="notice">' + esc(doc.warning) + '</p>' : ''}
      ${doc.blind ? '<p class="notice">Answers withheld until both blinded assessments finish.</p>' : ''}
      ${doc.status === 'unrun' ? '<p class="nothing">This document has not been processed.</p>' : ''}
      ${doc.status === 'excluded' ? '<p class="notice">Neither approach was scored. Candidate answers remain available for inspection.</p>' : ''}
      ${fold('Unresolved judgments (' + doc.issues.length + ')', issues)}
      ${fold('Reference actions (' + (doc.reference?.length || 0) + ')', reference)}
      <div class="hPair">${Object.entries(doc.arms)
        .map(([k, v]) => arm(k, v, doc))
        .join('')}</div>`
  }
  function searchTerm(q) {
    q = q.replace(/[\u061c\u200e\u200f\u202a-\u202e\u2066-\u2069]/g, '')
      .replace(/^[−﹣－‒–‐‑]/, '-').replace(/^[＋﹢]/, '+').replace(/^([+-])\s+/, '$1')
    if (!/^[+−-]?(?:\d+|\d{1,3}(?:,\d{3})+)(?:\.\d+)?$/.test(q) || q.length > 100)
      return { matches: text => text.toLocaleLowerCase().includes(q), amount: null }
    const [whole, fraction = ''] = q.replaceAll(',', '').replace('−', '-').split('.')
    const tail = fraction.replace(/0+$/, '')
    const amount = (whole.startsWith('-') && BigInt(whole) === 0n && tail ? '-' : '') +
      BigInt(whole).toString() + (tail ? '.' + tail : '')
    // Only structured amounts and explicit identifiers are numeric search targets.
    // Raw excerpts, draft history, multipliers and zero-based diagnostic paths
    // must never manufacture a match for another value or the opposite sign.
    return { amount, matches: text => String(text) === q }
  }
  function numericMatch(d, amount, matches) {
    const match = r => !!r && (matches(r.ref) || (r.facts || []).some(f =>
      f.kind === 'amount' ? amountValue(f) === amount || (f.scale == null && matches(f.value)) :
        f.kind === 'identifier' && matches(f.value)))
    return Object.values(d.arms).some(({final}) =>
      (final.records || []).some(match) || Object.keys(final.blocked || {}).some(id => {
        const row = final.review?.[id]
        return match(row?.initial?.value) || match(row?.independent?.value)
      }))
  }
  function display() {
    const q = $('#hSearch').value.trim().toLocaleLowerCase()
    const { amount, matches } = searchTerm(q)
    const rows = batch.documents.filter(d => {
      if (!q) return true
      if (amount !== null) return numericMatch(d, amount, matches)
      return matches(JSON.stringify([d.title, d.city, d.doc, d.issues, d.reference, d.arms]))
    })
    if (!rows.includes(selected)) selected = rows[0]
    $('#hDocument').innerHTML = rows
      .map(
        (d) =>
          `<option value="${esc(d.doc)}" ${d === selected ? 'selected' : ''}>${esc(d.city)} · ${esc(d.title)} · ${label(d.status)}</option>`,
      )
      .join('')
    $('#hSelected').innerHTML = selected
      ? esc(selected.city) + ' · ' + he(selected.title) + ' · ' + esc(label(selected.status)) : 'No matching documents'
    const single = readable(batch) && batch.total === 1
    $('#hMatches').textContent = single ? '' : rows.length + ' of ' + batch.total + ' documents'
    $('#hContent').innerHTML = selected
      ? documentView(selected)
      : '<p class="nothing">No matching decisions or documents</p>'
    if (q && selected) {
      for (const fact of $$('#hContent [data-h-amount]')) {
        if (fact.dataset.hAmount === amount && !fact.closest('.hHistory')) fact.classList.add('hMatch')
      }
      const cards = $$('#hContent .hOutcome')
      const matched = cards.filter(card => amount === null ? matches(card.textContent) :
        card.querySelector('.hMatch') || [...card.querySelectorAll('[data-h-identifier]')].some(n => matches(n.dataset.hIdentifier)))
      if (matched.length && matched.length < cards.length) {
        for (const card of cards) card.hidden = !matched.includes(card)
        $('#hMatches').textContent = matched.length + ' of ' + cards.length + ' items shown'
      }
      for (const el of $$('#hContent details')) {
        const arm = el.closest('.hArm')
        if (matched.length && el.closest('.hReader > .hHistory')) continue
        if (amount === null && el.parentElement.matches('.hOutcome') &&
            [...el.parentElement.querySelectorAll(':scope > [lang=he]')].some(n => matches(n.textContent))) continue
        if (el.closest('.hHistory') && arm?.querySelector('.hMatch:not(.hHistory *)')) continue
        if (el.querySelector('.hMatch') || (amount === null ? matches(el.textContent) :
            [...el.querySelectorAll('[data-h-identifier]')].some(n => matches(n.dataset.hIdentifier)))) el.open = true
      }
      // Keep each reader's matches under its own heading. A fresh render restores source order.
      for (const answer of $$('#hContent .hAnswer')) {
        const hits = answer.querySelectorAll(':scope > .hMatch')
        if (!hits.length) continue
        const rest = document.createElement('details')
        const summary = document.createElement('summary')
        summary.textContent = 'More details and evidence'
        rest.append(summary, ...answer.children)
        answer.append(...hits, rest)
      }
    }
  }
  function activity() {
    const recovery = (batch.recovery || []).map((v) => '<p>' + esc(v) + '</p>').join('')
    return (
      fold('Saved validation interruptions and recovery', recovery) +
        batch.activity
          .map(
            (v) => `<div class="hEvent"><div><b>${esc(v.stage || names[v.arm])}</b>
      <small>${esc(v.doc)}</small></div><div>${v.role ? esc(prettify(v.role.replace('.', ' · '))) + ' · ' + esc(label(v.state)) : stamp(v.at)}</div>
      <div>${v.arm ? service(v.arm, v) + ' · ' + duration(v.elapsed) + '<small>' + num(v.input + v.output) + ' tokens · ' + usd(v.reserved) + ' reserved</small>' : ''}</div></div>`,
          )
          .join('') || '<p class="nothing">Preparing evidence…</p>'
    )
  }
  function costGrid() {
    const services =
      batch.mode === 'hebrew_pair'
        ? ['direct', 'api', 'evaluation']
        : [batch.mode === 'hebrew_direct' ? 'direct' : 'api']
    return services
      .map((k) => {
        const c = batch.costs[k]
        const count = batch.counts?.api
        const average = k === 'api' && count > 0 && c.calls && !c.unknown && !c.reserved && !active.includes(batch.state)
          ? `<small>$${(c.receipts / 1e9 / count).toFixed(4)} per saved item · ${num(count)} saved · all API attempts included</small>`
          : ''
        return `<div><small>${names[k]}</small><strong>${service(k, c)}</strong>${average}
        <small>${num(c.input)} in · ${num(c.output)} out · ${duration(c.elapsed)}</small>
        <small>Standard estimate ${usd(c.standard)}</small></div>`
      })
      .join('')
  }
  function render() {
    const root = $('#candidateDetail')
    const excluded = batch.documents.find((d) => d.status === 'excluded')
    const simple = readable(batch)
    const documents = section === 'documents'
    const back = '<button class="textButton" data-cmd="resultsPane">All results</button>'
    const header = `<div class="panelHead"><div><h2>${esc(title(batch, modes))}</h2>
      <small>GPT-6.2 Sol · Low · Standard · AI review only</small></div>
      <div class="runButtons">${badge(batch.state)}${back}</div></div>
      <div class="hSummary"><div class="spread"><b>${progress(batch)} · ${batch.total - batch.attempted} not run</b>
      <small>${funds(batch)}</small></div><div class="hCosts">${costGrid()}</div>
      <small>${batch.budget ? 'API spending is estimated from receipts. ' : ''}${batch.mode === 'hebrew_pair' ? 'Standard estimates apply the same rates to both approaches. ' : ''}${batch.mode !== 'hebrew_api' ? 'Credits are estimates.' : ''}</small>
      ${
        excluded
          ? `<div class="notice spread"><span>${esc(excluded.city)} was excluded from both scores. The final assessment is unresolved.</span>
        <button class="textButton" data-h-issues>Inspect judgments ${icon('right')}</button></div>`
          : batch.note
            ? '<div class="notice">' + esc(batch.note) + '</div>'
            : ''
      }</div>`
    const compact = simple && documents
    const alerts = (batch.note ? '<div class="notice">' + esc(batch.note) + '</div>' : '') +
      (Object.values(batch.costs).some(c => c.reserved || c.unknown) ? '<div class="notice">Check outstanding usage in Costs and activity.</div>' : '')
    const tabs = simple ? (documents ? back + '<button data-h-tab="activity">Costs and activity</button>' :
      '<button data-h-tab="documents">Back to results</button>') :
      ['documents', 'activity'].map(k => `<button data-h-tab="${k}" aria-pressed="${section === k}">${prettify(k)}</button>`).join('')
    root.innerHTML = `${compact ? alerts : header}
      <div class="hTools${simple ? ' hSimpleTools' : ''}"><div class="runButtons">${tabs}</div>
      ${documents ? `<input id="hSearch" aria-label="Search decisions, amounts or IDs" type="search" dir="auto" placeholder="Search decisions, amounts or IDs">
        <label class="hPicker" ${simple && batch.total === 1 ? 'hidden' : ''}><span id="hSelected" aria-hidden="true"></span><select id="hDocument" aria-label="Candidate document" dir="auto"></select></label><small id="hMatches" aria-live="polite"></small>` : ''}</div>
      <div id="hContent"></div>`
    if (section === 'documents') {
      $('#hSearch').oninput = display
      $('#hDocument').onchange = (e) => {
        selected = batch.documents.find((d) => d.doc === e.target.value)
        display()
      }
      display()
    } else $('#hContent').innerHTML = activity()
    root.addEventListener('click', click)
  }
  function click(e) {
    if (e.target.closest('[data-h-issues]')) {
      section = 'documents'
      selected = batch.documents.find((d) => d.status === 'excluded')
      render()
      const issues = $('#hContent > details')
      if (issues) {
        issues.open = true
        issues.scrollIntoView({ block: 'start' })
      }
      return
    }
    const tab = e.target.closest('[data-h-tab]')
    if (tab) {
      section = tab.dataset.hTab
      render()
    }
    const jump = e.target.closest('[data-h-jump]')
    if (jump) {
      const target = [...jump.closest('.hArm').querySelectorAll('[data-h-held]')].find(n => n.dataset.hHeld === jump.dataset.hJump)
      if (target) {
        const group = target.closest('details')
        if (group) group.open = true
        target.querySelector('details').open = true
        target.querySelector('summary').focus()
        target.scrollIntoView({block:'start'})
      }
      return
    }
    const ref = e.target.closest('[data-page], [data-h-box]')
    if (!ref || !selected) return
    const show = (n, region) => {
      modal(
        'Original · Page ' + n + ' of ' + selected.pages,
        `<div class="spread"><button id="hPrev" ${n <= 1 ? 'disabled' : ''}>Previous</button>
        <a href="${original(selected)}" target="_blank" rel="noopener">Open original</a>
        <button id="hNext" ${n >= selected.pages ? 'disabled' : ''}>Next</button></div>
        ${region ? `<div class="spread"><small>Detail from the original</small>
        <button id="hSize" aria-controls="hDetail">Fit width</button></div>
        <div class="hEnlargement" tabindex="0" dir="ltr"><img id="hDetail" alt="Enlarged area from page ${n}" src="${original(selected, n, region)}"></div><small>Full page</small>` : ''}
        <img id="hPage" alt="Original page ${n}" src="${original(selected, n)}">`,
        'source',
      )
      $('#hPrev').onclick = () => show(n - 1)
      $('#hNext').onclick = () => show(n + 1)
      if (region) {
        const image = $('#hDetail'), frame = image.parentElement
        const center = () => {
          frame.scrollLeft = (frame.scrollWidth - frame.clientWidth) / 2
          frame.scrollTop = (frame.scrollHeight - frame.clientHeight) / 2
        }
        image.onload = center
        if (image.complete) center()
        $('#hSize').onclick = () => {
          const fit = image.classList.toggle('fit')
          $('#hSize').textContent = fit ? 'Enlarge' : 'Fit width'
          center()
        }
      }
      for (const image of [$('#hPage'), $('#hDetail')].filter(Boolean))
        image.onerror = () => image.replaceWith('Source unavailable or changed.')
    }
    show(Number(ref.dataset.hPage || ref.dataset.page),
      ref.dataset.hBox ? {box:ref.dataset.hBox, view:ref.dataset.hView} : undefined)
  }
  function leave() {
    version++
    batch = null
    selected = null
  }
  async function open(id, tab, labels, dialog) {
    leave()
    const n = version
    $('#candidateDetail').textContent = 'Loading results…'
    const data = await api('candidate', { id })
    if (n !== version) return
    batch = data
    section = tab
    modal = dialog
    modes = labels
    render()
  }
  async function refresh(runs) {
    if (!batch || !active.includes(batch.state) || $('#batchDialog').open) return
    const job = runs.find((r) => r.id === batch.id)
    if (!job || (job.stage === batch.stage && section !== 'activity' && job.state === batch.state && job.done === batch.done)) return
    const n = version
    const data = await api('candidate', { id: job.id })
    if (n !== version) return
    const query = $('#hSearch')?.value
    batch = data
    selected = data.documents.find((d) => d.doc === selected?.doc)
    render()
    if (query && $('#hSearch')) {
      $('#hSearch').value = query
      display()
    }
  }
  return { hint, preview, exclusions, usd, history, work, open, leave, refresh }
})()
