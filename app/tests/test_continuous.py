import json,pathlib,sys,tempfile,unittest,wave,time
from unittest.mock import patch
sys.path.insert(0,str(pathlib.Path(__file__).resolve().parents[1]))
from scanner import App,ROOT,validate
from fm_native import scan_fm
from digital import scan_voice

class AlwaysVoice:
    def process(self,frame): return True,frame
class FirstEightVoice:
    def __init__(self):self.n=0
    def process(self,frame):
        self.n+=1
        return self.n<=8,frame

class Continuous(unittest.TestCase):
    def cfg(self):
        c=json.loads((ROOT/'config.json').read_text())
        c.update(recording_enabled=True,authorized_fm_hz=[151000000],hold_seconds=.25,
                 continuous_limit_seconds=2.2, digital_enabled=True,
                 digital_authorized=[{'hz':150000000,'mode':'dmr'}])
        return c
    def fake(self,base,name,source):
        exe=base.parent/'decoder/bin'/name
        exe.parent.mkdir(parents=True,exist_ok=True)
        exe.write_text('#!'+sys.executable+'\n'+source)
        exe.chmod(0o755)
        return exe
    def test_fm_caps_persists_and_excludes(self):
        c=self.cfg()
        with tempfile.TemporaryDirectory() as tmp:
            base=pathlib.Path(tmp)/'data';app=App(c,base,True)
            exe=self.fake(base,'rtl_fm','import sys,time\nsys.stdout.buffer.write(b"\\x01\\x02"*960*125);sys.stdout.flush();time.sleep(10)\n')
            with patch('fm_native.shutil.which',return_value=str(exe)),patch('fm_native.VoiceGate',AlwaysVoice):
                self.assertTrue(scan_fm(app,c['receivers'][0],151000000))
                self.assertFalse(scan_fm(app,c['receivers'][0],151000500))
            with app.connect() as db:row=db.execute('SELECT * FROM recordings').fetchone()
            self.assertAlmostEqual(row['duration'],2.2)
            with wave.open(str(base/row['path'])) as audio:self.assertEqual(audio.getnframes(),105600)
            persisted=json.loads((base/'config.json').read_text())
            self.assertEqual(persisted['blacklist'][0]['reason'],'continuous')
            self.assertEqual(persisted['blacklist'][0]['protocol'],'fm')
            reopened=App(persisted,base,True)
            self.assertTrue(reopened.blocked(151001000))
            self.assertFalse(reopened.blocked(151006250))
            self.assertFalse(list(base.rglob('*.part')))
    def test_fm_silent_hold_not_blocked(self):
        c=self.cfg()
        with tempfile.TemporaryDirectory() as tmp:
            base=pathlib.Path(tmp)/'data';app=App(c,base,True)
            exe=self.fake(base,'rtl_fm','import sys,time\nsys.stdout.buffer.write(b"\\x01\\x02"*960*125);sys.stdout.flush();time.sleep(10)\n')
            with patch('fm_native.shutil.which',return_value=str(exe)),patch('fm_native.VoiceGate',FirstEightVoice):
                self.assertTrue(scan_fm(app,c['receivers'][0],151000000))
            self.assertFalse(app.blocked(151000000))
            with app.connect() as db:row=db.execute('SELECT * FROM recordings').fetchone()
            self.assertIsNone(row)
            self.assertFalse(list(base.rglob('*.wav')))
            self.assertFalse(list(base.rglob('*.part')))
    def test_digital_one_long_call(self):
        c=self.cfg()
        with tempfile.TemporaryDirectory() as tmp:
            base=pathlib.Path(tmp)/'data';app=App(c,base,True)
            self.fake(base,'dsd-neo-smartscanner','import os,time\nfd=int(os.environ["SMARTSCANNER_FRAME_FD"])\nfor i in range(150):os.write(fd,b"SS1 dmr 0 1 160 "+b"0102"*160+b"\\n")\ntime.sleep(10)\n')
            self.assertTrue(scan_voice(app,c['receivers'][0],c['digital_authorized'][0]))
            self.assertTrue(app.blocked(150000000))
            with app.connect() as db:row=db.execute('SELECT * FROM recordings').fetchone()
            self.assertAlmostEqual(row['duration'],2.2)
            self.assertEqual(json.loads(row['metadata'])['continuous_limit_seconds'],2.2)
    def test_digital_distinct_calls_not_summed(self):
        c=self.cfg()
        with tempfile.TemporaryDirectory() as tmp:
            base=pathlib.Path(tmp)/'data';app=App(c,base,True)
            self.fake(base,'dsd-neo-smartscanner','import os,time\nfd=int(os.environ["SMARTSCANNER_FRAME_FD"])\nfor epoch in (1,2,3):\n for i in range(100):os.write(fd,f"SS1 dmr 0 {epoch} 160 ".encode()+b"0102"*160+b"\\n")\ntime.sleep(10)\n')
            self.assertTrue(scan_voice(app,c['receivers'][0],c['digital_authorized'][0]))
            self.assertFalse(app.blocked(150000000))
            with app.connect() as db:rows=db.execute('SELECT duration FROM recordings').fetchall()
            self.assertEqual(len(rows),3)
            self.assertTrue(all(abs(row[0]-2.0)<1e-6 for row in rows))
    def test_disabled(self):
        c=self.cfg();c['continuous_limit_seconds']=0
        with tempfile.TemporaryDirectory() as tmp:
            base=pathlib.Path(tmp)/'data';app=App(c,base,True)
            exe=self.fake(base,'rtl_fm','import sys,time\nsys.stdout.buffer.write(b"\\x01\\x02"*960*20);sys.stdout.flush();time.sleep(10)\n')
            with patch('fm_native.shutil.which',return_value=str(exe)),patch('fm_native.VoiceGate',AlwaysVoice):
                self.assertTrue(scan_fm(app,c['receivers'][0],151000000))
            self.assertFalse(app.blocked(151000000))
    def test_config_limits(self):
        c=json.loads((ROOT/'config.json').read_text())
        for bad in (-1,1,29,180.1,1201,float('nan'),True,'180'):
            c['continuous_limit_seconds']=bad
            with self.assertRaises(ValueError):validate(c)
        for good in (0,180,1200):
            c['continuous_limit_seconds']=good
            validate(c)
if __name__=='__main__':unittest.main()
