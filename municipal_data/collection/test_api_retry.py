"""Exercise the real callers with simulated HTTP replies and no wall-clock waits."""
import json
from email.utils import formatdate
import unittest
from unittest.mock import Mock, call, patch

import api_plan
import api_retry
import review_model
from batch_candidate import transport


def reply(status, raw=b'', **headers):
    response = Mock(status=status)
    response.read.return_value = raw if isinstance(raw, bytes) else json.dumps(raw).encode()
    response.getheader.side_effect = headers.get
    return response


class Retry(unittest.TestCase):
    def setUp(self):
        self.sleep = self.enterContext(patch('api_retry.time.sleep'))
        self.enterContext(patch('api_retry.random.random', return_value=0.25))
        self.key = 'sk-' + 'offline' * 3

    def test_403_then_429_then_success_keeps_bytes_id_and_one_receipt(self):
        connections = [Mock() for _ in range(3)]
        for conn, response in zip(connections, [
            reply(403, b'<html>Forbidden</html>'),
            reply(429, dict(error=dict(code='rate_limit_exceeded')), **{'retry-after':'7'}),
            reply(200, dict(id='resp_ok'), **{'x-request-id':'req_ok'}),
        ]):
            conn.getresponse.return_value = response
        with patch.object(transport, 'HTTPSConnection', side_effect=connections), self.assertLogs('api_retry') as log:
            result = transport.API(self.key).create_response('job_1','rid_1',{'model':'fixture'},'standard')
        self.assertEqual(result, ({'id':'resp_ok'}, 'req_ok'))
        self.assertEqual(self.sleep.call_args_list, [call(1.25),call(7)])
        self.assertNotIn(self.key, str(log.output))
        for conn in connections:
            conn.close.assert_called_once()
            self.assertEqual(conn.request.call_args, connections[0].request.call_args)
            self.assertEqual(conn.request.call_args.kwargs['headers']['X-Client-Request-Id'], 'job_1')

    def test_persistent_403_preserves_last_error_and_closes_each_connection(self):
        with patch.object(transport, 'HTTPSConnection') as connect:
            connect.return_value.getresponse.side_effect = [
                reply(403, **{'x-request-id':str(i)}) for i in range(3)]
            with self.assertRaises(transport.RemoteError) as exc:
                transport.API(self.key).submit('job_1','file_1')
            self.assertEqual((exc.exception.status, exc.exception.request_id), (403, '2'))
            self.assertEqual(connect.call_count, 3)
            self.assertEqual(connect.return_value.close.call_count, 3)
            self.assertEqual(self.sleep.call_count, 2)

    def test_refusals_or_uncertain_writes_are_not_replayed(self):
        for response in (reply(400), reply(401), reply(403, dict(error=dict(code='permission_denied'))),
                         reply(403, dict(usage=dict(input_tokens=1))), reply(403, b'{"id":"resp_'),
                         reply(403, **{'cf-mitigated':'challenge'}),
                         reply(403, **{'x-should-retry':'false'}), reply(429, **{'retry-after':'90'}),
                         reply(429, dict(error=dict(type='insufficient_quota'))), reply(503), TimeoutError()):
            with self.subTest(response=response), patch.object(transport, 'HTTPSConnection') as connect:
                connect.return_value.getresponse.side_effect = [response]
                with self.assertRaises((transport.RemoteError, TimeoutError)):
                    transport.API(self.key).create_response('job_1','rid_1',{},'standard')
                self.assertEqual(connect.call_count, 1)
        self.sleep.assert_not_called()

    def test_safe_model_lookup_can_retry_connection_loss_and_http_date(self):
        with patch.object(api_plan, 'HTTPSConnection') as connect, patch('api_retry.time.time', return_value=100):
            connect.return_value.getresponse.side_effect = [
                ConnectionResetError(), reply(503, **{'retry-after':formatdate(112, usegmt=True)}),
                reply(200, dict(data=[dict(id=api_plan.MODEL)]))]
            self.assertEqual(api_plan.project_models(self.key), [api_plan.MODEL])
        self.assertEqual(self.sleep.call_args_list, [call(1.25),call(12)])

    def test_plan_cutoff_checked_again_after_wait(self):
        spec = dict(grantUntil='', effort='low', model=api_plan.MODEL)
        with patch.object(api_plan, 'HTTPSConnection') as connect, patch.object(
                api_plan, 'cutoff_reached', side_effect=[False,True]):
            connect.return_value.getresponse.return_value = reply(403)
            with self.assertRaisesRegex(ValueError, 'cutoff'):
                api_plan.plan(spec, dict(registers=[]), self.key, self.fail)
            self.assertEqual(connect.call_count, 1)

    def test_review_bills_only_the_success_and_respects_pause(self):
        body = dict(model=api_plan.MODEL, reasoning=dict(effort='low'), input=[dict(content=[])])
        result = dict(model=api_plan.MODEL,status='completed',id='resp_done',
                      output=[dict(type='message',content=[dict(type='output_text',text='{}')])],
                      usage=dict(input_tokens=10,output_tokens=5))
        usage = Mock()
        with patch.object(review_model, 'HTTPSConnection') as connect:
            connect.return_value.getresponse.side_effect = [reply(403), reply(200,result), reply(403)]
            self.assertEqual(review_model.call(body,self.key,usage)[1]['response_id'],'resp_done')
            with api_retry.guard(Mock(side_effect=ValueError('paused'))), self.assertRaisesRegex(ValueError,'paused'):
                review_model.call(body,self.key,usage)
            self.assertEqual(connect.call_count,3)
        usage.assert_called_once_with(10,5)

    def test_signed_reconnect_belongs_to_one_turn(self):
        params = dict(threadId='th', turnId='turn', willRetry=True, error=dict(
            codexErrorInfo={'responseStreamDisconnected':{'httpStatusCode':403}}))
        self.assertTrue(api_retry.reconnect(params,'th','turn',0))
        self.assertFalse(api_retry.reconnect(params,'th','turn',5))
        for change in (dict(threadId='other'),dict(turnId='other'),dict(willRetry=False),
                       dict(error=params['error']|dict(additionalDetails='permission_denied'))):
            self.assertFalse(api_retry.reconnect(params|change,'th','turn',0))
