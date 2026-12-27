import sys,pathlib,unittest,tempfile,json,threading,urllib.request,time
sys.path.insert(0,str(pathlib.Path(__file__).resolve().parents[1]))
import numpy as np
from dsp import spectrum,detect,persistent,windows,FM
from scanner import App,handler,validate,ROOT
from http.server import ThreadingHTTPServer
class Test(unittest.TestCase):
    def test_ranges(self):
        self.assertEqual([len(windows(a,b,2000000)) for a,b in [(148000000,174000000),(370000000,380000000),(390000000,400000000),(440000000,470000000)]],[13,5,5,15])
    def test_detection(self):
        rng=np.random.default_rng(19); n=4096; rate=2400000
        x=(rng.normal(0,.03,n*32)+1j*rng.normal(0,.03,n*32))
        t=np.arange(len(x))/rate
        args=(150000000,rate,149000000,151000000,9,1800,35000,2000000)
        noise,_=detect(spectrum(x,rate,n),*args)
        self.assertEqual(noise,[])
        x+=.25*np.exp(2j*np.pi*120000*t+3j*np.sin(2*np.pi*1500*t))
        hits,_=detect(spectrum(x,rate,n),*args)
        self.assertTrue(any(abs(h.hz-150120000)<5000 for h in hits))
        self.assertTrue(persistent(hits,hits))
    def test_fm(self):
        rate=2400000;t=np.arange(48000)/rate
        fm=FM(rate,120000)
        data=fm.process(np.exp(2j*np.pi*120000*t+1j*np.sin(2*np.pi*1000*t)))
        self.assertEqual(len(data),1920)
    def test_simulated_frames(self):
        cfg=json.loads((ROOT/'config.json').read_text())
        with tempfile.TemporaryDirectory() as tmp:
            app=App(cfg,pathlib.Path(tmp),True)
            app.launch()
            try:
                deadline=time.monotonic()+8
                while time.monotonic()<deadline:
                    with app.lock:
                        frames=[dict(s) for s in app.state.values()]
                    if all(s.get('spectrum') for s in frames):break
                    time.sleep(.1)
                for s in frames:
                    self.assertEqual(len(s['spectrum']),256)
                    self.assertTrue(s['center'])
                    for h in s['hits']:
                        self.assertLessEqual(abs(h['hz']-s['center']),1050000)
            finally:
                app.stop.set()
                for t in app.threads:t.join(3)
    def test_api(self):
        cfg=json.loads((ROOT/'config.json').read_text());validate(cfg)
        with tempfile.TemporaryDirectory() as tmp:
            app=App(cfg,pathlib.Path(tmp),True)
            s=ThreadingHTTPServer(('127.0.0.1',0),handler(app,''))
            thread=threading.Thread(target=s.serve_forever,daemon=True);thread.start()
            url=f'http://127.0.0.1:{s.server_port}'
            try:
                status=json.load(urllib.request.urlopen(url+'/api/status'))
                self.assertEqual(len(status['receivers']),4)
                for cmd in [{'action':'pause','id':1},{'action':'settings','id':2,'ppm':-23,'gain_db':19,'snr_db':12},{'action':'block','hz':150000000},{'action':'unblock','index':0}]:
                    request=urllib.request.Request(url+'/api/action',json.dumps(cmd).encode(),{'Content-Type':'application/json'})
                    self.assertTrue(json.load(urllib.request.urlopen(request))['ok'])
                self.assertIn(1,app.pause)
                self.assertEqual(app.cfg['receivers'][1]['snr_db'],12)
                self.assertEqual(json.loads((pathlib.Path(tmp)/'config.json').read_text())['receivers'][1]['ppm'],-23)
                self.assertIn(b'SmartScanner by Junior',urllib.request.urlopen(url+'/').read())
            finally:s.shutdown();s.server_close()
if __name__=='__main__':unittest.main()
