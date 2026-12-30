"""Read literal URL values from serialized page data without executing scripts.

Modern municipal pages may put their navigation and attachment URLs in nested
JSON strings. These are discovery leads only, never accepted source content or
publisher claims. Offsets describe each decoded string level for reconstruction.
"""
import collections
import json
import re

LITERAL = re.compile(r'"(?:[^"\\]|\\.)*"')
RELATIVE_FILE = re.compile(r'^/[^\s]*\.(?:pdf|docx?|xlsx?|rtf|csv|txt|odt|ods|pptx?|zip|png|jpe?g|webp|tiff?|gif)(?:[?#].*)?$', re.I)


def embedded_urls(soup, max_scan_chars=20_000_000, max_depth=4):
    pending = collections.deque((tag.get_text(), n, []) for n, tag in enumerate(soup.find_all('script')) if not tag.get('src'))
    found = {}; scanned = 0; bounded = False
    while pending:
        content, script, offsets = pending.popleft()
        if scanned + len(content) > max_scan_chars:
            bounded = True
            continue
        scanned += len(content)
        for match in LITERAL.finditer(content):
            try:
                value = json.loads(match.group())
            except (ValueError, RecursionError):
                continue
            trail = offsets + [match.start()]
            # Relative navigation is admitted only from an explicit URL field;
            # arbitrary application strings must not become invented routes.
            relative_field = value.startswith('/') and re.search(
                r'"(?:url|href|src|contentUrl|embedUrl|downloadUrl)"\s*:\s*$', content[max(0, match.start()-100):match.start()], re.I)
            if (value.startswith(('https://', 'http://', '//')) or RELATIVE_FILE.fullmatch(value) or relative_field) and len(value) <= 2200 and not re.search(r'\s', value):
                found.setdefault(value, {'script_index': script, 'decoded_literal_offsets': trail,
                    'evidence_kind': 'literal_url_in_serialized_page_data', 'validation': 'discovery_only'})
            elif '"' in value and len(trail) < max_depth:
                pending.append((value, script, trail))
            elif '"' in value:
                bounded = True
    return found, {'scanned_characters': scanned, 'maximum_scan_characters': max_scan_chars,
                   'maximum_decoding_depth': max_depth, 'scan_bounded': bounded, 'literal_url_count': len(found)}
