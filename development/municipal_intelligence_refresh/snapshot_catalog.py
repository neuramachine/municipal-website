"""Immutable membership with read-only access to the owner's search index.

Catalog metadata is not reviewed semantics. Source access still checks the
current exclusion status and the exact pinned original fingerprint.
"""
from contextlib import contextmanager
from contextvars import ContextVar
import copy, json, time
from pathlib import Path
from municipal_assets import registered_asset

_snapshot_deadline = ContextVar('snapshot_startup_timeout', default=30)


@contextmanager
def startup_deadline(seconds):
    if seconds <= 0:
        raise ValueError('Startup timeout must be positive')
    token = _snapshot_deadline.set(seconds)
    try:
        yield
    finally:
        _snapshot_deadline.reset(token)

def pinned_catalog(library, config, live_database):
    # This is a private imported copy of the source explorer module. Only the
    # pinned metadata scan gets a longer startup budget; live text queries keep
    # the owner's short deadline. No owner file or separate service is changed.
    owner_connection=getattr(library,'_snapshot_owner_connection',library.connection)
    library._snapshot_owner_connection=owner_connection
    metadata_path=registered_asset(config['snapshot_database']).resolve()
    def snapshot_connection(path=library.DATABASE):
        c=owner_connection(path)
        if Path(path).resolve()==metadata_path:
            deadline=time.monotonic()+_snapshot_deadline.get()
            c.set_progress_handler(lambda:int(time.monotonic()>deadline),10000)
        return c
    library.connection=snapshot_connection
    class PinnedCatalog(library.Catalog):
        def __init__(self):
            self.metadata_database=metadata_path
            super().__init__(self.metadata_database)
            self.snapshot_stats=super().stats()
            self.database=live_database
            self.snapshot_stats.update(database=str(live_database),snapshot_at=config['captured_at'],
                snapshot_membership_sha256=config['membership_sha256'],later_arrivals_included=False)

        def stats(self):
            return copy.deepcopy(self.snapshot_stats)

        def check_current(self, identifier):
            if identifier not in self.rows:raise KeyError('Source outside the selected snapshot')
            with library.connection(self.database) as c:
                row=c.execute('SELECT sha256,retrieval_status FROM documents WHERE id=?',(identifier,)).fetchone()
            if not row or row['sha256']!=self.rows[identifier]['sha256'] or row['retrieval_status'].startswith(('sealed','excluded')):
                raise ValueError('Source identity or access status changed since the selected snapshot')

        def detail(self, identifier, page):
            self.check_current(identifier)
            result=super().detail(identifier,page)
            # Metadata and URLs have the same cutoff as the displayed counts.
            with library.connection(self.metadata_database) as c:
                meta=json.loads(c.execute('SELECT metadata_json FROM documents WHERE id=?',(identifier,)).fetchone()[0])
                urls=[r[0] for r in c.execute('SELECT url FROM source_urls WHERE document_id=?',(identifier,)) if r[0].startswith(('http://','https://'))]
            result.update(source_urls=urls,publisher_description=meta.get('publisher_context') or meta.get('catalog_context') or '',
                observed_date_label=meta.get('observed_date_label'),retrieved_at=meta.get('retrieved_at') or meta.get('captured_at'),
                snapshot_at=config['captured_at'])
            return result

        def source(self, identifier):
            self.check_current(identifier)
            return super().source(identifier)

    return PinnedCatalog()
