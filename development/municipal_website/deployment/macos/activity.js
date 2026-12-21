// Count actions in the shared resident document. No query, full URL, account or tab ID is sent.
(function startActivity() {
  'use strict'
  // A prepared Reader can be discarded without ever being shown.
  if (window.frameElement?.parentElement.inert) {
    window.addEventListener('reader-activated',startActivity,{once:true})
    return
  }
  const root = document.getElementById('rag-dashboard')
  const detail = document.getElementById('narrative-timeline-detail')
  if (!root || !detail) return

  function count(event, item) {
    fetch('/_account/activity', {
      method:'POST', headers:{'Content-Type':'application/json'},
      body:JSON.stringify({event,item}), keepalive:true
    }).catch(() => {}) // Viewing the website must work even if measurement is unavailable.
  }
  // The browser already scopes session storage to this tab and site.
  let returning = false
  try {
    returning = Boolean(sessionStorage.getItem('municipal-tab-opened'))
    sessionStorage.setItem('municipal-tab-opened','1')
  } catch {}
  count(returning ? 'reload' : 'visit')

  // A landing page displays a featured item before anyone chooses a decision.
  // Follow actual selection changes, including bookmarks and in-page navigation.
  // The dashboard sometimes resolves the default record via replaceState
  // before this deferred script runs. Use the URL actually requested.
  const initial = performance.getEntriesByType('navigation')[0]
  const params = new URL(initial?.name || location.href).searchParams
  const navigation = window.parent.performance.getEntriesByType('navigation')[0]
  // Returning to the saved selection after signing in is also a restoration.
  const returningFromAccount = window.parent.document.referrer === location.origin+'/_account/'
  const explicit = !returningFromAccount && navigation?.type !== 'reload' &&
    !window.frameElement?.hasAttribute('data-featured-entry') &&
    (params.has('record') || params.has('event'))
  let first = true, selected = ''
  function selection() {
    const id = detail.dataset.episodeId
    if (root.dataset.loaded !== 'true' || !id || detail.hidden || id === selected) return
    if (!first || explicit) count('record',id)
    selected = id
    first = false
  }
  const observer = new MutationObserver(selection)
  observer.observe(root,{attributeFilter:['data-loaded']})
  observer.observe(detail,{attributeFilter:['data-episode-id','hidden']})
  selection()

  function source(element) {
    if (!element) return
    const url = new URL(element.href || element.src,location.href)
    if (url.origin !== location.origin) return
    const match = url.pathname.match(/^\/(?:context-api\/corpus-source|municipalities\/api\/ui\/rag-dashboard\/narratives\/source)\/([^/]+)$/)
    if (match) count('source',decodeURIComponent(match[1]))
    else if (url.pathname === '/municipalities/api/source') count('source',url.searchParams.get('id'))
  }
  // A document link can open in the Reader's archive viewer or in a new tab.
  // Count the action once, independently of image downloads, retries and page changes.
  document.addEventListener('click', event => {
    if (event.isTrusted && !event.button) source(event.target.closest('a[href]'))
  }, true)
  function watchPreviews() {
    for (const dialog of document.querySelectorAll('#narrative-evidence-dialog, #source-snapshot-dialog')) {
      new MutationObserver(() => {
        if (dialog.open) source(dialog.querySelector('a[href]') || dialog.querySelector('img[src]'))
      }).observe(dialog,{attributeFilter:['open']})
    }
  }
  if (document.readyState === 'loading') document.addEventListener('DOMContentLoaded',watchPreviews)
  else watchPreviews()
})()
