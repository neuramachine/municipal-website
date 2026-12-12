"""Build the resident text cache from the release's own sources and page index."""

from contextlib import closing
from itertools import groupby
from pathlib import Path
import sqlite3
import sys
from tempfile import TemporaryDirectory
from zipfile import ZIP_DEFLATED, ZipFile, ZipInfo


def indexed_documents(resident):
    uri = (resident / 'corpus.sqlite3').as_uri() + '?mode=ro'
    with closing(sqlite3.connect(uri, uri=True)) as db:
        rows = db.execute("""SELECT d.id, d.sha256, p.page, p.raw_text
            FROM documents d JOIN pages p ON p.document_id=d.id
            WHERE d.retrieval_status NOT LIKE 'sealed%'
            AND d.retrieval_status NOT LIKE 'excluded%' AND p.raw_text<>''
            ORDER BY d.id, p.page""")
        for (ident, digest), pages in groupby(rows, key=lambda row: row[:2]):
            yield ident, digest, {page: text for _, _, page, text in pages}


def build(resident, catalog_type, passages):
    # Never import a development cache. A matching PDF hash alone does not
    # establish that its indexed fallback text belongs to this edition.
    with TemporaryDirectory(dir=resident) as work:
        scratch = Path(work)
        catalog = catalog_type(resident, scratch, 'Katzrin')
        passages.CACHE = scratch / 'source-text-v2'
        pending = scratch / 'cache.zip'
        with ZipFile(pending, 'x') as archive:
            for number, (ident, digest, indexed) in enumerate(indexed_documents(resident), 1):
                name = digest + '.json'
                if name in archive.NameToInfo:
                    raise ValueError('Duplicate source text identity for ' + ident)
                # document_text calls the resident catalogue to verify the
                # source bytes before extracting any searchable passages.
                pages = passages.document_text(catalog, ident, indexed)
                if not pages:
                    raise ValueError('No extracted pages for ' + ident)
                cache = passages.CACHE / name
                archive.writestr(ZipInfo(name), cache.read_bytes(), compress_type=ZIP_DEFLATED)
                cache.unlink()
                (catalog.cache / catalog.rows[ident]['source_path']).unlink()
                if number % 200 == 0:
                    print('Prepared search text for', number, 'documents', flush=True)
            print('Search text cache entries:', len(archive.namelist()), flush=True)
        pending.replace(resident / 'source-text-cache.zip')


if __name__ == '__main__':
    here = Path(__file__).resolve()
    sys.path[:0] = [str(here.parent), str(here.parents[2])]
    from resident_catalog import ResidentCatalog
    import source_passages
    build(here.parents[4] / 'resident', ResidentCatalog, source_passages)
