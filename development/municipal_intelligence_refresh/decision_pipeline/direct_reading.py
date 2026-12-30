"""Source-only handoff for signed-in optimized reviews. No decision access."""
import argparse
from pathlib import Path
import sys

import pymupdf

import agent_desk as desk
from desk_scope import fingerprint
from store import dump, require, sha

FORMAT="decision-desk.direct-source.v1"


def seal(reader,book):
    return dict(format=FORMAT,source=fingerprint(reader.source),manifest=fingerprint(reader.info),
                chain=reader.chain,checked=fingerprint(book),source_index=reader.document.binding(),
                eligible=bool(book["kind"]=="original" and book["can_extract"] and not book["discrepancy"]
                              and all(g["kind"] in ("date_only","material","detached")
                                      for g in book["risks"].values())))


def prepare(work):
    """Add a missing sidecar to an older optimized review. Never replace a seal."""
    from efficient_review import checked_source
    reader,book=checked_source(work)
    receipt=seal(reader,book)
    desk.freeze(reader.folder/"checked.seal.json",receipt,False)
    return receipt


def disposition(item,region):
    choice=region["mapping"]
    status=region["result"]
    # Legacy whole-document grading treats every adjudicated representation
    # as limited. For private, passage-level use require a complete, unconditional
    # choice against both readings. No omissions, unresolved mark or detached link.
    if (status=="limited" and choice.get("support",{}).get("use")=="passage"
            and region.get("adjudicator_evidence") and not choice["uncertainty"].strip()
            and choice["choose"] in ("first","second") and not item.get("observation_only")
            and not desk.review.undated_act(item) and not any(k in region for k in
            ("retained","peer","binding_issue","issues","context_only"))):
        status="confirmed" if choice["choose"]=="first" else "corrected"
    return status


def passage(reader,book,region,pid,ordinal):
    entry=book["passages"][pid]
    item=book["evidence"][pid]
    n=entry["page"]
    original=item["original"]
    image=reader.info["pages"][n-1]["image_sha"]
    views=[[{k:v[k] for k in ("box","region","unit")} for v in side
            if v["role"]=="direct" and v["page"]==n and v["pdf"]==reader.doc["sha"]
            and v["render"]==image] for side in item["evidence"]]
    require(len(views)==2 and all(views),"Missing independent original inspection")
    status=disposition(item,region)
    deps=set(item.get("requires",[]))
    deps.update(p for p in (entry.get("header"),item.get("annotation_of")) if p and p!=pid)
    joins=item.get("word_joins",[])
    return dict(locator=fingerprint([reader.doc["sha"],n,original,ordinal]),passage=pid,
                physical=n,original=original,english=entry["quote"],form=entry.get("kind","text"),
                cells=entry.get("cells",[]),requires=sorted(deps),views=views,header=entry.get("header"),
                choice=item.get("choice"),finance=item["finance"],state=item["state"],
                date_role=item["date_role"],iso=item["iso"],word_joins=joins,
                numbers=desk.review.reading_numbers.profile(original,joins),result=status,
                limited=bool(item.get("observation_only") or status=="limited"),
                source_dates=item.get("source_dates",[]))


def consume(work,spec):
    from efficient_review import checked_source
    consent=desk.sharing_consent(work,spec)
    reader,book=checked_source(work)
    receipt=seal(reader,book)
    desk.freeze(reader.folder/"checked.seal.json",receipt,True)
    h=reader.doc["sha"]
    require(receipt["eligible"] and spec["original"]==h and spec["synthetic"] is False
            and not reader.grant["synthetic"] and reader.info["renderer"]==pymupdf.VersionBind,
            "Unavailable original, review or renderer")
    pages=[]
    with pymupdf.open(reader.doc["path"]) as pdf:
        for p,meta in zip(pdf,reader.info["pages"],strict=True):
            scale=min(2.25,(desk.render.MAX_PIXELS/p.rect.get_area())**.5)
            image=p.get_pixmap(matrix=pymupdf.Matrix(scale,scale),alpha=False,annots=True)
            require(sha(image.tobytes("png"))==meta["image_sha"],"Changed physical page")
            pages.append(dict(physical=meta["page"],image=meta["image_sha"]))
    regions={k:g for page in book["pages"] for g in page["regions"] for k in g.get("passages",[])}
    rows=[]
    positions={}
    for pid,p in book["passages"].items():
        key=p["page"],book["evidence"][pid]["original"]
        positions[key]=positions.get(key,0)+1
        rows.append(passage(reader,book,regions[pid],pid,positions[key]))
    reader.guard()
    require(consent==desk.sharing_consent(work,spec),"Changed sharing consent")
    return dict(sha=h,selection=reader.grant["selection"],seal=spec["seal"],consent=consent,
                synthetic=False,renderer=reader.info["renderer"],locator_text=list(reader.document.text.values()),
                source_index=receipt["source_index"],pages=pages,passages=rows,uncertainty=book["risks"])


if __name__=="__main__":
    cli=argparse.ArgumentParser(description=__doc__)
    cli.add_argument("--work",type=Path,required=True)
    cli.add_argument("--consume-checked",action="store_true")
    args=cli.parse_args()
    print(dump(consume(args.work,desk.review.unique_json(sys.stdin.read()))
               if args.consume_checked else prepare(args.work)))
