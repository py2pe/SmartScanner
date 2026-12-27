import unittest
import numpy as np
import time
import socket
import threading
from scipy import signal
from multichannel import Channelizer,Decimator,IQServer,BLOCK,INPUT_RATE,OUTPUT_RATE
from radio import NativeRTL
from unittest.mock import patch
import ctypes as C

class DSPTest(unittest.TestCase):
    def test_polyphase_continuity(self):
        rng=np.random.default_rng(42)
        x=(rng.normal(size=1000)+1j*rng.normal(size=1000)).astype(np.complex64)
        taps=signal.firwin(41,.2).astype(np.float32)
        d=Decimator(taps,5)
        y=np.concatenate([d.process(a) for a in np.split(x,4)])
        np.testing.assert_allclose(y,signal.lfilter(taps,[1],x)[::5],rtol=1e-5,atol=1e-6)
    def test_four_carriers_and_adjacent_rejection(self):
        offsets=[-810123,-211137,321253,811411]
        channels=[Channelizer(o) for o in offsets]
        n=np.arange(BLOCK*3)
        tones=[1200,2500,-3200,4400]
        z=sum(.12*np.exp(2j*np.pi*(o+t)*n/INPUT_RATE) for o,t in zip(offsets,tones)).astype(np.complex64)
        for c,t in zip(channels,tones):
            y=np.concatenate([c.process(v) for v in np.split(z,3)])[500:]
            self.assertEqual(len(y),13900)
            p=np.abs(np.fft.fft(y*np.hanning(len(y))))
            f=np.fft.fftfreq(len(y),1/OUTPUT_RATE)
            self.assertLess(abs(f[np.argmax(p)]-t),10)
            self.assertGreater(float(np.mean(abs(y))),.10)
            self.assertLess(float(np.std(abs(y))),.004)
    def test_tetra_bandwidth(self):
        for f in (-12500,12500):
            c=Channelizer(300000,'tetra')
            n=np.arange(BLOCK)
            x=.2*np.exp(2j*np.pi*(300000+f)*n/INPUT_RATE).astype(np.complex64)
            y=c.process(x)[500:]
            self.assertGreater(float(np.mean(abs(y))),.18)
    def test_adjacent_12500_rejection(self):
        c=Channelizer(300123,'narrow');n=np.arange(BLOCK)
        x=(.1*np.exp(2j*np.pi*300123*n/INPUT_RATE)+.5*np.exp(2j*np.pi*(300123+12500)*n/INPUT_RATE)).astype(np.complex64)
        y=c.process(x)[500:]
        self.assertAlmostEqual(float(np.mean(abs(y))),.1,delta=.005)
        self.assertLess(float(np.std(abs(y))),.002)
    def test_loopback_transport(self):
        event=threading.Event();s=IQServer(150000000,event)
        try:
            port=int(s.spec.split(':')[2])
            with socket.create_connection(('127.0.0.1',port),timeout=2) as conn:
                conn.settimeout(2)
                s.feed(np.full(4800,.1+.2j,np.complex64))
                data=bytearray()
                while len(data)<19200:data.extend(conn.recv(19200-len(data)))
                v=np.frombuffer(data,dtype='<i2')
                self.assertTrue(np.all(v[::2]==3276));self.assertTrue(np.all(v[1::2]==6553))
        finally:s.close()
    def test_continuous_native_fifo_preserves_between_reads(self):
        r=NativeRTL.__new__(NativeRTL);r.cv=threading.Condition();r.continuous=bytearray();r.overflow=False;r.finished=False
        b=(C.c_uint8*8)(*range(8))
        r._samples(b,8,None)
        self.assertEqual(r.read_continuous(2),bytes(range(4)))
        r._samples(b,8,None)
        self.assertEqual(r.read_continuous(6),bytes(range(4,8))+bytes(range(8)))
if __name__=='__main__':unittest.main()

