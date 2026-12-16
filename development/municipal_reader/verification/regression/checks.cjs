// Decisions are independent of the browser driver and the municipality-specific fixtures.
const norm = s => String(s ?? '').normalize('NFC').replace(/[\u200e\u200f\u202a-\u202e\u2066-\u2069]/g,'').replace(/\s+/gu,' ').trim();
const verdict = (status,reason) => ({status,reason});
const pass = reason => verdict('pass',reason);
const fail = reason => verdict('fail',reason);
const unknown = reason => verdict('incomplete',reason);

function action(reference, observed) {
  if (!observed.sourceVerified || !reference.action_digest) return unknown('Missing or changed reviewed action evidence');
  if (!observed.named || !observed.activated) return fail('The answer has no usable named action to the reviewed destination');
  return observed.activated === reference.action ? pass('Activation reached the reviewed URL at the network boundary')
    : fail('Action opened another destination');
}

function statePreserved({before,after,focused,extraRequests,sourceVerified}) {
  if (!sourceVerified || !before?.query || !before.answer || !before.citations.length)
    return unknown('The reviewed answer or opened source could not be established');
  if (extraRequests !== 0) return fail('Opening a source resubmitted the question');
  for (const current of [after,focused]) {
    if (!current || current.query !== before.query || current.answer !== before.answer ||
        !current.visible || current.state !== before.state ||
        JSON.stringify(current.citations) !== JSON.stringify(before.citations))
      return fail('Question, answer or references were lost on return or refocus');
  }
  if (Object.keys(before.position).some(k=>Math.abs(after.position[k]-before.position[k])>4))
    return fail('Scroll position changed on return');
  return pass('Visible search state and position survived the round trip');
}

function selection(ref, observed) {
  if (norm(observed.selected) !== norm(ref.title)) return unknown('The expected selection could not be established');
  if (observed.key !== ref.kind+'~'+ref.id || norm(observed.heading) !== norm(observed.selected))
    return fail('The selected identity or question changed');
  const body = norm(observed.body);
  if (!body) return fail('Empty answer panel');
  if (ref.rejected && body.includes(norm(ref.rejected))) return fail('The panel still contains the reviewed unrelated answer');
  if (!ref.accepted?.length || !ref.accepted.every(s=>norm(s) && body.includes(norm(s))))
    return unknown('New answer wording requires independent source review');
  return pass('Heading, identity and independently reviewed content agree');
}

function claim(ref, observed) {
  if (!observed.questionMatched || !observed.visible || !observed.synchronized)
    return unknown('The submitted question and visible result were not established');
  if (ref.abstain) {
    if (!observed.sameEdition) return unknown('Changed data requires rechecking the reason for abstention');
    if (observed.status==='answered' || observed.answers.length || observed.statements)
      return fail('The reviewed unanswerable query received a claim');
    return observed.status==='insufficient_evidence' && observed.feedback
      ? pass('Visible evidence-limited response without claims') : unknown('No conclusive abstention');
  }
  if (observed.status !== 'answered') return unknown('No claim available for citation verification');
  const groups = observed.groups.filter(g=>g.text.some(v=>norm(v)===norm(ref.text)));
  if (!groups.length) return unknown('The displayed claim changed and requires review');
  // A page cited for a different statement cannot support this one.
  const sources = groups.flatMap(g=>g.sources);
  if (sources.some(s=>s.http!==200 || !s.named)) return fail('An evidence link is inaccessible');
  const matching = sources.filter(s=>s.digest===ref.digest);
  if (!matching.length) return sources.length ? unknown('The source version needs independent review') : fail('Claim has no evidence link');
  const cited = new Set(matching.flatMap(s=>s.pages));
  const missing = ref.pages.filter(n=>!cited.has(n));
  return missing.length ? fail('Missing linked evidence on physical page(s) '+missing.join(', '))
    : pass('All required pages are linked to the displayed claim with matching source bytes');
}

function skip(s) {
  if (!s.target || !s.before || !s.focusedLink) return unknown('The home skip control was not available to test');
  return s.active===s.target && s.home && s.visible && s.samePath
    ? pass('Reached the visible target on the original page') : fail('Skip moved away from home or did not focus its target');
}

function readable(s) {
  if (!s.sourceVerified || !s.textLength || !s.width) return unknown('Missing or unverified text');
  const issues = [];
  if (s.width > s.device+2 || s.scrollWidth > s.width+2) issues.push('viewport or overflow');
  if (!s.language || !s.direction || s.direction!==s.renderedDirection) issues.push('language or direction');
  if (!(s.font * Math.min(1,s.device/s.width) >= 14)) issues.push('effective text under 14 CSS px');
  return issues.length ? fail(issues.join(', ')) : pass('Source fits the mobile screen with readable, marked-up text');
}

function preview(s) {
  if (!s.correctPanel) return unknown('Requested answer was not observed');
  if ((s.transport||[]).some(r=>r.error||r.http>=400) || s.requests.some(r=>r.error || r.http<200 || r.http>=400 || r.image===false))
    return fail('A source preview failed, even if its element disappeared');
  if (s.requests.some(r=>r.unsupported)) return fail('An image-only endpoint was used for an unsupported media type');
  if (s.images.some(i=>!i.visible || !i.decoded)) return fail('A requested preview is hidden or undecodable');
  if (s.unresolved) return unknown('Unresolved requests or missing source metadata');
  if (s.missingText?.length) return fail('Missing accessible text-source alternatives');
  if (!s.images.length && !s.alternatives) return fail('No visible preview or usable source alternative');
  if (s.requests.some(r=>!r.matched)) return fail('A preview does not match the registered document and page');
  return pass('The selected source is available without failed or hidden previews');
}
module.exports = {norm,pass,fail,unknown,action,statePreserved,selection,claim,skip,readable,preview};
