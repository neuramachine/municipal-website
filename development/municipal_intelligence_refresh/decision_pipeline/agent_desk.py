"""Supervised whole-document Decision Desk. A single authorized, bounded cycle per workspace."""
import argparse
from contextlib import contextmanager
import fcntl
import json
import math
import os
from pathlib import Path
import sys
import time

import agent_evidence as evidence
import agent_review as review
import decision_transfer as transfer
import desk_scope as scope
import pipeline
import render
import store
from batch_candidate import review_evidence
from desk_scope import fingerprint
from store import digest, dump, require, sha

LIMITS = evidence.LIMITS
ASTRA_HIGH = dict(evidence.HARD, effort="high")
SOL_MEDIUM = dict(evidence.BASE, effort="medium")
NUMBERS = store.HERE / "reading_numbers.py"
NUMBERS_DIGEST = digest(NUMBERS)
NAVIGATION = store.ROOT / "municipal_data/collection/document_investigation.py"
NAVIGATION_DIGEST = digest(NAVIGATION)
PROJECTION = NAVIGATION.parent / "batch_candidate/review_evidence.py"
PROJECTION_DIGEST = digest(PROJECTION)


def plan(source, destination, mode, parent=None, *, astra_high=False, native=False):
    require(not astra_high or mode=="register", "Astra High is an explicit supervised selection only")
    require(Path(evidence.investigation.__file__).resolve()==NAVIGATION and digest(NAVIGATION)==NAVIGATION_DIGEST,
            "Investigation tools changed")
    require(Path(review_evidence.__file__).resolve()==PROJECTION and digest(PROJECTION)==PROJECTION_DIGEST,
            "Collection projection changed")
    require(Path(review.reading_numbers.__file__).resolve()==NUMBERS and digest(NUMBERS)==NUMBERS_DIGEST,
            "Numerical review rules changed")
    require(mode in ("register","diagnostic","private_sol_medium") and
            (parent is None)==(mode!="diagnostic"), "Invalid mode")
    private = mode=="private_sol_medium"
    require(not native or private, "Native review is private only")
    limits=LIMITS
    if native and LIMITS["pages"]<source["pages"]<=evidence.NATIVE_PAGES:
        limits=dict(LIMITS,pages=source["pages"])
    require(source["municipality"]["code"]==4100 and source["contract"]==scope.research_contract()
            and not source["reason"] and 0<source["pages"]<=limits["pages"], "Outside supervised scope")
    return dict(mode=mode, original=source["sha256"], binding=fingerprint(source),
                processor=source["contract"], numbers=NUMBERS_DIGEST, navigation=NAVIGATION_DIGEST,
                collection_projection=PROJECTION_DIGEST,
                collection_date_evidence=source.get("review",{}).get("review_sha256") if mode!="diagnostic" else None,
                destination=str(destination), predecessor=parent,
                base=SOL_MEDIUM if private else ASTRA_HIGH if astra_high else evidence.BASE,
                difficult=SOL_MEDIUM if private else ASTRA_HIGH if astra_high else evidence.HARD,
                limits=limits, signed_in_only=True,
                register=mode=="register", website=False, paid=False, repeat=False)


def approval(path, expected):
    require(path and path.resolve(strict=True)==path and path.is_file() and path.stat().st_uid==os.getuid()
            and not path.stat().st_mode & 0o077, "Separate private owner authorization required")
    permit = json.loads(path.read_bytes())
    require(set(permit)=={"plan","owner_reference","issued","expires","authorize_signed_in"}
            and permit["plan"]==expected and permit["authorize_signed_in"] is True
            and permit["issued"]<=time.time()<permit["expires"] and permit["expires"]-permit["issued"]<=86400
            and isinstance(permit["owner_reference"],str) and permit["owner_reference"].strip(),
            "Different, expired or missing owner authorization")
    return fingerprint(permit)


def save(path, value):
    """Commit without replacing an intent or a prior answer."""
    with path.open("x", encoding="utf-8") as h:
        os.fchmod(h.fileno(),0o600)
        h.write(dump(value))
        h.flush()
        os.fsync(h.fileno())


def read(path):
    require(path.resolve(strict=True)==path, "Unexpected path in private history")
    return json.loads(path.read_bytes())


def freeze(path, value, replay):
    if not path.exists():
        require(not replay, "Missing approved evidence")
        save(path,value)
    require(read(path)==value, "Changed evidence or scope: "+path.name)


def profile(stage, dispute):
    # The installed app names the client's 'low' reasoning level Light.
    difficult = False
    if stage=="resolve_read":
        difficult = "source" in dispute or any(
            not review.same_material(p["first"],p["second"]) or any(
                u["finance"]!="none" or u["state"]!="readable" or u["iso"] for u in p["first"]+p["second"])
            for p in dispute.get("pages",[]))
    if stage=="resolve_extract":
        difficult = "meeting" in dispute or "actions" in dispute
    return evidence.HARD if difficult else evidence.BASE


