"""Read only the source IDs and immutable files admitted by the resident build."""

from contextlib import closing
from hashlib import file_digest
import json
from pathlib import Path
import re
import sqlite3
import shutil
import tempfile
from threading import Lock
from zipfile import ZipFile


PREVIEW_STATUS = 'excluded_preview_metadata'
WORKBOOK_MIME = 'application/vnd.openxmlformats-officedocument.spreadsheetml.sheet'
SOURCE_EXTENSIONS = {'application/pdf': 'pdf', 'text/html': 'html', 'application/xml': 'xml',
                     'application/json': 'json', 'text/plain': 'txt',
                     'image/jpeg': 'jpg', 'image/png': 'png',
                     WORKBOOK_MIME: 'xlsx'}
SOURCE_RESPONSE_TYPES = frozenset({'application/pdf', 'text/plain', 'image/jpeg', 'image/png', WORKBOOK_MIME})


def visible_page(page):
    """Fail closed on redactions, masking bars, invisible text and overpainting.
    Inspect paint geometry only. Never extract text to diagnose a mask.
    """
    import pymupdf
    # The annotation index includes the subtype. Loading thousands of
    # individual annotations to obtain the same type can stall a search.
    if any(a[1] == pymupdf.PDF_ANNOT_REDACT for a in page.annot_xrefs()):
        return False
    operations = page.get_bboxlog()
    if any(kind == 'ignore-text' for kind, _ in operations):
        return False
    highlights = []
    # Inspect the same paint operations without creating geometry for
    # every path segment on maps and technical drawings.
    for shape in page.get_cdrawings():
        color = shape.get('fill')
        if not color:
            continue
        box = pymupdf.Rect(shape['rect'])
        if box.width < 5 or box.height < 4:
            continue
        if max(color) < .25 and box.width >= box.height * 1.5:
            return False
        # A later opaque rectangle can also be white.
        if any(i[0]=='re' for i in shape['items']):
            for seq,(kind,bounds) in enumerate(operations):
                if seq>=shape['seqno']:
                    break
                if kind == 'fill-text':
                    # Disjoint bounds have zero overlap. Preserve exact
                    # area and opacity checks for every possible cover.
                    if (bounds[2] <= box.x0 or bounds[0] >= box.x1 or
                            bounds[3] <= box.y0 or bounds[1] >= box.y1):
                        continue
                    text = pymupdf.Rect(bounds)
                    overlap = (box & text).get_area()
                    if overlap <= .55 * min(box.get_area(),text.get_area()):
                        continue
                    # A small translucent highlight can lie almost entirely
                    # inside a long text run. Do not mistake it for an opaque
                    # cover. Fail closed on dark, stacked or extensive fills.
                    if (shape.get('fill_opacity',1) > .51 or max(color)<.75
                            or overlap > .05*text.get_area()
                            or any(box.intersects(other) for other in highlights)):
                        return False
            if shape.get('fill_opacity',1)<=.51:
                highlights.append(box)
    return True


