"""Explain existing graph evidence without adding new factual inferences."""
import json
from urllib.parse import urlencode

LABELS = {
    'resident_geography_source':'Source used to answer the resident question',
    'resident_geography_map_feature':'Place or area included in the map comparison',
    'resident_geography_decision':'Council decision with a documented connection to the question',
    'resident_geography_related_question':'Related question with a geographic comparison',
    'resident_geography_survey_criterion':'Renter preference reported in the national survey',
    'recorded_in':'Original document for this decision',
    'reviewed_context_contains_record':'Decision included in this research story',
    'supports_research_finding':'Evidence supporting this research finding',
    'reports_financial_observation':'Financial figure reported in the source',
    'approves_funding_item':'Funding approved by the council',
    'reports_approved_budget':'Approved budget, not actual spending',
    'reports_historical_execution':'Later report of earlier financial results',
    'budgets_services_and_debt':'Planned spending on services and debt',
    'mentions_parcel_reference':'Parcel explicitly named in the document',
    'references_plan':'Plan explicitly named in the document',
    'has_published_geometry_version':'Saved official boundary for this place or plan',
    'geometry_published_in':'Official source of this boundary',
    'published_full_boundaries_overlap':'The two saved boundaries overlap',
    'current_parcel_intersections_only':'Current boundaries overlap; historical boundary unknown',
    'representative_point_inside_plan':'Reference point falls inside the plan boundary',
    'has_current_spatial_plan_context':'Plan near this location in the saved map data',
    'has_reviewed_geographic_context':'Location supported by reviewed map evidence',
    'has_official_map_record':'Matching record in the official map source',
    'same_official_stop_code':'Same published public-transport stop code',
    'same_fiscal_metric_different_reported_value':'Different reported values for the same financial measure',
    'same_fiscal_metric_same_reported_value':'Matching reported values for the same financial measure',
    'same_council_financial_reports':'Financial reports from the same council',
    'same_document_explicit_responsibility':'Responsibility assigned in the same document',
    'same_committee_session_only':'Discussed at the same meeting',
    'distinct_funding_items_in_one_meeting':'Separate funding approvals at one meeting',
    'sports_funding_and_operations_with_unresolved_facility_identity':'Sports funding and operation; same facility not established',
    'same_source_scoped_plan_reference':'Same plan reference in the reviewed passages',
    'original_budget_and_later_reported_execution':'Original budget compared with a later execution report',
    'same_authority_annual_budget_comparison':'Council budgets for different years',
    'actual_and_price_adjusted_comparison_are_distinct':'Actual figures compared with price-adjusted figures',
    'same_planned_internal_fund_transfer':'Two references to one planned internal transfer',
    'unreviewed_text_mention':'Search match awaiting source review',
    'references_exact_plan_identifier':'The decision names this exact plan',
    'reports_measurement':'Measurement reported for this place and date',
    'records_followup_commitment':'Follow-up promised in this document',
    'references_planning_application':'Planning application named in the document',
    'reports_contract_increase':'Increase approved for this contract',
    'reports_claim_amount':'Amount requested in a compensation claim',
}

def parsed(value):
    if isinstance(value,str):
        try:return json.loads(value)
        except ValueError:return value
    return value

def label(predicate):
    return LABELS.get(predicate,predicate.replace('_',' ').capitalize())

def strings(value):
    if isinstance(value,str):return [value] if value.strip() else []
    if isinstance(value,list):return [v for item in value for v in strings(item)]
    return []

