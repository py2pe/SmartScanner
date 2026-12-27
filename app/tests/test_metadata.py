import pathlib, sys, json, tempfile, unittest
sys.path.insert(0,str(pathlib.Path(__file__).resolve().parents[1]))
from digital import parse_record, scan_voice
from scanner import App, ROOT

def frame(proto,slot,epoch,kind,code,variant,tg,source):
    n=240 if proto=='tetra' else 160
    return f'SS2 {proto} {slot} {epoch} {n} {kind} {code} {variant} {tg} {source} '.encode()+b'0102'*n

class Metadata(unittest.TestCase):
    def test_protocol_codes(self):
        for proto,kind,code,variant,field in [('dmr',1,0,2,'color_codes'),('p25',2,0x293,1,'nacs'),('p25p2',2,0xABC,1,'nacs'),('nxdn',3,0,7,'rans'),('tetra',1,63,9,'color_codes')]:
            result=parse_record(frame(proto,0,1,kind,code,variant,123,456))
            self.assertEqual(result[4][field],[code])
            self.assertEqual(result[4]['talkgroups'],[123])
            self.assertEqual(result[4]['source_ids'],['456'])
            self.assertEqual('slots' in result[4],proto in ('dmr','p25p2'))
    def test_unknown_and_invalid_metadata_preserve_audio(self):
        self.assertEqual(parse_record(frame('p25',0,1,2,0,0,0,0))[4],{})
        self.assertEqual(parse_record(frame('p25',0,1,1,5,2,123,0))[4],{})
        self.assertEqual(parse_record(frame('nxdn',0,1,3,64,0,0,0))[4],{})
        self.assertEqual(parse_record(frame('dmr',0,1,1,16,0,0,0))[4],{'slots':[1]})
        self.assertEqual(parse_record(b'SS1 dmr 0 1 160 '+b'0102'*160)[4],{})
    def test_metadata_isolated_by_slot_and_epoch(self):
        cfg=json.loads((ROOT/'config.json').read_text())
        cfg.update(digital_enabled=True,digital_authorized=[{'hz':150000000,'mode':'dmr'}],hold_seconds=.4)
        with tempfile.TemporaryDirectory() as tmp:
            base=pathlib.Path(tmp)/'data'
            exe=base.parent/'decoder/bin/dsd-neo-smartscanner-meta'
            exe.parent.mkdir(parents=True)
            frames=[]
            for _ in range(100):
                frames.extend([frame('dmr',0,1,1,0,2,111,321),frame('dmr',1,1,1,7,2,222,654)])
            frames.extend([frame('dmr',0,2,0,0,0,0,0)]*100)
            exe.write_text('#!'+sys.executable+'\nimport os,time\nfd=int(os.environ["SMARTSCANNER_FRAME_FD"])\nfor f in '+repr(frames)+': os.write(fd,f+b"\\n")\ntime.sleep(10)\n')
            exe.chmod(0o755)
            app=App(cfg,base,True)
            self.assertTrue(scan_voice(app,cfg['receivers'][0],cfg['digital_authorized'][0]))
            with app.connect() as db:
                rows=db.execute('SELECT metadata,path,duration FROM recordings').fetchall()
            self.assertEqual(len(rows),3)
            byname={pathlib.Path(r['path']).stem.split('_rtl1_')[1].split('_')[0]+'_'+pathlib.Path(r['path']).stem.split('_')[-1]:json.loads(r['metadata']) for r in rows}
            self.assertEqual(byname['s1_1']['talkgroups'],[111])
            self.assertEqual(byname['s2_1']['talkgroups'],[222])
            self.assertEqual(byname['s1_1']['color_codes'],[0])
            self.assertEqual(byname['s2_1']['color_codes'],[7])
            self.assertEqual(byname['s1_2'],{'slots':[1],'audio_gain_db':12.0})
            self.assertTrue(all(abs(r['duration']-2.0)<.001 for r in rows))
