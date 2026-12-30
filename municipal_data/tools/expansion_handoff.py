"""Refresh the integration contract after the separate corpus passes verification."""
import json
from corpus import ROOT, connect, dump, now
from expand_2023 import OUT, CITIES


def main():
    verified=json.loads((ROOT/'validation/database-checks.json').read_text())
    summary=json.loads((OUT/'summary.json').read_text())
    assert verified['status']=='passed'
    assert verified['consolidated_source_files']==summary['current_originals']
    integration_path=ROOT/'metadata/integration.json'
    integration=json.loads(integration_path.read_text())
    integration['tables'].update({
        'social_sources':'Municipal website outbound social links, public-caption captures and access gaps. Only public_post_body_captured rows supply inspected post text.',
        'corpus_source_reviews':'Bounded page-level source-reading checks. Read each review scope; not whole-document semantic validation.',
        'expansion_scope':'New originals only: unvalidated catalog year clues and explicit older/unknown date gaps.',
        'expansion_in_scope_documents':'New originals with 2023+ catalog clues or observed recent Facebook date labels. These clues are not verified publication dates.'})
    integration['coverage_summary']={key:verified[key] for key in [
        'consolidated_source_files','pages','searchable_pages','nonsearchable_pages',
        'new_semantic_decisions','new_semantic_links']}
    integration['coverage_summary'].update(authorities=summary['current_authorities'],
        expansion_originals=summary['new_originals'],baseline_originals=summary['baseline_originals'])
    integration['verified_at']=verified['at']
    review=str(OUT/'review/final.json')
    if review not in integration['source_review_files']:integration['source_review_files'].append(review)
    integration['expansion_source_check_scope']='Six selected pages independently reviewed by Codex: two usable for keyword retrieval, four missing text. No adjudication needed. No corpus-wide accuracy or human ground-truth claim.'
    integration['expansion_coverage']=str(OUT/'coverage.json')
    integration['expansion_summary']=str(OUT/'summary.json')
    integration['expansion_retrieval_check']=str(OUT/'retrieval-checks.json')
    integration['integration_limits']+= [item for item in [
        'Hebrew attached prefixes are not stemmed: כישורים does not match the source token וכישורים. See expansion retrieval-checks.json.',
        'Public Facebook captures preserve visible caption text and observed date labels. They omit media, image emoji and comments and do not establish historical completeness.',
        'Only the bounded source-review items have page-level review judgments. All other new semantic labels and decision relationships remain validation_not_run.'
    ] if item not in integration['integration_limits']]
    integration['expansion_refresh_commands']=[
        'Run expand_2023.py discover, queue, resolve in that order. Existing saved discovery is reused; a new discovery scope must be explicit.',
        'Run expand_download.py --workers 12 after checking resource availability. Repeat after resolution if new pending sources appeared during a pass.',
        'When every candidate is terminal, run finish_expansion.py, verify.py and expansion_handoff.py. Do not restart the separately owned website.',
        'Run bundle.py --baseline with the current expansion before.json to deliver only changed support outputs.']
    dump(integration_path,integration)
    scope_path=ROOT/'metadata/scope.json';scope=json.loads(scope_path.read_text())
    scope['approved_download_years']=[2023,2024,2025,2026]
    scope['approved_scope']='2023 onward; acquired through 2026-11-22. Documents about future budgets may have been published within this period.'
    scope['initial_priority_municipalities']=scope.pop('municipalities',scope.get('initial_priority_municipalities',[]))
    scope['expanded_authority_registry']=[{'municipality':city,'official_hosts':hosts} for _,city,_,hosts in CITIES]
    scope['download_year_handling']='Catalog dates and official link wording guide discovery. expansion_scope separates older and unknown date leads. This is not independently verified publication-date classification; prior local history stays preserved.'
    for value in ['public municipal web notices','public Facebook caption text']:
        if value not in scope['document_scope']:scope['document_scope'].append(value)
    dump(scope_path,scope)
    # Print actionable extraction gaps without changing their source evidence.
    c=connect();gaps=[]
    for row in c.execute("select id,municipality,source_path,metadata_json from documents where retrieval_status='index_failed' and json_extract(metadata_json,'$.acquisition_collection')='expansion_2023'"):
        item=dict(row);m=json.loads(item.pop('metadata_json'))
        item['reason']=m.get('processing_reason');item['readers']=m.get('isolated_pdf_readers');gaps.append(item)
    dump(OUT/'extraction-gaps.json',{'at':now(),'status':'partial','items':gaps,
        'next_step':'Read the preserved source or use separately validated OCR/recovery. No empty or incomplete extraction proves absence of content.'})
    c.close()
    print(json.dumps({'status':'handoff_updated','authorities':summary['current_authorities'],
        'originals':summary['current_originals'],'incomplete_extractions':len(gaps),
        'website_changed':False,'integration':str(integration_path)},ensure_ascii=False))


if __name__=='__main__':main()
