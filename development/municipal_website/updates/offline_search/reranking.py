"""Optional private MLX worker. Only query/passage pairs cross the local pipe."""
from contextlib import contextmanager
import hashlib
import json
import math
from pathlib import Path
import select
import subprocess
import sys


def serve(root):
    # Use the existing experiment's tokenizer and inference code, without
    # loading its questions, labels, training state or unqualified adapters.
    module = root/'experiments/municipal_abc'
    # Pin the inference implementation separately from the ongoing training run.
    code = {
        'rerank.py':'3a8bcd8c68cce641b5daf513c3ba59ca47bf1e84a242748c559b6e8977060004',
        'decoder.py':'29f2969ef3ce3cedc94391bffaf1ccb5a6a62c0502575ad771c276f5db016dab',
        'train_utils.py':'236462781acac45c679ff55fe8ac343f040e013fdcfd222ded6cb51492acbe97',
        'shared.py':'640f91bc7eb4a8754c104617e936195b9b300bd1edf86d5c0a73bbc4f95c95f3',
        'fetch.py':'8896bf4a2a0b220dd54963ef6848fe83b4146b2b3490819841aeca136d79b117',
    }
    def verify(path, expected):
        with path.open('rb') as f:
            if hashlib.file_digest(f,'sha256').hexdigest() != expected:
                raise ValueError('Different reranker input '+path.name)
    for name,sha in code.items():
        verify(module/name,sha)
    sys.path.insert(0,str(module))
    import rerank as model
    from fetch import valid
    weights = model.WEIGHTS/'C'
    verify(weights/'pin.json','1a39ef0dc913e38ff714d9391dcf119ebac4fbb1e351ab3661a45ee01f948071')
    pin = model.read(weights/'pin.json')
    for name in ('model.safetensors','tokenizer.json','config.json'):
        model.check(valid(weights/name,pin['files'][name]),'Changed local model file '+name)
    model.init()
    encode = model.token_fn()
    w = model.load('C',0,28)
    mx = model.mx
    print(json.dumps(dict(model=pin['repo'],revision=pin['revision'],
                          sha=pin['files']['model.safetensors']['lfs']['sha256'])),flush=True)
    for line in sys.stdin:
        query, items = json.loads(line)
        model.pressure()
        rows=[]
        for item in items:
            # Only the ranking preview is shortened. Selection always returns
            # the intact evidence, including qualifiers and related pages.
            try:
                tokens = encode(query,item)
            except ValueError:
                tokens = encode(query,model.window(item,550))
            rows.append(dict(tokens=tokens))
        scores=[None]*len(rows)
        order=sorted(range(len(rows)),key=lambda i:len(rows[i]['tokens']))
        for indices in model.split_batch(rows,order,3600):
            b=[rows[i] for i in indices]
            ids,n=model.text_view('C',b)
            x=model.blocks('C',w,w['model.embed_tokens.weight'][ids],0,20)
            logits=model.verdict({},b,w,(x,n)).tolist()
            for i,(no,yes) in zip(indices,logits,strict=True):
                scores[i]=yes-no
        print(json.dumps(scores,allow_nan=False),flush=True)


@contextmanager
def local(python, root):
    """This command owns exactly one reader process, never a shared server."""
    with subprocess.Popen([str(python),'-I','-B',__file__,str(root)],text=True,
                          stdin=subprocess.PIPE,stdout=subprocess.PIPE,encoding='utf8') as proc:
        def receive():
            if not select.select([proc.stdout],[],[],90)[0]:
                raise TimeoutError('Local reranker stopped responding')
            line=proc.stdout.readline()
            if not line:
                raise RuntimeError('Local reranker stopped')
            return json.loads(line)
        def score(query, passages):
            if not passages:
                return []
            print(json.dumps([query,passages],ensure_ascii=False),file=proc.stdin,flush=True)
            scores=receive()
            if (not isinstance(scores,list) or len(scores)!=len(passages) or
                    not all(type(x) in (float,int) and math.isfinite(x) for x in scores)):
                raise ValueError('Invalid reranker scores')
            return scores
        try:
            score.identity=receive()
            yield score
        finally:
            proc.stdin.close()
            try:
                proc.wait(timeout=8)
            except subprocess.TimeoutExpired:
                proc.kill()
                proc.wait()


if __name__=='__main__':
    serve(Path(sys.argv[1]))