class SlotLimitTest(unittest.TestCase):
    def test_dmr_slot_limit_does_not_end_other_slot(self):
        import pathlib,tempfile,json,sys
        from scanner import App,ROOT
        from digital import scan_voice
        cfg=json.loads((ROOT/'config.json').read_text())
        cfg.update(digital_enabled=True,digital_authorized=[{'hz':150000000,'mode':'dmr'}],hold_seconds=.3,continuous_limit_seconds=2.2)
        def frame(slot,epoch):
            return f'SS2 dmr {slot} {epoch} 160 1 1 2 123 456 '.encode()+b'0102'*160+b'\n'
        with tempfile.TemporaryDirectory() as tmp:
            base=pathlib.Path(tmp)/'data';exe=base.parent/'decoder/bin/dsd-neo-smartscanner-meta'
            exe.parent.mkdir(parents=True)
            frames=[frame(0,1)]*110+[frame(1,1)]*100
            exe.write_text('#!'+sys.executable+'\nimport os,time\nfd=int(os.environ["SMARTSCANNER_FRAME_FD"])\nfor f in '+repr(frames)+': os.write(fd,f)\ntime.sleep(5)\n')
            exe.chmod(0o755)
            app=App(cfg,base,True)
            self.assertTrue(scan_voice(app,cfg['receivers'][0],cfg['digital_authorized'][0],input_spec='iqtcp:127.0.0.1:12345:96000:cs16:150000000'))
            self.assertTrue(app.slot_blocked(150000000,'dmr',0))
            self.assertFalse(app.slot_blocked(150000000,'dmr',1))
            self.assertFalse(app.blocked(150000000))
            with app.connect() as db:
                rows=db.execute('SELECT path,duration FROM recordings ORDER BY id').fetchall()
            self.assertEqual(len(rows),2)
            self.assertIn('_s1_',rows[0]['path']);self.assertIn('_s2_',rows[1]['path'])

class WindowIntegration(unittest.TestCase):
    def test_four_parallel_decoder_bridges(self):
        import pathlib,tempfile,json,sys
        from scanner import App,ROOT
        from multichannel import run_window
        from auto_digital import Scheduler
        from fm_discovery import FMDiscovery
        from dsp import Hit
        cfg=json.loads((ROOT/'config.json').read_text())
        center=150000000
        freqs=[center+x for x in (-850000,-300000,300000,850000)]
        cfg.update(digital_enabled=True,digital_authorized=[dict(hz=f,mode='dmr') for f in freqs],hold_seconds=.3,multichannel_enabled=True)
        with tempfile.TemporaryDirectory() as tmp:
            base=pathlib.Path(tmp)/'data';exe=base.parent/'decoder/bin/dsd-neo-smartscanner-meta'
            exe.parent.mkdir(parents=True)
            exe.write_text('#!'+sys.executable+'''
import socket,sys,os,time
spec=sys.argv[sys.argv.index('-i')+1]
assert sys.argv[sys.argv.index('-V')+1]=='3'
assert sys.argv[sys.argv.index('-z')+1]=='2'
with socket.create_connection(('127.0.0.1',int(spec.split(':')[2])),timeout=2) as s:
    assert len(s.recv(4096))>0
    fd=int(os.environ['SMARTSCANNER_FRAME_FD'])
    for _ in range(100):
        for slot in [0,1]:
            os.write(fd,('SS2 dmr %d 1 160 1 4 2 %d 101 '%(slot,100+slot)).encode()+b'0102'*160+b'\\n')
    time.sleep(.5)
''')
            exe.chmod(0o755)
            app=App(cfg,base,True);app.decoder['integrated']=True;app.allow_new_decoder=lambda:True
            snapshots=[];original_update=app.update
            def capture(i,**kw):
                if kw.get('channels'):snapshots.append(kw['channels'])
                original_update(i,**kw)
            app.update=capture
            class FakeRadio:
                def start_continuous(self):pass
                def read_continuous(self,n):
                    time.sleep(.05)
                    return np.zeros(n,np.complex64),0.
            hits=[Hit(f,10000,25) for f in freqs]
            ps=np.full(4096,-80.)
            self.assertTrue(run_window(app,cfg['receivers'][0],FakeRadio(),center,hits,[ps,ps],np.zeros(BLOCK*2,np.complex64),Scheduler(),FMDiscovery()))
            with app.connect() as db:
                rows=db.execute('SELECT hz,path FROM recordings').fetchall()
            self.assertEqual(len(rows),8)
            for f in freqs:
                paths=[r['path'] for r in rows if r['hz']==f]
                self.assertEqual(len(paths),2)
                self.assertTrue(any('_s1_' in x for x in paths))
                self.assertTrue(any('_s2_' in x for x in paths))
            self.assertEqual(app.state[1]['channels'],[])
            self.assertTrue(any({c['position'] for c in state}=={1,2,3,4} for state in snapshots))
            for pos in range(1,5):
                states=[c for state in snapshots for c in state if c['position']==pos]
                self.assertEqual(len({c['frequency'] for c in states}),1)
                self.assertTrue(any({r['slot'] for r in c['recordings_live'] if r['seconds']>0}=={1,2} for c in states))
