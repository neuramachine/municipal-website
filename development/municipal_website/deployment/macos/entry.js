(() => {
  'use strict'
  const home = '/progress-timeline/'
  const handoff = 'municipal-account-handoff'
  // Old bookmarks and Google callbacks land here. Only restore a resident site
  // URL saved by this tab. Never put a draft question in the Google request.
  if (location.pathname === '/_account/') {
    // Reader's feed has no embedded account dialog. Open the dashboard for
    // setup, Desk sign-in and returns without a saved decision.
    let target = location.origin === 'http://127.0.0.1:31986'
      ? '/municipalities/ask?research=1&progress_preview=1&municipality=municipality-katzrin&view=records'
      : home + '?view=records'
    const hash = location.hash.slice(1)
    const returning = ['signed-in','google_failed'].includes(hash)
    if (returning && location.protocol === 'https:') {
      try {
        const pending = JSON.parse(sessionStorage.getItem('reader.google'))
        if (pending?.until > Date.now()) {
          location.replace('/_account/reader/?view=records#' + hash)
          return
        }
      } catch {}
    }
    const intent = {mode: returning || hash === 'desk' || hash === 'logs' ? hash : 'account'}
    const setup = new URLSearchParams(hash).get('setup')
    if (setup && !returning) intent.setup = setup
    try {
      if (returning) {
        const saved = JSON.parse(sessionStorage.getItem('municipal-google-return'))
        sessionStorage.removeItem('municipal-google-return')
        if (saved && saved.until > Date.now()) {
          const url = new URL(saved.href)
          if (url.origin === location.origin && url.pathname === home && !url.username && !url.password) {
            target = url.href
            if (saved.logs === true) {
              intent.mode = 'logs'
              intent.googleFailed = hash === 'google_failed'
            } else intent.draft = saved.draft
          }
        }
      }
      sessionStorage.setItem(handoff, JSON.stringify({...intent, until:Date.now()+60000}))
    } catch {}
    location.replace(target)
    return
  }
  const brand = document.querySelector('.SearchHeader .municipalityBrand')
  if (!brand) return
  const button = document.createElement('button')
  button.type = 'button'
  button.id = 'site-account'
  button.title = 'כניסה'
  button.setAttribute('aria-label',button.title)
  button.setAttribute('aria-haspopup','dialog')
  button.setAttribute('aria-controls','account-dialog')
  button.innerHTML = '<svg viewBox="0 0 24 24" aria-hidden="true"><circle cx="12" cy="12" r="9.4"/><circle cx="12" cy="9.5" r="3.1"/><path d="M5.5 18.7c1.8-5 11.2-5 13 0"/></svg><b aria-hidden="true"></b>'
  // Keep the Reader's brand, municipality selector and search in their native order.
  if (document.body.classList.contains('reader')) {
    brand.closest('.SearchHeader').append(button)
    return
  }
  // The classic site has a fixed four-column grid.
  const group = document.createElement('div')
  group.className = 'account-brand'
  brand.before(group)
  group.append(brand, button)
})()
