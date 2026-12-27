import datetime as dt
import json
import pathlib
import tempfile
import unittest
import wave
from digital import Segment,RATE
from scanner import App,ROOT

class MinimumDuration(unittest.TestCase):
    def test_boundary_all_digital_protocols_and_slots(self):
        with tempfile.TemporaryDirectory() as tmp:
            folder=pathlib.Path(tmp)
            for proto in ('dmr','p25','p25p2','nxdn','tetra'):
                for slot in (0,1):
                    for epoch,n in enumerate((2*RATE-1,2*RATE,2*RATE+1),1):
                        seg=Segment(folder,150000000,proto,slot,epoch,1,dt.datetime.now())
                        seg.add(b'\x01\x00'*n)
                        self.assertEqual(seg.finish(),n>=2*RATE)
                        self.assertFalse(seg.part.exists())
                        self.assertEqual(seg.path.exists(),n>=2*RATE)
                        if seg.path.exists():
                            with wave.open(str(seg.path),'rb') as w:self.assertEqual(w.getnframes(),n)
    def test_publication_guard_and_legacy_preservation(self):
        with tempfile.TemporaryDirectory() as tmp:
            base=pathlib.Path(tmp)
            cfg=json.loads((ROOT/'config.json').read_text());app=App(cfg,base,True)
            for idx,duration in enumerate((1.99,2,2.01)):
                p=app.recorddir/f'{idx}.wav';p.write_bytes(b'WAV')
                result=app.publish_recording('time',1,150000000,'fm',str(p.relative_to(base)),duration,'{}')
                self.assertEqual(result,duration>=2)
                self.assertEqual(p.exists(),duration>=2)
            legacy=app.recorddir/'old.wav';legacy.write_bytes(b'old')
            with app.connect() as db:
                db.execute("INSERT INTO recordings(time,receiver,hz,protocol,path,duration,metadata,channel_hz) VALUES(?,?,?,?,?,?,?,?)",('old',1,150000000,'fm','recordings/old.wav',.5,'{}',150000000))
            self.assertFalse(app.publish_recording('time',1,150000000,'fm','recordings/old.wav',.5,'{}'))
            external=base/'external.wav';external.write_bytes(b'keep')
            self.assertFalse(app.publish_recording('time',1,150000000,'fm','external.wav',.5,'{}'))
            app2=App(cfg,base,True)
            with app2.connect() as db:self.assertEqual(db.execute('SELECT COUNT(*) FROM recordings').fetchone()[0],3)
            self.assertEqual(legacy.read_bytes(),b'old')
            self.assertEqual(external.read_bytes(),b'keep')

if __name__=='__main__':unittest.main()
