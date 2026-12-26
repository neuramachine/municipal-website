"""Compatibility for stored Reader templates, without changing the source catalogue."""
from pathlib import Path


# The shell, timeline and search share the same display-date contract.
# Read the modules from this checkout even when the data checkout is older.
_TIMELINE = Path(__file__).resolve().parents[1] / 'municipal_website/site/progress-timeline'
DATE_MODULES = {
    '/progress-timeline/' + name: _TIMELINE / name
    for name in ('decision-history.js', 'timeline-background.js', 'menu-search.js')
}


def archive_availability(body):
    # Older exports treated an absent query snippet as an unsearchable file.
    # Only adapt that exact template hook, before the script policy is hashed.
    old = b"el('span',row.snippet||'"
    new = "el('span',row.snippet||(Number(row.text_pages)>0&&'ניתן לחפש בטקסט של המסמך.')||'"
    # Preserve the edition of the dashboard's own presentation fetch. The
    # parent Reader and Unified load their catalogues independently.
    target = b"document.getElementById('decision-collection').textContent="
    identity = (b"document.getElementById('decision-collection').dataset.edition="
                b"response.headers.get('X-Municipal-Edition')||'';")
    return body.replace(old, new.encode(), 1).replace(target, identity + target, 1)
