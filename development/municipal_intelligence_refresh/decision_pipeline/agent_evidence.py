"""One selected PDF. Resource-limited, fresh signed-in turns through the Collection client."""
import base64
from contextlib import contextmanager
import json
import math
import os
from pathlib import Path
import shutil
import subprocess
from tempfile import TemporaryDirectory, TemporaryFile
import time

import pymupdf

from decision_models import array, codex_plan, obj
import document_investigation as investigation
from desk_scope import fingerprint
from store import ROOT, digest, dump, require, sha

# Usage events are telemetry. The stop is enforced between turns, never a mid-response cap.
LIMITS = dict(pages=6, turns=6, views_per_turn=8, pixels_per_view=12_000_000,
              view_bytes_per_turn=36_000_000, input_bytes=300_000, answer_bytes=300_000,
              seconds_per_turn=600, stop_after_tokens=600_000)
# Private, fully searchable proceedings only. Other desks retain the six-page limit.
NATIVE_PAGES = 16
BASE = dict(model="gpt-6.2-sol", effort="low", serviceTier="default")
HARD = dict(model="gpt-6.3-astra", effort="low", serviceTier="default")
INTEGER = {"type": "integer"}
SYSTEM_CA = Path("/private/etc/ssl/cert.pem")
COUNTERS = ("inputTokens", "cachedInputTokens", "outputTokens", "reasoningOutputTokens", "totalTokens")


def steps(events, usage):
    """Only count model steps when every reported last increment reconciles to the total."""
    previous = dict.fromkeys(COUNTERS, 0)
    complete = True
    increments = []
    for event in events:
        current, last = event["total"], event["last"]
        if current == previous:  # A repeated notification isn't another inference.
            continue
        if not all(type(x.get(k)) is int and x[k] >= 0 for x in (current,last) for k in COUNTERS):
            complete = False
            continue
        if (any(current[k]-previous[k] != last[k] for k in COUNTERS)
                or last["cachedInputTokens"] > last["inputTokens"]
                or last["reasoningOutputTokens"] > last["outputTokens"]
                or last["totalTokens"] != last["inputTokens"]+last["outputTokens"]):
            complete = False
        increments.append(dict(last, elapsed_ms=event["elapsed_ms"]))
        previous = current
    complete = bool(complete and increments and all(previous[k]==usage.get(k) for k in COUNTERS))
    return dict(model_steps=len(increments) if complete else None, steps=increments if complete else [],
                usage_events=events)


class MeteredClient(codex_plan.Client):
    """Observe this disposable client's stdio before Client.turn consumes the notifications."""
    def read(self):
        msg = super().read()
        if msg.get("method")=="thread/tokenUsage/updated" and getattr(self,"meter",None):
            p = msg["params"]
            event = {side:{k:values[k] for k in COUNTERS if k in values}
                     for side in ("last","total") for values in [p["tokenUsage"].get(side) or {}]}
            self.meter(p.get("threadId"),p.get("turnId"),event)
        return msg


EDIT = obj(path={"type":"string"}, json={"type":"string"})


def edited(draft, edits, schema):
    """Apply explicit, disjoint edits. The complete result must match a schema alternative."""
    from agent_review import parse, unique_json
    require(draft is not None and 0 < len(edits) <= 24, "Expected a draft and 1–24 corrections")
    value = unique_json(draft["raw"])
    changed = []
    for edit in edits:
        path = edit["path"].split("/")
        require(all(path) and len(path)<=16 and not any(
            x[:len(path)]==path or path[:len(x)]==x for x in changed), "Missing or overlapping edit path")
        changed.append(path)
        child = value
        for pos, name in enumerate(path):
            parent = child
            if isinstance(parent,list):
                require(name.isascii() and name.isdecimal() and not name.startswith("0")
                        and int(name)<=len(parent), "Use existing 1-based list positions")
                name = int(name)-1
            else:
                require(isinstance(parent,dict), "Unknown draft field")
                # A richer schema alternative may add an optional leaf. Do not
                # synthesize an intermediate object or grow a list.
                if pos == len(path)-1:
                    break
                require(name in parent, "Unknown draft field")
            child = parent[name]
        parent[name] = unique_json(edit["json"])
    raw = dump(value)
    require(len(raw.encode())<=LIMITS["answer_bytes"], "Oversized corrected draft")
    parse(raw,schema)
    return raw


def apply_submission(draft, edits, schema):
    """An explicitly submitted empty edit list is the identity on a complete typed draft."""
    if edits != []:
        return edited(draft,edits,schema)
    from agent_review import parse
    require(draft is not None, "No draft to confirm")
    parse(draft["raw"],schema)
    return draft["raw"]


