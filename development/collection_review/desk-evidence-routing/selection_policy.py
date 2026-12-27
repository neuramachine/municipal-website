"""Private, unsigned experimental routing policy. Produces no semantic fields."""
import json,hashlib
from pathlib import Path
from geometry import locator
D=Path(__file__).resolve().parent
raw=(D/'geometry/model.json').read_bytes()
model=json.loads(raw)
digest=hashlib.sha256(raw).hexdigest()
assert digest==json.loads((D/'geometry/model-check.json').read_text())['model_sha']
def opening(p):
    if p['coverage']['ocr'] or p['format']!='.pdf' or p.get('scan') or p.get('compact_review')!=4:
        return
    pages=locator.select(p,model)
    if pages:return dict(version=1,model=digest,pages=pages)