def request(stage, payload, schema, pages):
    settings = profile(stage,payload.get("disputes",{}))
    if stage=="resolve_read":
        payload=dict(payload,disputes=review.focused_read(payload["disputes"]))
    rules = review.instructions(stage)
    rules += (f"\nOne turn, {LIMITS['seconds_per_turn']} seconds. "
              f"Up to {LIMITS['views_per_turn']} detail views, {LIMITS['pixels_per_view']} pixels each, "
              f"{LIMITS['view_bytes_per_turn']} additional image bytes in total. "
              "Group related small views in one functions.exec when useful. For complex links, dates or "
              "mappings check the inner answer once with inspect_original draft. Review mechanical_issues. "
              "Return {\"submission\":null} to confirm that exact draft. For corrections use "
              "{\"submission\":{\"edits\":[{\"path\":\"pages/1/units/2/view\",\"json\":\"\\\"P1\\\"\"}]}}. "
              "Replace up to 24 disjoint existing fields or list entries, 1-based, with JSON-encoded values. "
              "For a direct answer or a complete revision put the full answer in submission. No retries.")
    return dict(stage=stage,profile=settings,instructions=rules,input=payload,schema=schema,pages=pages)


def navigation_document(doc, info):
    """Replay Collection's navigation on the original, keeping the raw render bundle intact."""
    import pymupdf
    raw = Path(doc["path"]).read_bytes()
    require(sha(raw)==doc["sha"]==info["sha"], "Changed navigation original")
    hashes = {p["page"]:p["text_sha"] for p in info["pages"]}
    with pymupdf.open(stream=raw, filetype="pdf") as pdf:
        require(info["renderer"]==pymupdf.VersionBind and len(pdf)==len(hashes),
                "Different navigation renderer or page count")
        return evidence.investigation.Document.from_pdf(doc["sha"],pdf,pages=hashes,native_hashes=hashes)


def collection_result(paths,source,document):
    require(document.original==source["sha256"],"Changed Collection original")
    with scope.snapshot(paths) as (_,_,collection,_):
        return review_evidence.approved(collection,source["review"],document)


def corroborated_meeting(inventory, expected, accounts, locations):
    """Use a verified catalogue date as corroboration only after both source readings.

    The observation references locate the printed field. They cannot establish its
    value, authorize another role, or settle any disagreement.
    """
    if not expected or not any(row["role"]=="meeting" and row["value"]==expected
                               and row["precision"]=="day" for row in inventory["catalogue"]):
        return None
    sightings=[]
    for reader in ("initial","independent"):
        matches=set()
        for row in inventory["observations"]:
            obs=row["observation"]
            if (row["reader"]!=reader or row["reading_status"]!="supported" or
                    obs.get("function")!="meeting" or obs.get("normalized")!=expected or
                    not obs.get("printed")):
                continue
            for ref in obs.get("refs",[]):
                anchor=inventory["anchors"][ref]
                if anchor["status"] in ("visual_locator","native_locator"):
                    matches.add((anchor["page"],obs["printed"]))
        if len(matches)!=1:
            return None
        sightings.append(matches.pop())
    if sightings[0]!=sightings[1]:
        return None
    n,printed=sightings[0]
    positions=[]
    for account,located in zip(accounts,locations,strict=True):
        meetings=[(page["page"],i,u) for page in account["pages"]
                  for i,u in enumerate(page["units"],1) if u["date_role"]=="meeting"]
        if len(meetings)!=1:
            return None
        page,i,u=meetings[0]
        if (page!=n or u["iso"]!=expected or not review.readable(u) or
                u["original"].count(printed)!=1 or not review.passages.exact(printed,u["original"]) or
                review.unit_evidence(u,n,i,located)["issues"]):
            return None
        positions.append(i)
    if len(positions)==2:
        return dict(page=n,printed=printed,value=expected,first_unit=positions[0],second_unit=positions[1])


def match_dates(result,document,book):
    """Record one-based Collection group numbers privately, never in a model packet."""
    if (result["classification"]!="verified" or result["date_gate_passed"] is not True
            or not book["can_extract"] or book.get("discrepancy")):
        return dict(status="source_or_reading_withheld")
    groups=result.get("information_dates")
    if not groups:
        return dict(status="no_date_groups")
    index=result.get("catalogue_review") or {}
    if index.get("investigation")!=evidence.investigation.VERSION:
        return dict(status="incompatible_version",groups=len(groups))
    if index.get("source_index")!=document.binding():
        return dict(status="source_index_mismatch",groups=len(groups))
    skipped={}
    attached=[]
    for n,group in enumerate(groups,1):
        reason=review.attach_dates(book,document,group)
        if reason:
            skipped.setdefault(reason,[]).append(n)
        else:
            attached.append(n)
    return dict(status="matched" if not skipped else "partial" if attached else "withheld",
                attached=attached,skipped=skipped)