class Views:
    """Tools use physical page numbers and normalized rectangles, never paths or PDF object IDs."""

    inspect_detail = None

    def allowance(self):
        return dict(views_left=LIMITS["views_per_turn"]-len(self.history),
                    image_bytes_left=LIMITS["view_bytes_per_turn"]-getattr(self,"used",0))

    tool = dict(type="function", name="inspect_original", description=(
        "Revisit the selected PDF. Give page, box [left,top,right,bottom] in 0..1000 measured "
        "from the top left of the displayed page, and zoom 1..6 (PDF points to pixels) or "
        "0 for embedded image sampling density. Full page is [0,0,1000,1000]. "
        "Use smaller boxes for fine details. Neighboring, overlapping and repeated views are allowed. "
        "In functions.exec the result is ONE string: JSON, newline, PNG data URL. Display both, e.g. "
        "const [info,png]=(await tools.inspect_original({page:1,box:[0,0,500,500],zoom:4})).split('\\n'); "
        "text(info); if(png) image(png); Never print the image URL. "
        "If the result is text only and says denied, no image or citation was issued. "
        "Use the feedback to correct your coordinates within your remaining allowance. "
        "For a mechanical check send only draft once. Example in functions.exec "
        "text(await tools.inspect_original({draft:JSON.stringify(answer)})). "
        "Use the inner submission object. A checked draft can be reused without retyping."),
        inputSchema=dict(obj(page=INTEGER, box=array(INTEGER), zoom=INTEGER, draft={"type":"string"}),required=[]))

    def __init__(self, work, document, manifest, check, *, page_limit=None):
        self.source = Path(document["path"])
        self.sha = document["sha"]
        self.pages = manifest["pages"]
        self.check = check
        self.used = 0
        self.history = []
        self.document = None
        self.draft = self.validate_draft = None
        self.full = {}
        self.files = []
        cap = LIMITS["pages"] if page_limit is None else page_limit
        require(manifest["sha"] == self.sha and 0 < len(self.pages) <= cap <= NATIVE_PAGES
                and manifest["method"] == "original", "Expected a bounded original PDF")
        for page in self.pages:
            n = page["page"]
            path = work / "pages" / self.sha / f"page-{n}.png"
            require(digest(path) == page["image_sha"], "Changed page image")
            self.files.append(path)
            self.full[f"P{n}"] = dict(pdf=self.sha, page=n, render=page["image_sha"],
                                     box=[0, 0, 1000, 1000], dpi=page["dpi"])

    def enable_navigation(self, document):
        """Source readers alone may search native text. A locator is never a visual handle."""
        require(document.original==self.sha and set(document.text)==set(range(1,len(self.pages)+1)),
                "Different navigation source")
        self.document = document
        schema = self.tool["inputSchema"]
        self.tool = dict(self.tool,description=self.tool["description"]+
            " For discovery only, use query alone for up to eight matching native passages "
            "or page, first, last for a native line range. These use the same view allowance. "
            "Cite the inspected original image, never a text result.",
            inputSchema=dict(schema,properties=dict(schema["properties"],
                query={"type":"string"},first=INTEGER,last=INTEGER)))

    def navigate(self, args):
        if set(args)=={"query"}:
            require(isinstance(args["query"],str),"Expected a literal search")
            hits = self.document.contexts(args["query"])
        else:
            require(set(args)=={"page","first","last"},"Invalid text range")
            hits = [(args["page"],args["first"],args["last"])]
        result = []
        for n,a,b in hits:
            text = self.document.locate(n,a,b)["text"]
            result.append(dict(page=n,first=a,last=b,text=text))
        remaining = self.allowance()
        remaining["views_left"] -= 1
        raw = dump(dict(navigation_only=result,**remaining))
        require(len(raw.encode())<=24000,"Narrow the native text lookup")
        self.history.append(dict(request=args,source=self.document.binding(),locator_sha=sha(raw.encode())))
        return [dict(type="inputText",text=raw)]

    def read(self, args):
        self.check()
        if isinstance(args,dict) and set(args)=={"draft"}:
            require(self.validate_draft and self.draft is None, "One draft check per role")
            raw=args["draft"]
            require(isinstance(raw,str) and len(raw.encode())<=LIMITS["answer_bytes"], "Invalid or oversized draft")
            issues=self.validate_draft(raw)
            self.draft=dict(after_views=len(self.history),raw=raw,issues=issues)
            return [dict(type="inputText",text=dump(dict(mechanical_issues=issues,**self.allowance())))]
        require(len(self.history) < LIMITS["views_per_turn"], "Evidence view limit")
        if self.document and isinstance(args,dict) and args.keys() & {"query","first","last"}:
            return self.navigate(args)
        require(isinstance(args, dict) and set(args) == {"page", "box", "zoom"}, "Invalid evidence request")
        n, box, z = args["page"], args["box"], args["zoom"]
        def deny(issue):
            # An unrenderable rectangle is a correctable tool request. It consumes
            # a slot, has no evidence handle and reproduces identically at replay.
            require(len(dump(args))<2048, "Oversized evidence request")
            self.history.append(dict(request=args,denied=issue))
            return [dict(type="inputText",text=dump(dict(denied=issue,**self.allowance())))]
        if not (type(n) is int and 1 <= n <= len(self.pages) and type(z) is int and 0 <= z <= 6
                and isinstance(box, list) and len(box) == 4 and all(type(x) is int for x in box)
                and 0 <= box[0] < box[2] <= 1000 and 0 <= box[1] < box[3] <= 1000):
            return deny(f"Use integer page 1..{len(self.pages)}, zoom 0..6, box in 0..1000 "
                        "with left < right and top < bottom. Full page is [0,0,1000,1000].")
        raw = self.source.read_bytes()
        require(sha(raw) == self.sha, "Changed original PDF")
        with pymupdf.open(stream=raw, filetype="pdf") as pdf:
            page = pdf[n-1]
            w, h = page.rect.width, page.rect.height
            rect = pymupdf.Rect(*(v * (w if i % 2 == 0 else h) / 1000 for i, v in enumerate(box)))
            if not z:
                # A vector PDF has no intrinsic pixel size. For scans use the actual placed raster.
                rates = []
                for image in page.get_image_info():
                    image_rect = pymupdf.Rect(image["bbox"])
                    if not image_rect.is_empty and rect.intersects(image_rect * page.rotation_matrix):
                        rates.append(max(image["width"]/image_rect.width, image["height"]/image_rect.height))
                z = max(rates,default=3.0)
            if not math.isfinite(z) or (math.ceil(rect.width*z)+2)*(math.ceil(rect.height*z)+2)>LIMITS["pixels_per_view"]:
                return deny("Oversized view. Use a smaller region or lower zoom.")
            pix = page.get_pixmap(clip=rect, matrix=pymupdf.Matrix(z, z), alpha=False, annots=True)
            content = pix.tobytes("png")
            detail = dict(pdf=self.sha, page=n, render=self.pages[n-1]["image_sha"], box=box,
                          pdf_points=list(rect), rotation=page.rotation, zoom=z,
                          pixels=[pix.width, pix.height], image=sha(content), bytes=len(content))
        self.used += len(content)
        require(self.used <= LIMITS["view_bytes_per_turn"], "Evidence byte limit")
        handle = "R" + fingerprint(detail)[:16]
        self.history.append(dict(view=handle, request=args, evidence=detail))
        info=dict(view=handle,page=n,box=box,zoom=z,**self.allowance())
        if self.inspect_detail:
            info.update(self.inspect_detail(detail))
        if info["views_left"]==1 and self.validate_draft and self.draft is None:
            info["reminder"]="One view left. Check the draft now if you may need another inspection."
        return [dict(type="inputText", text=dump(info)),
                dict(type="inputImage", imageUrl="data:image/png;base64," + base64.b64encode(content).decode())]

    def located(self):
        return {**self.full, **{v["view"]: v["evidence"] for v in self.history if "view" in v}}

    def images_only(self):
        """Independent reference and grading turns submit once, without a draft tool."""
        self.tool = dict(self.tool,description=self.tool["description"].split("For a mechanical check")[0],
                         inputSchema=obj(page=INTEGER,box=array(INTEGER),zoom=INTEGER))


