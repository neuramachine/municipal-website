/* Display-only names and document-count order. Existing option values, selected
   municipality, eligibility and change handlers remain owned by the renderer. */
(() => {
  'use strict';
  const select = document.getElementById('narrative-municipality');
  if (!select) return;
  fetch('/municipality-menu.json').then(response => {
    if (!response.ok) throw Error('Municipality display reference unavailable');
    return response.json();
  }).then(reference => {
    const entries = reference.municipalities;
    const observer = new MutationObserver(update);
    function update() {
      observer.disconnect();
      const selected = select.value;
      const options = [...select.options];
      const collection = JSON.parse(document.getElementById('decision-collection')?.textContent || 'null');
      const counts = new Map();
      const authorityCounts = new Map();
      for (const municipality of collection?.municipalities || []) {
        const count = municipality.source_count ?? municipality.document_count;
        if (!Number.isFinite(count)) continue;
        counts.set(municipality.id, count);
        const code = entries[municipality.id]?.authority_code;
        // Aliases describe the same authority: use its available count once,
        // never sum aliases or change the source collection itself.
        if (code != null) authorityCounts.set(code, Math.max(authorityCounts.get(code) ?? 0, count));
      }
      const documentCount = option => authorityCounts.get(entries[option.value]?.authority_code) ?? counts.get(option.value) ?? -Infinity;
      for (const option of options) {
        const entry = entries[option.value];
        if (entry) option.textContent = entry.name_he;
      }
      // Missing document counts are unknown, not zero. Keep them last and
      // use Hebrew alphabetical order only as a tie-breaker.
      options.sort((a, b) => {
        if (!a.value || !b.value) return Number(Boolean(a.value)) - Number(Boolean(b.value));
        const pa = documentCount(a);
        const pb = documentCount(b);
        return (pa === pb ? 0 : pa > pb ? -1 : 1) || a.textContent.localeCompare(b.textContent, 'he') || a.value.localeCompare(b.value);
      });
      // Several saved IDs can refer to one official authority. Show one choice
      // per verified code, retaining the selected alias so old links keep their
      // exact meaning. Unknown codes are never merged just by similar names.
      const authorities = new Map();
      for (const option of options) {
        const code = entries[option.value]?.authority_code;
        if (code == null) continue;
        if (!authorities.has(code) || option.value === selected) authorities.set(code, option);
      }
      for (const option of options) {
        const code = entries[option.value]?.authority_code;
        const duplicate = code != null && authorities.get(code) !== option;
        if (duplicate && !option.hasAttribute('data-municipality-alias')) {
          option.dataset.municipalityAlias = JSON.stringify({hidden: option.hidden, disabled: option.disabled});
          option.hidden = true;
          option.disabled = true;
        } else if (!duplicate && option.hasAttribute('data-municipality-alias')) {
          Object.assign(option, JSON.parse(option.dataset.municipalityAlias));
          delete option.dataset.municipalityAlias;
        }
      }
      if (options.some((option, index) => select.options[index] !== option)) select.append(...options);
      select.value = selected;
      select.dataset.documentOrder = 'descending';
      select.title = 'רשויות לפי מספר המסמכים — מהמספר הגבוה לנמוך';
      observer.observe(select, {childList: true, subtree: true, characterData: true});
    }
    select.addEventListener('change', update);
    // The existing renderer can load counts after creating the select element.
    const root = document.getElementById('rag-dashboard');
    if (root) new MutationObserver(update).observe(root, {attributes: true, attributeFilter: ['data-loaded']});
    update();
  }).catch(error => console.warn(error.message));
})();
