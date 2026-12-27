import base64, json, pathlib, tempfile, threading, unittest, urllib.request, urllib.error, sys, sqlite3
sys.path.insert(0,str(pathlib.Path(__file__).resolve().parents[1]))
from scanner import App, ROOT, handler
from http.server import ThreadingHTTPServer
import archive, accounts
class V06(unittest.TestCase):
    def setup_app(self,tmp):
        cfg=json.loads((ROOT/'config.json').read_text())
        return App(cfg,pathlib.Path(tmp),True)
    def add(self,app,i,hz,proto='dmr'):
        p=app.recorddir/f'{i}.wav';p.write_bytes(b'WAV')
        app.publish_recording(f'2026-12-17T00:00:{i%60:02}',1,hz,proto,str(p.relative_to(app.base)),2,json.dumps({'talkgroups':[42]}))
        return p
    def test_retention_and_search(self):
        with tempfile.TemporaryDirectory() as tmp:
            app=self.setup_app(tmp)
            paths=[self.add(app,i,379687000 if i%2 else 379687500, 'dmr' if i%2 else 'tetra') for i in range(105)]
            other=self.add(app,999,379693750)
            with app.connect() as d:
                res=archive.record_page(d,archive.parse_frequency('379,687500'),1)
                self.assertEqual(res['total'],100)
                self.assertEqual(len(res['rows']),50)
                self.assertEqual(len(archive.record_page(d,archive.parse_frequency('379,687500'),2)['rows']),50)
                self.assertEqual(archive.record_page(d,archive.parse_frequency('379,687500'),2)['rows'][-1]['path'],'recordings/5.wav')
                self.assertEqual(res['rows'][0]['path'],'recordings/104.wav')
                self.assertEqual(archive.record_page(d,None,2)['total'],101)
                self.assertEqual(len(archive.record_page(d,None,3)['rows']),1)
            self.assertTrue(all(not p.exists() for p in paths[:5]))
            self.assertTrue(all(p.exists() for p in paths[5:]))
            self.assertTrue(other.exists())
    def test_migration_prunes_legacy_and_preserves_external_paths(self):
        with tempfile.TemporaryDirectory() as tmp:
            base=pathlib.Path(tmp);folder=base/'recordings';folder.mkdir();external=base/'outside.wav';external.write_bytes(b'keep')
            db=sqlite3.connect(base/'scanner.sqlite3')
            db.execute('CREATE TABLE recordings(id INTEGER PRIMARY KEY,time TEXT,receiver INT,hz INT,protocol TEXT,path TEXT,duration REAL)')
            for i in range(103):
                p=folder/f'{i}.wav';p.write_bytes(b'WAV')
                path='outside.wav' if i==1 else 'recordings/'+p.name
                db.execute('INSERT INTO recordings VALUES(?,?,?,?,?,?,?)',(i+1,'past',1,150000000,'fm',path,1))
            db.commit();db.close()
            app=self.setup_app(tmp)
            with app.connect() as d:self.assertEqual(d.execute('SELECT COUNT(*) FROM recordings').fetchone()[0],101)
            self.assertFalse((folder/'0.wav').exists());self.assertFalse((folder/'2.wav').exists());self.assertTrue(external.exists())
    def test_listener_denied_mutations_and_admin_retains_access(self):
        with tempfile.TemporaryDirectory() as tmp:
            app=self.setup_app(tmp);self.add(app,1,393825000,'tetra')
            file=pathlib.Path(tmp)/'listeners.json';salt=b'0123456789abcdef'
            file.write_text(json.dumps({'listener_test':{'salt':salt.hex(),'hash':accounts.hash_password('fixture-only',salt)}}))
            s=ThreadingHTTPServer(('127.0.0.1',0),handler(app,'secret',file))
            thread=threading.Thread(target=s.serve_forever,daemon=True);thread.start()
            url=f'http://127.0.0.1:{s.server_port}'
            def req(path,user='listener_test:fixture-only',payload=None):
                h={'Authorization':'Basic '+base64.b64encode(user.encode()).decode()}
                if payload is not None:h['Content-Type']='application/json'
                return urllib.request.urlopen(urllib.request.Request(url+path,None if payload is None else json.dumps(payload).encode(),h))
            try:
                self.assertEqual(json.load(req('/api/me'))['role'],'listener')
                initial=json.load(req('/api/recordings?frequency=393.825000'))
                self.assertEqual(initial['total'],1)
                self.assertEqual(initial['snapshot'],1)
                self.assertEqual(req('/audio/1').read(),b'WAV')
                for path,payload in [('/api/status',None),('/api/hits',None),('/api/action',{'action':'pause','id':1}),('/api/action',{'action':'frequency_name','hz':393825000,'name':'test'}),('/api/action',{'action':'tg_name','hz':393825000,'protocol':'tetra','tg':42,'name':'test'})]:
                    with self.assertRaises(urllib.error.HTTPError) as error:req(path,payload=payload)
                    self.assertEqual(error.exception.code,403)
                self.assertEqual(json.load(req('/api/me','admin:secret'))['role'],'admin')
                gains={'dmr':15,'p25':0,'p25p2':6,'nxdn':12,'tetra':6}
                with self.assertRaises(urllib.error.HTTPError) as denied:
                    req('/api/action',payload={'action':'audio_gain','gains':gains})
                self.assertEqual(denied.exception.code,403)
                self.assertTrue(json.load(req('/api/action','admin:secret',{'action':'audio_gain','gains':gains}))['ok'])
                self.assertEqual(json.loads((app.base/'config.json').read_text())['digital_audio_gain_db'],gains)
                with self.assertRaises(urllib.error.HTTPError) as invalid:
                    req('/api/action','admin:secret',{'action':'audio_gain','gains':dict(gains,dmr=99)})
                self.assertEqual(invalid.exception.code,400)
                self.assertEqual(app.cfg['digital_audio_gain_db'],gains)

                for payload in [{'action':'frequency_name','hz':393825000,'name':'Canal teste'},{'action':'tg_name','hz':393825000,'protocol':'tetra','tg':42,'name':'Grupo A'}]:
                    self.assertTrue(json.load(req('/api/action','admin:secret',payload))['ok'])
                self.add(app,2,393825000,'dmr')
                frozen=json.load(req('/api/recordings?frequency=393.825&snapshot='+str(initial['snapshot'])))
                self.assertEqual(frozen['total'],1)
                self.assertEqual(frozen['rows'][0]['id'],1)
                self.assertEqual(json.load(req('/api/recordings?frequency=393.825'))['total'],2)
                rows=json.load(req('/api/recordings?frequency=393.825'))['rows']
                self.assertEqual(rows[0]['frequency_name'],'Canal teste')
                self.assertEqual(rows[0]['tg_names'],{})
                self.assertEqual(rows[1]['tg_names'],{'42':'Grupo A'})
                file.write_text('{}')
                with self.assertRaises(urllib.error.HTTPError) as error:req('/api/recordings')
                self.assertEqual(error.exception.code,401)
            finally:s.shutdown();s.server_close()
