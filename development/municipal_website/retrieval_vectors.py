"""Local multilingual retrieval vectors, separate from the fixed answer model."""
from hashlib import sha256
import json
import sqlite3
import threading
from urllib.request import Request, urlopen

import numpy as np

MODEL = 'bge-m3:latest'
API = 'http://127.0.0.1:11434/api/'


class Store:
    def __init__(self, path):
        self.db = sqlite3.connect(path, check_same_thread=False)
        self.db.execute('CREATE TABLE IF NOT EXISTS vectors (key TEXT PRIMARY KEY, vector BLOB NOT NULL)')
        self.lock = threading.Lock()
        self.digest = None

    def encode(self, texts, *, cache=True):
        with self.lock:
            if self.digest is None:
                with urlopen(API + 'tags', timeout=10) as response:
                    models = json.load(response)['models']
                self.digest = next((m['digest'] for m in models if m['name'] == MODEL), None)
                if self.digest is None:
                    raise ValueError('Local retrieval encoder is not installed: ' + MODEL)
            keys = [sha256((self.digest + '\0' + text).encode()).hexdigest() for text in texts]
            found = {key: self.db.execute('SELECT vector FROM vectors WHERE key=?', (key,)).fetchone() if cache else None
                     for key in keys}
            missing = list(dict.fromkeys(i for i, key in enumerate(keys) if found[key] is None))
            for start in range(0, len(missing), 16):
                batch = missing[start:start + 16]
                payload = dict(model=MODEL, input=[texts[i] for i in batch], truncate=False,
                               keep_alive='10m', options={'num_ctx':2048, 'num_thread':8})
                request = Request(API + 'embed', data=json.dumps(payload).encode(),
                                  headers={'Content-Type':'application/json'})
                with urlopen(request, timeout=120) as response:
                    result = json.load(response)['embeddings']
                if len(result) != len(batch):
                    raise ValueError('Incomplete embedding batch')
                for i, value in zip(batch, result):
                    vector = np.asarray(value, dtype=np.float32)
                    if vector.ndim != 1 or not np.isfinite(vector).all() or np.linalg.norm(vector) == 0:
                        raise ValueError('Invalid retrieval vector')
                    vector /= np.linalg.norm(vector)
                    blob = vector.tobytes()
                    if cache:
                        self.db.execute('INSERT OR REPLACE INTO vectors VALUES (?,?)', (keys[i], blob))
                    found[keys[i]] = (blob,)
                self.db.commit()
            return np.stack([np.frombuffer(found[key][0], dtype=np.float32) for key in keys])
