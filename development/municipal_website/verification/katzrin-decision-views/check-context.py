"""Check the preview's decision map service against each published place list."""
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[2]))
import server


def context(city, rid, data):
    query = server.research_identity.params(dict(
        municipality=city, record=rid, scope='record:'+rid, event='record-'+rid,
        section='municipalities', research='1', progress_preview='1', view='records'))
    overview = server.decision_geography.overview(city) or server.progress_preview.city_overview(city)
    selected = server.decision_geography.selection(query, data, overview)
    store = server.context_store
    value = server.citizen_semantics.map_context(store.context(selected), selected, data, store)
    value = server.corpus_api.decorate_context(value, city)
    value = server.decision_geography.context(value, query, data, overview)
    value = server.progress_preview.map_context(value, data)
    return server.research_identity.project(server.geo_cache.decorate_context(value))


def verify(city):
    # Share the same presentation across this read-only check, just as one
    # reader sees a single edition when switching between decisions.
    presentation = server.Handler.presentation(None, {'progress_preview': '1'})
    data = server.research_identity.project(presentation)
    records = server.progress_preview.resident_geography(city)['decision_places']['records']
    assert records
    for index, (rid, rows) in enumerate(records.items(), 1):
        value = context(city, rid, data)
        expected = {p['site_id'] for p in rows if p['object']}
        actual = {f['id'] for p in value['places'] for f in p['features']}
        assert value['municipality_id'] == city and value['record_ids'] == [rid], rid
        assert actual == expected, (rid, actual, expected)
        if expected:
            detail = server.progress_preview.place_for(rid, data)
            assert detail and {f['id'] for f in detail['features']} == expected, (rid, 'place detail')
        if index % 30 == 0 or index == len(records):
            print(index, 'of', len(records), 'decision contexts checked', flush=True)


if __name__ == '__main__':
    verify(sys.argv[1] if len(sys.argv) > 1 else 'municipality-katzrin')
