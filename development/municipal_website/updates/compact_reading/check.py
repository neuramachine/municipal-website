"""Run with the private processor on PYTHONPATH. Uses no model or website state."""
import sys
from hashlib import sha256
from pathlib import Path
from tempfile import TemporaryDirectory
from types import SimpleNamespace
from unittest.mock import patch

import numpy as np
import pymupdf

from prepare import prepare, atomic


def check(reading, compact):
    pixels = np.full((250, 190, 3), 255, dtype=np.uint8)
    pixels[34:115, 40:152] = 0
    pixels[215, 44] = 254  # A faint marginal mark must survive.
    raw = pymupdf.Pixmap(pymupdf.csRGB, 190, 250, pixels.tobytes(), False).tobytes('png')
    proof = dict(image=sha256(raw).hexdigest(), sha='source', physical=1)
    calls = []
    saved = {}

    def ask(role, rules, body, schema, images):
        calls.append(role)
        assert ('images' in body) == (not compact)
        page, = body['pages']
        assert ('locator' in page) == (role == 'original')
        if compact:
            assert page['frame'] == [190, 250, 32, 26]
            view = pymupdf.Pixmap(images['I1'])
            restored = np.full_like(pixels, 255)
            restored[26:26+view.height, 32:32+view.width] = np.frombuffer(
                view.samples, np.uint8).reshape(view.height, view.width, 3)
            np.testing.assert_array_equal(restored, pixels)
        else:
            assert images['I1'] == raw and body['images']['I1'] == proof['image']
        row = dict(english=f'reading {len(calls)}', original='מקור', pages=['I1'], limits='')
        if role == 'translation review':
            row.update(compared=['A1', 'B1'], basis='inspected')
        return dict(passages=[row], unresolved=[], reason='checked')

    case = SimpleNamespace(
        scope=dict(language='checked-English-to-Hebrew', evidence_view='lossless' if compact else 'full'),
        inv=SimpleNamespace(handles={'source': 'doc'}, docs={'doc': dict(grant='grant')},
                            text={'doc': {1: 'locator'}}, state={'doc': dict(total=1)}),
        limits=dict(images=2, characters=50000), root=None, active=set(), ask=ask, keep=saved.setdefault)
    with patch.object(reading.evidence, 'render', return_value=(raw, proof)):
        result, holds = reading.read(case, 'subject', [dict(proof, doc='doc')], 'test')
    assert calls == ['original', 'original', 'translation review']
    assert not holds and len(result) == 1
    assert saved['test.read.1.checked']['refs']['I1']['image'] == proof['image']


if __name__ == '__main__':
    with TemporaryDirectory() as tmp:
        tree = Path(tmp).resolve() / 'worker'
        prepare(tree)
        sys.path[:0] = [str(tree / atomic.PROGRAM), str(tree)]
        from municipal_research.stories import reading
        assert Path(reading.__file__).is_relative_to(tree)
        check(reading, True)
        check(reading, False)
        print('Verified original pixels, review, source bindings and fallback')
