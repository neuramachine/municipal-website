"""Install the reviewed resident-followup edition with the shared story publisher."""

import importlib.util
from pathlib import Path

HERE = Path(__file__).resolve().parent
spec = importlib.util.spec_from_file_location('reviewed_stories', HERE.parent / 'community/publish.py')
stories = importlib.util.module_from_spec(spec)
spec.loader.exec_module(stories)


def apply(db):
    stories.apply(db, HERE, 'resident-followup-validation.json')
