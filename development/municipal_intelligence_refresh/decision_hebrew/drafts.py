"""One private, host-bound checked answer per investigation or evaluation."""
from copy import deepcopy
import json

from . import contract as C, corrections, review, validation
from .evidence import digest, require, unique_fields

MAX_CHECKS = 3


def fingerprint(value):
    return digest(json.dumps(value, ensure_ascii=False, sort_keys=True, allow_nan=False).encode())


def feedback(answer, source, seen, schema, packet, first=None):
    if schema == C.RULING:
        require(seen, "חסרה בדיקת תמונת המקור")
        _, errors, details = review.resolve(packet["disputes"], answer, source, seen)
    else:
        require(schema == C.READING, "Missing evaluation check")
        errors, details = {}, {}
        for section, units in validation.units(answer, source, seen, first).items():
            for n, entry in units.items():
                if not entry["error"] and not entry["gaps"]:
                    continue
                key = f"{section}/{n - 1}"
                if entry["error"]:
                    errors[key] = entry["error"]
                # A discarded secondary date can still be repaired without holding the meeting.
                raw = answer[section] if section == "meeting" else answer[section][n - 1]
                issues = list(validation.citation_issues(raw, source, seen, section if section == "meeting" else key))
                if issues:
                    details[key] = issues
    result = dict(blocked=errors)
    if details:
        result["citation_issues"] = details
    return result


