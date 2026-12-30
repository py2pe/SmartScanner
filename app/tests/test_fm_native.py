import json,pathlib,sys,tempfile,unittest,wave
from unittest.mock import patch
import numpy as np
sys.path.insert(0,str(pathlib.Path(__file__).resolve().parents[1]))
from scanner import App,ROOT
from fm_native import fm_candidates,scan_fm
class FakeGate:
    def process(self,frame):return True,frame
class FMNative(unittest.TestCase):
    def cfg(self):
        c=json.loads((ROOT/'config.json').read_text())
        c.update(recording_enabled=True,authorized_fm_hz=[151000000],hold_seconds=.25)
        return c
    def test_named_narrow_carrier(self):
        c=self.cfg();r=c['receivers'][0];center=151010000
        f=center+(np.arange(4096)-2048)*2400000/4096
        ps=np.full(4096,-80.);ps[np.argmin(abs(f-151000000))]=-40.
        self.assertEqual(fm_candidates(c,r,center,[ps,ps]),[(151000000,40.)])
        self.assertEqual(fm_candidates(c,r,center,[ps,np.full(4096,-80.)]),[])
        self.assertEqual(fm_candidates(c,c['receivers'][1],center,[ps,ps]),[])
    def test_native_pcm_recording(self):
        c=self.cfg()
        with tempfile.TemporaryDirectory() as tmp:
            base=pathlib.Path(tmp)
            exe=base/'fake-rtl-fm'
            exe.write_text('#!'+sys.executable+'\nimport sys,time\nsys.stdout.buffer.write(b"\\x01\\x00"*960*100);sys.stdout.flush();time.sleep(10)\n')
            exe.chmod(0o755)
            app=App(c,base,True)
            updates=[];original=app.update
            def capture(i,**kw):
                updates.extend(kw.get('recordings_live',[]));original(i,**kw)
            app.update=capture
            with patch('fm_native.shutil.which',return_value=str(exe)),patch('fm_native.VoiceGate',FakeGate):
                self.assertTrue(scan_fm(app,c['receivers'][0],151000000))
            with app.connect() as db:row=db.execute('SELECT * FROM recordings').fetchone()
            self.assertEqual(row['protocol'],'fm')
            with wave.open(str(base/row['path'])) as w:
                self.assertEqual(w.getframerate(),48000)
                self.assertEqual(w.getnframes(),96000)
            self.assertFalse(list(base.rglob('*.part')))
            self.assertTrue(any(x['protocol']=='fm' and x['seconds']>0 for x in updates))
            self.assertEqual(app.state[1]['recordings_live'],[])
    def test_dsd_fm_metadata_and_preserved_pcm(self):
        c=self.cfg();c['fm_backend']='dsd-neo'
        with tempfile.TemporaryDirectory() as tmp:
            base=pathlib.Path(tmp)/'data'
            exe=base.parent/'decoder/bin/dsd-neo';exe.parent.mkdir(parents=True)
            exe.write_text('#!'+sys.executable+'\nimport sys,time\nprint("Received tone: CTCSS 123.0 Hz",file=sys.stderr,flush=True)\ntime.sleep(.05)\nsys.stdout.buffer.write(b"\\x01\\x00"*960*100);sys.stdout.flush();time.sleep(10)\n')
            exe.chmod(0o755)
            app=App(c,base,True)
            with patch('fm_native.VoiceGate',FakeGate):
                self.assertTrue(scan_fm(app,c['receivers'][0],151000000))
            with app.connect() as db:row=db.execute('SELECT * FROM recordings').fetchone()
            self.assertEqual(json.loads(row['metadata']),{'fm_backend':'dsd-neo','observed_tones':['CTCSS 123.0 Hz']})
            with wave.open(str(base/row['path'])) as w:
                self.assertEqual(w.readframes(96000),b'\x01\x00'*96000)
    def test_automatic_fm_without_explicit_channel(self):
        c=self.cfg();c.update(recording_enabled=False,authorized_fm_hz=[],
            automatic_fm_enabled=True,automatic_fm_scopes=[dict(receiver=1,start_hz=148000000,stop_hz=174000000)])
        with tempfile.TemporaryDirectory() as tmp:
            base=pathlib.Path(tmp);exe=base/'fake-rtl-fm'
            exe.write_text('#!'+sys.executable+'\nimport sys,time\nsys.stdout.buffer.write(b"\\x01\\x00"*960*100);sys.stdout.flush();time.sleep(10)\n')
            exe.chmod(0o755);app=App(c,base,True)
            with patch('fm_native.shutil.which',return_value=str(exe)),patch('fm_native.VoiceGate',FakeGate):
                self.assertTrue(scan_fm(app,c['receivers'][0],152125000,automatic=True))
                self.assertFalse(scan_fm(app,c['receivers'][0],175000000,automatic=True))
            with app.connect() as db:rows=db.execute('SELECT * FROM recordings').fetchall()
            self.assertEqual(len(rows),1)
            self.assertEqual(rows[0]['hz'],152125000)
            self.assertTrue(json.loads(rows[0]['metadata'])['automatic'])
    def test_just_below_two_seconds_discarded(self):
        c=self.cfg()
        with tempfile.TemporaryDirectory() as tmp:
            base=pathlib.Path(tmp)
            exe=base/'fake-rtl-fm'
            exe.write_text('#!'+sys.executable+'\nimport sys,time\nsys.stdout.buffer.write(b"\\x01\\x00"*960*99);sys.stdout.flush();time.sleep(10)\n')
            exe.chmod(0o755);app=App(c,base,True)
            with patch('fm_native.shutil.which',return_value=str(exe)),patch('fm_native.VoiceGate',FakeGate):
                self.assertTrue(scan_fm(app,c['receivers'][0],151000000))
            with app.connect() as db:self.assertEqual(db.execute('SELECT COUNT(*) FROM recordings').fetchone()[0],0)
            self.assertFalse(list(base.rglob('*.wav')))
            self.assertFalse(list(base.rglob('*.part')))
            self.assertFalse(list(base.rglob('*.tmp')))
    def test_tone_parser(self):
        from fm_native import tone_from_line
        self.assertEqual(tone_from_line('Received tone: DCS D023N / D047I'),'DCS D023N / D047I')
        self.assertEqual(tone_from_line('Received tone: none'),'none')
        self.assertIsNone(tone_from_line('NOTICE: any text'))
    def test_legacy_db_migration(self):
        import sqlite3
        c=self.cfg()
        with tempfile.TemporaryDirectory() as tmp:
            base=pathlib.Path(tmp)
            from scanner import ClosingConnection
            with sqlite3.connect(base/'scanner.sqlite3',factory=ClosingConnection) as db:
                db.execute('CREATE TABLE recordings(id INTEGER PRIMARY KEY,time TEXT,receiver INT,hz INT,protocol TEXT,path TEXT,duration REAL)')
                db.execute("INSERT INTO recordings VALUES(1,'past',1,151000000,'fm','test.wav',1)")
            app=App(c,base,True)
            with app.connect() as db:row=db.execute('SELECT * FROM recordings').fetchone()
            self.assertEqual(row['path'],'test.wav')
            self.assertEqual(row['metadata'],'{}')
