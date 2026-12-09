"""Serve only the exact original evidence registered for reviewed answers."""
import hashlib
import json
from pathlib import Path
from municipal_assets import registered_asset

REGISTRY = Path(__file__).resolve().parent / 'validation/question_answers/SOURCE_REGISTRY.json'


def source_file(identifier, page=None):
    sources = json.loads(REGISTRY.read_text())
    source = sources[identifier]
    original = registered_asset(source['path'])
    if hashlib.sha256(original.read_bytes()).hexdigest() != source['sha256']:
        raise ValueError('Answer evidence changed')
    if page is not None:
        image = source['images'][str(int(page))]
        path = registered_asset(image['path'])
        if hashlib.sha256(path.read_bytes()).hexdigest() != image['sha256']:
            raise ValueError('Answer evidence image changed')
        return path, 'image/png'
    # Saved external HTML is evidence, never executable content on localhost.
    safe_types = {'application/pdf', 'application/vnd.openxmlformats-officedocument.spreadsheetml.sheet'}
    return original, source['mime'] if source['mime'] in safe_types else 'text/plain; charset=utf-8'
