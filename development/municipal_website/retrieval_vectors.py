"""Local multilingual retrieval vectors, separate from the fixed answer model."""
from hashlib import sha256
import json
import os
import sqlite3
import threading
from urllib.request import Request, urlopen

import numpy as np
import answer_deadline
import answer_timing

MODEL = 'bge-m3:latest'
API = os.environ.get('MUNICIPAL_OLLAMA_API', 'http://127.0.0.1:11434/api/')
KEEP_ALIVE = -1 if os.getenv('MUNICIPAL_KEEP_ENCODER_LOADED') == '1' else '10m'


class Store:
    def __init__(self, path):
        self.db = sqlite3.connect(path, check_same_thread=False)
        self.db.execute('CREATE TABLE IF NOT EXISTS vectors (key TEXT PRIMARY KEY, vector BLOB NOT NULL)')
        self.lock = threading.Lock()
        self.digest = None

    @staticmethod
    def _embed(texts):
        payload = dict(model=MODEL, input=texts, truncate=False,
                       keep_alive=KEEP_ALIVE, options={'num_ctx':2048, 'num_thread':8})
        request = Request(API + 'embed', data=json.dumps(payload).encode(),
                          headers={'Content-Type':'application/json'})
        with answer_timing.span('ollama_embedding') as timing:
            with urlopen(request, timeout=answer_deadline.remaining(120)) as response:
                output = json.load(response)
            answer_timing.record_ollama(timing, output)
        result = output['embeddings']
        if len(result) != len(texts):
            raise ValueError('Incomplete embedding batch')
        vectors = []
        for value in result:
            vector = np.asarray(value, dtype=np.float32)
            if vector.ndim != 1 or not np.isfinite(vector).all() or np.linalg.norm(vector) == 0:
                raise ValueError('Invalid retrieval vector')
            vector /= np.linalg.norm(vector)
            vectors.append(vector)
        return vectors

    def encode(self, texts, *, cache=True):
        # A resident's query has no SQLite reads or writes. Other requests can
        # submit their embeddings while this one waits for the model server.
        if not cache:
            return np.stack([v for i in range(0, len(texts), 16)
                             for v in self._embed(texts[i:i + 16])])
        with answer_deadline.locked(self.lock):
            if self.digest is None:
                with urlopen(API + 'tags', timeout=answer_deadline.remaining(10)) as response:
                    models = json.load(response)['models']
                self.digest = next((m['digest'] for m in models if m['name'] == MODEL), None)
                if self.digest is None:
                    raise ValueError('Local retrieval encoder is not installed: ' + MODEL)
            keys = [sha256((self.digest + '\0' + text).encode()).hexdigest() for text in texts]
            found = {key: self.db.execute('SELECT vector FROM vectors WHERE key=?', (key,)).fetchone()
                     for key in keys}
            missing = [i for i, key in enumerate(keys) if found[key] is None]
            for start in range(0, len(missing), 16):
                batch = missing[start:start + 16]
                vectors = self._embed([texts[i] for i in batch])
                for i, vector in zip(batch, vectors):
                    blob = vector.tobytes()
                    self.db.execute('INSERT OR REPLACE INTO vectors VALUES (?,?)', (keys[i], blob))
                    found[keys[i]] = (blob,)
                self.db.commit()
            return np.stack([np.frombuffer(found[key][0], dtype=np.float32) for key in keys])
