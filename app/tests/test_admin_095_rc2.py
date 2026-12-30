import copy,json,pathlib,tempfile,threading,unittest,urllib.request,urllib.error,base64
from http.server import ThreadingHTTPServer
from unittest.mock import patch
from scanner import App,ROOT,handler,validate
from receiver_ranges import active_receiver,protocols_for_interval
from receiver_setup import parse_bands
from admin_config import receiver_candidate,authorization_candidate,authorization_revision,AuthorizationConflict
from digital import validate_digital,authorized_match
from auto_digital import validate_auto,scoped_protocols
from fm_discovery import validate_fm_auto

def setup():
    c=json.loads((ROOT/'config.json').read_text());r=c['receivers'][0]
    r['ranges']=[dict(start_hz=144000000,stop_hz=174000000,protocols=['fm','dmr']),dict(start_hz=370000000,stop_hz=380000000,protocols=['tetra'])]
    r['protocols']=['fm','dmr','tetra'];r.pop('start_hz');r.pop('stop_hz')
    c['receivers']=[r]
    c['digital_authorized']=[dict(hz=146520000,mode='dmr'),dict(hz=371000000,mode='tetra')];c['digital_enabled']=True
    c['authorized_fm_hz']=[146100000]
    c['automatic_fm_scopes']=[dict(receiver=1,start_hz=145000000,stop_hz=147000000)]
    c['automatic_digital_scopes']=[dict(receiver=1,start_hz=145000000,stop_hz=147000000,protocols=['dmr'])]
    return c

