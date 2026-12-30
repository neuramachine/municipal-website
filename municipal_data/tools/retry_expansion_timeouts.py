"""One repair pass for timeouts and TLS incompatibility after the main queue."""
import json
from corpus import connect,dump,now
from expand_2023 import OUT


def main():
    receipt=OUT/'connection-retries.json'
    if receipt.exists():
        raise RuntimeError('The one retry allowance is already recorded; resume its pending queue instead.')
    c=connect()
    assert not c.execute("select 1 from download_queue where status in ('pending','resolve_source') limit 1").fetchone()
    rows=[dict(r) for r in c.execute("select * from download_queue where collection='expansion_2023' and status='download_failed' and (error like '%timed out%' or error like '%TLSV1_ALERT_PROTOCOL_VERSION%')")]
    # Save the failed states before changing queue status. The original failure
    # also remains in the acquisition log and each candidate's catalog metadata.
    dump(receipt,{'at':now(),'attempt_limit':1,'timeout_seconds':60,'previous_states':rows,
        'policy':'One final attempt for timeouts and observed TLS incompatibility. Current OpenSSL fetched original PDF bytes from all four affected publisher hosts. No certificate verification disabled; denial, missing links and invalid document responses are not retried.'})
    for row in rows:
        meta=json.loads(row['catalog_json'])
        assert not meta.get('slow_retry_previous_state') and not meta.get('transport_repair_previous_state')
        meta.update(retry_slow_response_once=True,retry_attempt_limit=1)
        previous={key:row[key] for key in ['status','error','attempts','checked_at']}
        if 'TLSV1_ALERT_PROTOCOL_VERSION' in row['error']:
            meta['transport_python']='/opt/homebrew/bin/python3'
            meta['transport_repair_previous_state']=previous
        else:meta['slow_retry_previous_state']=previous
        c.execute("update download_queue set status='pending',catalog_json=? where url=?",(json.dumps(meta,ensure_ascii=False),row['url']))
    c.commit();c.close();print(json.dumps({'repair_candidates_requeued':len(rows)}),flush=True)


if __name__=='__main__':main()