class Draft:
    def __init__(self, source, schema, packet, role, evaluate=None):
        self.source, self.schema, self.packet, self.role = source, schema, packet, role
        self.evaluate = evaluate or feedback
        self.history = []
        self.first = self.value = self.current = None
        self.submitted = False
        self.candidate = self.evaluate is feedback
        self.findings = {}
        self.redirects = []
        self.required = []

    def binding(self, seen):
        return fingerprint([self.source.info, self.role, self.packet, self.schema,
                            self.value, sorted(seen), self.history, self.findings])

    def check(self, name, args, seen):
        require(not self.submitted, "Already submitted")
        require(len(self.history) < MAX_CHECKS, "Draft check limit reached")
        require(name == "check_draft" or self.candidate and name == "revise_draft", "Unknown draft operation")
        previous = self.value
        findings, rejected = {}, None
        changes = []
        fresh = self.first is None
        if name == "revise_draft":
            try:
                # Inspection may expand page coverage between checks. Validate
                # the old receipt first and bind the new check to all pages seen.
                scanned = set(self.history[-1]["seen"]) if self.history else set()
                require(self.current and scanned <= seen and self.current == self.binding(scanned),
                        "נדרשת טיוטה בדוקה ותואמת")
                self.value, findings = corrections.revise(previous, args, self.schema, self.packet,
                    self.source, seen, len(self.history), self.required)
            except ValueError as exc:
                rejected = str(exc)
        else:
            self.value = deepcopy(args)
        if self.candidate and not fresh and not rejected:
            try:
                if not validation.diagnostics(self.value, self.schema):
                    changes = corrections.changes(previous, self.value, self.history[-1]["feedback"], self.required)
                    require(changes or findings or self.history[-1]["feedback"].get("invalid"), "לא בוצע תיקון ממשי")
                elif self.required:
                    raise ValueError("מבנה תיקון שגוי. נשמרה הגרסה הקודמת.")
            except ValueError as exc:
                rejected = str(exc)
        if rejected:
            self.value = previous
            findings, changes = {}, []
        self.current = None
        result = self.evaluate_current(seen)
        if self.candidate and not fresh and not rejected:
            prior = self.history[-1]["feedback"]
            regressions = set(corrections.targets(result)) - set(corrections.targets(prior))
            # A malformed targeted edit or newly broken sibling cannot displace checked work.
            if (result.get("invalid") and name == "revise_draft" or
                    regressions and not result.get("invalid") and not any(k.startswith("resolutions/") and k.count("/") > 1
                    for k in prior["blocked"])):
                rejected = "התיקון פגע ביחידה אחרת או במבנה. נשמרה הגרסה הקודמת."
                self.value = previous
                findings, changes = {}, []
                result = self.evaluate_current(seen)
        if self.candidate and not fresh and result.get("invalid"):
            self.value = previous  # a malformed full answer never replaces the last checked inventory
        self.findings.update(findings)
        images = sorted(seen)
        revision = len(self.history) + 1
        result["checks_left"] = MAX_CHECKS - revision
        if rejected:
            result["rejected"] = rejected
        if self.candidate:
            self.required = [k for k in corrections.targets(result) if k not in self.findings]
            if self.required or rejected:
                result.update(revision=revision, required=self.required if result["checks_left"] else [],
                              next="submit" if not result["checks_left"] or not self.required else
                              "check_draft" if result.get("invalid") else "revise_draft")
                if self.required and not result.get("invalid"):
                    result["tasks"] = corrections.tasks(self.value, self.packet, result, self.source)
        check = dict(sha256=fingerprint([self.value, images]), seen=images, feedback=deepcopy(result))
        if self.candidate:
            check.update(tool=name, changes=changes, findings=list(findings))
            if revision > 1 or result.get("invalid"):
                check["request"] = deepcopy(args)
        self.history.append(check)
        if not result.get("invalid"):
            if self.first is None:
                self.first = deepcopy(self.value)
                self.first_revision = revision
            self.current = self.binding(seen)
        return result

    def evaluate_current(self, seen):
        problems = validation.diagnostics(self.value, self.schema)
        try:
            if self.schema == C.RULING:
                # Claim identity must be unambiguous. The remainder of each ruling is
                # checked in resolve(), so one malformed choice cannot erase a sibling.
                require(isinstance(self.value, dict) and self.value.keys() == {"resolutions"}
                        and isinstance(self.value["resolutions"], list), "חסרה רשימת הכרעות")
                for group in self.value["resolutions"]:
                    require(isinstance(group, dict), "מבנה הכרעה אינו תקין")
                    for key in ("section", "a", "b"):
                        validation.structure(group.get(key), C.RESOLUTION["properties"][key], key)
            elif problems:
                raise ValueError("נמצאו שגיאות מבנה. תקן את כל הנתיבים יחד והגש שוב טיוטה מלאה.")
            require(seen == set(self.source.text) or self.schema == C.RULING,
                    "חסרה תמונת מקור מלאה בעמודים " + str(sorted(set(self.source.text) - seen)))
            args = (deepcopy(self.value), self.source, seen, self.schema, self.packet)
            result = (feedback(*args, first=self.first) if self.evaluate is feedback else self.evaluate(*args))
        except ValueError as exc:
            result = dict(invalid=True, blocked={"draft": str(exc)})
        if problems:
            result["structure"] = problems
            result["guidance"] = ("נתיבים מאפס. [i..j] טווח כולל, {a,b} כל השדות הרשומים. missing חסר, unexpected מיותר, type סוג שגוי, "
                                  "enum ערך מחוץ לרשימה, empty ריק. השאר שדות תקינים ללא שינוי."
                                  + C.guide(self.schema))
        if self.schema != C.RULING and set(self.source.text) - seen:
            result["missing_full_pages"] = sorted(set(self.source.text) - seen)
        return result

    @staticmethod
    def compact(result):
        # The persisted diagnostics keep the full reason at every path.
        if not result.get("tasks"):
            return result
        blocked = dict(result["blocked"])
        for group in result["tasks"]:
            if group["kind"] == "numbered_evidence" and len(group["records"]) > 1:
                for row in group["records"]:
                    blocked[row["unit"]] = "ref · חסר מספור בציטוט"
        return dict(result, blocked=blocked)

    def continuation(self, seal):
        """Return the next instruction on the same chain, with a hard refusal bound."""
        validation.structure(seal, C.SEAL)
        if not self.candidate or not self.required or len(self.history) >= MAX_CHECKS:
            return None
        revision = len(self.history)
        if sum(r["revision"] == revision for r in self.redirects) >= MAX_CHECKS - 1:
            return None
        prompt = dict(reason="ההגשה מוקדמת. בדוק במקור ותקן עכשיו או נמק כל חסם לפי הראיות. אין להגיש סיכום בלבד.",
                      feedback=self.compact(self.history[-1]["feedback"]))
        self.redirects.append(dict(revision=revision, audit=seal["audit"]))
        return prompt

    def tool_result(self, name, args, seen):
        result = self.check(name, args, seen)
        audit = dict(revision=len(self.history), checked=self.current)
        if self.candidate:
            check = self.history[-1]
            audit["revised"] = bool(check["changes"] or check["findings"])
        # Never expose bindings, private answers or receipts in the tool response.
        return (json.dumps(self.compact(result), ensure_ascii=False, sort_keys=True, separators=(",", ":"), allow_nan=False),
                audit)

    def finish(self, seal, seen, *, limit_reached=False):
        validation.structure(seal, C.SEAL)
        validation.hebrew(seal["audit"])
        require(not self.submitted and self.current and self.current == self.binding(seen),
                "Unchecked, stale or already submitted draft, invalid coverage or changed binding")
        reason = None
        if self.candidate and self.required:
            if len(self.history) == MAX_CHECKS:
                reason = "checks_exhausted"
            elif limit_reached:
                reason = "investigation_limit_reached"
            else:
                require(sum(r["revision"] == len(self.history) for r in self.redirects) >= MAX_CHECKS - 1,
                        "Correction required before submission")
                reason = "continued_submission_refused"
        self.submitted = True
        return deepcopy(dict(redirects=self.redirects, findings=self.findings, stop=reason, answer=self.value,
                             first_checked=self.first, first_checked_revision=self.first_revision,
                             checks=self.history, seal=seal, receipt=self.current, images=sorted(seen)))