class Desk:
    """Both modes use these dispatch, reconstruction and independent review paths.

    A persisted intent without a complete response is terminal. Resumption can read a
    completed turn and dispatch an unstarted role. It never sends an old request again.
    """
    def make_request(self, stage, payload, schema, pages):
        packet = request(stage,payload,schema,pages)
        if self.grant["plan"].get("mode")=="private_sol_medium":
            packet["profile"] = SOL_MEDIUM
        elif self.grant["plan"].get("base")==ASTRA_HIGH:
            packet["profile"] = ASTRA_HIGH
        return packet

    def __init__(self, work, doc, source, grant, guard, simulate=None, replay=False, *, paths=None):
        self.work, self.doc, self.source = work,doc,source
        self.paths=paths
        self.folder = work/"research"
        self.grant, self.guard, self.simulate, self.replay = grant,guard,simulate,replay
        self.jobs = {}
        self.receipts = set()
        self.tokens = 0
        self.info = render.manifest(doc,work,True)
        require(len(self.info["pages"])==source["pages"] and source["sha256"]==doc["sha"]
                and self.info["method"]=="original", "Original pages differ from selection")
        self.chain = fingerprint([grant,self.info])

    def dispatch(self, stage, payload, schema, validate):
        require(stage not in self.jobs and len(self.jobs)<LIMITS["turns"], "Repeated role or turn limit")
        self.guard()
        start = time.monotonic()
        def check():
            require(time.monotonic()-start<=LIMITS["seconds_per_turn"], "Investigation deadline")
        def check_view():
            check()
            self.guard()
        plan=self.grant["plan"]
        cap=plan.get("limits",LIMITS)["pages"]
        if cap>LIMITS["pages"]:
            require(plan.get("task") in ("private_hebrew_review","assess_recorded_actions")
                    and cap==self.source["pages"] and self.doc["text_pages"]==cap
                    and plan.get("website") is False, "Expected searchable private proceedings")
        views = evidence.Views(self.work,self.doc,self.info,check_view,page_limit=cap)
        def validate_draft(raw):
            try:
                return validate(review.submission(raw,schema),views.located())[:24]
            except (ValueError, KeyError, TypeError, IndexError, ArithmeticError) as exc:
                return [str(exc)[:240]]
        views.validate_draft=validate_draft if validate is not None else None
        if validate is None:
            views.images_only()
        elif stage in ("read","check_read") and hasattr(self,"document"):
            views.enable_navigation(self.document)
        elif stage=="resolve_read" and payload.get("reader_regions"):
            regions=payload["reader_regions"]
            def detail_feedback(detail):
                matches=[(v["reader"],v["unit"]) for v in regions if review.alternative_view(detail,[v])]
                return dict(geometric_matches=matches,
                            guidance="Confirm the disputed detail is visible." if matches else
                            "No distinct overlapping recheck crop. Reframe if this is for recheck.")
            views.inspect_detail=detail_feedback
        req = self.make_request(stage,payload,schema,views.full)
        require(len(dump(req).encode())<=LIMITS["input_bytes"], "Complete input exceeds packet limit")
        turn = self.folder/stage
        require(not turn.is_symlink(), "Invalid role directory")
        if not turn.exists():
            require(not self.replay, "Missing role")
            turn.mkdir(mode=0o700)
        token = fingerprint([self.chain,req])[:32]
        freeze(turn/"request.json",dict(token=token,previous=self.chain,request=req),self.replay)
        intent = turn/"intent.json"
        reply = turn/"response.json"
        if intent.exists():
            require(reply.exists(), "Ambiguous or interrupted provider completion. No redispatch")
            record = read(reply)
            draft=record["draft"]
            for i,v in enumerate(record["views"]):
                if draft and draft["after_views"]==i:
                    views.read(dict(draft=draft["raw"]))
                views.read(v["request"])
            if draft and draft["after_views"]==len(record["views"]):
                views.read(dict(draft=draft["raw"]))
        else:
            require(not self.replay and {p.name for p in turn.iterdir()}=={"request.json"}, "Missing intent")
            require(self.tokens+plan.get("prior_tokens",0)<LIMITS["stop_after_tokens"], "Usage ceiling reached")
            self.guard()
            save(intent,dict(token=token,at=time.time()))
            def register(key,value):
                require(key in ("turn","thread") and isinstance(value,str) and value, "Missing provider identity")
                if key=="thread":
                    self.guard()
                save(turn/(key+".json"),value)
            try:
                send = self.simulate if self.simulate is not None else evidence.invoke
                raw,receipt = send(req,views,check,register)
                record = dict(token=token,raw=raw,receipt=receipt,views=views.history,draft=views.draft,
                              started=read(intent)["at"],ended=time.time())
                save(reply,record)
            except BaseException as exc:
                save(turn/"interrupted.json",dict(at=time.time(),error=type(exc).__name__,draft=views.draft,
                     submitted=getattr(views,"submitted",None),
                     views=views.history,usage_events=getattr(views,"usage_events",[])))
                raise
        self.guard()
        identity = read(turn/"thread.json")
        receipt = record["receipt"]
        require(read(intent)==dict(token=token,at=record["started"]) and token==record["token"]
                and 0<=record["ended"]-record["started"]<=LIMITS["seconds_per_turn"]
                and record["views"]==views.history and record["draft"]==views.draft
                and not (turn/"interrupted.json").exists(),
                "Changed request, receipt, timing or inspected region")
        require(receipt["id"]==read(turn/"turn.json") and receipt["model"]==req["profile"]["model"]
                and identity and receipt["id"] and identity!=receipt["id"]
                and self.receipts.isdisjoint([identity,receipt["id"]]), "Repeated or mismatched worker identity")
        self.receipts.update([identity,receipt["id"]])
        usage = receipt["usage"]
        require(all(type(usage[k]) is int and usage[k]>0 for k in ("inputTokens","outputTokens","totalTokens"))
                and usage["totalTokens"]>=usage["inputTokens"]+usage["outputTokens"], "Incomplete token accounting")
        self.tokens += usage["totalTokens"]
        self.chain = fingerprint([self.chain,req,identity,record])
        require(len(record["raw"].encode())<=LIMITS["answer_bytes"], "Oversized answer")
        if receipt.get("submission")=="confirmed_draft":
            require(views.draft and views.draft["raw"]==record["raw"],"Unbound confirmed draft")
        if receipt.get("submission")=="edited_draft":
            require(evidence.apply_submission(views.draft,receipt["edits"],schema)==record["raw"],"Unbound draft edits")
        if not self.grant["synthetic"]:
            if receipt.get("submission") in ("confirmed_draft","edited_draft"):
                confirmation = {"edits":receipt["edits"]} if receipt["submission"]=="edited_draft" else None
                require(review.unique_json(receipt["confirmation"])==dict(submission=confirmation),
                        "Changed draft confirmation")
            require(receipt["provider"]=="openai" and all(receipt[k]==value for k,value in
                    evidence.steps(receipt["usage_events"],usage).items()) and all(
                    e["turn"] in (None, receipt["id"]) for e in receipt["usage_events"]),
                    "Changed model-step accounting")
        answer = review.submission(record["raw"],schema)
        self.jobs[stage] = dict(token=token,actor=identity,record=record,chain=self.chain,answer=answer)
        freeze(turn/"seal.json",self.chain,self.replay)
        return answer, views.located()

    def checked_english(self):
        """The only path to semantic input. Replay can stop here without consulting any decisions."""
        freeze(self.folder/"binding.json",self.grant,self.replay)
        self.document = navigation_document(self.doc,self.info)
        result = None
        if self.paths and self.grant["plan"].get("collection_date_evidence"):
            self.guard()
            result = collection_result(self.paths,self.source,self.document)
        preview = (review_evidence.discovery(self.document,result,chars=5000)
                   if result is not None else self.document.navigation(chars=5000))
        data = dict(municipality=self.source["municipality"]["name"],native_discovery=preview)
        accounts, locations = [], []
        def reading_issues(answer,located):
            return review.reading_issues(answer,located,len(self.info["pages"]))
        for stage in ("read","check_read"):
            answer,located = self.dispatch(stage,data,review.READING,reading_issues)
            review.inspect_reading(answer,located,len(self.info["pages"]))
            accounts.append(answer)
            locations.append(located)
        delta = review.read_differences(*accounts)
        meeting=self.source["review"]["dates"].get("meeting")
        corroboration=None
        if result is not None and meeting:
            inventory=review_evidence.project(result,self.document)
            corroboration=corroborated_meeting(inventory,meeting,accounts,locations)
        picks = {}
        def translation(rulings,adjudicator):
            return review.translated(*accounts,review.restore_agreements(delta,rulings),
                                     locations,meeting,
                                     adjudicator=adjudicator)
        adjudicator=None
        if delta:
            def alignment_issues(answer,located):
                return review.alignment_issues(translation(answer,located))
            packet=dict(municipality=data["municipality"],disputes=delta)
            regions=review.recheck_regions(delta,locations)
            if regions:
                packet["reader_regions"]=regions
            if corroboration and any(pg["page"]==corroboration["page"] for pg in delta.get("pages",[])):
                packet["corroborated_meeting"]=corroboration
            picks,adjudicator = self.dispatch("resolve_read",packet,
                                               review.ruling_schema(delta),alignment_issues)
        book = translation(picks,adjudicator)
        if not book["can_extract"]:
            book["collection_dates"]=dict(status="source_or_reading_withheld")
        elif result is not None:
            book["collection_dates"]=match_dates(result,self.document,book)
            if corroboration and book["meeting"]==meeting and not book["discrepancy"]:
                book["collection_dates"]["meeting"]=dict(corroboration,
                    review_sha256=self.grant["plan"]["collection_date_evidence"])
        else:
            book["collection_dates"]=dict(status="outside_grant")
        freeze(self.folder/"checked.json",book,self.replay)
        seal = dict(source=fingerprint(self.source),manifest=fingerprint(self.info),
                    chain=self.chain,checked=fingerprint(book),source_index=self.document.binding(),
                    semantic_input=fingerprint(review.neutral(book)) if book["can_extract"] else None)
        freeze(self.folder/"checked.seal.json",seal,self.replay)
        return book

    def investigate(self):
        book = self.checked_english()
        if book["can_extract"]:
            payload = review.neutral(book)
            raw, cases = [], []
            def finding_issues(answer,located):
                return review.finding_issues(answer,book)
            for stage in ("extract","check_extract"):
                answer,_ = self.dispatch(stage,payload,review.FINDINGS,finding_issues)
                raw.append(answer)
                cases.append(review.assemble(answer,book))
            delta,_ = review.differences(*cases,raw,book)
            picks = {}
            if delta:
                def match_issues(answer,located):
                    result=review.reconcile(*cases,raw,book,answer)
                    return review.decision_issues(*cases,answer,list(book["passages"]),result)
                picks,_ = self.dispatch("resolve_extract",review.decision_disputes(payload,delta,raw),
                                        review.ruling_schema(delta),
                                        match_issues)
            result = review.reconcile(*cases,raw,book,picks)
            result["accounts"] = cases
            for row in (*result["verified"].values(),*result["private"].values()):
                row["regions"] = {pid:book["evidence"][pid]["evidence"] for pid in row["evidence_ids"]}
        else:
            result = dict(complete=False,verified={},private={},failures={},meeting=None,
                          concerns=["Source eligibility or independently checked meeting date unresolved"])
        result.update(book=book,tokens=self.tokens,turns=len(self.jobs),chain=self.chain,
                      mode=self.grant["plan"]["mode"],human_review="not_documented",
                      method="synthetic" if self.grant["synthetic"] else "independent AI")
        require({f.name for f in self.folder.iterdir() if f.is_dir()}==self.jobs.keys(), "Extra investigation roles")
        freeze(self.folder/"findings.json",result,self.replay)
        return result