def sandbox_policy(binary, base):
    # realpath(CODEX_HOME) must stat each ancestor. Never grant directory listings
    # or file contents outside the disposable tree through these path rules.
    ancestors = "".join(f"(literal {json.dumps(str(p))})" for p in base.parents)
    exe = json.dumps(str(binary))
    # The app bundle routes dynamic tools through a sibling code-mode host.
    # Permit only that helper and its package locator, never the CLI's bin directory.
    helper = ""
    path = Path(binary)
    if path.parts[-4:] == ("CodexCLI.app", "Contents", "MacOS", "codex"):
        package = path.parents[3]
        host = package / "bin/codex-code-mode-host"
        manifest = package / "codex-package.json"
        require(host.is_file() and host.resolve()==host and os.access(host,os.X_OK)
                and manifest.is_file() and manifest.resolve()==manifest, "Missing isolated Codex tool helper")
        metadata = "".join(f"(literal {json.dumps(str(p))})" for p in (host.parent,*path.parents))
        literal = f"(literal {json.dumps(str(host))})"
        helper = (f"(allow process-fork)(allow process-exec {literal})(allow file-read-metadata {metadata})"
                  f"(allow file-read* {literal} (literal {json.dumps(str(manifest))}))")
    return ('(version 1)(deny default)(import "system.sb")'
            f'{helper}'
            f'(allow process-exec (literal {exe}))(allow sysctl-read)'
            '(allow mach-lookup (global-name "com.apple.system.logger"))'
            f'(allow file-read-metadata {ancestors})'
            f'(allow file-read-data file-read-metadata (literal {json.dumps(str(SYSTEM_CA))}))'
            '(allow file-read* (subpath "/System") (subpath "/usr/lib") (subpath "/usr/share") '
            '(literal "/dev/null") (literal "/dev/urandom") (literal "/dev/random") '
            f'(literal {exe}))(allow file-read* file-write* (subpath {json.dumps(str(base))}))'
            '(allow network-outbound)')


