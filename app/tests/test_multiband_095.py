import copy,json,pathlib,sqlite3,tempfile,threading,time,unittest,urllib.request,urllib.error
from http.server import ThreadingHTTPServer
from scanner import App,ROOT,handler,validate
from receiver_ranges import receiver_ranges,window_plan,contains,contains_interval,active_receiver
from auto_digital import validate_auto,scoped_protocols
from digital import validate_digital,authorized_match
from fm_discovery import validate_fm_auto,allowed
from network_setup import choose_address
from receiver_setup import inventory,parse_bands,initial_plan

def fixture():
    cfg=json.loads((ROOT/'config.json').read_text())
    r=cfg['receivers'][0]
    cfg['receivers']=[r]
    r.pop('start_hz');r.pop('stop_hz')
    r['ranges']=parse_bands('148-174;370-380;390-400;450-470')
    r['protocols']=['fm','dmr','tetra']
    return cfg,r

class BandTests(unittest.TestCase):
    def test_full_band_plan(self):
        cfg,r=fixture();validate(cfg)
        plan=window_plan(r,2_000_000)
        self.assertEqual(len(plan),33)
        self.assertEqual([sum(x.band==idx for x in plan) for idx in range(1,5)],[13,5,5,10])
        self.assertTrue(all(x.lo<x.center<x.hi and contains(r,x.center) for x in plan))
        self.assertFalse(contains(r,200_000_000))
        self.assertFalse(contains_interval(r,173_000_000,371_000_000))
        for w in plan:
            narrow=active_receiver(r,w.lo,w.hi)
            self.assertEqual(receiver_ranges(narrow),[(w.lo,w.hi)])
            self.assertNotIn('ranges',narrow)

    def test_legacy(self):
        c=json.loads((ROOT/'config.json').read_text());validate(c)
        self.assertEqual([len(window_plan(r,c['step_hz'])) for r in c['receivers']],[13,5,5,15])

    def test_invalid_ranges(self):
        c,r=fixture()
        for bad in ([],[{}],None,[{'start_hz':150000000,'stop_hz':149000000}],
                    [{'start_hz':148000000,'stop_hz':174000000},{'start_hz':170000000,'stop_hz':180000000}],
                    [{'start_hz':148000000.0,'stop_hz':174000000}]):
            with self.subTest(bad=bad),self.assertRaises(ValueError):
                validate(dict(c,receivers=[dict(r,ranges=bad)]))

    def test_arbitrary_receiver_count_unique(self):
        cfg,r=fixture()
        cfg['receivers']=[dict(r,id=i+1,serial=str(i)) for i in range(6)]
        validate(cfg)
        cfg['receivers'][5]['serial']='0'
        with self.assertRaises(ValueError):validate(cfg)
        cfg['receivers']=[]
        validate(cfg)  # setup without USB; all recording disabled

    def test_authorization_gaps_and_active_band(self):
        c,r=fixture()
        c.update(digital_enabled=True,digital_authorized=[{'hz':149000000,'mode':'dmr'},{'hz':371000000,'mode':'dmr'}])
        validate_digital(c)
        active=active_receiver(r,148000000,174000000)
        self.assertTrue(authorized_match(c,active,149000000))
        self.assertIsNone(authorized_match(c,active,371000000))
        c['digital_authorized'].append({'hz':200000000,'mode':'dmr'})
        with self.assertRaises(ValueError):validate_digital(c)
        c.update(automatic_digital_enabled=True,automatic_digital_scopes=[dict(receiver=1,start_hz=148000000,stop_hz=174000000,protocols=['dmr'])])
        validate_auto(c);self.assertFalse(scoped_protocols(c,r,200000000))
        c['automatic_digital_scopes'][0]['stop_hz']=371000000
        with self.assertRaises(ValueError):validate_auto(c)
        c.update(automatic_fm_enabled=True,automatic_fm_scopes=[dict(receiver=1,start_hz=370000000,stop_hz=380000000)])
        validate_fm_auto(c);self.assertTrue(allowed(c,r,371000000))
        self.assertFalse(allowed(c,active,371000000))
        c['automatic_fm_scopes'][0]['start_hz']=173000000
        with self.assertRaises(ValueError):validate_fm_auto(c)

    def test_simulated_worker_traverses_four_bands(self):
        c,r=fixture();r['ranges']=parse_bands('148-150;370-372;390-392;450-452')
        with tempfile.TemporaryDirectory() as d:
            app=App(c,pathlib.Path(d),True)
            visited=[]
            original=app.update
            def collect(i,**kw):
                if 'tuning_center' in kw and kw.get('band_index'):visited.append((kw['band_index'],kw['tuning_center']))
                original(i,**kw)
            app.update=collect;app.launch()
            try:
                deadline=time.monotonic()+8
                while len({i for i,f in visited})<4 and time.monotonic()<deadline:time.sleep(.05)
                self.assertEqual([i for i,f in visited[:4]],[1,2,3,4])
                self.assertTrue(all(contains(r,f) for i,f in visited))
            finally:
                app.stop.set()
                for t in app.threads:t.join(3)

    def test_web_edit_and_rejection_atomic(self):
        c,r=fixture()
        c.update(digital_enabled=True,digital_authorized=[{'hz':149000000,'mode':'dmr'}])
        with tempfile.TemporaryDirectory() as d:
            app=App(c,pathlib.Path(d),True)
            server=ThreadingHTTPServer(('127.0.0.1',0),handler(app,''))
            t=threading.Thread(target=server.serve_forever,daemon=True);t.start()
            def post(bands):
                req=urllib.request.Request(f'http://127.0.0.1:{server.server_port}/api/action',json.dumps(dict(action='bands',id=1,ranges=bands)).encode(),{'Content-Type':'application/json'})
                return json.load(urllib.request.urlopen(req))
            try:
                bands=parse_bands('144-174;370-380;450-470')
                self.assertTrue(post(bands)['ok'])
                self.assertIn(1,app.recheck)
                p=app.base/'config.json';before=p.read_bytes()
                with self.assertRaises(urllib.error.HTTPError) as e:post(parse_bands('370-380'))
                self.assertEqual(e.exception.code,400)
                self.assertEqual(p.read_bytes(),before)
                self.assertEqual(app.cfg['receivers'][0]['ranges'],bands)
            finally:server.shutdown();server.server_close();t.join()

    def test_sqlite_context_closes(self):
        c,r=fixture()
        with tempfile.TemporaryDirectory() as d:
            app=App(c,pathlib.Path(d),True)
            with app.connect() as db:db.execute('SELECT 1')
            with self.assertRaises(sqlite3.ProgrammingError):db.execute('SELECT 1')

