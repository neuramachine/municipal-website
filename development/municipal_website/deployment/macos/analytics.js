(() => {
  'use strict'
  const $ = id => document.getElementById(id)
  const number = n => n.toLocaleString('en-US')
  const date = iso => iso.length === 7
    ? new Date(iso+'-01T12:00:00Z').toLocaleDateString('en-GB',{month:'short',year:'2-digit',timeZone:'Asia/Jerusalem'})
    : new Date(iso+'T12:00:00Z').toLocaleDateString('en-GB',{day:'numeric',month:'short',timeZone:'Asia/Jerusalem'})
  const metricButtons = [...$('metrics').querySelectorAll('button')]
  const definitions = {
    visit:'First load per browser tab. One person may open several tabs.',
    loads:'Dashboard loads, including reloads.',
    record:'Record selections, excluding the featured item on arrival.',
    source:'Local document links and previews opened.',
    requests:'Submitted AI searches, including blocked attempts.'
  }
  let data, days = 7, metric = 'visit', sequence = 0

  function node(tag, text, className) {
    const element = document.createElement(tag)
    if (text !== undefined) element.textContent = text
    if (className) element.className = className
    return element
  }
  function svg(tag, attrs, text) {
    const el = document.createElementNS('http://www.w3.org/2000/svg',tag)
    for (const [key, value] of Object.entries(attrs)) el.setAttribute(key,value)
    if (text !== undefined) el.textContent = text
    return el
  }
  function plot() {
    if (!data || $('results').hidden) return
    const entries = Object.entries(data.monthly || data.daily)
    const label = metricButtons.find(b => b.dataset.key === metric).firstChild.textContent
    $('definition').textContent = definitions[metric]
    $('point').textContent = ''
    const box = $('plot')
    box.replaceChildren()
    if (!data.totals[metric]) {
      box.append(node('p','No '+label.toLowerCase()+' in this period.','empty'))
      return
    }
    const width = Math.max(240,box.clientWidth), height = 188
    const max = Math.max(...entries.map(([,row]) => row[metric] || 0))
    const step = Math.ceil(max/4)
    const ticks = Math.ceil(max/step)
    const left = Math.max(32, number(ticks*step).length*8+10)
    const slot = (width-left)/entries.length
    const barWidth = Math.min(slot*.64,52)
    const chart = svg('svg',{viewBox:`0 0 ${width} ${height+38}`,role:'group','aria-label':label+(data.monthly?' per month':' per day')})
    for (let i=0;i<=ticks;i++) {
      const y = height-i*(height-14)/ticks
      chart.append(svg('line',{x1:left,x2:width,y1:y,y2:y}),
        svg('text',{x:left-9,y:y+4,'text-anchor':'end'},number(i*step)))
    }
    // Label from the latest day backwards so the current bar always has a date.
    const stride = Math.ceil(55/slot)
    entries.forEach(([day,row],i) => {
      const n = row[metric] || 0, x = left+(i+.5)*slot
      const h = (height-14)*n/(ticks*step)
      const title = date(day)+' · '+number(n)
      const group = svg('g',{tabindex:0,role:'img','aria-label':title})
      group.append(svg('title',{},title),svg('rect',{x:x-slot/2,y:0,width:slot,height:height+10,fill:'transparent'}))
      if (n) group.append(svg('rect',{x:x-barWidth/2,y:height-h,width:barWidth,height:h,rx:Math.min(5,h/2),class:'bar'}))
      if ((entries.length-1-i)%stride === 0) {
        group.append(svg('text',{x:Math.min(width-24,x),y:height+24,'text-anchor':'middle'},date(day)))
      }
      const show = () => { $('point').textContent = title }
      group.addEventListener('pointerenter',show)
      group.addEventListener('focus',show)
      group.addEventListener('click',show)
      chart.append(group)
    })
    box.append(chart)
    const [day,row] = entries.at(-1)
    $('point').textContent = date(day)+' · '+number(row[metric] || 0)
  }

  function outcomes(t, ms) {
    const answered = t.answered || 0, insufficient = t.insufficient_evidence || 0
    const completed = answered + insufficient
    $('rate').textContent = completed ? Math.round(100*answered/completed)+'%' : '—'
    $('ratio').textContent = completed ? number(answered)+' of '+number(completed)+' completed searches answered'
                                         : 'No completed searches'
    $('speed').textContent = ms == null ? '—' : ms < 100 ? '<0.1 s' : (ms/1000).toFixed(1)+' s'
    const issues = (t.busy || 0)+(t.timed_out || 0)+(t.failed || 0)
    const blocked = (t.sign_in || 0)+(t.upgrade || 0)+(t.daily_limit || 0)
    function rows(id, list) {
      const box = $(id)
      box.replaceChildren()
      for (const [label,n,tone] of list) {
        const row = node('div',undefined,'row')
        row.append(node('span',label,tone),node('b',number(n || 0)))
        box.append(row)
      }
    }
    rows('breakdown', [
      ['Answered',answered,'yes'],['Insufficient evidence',insufficient,'gap'],
      ['Access prompts',blocked,'limit'],['Service issues',issues,'issue']
    ])
    if (t.requests) {
      const strip = svg('svg',{viewBox:'0 0 100 1',preserveAspectRatio:'none','aria-hidden':'true'})
      let left = 0
      for (const [n,tone] of [[answered,'yes'],[insufficient,'gap'],[blocked,'limit'],[issues,'issue']]) {
        const width = 100*n/t.requests
        strip.append(svg('rect',{x:left,y:0,width,height:1,class:tone}))
        left += width
      }
      $('breakdown').prepend(strip)
    }
    rows('limits', [
      ['Sign-in required',t.sign_in],['Free limit reached',t.upgrade],
      ['Member limit reached',t.daily_limit],['Busy or rate limited',t.busy],
      ['Timed out',t.timed_out],['Other failures',t.failed]
    ])
  }

  function ranking(id, items) {
    const box = $(id)
    box.replaceChildren()
    if (!items.length) {
      box.append(node('p',id === 'sources' ? 'No sources opened yet.' : 'No selections yet.','empty'))
      return
    }
    const list = node('ol')
    for (const [i,item] of items.entries()) {
      const li = node('li')
      const link = (id === 'records' || id === 'sources') && $('source').value !== 'public'
      const label = node(link ? 'a' : 'span',item.title)
      label.dir = 'auto'
      if (label.tagName === 'A') {
        label.href = id === 'records' ? '/progress-timeline/?view=records&record='+encodeURIComponent(item.id)
                                      : '/context-api/corpus-source/'+encodeURIComponent(item.id)
        label.target = '_blank'
        label.rel = 'noopener noreferrer'
      }
      const meter = node('meter')
      meter.max = items[0].count
      meter.value = item.count
      meter.setAttribute('aria-hidden','true')
      li.append(node('span',String(i+1),'position'),label,node('b',number(item.count)),meter)
      list.append(li)
    }
    box.append(list)
    if (items.length>5) {
      const button = node('button','Show all '+items.length,'more')
      button.setAttribute('aria-expanded','false')
      button.onclick = () => {
        const open = list.classList.toggle('expanded')
        button.setAttribute('aria-expanded',String(open))
        button.textContent = open ? 'Show fewer' : 'Show all '+items.length
      }
      box.append(button)
    }
  }

  function render() {
    const dates = Object.keys(data.monthly || data.daily)
    const range = dates.length === 1 ? date(dates[0]) : date(dates[0])+' – '+date(dates.at(-1))
    const source = $('source').selectedOptions[0].textContent
    $('coverage').textContent = source+' · '+range+' · Israel time · Started '+date(data.started)+' '+data.started.slice(0,4)
    $('stamp').textContent = 'Updated '+new Date().toLocaleTimeString('en-GB',
      {hour:'2-digit',minute:'2-digit',timeZone:'Asia/Jerusalem'})
    for (const b of metricButtons) b.querySelector('strong').textContent = number(data.totals[b.dataset.key] || 0)
    outcomes(data.totals,data.average_ms)
    for (const id of ['records','topics','sources']) ranking(id,data[id])
    $('question-rankings').hidden = $('site').value === 'classic' || !data.question
    for (const id of ['question','question_gap']) ranking(id,data[id] || [])
    document.querySelector('.membership').hidden = !data.accounts
    for (const [key,n] of Object.entries(data.accounts || {})) $(key).textContent = number(n)
    $('results').hidden = false
    plot()
  }
  async function refresh() {
    const current = ++sequence
    const source = $('source').value
    if (data && data.source !== source) {
      $('results').hidden = true
      $('coverage').textContent = 'Loading activity…'
    }
    $('error').hidden = true
    $('refresh').disabled = true
    $('results').setAttribute('aria-busy','true')
    try {
      const response = await fetch('summary',{method:'POST',cache:'no-store',
        headers:{'Content-Type':'application/json'},body:JSON.stringify({days,site:$('site').value,source})})
      if (current !== sequence) return
      if (!response.ok) throw Error([401,403].includes(response.status) ? 'session' : 'unavailable')
      const result = await response.json()
      if (current !== sequence) return
      // An older local server may ignore the source filter during an upgrade.
      if (result.source !== source) throw Error('unavailable')
      data = result
      render()
    } catch (error) {
      if (current !== sequence) return
      data = null
      $('results').hidden = true
      $('coverage').textContent = $('source').selectedOptions[0].textContent
      $('error').textContent = error.message === 'session' ? 'Sign in with the local admin account to view analytics.'
          : source === 'public' ? 'Public analytics is unavailable. The hosting Mac must be running a release that supports analytics.'
          : 'Analytics could not be loaded. Try refreshing.'
      $('error').hidden = false
    } finally {
      if (current === sequence) {
        $('refresh').disabled = false
        $('results').removeAttribute('aria-busy')
      }
    }
  }
  for (const button of metricButtons) button.onclick = () => {
    metric = button.dataset.key
    for (const b of metricButtons) b.setAttribute('aria-pressed',String(b === button))
    plot()
  }
  for (const button of $('period').children) button.onclick = () => {
    days = Number(button.dataset.days) || button.dataset.days
    for (const b of $('period').children) b.setAttribute('aria-pressed',String(b === button))
    refresh()
  }
  $('source').onchange = $('site').onchange = $('refresh').onclick = refresh
  new ResizeObserver(plot).observe($('plot'))
  document.addEventListener('visibilitychange',() => {
    if (document.hidden) {
      ++sequence
      $('results').hidden = true
    } else refresh()
  })
  window.addEventListener('pageshow',event => { if (event.persisted) refresh() })
  refresh()
})()