def startup_error(proc, stderr):
    """Report recognized startup failures without copying private paths or provider output."""
    diagnostic = os.pread(stderr.fileno(), 16384, 0).lower()
    reason = "initialization did not complete"
    for marker, detail in (
        (b"failed to canonicalize codex_home", "cannot resolve the isolated CODEX_HOME path"),
        (b"sandbox-exec:", "sandbox launch failed"),
        (b"unexpected argument", "incompatible CLI option"),
        (b"operation not permitted", "macOS denied access"),
        (b"permission denied", "permission denied"),
    ):
        if marker in diagnostic:
            reason = detail
            break
    code = proc.poll()
    return "Isolated Codex startup failed: " + reason + (f" (exit {code})" if code is not None else "")


@contextmanager
def isolated(check):
    """Deny access to the project, existing sessions, evaluation files and executable tools.

    The stdio worker only needs a private login profile, system libraries and the OpenAI transport.
    Fail closed if the OS sandbox or a file-backed ChatGPT sign-in is unavailable.
    """
    client_root = ROOT / "municipal_data/collection"
    require(Path(codex_plan.__file__).resolve()==client_root/"codex_plan.py" and
            Path(codex_plan.L.__file__).resolve()==client_root/"ledger.py", "Unexpected client modules")
    binary = Path(shutil.which("codex") or codex_plan.BUNDLED).resolve(strict=True)
    auth = Path(os.environ.get("CODEX_HOME", Path.home()/".codex")) / "auth.json"
    require(Path("/usr/bin/sandbox-exec").is_file() and auth.is_file() and not auth.is_symlink(),
            "Mac sandbox and local signed-in profile required")
    # Use the public system CA file for HTTPS without opening up user keychains.
    ca = SYSTEM_CA
    require(ca.is_file() and ca.resolve()==ca and ca.stat().st_uid==0 and not ca.stat().st_mode & 0o022,
            "A protected macOS system CA bundle is required")
    with TemporaryDirectory() as tmp:
        base = Path(tmp).resolve()
        home, cwd = base/"profile", base/"packet"
        for folder in (home, cwd):
            folder.mkdir(mode=0o700)
        profile = auth.read_bytes()
        require(not json.loads(profile).get("OPENAI_API_KEY"), "Use signed-in Codex only")
        with (home/"auth.json").open("xb") as file:
            os.fchmod(file.fileno(), 0o600)
            file.write(profile)
        policy = sandbox_policy(binary,base)
        args = ["/usr/bin/sandbox-exec", "-p", policy, str(binary), "app-server", "--listen", "stdio://",
                "-c", 'web_search="disabled"', "-c", "mcp_servers={}", "-c", 'model_provider="openai"',
                "--forced-login-method", "chatgpt", "-c", "project_doc_max_bytes=0"]
        for flag in ("apps", "plugins", "multi_agent", "shell_tool", "unified_exec", "in_app_browser",
                     "memories", "hooks"):
            args += ["--disable", flag]
        env = dict(HOME=str(base), CODEX_HOME=str(home), TMPDIR=str(base), SSL_CERT_FILE=str(ca),
                   PATH="/usr/bin:/bin", LANG="en_US.UTF-8")
        with TemporaryFile(dir=base) as errors, subprocess.Popen(
                args, cwd=cwd, env=env, stdin=subprocess.PIPE, stdout=subprocess.PIPE,
                stderr=errors, bufsize=0, start_new_session=True) as proc:
            try:
                client = MeteredClient(proc, check)
                try:
                    client.call("initialize", dict(clientInfo=dict(name="decision_desk", title="Decision Desk",
                                                                   version="4.0"), capabilities=dict(experimentalApi=True)))
                    client.send("initialized", {}, False)
                except TimeoutError:
                    raise
                except (OSError, ValueError):
                    raise ValueError(startup_error(proc,errors)) from None
                yield client, str(cwd)
            finally:
                proc.stdin.close()
                try:
                    proc.wait(timeout=2)
                except subprocess.TimeoutExpired:
                    proc.kill()
                    proc.wait()


