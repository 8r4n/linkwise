#!/usr/bin/env python3
"""Observer boundary tests using a local fake MCP executable; no radio/rigctld."""
import contextlib
import datetime as dt
import hashlib
import io
import json
import os
from pathlib import Path
import tempfile
import unittest
from unittest.mock import patch

import observe


class TimestampTests(unittest.TestCase):
    def test_real_chrono_nanoseconds_preserve_raw_and_truncate_down(self):
        raw = '2026-12-13T23:20:30.267824484+00:00'
        value = observe.parse_rfc3339(raw)
        self.assertEqual(value, dt.datetime(2026, 12, 13, 23, 20, 30, 267824, tzinfo=dt.timezone.utc))
        envelope = {'status':'ok', 'observed_at_utc':raw,
                    'data':{'observed_at_utc':raw, 'frequency_hz':15000000}}
        before = json.dumps(envelope, sort_keys=True)
        ended = dt.datetime(2026, 12, 13, 23, 20, 30, 267825, tzinfo=dt.timezone.utc)
        result = observe.envelope_assessment(envelope, ended, 5)
        self.assertTrue(result['valid_for_use'])
        self.assertEqual(result['response_age_ms'],0.001)
        self.assertEqual(json.dumps(envelope, sort_keys=True),before)

    def test_z_and_numeric_offsets_describe_same_instant(self):
        expected = observe.parse_rfc3339('2026-12-13T23:20:30.267824484Z')
        for value in ('2026-12-14T00:50:30.267824484+01:30',
                      '2026-12-13T18:20:30.267824484-05:00',
                      '2026-12-13t23:20:30.267824484z'):
            with self.subTest(value=value):
                self.assertEqual(observe.parse_rfc3339(value),expected)

    def test_short_fractions_are_padded_and_never_rounded(self):
        for fraction, micros in (('1',100000),('123',123000),('123456',123456),
                                 ('123456999',123456),('999999999',999999)):
            with self.subTest(fraction=fraction):
                value = observe.parse_rfc3339('2026-12-13T23:20:30.'+fraction+'Z')
                self.assertEqual(value.microsecond,micros)
                self.assertEqual(value.second,30)

    def test_malformed_or_naive_timestamps_are_unknown(self):
        ended = dt.datetime(2026,12,13,23,20,30,tzinfo=dt.timezone.utc)
        invalid = (None,123,'2026-12-13T23:20:30','2026-12-13 23:20:30Z',
                   '2026-12-13T23:20:30.Z','2026-12-13T23:20:30,1Z',
                   '2026-12-13T23:20:30Zjunk','2026-12-13T23:20:30+24:00',
                   '2026-12-13T23:20:30+00:60','2026-02-30T23:20:30Z',
                   '2026-12-13T24:20:30Z','2026-12-13T23:20:60Z')
        for value in invalid:
            with self.subTest(value=value):
                with self.assertRaises(ValueError):
                    observe.parse_rfc3339(value)
                result = observe.envelope_assessment({'status':'ok','data':{},
                                                     'observed_at_utc':value},ended,5)
                self.assertFalse(result['valid_for_use'])
                self.assertEqual(result['reason'],'missing_or_invalid_timestamp')
                self.assertIsNone(result['usable_values'])

    def test_stale_and_future_edges_are_inclusive_only_at_the_limit(self):
        ended = dt.datetime(2026,12,13,23,20,30,267824,tzinfo=dt.timezone.utc)
        cases = (('2026-12-13T23:20:25.267824000Z',True),
                 ('2026-12-13T23:20:25.267823999Z',False),
                 ('2026-12-13T23:20:32.267824000Z',True),
                 ('2026-12-13T23:20:32.267825000Z',False))
        for value, valid in cases:
            with self.subTest(value=value):
                result = observe.envelope_assessment({'status':'ok','data':{},
                                                     'observed_at_utc':value},ended,5)
                self.assertEqual(result['valid_for_use'],valid)
                if not valid:
                    self.assertEqual(result['reason'],'stale_or_future_response')
                    self.assertIsNone(result['usable_values'])


