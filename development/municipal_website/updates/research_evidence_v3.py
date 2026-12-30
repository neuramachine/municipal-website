"""Read-only, additive independent reviews over a pinned /2. No index or worker imports."""
from pathlib import Path

from inputs import CODE, WORK, check, digest, read, sha, stamp
import research_evidence as v1
import research_evidence_v2 as v2

FORMAT = 'resident-evidence/3'
ROOTS = v2.ROOTS


def _interpretation(review, rows):
    """Validate a trusted completed review, never infer a claim from its sources."""
    f = review['finding']
    if (review.get('status') not in ('confirmed', 'corrected')
            or not review.get('initial') or not review.get('independent')
            or review['initial'] == review['independent']
            or (review.get('disputed') and not review.get('adjudication'))
            or not review.get('reason') or f.get('anchors') != []
            or (f['requires'] and not f['relation'].strip())):
        return
    refs = {p for role in v1.reusable.ROLES for p in f[role]}
    if set(review['sources']) != refs:
        return
    for p in refs:
        r = rows.get(p)
        if not r or r['kind'] != 'checked-passage' or r['revision'] != review['sources'][p]:
            return
    for gap in f['gaps']:
        if (gap['state'] == 'restricted' or not gap['scope'].strip() or not gap['resolve'].strip()
                or not gap['examined'] or not set(gap['examined']) <= refs):
            return
    return v1._assertion(dict(finding=f, review=digest(review),
                              verdict=dict(result=review['status'])), {}, {p:p for p in refs})


def additions(rows, reviews):
    """Project after permissions. Missing, superseded or circular dependencies stay private."""
    pending = dict(reviews)
    ready, extra = {}, {}
    while pending:
        before = len(pending)
        for name, review in list(pending.items()):
            needs = review['finding']['requires']
            if not all(k in ready for k in needs):
                continue
            del pending[name]
            data = _interpretation(review, rows)
            if not data:
                continue
            dependencies = [ready[k] for k in needs]
            data.update(requires=dependencies, job=review['job'], delivery=review['delivery'],
                        semantics=dict(scope='independent', method='retrospective source review'))
            key, row = v1.inventory.entry('assertion', digest([FORMAT, name]),
                'reviewed_interpretation', data, v1.USES, list(review['sources']) + dependencies)
            check(key not in rows and key not in extra, 'Conflicting assertion identity')
            extra[key] = row
            ready[name] = key
        if before == len(pending):
            break
    return extra, sorted(reviews.keys() - ready.keys())


def _parent(root):
    check(root.resolve() == root and root.name == 'candidate' and root.parent.parent == WORK
          and root.parent.name.startswith('research-evidence-v3'), 'Use an isolated v3 destination')
    return WORK/'research-evidence-v2'/'candidate'


def stage(root, base_pin, history, receipt, *, previous=None):
    """Operator-only. The approved receipt hash is trusted input, never taken from a query."""
    base = v2.View(_parent(root), base_pin, history)
    path, expected = receipt
    path = v1.permit.private(path)
    check(sha(path) == expected, 'Wrong final review')
    verified = read(path)
    check(verified['parent'] == base_pin and verified['status'] == 'complete'
          and verified['publication'] is False and verified['code'] == CODE, 'Incomplete review')
    proofs = {**verified['proofs'], str(path):expected}
    check(verified['proofs'] and all(Path(p).is_relative_to(root.parent) for p in proofs),
          'Expected private review files')
    watch = v2._reviews(proofs)
    # The supplementary review is valid only for local-model-eligible materials.
    # Never use a wider lookup inventory to rescue a restricted binding.
    extra, held = additions(base._rows, verified['approved'])
    check(not held, 'Missing or stale support. Reconcile the approved subset before staging.')
    data = dict(format=FORMAT, code=CODE, publication=False, parent=base_pin,
                proofs=proofs, additions=extra)
    pin = digest(data)
    head = root/'evidence-head.json'
    with v1.state.lock(v1.state.private_folder(root)):
        prior = read(v1.permit.private(head))['pin'] if head.exists() else None
        check(prior in (previous, pin), 'Another v3 version is current')
        watch()
        base.guard()
        v1.intake.save(root, 'versions', data)
        watch()
        base.guard()
        if prior != pin:
            v1.intake.put(root, head.name, dict(pin=pin), replace=True)
    return pin


class View(v2.View):
    """Pin both layers. Close the view and discard dependent caches on any guard error."""
    def __init__(self, root, pin, history, *, lookup=False):
        parent = _parent(root)
        head = v1.permit.private(root/'evidence-head.json')
        start = stamp(head)
        check(read(head) == dict(pin=pin), 'Superseded evidence version')
        data = v1.intake.load(root, 'versions', pin)
        path = v1.permit.private(root/'versions'/(pin+'.json'))
        first = stamp(path)
        check(sha(path) == pin and data['format'] == FORMAT and not data['publication']
              and data['code'] == CODE, 'Wrong evidence version')
        watch = v2._reviews(data['proofs'])
        # A private preview can rebuild its search index without changing the
        # source edition. Keep the old head pinned and verify all page grants
        # in the ordinary v2 consumer before exposing any reviewed rows.
        pin2 = data['parent']
        prior_guard = None
        if getattr(history, 'resident_projection', None) is not None:
            parent, pin2, prior_guard = project_parent(parent, pin2, history)
        super().__init__(parent, pin2, history, lookup=lookup)
        original = self.guard
        def guard():
            original()
            if prior_guard:
                prior_guard()
            watch()
            check(not head.is_symlink() and stamp(head) == start and not path.is_symlink()
                  and stamp(path) == first, 'Changed evidence handoff')
        self.guard = guard
        extra = data['additions']
        keys = self._rows.keys() | extra.keys()
        check(self._rows.keys().isdisjoint(extra) and
              all(set(x['dependencies']) <= keys for x in extra.values()), 'Broken review dependency')
        self._rows.update(extra)
        guard()


def project_parent(root, pin, history):
    """Derive an ephemeral local receipt only for an identical evidence scope."""
    data = v1.intake.load(root, 'versions', pin)
    current = v1._pin(history)
    if data['parent'] == current:
        return root, pin, None
    check(dict(data['parent'], export=current['export']) == current
          and data['code'] == CODE and data['format'] == v2.FORMAT and data['publication'] is False,
          'Changed source edition or Reader snapshot')
    head = v1.permit.private(root/'evidence-head.json')
    path = v1.permit.private(root/'versions'/(pin+'.json'))
    check(read(head) == dict(pin=pin) and sha(path) == pin, 'Different evidence origin')
    original = v2._reviews({str(head):digest(dict(pin=pin)),str(path):pin})
    levels, guard = v1.access(data['studies'], history)
    check(levels == data['levels'], 'Page access changed. Rebuild the private handoff.')
    original()
    guard()
    destination = v1.state.private_folder(history.resident_projection/'evidence')
    derived = v1.intake.save(destination, 'versions', dict(data, parent=current, derived_from=pin))
    v1.intake.put(destination, 'evidence-head.json', dict(pin=derived))
    return destination, derived, original
