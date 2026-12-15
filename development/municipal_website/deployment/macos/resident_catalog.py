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


WORKBOOK_MIME = 'application/vnd.openxmlformats-officedocument.spreadsheetml.sheet'
SOURCE_EXTENSIONS = {'application/pdf': 'pdf', 'text/html': 'html', 'application/xml': 'xml',
                     'application/json': 'json', 'text/plain': 'txt',
                     'image/jpeg': 'jpg', 'image/png': 'png',
                     WORKBOOK_MIME: 'xlsx'}
SOURCE_RESPONSE_TYPES = frozenset({'application/pdf', 'text/plain', 'image/jpeg', 'image/png', WORKBOOK_MIME})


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

    def browse(self, params):
        page = int(params.get('page','1'))
        query = params.get('q','').strip()
        start, end = params.get('date_from',''), params.get('date_to','')
        if not 1 <= page <= 300 or len(query) > 160 or any(
                value and not re.fullmatch(r'[0-9]{4}-[0-9]{2}-[0-9]{2}', value)
                for value in (start,end)):
            raise ValueError('Invalid resident catalog filter')
        with closing(sqlite3.connect(self.database.as_uri() + '?mode=ro', uri=True)) as db:
            db.row_factory = sqlite3.Row
            filters, args = [], []
            for date, op in ((start,'>='),(end,'<=')):
                if date:
                    filters.append(f"json_extract(d.metadata_json,'$.catalog_date'){op}?")
                    args.append(date)
            if query:
                filters.append("""(instr(lower(json_extract(d.metadata_json,'$.catalog_title')),lower(?))>0
                        OR EXISTS (SELECT 1 FROM pages p WHERE p.document_id=d.id
                                   AND instr(lower(p.raw_text),lower(?))>0))""")
                args += [query,query]
            sql = 'WHERE ' + ' AND '.join(filters) if filters else ''
            total = db.execute(f'SELECT count(*) FROM documents d {sql}',args).fetchone()[0]
            rows = db.execute(f"""SELECT id,
                (SELECT count(*) FROM pages p WHERE p.document_id=d.id) AS pages,
                (SELECT count(*) FROM pages p WHERE p.document_id=d.id AND raw_text<>'') AS text_pages
                FROM documents d {sql} ORDER BY json_extract(d.metadata_json,'$.catalog_date') DESC,id
                LIMIT 20 OFFSET ?""",[*args,20*(page-1)]).fetchall()
            results = []
            for row in rows:
                item = self.rows[row['id']]
                result = {**dict(row), 'title':item['title'],
                           'format':SOURCE_EXTENSIONS[item['media_type']].upper()}
                if query:
                    hit = db.execute("""SELECT page,raw_text FROM pages WHERE document_id=?
                                        AND instr(lower(raw_text),lower(?))>0 ORDER BY page LIMIT 1""",
                                     (row['id'],query)).fetchone()
                    if hit:
                        result['match_page'] = hit['page']
                        offset = max(0, hit['raw_text'].lower().find(query.lower()) - 60)
                        result['snippet'] = ' '.join(hit['raw_text'][offset:offset+260].split())
                results.append(result)
        return {'total':total,'pages':max(1,(total+19)//20),'page':page,'results':results}

    def source(self, identifier):
        if self.web and identifier in self.web.paths:
            return self.web.source(identifier)
        row = self.rows[identifier]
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
        return path, row['media_type'], row['sha256']