FAKE = r'''#!/usr/bin/env python3
import datetime, json, os, sys
if '--version' in sys.argv:
    print('linkwise fake MCP fixture'); sys.exit(0)
scenario = os.environ.get('OBSERVE_FIXTURE_SCENARIO', 'normal')
count = 0
def stamp():
    return datetime.datetime.now(datetime.timezone.utc).isoformat()
def envelope(data=None,status='ok'):
    return {'status':status,'data':data,'observed_at_utc':stamp(),'errors':[]}
controls=[{'control_id':key,'readable':key!='vfo','supported':key!='vfo',
           'writable':scenario=='writable'} for key in
          ['frequency_hz','mode','vfo','rf_power_fraction','ptt']]
if scenario=='extended':
    controls.extend([dict(control_id='level:AF',readable=True,supported=True,writable=False),
                     dict(control_id='rit_hz',readable=False,supported=False,writable=False)])
for line in sys.stdin:
    request=json.loads(line)
    with open(os.environ['OBSERVE_FIXTURE_REQUESTS'],'a') as log:
        log.write(json.dumps(request)+'\n')
    if 'id' not in request: continue
    method=request['method']
    if method=='initialize': result={'protocolVersion':'2025-06-18','capabilities':{'tools':{}},'serverInfo':{'name':'fixture','version':'1'}}
    elif method=='tools/list':
        names=['radio_get_state','radio_get_capabilities','radio_get_controls','radio_get_control','radio_get_ptt_state','radio_set_control','radio_ptt_request']
        if scenario=='catalog_missing': names.remove('radio_get_controls')
        result={'tools':[{'name':name} for name in names]}
    else:
        name=request['params']['name']
        if name=='radio_get_controls':
            if scenario=='catalog_disconnect': sys.exit(0)
            api=envelope(controls)
            if scenario=='catalog_stale': api['observed_at_utc']=(datetime.datetime.now(datetime.timezone.utc)-datetime.timedelta(seconds=60)).isoformat()
            elif scenario=='catalog_unavailable': api=envelope(status='unavailable')
            elif scenario=='catalog_bad_shape': api=envelope({'controls':controls})
            elif scenario=='catalog_bad_descriptor': api=envelope([None])
        elif name=='radio_get_capabilities': api=envelope({'backend_dump':'Fixture only; no hardware','controls':controls})
        elif name=='radio_get_control': api=envelope({'type':'number','value':1})
        elif name=='radio_get_ptt_state':
            if scenario=='ptt_disconnect': sys.exit(0)
            api=envelope(status='unsupported')
            if scenario=='ptt_unavailable': api=envelope(status='unavailable')
            elif scenario in ('structured','wrong_code'):
                api=envelope(status='unavailable')
                api.update(error_code='readback_unavailable', errors=['changed wording'],
                           hamlib_status=-11 if scenario=='structured' else -110)
            elif scenario in ('ptt_minus_11','ptt_other_error'):
                api=envelope(status='failed')
                api['errors']=['invalid radio response: t: RPRT '+('-11' if scenario=='ptt_minus_11' else '-110')]
            elif scenario=='ptt_stale':
                api=envelope({'observed_state':False})
                api['observed_at_utc']=(datetime.datetime.now(datetime.timezone.utc)-datetime.timedelta(seconds=60)).isoformat()
        elif name=='radio_get_state':
            count+=1
            if scenario=='disconnect' and count==2: sys.exit(0)
            observed=stamp()
            if scenario=='stale': observed=(datetime.datetime.now(datetime.timezone.utc)-datetime.timedelta(seconds=60)).isoformat()
            data={'frequency_hz':7100000,'mode':'LSB','observed_at_utc':observed,'field_errors':{}}
            api=envelope(data)
            if scenario=='unavailable' or (scenario=='then_unavailable' and count==2): api=envelope(status='unavailable')
        else:
            raise RuntimeError('Unexpected tool')
        result={'content':[{'type':'text','text':json.dumps(api)}]}
    print(json.dumps({'jsonrpc':'2.0','id':request['id'],'result':result}),flush=True)
'''