@contextmanager
def _replay_source(work):
    """One source of truth for local and separately authorized downstream use."""
    require(work.resolve(strict=True)==work, "Use the canonical workspace")
    with transfer.workspace(work) as db:
        version = db.execute("pragma data_version").fetchone()[0]
        record,doc = scope.selected(db)
        require(record["paths"].get("research") and not record["previous"],"Unknown translation workflow")
        def guard():
            pipeline.current(db,doc)
            require(scope.selected(db)==(record,doc), "Changed translation authorization")
        guard()
        source = record["selected"]["source"]
        grant = read(work/"research"/"binding.json")
        mode = "private_sol_medium" if grant["plan"]["mode"]=="private_sol_medium" else "register"
        require(grant["plan"]==plan(source,work,mode,astra_high=grant["plan"]["base"]==ASTRA_HIGH) and
                grant["selection"]==fingerprint(record["grant"]) and grant["synthetic"]==record["synthetic"],
                "Different processing grant")
        reader = Desk(work,doc,source,grant,guard,replay=True,paths=record["paths"])
        book = reader.checked_english()
        yield reader,book
        guard()
        db.rollback()
        require(db.execute("pragma data_version").fetchone()[0]==version,"Changed translation authorization")


@contextmanager
def replay_reading(work):
    with _replay_source(work) as (reader,book):
        require(book["can_extract"], "Independent English and meeting checks required")
        yield reader,book


