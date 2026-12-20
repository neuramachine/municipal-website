"""Offline-first, fixed municipal decision comparison."""
from development.municipal_intelligence_refresh.decision_hebrew import (
    contract, evidence, pipeline, responses, validation,
)
from development.municipal_intelligence_refresh.decision_hebrew.evidence import (
    digest, encode, require, Source, WORK,
)

MODEL = "gpt-6.2-sol"
EFFORT = "low"
PILOT = WORK / "pilot.json"
RUN = WORK / "comparison"
COLLECTION = evidence.ROOT / "municipal_data/collection"


def fingerprint(data):
    return digest(encode(data).encode())
