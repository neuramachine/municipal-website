"""Opt-in private Decision Desk review. Reuse the normal review engine and full source checks."""
import argparse
import json
from pathlib import Path

import agent_desk as desk
import agent_review as ar
import record_decisions as decisions
import record_review as review
from desk_scope import fingerprint as fp
from store import require


DELIVERY="""
You have the original full pages now. Inspect them. Decide what else you need. Where the
evidence and references are clear, submit the complete typed answer directly inside
{"submission": ...} in this step. No routine zoom or draft confirmation is needed.
Where it would help accuracy, inspect details at the needed scale. Group independent views
in one functions.exec if convenient. Do not trade evidence, coverage or independent judgment
for brevity. For complex references you may check one inner draft with inspect_original.
Only after a draft, {"submission":null} confirms it, or replace it in full in submission.
Up to 8 detail views, 600 seconds, one turn. Give concise reasons and explicit limitations."""


class Direct(decisions.DecisionReview):
    def make_request(self,stage,payload,schema,pages):
        instructions=(ar.instructions(stage) if stage in ("read","check_read")
                      else ar.COMMON+"\n"+self.prompts[stage])
        if stage=="review_source" and self.grant["plan"].get("inputs",{}).get("projection") in (3,4):
            instructions=ar.COMMON+"\n"+review.SOURCE_TRANSLATED
        return dict(stage=stage,profile=desk.SOL_MEDIUM,instructions=instructions+DELIVERY,
                    input=payload,schema=schema,pages=pages)


def checked_source(out):
    """Reconstruct the source roles from an optimized fresh investigation, even
    if the downstream decision task stopped. Never access previous decisions.
    """
    spec=desk.read(out/"plan.json")
    work=Path(spec["work"])
    current=review.replay_plan(spec,_prior_plan(dict(fresh=str(work)),out))
    require(spec["inputs"]["source"]==dict(fresh=str(work)) and out.resolve(strict=True)==out
            and review.replay_files(spec["code"],current["code"])
            and dict(spec,code=current["code"],inputs=current["inputs"])==current
            and spec["inputs"] in (current["inputs"],dict(current["inputs"],projection=3),
                                   dict(current["inputs"],projection=2),
                                   dict(source=dict(fresh=str(work)))),
            "Different original, permissions or reading plan")
    permit=out/"permit.json"
    def replay(presentation):
        r=review.open_review(Direct,spec,permit,replay=True)
        book=review.align_source(r,*review.pair(r),presentation=presentation)
        auth=desk.read(permit)
        require(all(auth["issued"]<=v["record"]["started"]<=v["record"]["ended"]<auth["expires"]
                    for v in r.jobs.values()),"Unapproved source time")
        r.guard()
        return r,book
    modern="projection" in spec["inputs"]
    r,book=replay(modern)
    desk.freeze(r.folder/"checked.json",book,True)
    if not modern:
        before=r.chain
        r,book=replay(True)
        require(before==r.chain,"Source judgments changed during revalidation")
    return r,book


def plan(source,out):
    if "fresh" in source:
        from native_actions import plan as native_plan
        require(set(source)=={"fresh"},"Fresh assessments cannot receive earlier findings")
        return native_plan(Path(source["fresh"]),out)
    return _prior_plan(source,out)


def _prior_plan(source,out):
    """Only prior English receipts and explicit already-checked English handoffs."""
    files=[Path(__file__).resolve(),Path(decisions.__file__).resolve()]
    if "fresh" in source:
        require(set(source)=={"fresh"},"Fresh assessments cannot receive earlier findings")
        work=Path(source["fresh"])
        rec,doc,live=review.current(work)
        require(doc["rules"]==desk.store.RULES and doc["sha"]==live["sha256"],
                "Changed document or source rules")
        binding=dict(source=source,projection=4)
        turns=6
    else:
        reader,book=decisions.evidence(source)
        work=reader.work
        binding=dict(source=source,checked=fp(book),chain=reader.chain)
        turns=3
    return review.prepare(work,out,"private_direct_review",binding,implementation=files,turns=turns)


def execute(spec,permit,*,replay=False):
    if spec.get("task")=="private_hebrew_review":
        from native_actions import execute as run_native
        return run_native(spec,permit,replay=replay)[2]
    source=spec["inputs"]["source"]
    out=Path(spec["destination"])
    require(replay or "fresh" not in source,"Use a fresh Hebrew review plan for this original")
    current=_prior_plan(source,out)
    expected=current
    if replay:
        require(review.replay_files(spec["code"],current["code"]),"Different review roles")
        expected=dict(review.replay_plan(spec,current),code=spec["code"])
        if "fresh" in source and "projection" not in spec["inputs"]:
            expected=dict(expected,inputs=dict(source=source))
        elif "fresh" in source and spec["inputs"].get("projection") in (2,3):
            expected=dict(expected,inputs=dict(source=source,projection=spec["inputs"]["projection"]))
    require(expected==spec,"Different inputs or processor")
    reader=review.open_review(Direct,spec,permit,replay=replay)
    if "fresh" in source:
        book=review.align_source(reader,*review.pair(reader),presentation="projection" in spec["inputs"])
        ancestor=reader.chain
    else:
        previous,book=decisions.evidence(source)
        reader.receipts.update(previous.receipts)
        ancestor=previous.chain
    desk.freeze(reader.folder/"checked.json",book,replay)
    if "fresh" in source and "projection" in spec["inputs"]:
        from direct_reading import seal
        desk.freeze(reader.folder/"checked.seal.json",seal(reader,book),replay)
    result=decisions.decide(reader,book,context=bool(book.get("issuer_review")))
    require(_prior_plan(source,out)==current,"Different inputs or processor after review")
    return review.finish(reader,permit,dict(result,source=spec["original"],checked=fp(book),
                         meeting=book["meeting"],reference=ancestor))


def verified(out):
    spec=desk.read(out/"plan.json")
    require(spec["destination"]==str(out),"Different private destination")
    return execute(spec,out/"permit.json",replay=True)


if __name__=="__main__":
    parser=argparse.ArgumentParser(description=__doc__)
    parser.add_argument("action",choices=["preview","run","verify"])
    parser.add_argument("out",type=Path)
    parser.add_argument("--source",type=json.loads)
    args=parser.parse_args()
    folder=args.out.resolve()
    if args.action=="preview":
        spec=plan(args.source,folder)
        folder.mkdir(mode=0o700)
        desk.save(folder/"plan.json",spec)
        print(desk.dump(spec))
    else:
        spec=desk.read(folder/"plan.json")
        require(spec["destination"]==str(folder),"Different private destination")
        result=execute(spec,folder/"permit.json",replay=args.action=="verify")
        print(desk.dump(dict(usage=result["tokens"],turns=result["turns"],private=len(result["private"]))))
