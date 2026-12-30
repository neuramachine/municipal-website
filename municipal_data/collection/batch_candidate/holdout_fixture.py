"""Offline replay of the sealed pre-import holdout. Never used in live review."""
from contextlib import closing, contextmanager
from pathlib import Path
from unittest.mock import patch

import ledger as L
from . import comparison, store, workflow


@contextmanager
def historical_inputs():
    path=store.ROOT/'holdout.sqlite3'
    L.require(L.digest(path)==comparison.recovery.FROZEN,'Historical evidence changed')
    original=workflow.E.origin
    with closing(L.connect(path,'ro')) as db:
        frozen={}
        for i in comparison.IDS:
            packet=store.packet(db,i)
            frozen[i]=packet['bound'],packet['extraction']

    def historical(i):
        item,current=original(i)
        old,extraction=frozen[i]
        if not old['archive'] and current['archive']:
            # A formerly unprocessed file can now have the very same local
            # extraction saved during import. Authenticate the live cache and
            # original binding against the independently sealed packet first.
            if old['saved'] is None and current['saved'] is not None:
                L.require((old['stage'],old['step'])==('downloaded','process')
                          and current['saved']==extraction==workflow.E.digest(workflow.E.original_extraction(item)),
                          'Archived extraction differs from the sealed replay')
                current=dict(current,saved=None)
                item=dict(item,extraction=None)
            # Authenticate both copies. Only the completed archive transition
            # may differ. Link, extraction, edition and all other drift fail.
            L.require((current['stage'],current['step'],current['archive'])==
                      ('stored','done','doc-'+old['sha'][:20])
                      and current['revision']>old['revision']
                      and store.delta(old,current)=='changed evidence','Unexpected archive transition')
            with closing(L.connect(L.ARCHIVE,'ro')) as arc:
                stored,=arc.execute('SELECT source_path FROM documents WHERE id=? AND municipality=? AND sha256=?',
                                    (current['archive'],old['city'],old['sha'])).fetchone()
            L.require(L.digest(Path(stored))==old['sha'],'Stored bytes changed')
            current=dict(current,**{k:old[k] for k in ('stage','step','revision','archive','archive_info','status')})
            L.require(current==old,'Source evidence changed during import')
            item=dict(item,doc=None,stage=old['stage'],step=old['step'],revision=old['revision'])
        return item,current

    with patch.object(workflow.E,'origin',historical):
        yield