def reading_gaps(work):
    """Original-only diagnostics for the authorized owner, even if no meeting passed."""
    with _replay_source(work) as (reader,book):
        reported = []
        for stage in ("read","check_read"):
            for page in reader.jobs[stage]["answer"]["pages"]:
                n = page["page"]
                for i,u in enumerate(page["units"],1):
                    if u["date_role"]!="none" and (not u["iso"] or not review.date_supported(u)):
                        reported.append(dict(reader=stage,page=n,unit=i,view=u["view"],
                                             render=reader.info["pages"][n-1]["image_sha"],
                                             original=u["original"],role=u["date_role"],
                                             state=u["state"],status="provisional"))
        return dict(original=reader.doc["sha"],binding=digest(work/"research"/"checked.seal.json"),
                    synthetic=reader.grant["synthetic"],scope="same_private_selection",
                    semantic_input=False,publication=False,observations=reported,
                    unresolved=book["missing"],limited=list(book["limited"]),
                    discrepancy=bool(book["discrepancy"]),meeting_verified=bool(book["meeting"]))


def checked_input(work):
    """Private reuse for the same authorized selection. Never accept a detached checked.json."""
    with replay_reading(work) as (reader,book):
        # Keep the short handles in the model packet. The caller can resolve each one to
        # the exact original, physical render, checked passage and immutable review.
        handles = [dict(at=n,passage=pid,render=reader.info["pages"][p["page"]-1]["image_sha"])
                   for n,(pid,p) in enumerate(book["passages"].items(),1)]
        return dict(binding=digest(work/"research"/"checked.seal.json"), synthetic=reader.grant["synthetic"],
                    original=reader.doc["sha"],handles=handles,scope="same_private_selection",
                    collection_dates=book["collection_dates"],
                    input=review.neutral(book))