class ObserverTests(unittest.TestCase):
    def collect(self, scenario='normal', samples=2, options=()):
        temporary = tempfile.TemporaryDirectory()
        self.addCleanup(temporary.cleanup)
        root = Path(temporary.name)
        binary = root/'fake-mcp'
        binary.write_text(FAKE)
        binary.chmod(0o700)
        metadata = root/'metadata.json'
        metadata.write_text(json.dumps({'evidence_kind':'fixture'}))
        args = observe.parser().parse_args([
            '--mode','fixture','--linkwise',str(binary),
            '--expected-sha256',hashlib.sha256(binary.read_bytes()).hexdigest(),
            '--metadata',str(metadata),'--output',str(root/'result'),
            '--samples',str(samples),'--interval-seconds','0',
            '--timeout-seconds','2',*options])
        requests = root/'requests.jsonl'
        with patch.dict(os.environ, {'OBSERVE_FIXTURE_SCENARIO':scenario,
                'OBSERVE_FIXTURE_REQUESTS':str(requests),
                'LINKWISE_RADIO_WRITES':'true','LINKWISE_OLM_CONFIG':'untrusted.json',
                'LINKWISE_ENABLED_HAMLIB_CONTROLS':'TUNER,frequency_hz'}):
            with contextlib.redirect_stdout(io.StringIO()):
                report = observe.run(args)
        calls = [json.loads(line) for line in requests.read_text().splitlines()]
        return report, calls

    def test_all_controls_includes_catalog_once_and_skips_unreadable(self):
        report,calls=self.collect('extended', options=('--all-controls','--extra-control','mode'))
        ids=[c['params']['arguments']['control_id'] for c in calls
             if c.get('params',{}).get('name')=='radio_get_control']
        self.assertCountEqual(ids,['frequency_hz','mode','rf_power_fraction','ptt','level:AF'])
        self.assertEqual([i['control_id'] for i in report['control_inventory']],
                         list(observe.TARGETS)+['level:AF','rit_hz'])
        default,_=self.collect('extended')
        self.assertEqual(len(default['control_inventory']),len(observe.TARGETS))

    def test_only_read_tools_and_forced_environment(self):
        report,calls=self.collect()
        self.assertEqual(report['observer_sha256'],
                         hashlib.sha256(Path(observe.__file__).read_bytes()).hexdigest())
        names={value['params']['name'] for value in calls if value['method']=='tools/call'}
        self.assertLessEqual(names,observe.READ_TOOLS)
        self.assertNotIn('radio_set_control',names)
        self.assertNotIn('radio_ptt_request',names)
        self.assertEqual(report['forced_environment'],{
            'LINKWISE_RADIO_BACKEND':'rigctld','LINKWISE_RIGCTLD_ADDR':'127.0.0.1:4532',
            'LINKWISE_RADIO_WRITES':'false','LINKWISE_ENABLED_HAMLIB_CONTROLS':''})
        self.assertFalse(report['channel_clear_allowed'])
        self.assertIsNotNone(report['latest_usable_state'])

    def test_unsupported_control_is_not_queried(self):
        report,calls=self.collect()
        vfo=next(value for value in report['control_inventory'] if value['control_id']=='vfo')
        self.assertEqual(vfo['status'],'unsupported_or_unreadable')
        self.assertFalse(vfo['read_attempted'])
        self.assertFalse(any(value.get('params',{}).get('arguments',{}).get('control_id')=='vfo' for value in calls))
        self.assertFalse(report['ptt_observation']['assessment']['valid_for_use'])

    def test_failed_catalog_is_unknown_inventory_without_control_queries(self):
        for scenario,reason in (
                ('catalog_stale','stale_or_future_response'),
                ('catalog_unavailable','unavailable'),
                ('catalog_missing','catalog_tool_unavailable'),
                ('catalog_bad_shape','catalog_shape_invalid'),
                ('catalog_bad_descriptor','catalog_descriptor_invalid')):
            with self.subTest(scenario=scenario):
                report,calls=self.collect(scenario)
                self.assertEqual(report['control_catalog_assessment'],{
                    'valid_for_inventory':False,'reason':reason})
                self.assertEqual(len(report['control_inventory']),len(observe.TARGETS))
                for item in report['control_inventory']:
                    self.assertEqual(item['status'],'inventory_unknown')
                    self.assertEqual(item['reason'],reason)
                    self.assertFalse(item['read_attempted'])
                self.assertFalse(any(value.get('params',{}).get('name')=='radio_get_control'
                                     for value in calls))
                # Independent valid state samples remain useful despite failed discovery.
                self.assertIsNotNone(report['latest_usable_state'])

    def test_catalog_transport_loss_keeps_complete_unknown_inventory(self):
        report,calls=self.collect('catalog_disconnect')
        self.assertEqual(report['control_catalog_assessment'],{
            'valid_for_inventory':False,'reason':'transport_failure'})
        self.assertEqual(len(report['control_inventory']),len(observe.TARGETS))
        self.assertTrue(all(item['status']=='inventory_unknown' and
                            not item['read_attempted'] for item in report['control_inventory']))
        self.assertEqual(report['samples'],[])
        self.assertIsNone(report['latest_usable_state'])
        self.assertFalse(any(value.get('params',{}).get('name')=='radio_get_control'
                             for value in calls))

    def test_final_ptt_route_limit_retains_other_valid_state_without_faking_ptt(self):
        for scenario,effect in (
                ('normal','ptt_readback_unsupported'),
                ('structured','ptt_readback_unavailable_rprt_minus_11'),
                ('ptt_minus_11','ptt_readback_unavailable_rprt_minus_11')):
            with self.subTest(scenario=scenario):
                report,unused=self.collect(scenario)
                self.assertIsNotNone(report['latest_usable_state'])
                self.assertFalse(report['ptt_observation']['assessment']['valid_for_use'])
                self.assertIsNone(report['ptt_observation']['assessment']['usable_values'])
                self.assertEqual(report['ptt_observation']['backend_health_effect'],effect)
                self.assertNotIn('terminal_error',report)
                self.assertFalse(report['channel_clear_allowed'])

    def test_final_ptt_backend_failure_invalidates_previous_state(self):
        for scenario,reason in (
                ('ptt_disconnect','transport_failure'),
                ('ptt_unavailable','unavailable'),
                ('wrong_code','unavailable'),
                ('ptt_stale','stale_or_future_response'),
                ('ptt_other_error','failed')):
            with self.subTest(scenario=scenario):
                report,calls=self.collect(scenario)
                self.assertTrue(report['samples'][-1]['assessment']['valid_for_use'])
                self.assertEqual(report['ptt_observation']['assessment']['reason'],reason)
                self.assertEqual(report['ptt_observation']['backend_health_effect'],
                                 'invalidate_latest_state')
                self.assertIsNone(report['latest_usable_state'])
                self.assertIn(reason,report['terminal_error'])
                self.assertFalse(report['channel_clear_allowed'])
                self.assertEqual(sum(value.get('params',{}).get('name')=='radio_get_ptt_state'
                                     for value in calls),1)

    def test_stale_response_never_becomes_latest_usable_state(self):
        report,unused=self.collect('stale')
        self.assertIsNone(report['latest_usable_state'])
        self.assertFalse(report['channel_clear_allowed'])
        for sample in report['samples']:
            self.assertEqual(sample['assessment']['reason'],'stale_or_future_response')
            self.assertGreater(sample['assessment']['response_age_ms'],5000)
            self.assertIsNone(sample['assessment']['usable_values'])

    def test_backend_failure_discards_previous_success(self):
        report,unused=self.collect('then_unavailable')
        self.assertTrue(report['samples'][0]['assessment']['valid_for_use'])
        self.assertEqual(report['samples'][1]['assessment']['reason'],'unavailable')
        self.assertIsNone(report['latest_usable_state'])
        self.assertFalse(report['channel_clear_allowed'])

    def test_disconnect_discards_previous_success_without_retry(self):
        report,calls=self.collect('disconnect')
        self.assertEqual(len(report['samples']),2)
        self.assertEqual(report['samples'][-1]['assessment']['reason'],'transport_failure')
        self.assertIsNone(report['latest_usable_state'])
        self.assertFalse(report['channel_clear_allowed'])
        state_calls=[value for value in calls if value.get('params',{}).get('name')=='radio_get_state']
        self.assertEqual(len(state_calls),2)

    def test_writable_advertisement_stops_before_state_observation(self):
        report,calls=self.collect('writable')
        self.assertIn('writable controls',report['terminal_error'])
        self.assertEqual(report['samples'],[])
        self.assertFalse(any(value.get('params',{}).get('name')=='radio_get_state' for value in calls))

    def test_write_tools_cannot_cross_client_boundary(self):
        for name in ('radio_set_control','radio_ptt_request','arbitrary'):
            with self.assertRaises(ValueError):
                observe.MCP.request(None,'tools/call',{'name':name})

    def test_remote_address_is_rejected(self):
        for value in ('192.0.2.1:4532','hamlib:4532','127.0.0.1:0'):
            with self.assertRaises(ValueError):
                observe.loopback_address(value)


if __name__=='__main__':
    unittest.main()
