"""Presentation and archive images for the Reader on the resident origin."""

from collections import OrderedDict
import csv
from hashlib import sha256
from html import escape
import json
import os
from pathlib import Path
import re
import subprocess
import sys
from threading import Lock
from urllib.parse import urlsplit

import pymupdf


PDF_LOCK = Lock()
HTML_RENDER_LOCK = Lock()
ARCHIVE_CACHE_LOCK = Lock()
_archives = OrderedDict()
IMAGE_TYPES = {'image/jpeg', 'image/png'}


# Process-local cache of rendered pages only. Never cache the underlying
# admission decision, a path lookup, or bytes without an approved digest.
_PAGE_LIMIT = 32 * 1024 * 1024
_pages = OrderedDict()
_page_bytes = 0


def pdf_preview(file, number, longest_side, *, max_scale=float('inf'), digest=None):
    global _page_bytes
    # Serialize misses for the same page as well as PDF library access.
    with PDF_LOCK:
        if not digest or not number:
            return _render(file, number, longest_side, max_scale)
        key = digest, number, longest_side, max_scale
        if key in _pages:
            _pages.move_to_end(key)
            return _pages[key]
        image = _render(file, number, longest_side, max_scale)
        if len(image) <= _PAGE_LIMIT:
            while _page_bytes + len(image) > _PAGE_LIMIT:
                _page_bytes -= len(_pages.popitem(last=False)[1])
            _pages[key] = image
            _page_bytes += len(image)
        return image


def _render(file, number, longest_side, max_scale):
    # PyMuPDF requires serialized access, including the existing source route.
    with (pymupdf.open(stream=file, filetype='pdf') if isinstance(file, bytes) else pymupdf.open(file)) as pdf:
        if not number:
            return len(pdf)
        if not 1 <= number <= len(pdf):
            raise IndexError('Unknown page')
        page = pdf[number - 1]
        scale = min(max_scale, longest_side / max(page.rect.width, page.rect.height))
        return page.get_pixmap(matrix=pymupdf.Matrix(scale, scale), alpha=False).tobytes('png')


class ReaderPreviews:
    def __init__(self, directory, catalog, publications):
        self.catalog = catalog
        self.publications = publications
        self.captures = {}
        path = directory / 'captures/index.csv'
        if path.is_file():
            with path.open(newline='') as stream:
                for row in csv.DictReader(stream):
                    image = Path(row['image'])
                    if image.name != str(image) or image.suffix != '.png':
                        raise ValueError('Invalid Reader capture name')
                    self.captures[row['sha256']] = path.parent / image

    def get(self, ident, page):
        file, kind, digest = getattr(self.catalog, 'view_source', self.catalog.source)(ident)
        publication = self.publications.get(ident)
        if not publication and self.catalog.web and ident in self.catalog.web.paths:
            publication = dict(sha256=self.catalog.web.paths[ident][1], urls=[])
        if not publication or publication['sha256'] != digest:
            raise ValueError('Reader citation differs from the resident register')
        preview_kind = {
            'application/pdf': 'pdf', 'text/html': 'archive', 'text/plain': 'text',
        }.get(kind, 'image' if kind in IMAGE_TYPES else 'other')
        if digest in self.captures and preview_kind in {'archive', 'text'}:
            preview_kind = 'capture'
        # Use only the admitted copy. A parent fingerprint does not grant
        # access to an unredacted web page or a later version of that page.
        source_kind = (publication.get('source_version') or {}).get('kind')
        copy = preview_kind == 'text' and source_kind != 'publisher_structured_data'
        if copy:
            file = archive_page(file, digest, print_copy=True)
        if page == 0:
            original = next((url for url in publication['urls']
                             if urlsplit(url).scheme == 'https' and urlsplit(url).hostname
                             and not urlsplit(url).username), None)
            count = pdf_preview(file, 0, 2400) if preview_kind == 'pdf' or copy else 1
            meta = {'kind': preview_kind, 'pages': count, 'original': original}
            if preview_kind == 'text':
                meta['snapshot'] = copy
            return json.dumps(meta).encode(), 'application/json', digest
        if preview_kind == 'pdf' or copy:
            return pdf_preview(file, page, 2400, digest=digest), 'image/png', digest
        if page != 1:
            raise IndexError('Unknown page')
        if preview_kind == 'image':
            return file.read_bytes(), kind, digest
        if preview_kind == 'capture':
            return self.captures[digest].read_bytes(), 'image/png', digest
        if preview_kind == 'archive':
            return archive_page(file, digest), 'image/png', digest
        raise ValueError('Image preview unavailable for this media type')


