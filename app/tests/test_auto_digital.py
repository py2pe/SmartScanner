import sys,pathlib,json,unittest,tempfile
sys.path.insert(0,str(pathlib.Path(__file__).resolve().parents[1]))
from auto_digital import Scheduler,validate_auto,entry_valid
from scanner import App,ROOT
from digital import scan_voice
from dsp import Hit
class AutoDigital(unittest.TestCase):
    def cfg(self):
        c=json.loads((ROOT/'config.json').read_text())
        c.update(automatic_digital_enabled=True,automatic_digital_scopes=[{'receiver':4,'start_hz':440000000,'stop_hz':470000000,'protocols':['dmr','tetra']}],hold_seconds=.25)
        return c
    def test_scope_validation(self):
        c=self.cfg();validate_auto(c);c['automatic_digital_scopes'][0]['stop_hz']=479000000
        with self.assertRaises(ValueError):validate_auto(c)
    def test_round_robin_and_retry(self):
        c=self.cfg();r=c['receivers'][3];s=Scheduler();no=lambda h:False
        h=[Hit(448390100,10000,40),Hit(449175000,25000,25)]
        e=s.choose(c,r,h,no,no,no,now=0)
        self.assertEqual(e['mode'],'auto');self.assertEqual(e['hz'],448390000)
        s.finish(c,e,False,now=1)
        e2=s.choose(c,r,h,no,no,no,now=2);self.assertEqual(e2['mode'],'tetra')
        s.finish(c,e2,False,now=2)
        self.assertIsNone(s.choose(c,r,h,no,no,no,now=3))
        e3=s.choose(c,r,h,no,no,no,now=27)
        self.assertEqual(e3['hz'],448390000);self.assertEqual(e3['mode'],'tetra')
        self.assertTrue(entry_valid(c,r,e3))
        c['automatic_digital_enabled']=False
        self.assertFalse(entry_valid(c,r,e3))
    def test_explicit_and_fm_excluded(self):
        c=self.cfg();r=c['receivers'][3];s=Scheduler()
        h=[Hit(450000000,10000,40),Hit(449000000,25000,25),Hit(471000000,20000,30)]
        self.assertIsNone(s.choose(c,r,h,lambda hz:False,lambda hz:hz==449000000,lambda hz:hz==450000000))
    def test_auto_bridge_rejects_out_of_scope_protocol(self):
        c=self.cfg();r=c['receivers'][3]
        e={'hz':448390000,'mode':'auto','automatic':True,'protocols':['dmr'],'visit_key':448390000}
        with tempfile.TemporaryDirectory() as tmp:
            base=pathlib.Path(tmp)/'data'
            exe=base.parent/'decoder/bin/dsd-neo-smartscanner';exe.parent.mkdir(parents=True)
            exe.write_text('#!'+sys.executable+'\nimport os,time\nfd=int(os.environ["SMARTSCANNER_FRAME_FD"])\nfor proto in ("p25","dmr"):\n for i in range(100):os.write(fd,f"SS1 {proto} 0 1 160 ".encode()+b"0102"*160+b"\\n")\ntime.sleep(10)\n')
            exe.chmod(0o755);app=App(c,base,True)
            self.assertTrue(scan_voice(app,r,e))
            with app.connect() as db:rows=db.execute('SELECT protocol FROM recordings').fetchall()
            self.assertEqual([x['protocol'] for x in rows],['dmr'])
    def test_control_or_no_voice_does_not_record(self):
        c=self.cfg();c['automatic_probe_seconds']=.25;r=c['receivers'][3]
        e={'hz':448390000,'mode':'auto','automatic':True,'protocols':['dmr'],'visit_key':448390000}
        with tempfile.TemporaryDirectory() as tmp:
            base=pathlib.Path(tmp)/'data'
            exe=base.parent/'decoder/bin/dsd-neo-smartscanner';exe.parent.mkdir(parents=True)
            exe.write_text('#!'+sys.executable+'\nimport os,time\nfd=int(os.environ["SMARTSCANNER_FRAME_FD"])\nos.write(fd,b"control channel\\n")\ntime.sleep(10)\n')
            exe.chmod(0o755);app=App(c,base,True)
            self.assertFalse(scan_voice(app,r,e))
            self.assertFalse(list(app.recorddir.rglob('*.wav')))
            with app.connect() as db:self.assertEqual(db.execute('SELECT COUNT(*) FROM recordings').fetchone()[0],0)
