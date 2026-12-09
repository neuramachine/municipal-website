"""Resolve archived source references after moving the original files."""
from pathlib import Path

PREVIOUS_STORAGE = Path('/Users/igor/Desktop/projects/Municipality/storage')
STORAGE = Path(__file__).resolve().parent / 'municipal_dashboard/data/legacy-sources'


def registered_asset(reference):
    path = Path(reference)
    if path.is_relative_to(PREVIOUS_STORAGE):
        return STORAGE / path.relative_to(PREVIOUS_STORAGE)
    return path