class SetupTests(unittest.TestCase):
    def test_private_network_selection(self):
        dev=lambda name,*addresses:dict(ifname=name,addr_info=[dict(family='inet',local=a) for a in addresses])
        interfaces=[dev('eth0','10.20.30.40'),dev('eth1','203.0.113.7'),dev('eth2','192.168.1.5')]
        self.assertEqual(choose_address(interfaces,[dict(dev='eth0')]),'10.20.30.40')
        self.assertIsNone(choose_address(interfaces,[]))
        self.assertEqual(choose_address(interfaces,[],'192.168.1.5'),'192.168.1.5')
        self.assertEqual(choose_address(interfaces,[],'127.0.0.1'),'127.0.0.1')
        with self.assertRaises(ValueError):choose_address(interfaces,[],'203.0.113.7')
        self.assertIsNone(choose_address([dev('eth1','203.0.113.7')],[]))

    def test_inventory_and_explicit_selection(self):
        with tempfile.TemporaryDirectory() as tmp:
            root=pathlib.Path(tmp)
            for index,values in enumerate([('0bda','2838','90000001','Blog V4'),('0bda','2832','FC0013','Generic'),('1234','2832','ignore','Other')]):
                path=root/str(index);path.mkdir()
                for f,value in zip(['idVendor','idProduct','serial','product'],values):(path/f).write_text(value)
            devices=inventory(root)
            self.assertEqual([x['serial'] for x in devices],['90000001','FC0013'])
            answers=iter(['148-174;370-380',''])
            r=initial_plan(devices,lambda p:next(answers))
            self.assertEqual(len(r),1)
            self.assertEqual(r[0]['serial'],'90000001')
            self.assertEqual(len(r[0]['ranges']),2)

    def test_decimal_mhz_parser(self):
        self.assertEqual(parse_bands('146,100-146.520'),[dict(start_hz=146100000,stop_hz=146520000)])
        for v in ('','180-100','148-174;170-180','146.0000001-147'):
            with self.subTest(v=v),self.assertRaises(ValueError):parse_bands(v)

if __name__=='__main__':unittest.main()