def archive_page(file, digest, *, print_copy=False):
    # A slow, unrelated offline render must not block an admitted cache hit.
    key = file, digest, print_copy
    with ARCHIVE_CACHE_LOCK:
        if key in _archives:
            _archives.move_to_end(key)
            return _archives[key]
    if not HTML_RENDER_LOCK.acquire(timeout=5):
        raise ValueError('Archive renderer busy')
    try:
        # A concurrent request for the same page may have filled it.
        with ARCHIVE_CACHE_LOCK:
            if key in _archives:
                _archives.move_to_end(key)
                return _archives[key]
        result = _archive_page(file, digest, print_copy)
        with ARCHIVE_CACHE_LOCK:
            _archives[key] = result
            if len(_archives) > 4:
                _archives.popitem(last=False)
        return result
    finally:
        HTML_RENDER_LOCK.release()


def _archive_page(file, digest, print_copy):
    if file.stat().st_size > 16_000_000:
        raise ValueError('Large HTML file')
    # Use a short-lived offline browser. No publisher markup is returned to
    # the resident origin, and the subprocess never needs the GovMap key.
    try:
        with file.open('rb') as stream:
            env = {key: os.environ[key] for key in ('HOME', 'PATH', 'TMPDIR') if key in os.environ}
            command = [sys.executable, '-I', '-B', __file__]
            if print_copy:
                command.extend(['--copy', digest])
            return subprocess.run(command, env=env,
                                  stdin=stream, capture_output=True, timeout=25, check=True).stdout
    except subprocess.SubprocessError as error:
        raise ValueError('Archive preview unavailable') from error


def copy_document(raw, digest):
    """Typeset a checked copy for printing, without imitating the publisher's layout."""
    if sha256(raw).hexdigest() != digest:
        raise ValueError('Changed source copy')
    text = raw.decode('utf-8-sig').replace('\r\n', '\n')
    text = re.sub(r'\n\nReviewed source SHA-256: [a-f0-9]{64}\s*\Z', '', text)
    title = ''
    header = re.match(r'([^\n]+)\n([^\n]+)\n([^\n]+)\n[^\n]*\b[a-f0-9]{64}\n\n', text)
    if header:
        name, publisher, description = map(escape, header.groups())
        title = f'<header>{publisher}<h1>{name}</h1>{description}</header>'
        text = text[header.end():]
    if not text.strip():
        raise ValueError('Empty source copy')
    return f"""<!doctype html><html lang="he" dir="rtl"><meta charset="utf-8">
      <style>
        @page {{ size:A4; margin:18mm 16mm }}
        body {{ font:17px/1.52 Arial,sans-serif; margin:0; color:#1c2e44; overflow-wrap:anywhere }}
        aside {{ color:#525a76; font-size:14px; border-bottom:1px solid #cdd3e0; padding-bottom:8px }}
        header {{ margin:18px 0; padding-bottom:16px; border-bottom:2px solid #455570 }}
        h1 {{ font-size:25px; margin:5px 0 }}
        main {{ white-space:pre-wrap; unicode-bidi:plaintext; text-align:right }}
      </style><aside>תצוגה מעומדת של העותק שנבדק</aside>{title}<main>{escape(text)}</main></html>""".encode()