class AdminTests(unittest.TestCase):
    def test_mixed_delimiters_and_decimal_comma(self):
        self.assertEqual(parse_bands('144-174,370-380;390-400\n450-470'),parse_bands('144-174;370-380;390-400;450-470'))
        self.assertEqual(parse_bands('146,100-146,520, 370-380')[0],dict(start_hz=146100000,stop_hz=146520000))
        self.assertEqual(parse_bands('146,100 - 146.520; 370 - 380')[0],dict(start_hz=146100000,stop_hz=146520000))
    def test_band_protocol_isolation(self):
        c=setup();r=c['receivers'][0];validate(c)
        self.assertEqual(protocols_for_interval(r,370100000),{'tetra'})
        self.assertEqual(active_receiver(r,144000000,174000000)['protocols'],['fm','dmr'])
        self.assertEqual(active_receiver(r,370000000,380000000)['protocols'],['tetra'])
        c['digital_authorized'][1]['mode']='dmr'
        self.assertIsNone(authorized_match(c,r,371000000))
        with self.assertRaisesRegex(ValueError,'371 MHz'):validate_digital(c)
        c['automatic_digital_scopes'][0]['protocols']=['tetra']
        with self.assertRaises(ValueError):validate_auto(c)
        c['automatic_fm_scopes'][0].update(start_hz=370000000,stop_hz=371000000)
        with self.assertRaises(ValueError):validate_fm_auto(c)
    def test_conflicts_preview_and_exact_confirmation(self):
        c=setup();before=copy.deepcopy(c)
        req=dict(action='bands',id=1,ranges=[dict(start_hz=370000000,stop_hz=380000000,protocols=['tetra'])])
        with self.assertRaises(AuthorizationConflict) as e:receiver_candidate(c,req)
        self.assertEqual(c,before)
        self.assertEqual({a['key'] for a in e.exception.conflicts},{'authorized_fm_hz','digital_authorized','automatic_fm_scopes','automatic_digital_scopes'})
        self.assertIn('146.52 MHz',str(e.exception))
        candidate=receiver_candidate(c,dict(req,confirm_conflicts=e.exception.token));validate(candidate)
        self.assertEqual(candidate['digital_authorized'],[dict(hz=371000000,mode='tetra')])
        self.assertTrue(candidate['digital_enabled']);self.assertFalse(candidate['recording_enabled'])
        self.assertEqual(candidate['authorized_fm_hz'],[])
        c['authorized_fm_hz'].append(146200000)
        with self.assertRaises(AuthorizationConflict):receiver_candidate(c,dict(req,confirm_conflicts=e.exception.token))
    def test_conflict_preserves_other_receiver_coverage(self):
        c=setup()
        c['receivers'].append(dict(c['receivers'][0],id=2,serial='other'))
        req=dict(action='remove_receiver',id=1)
        with self.assertRaises(AuthorizationConflict) as e:receiver_candidate(c,req)
        self.assertEqual({a['key'] for a in e.exception.conflicts},{'automatic_fm_scopes','automatic_digital_scopes'})
        candidate=receiver_candidate(c,dict(req,confirm_conflicts=e.exception.token));validate(candidate)
        self.assertEqual(candidate['digital_authorized'],c['digital_authorized'])
        self.assertEqual(candidate['authorized_fm_hz'],c['authorized_fm_hz'])
    def test_add_requires_unique_attached_serial_and_preserves_ids(self):
        c=setup();r=c['receivers'][0];req=dict(action='add_receiver',serial='new',ranges=parse_bands('450-470'))
        devices=[dict(serial='new',model='Blog V4')]
        for d in ([],devices+devices):
            with self.assertRaises(ValueError):receiver_candidate(c,req,d)
        candidate=receiver_candidate(c,req,devices,next_id=8);validate(candidate)
        self.assertEqual(candidate['receivers'][1]['id'],8)
        self.assertEqual(candidate['digital_authorized'],c['digital_authorized'])
        with self.assertRaises(ValueError):receiver_candidate(candidate,req,devices)
        candidate=receiver_candidate(candidate,dict(action='remove_receiver',id=8),next_id=8)
        self.assertEqual(receiver_candidate(candidate,req,devices)['receivers'][1]['id'],9)
    def test_authorization_validation_opt_in_and_stale(self):
        c=setup();req={k:copy.deepcopy(c[k]) for k in ('authorized_fm_hz','digital_authorized','automatic_fm_scopes','automatic_digital_scopes','recording_enabled','digital_enabled','automatic_fm_enabled','automatic_digital_enabled')}
        req.update(revision=authorization_revision(c),confirm_authorized=True)
        self.assertEqual(authorization_candidate(c,req),c)
        with self.assertRaises(ValueError):authorization_candidate(c,dict(req,confirm_authorized=False))
        with self.assertRaises(ValueError):authorization_candidate(c,dict(req,revision='old'))
        with self.assertRaises(ValueError):authorization_candidate(c,dict(req,digital_authorized=[dict(hz=371000000,mode='dmr')]))
        with self.assertRaises(ValueError):authorization_candidate(c,dict(req,recording_enabled=True,authorized_fm_hz=[]))
    def test_persist_failure_is_atomic(self):
        c=setup()
        with tempfile.TemporaryDirectory() as tmp:
            app=App(c,pathlib.Path(tmp),True);candidate=dict(c,receivers=[])
            old=copy.deepcopy(app.cfg)
            with patch.object(app,'saveconfig',side_effect=OSError('disk')):
                with self.assertRaises(ValueError):app.apply_candidate(candidate,True)
            self.assertEqual(app.cfg,old);self.assertFalse(app.restart_requested);self.assertFalse(app.stop.is_set())
    def test_http_conflicts_and_topology_restart(self):
        c=setup();devices=[dict(serial='new',model='Blog V4',usb_path='1-2')]
        with tempfile.TemporaryDirectory() as tmp,patch('scanner.inventory',return_value=devices):
            app=App(c,pathlib.Path(tmp),True);event=threading.Event()
            server=ThreadingHTTPServer(('127.0.0.1',0),handler(app,'secret',on_restart=event.set))
            t=threading.Thread(target=server.serve_forever,daemon=True);t.start()
            def req(path,body=None,auth=True):
                headers={'Authorization':'Basic '+base64.b64encode(b'admin:secret').decode()} if auth else {}
                if body is not None:headers['Content-Type']='application/json'
                with urllib.request.urlopen(urllib.request.Request(f'http://127.0.0.1:{server.server_port}'+path,None if body is None else json.dumps(body).encode(),headers),timeout=5) as res:return json.load(res)
            try:
                with self.assertRaises(urllib.error.HTTPError) as denied:req('/api/devices',auth=False)
                self.assertEqual(denied.exception.code,401);denied.exception.close()
                self.assertTrue(req('/api/devices')[0]['unique'])
                action=dict(action='bands',id=1,ranges=parse_bands('370-380'))
                with self.assertRaises(urllib.error.HTTPError) as exc:req('/api/action',action)
                with exc.exception as response:info=json.load(response)
                self.assertIn('confirm_conflicts',info)
                self.assertIn('146.52 MHz',info['error'])
                self.assertFalse((app.base/'config.json').exists())
                result=req('/api/action',dict(action,confirm_conflicts=info['confirm_conflicts']))
                self.assertFalse(result['restart'])
                result=req('/api/action',dict(action='add_receiver',serial='new',ranges=parse_bands('450-470')))
                self.assertTrue(result['restart']);self.assertTrue(event.wait(3))
                self.assertTrue(app.restart_requested)
                self.assertEqual(len(json.loads((app.base/'config.json').read_text())['receivers']),2)
            finally:server.shutdown();server.server_close();t.join(3)
