(() => {
  'use strict'
  const dialog = document.getElementById('account-dialog')
  const entry = document.getElementById('site-account')
  if (!dialog || !entry) return
  const $ = id => dialog.querySelector('#'+id)
  const search = document.getElementById('ask-question')
  const ask = document.querySelector('.searchAskButton')
  const counter = document.createElement('span')
  counter.id = 'account-search-counter'
  ask?.after(counter)
  ask?.setAttribute('aria-describedby', counter.id)
  const errors = {
    invalid_email:'כתובת הדוא״ל אינה תקינה.',
    invalid_login:'כתובת הדוא״ל או הסיסמה שגויות.',
    registration_failed:'לא ניתן ליצור את החשבון. אם כבר נרשמת, אפשר לעבור לכניסה.',
    short_password:'יש לבחור סיסמה באורך 15 תווים לפחות.',
    setup_expired:'קישור ההקמה פג או כבר היה בשימוש. יש לפתוח קישור חדש מהמחשב המקומי.',
    try_later:'בוצעו ניסיונות רבים. אפשר לנסות שוב בעוד חמש דקות.',
    google_failed:'הכניסה עם Google לא הושלמה. אפשר לנסות שוב.',
    google_unavailable:'הכניסה עם Google אינה מוגדרת כראוי באתר זה. אפשר להיכנס עם דוא״ל וסיסמה.',
    forbidden:'אין הרשאה לפעולה זו. יש להיכנס שוב עם חשבון מנהל.',
    sign_in:'יש להיכנס שוב לחשבון.'
  }
  let intent = {}
  try {
    const saved = JSON.parse(sessionStorage.getItem('municipal-account-handoff'))
    sessionStorage.removeItem('municipal-account-handoff')
    if (saved && saved.until > Date.now()) intent = saved
  } catch {}
  let {setup = '', mode = ''} = intent
  let register = Boolean(setup), user, members = [], busy = false

  // Session reads issue scoped meter cookies. Order them with identity
  // changes, including when two Reader tabs open at the same time.
  let requests = Promise.resolve()
  function request(action, data) {
    const send = () => accountRequest(action, data)
    const next = requests.then(() => navigator.locks
      ? navigator.locks.request('municipal-account', send) : send())
    requests = next.catch(() => {})
    return next
  }
  async function accountRequest(action, data) {
    const response = await fetch('/_account/'+action, data ? {
      method:'POST', headers:{'Content-Type':'application/json'}, body:JSON.stringify(data)
    } : {cache:'no-store', signal:AbortSignal.timeout(10000)})
    const result = await response.json()
    if (!response.ok) throw Error(result.error)
    if (action === 'session') result.refreshAfter = Number(response.headers.get('X-Account-Refresh-After'))
    if (['register','login','logout','request-upgrade'].includes(action)) notifyTabs(action)
    return result
  }
  function error(code) {
    $('account-error').hidden = !code
    $('account-error').textContent = code ? errors[code] || 'לא ניתן להשלים את הפעולה כעת. יש לנסות שוב.' : ''
  }
  async function perform(task) {
    if (busy) return
    busy = true
    const buttons = dialog.querySelectorAll('button:not(#account-close)')
    buttons.forEach(b => b.disabled = true)
    error('')
    try { await task() }
    catch (e) { error(e.message) }
    finally {
      buttons.forEach(b => b.disabled = false)
      busy = false
    }
  }
  function show(panel, title, info) {
    for (const id of ['guest','member','account-offer','account-management']) $(id).hidden = panel !== id
    $('account-title').textContent = title
    $('account-info').textContent = info
    dialog.scrollTop = 0
  }
  function balance() {
    return `חיפושי AI שנותרו${user.email ? ' היום' : ''}: ${user.search.remaining}`
  }
  function form() {
    const title = mode === 'logs' ? 'כניסת מנהל ליומן המערכת' : setup ? 'הגדרת חשבון מנהל' : register ? 'יצירת חשבון'
      : mode === 'sign_in' ? 'כדי להמשיך, יש להיכנס לחשבון' : 'כניסה לחשבון'
    const info = setup ? 'קישור חד־פעמי. אפשר להירשם או להיכנס לחשבון קיים כדי להגדיר אותו כמנהל.'
      : mode === 'logs' ? (user.email ? 'לחשבון הנוכחי אין הרשאת מנהל. יש להיכנס עם חשבון המנהל המקומי.' : 'כדי לצפות ביומן יש להיכנס עם חשבון המנהל המקומי.')
      : mode === 'desk' ? 'יש להיכנס עם חשבון מנהל כדי לגשת לכלי ההעשרה.'
      : mode === 'sign_in' ? balance() + ' · השאלה שלך נשמרה כאן.'
      : balance()
    show('guest',title,info)
    $('account-google').hidden = !user.google
    $('password').autocomplete = register ? 'new-password' : 'current-password'
    $('password').minLength = register ? 15 : 1
    $('hint').hidden = !register
    $('submit').textContent = register ? 'יצירת חשבון' : 'כניסה'
    $('mode-label').hidden = $('mode').hidden = mode === 'logs'
    $('mode-label').textContent = register ? 'כבר יש לך חשבון?' : 'עדיין אין לך חשבון?'
    $('mode').textContent = register ? 'כניסה לחשבון' : 'הרשמה'
  }
  function profile() {
    show('member', user.admin ? 'כלי ניהול' : 'החשבון שלי', user.email)
    if (!user.admin && mode === 'desk') error('forbidden')
    $('tools').replaceChildren()
    for (const [label, url] of user.links) {
      const a = document.createElement('a')
      a.textContent = label
      a.href = url
      a.target = '_blank'
      a.rel = 'noopener noreferrer'
      $('tools').append(a)
    }
    if (user.admin && location.hostname === '127.0.0.1') {
      const update = document.createElement('button')
      update.type = 'button'
      update.textContent = 'Update Katzrin content'
      const result = document.createElement('span')
      result.setAttribute('role','status')
      update.onclick = async () => {
        update.disabled = true
        result.textContent = 'Checking for changes…'
        try {
          await accountRequest('update-katzrin', {})
          const link = document.createElement('a')
          link.href = 'http://127.0.0.1:31986/progress-timeline/?research=updates'
          link.target = '_blank'
          link.rel = 'noopener noreferrer'
          link.textContent = 'View private update progress'
          result.replaceChildren(link)
        } catch (e) {
          result.textContent = e.message === 'updates_busy' ? 'An update is already running.' : 'Open Website Updates.command on this Mac and try again.'
        } finally { update.disabled = false }
      }
      $('tools').append(update, result)
    }
    $('account-manage').hidden = !user.admin
    $('account-plan').hidden = user.admin
    $('account-upgrade').hidden = user.tier !== 'free'
    if (user.admin) return
    $('account-tier').textContent = user.tier === 'paid' ? 'חברות בעמותה' : 'חשבון רגיל'
    $('account-upgrade').textContent = user.requested ? 'מצב בקשת ההצטרפות' : 'מידע על חברות בעמותה'
    const {limit, remaining} = user.search
    $('account-balance').textContent = balance()
    $('account-meter').max = limit
    $('account-meter').value = remaining
  }
  function offer() {
    const paid = user.tier === 'paid'
    const title = user.requested ? 'הבקשה התקבלה' : paid ? 'מכסת החיפוש היומית הסתיימה' : 'הצטרפות לעמותה'
    const info = user.requested ? 'בקשת ההצטרפות לעמותה ממתינה לבדיקה.'
      : balance() + (user.search.remaining === 0 ? ' · המכסה תתחדש בחצות לפי שעון ישראל.' : '')
    show('account-offer', title, info)
    $('account-benefit').textContent = `לחברי העמותה עד ${user.limits.paid} חיפושי AI ביום`
    $('account-terms').textContent = paid ? '' : user.requested ? 'אפשר לעקוב אחר הבקשה בחשבון שלך. דמי החבר אינם נגבים באתר.'
      : 'החברות בעמותה כרוכה בדמי חבר. דמי החבר אינם נגבים באתר.'
    $('request-upgrade').hidden = user.requested || paid
  }
  function listMembers() {
    const term = $('member-search').value.toLowerCase().trim()
    const list = $('member-list')
    list.replaceChildren()
    for (const member of members.filter(m => m.email.includes(term))) {
      const row = document.createElement('div')
      row.className = 'member-row'
      row.dataset.state = member.state
      const email = document.createElement('bdi')
      email.dir = 'ltr'
      email.textContent = member.email
      const detail = document.createElement('small')
      const state = {free:'חשבון רגיל',requested:'בקשת הצטרפות לעמותה',paid:'חברות בעמותה'}[member.state]
      const method = member.google ? 'Google' : 'דוא״ל וסיסמה'
      detail.textContent = state + ' · ' + method + ' · #' + member.id
      row.append(email,detail)
      function action(plan, label) {
        const button = document.createElement('button')
        button.type = 'button'
        button.textContent = label
        button.onclick = () => perform(async () => {
          if (!confirm(`${label}?\n${member.email} · ${method} (#${member.id})\nהפעולה מעדכנת את הגישה באתר בלבד. דמי חבר אינם נגבים כאן.`)) return
          await request('membership',{user:member.id, plan})
          await manage()
        })
        row.append(button)
      }
      if (member.state !== 'paid') action('paid','מתן גישה לחברי העמותה')
      if (member.state !== 'free') action('free',member.state === 'requested' ? 'דחיית הבקשה' : 'החזרה לחשבון רגיל')
      list.append(row)
    }
    if (!list.childElementCount) list.textContent = 'לא נמצאו חשבונות.'
  }
  async function manage() {
    members = (await request('members')).members
    show('account-management', 'ניהול חברי העמותה', 'לפני מתן גישה יש לוודא שהחברות בעמותה אושרה ושהחשבון נכון. דמי החבר מנוהלים בנפרד.')
    listMembers()
  }
  // Share an invalidation only. Each tab reads its own account from the
  // server, without exposing credentials or trusting another tab's count.
  const channel = window.BroadcastChannel && new BroadcastChannel('municipal-account')
  function notifyTabs(action='refresh') { channel?.postMessage(action) }
  let renewal, retryRead
  async function refresh() {
    try {
      user = await request('session')
    } catch (err) {
      counter.textContent = ''
      if (!retryRead) retryRead = setTimeout(sync, 1500)
      throw err
    }
    clearTimeout(retryRead)
    retryRead = null
    clearTimeout(renewal)
    if (user.refreshAfter > 0) renewal = setTimeout(sync, Math.min(2147483647, user.refreshAfter*1000))
    const label = user.admin ? 'ניהול' : user.tier === 'paid' ? 'החברות שלי בעמותה' : user.email ? 'החשבון שלי' : 'כניסה'
    counter.textContent = user.admin ? '' : balance()
    entry.classList.toggle('signed-in', Boolean(user.email))
    entry.title = user.email ? label+' · '+user.email : label
    entry.setAttribute('aria-label',label)
    entry.querySelector('b').textContent = (user.email || '').slice(0,1).toUpperCase()
  }
  function showLogsAccess() {
    if (user.admin) {
      window.top.location.replace('/_account/logs/')
      return
    }
    register = false
    form()
  }
  function open(reason = '') {
    mode = reason
    perform(async () => {
      if (!dialog.open) {
        show('', 'החשבון שלי', 'טוענים את פרטי החשבון…')
        dialog.showModal()
      }
      await refresh()
      if (!dialog.open) return
      if (mode === 'logs') showLogsAccess()
      else if (!user.email || (setup && !user.admin)) form()
      else if ((reason === 'upgrade' && user.tier === 'free') ||
               (reason === 'daily_limit' && user.tier === 'paid')) offer()
      else profile()
      if (reason === 'google_failed' || (mode === 'logs' && intent.googleFailed)) error('google_failed')
    })
  }
  function reveal(visible) {
    $('password').type = visible ? 'text' : 'password'
    $('reveal-password').setAttribute('aria-pressed',String(visible))
  }
  entry.onclick = () => open()
  $('account-close').onclick = $('account-later').onclick = () => dialog.close()
  dialog.addEventListener('click', event => {
    if (event.target !== dialog) return
    const rect = dialog.getBoundingClientRect()
    if (event.clientX < rect.left || event.clientX > rect.right ||
        event.clientY < rect.top || event.clientY > rect.bottom) dialog.close()
  })
  dialog.addEventListener('close', () => {
    $('credentials').reset()
    reveal(false)
    error('')
    members = []
    $('member-list').replaceChildren()
    $('member-search').value = ''
    register = Boolean(setup)
    if (['sign_in','upgrade','daily_limit'].includes(mode) && search?.value) search.focus({preventScroll:true})
    mode = ''
  })
  $('reveal-password').onclick = () => reveal($('password').type === 'password')
  $('mode').onclick = () => { register = !register; error(''); form() }
  $('credentials').onsubmit = event => {
    event.preventDefault()
    perform(async () => {
      await request(register ? 'register' : 'login', {email:$('email').value,password:$('password').value,setup})
      setup = ''
      await refresh()
      if (mode === 'logs') {
        $('credentials').reset()
        return showLogsAccess()
      }
      dialog.close()
    })
  }
  $('google').onclick = () => perform(async () => {
    const result = await request('google',{setup})
    // Never leave the decision for a placeholder client or a different site's callback.
    const target = new URL(result.url, location.origin)
    const client = target.searchParams.get('client_id') || ''
    const callbackOrigin = location.origin === 'http://127.0.0.1:31982'
      ? 'http://127.0.0.1:31986' : location.origin
    if (target.origin !== 'https://accounts.google.com' ||
        !/^[a-zA-Z0-9_-]+\.apps\.googleusercontent\.com$/.test(client) ||
        target.searchParams.get('redirect_uri') !== callbackOrigin + '/_account/google/callback') {
      throw Error('google_unavailable')
    }
    try {
      const draft = !search.closest('form')?.classList.contains('hasSearchMatch') ? search.value : ''
      sessionStorage.setItem('municipal-google-return', JSON.stringify({
        href:window.top.location.href, draft, logs:mode === 'logs', until:Date.now()+600000
      }))
    } catch {}
    window.top.location.assign(target.href)
  })
  $('logout').onclick = () => perform(async () => {
    await request('logout',{})
    await refresh()
    dialog.close()
  })
  $('account-upgrade').onclick = offer
  $('request-upgrade').onclick = () => perform(async () => {
    await request('request-upgrade',{})
    await refresh()
    offer()
  })
  $('account-manage').onclick = () => perform(manage)
  $('member-search').oninput = listMembers
  $('account-back').onclick = profile
  async function sync() {
    const previous = user
    try { await refresh() } catch { return }
    if (!dialog.open || busy) return
    if (mode === 'logs') return showLogsAccess()
    if (!user.email || (setup && !user.admin)) form()
    else if (previous?.email !== user.email || previous?.tier !== user.tier || !$('member').hidden) profile()
    else if (!$('account-offer').hidden) offer()
  }
  if (channel) channel.onmessage = sync
  // The original site reports completion. Reader reports all outcomes,
  // including a minute throttle, a dropped response and a failed retry.
  for (const name of ['municipal-search-completed','municipal-search-settled']) {
    document.addEventListener(name, () => { notifyTabs(); sync() })
  }
  document.addEventListener('municipal-access', event => open(event.detail))
  window.addEventListener('online', sync)
  window.addEventListener('pageshow', e => { if (e.persisted) sync() })
  window.addEventListener('focus', () => { if (!document.hidden && !busy) sync() })
  document.addEventListener('visibilitychange', () => { if (!document.hidden) sync() })
  if (mode === 'signed-in') notifyTabs('login')
  if (['account','desk','logs','google_failed'].includes(mode)) open(mode)
  else refresh().catch(()=>{})

  // Wait for the dashboard's own initial selection before restoring a draft.
  // The reader can edit and submit it. Authentication never runs the model.
  if (intent.draft && search) {
    const root = document.getElementById('rag-dashboard')
    const restore = () => {
      if (!root.dataset.loaded) return
      ready.disconnect()
      search.value = intent.draft
      search.dispatchEvent(new Event('input',{bubbles:true}))
      if (!dialog.open) search.focus({preventScroll:true})
    }
    const ready = new MutationObserver(restore)
    ready.observe(root,{attributes:true,attributeFilter:['data-loaded']})
    restore()
  }
})()