def render_html():
    from playwright.sync_api import sync_playwright

    html = sys.stdin.buffer.read(16_000_001)
    if not html or len(html) > 16_000_000:
        raise ValueError('Invalid HTML archive size')
    printing = sys.argv[1:2] == ['--copy']
    if printing:
        html = copy_document(html, sys.argv[2])
    with sync_playwright() as playwright:
        with playwright.chromium.launch(channel='chrome', timeout=8000) as browser:
            context = browser.new_context(java_script_enabled=False, service_workers='block', offline=True,
                                          viewport={'width': 960, 'height': 760}, locale='he-IL')
            # Navigate to one synthetic document with CSP in the response.
            # set_content relies on a page lifecycle signal that may never fire
            # with publisher scripting disabled. Nothing can leave the browser.
            origin = 'https://archive.invalid/'
            def serve(route):
                if (route.request.url == origin and route.request.is_navigation_request()
                        and route.request.frame == page.main_frame and page.url == 'about:blank'):
                    route.fulfill(body=html, content_type='text/html; charset=utf-8',
                                  headers={'Content-Security-Policy': "default-src 'none'; style-src 'unsafe-inline'; "
                                           "img-src data:; base-uri 'none'; form-action 'none'; frame-src 'none'"})
                else:
                    route.abort()
            context.route('**/*', serve)
            page = context.new_page()
            page.goto(origin, timeout=6000)
            if printing:
                # Let the browser paginate Hebrew, numeric runs and long
                # tables before rasterizing a single requested page.
                return page.pdf(prefer_css_page_size=True, print_background=True)
            page.evaluate("""css => {
                // A linked label is public evidence. Keep form values,
                // controls, hidden fields and submission actions out of the image.
                for (const form of document.querySelectorAll('main form,[role=main] form')) {
                    const list = document.createElement('ul');
                    for (const label of form.querySelectorAll('label[for]')) {
                        const field = label.control;
                        if (!field || field.form !== form || field.type === 'hidden' ||
                            !label.getClientRects().length || !field.getClientRects().length ||
                            label.closest('[hidden],[aria-hidden=true]') ||
                            field.closest('[hidden],[aria-hidden=true]')) continue;
                        const copy = label.cloneNode(true);
                        for (const node of copy.querySelectorAll(
                            'input,textarea,select,button,script,style,[hidden],[aria-hidden=true],.sr-only,.visually-hidden'))
                            node.remove();
                        if (!copy.textContent.trim()) continue;
                        const item = document.createElement('li');
                        item.textContent = copy.textContent.trim();
                        list.append(item);
                    }
                    if (list.childElementCount) form.before(list);
                }
                const style = document.createElement('style');
                style.textContent = css;
                document.head.append(style);
            }""", """
                body { font:20px/1.65 Arial,sans-serif; color:#26374b; margin:32px; overflow-wrap:anywhere }
                img,table { max-width:100% }
                img:not([src^="data:"]),iframe,video,nav,dialog,form { display:none!important }
                * { animation:none!important; transition:none!important }
            """)
            box = page.evaluate("""() => {
                const candidates = [...document.querySelectorAll(
                    'article,main,[role=main],[itemprop=articleBody],.entry-content,.elementor-widget-theme-post-content'
                )].filter(node => node.offsetWidth > 300 && node.innerText.trim().length > 180);
                const node = candidates.sort((a,b) => b.innerText.length - a.innerText.length)[0] || document.body;
                if (!node.innerText.trim() && !node.querySelector('img[src^="data:"]')) return null;
                const rect = node.getBoundingClientRect();
                return {x:Math.max(0,rect.x-12),y:Math.max(0,rect.y-12),
                        width:Math.max(rect.width,node.scrollWidth)+24,
                        height:Math.max(rect.height,node.scrollHeight)+24};
            }""")
            if (not box or box['width'] > 2600 or box['height'] > 30_000
                    or box['width'] * box['height'] > 30_000_000):
                raise ValueError('Invalid HTML preview bounds')
            return page.screenshot(full_page=True, clip=box, timeout=7000)


if __name__ == '__main__':
    sys.stdout.buffer.write(render_html())
