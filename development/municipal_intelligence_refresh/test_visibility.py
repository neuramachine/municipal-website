"""Privacy checks on temporary PDFs. No inference or real source text."""
from hashlib import sha256

import pymupdf as pdf
import pytest

from municipal_research.stories import visibility


def original(folder, layers, rotation=0):
    with pdf.open() as doc:
        for layer in layers:
            p=doc.new_page(width=270,height=120)
            r=pdf.Rect(10,12,220,52)
            if layer in ('background','reverse'):
                p.draw_rect(r,fill=(0,0,0))
            p.insert_text((20,36),'Synthetic record',color=(1,1,1) if layer=='reverse' else (0,0,0))
            if layer=='overlay':
                p.draw_rect(r,fill=(0,0,0))
            if layer=='white':
                p.draw_rect(r,fill=(1,1,1))
            if layer=='annotation':
                p.add_redact_annot(r)
            p.insert_text((20,102),'Public footer')
            p.set_rotation(rotation)
        b=doc.tobytes()
    key=sha256(b).hexdigest()
    path=folder/(key+'.pdf')
    path.write_bytes(b)
    return path.resolve(),key


@pytest.mark.parametrize('rotation',[0,90,180,270])
def test_same_color_and_later_masks_without_reading_hidden_content(tmp_path,rotation):
    path,key=original(tmp_path,['ok','overlay','white','reverse','background','annotation'],rotation)
    assert visibility.holds(path,key)==[2,3,5,6]
    with pytest.raises(ValueError,match='Possible masked text') as error:
        visibility.check_set(path.parent,[key])
    assert 'Synthetic record' not in str(error.value)


def test_check_is_bound_to_current_original(tmp_path):
    path,key=original(tmp_path,['ok','reverse'])
    visibility.check_set(path.parent,[key])
    path.write_bytes(path.read_bytes()+b' ')
    with pytest.raises(ValueError,match='Changed original'):
        visibility.check_set(path.parent,[key])
