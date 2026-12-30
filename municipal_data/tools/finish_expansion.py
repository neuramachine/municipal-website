"""Finalize expansion receipts without promoting catalog metadata to facts."""
import collections,json
from corpus import ROOT,connect,dump,now
from expand_2023 import OUT,CITIES,date_evidence,years,relevant

def main():
    c=connect();before=json.loads((OUT/'before.json').read_text())
    assert not c.execute("select 1 from download_queue where status in ('pending','resolve_source') limit 1").fetchone()
    current={r['id']:r['sha256'] for r in c.execute('select id,sha256 from documents')}
    assert all(current.get(k)==v for k,v in before['documents'].items())
    new=[dict(r) for r in c.execute('select * from documents') if r['id'] not in before['documents']]
    c.execute('''create table if not exists expansion_scope(document_id text primary key references documents(id),
      catalog_years_json text,scope_status text,evidence_json text)''')
    scope_counts=collections.Counter();cities=collections.Counter();formats=collections.Counter();statuses=collections.Counter()
    protocol_years=collections.Counter();protocol_cities=collections.Counter();routes=collections.Counter()
    reader_exits=collections.Counter();peak_reader_bytes=0
    with (OUT/'new-documents.jsonl').open('w') as stream:
        for row in new:
            m=json.loads(row['metadata_json'])
            evidence=date_evidence(m.get('publisher_link_text',m.get('publisher_title','')),m.get('publisher_context',''),m.get('source_url',''))
            if m.get('catalog_date'):
                evidence=m['catalog_date'];scope='catalog_date_in_range' if m['catalog_date']>='2023-01-01' else 'catalog_before_2023'
            elif m.get('source_capture_type')=='public_browser_visible_post_body':
                evidence=m.get('observed_date_label','');scope='observed_recent_relative_date'
            elif relevant(evidence):scope='catalog_year_in_range'
            elif years(evidence):scope='catalog_before_2023_needs_review'
            else:scope='date_unknown_needs_review'
            # This table supports scope filtering. None of its catalog fields is
            # a validated publication date or a semantic document classification.
            c.execute('insert or replace into expansion_scope values(?,?,?,?)',(row['id'],json.dumps(years(evidence)),scope,
                json.dumps({'source_url':m.get('source_url'),'publisher_evidence':evidence,'validation':'not_run'},ensure_ascii=False)))
            scope_counts[scope]+=1;cities[row['municipality']]+=1;statuses[row['retrieval_status']]+=1
            routes[m.get('discovery_category') or ('protocol_catalog' if m.get('catalog_date') else 'other_source_route')]+=1
            for reader in m.get('isolated_pdf_readers',[]):
                reader_exits[str(reader.get('returncode'))]+=1
                peak_reader_bytes=max(peak_reader_bytes,reader.get('peak_rss_bytes_sampled') or 0)
            if m.get('catalog_date') and '2023-01-01'<=m['catalog_date']<='2026-11-22':
                protocol_years[m['catalog_date'][:4]]+=1;protocol_cities[row['municipality']]+=1
            f=c.execute('select media_type from document_formats where document_id=?',(row['id'],)).fetchone();formats[f[0]]+=1
            stream.write(json.dumps({'id':row['id'],'municipality':row['municipality'],'source_path':row['source_path'],
                'sha256':row['sha256'],'source_url':m.get('source_url'),'pages':row['pages'],'text_pages':row['text_pages'],
                'retrieval_status':row['retrieval_status'],'scope_status':scope,'catalog_year_strings':years(evidence),
                'discovery_category':m.get('discovery_category'),'catalog_title':m.get('catalog_title',m.get('publisher_link_text')),
                'semantic_validation':'not_run'},ensure_ascii=False)+'\n')
    c.execute('''create view if not exists expansion_in_scope_documents as select d.*,s.scope_status,s.catalog_years_json
      from documents d join expansion_scope s on s.document_id=d.id
      where s.scope_status in ('catalog_date_in_range','catalog_year_in_range','observed_recent_relative_date')''')
    allcities=dict(c.execute("select municipality,count(*) from documents where source_path like '%/municipal_data/sources/%' group by municipality"))
    coverage=[]
    for _,city,_,hosts in CITIES:
        from corpus import slug
        file=OUT/'discovery'/(slug(city)+'.json');discovery=json.loads(file.read_text())
        coverage.append({'municipality':city,'before':before['municipalities'].get(city,0),'after':allcities.get(city,0),
            'new_originals':cities[city],'in_scope_catalog_candidates':c.execute('select count(*) from expansion_in_scope_documents where municipality=?',(city,)).fetchone()[0],
            'new_originals_with_protocol_catalog_date':protocol_cities[city],
            'download_statuses':dict(c.execute("select status,count(*) from download_queue where municipality=? and collection='expansion_2023' group by status",(city,))),
            'visited_official_and_discovery_pages':len(discovery['pages']),'unvisited_discovery_frontier':len(discovery['remaining_pages']),
            'discovery_gaps':discovery['gaps']})
    dump(OUT/'coverage.json',{'at':now(),'coverage':coverage,'type_counts':'Not provided: discovery routes and publisher titles are not validated semantic document types.'})
    receipt={'at':now(),'baseline_originals':sum(before['municipalities'].values()),'current_originals':sum(allcities.values()),
        'new_originals':len(new),'before_authorities':len(before['municipalities'])-int('National context' in before['municipalities']),
        'current_authorities':len(allcities)-int('National context' in allcities),
        'new_authorities':sorted(set(allcities)-set(before['municipalities'])),'authorities_with_additions':len(cities),
        'new_pages':sum(r['pages'] for r in new),'new_searchable_pages':sum(r['text_pages'] for r in new),
        'scope_statuses':dict(scope_counts),'retrieval_statuses':dict(statuses),'formats':dict(formats),
        'new_originals_with_protocol_catalog_date_by_year':dict(sorted(protocol_years.items())),
        'discovery_routes':dict(routes),
        'route_count_meaning':'Acquisition catalog routes, not independently validated document types. A direct official link may also be a protocol.',
        'pdf_reader_exit_states':dict(reader_exits),'largest_sampled_reader_rss_bytes':peak_reader_bytes,
        'all_prior_source_identities_unchanged':True,'queue':dict(c.execute("select status,count(*) from download_queue where collection='expansion_2023' group by status")),
        'facebook_access':dict(c.execute('select access_status,count(*) from social_sources group by access_status')),
        'facebook_visible_post_captures':sum(json.loads(r['metadata_json']).get('source_capture_type')=='public_browser_visible_post_body' for r in new),
        'website_changed':False,'new_verified_decisions':0,'new_verified_semantic_links':0,
        'limits':['Bounded discovery across 69 authorities, not exhaustive national or per-authority coverage.',
            'Catalog dates remain unvalidated. Use expansion_in_scope_documents to exclude unknown/older catalog leads from this expansion scope.',
            'Originals with date conflicts remain preserved in the broader raw corpus; they are not counted as in-scope catalog leads.',
            'Image-only and partial text need source reading/OCR before semantic use.',
            'Facebook caption capture is limited; inaccessible videos/posts and social comments are not indexed.']}
    c.execute('insert or replace into corpus_metadata values(?,?)',('expansion_2023',json.dumps(receipt,ensure_ascii=False)))
    dump(OUT/'facebook-final.json',{'at':now(),'sources':[dict(r) for r in c.execute('select * from social_sources order by municipality,url')],
        'policy':'Links found on municipal websites are discovery provenance, not proof of account ownership. Only public_post_body_captured rows contain inspected public caption text; no private content, comments or video transcription is indexed.'})
    c.commit();c.close();dump(OUT/'summary.json',receipt)
    print(json.dumps(receipt,ensure_ascii=False,indent=2),flush=True)

if __name__=='__main__':main()
