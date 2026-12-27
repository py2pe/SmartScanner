import json
import pathlib
import tempfile
import unittest
from unittest.mock import patch
import threading
import urllib.request
import urllib.error
import numpy as np
from http.server import ThreadingHTTPServer
from rf_gain import SmartGain,validate_gain_config
from scanner import App,ROOT,handler

def receiver(**kw):
    return dict(gain_db=28,gain_min_db=15,gain_max_db=45,gain_mode='smart',**kw)

class SmartTests(unittest.TestCase):
    def test_rapid_reduction_and_window_memory(self):
        a=SmartGain(receiver(),[0,14,15,19,20,28,32,35,40,45,49])
        self.assertEqual(a.desired(150000000),28)
        self.assertEqual(a.observe(150000000,.05,1),20)
        self.assertEqual(a.desired(152000000),28)
        self.assertEqual(a.desired(150000000),20)
        self.assertEqual(a.observe(150000000,.05,1),15)
        self.assertEqual(a.observe(150000000,.05,1),15)
    def test_slow_increase_and_snr_gate(self):
        a=SmartGain(receiver(),[15,20,28,32,45,49])
        self.assertEqual(a.observe(0,0,.1,30),28)
        self.assertEqual(a.observe(0,0,.1,5),28)
        self.assertEqual(a.observe(0,0,.1,5),32)
        self.assertEqual(a.observe(0,0,.50,5),32)
        for _ in range(20):a.observe(0,0,.1,None)
        self.assertEqual(a.desired(0),45)
    def test_supported_steps_only_and_bounds(self):
        a=SmartGain(dict(gain_min_db=18,gain_max_db=42,gain_db=99),[10,20.7,28,40.2,45])
        self.assertEqual(a.desired(0),40.2)
        self.assertEqual(a.observe(0,.02,1),28)
        with self.assertRaises(ValueError):SmartGain(dict(gain_min_db=21,gain_max_db=22,gain_db=21),[20,23])
    def test_legacy_config_defaults(self):
        c={'receivers':[{'gain_db':33}]}
        validate_gain_config(c)
        self.assertEqual(c['receivers'][0]['gain_mode'],'manual')
        self.assertEqual(c['receivers'][0]['gain_db'],33)
    def test_validation(self):
        for patch_data in [{'gain_mode':'bad'},{'gain_min_db':46},{'gain_max_db':float('nan')},{'gain_db':-1}]:
            with self.assertRaises(ValueError):validate_gain_config({'multichannel_enabled':True,'receivers':[dict(receiver(),**patch_data)]})
        with self.assertRaises(ValueError):validate_gain_config({'receivers':[receiver()]})
    def test_worker_retries_clipped_acquisition(self):
        cfg=json.loads((ROOT/'config.json').read_text())
        r=cfg['receivers'][0];r.update(gain_mode='smart',gain_min_db=15,gain_max_db=45,gain_db=28)
        cfg.update(receivers=[r],multichannel_enabled=True)
        events=[]
        class FakeRTL:
            def __init__(self,*args):self.current=28;events.append(('open',args[-1]))
            def gain_info(self):return {'steps':[15,20,28,35,45],'current':self.current}
            def set_gain(self,g):self.current=g;events.append(('gain',g));return g
            def tune(self,h):events.append(('tune',h))
            def read(self,n):return np.zeros(n,np.complex64),.05 if self.current>20 else 0.
            def close(self):pass
        with tempfile.TemporaryDirectory() as tmp:
            app=App(cfg,pathlib.Path(tmp),False)
            def fake_window(*args,**kwargs):
                events.append(('decode',app.state[r['id']]['gain_current_db']))
                kwargs['on_clipping'](.05)
                self.assertEqual(app.state[r['id']]['gain_next_db'],15)
                app.stop.set()
            with patch('scanner.RTL',FakeRTL),patch('scanner.run_window',fake_window):app.worker(r)
            self.assertEqual(events[0],('open','smart'))
            self.assertIn(('gain',20),events)
            self.assertEqual(events[-1],('decode',20))
            self.assertNotIn(('gain',15),events) # no live change

class ApiTests(unittest.TestCase):
    def test_gain_modes_per_receiver_and_persistence(self):
        c=json.loads((ROOT/'config.json').read_text())
        with tempfile.TemporaryDirectory() as tmp:
            app=App(c,pathlib.Path(tmp),True)
            s=ThreadingHTTPServer(('127.0.0.1',0),handler(app,''))
            t=threading.Thread(target=s.serve_forever,daemon=True);t.start()
            def post(data):
                req=urllib.request.Request(f'http://127.0.0.1:{s.server_port}/api/action',json.dumps(data).encode(),{'Content-Type':'application/json'})
                return json.load(urllib.request.urlopen(req))
            try:
                data={'action':'settings','id':1,'ppm':0,'gain_db':33,'gain_mode':'native'}
                with self.assertRaises(urllib.error.HTTPError):post(data)
                post({'action':'multichannel','enabled':True})
                post(data)
                post(dict(data,id=2,gain_mode='smart',gain_min_db=20,gain_max_db=40))
                saved=json.loads((app.base/'config.json').read_text())
                self.assertEqual([r['gain_mode'] for r in saved['receivers']],['native','smart','manual','manual'])
                self.assertEqual(saved['receivers'][1]['gain_min_db'],20)
                with self.assertRaises(urllib.error.HTTPError):post(dict(data,id=2,gain_mode='smart',gain_min_db=40,gain_max_db=20))
                with self.assertRaises(urllib.error.HTTPError):post({'action':'multichannel','enabled':False})
                post(dict(data,gain_mode='manual'))
                post(dict(data,id=2,gain_mode='manual'))
                self.assertTrue(post({'action':'multichannel','enabled':False})['ok'])
            finally:s.shutdown();s.server_close();t.join()
