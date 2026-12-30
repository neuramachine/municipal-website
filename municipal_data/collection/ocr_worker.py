"""Local line recognition in the OCR project's isolated Paddle environment."""
import hashlib
import json
import os
from pathlib import Path
import sys
import time

ROOT = Path(__file__).resolve().parents[2]
PROJECT = ROOT / 'experiments/hebrew_ocr/prototypes'
DETECTOR = ROOT / '.detector_models/PP-OCRv5_server_det-paddle3.0.0/PP-OCRv5_server_det_infer'
SV = PROJECT / 'ocr_svtrv2_hebrew_adaptation'
CHECKPOINT = SV / 'checkpoints/epoch_6.pdparams'
PYTHON = ROOT / '.detector_envs/paddleocr-3.0.3/bin/python'
MODELS = {
    CHECKPOINT: '16bad2f9e5d2bea00cbe720e9be845e2244f08bac5812de2e5741b70aead8899',
    DETECTOR / 'inference.json': 'af5876933d8806a1b50d895867e0781e135cd92ff37381992828fc8d1b842d28',
    DETECTOR / 'inference.pdiparams': '183146fe9d9910352f68482f623bcbbb9fa7b9e8fa1463b9ad288cef00524d2d',
    DETECTOR / 'inference.yml': '28fb721efc3634fc8aa677e474b9602cb815a91cf569ef357a7a553d7b3ce685',
}
VERSION = 'ppocr5-960-svtrv2-heb-e6-4'
USABLE = ('SHORT_LINE_NORMAL','WINDOW_STITCHED','PADDED_MATCH','MARGIN_MATCH')


def load():
    for path, expected in MODELS.items():
        if hashlib.sha256(path.read_bytes()).hexdigest() != expected:
            raise ValueError('Unexpected local OCR weights or configuration. Check ' + path.name)
    # Import the installed detector before the training helpers add upstream PaddleOCR.
    from paddleocr import TextDetection
    sys.path.append(str(PROJECT / 'hebrew_recognizer_model_benchmark/dependencies/venv/lib/python3.11/site-packages'))
    sys.path.insert(0, str(SV))
    import common as sv
    sv.admission(20)
    detector = TextDetection(model_dir=str(DETECTOR), device='cpu', limit_side_len=960, limit_type='max')
    model = sv.Recognizer()
    state = sv.paddle.load(str(CHECKPOINT))
    if len(state) != 317 or state.keys() != model.state_dict().keys():
        raise ValueError('Local OCR recognizer state mismatch')
    model.set_state_dict(state)
    if not all(sv.np.array_equal(value.numpy(), state[k].numpy()) for k, value in model.state_dict().items()):
        raise ValueError('Incomplete OCR checkpoint load')
    model.eval()
    return detector, model, sv


