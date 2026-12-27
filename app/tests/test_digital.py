import sys,pathlib,unittest,tempfile,json,datetime as dt,wave,time,threading
sys.path.insert(0,str(pathlib.Path(__file__).resolve().parents[1]))
from digital import parse_frame,authorized_match,validate_digital,Segment,scan_voice
from scanner import ROOT,App
class Digital(unittest.TestCase):
    def test_frame(self):
        data=b'\x01\xff'*160
        self.assertEqual(parse_frame(b'SS1 dmr 1 3 160 '+data.hex().encode()),('dmr',1,3,data))
        self.assertIsNone(parse_frame(b'voice sync'))
        self.assertIsNone(parse_frame(b'SS1 dmr 2 3 160 '+data.hex().encode()))
        self.assertIsNone(parse_frame(b'SS1 dmr 1 3 160 00'))
        self.assertIsNone(parse_frame(b'SS1 tetra 1 3 160 '+data.hex().encode()))
    def test_authorization(self):
        cfg=json.loads((ROOT/'config.json').read_text());r=cfg['receivers'][0]
        self.assertIsNone(authorized_match(cfg,r,150000000))
        cfg['digital_enabled']=True
        with self.assertRaises(ValueError):validate_digital(cfg)
        cfg['digital_authorized']=[{'hz':150000000,'mode':'dmr'}]
        validate_digital(cfg)
        self.assertEqual(authorized_match(cfg,r,150001000)['hz'],150000000)
        self.assertIsNone(authorized_match(cfg,r,150003000))
        self.assertIsNone(authorized_match(cfg,cfg['receivers'][2],150001000))
    def test_fake_decoder(self):
        cfg=json.loads((ROOT/'config.json').read_text())
        cfg.update(digital_enabled=True,digital_authorized=[{'hz':150000000,'mode':'dmr'}],hold_seconds=.25)
        with tempfile.TemporaryDirectory() as tmp:
            base=pathlib.Path(tmp)/'data'
            exe=base.parent/'decoder/bin/dsd-neo-smartscanner'
            exe.parent.mkdir(parents=True)
            exe.write_text("#!"+sys.executable+"\nimport os,time\nfd=int(os.environ['SMARTSCANNER_FRAME_FD'])\nfor i in range(100): os.write(fd,b'SS1 dmr 0 1 160 '+b'0102'*160+b'\\n')\ntime.sleep(10)\n")
            exe.chmod(0o755)
            app=App(cfg,base,True)
            start=time.monotonic()
            self.assertTrue(scan_voice(app,cfg['receivers'][0],cfg['digital_authorized'][0]))
            self.assertLess(time.monotonic()-start,5)
            with app.connect() as db:
                row=db.execute('SELECT * FROM recordings').fetchone()
                self.assertEqual(row['protocol'],'dmr')
                self.assertAlmostEqual(row['duration'],2.0)
                self.assertTrue((base/row['path']).is_file())
    def test_busy_channel_publishes_without_leaving(self):
        cfg=json.loads((ROOT/'config.json').read_text())
        cfg.update(digital_enabled=True,digital_authorized=[{'hz':150000000,'mode':'dmr'}],hold_seconds=15)
        with tempfile.TemporaryDirectory() as tmp:
            base=pathlib.Path(tmp)/'data'
            exe=base.parent/'decoder/bin/dsd-neo-smartscanner'
            exe.parent.mkdir(parents=True)
            exe.write_text("#!"+sys.executable+"\nimport os,time\nfd=int(os.environ['SMARTSCANNER_FRAME_FD'])\nfor epoch in (1,2):\n for i in range(100): os.write(fd,f'SS1 dmr 0 {epoch} 160 '.encode()+b'0102'*160+b'\\n')\n time.sleep(.15)\ntime.sleep(20)\n")
            exe.chmod(0o755)
            app=App(cfg,base,True)
            worker=threading.Thread(target=scan_voice,args=(app,cfg['receivers'][0],cfg['digital_authorized'][0]))
            worker.start()
            try:
                deadline=time.monotonic()+5
                while time.monotonic()<deadline:
                    with app.connect() as db: count=db.execute('SELECT COUNT(*) FROM recordings').fetchone()[0]
                    if count==2:break
                    time.sleep(.1)
                self.assertEqual(count,2)
                self.assertTrue(worker.is_alive(),'Hold deve manter o decoder ativo após publicar arquivos')
            finally:
                app.stop.set();worker.join(5)
            self.assertFalse(worker.is_alive())
            self.assertFalse(list(app.recorddir.rglob('*.part')))
    def test_two_slots_only_one_meets_minimum(self):
        cfg=json.loads((ROOT/'config.json').read_text())
        cfg.update(digital_enabled=True,digital_authorized=[{'hz':150000000,'mode':'dmr'}],hold_seconds=.4)
        with tempfile.TemporaryDirectory() as tmp:
            base=pathlib.Path(tmp)/'data'
            exe=base.parent/'decoder/bin/dsd-neo-smartscanner';exe.parent.mkdir(parents=True)
            exe.write_text('#!'+sys.executable+'\nimport os,time\nfd=int(os.environ["SMARTSCANNER_FRAME_FD"])\nfor i in range(100):\n for slot in (0,1):\n  if slot==0 or i<99:os.write(fd,f"SS1 dmr {slot} 1 160 ".encode()+b"0102"*160+b"\\n")\ntime.sleep(10)\n')
            exe.chmod(0o755)
            app=App(cfg,base,True)
            self.assertTrue(scan_voice(app,cfg['receivers'][0],cfg['digital_authorized'][0]))
            with app.connect() as db:rows=db.execute('SELECT * FROM recordings').fetchall()
            self.assertEqual(len(rows),1)
            self.assertIn('_s1_',rows[0]['path'])
            self.assertEqual(rows[0]['duration'],2)
            self.assertEqual(len(list(base.rglob('*.wav'))),1)
            self.assertFalse(list(base.rglob('*.part')))
    def test_wav(self):
        with tempfile.TemporaryDirectory() as tmp:
            s=Segment(pathlib.Path(tmp),150000000,'dmr',0,1,1,dt.datetime.now())
            for _ in range(100):s.add(b'\x01\x02'*160)
            self.assertTrue(s.finish())
            with wave.open(str(s.path),'rb') as wav:
                self.assertEqual((wav.getframerate(),wav.getnframes(),wav.getnchannels()),(8000,16000,1))
                self.assertEqual(wav.readframes(1),b'\x01\x02')
            s=Segment(pathlib.Path(tmp),150000000,'dmr',1,2,1,dt.datetime.now())
            s.add(b'\x01\x02'*160)
            self.assertFalse(s.finish())
            self.assertFalse(s.path.exists())
if __name__=='__main__':unittest.main()
