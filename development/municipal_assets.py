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
        relative = path.relative_to(RECORDED_PROJECT)
        # Narrative evidence released with this checkout may postdate the attached backup.
        if relative.is_relative_to('development/municipal_intelligence_refresh/katzrin_narratives'):
            checked_in = PROJECT / relative
            if checked_in.is_file():
                return checked_in
        return ARCHIVE / relative
    return path