class ResidentCatalog:
    def __init__(self, root, cache, city_name):
        self.city_name = city_name
        self.web = None
        self.database = self.metadata_database = root / 'corpus.sqlite3'
        self.archive = root / 'official-sources.zip'
        self.cache = cache / 'originals'
        self.cache.mkdir(mode=0o700, parents=True, exist_ok=True)
        self.lock = Lock()
        self.rows = {}
        self.preview = {}  # Only the private Updates launcher binds verified metadata-only originals.
        self.page_lock = Lock()
        self.visibility = {}
        self.verified = {}
        with closing(sqlite3.connect(self.database.as_uri() + '?mode=ro', uri=True)) as db:
            self.text_pages = db.execute("SELECT count(*) FROM pages WHERE raw_text<>''").fetchone()[0]
            self.images_only = db.execute("SELECT count(*) FROM documents WHERE retrieval_status='image_only_needs_text'").fetchone()[0]
            db.row_factory = sqlite3.Row
            for row in db.execute('SELECT * FROM documents'):
                item = dict(row)
                if item['municipality'] != city_name or not re.fullmatch(r'doc-[a-f0-9]{20}', item['id']):
                    raise ValueError('Unexpected document in the resident edition')
                meta = json.loads(item.pop('metadata_json'))
                item.update(title=meta['catalog_title'], filename=item['source_path'],
                            years=meta.get('catalog_year_strings', []),
                            description=meta.get('publisher_context', ''))
                self.rows[item['id']] = item

    def eligible(self, doc, pages):
        row = self.rows.get(doc)
        if (not row or not pages or row['retrieval_status'].startswith(('sealed','excluded'))
                or self.web and doc in self.web.hidden):
            return False
        if any(type(p) is not int or p<1 for p in pages):
            return False
        if row['media_type'] != 'application/pdf':
            return all(p == 1 for p in pages)
        import pymupdf
        try:
            path, _, sha = self.source(doc)
            stat = path.stat()
            key = (sha, stat.st_ino, stat.st_size, stat.st_mtime_ns)
            if self.verified.get(doc) != key:
                with path.open('rb') as f:
                    if file_digest(f,'sha256').hexdigest() != sha:
                        return False
                self.verified[doc] = key
            missing = [p for p in pages if (key,p) not in self.visibility]
            if missing:
                with self.page_lock, pymupdf.open(path) as pdf:
                    for p in missing:
                        self.visibility[key,p] = 1 <= p <= len(pdf) and visible_page(pdf[p-1])
            return all(self.visibility[key,p] for p in pages)
        except (ValueError, OSError, RuntimeError, IndexError, KeyError):
            return False

    def browse(self, params):
        page = int(params.get('page','1'))
        query = params.get('q','').strip()
        start, end = params.get('date_from',''), params.get('date_to','')
        if not 1 <= page <= 300 or len(query) > 160 or any(
                value and not re.fullmatch(r'[0-9]{4}-[0-9]{2}-[0-9]{2}', value)
                for value in (start,end)):
            raise ValueError('Invalid resident catalog filter')
        counts,additional={},{}
        research=getattr(self,'research',None)
        if getattr(research,'settings',{}).get('signature'):
            from archive_pages import catalog_matches
            counts,additional=catalog_matches(research,query)
        with closing(sqlite3.connect(self.database.as_uri() + '?mode=ro', uri=True)) as db:
            db.row_factory = sqlite3.Row
            db.create_function('archive_hit',1,lambda d:int(d in additional))
            db.create_function('eligible',2,lambda doc,p: int(self.eligible(doc,[p])))
            db.create_function('published',1,lambda doc: int(not self.web or doc not in self.web.hidden))
            db.create_function('preview',2,lambda d,h:int(self.preview.get(d)==h and h is not None))
            filters, args = ["published(d.id)","d.retrieval_status NOT LIKE 'sealed%'",
                             "(d.retrieval_status NOT LIKE 'excluded%' OR "
                             "(d.retrieval_status=? AND preview(d.id,d.sha256)))"], [PREVIEW_STATUS]
            for date, op in ((start,'>='),(end,'<=')):
                if date:
                    filters.append(f"json_extract(d.metadata_json,'$.catalog_date'){op}?")
                    args.append(date)
            if query:
                # SQLite can use the covering page index to evaluate eligible()
                # before it fetches the text. CASE guarantees we reopen only
                # matching originals, while still validating every returned hit.
                title_match = "instr(lower(json_extract(d.metadata_json,'$.catalog_title')),lower(?))>0"
                # Only catalogue metadata can match a reviewed role or topic code.
                # Never manufacture a page hit or excerpt from these fields.
                filters.append(f"""(archive_hit(d.id) OR {title_match}
                        OR json_extract(d.metadata_json,'$.document_type')=?
                        OR EXISTS (SELECT 1 FROM json_each(d.metadata_json,'$.source_topics') WHERE value=?)
                        OR EXISTS (SELECT 1 FROM pages p WHERE p.document_id=d.id
                                   AND CASE WHEN instr(lower(p.raw_text),lower(?))>0
                                            THEN eligible(d.id,p.page) ELSE 0 END))""")
                args += [query,query,query,query]
            sql = 'WHERE ' + ' AND '.join(filters) if filters else ''
            total = db.execute(f'SELECT count(*) FROM documents d {sql}',args).fetchone()[0]
            order = "json_extract(d.metadata_json,'$.catalog_date') DESC,d.id"
            if query:
                # Interleave formats so repeated mentions cannot bury a rarer
                # source type. Within each format, prefer the named publication
                # over newer files which only mention it in their body.
                priority = f"({title_match}) DESC, {order}"
                order = f"ROW_NUMBER() OVER (PARTITION BY d.media_type ORDER BY {priority}), {priority}"
                args += [query,query]
            rows = db.execute(f"""SELECT id,
                (SELECT count(*) FROM pages p WHERE p.document_id=d.id) AS pages,
                (SELECT count(*) FROM pages p WHERE p.document_id=d.id AND raw_text<>'') AS text_pages
                FROM documents d {sql} ORDER BY {order}
                LIMIT 20 OFFSET ?""",[*args,20*(page-1)]).fetchall()
            results = []
            for row in rows:
                item = self.rows[row['id']]
                result = {**dict(row), 'title':item['title'],
                           'format':SOURCE_EXTENSIONS[item['media_type']].upper()}
                if row['id'] in counts:
                    result['pages'],readable=counts[row['id']]
                    if readable is not None:
                        result['text_pages']=readable
                if query:
                    hit = db.execute("""SELECT page,raw_text FROM pages WHERE document_id=?
                                        AND CASE WHEN instr(lower(raw_text),lower(?))>0
                                                 THEN eligible(document_id,page) ELSE 0 END ORDER BY page LIMIT 1""",
                                     (row['id'],query)).fetchone()
                    if hit:
                        result['match_page'] = hit['page']
                        offset = max(0, hit['raw_text'].lower().find(query.lower()) - 60)
                        result['snippet'] = ' '.join(hit['raw_text'][offset:offset+260].split())
                    elif row['id'] in additional:
                        result['match_page']=additional[row['id']]
                results.append(result)
        return {'total':total,'pages':max(1,(total+19)//20),'page':page,'results':results}

    def view_source(self, identifier):
        if identifier not in self.preview:
            return self.source(identifier)
        return self._source(identifier, preview=True)

    def source(self, identifier):
        return self._source(identifier, preview=False)

    def _source(self, identifier, *, preview):
        if self.web and identifier in self.web.hidden:
            raise KeyError(identifier)
        if self.web and identifier in self.web.paths:
            return self.web.source(identifier)
        row = self.rows[identifier]
        if preview:
            if row['retrieval_status']!=PREVIEW_STATUS or self.preview[identifier]!=row['sha256']:
                raise KeyError(identifier)
        elif row['retrieval_status'].startswith(('sealed','excluded')):
            raise KeyError(identifier)
        member = row['source_path']
        if member != identifier + '.' + SOURCE_EXTENSIONS[row['media_type']]:
            raise ValueError('Unexpected source archive member')
        path = self.cache / member
        with self.lock:
            if not path.exists():
                with ZipFile(self.archive) as archive, archive.open(member) as source:
                    with tempfile.NamedTemporaryFile(dir=self.cache, delete=False) as out:
                        shutil.copyfileobj(source, out)
                        pending = Path(out.name)
                try:
                    with pending.open('rb') as stream:
                        if file_digest(stream, 'sha256').hexdigest() != row['sha256']:
                            raise ValueError('The installed official source fingerprint differs')
                    pending.replace(path)
                finally:
                    pending.unlink(missing_ok=True)
            elif path.is_symlink():
                raise ValueError('Unexpected source cache link')
        if preview:
            with path.open('rb') as stream:
                if file_digest(stream,'sha256').hexdigest()!=row['sha256']:
                    raise ValueError('Preview original changed')
        return path, row['media_type'], row['sha256']