def initial_reading(stage):
    """Project new drafts for Desk and comparison. Historical snapshots keep their original shape."""
    if "first_checked" not in stage:
        return stage.get("first_draft", stage["answer"])
    value = stage["first_checked"]
    check = stage["checks"][stage["first_checked_revision"] - 1]
    seen = check["seen"] if "receipt" in stage else check["feedback"]["seen"]
    require(not check["feedback"].get("invalid") and check["sha256"] == fingerprint([value, seen]),
            "Invalid initial snapshot")
    if "receipt" not in stage:
        return value
    validation.structure(value, C.READING)
    return review.reading(value, seen, stage["seal"]["audit"])


def edit_summary(check):
    # A safe Desk projection. Never expose prompts, provider messages or bindings.
    if check.get("tool") != "revise_draft" or check["feedback"].get("rejected"):
        return []
    result = []
    for edit in check["request"]["edits"]:
        if "outcome" in edit:
            continue
        key = next(k for k in ("proof", "fact", "record") if k in edit)
        row = edit[key]
        field = key + ("/" + str(edit["index"]) if "index" in edit else "")
        label = row.get("value") or row.get("reason") or row.get("subject")
        result.append(dict(unit=edit["unit"], field=field, value=label,
                           evidence=list(corrections.proofs(row))[:2]))
    return result


def summary(stage):
    checks = stage.get("checks", [])
    if not checks:
        return None
    first = checks[0]["feedback"]
    if "receipt" in stage:
        return dict(first_checked_revision=stage["first_checked_revision"], checks=len(checks),
                    corrections=sum(bool(c.get("changes") or c.get("findings")) if "changes" in c else i > 0
                                    for i,c in enumerate(checks)), initial_blocks=list(first["blocked"]),
                    redirects=len(stage.get("redirects", [])), stop=stage.get("stop"),
                    history=[dict(revision=i+1, tool=c.get("tool", "check_draft"),
                                  changed=c.get("changes", []), rejected=c["feedback"].get("rejected"),
                                  problems=c["feedback"]["blocked"], findings=c.get("findings", []),
                                  edits=edit_summary(c))
                             for i,c in enumerate(checks)], findings=stage.get("findings", {}),
                    unresolved=list(checks[-1]["feedback"]["blocked"]), audit=stage["seal"]["audit"])
    extra = {}
    previews = [c["feedback"]["preview"] for c in checks if "preview" in c["feedback"]]
    if previews:
        extra.update(first_survivors=previews[0]["survive"],survivors=previews[-1]["survive"],
                     checked_sha256=previews[-1]["sha256"])
    return dict(first_checked_revision=stage.get("first_checked_revision",1),checks=len(checks),**extra,
                corrections=sum(bool(q["changes"] and q["changes"]["edits"]) for q in checks),
                initial_blocks=list(first["blocked"]),initial_field_issues=first.get("total",0),
                unresolved=stage["seal"]["unresolved"],audit=stage["seal"]["audit"])