def sharing_consent(work,spec):
    """An independent, revocable release of checked readings to one private research case."""
    require(spec["purpose"]=="private municipal source review" and spec["desk"]==str(work)
            and spec.get("locator_version")==evidence.investigation.VERSION
            and spec["city"]==4100 and spec["seal"]==digest(work/"research"/"checked.seal.json"),
            "Different source reading")
    path=work/("share-"+fingerprint(spec)+".json")
    require(path.resolve(strict=True)==path and path.is_file() and path.stat().st_uid==os.getuid()
            and not path.stat().st_mode & 0o077, "Private sharing consent required")
    grant=review.unique_json(path.read_text())
    require(set(grant)=={"request","owner_reference","issued","expires","allow_reading"}
            and fingerprint(grant["request"])==fingerprint(spec) and grant["allow_reading"] is True
            and all(type(grant[k]) in (float,int) and math.isfinite(grant[k]) for k in ("issued","expires"))
            and grant["issued"]<=time.time()<grant["expires"]
            and isinstance(grant["owner_reference"],str) and grant["owner_reference"].strip(),
            "Missing, expired or different sharing consent")
    case=Path(spec["case"])
    db=case/"research.sqlite3"
    require(case.resolve(strict=True)==case and case.stat().st_uid==os.getuid() and not case.stat().st_mode & 0o077
            and db.resolve(strict=True)==db and [db.stat().st_dev,db.stat().st_ino]==spec["ledger"],
            "Changed receiving case")
    permission=read(case/"permissions.json").get(spec["original"])
    require(permission and fingerprint(permission)==spec["grant"] and permission["city"]==spec["city"]
            and all(permission["uses"].get(r) is True for r in ("inspect","research","model","checked_reading")),
            "Changed receiving permission")
    return fingerprint(grant)


def shared_reading(work,spec):
    """Replay only source work and its full-document locator. No decisions or reviewer notes."""
    import pymupdf
    consent=sharing_consent(work,spec)
    with replay_reading(work) as (reader,book):
        sha256=reader.doc["sha"]
        require(spec["original"]==sha256 and spec["synthetic"] is reader.grant["synthetic"]
                and not book["discrepancy"] and reader.info["renderer"]==pymupdf.VersionBind,
                "Incompatible checked source, date or renderer")
        pages=[]
        with pymupdf.open(reader.doc["path"]) as pdf:
            require(len(pdf)==len(reader.info["pages"]),"Changed page count")
            for p,meta in zip(pdf,reader.info["pages"]):
                z=min(2.25,(render.MAX_PIXELS/p.rect.get_area())**.5)
                image=p.get_pixmap(matrix=pymupdf.Matrix(z,z),alpha=False,annots=True)
                require(sha(image.tobytes("png"))==meta["image_sha"],"Changed physical page")
                pages.append(dict(physical=meta["page"],image=meta["image_sha"]))
        rows=[]
        occurrences={}
        regions={pid:r for page in book["pages"] for r in page["regions"] for pid in r.get("passages",[])}
        for pid,passage in book["passages"].items():
            u=book["evidence"][pid]
            n=passage["page"]
            original=u["original"]
            # The occurrence ID survives a change to the English wording. The
            # checked seal and content revision must still be verified separately.
            ordinal=occurrences[n,original]=occurrences.get((n,original),0)+1
            locations=[]
            for side in u["evidence"]:
                direct=[{k:v[k] for k in ("box","region","unit")} for v in side
                        if v["role"]=="direct" and v["page"]==n and v["pdf"]==sha256
                        and v["render"]==pages[n-1]["image"]]
                require(direct,"Unbound source inspection")
                locations.append(direct)
            require(len(locations)==2,"Missing independent source inspection")
            deps=set(u.get("requires",[]))
            deps.update(x for x in (passage.get("header"),u.get("annotation_of")) if x and x!=pid)
            joins=u.get("word_joins",[])
            rows.append(dict(locator=fingerprint([sha256,n,original,ordinal]),passage=pid,physical=n,
                original=original,english=passage["quote"],cells=passage.get("cells",[]),
                form=passage.get("kind","text"),requires=sorted(deps),views=locations,
                header=passage.get("header"),choice=u.get("choice"),finance=u["finance"],
                state=u["state"],date_role=u["date_role"],iso=u["iso"],word_joins=joins,
                numbers=review.reading_numbers.profile(original,joins),result=regions[pid]["result"],
                limited=bool(u.get("observation_only") or u.get("limitations")),
                source_dates=u.get("source_dates",[])))
        result=dict(sha=sha256,selection=reader.grant["selection"],seal=spec["seal"],consent=consent,
                    synthetic=reader.grant["synthetic"],renderer=reader.info["renderer"],
                    locator_text=list(reader.document.text.values()),source_index=reader.document.binding(),
                    pages=pages,passages=rows,uncertainty=book["risks"])
    require(consent==sharing_consent(work,spec),"Changed sharing consent")
    return result