def explain(c,item,family):
    """Use stored accepted statements and limits; never initial guesses."""
    sid=item.get('subject_id') or item.get('document_id')
    oid=item.get('object_id') or item.get('entity_id')
    def node(ident):
        r=c.execute('SELECT label,properties_json FROM entities WHERE id=?',(ident,)).fetchone()
        return (r['label'],parsed(r['properties_json']) or {}) if r else (ident,{})
    source,sp=node(sid);target,tp=node(oid)
    predicate=item.get('predicate','unreviewed_text_mention')
    contextual = sp.get('source_role') == 'supporting_context_not_decision' or tp.get('source_role') == 'supporting_context_not_decision'
    relation_title = label(predicate)
    if contextual and predicate == 'recorded_in':
        relation_title = 'Original source for this supporting context'
    elif contextual and predicate == 'reviewed_context_contains_record':
        relation_title = 'Supporting context included in this research story'
    props=parsed(item.get('properties_json')) or {}
    final=parsed(item.get('final_json')) or {}
    judgment=final.get('independent_validation_label') or final.get('independent_label') or {}
    if not isinstance(judgment,dict):judgment={}
    reviewed=(family=='legacy' and item.get('final_label')=='source_supported') or (family=='integration' and item.get('status')=='confirmed' and bool(item.get('independent_json')) and bool(item.get('final_json')))
    statements=strings(props.get('statement_he')) or strings(props.get('statement')) or strings(judgment.get('judgment')) or strings(judgment.get('reason'))
    if not reviewed:
        statements=['This is a text match or an unresolved candidate. A shared word does not establish the identity of a person, place or project.']
    elif not statements:
        statements=[f'{source} → {target}. {relation_title}.']
    limits=[]
    if contextual:
        limits.append('This node comes from a supporting document. It is not counted as a municipal protocol decision.')
    for record in [props,final,judgment]:
        for key in ['limit_he','limits','uncertainties','uncertainty','rejected_inferences']:
            limits.extend(strings(record.get(key)))
    payload=parsed((item.get('evidence') or {}).get('payload_json')) or {}
    if isinstance(payload,dict):limits.extend(strings(payload.get('limits')))
    refs=payload.get('sources',[]) if isinstance(payload,dict) else []
    # Evidence shared by a story can cover several documents. A recorded-in
    # edge must show its own document, not imply every story source supports it.
    if predicate=='recorded_in':refs=[r for r in refs if r.get('source_id')==oid]
    elif props.get('source_document_ids'):
        # A pair cites its reviewed support, including an explicitly required
        # third document. Story membership alone never supplies evidence.
        refs=[r for r in refs if r.get('source_id') in props['source_document_ids']]
    elif props.get('source_field') and tp.get('source_id') and any(r.get('source_id')==tp['source_id'] for r in refs):
        refs=[r for r in refs if r.get('source_id')==tp['source_id']]
    refs=list(refs)
    if item.get('source'):
        r=item['source'];refs.append({'source_id':r['id'],'url':r.get('source_url'),'publisher':r.get('publisher'),
            'discovery_provider':r.get('discovery_provider'),'locator':item.get('locator'),'retrieved_at':r.get('retrieved_at')})
    sources=[];seen=set()
    for ref in refs:
        identifier=ref.get('source_id');pages=props.get('source_document_pages',{}).get(identifier,ref.get('pages') or props.get('pages') or [])
        key=(identifier,ref.get('url'),tuple(pages))
        if key in seen:continue
        seen.add(key)
        title=node(identifier)[0] if identifier else ref.get('title') or ref.get('publisher') or 'Original source'
        saved=ref.get('copy_url')
        if not saved and identifier and ref.get('stored_original',True):
            saved='/api/source?'+urlencode({'id':identifier})+('#page='+str(pages[0]) if pages else '')
        sources.append({'title':title,'source_id':identifier,'pages':pages,'url':ref.get('url'),
            'saved_url':saved,
            'publisher':ref.get('publisher'),'found_through':ref.get('discovery_provider'),'locator':ref.get('locator'),
            'sha256':ref.get('sha256'),'retrieved_at':ref.get('retrieved_at')})
    periods=[]
    for title,p in [(source,sp),(target,tp)]:
        if p.get('date'):periods.append({'item':title,'value':p['date'],'role':p.get('date_role','Date as recorded')})
        if p.get('period') is not None:periods.append({'item':title,'value':p['period'],'role':p.get('role','Reporting period')})
    return {'title':props.get('label_he') or relation_title,'from_title':source,'to_title':target,'why':statements,
        'limits':list(dict.fromkeys(limits)) or ['The connection supports only the stated relationship. It does not by itself prove payment, implementation, ownership, causation or wrongdoing.'],
        'sources':sources,'periods':periods,'review_status':'Independent Codex source review; human review not performed' if reviewed else 'Not accepted as a finding',
        'read_only_projection':True}
