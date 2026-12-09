"""Resolve saved source references against the data attached to this checkout."""
from pathlib import Path

PROJECT = Path(__file__).resolve().parents[1]
RECORDED_PROJECT = Path('/Users/igor/Desktop/projects/DocSegmantation')
PREVIOUS_STORAGE = Path('/Users/igor/Desktop/projects/Municipality/storage')
STORAGE = PROJECT / 'development/municipal_dashboard/data/legacy-sources'
# The source-library link keeps the same relative layout when the archive is restored.
ARCHIVE = (PROJECT / 'municipal_data/sources').resolve().parents[1]


def registered_asset(reference):
    path = Path(reference)
    if path.is_relative_to(PREVIOUS_STORAGE):
        return STORAGE / path.relative_to(PREVIOUS_STORAGE)
    if (path.is_relative_to(RECORDED_PROJECT)
            and not path.is_relative_to(PROJECT)
            and not path.is_relative_to(ARCHIVE)):
        return ARCHIVE / path.relative_to(RECORDED_PROJECT)
    return path
