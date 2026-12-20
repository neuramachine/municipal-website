"""Read sealed API results in their original form without rerunning a candidate."""
from contextlib import closing
import json
import sqlite3

from . import RUN, fingerprint, require


def load(path):
    return json.loads(path.read_bytes())


def saved_api(source, root=RUN, roles=("initial", "independent", "adjudication")):
    doc = source.info["document"]
    folder = root / "api" / doc
    final = load(folder / "result.json")
    require(final["source"] == source.info, "Changed source")
    stages = {}
    uri = (folder.parent / "ledger.sqlite3").as_uri() + "?mode=ro"
    with closing(sqlite3.connect(uri, uri=True)) as db:
        for role in roles:
            stage = stages[role] = load(folder / (role+".json"))
            replies = [json.loads(r[0]) for r in db.execute(
                """SELECT raw FROM requests JOIN events ON requests.accepted=events.seq
                   AND requests.rid=events.rid WHERE doc=? AND role=? ORDER BY turn""", (doc,role))]
            require([r["id"] for r in replies] == [t["response"] for t in stage["trace"]],
                    "Changed API trace")
            if "stages" in final:
                seals = list(db.execute("""SELECT r.sha,e.raw FROM requests r JOIN events e ON r.rid=e.rid
                                WHERE doc=? AND role=? AND e.kind='sealed' ORDER BY turn""", (doc,role)))
                require(len(seals) == len(replies), "Missing API source seal")
                for (request, seal), event, reply in zip(seals, stage["trace"], replies):
                    require(request == event["request"] and seal == fingerprint(event)
                            and reply.get("store") is not True and not reply.get("previous_response_id")
                            and reply["status"]=="completed", "Changed API reading")
                    texts = [c["text"] for o in reply["output"] if o["type"]=="message"
                             for c in o["content"] if c["type"]=="output_text"]
                    require(len(texts)==1 and json.loads(texts[0]) == event["answer"], "Changed API answer")
                continue
            texts = [c["text"] for o in replies[-1]["output"] if o["type"]=="message"
                     for c in o["content"] if c["type"]=="output_text"]
            if "seal" in stage:
                rid = replies[-1]["metadata"]["decision_request"]
                saved = db.execute("SELECT raw FROM events WHERE rid=? AND kind='sealed'",(rid,)).fetchone()
                require(saved and saved[0]==fingerprint(stage), "Changed draft or correction history")
            require(len(texts)==1 and json.loads(texts[0]) == stage.get("seal",stage["answer"]),
                    "Changed API answer")
    return final, stages
