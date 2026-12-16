"""Independently render every warning page with Poppler; retain pairs for inspection."""
from hashlib import sha256
from pathlib import Path
import json
import subprocess
import sys
import zipfile
import pymupdf as pdf
import numpy as np


def run(root,results):
    pdf.TOOLS.mupdf_display_errors(False)
    pdf.TOOLS.mupdf_display_warnings(False)
    folder=results/'flagged'
    folder.mkdir()
    with zipfile.ZipFile(root/'official-sources.zip') as originals,(results/'pairs.jsonl').open('x') as out:
        for i,r in enumerate(map(json.loads,(results/'pages.jsonl').read_text().splitlines())):
            if r.get('page') is None or r['status']=='PASS':
                continue
            n=str(r['page'])
            data=originals.read(r['doc']+'.pdf')
            if sha256(data).hexdigest()!=r['sha']:
                raise ValueError('Source drift')
            pair=dict(index=i,doc=r['doc'],sha=r['sha'],page=r['page'],status='BLOCKED')
            try:
                other=subprocess.run(['pdftoppm','-singlefile','-gray','-scale-to','900','-f',n,'-l',n,'-'],
                                     input=data,capture_output=True,timeout=20,cwd=folder)
                if other.returncode or not other.stdout.startswith(b'P5'):
                    raise ValueError(other.stderr[:150].decode(errors='replace'))
                independent=pdf.Pixmap(other.stdout)
                with pdf.open(stream=data,filetype='pdf') as doc:
                    page=doc[r['page']-1]
                    scale=900/max(page.rect.width,page.rect.height)
                    first=page.get_pixmap(matrix=pdf.Matrix(scale,scale),colorspace=pdf.csGRAY)
                    if r.get('render')!=sha256(first.samples).hexdigest():
                        raise ValueError('First render did not reproduce')
                    def coverage(pix):
                        return round(float(np.mean(np.frombuffer(pix.samples,dtype=np.uint8)<220)),5)
                    pair['ink']=[coverage(v) for v in (first,independent)]
                    pair['warnings']=other.stderr.decode(errors='replace')[:250]
                    pair['pair']=str(i)+'.png'
                    merged=pdf.Pixmap(pdf.csGRAY,pdf.IRect(0,0,1808,900),False)
                    merged.clear_with(255)
                    for x,im in [(0,first),(908,independent)]:
                        im.set_origin(x,0)
                        merged.copy(im,im.irect)
                    merged.save(folder/pair['pair'])
            except Exception as e:
                pair['error']=str(e)[:200]
            print(json.dumps(pair),file=out,flush=True)


if __name__=='__main__':
    run(*map(Path,sys.argv[1:]))