def isolate(sv, image, box):
    """Clip rules which continue outside the candidate, leaving the source intact."""
    x, y, r, b = box
    margin = max(2, (b-y)//2)
    rows = image[y:b,max(0,x-margin):r+margin]
    cols = image[max(0,y-margin):b+margin,x:r]
    # A stroke inside the candidate is never enough to remove a border.
    def edges(strip, axis):
        ink = sv.cv2.cvtColor(strip,sv.cv2.COLOR_BGR2GRAY) < 166
        strength = ink.mean(axis=axis)
        points = sv.np.flatnonzero(strength > .77)
        n = len(strength)
        edge = min(n//4,margin//2)
        start = max((int(i)+1 for i in points if i<edge),default=0)
        end = min((int(i) for i in points if i>=n-edge),default=n)
        return start,end
    t, u = edges(rows,1)
    l, v = edges(cols,0)
    crop = image[y+t:y+u,x+l:x+v].copy()
    if t or l or u!=b-y or v!=r-x:
        crop = sv.cv2.copyMakeBorder(crop, t, b-y-u, l, r-x-v, sv.cv2.BORDER_CONSTANT, value=(255,255,255))
    return crop, [x+l,y+t,x+v,y+u]


def crosses_text(sv, gray):
    """A full-height interior mark can cross letters or separate table cells."""
    height,width=gray.shape
    if not ((gray[0]<166).any() and (gray[-1]<166).any()):
        return False
    _,_,components,_=sv.cv2.connectedComponentsWithStats((gray<166).astype('uint8'))
    margin=max(1,height//6)
    return any(h==height and x>=margin and x+w<=width-margin
               for x,_,w,h,_ in components[1:])


def recognize(sv, model, crop, *, borderline=False):
    """Search hints only. A second margin is a consistency check, not a verification."""
    h,w=crop.shape[:2]
    pad=(h+5)//6
    # At height 48 a direct view must fit the decoder's 1280-pixel width.
    fits=48*w<=1280*(h+2*pad)
    if borderline and not fits:
        return 'unconfirmed_detection',''
    reading=model.windowed(crop)
    direct=reading['full_line']
    if direct['token_cap'] and not reading['windows']:
        return 'decoder_limit',''
    if borderline:
        # Do not stack a weak detection on top of an uncertain window join.
        text=reading['text']
        if (reading['status'] not in ('SHORT_LINE_NORMAL','WINDOW_STITCHED')
                or direct['token_cap'] or sum(c.isalnum() for c in text)<2):
            return 'unconfirmed_detection',''
    elif reading['status']=='WINDOW_STITCH_ABSTAIN' and fits and not direct['token_cap']:
        # The two full-line readings must agree. Never guess a join.
        text=direct['text']
    else:
        return reading['status'],reading['text']
    padded=sv.cv2.copyMakeBorder(crop,pad,pad,0,0,sv.cv2.BORDER_CONSTANT,value=(255,255,255))
    again=model.predict(padded)
    if not again['token_cap'] and text==again['text']:
        return ('MARGIN_MATCH' if borderline else 'PADDED_MATCH'),text
    return ('unconfirmed_detection' if borderline else 'WINDOW_STITCH_ABSTAIN'),''


def read_page(engine, path):
    detector, model, sv = engine
    start = time.monotonic()
    image = sv.cv2.imread(str(path))
    height, width = image.shape[:2]
    raw = detector.predict(input=image)[0]
    lines = []
    for polygon, score in zip(raw['dt_polys'], raw['dt_scores'], strict=True):
        sv.monitor()
        left, top = map(int, polygon.min(axis=0))
        right, bottom = map(int, polygon.max(axis=0))
        pad = round((bottom-top)*.12)
        box = [max(0, left-pad), max(0,top), min(width,right+pad+1), min(height,bottom+1)]
        x, y, r, b = box
        line = dict(box=box, detector_score=round(float(score),5))
        lines.append(line)
        dx,dy = map(int,polygon[1]-polygon[0])
        if score < .65 or r-x < 3 or b-y < 3 or (b-y) > (r-x)*2 or abs(dy) > .2*dx:
            line.update(status='unsupported_geometry', text='')
            continue
        borderline=score<.75
        if borderline:
            gray=sv.cv2.cvtColor(image[y:b,x:r],sv.cv2.COLOR_BGR2GRAY)
            if (gray<128).mean()>.60:
                # Invert only the recognition crop. Never alter the source or locator.
                line['inverted']=True
            elif crosses_text(sv,gray):
                line.update(status='crossed_detection',text='')
                continue
        if line.get('inverted'):
            crop=sv.cv2.bitwise_not(image[y:b,x:r])
        else:
            crop,inner=isolate(sv,image,box)
            if inner!=box:
                line['inner']=inner
        status,text=recognize(sv,model,crop,borderline=borderline)
        line.update(status=status,text=text)
    # Keep cells separate. Geometry is a locator, never a claim about table ownership.
    lines.sort(key=lambda line:(line['box'][1], -line['box'][2]))
    return dict(version=VERSION, width=width, height=height, lines=lines,
                seconds=round(time.monotonic()-start,3), memory=sv.monitor())


def main():
    # stdout is a completion signal only. A partial write or native crash cannot
    # make the caller accept an old page.
    signal = os.fdopen(os.dup(1), 'w')
    os.dup2(2, 1)
    engine = load()
    for name in sys.stdin:
        path = Path(name.rstrip())
        try:
            result = read_page(engine, path)
        except Exception as error:
            result = dict(error=str(error)[:240] or type(error).__name__)
        path.with_suffix('.json').write_text(json.dumps(result,ensure_ascii=False))
        print('done', file=signal, flush=True)


if __name__ == '__main__':
    main()
