# -*- coding: utf-8 -*-
"""Skill离线回归：假响应、临时文件，不连接运行中的QMT。"""
import contextlib
import copy
import importlib.util
import io
import json
import os
from pathlib import Path
import sys
import tempfile
# 仅用于离线测试的公开模拟值，不包含真实凭据。
FIXTURE_VALUE = 'FAKE_TOKEN'

import unittest
from unittest import mock
from urllib.error import HTTPError, URLError
from urllib.parse import parse_qs, urlsplit
from http.client import IncompleteRead

SOURCE = Path(__file__).resolve().parents[1] / 'scripts' / 'qmt_bridge_client.py'
spec = importlib.util.spec_from_file_location('skill_data_client', SOURCE)
m = importlib.util.module_from_spec(spec)
spec.loader.exec_module(m)

HEALTH = dict(status='success', product='qmt_bridge_standard', api_version=1,
              capabilities=['market_data'], runtime_ready=True, rpc_ready=True,
              source_version='test.version', stream_id='test_stream')


def response(payload):
    return io.BytesIO(json.dumps(payload, ensure_ascii=False).encode('utf-8'))


def history(**changes):
    data = dict(status='success', stock_code='600000.SH', period='1d', fields=m.DEFAULT_FIELDS,
                dividend_type='none', fill_data=False, subscribe=False,
                data=[dict(time='20260105', close=10)])
    data.update(changes)
    return data