def adjudications(desk,result):
    """Explain how each accepted row maps to both raw accounts and any relevant ruling."""
    by_phase = {"read":{},"extract":{}}
    for phase in by_phase:
        raw = desk.jobs.get("resolve_"+phase,{}).get("answer",{})
        for k in ("source","meeting"):
            if k in raw:
                by_phase[phase][k] = raw[k]
        groups = raw.get("groups",[])
        for n in {g["page"] for g in groups}:
            page = [g for g in groups if g["page"]==n]
            by_phase[phase][str(n)] = dict(choose="corrected",reason=" ".join(g["reason"] for g in page),
                                           uncertainty=" ".join(g["uncertainty"] for g in page).strip())
        for g in raw.get("pairs",[]):
            for n in (g["first"],g["second"]):
                if n:
                    by_phase[phase][str(n)] = g
    return by_phase


def records(desk, result):
    """No model-generated tokens, internal proof indexes, actor IDs or database rows."""
    picks = adjudications(desk,result)
    doc = desk.doc
    jobs, verdicts, readings = [], [], []
    for stage,v in desk.jobs.items():
        packet = dict(task=stage,token=v["token"],sha256=doc["sha"],contract=doc["rules"],
                      evidence_review=4,pages=list(range(1,doc["physical"]+1)),
                      chain=v["chain"],authorization=fingerprint(desk.grant))
        data = dict(raw=v["answer"])
        if stage.startswith("resolve"):
            data["resolutions"] = picks[stage.split("_")[-1]]
        reply = dict(token=v["token"],inspected=True,data=data)
        jobs.append(dict(token=v["token"],key=doc["key"],stage=stage,first=1,actor=v["actor"],
                         started=int(v["record"]["started"]),expires=int(v["record"]["ended"]),
                         packet=dump(packet),state="accepted",response=dump(reply)))

    def link(phase, unit, data):
        task = "read" if phase in ("source","page") else "extract"
        choice = picks[task].get(str(unit) if unit else phase)
        stage = ("resolve_" if choice else "check_")+task
        job = dict(key=doc["key"],token=desk.jobs[stage]["token"])
        verdicts.append((job,phase,unit,data,choice))
        return job["token"]
    book = result["book"]
    link("source",0,None if book["kind"]=="uncertain" else book["kind"])
    for page in book["pages"]:
        token = link("page",page["page"],page)
        text = page["english"]
        readings.append((doc["key"],page["page"],text,sha(text.encode()),token))
    meeting = result["meeting"]
    if meeting:
        meeting = dict(meeting,date_context=review.contract.source_date(book["pages"]))
        link("meeting",0,meeting)
        for n,k in enumerate(book["passages"],1):
            item = result["verified"].get(k)
            if not item and k not in result["failures"]:
                item = dict(type="context",anchor=k,proof=[review.inv.plain(book["passages"][k])])
            link("item",n,item)
    summary = dump(dict(complete=result["complete"],unresolved_passages=book["missing"],
                        limited_passages=book["limited"],private_items=list(result["private"]),
                        unresolved_items=result["failures"],concerns=result["concerns"],
                        discrepancy=book["discrepancy"],assignments=1 if meeting else 0,chain=result["chain"]))
    return jobs, verdicts, readings, meeting, summary


def commit(db, desk, result):
    doc = desk.doc
    key = doc["key"]
    require(result["mode"]=="register" and scope.selected(db)[0]["paths"].get("research"),
            "Diagnostics cannot enter the register")
    jobs,verdicts,readings,meeting,summary = records(desk,result)
    with db:
        db.execute("begin immediate")
        desk.guard()
        require(store.get(db,key)==doc and doc["stage"]=="read" and not scope.busy(db)
                and not db.execute("select 1 from jobs").fetchone(), "Repeated or stale admission")
        for job in jobs:
            db.execute("""insert into jobs values(:token,:key,:stage,:first,:actor,:started,:expires,
                       :packet,:state,:response)""",job)
            record = desk.jobs[job["stage"]]["record"]
            db.execute("insert into attempts(token,at,raw) values(?,?,?)",
                       (job["token"],job["expires"],record["raw"]))
            store.event(db,key,"Research turn",dump(dict(stage=job["stage"],receipt=record["receipt"])))
        for args in verdicts:
            pipeline.verdict(db,*args)
        db.executemany("insert into readings values(?,?,?,?,?)",readings)
        kind = result["book"]["kind"]
        db.execute("update docs set kind=?,meeting=?,summary=? where key=?",
                   (kind,dump(meeting) if meeting else None,summary,key))
        if kind=="context":
            pipeline.move(db,doc,"context")
        elif result["complete"]:
            require(not list(pipeline.edition_candidates(db,doc,meeting)), "Competing edition")
            pipeline.admit(db,store.get(db,key))
            transfer.seal(db,key)
            verify(db,desk.work,store.get(db,key))
        else:
            store.hold(db,key,"Incomplete coverage","Unresolved evidence or date discrepancy. No admission.")
            db.execute("insert into meta values('partial_review_digest',?)",(transfer.admission(db,key),))
        desk.guard()