def require_profiles(client, profiles):
    codex_plan.signed_in(client)
    catalog = client.call("model/list", {"includeHidden": False})["data"]
    for profile in profiles:
        require(any(m["model"] == profile["model"] and not m.get("hidden")
                    and "image" in m.get("inputModalities", [])
                    and profile["effort"] in [x["reasoningEffort"] for x in m["supportedReasoningEfforts"]]
                    for m in catalog), "Required image model or effort unavailable: " + profile["model"])


def check_client():
    """Check both approved profiles through the worker transport without opening a thread."""
    with isolated(lambda: None) as (client, cwd):
        require_profiles(client, (BASE,HARD))
    require(not Path(cwd).parent.exists(), "Temporary Codex profile was not removed")
    return dict(account="chatgpt", profiles=[BASE,HARD], image=True, turns=0, profile_removed=True)


def invoke(request, views, check, record):
    """One turn with interactive evidence inside it. No second submission or model fallback."""
    with isolated(check) as (client, cwd):
        profile = request["profile"]
        require_profiles(client, (profile,))
        packet = [dict(type="text", text=dump(request["input"]))]
        for i, path in enumerate(views.files if views else [], 1):
            raw = path.read_bytes()
            require(sha(raw) == request["pages"][f"P{i}"]["render"], "Changed evidence")
            packet.extend([dict(type="text", text=f"Physical page P{i}"),
                           dict(type="image", url="data:image/png;base64," + base64.b64encode(raw).decode(),
                                detail="high")])
        events, identities = [], {}
        started = time.monotonic()
        def meter(thread, turn, event):
            if thread == identities.get("thread") and thread:
                events.append(dict(event, turn=turn, elapsed_ms=round((time.monotonic()-started)*1000)))
        client.meter = meter
        call = client.call
        def observed(method, params):
            answer = call(method, params)
            if method == "thread/start":
                identities["thread"] = answer["thread"]["id"]
            if method == "turn/start":
                record("turn", answer["turn"]["id"])
            return answer
        client.call = observed
        schema=request["schema"]
        if views.validate_draft:
            schema=obj(submission={"anyOf":[{"type":"null"},obj(edits=array(EDIT)),schema]})
        try:
            raw, usage = client.turn(cwd, profile, packet, rules=request["instructions"], schema=schema,
                                     source=views, before_turn=lambda id: record("thread", id), raw=True)
        finally:
            # Keep measurable use even on a timeout, transport error or invalid final submission.
            views.usage_events = events
        require(all(e["turn"] in (None,client.review_turn) for e in events), "Wrong usage identity")
        receipt=dict(id=client.review_turn, model=profile["model"], provider="openai",
                     usage=usage, **steps(events,usage or {}))
        if views.validate_draft:
            from agent_review import parse
            require(len(raw.encode())<=LIMITS["answer_bytes"], "Oversized answer")
            views.submitted=raw  # Retain rejected submissions in an interrupted role's journal.
            final=parse(raw,schema)["submission"]
            if final is None:
                require(views.draft is not None, "No draft to confirm")
                receipt["confirmation"]=raw
                raw=views.draft["raw"]
                receipt["submission"]="confirmed_draft"
            elif "edits" in final:
                receipt.update(submission="edited_draft",edits=final["edits"],confirmation=raw)
                raw=apply_submission(views.draft,final["edits"],request["schema"])
            else:
                raw=dump(final)
                receipt["submission"]="corrected" if views.draft else "direct"
        return raw, receipt


if __name__=="__main__":
    import argparse
    parser = argparse.ArgumentParser(description="Check isolated Codex access without sending a document.")
    parser.add_argument("--check-client", action="store_true", required=True)
    parser.parse_args()
    print(dump(check_client()))