class ClientTests(unittest.TestCase):
    def setUp(self):
        self.env = mock.patch.dict(os.environ, {}, clear=True)
        self.env.start()
        self.addCleanup(self.env.stop)
        self.client = m.BridgeClient(token=FIXTURE_VALUE)
        self.client._opener = mock.Mock()

    def queue(self, *payloads):
        self.client._opener.open.side_effect = [response(p) for p in payloads]

    def test_defaults_and_environment_resolved_at_construction(self):
        self.assertEqual(self.client.base_url, 'http://127.0.0.1:1693')
        self.assertEqual(self.client.timeout, 75)
        with mock.patch.dict(os.environ, {'BIG_QMT_BRIDGE_BASE_URL':'http://127.0.0.1:45678', 'BIG_QMT_BRIDGE_TOKEN':'FAKE_ENV_TOKEN'}):
            self.assertEqual(m.BridgeClient().token, 'FAKE_ENV_TOKEN')
            self.assertEqual(m.BridgeClient().base_url, 'http://127.0.0.1:45678')

    def test_reject_unsafe_urls(self):
        for url in ('http://name:secret@localhost', 'http://localhost/?token=x', 'http://localhost/#x',
                    'http://localhost/path', 'file:///tmp/a', 'http://localhost:bad'):
            with self.subTest(url=url), self.assertRaises(ValueError):
                m.BridgeClient(url)

    def test_timeout_validation(self):
        for value in (0, 20, 60, float('nan'), float('inf')):
            with self.subTest(value=value), self.assertRaises(ValueError):
                m.BridgeClient(timeout=value)

    def test_product_and_api_reject_old_service(self):
        for change in ({'product':None}, {'api_version':5}, {'api_version':True}):
            self.queue(dict(HEALTH, **change))
            with self.assertRaises(m.BridgeError): self.client.get_tick('600000.SH')
        self.assertEqual(self.client._opener.open.call_count, 3)

    def test_all_readiness_gates_no_business_request(self):
        for change in ({'runtime_ready':False}, {'rpc_ready':False}, {'rpc_ready':None},
                       {'capabilities':None}, {'capabilities':{'market_data':False}}, {'capabilities':[]}):
            self.client._opener.open.reset_mock()
            self.queue(dict(HEALTH, **change))
            with self.assertRaises(m.BridgeError): self.client.get_market('600000.SH')
            self.assertEqual(self.client._opener.open.call_count,1)

    def test_health_can_diagnose_unready(self):
        self.queue(dict(HEALTH,rpc_ready=False))
        self.assertFalse(self.client.health()['rpc_ready'])

    def test_tick_and_market_raw_data_and_token(self):
        payload = dict(status='success',stock_code='600000.SH',data={'lastPrice':10,'name':' 中文 ', 'dividend_type':'none'})
        for method in (self.client.get_tick,self.client.get_market):
            self.queue(HEALTH,payload)
            self.assertEqual(method('600000.sh'),payload)
            req = self.client._opener.open.call_args.args[0]
            self.assertEqual(req.get_method(),'GET')
            self.assertEqual(req.get_header('X-qmt-bridge-token'),'FAKE_TOKEN')
            self.assertNotIn('FAKE_TOKEN',req.full_url)

    def test_empty_tick_or_wrong_code_rejected(self):
        for p in (dict(status='success',stock_code='600000.SH',data=None),
                  dict(status='success',stock_code='000001.SH',data={'lastPrice':10})):
            self.queue(HEALTH,p)
            with self.assertRaises(m.BridgeError): self.client.get_tick('600000.SH')

    def test_read_only_allowlist(self):
        for path in ('/trade/order','/assets','/submit_order','/health?x=1'):
            with self.assertRaises(ValueError): self.client._request(path)
        self.client._opener.open.assert_not_called()

    def test_history_explicit_parameters_and_preserve_none(self):
        self.queue(HEALTH,history(period='5m', fields=['close'], dividend_type='none',fill_data=True))
        result=self.client.get_history('600000.SH',period='5m',count=3,fields=['time','close'],
                                      fill_data=True,start_time='20260101',end_time='20260105')
        self.assertEqual(result['dividend_type'],'none')
        params=parse_qs(urlsplit(self.client._opener.open.call_args.args[0].full_url).query)
        for name,value in dict(fields='close',fill_data='true',subscribe='false',count='3',period='5m',start_time='20260101',end_time='20260105').items():
            self.assertEqual(params[name],[value])

    def test_invalid_history_arguments_before_network(self):
        for kwargs in ({'count':0},{'count':True},{'count':1.5},{'subscribe':True},
                       {'fill_data':'false'},{'expected_latest_date':'20260230'}):
            with self.subTest(kwargs=kwargs), self.assertRaises(ValueError):
                self.client.get_history('600000.SH',**kwargs)
        with self.assertRaises(ValueError): self.client.get_tick('600000')
        self.client._opener.open.assert_not_called()

    def test_metadata_mismatch_and_malformed_rows(self):
        for change in ({'period':'5m'},{'stock_code':'000001.SH'},{'fill_data':True},
                       {'subscribe':True},{'dividend_type':''},{'fields':[]},{'data':{}},{'data':[1]}):
            self.queue(HEALTH,history(**change))
            with self.subTest(change=change), self.assertRaises(m.BridgeError): self.client.get_history('600000.SH')

    def test_quality_empty_stale_and_unknown_dates(self):
        self.assertIn('empty_history',m.history_quality([])['warnings'][0])
        quality=m.history_quality([{'time':'20260105150000'},{'time':'20260105093000'}],'20260106')
        self.assertEqual(quality['first_time'],'20260105093000')
        self.assertIn('stale_history',quality['warnings'][0])
        self.assertFalse(quality['continuity_verified'])
        self.assertIn('unknown_time',m.history_quality([{'time':'unknown'}])['warnings'][0])
        self.assertEqual(m.history_quality([{'time':'20260105'}],'20260105')['warnings'],[])

    def test_batch_empty_and_stale_not_silent(self):
        self.queue(HEALTH,history(),HEALTH,history(stock_code='510300.SH',data=[]))
        rows,errors=self.client.get_many_history(['600000.SH','510300.SH'],expected_latest_date='20260106')
        self.assertEqual(len(rows),1)
        self.assertEqual(len(errors),2)
        self.assertEqual(rows[0]['stock_code'],'600000.SH')

    def test_batch_identity_not_overwritten_by_row(self):
        self.queue(HEALTH,history(data=[{'time':'20260105','stock_code':'spoof','period':'spoof'}]))
        rows,errors=self.client.get_many_history(['600000.SH','invalid'])
        self.assertEqual(rows[0]['stock_code'],'600000.SH')
        self.assertEqual(rows[0]['period'],'1d')
        self.assertEqual(len(errors),1)

    def test_business_status_and_json_rejected_without_body_leak(self):
        for body in (b'PRIVATE_PAGE', b'[]', b'{"status":"error","message":"FAKE_TOKEN"}',b'{"data":1}'):
            self.client._opener.open.side_effect=[io.BytesIO(body)]
            with self.assertRaises(m.BridgeError) as err: self.client.health()
            self.assertNotIn('PRIVATE_PAGE',str(err.exception))
            self.assertNotIn('FAKE_TOKEN',str(err.exception))

    def test_http_error_sanitizes_and_closes_body(self):
        body=response({'message':'FAKE_TOKEN denied'})
        err=HTTPError('http://fake',401,'denied',{},body)
        self.client._opener.open.side_effect=[response(HEALTH),err]
        with self.assertRaises(m.BridgeError) as caught: self.client.get_tick('600000.SH')
        self.assertNotIn('FAKE_TOKEN',str(caught.exception))
        self.assertTrue(body.closed)

    def test_disconnect_types_no_retry(self):
        for error in (URLError('FAKE_TOKEN'),ConnectionResetError(),IncompleteRead(b'partial')):
            self.client._opener.open.reset_mock()
            self.client._opener.open.side_effect=error
            with self.assertRaises(m.BridgeError) as caught:self.client.health()
            self.assertNotIn('FAKE_TOKEN',str(caught.exception))
            self.assertEqual(self.client._opener.open.call_count,1)

    def test_redirect_handler_installed(self):
        self.assertIsNone(m._NoRedirect().redirect_request(None,None,302,'',{},'http://other'))
        self.assertTrue(any(isinstance(x,m._NoRedirect) for x in m.BridgeClient()._opener.handlers))

    def test_csv_rejects_snapshot_before_truncating_file(self):
        with tempfile.TemporaryDirectory() as folder:
            path=Path(folder)/'out.csv';path.write_text('preserve')
            envelope=m._build_envelope(self.client,'tick',{},dict(status='success',data={'lastPrice':10}))
            with self.assertRaises(m.BridgeError): m._emit_result(envelope,'csv',str(path))
            self.assertEqual(path.read_text(),'preserve')

    def test_csv_sidecar_quality_and_no_token(self):
        with tempfile.TemporaryDirectory() as folder:
            p=Path(folder)/'out.csv'
            self.client.last_health=HEALTH
            payload=history();payload['quality']=m.history_quality(payload['data'])
            envelope=m._build_envelope(self.client,'history',{'fill_data':False},payload)
            m._emit_result(envelope,'csv',str(p))
            raw=Path(str(p)+'.meta.json').read_text(encoding='utf-8')
            side=json.loads(raw)
            self.assertEqual(side['meta']['source_version'],'test.version')
            self.assertEqual(side['summary']['quality']['last_time'],'20260105')
            self.assertNotIn('FAKE_TOKEN',raw)

    def run_main(self,args):
        with mock.patch.object(m,'BridgeClient',return_value=self.client),contextlib.redirect_stdout(io.StringIO()),contextlib.redirect_stderr(io.StringIO()):
            return m.main(args)

    def test_cli_empty_history_exit_two(self):
        self.queue(HEALTH,history(data=[]))
        self.assertEqual(self.run_main(['history','600000.SH']),2)

    def test_cli_partial_batch_and_full_failure(self):
        self.queue(HEALTH,history(),HEALTH,history(stock_code='510300.SH',data=[]))
        self.assertEqual(self.run_main(['batch-history','600000.SH','510300.SH']),2)
        self.queue(HEALTH,history(data=[]))
        self.assertEqual(self.run_main(['batch-history','600000.SH']),1)

    def test_cli_unready_health_nonzero(self):
        self.queue(dict(HEALTH,rpc_ready=False))
        self.assertEqual(self.run_main(['health']),1)

    def test_cli_bad_config_clean_error(self):
        stream=io.StringIO()
        with contextlib.redirect_stderr(stream):
            self.assertEqual(m.main(['--base-url','http://name:FAKE_TOKEN@localhost','health']),1)
        self.assertNotIn('FAKE_TOKEN',stream.getvalue())
        self.assertNotIn('Traceback',stream.getvalue())

    def test_cli_global_options_before_and_after(self):
        a=m.build_parser().parse_args(['--timeout','90','history','600000.SH','--format','csv','--fill-data','false'])
        self.assertEqual(a.timeout,90)
        self.assertEqual(a.format,'csv')
        self.assertEqual(a.fill_data,'false')


if __name__ == '__main__':
    unittest.main()