def verify(db,work,doc):
    """Rebuild from raw responses and source pixels offline. No model or permission renewal."""
    record,_ = scope.selected(db)
    pipeline.current(db,doc)
    grant = read(work/"research"/"binding.json")
    require(grant["plan"]==plan(record["selected"]["source"],work,"register",
                                astra_high=grant["plan"]["base"]==ASTRA_HIGH) and
            grant["selection"]==fingerprint(record["grant"]) and grant["synthetic"]==record["synthetic"],
            "Different processing grant")
    desk = Desk(work,doc,record["selected"]["source"],grant,lambda:None,replay=True,paths=record["paths"])
    result = desk.investigate()
    jobs,verdicts,readings,meeting,summary = records(desk,result)
    require(doc["summary"]==summary and (json.loads(doc["meeting"]) if doc["meeting"] else None)==meeting
            and doc["kind"]==result["book"]["kind"]=="original" and
            ((doc["stage"]=="done" and result["complete"]) or
             (doc["stage"]=="hold" and not result["complete"])), "Changed investigation outcome")
    require(jobs==[dict(r) for r in db.execute("select * from jobs order by rowid")]
            and readings==[tuple(r) for r in db.execute("select * from readings order by page")],
            "Changed investigation records")
    expected = [(j["token"],j["expires"],desk.jobs[j["stage"]]["record"]["raw"],None) for j in jobs]
    require(expected==[tuple(r) for r in db.execute("select token,at,raw,error from attempts order by seq")],
            "Changed provider history")
    actual = [(r["phase"],r["unit"],r["token"],r["final"]) for r in db.execute("select * from verdicts order by rowid")]
    require([(phase,n,j["token"],dump(value) if value is not None else None)
             for j,phase,n,value,_ in verdicts]==actual,"Changed decision verification")
    return {j["token"]:fingerprint([j["packet"],j["response"]]) for j in jobs},result


def run(work, permit=None, *, simulate=None, reading_only=False, astra_high=False, private_sol_medium=False):
    """Requires a fresh research-bound selection, ordinary grant and separate processing consent."""
    require(work.resolve(strict=True)==work, "Use the canonical workspace")
    with transfer.workspace(work,write=True) as db:
        record,doc = scope.selected(db)
        require(not (record["grant"] or {}).get("private_actions")
                and record["paths"].get("research") is True and not record["previous"]
                and record["synthetic"]==(simulate is not None) and doc["stage"] in ("inbox","read")
                and not scope.busy(db) and not db.execute("select 1 from jobs").fetchone(),
                "Fresh isolated research selection required")
        source = record["selected"]["source"]
        mode = "private_sol_medium" if private_sol_medium else "register"
        expected = plan(source,work,mode,astra_high=astra_high)
        def current_grant():
            pipeline.current(db,store.get(db,doc["key"]))
            require(expected==plan(source,work,mode,astra_high=astra_high), "Changed research plan")
            current = scope.selected(db)[0]
            require(current==record, "Selection changed during research")
            return dict(plan=expected,selection=fingerprint(current["grant"]),synthetic=record["synthetic"],
                        consent="synthetic" if simulate is not None else approval(permit,expected))
        grant = current_grant()
        def guard():
            require(grant==current_grant(),"Processing grant changed")
        with (work/"research.lock").open("a") as lock:
            fcntl.flock(lock,fcntl.LOCK_EX|fcntl.LOCK_NB)
            if doc["stage"]=="inbox":
                pipeline.prepare(db,doc["key"],work)
            doc = store.get(db,doc["key"])
            require(doc["stage"]=="read" and doc["rules"]==store.RULES, "Source not prepared")
            (work/"research").mkdir(mode=0o700,exist_ok=True)
            desk = Desk(work,doc,source,grant,guard,simulate,paths=record["paths"])
            if reading_only:
                book=desk.checked_english()
                guard()
                return dict(original=doc["sha"],seal=digest(desk.folder/"checked.seal.json"),
                            can_extract=book["can_extract"],collection_dates=book["collection_dates"],
                            registered=False,turns=len(desk.jobs))
            result = desk.investigate()
            guard()
            if expected["register"]:
                commit(db,desk,result)
            return result


if __name__=="__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--work",type=Path,required=True)
    parser.add_argument("--permit",type=Path)
    parser.add_argument("--astra-high",action="store_true",help="Request signed-in Astra High for every supervised role. Use for preview and execution.")
    parser.add_argument("--reading-only",action="store_true",help="Stop after the checked reading, using the same register grant.")
    parser.add_argument("--consume-checked",action="store_true",help="Read-only private research adapter on stdin.")
    args = parser.parse_args()
    if args.consume_checked:
        require(not args.permit and not args.reading_only and not args.astra_high,"No execution during evidence verification")
        print(dump(shared_reading(args.work,review.unique_json(sys.stdin.read()))))
    elif args.permit and args.reading_only:
        print(dump(run(args.work,args.permit,reading_only=True,astra_high=args.astra_high)))
    elif args.permit:
        result=run(args.work,args.permit,astra_high=args.astra_high)
        print(dump(dict(transfer.status(args.work),collection_dates=result["book"]["collection_dates"])))
    else:
        with transfer.workspace(args.work) as db:
            rec,d = scope.selected(db)
            print(dump(plan(rec["selected"]["source"],args.work,"register",astra_high=args.astra_high)))

