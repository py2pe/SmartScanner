import importlib.util
import pathlib
import sys
import tempfile
import unittest
from unittest.mock import patch
import numpy as np
import radio

FAKE = """import sys,json,struct,time
def send(s,p=b''):
    sys.stdout.buffer.write(struct.pack('!BI',s,len(p))+p)
    sys.stdout.buffer.flush()
params=json.loads(sys.stdin.readline())
send(0)
for l in sys.stdin:
    cmd,args=json.loads(l)
    if cmd=='tune':
        if args[0]==0:time.sleep(60)
        else:send(0)
    elif cmd=='read':
        send(0,bytes([128,127])*args[0])
    elif cmd=='gain_info':
        send(0,json.dumps({'steps':[15,28,40.2],'current':28,'mode':params[-1]}).encode())
    elif cmd=='gain':
        send(0,json.dumps(args[0]).encode())
    elif cmd=='close':
        send(0);break
"""
class ProtocolTest(unittest.TestCase):
    def setUp(self):
        self.tmp=tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        file=pathlib.Path(self.tmp.name)/'fake.py'
        file.write_text(FAKE)
        self.patch=patch.object(radio,'__file__',str(file))
        self.patch.start()
        self.addCleanup(self.patch.stop)
    def test_read_tune_close(self):
        r=radio.RTL('test',2400000,0,28)
        self.addCleanup(r.close)
        r.tune(150000000)
        z,c=r.read(131072)
        self.assertEqual(len(z),131072)
        self.assertEqual(c,0)
        self.assertAlmostEqual(z[0].real,.5/128)
        self.assertAlmostEqual(z[0].imag,-.5/128)
        r.close()
        self.assertIsNotNone(r.proc.poll())
    def test_gain_protocol(self):
        r=radio.RTL("test",2400000,0,28,"smart")
        self.addCleanup(r.close)
        self.assertEqual(r.gain_info()["mode"],"smart")
        self.assertEqual(r.set_gain(40.2),40.2)
    def test_timeout_kills_only_reader(self):
        a=radio.RTL('a',2400000,0,28)
        b=radio.RTL('b',2400000,0,28)
        self.addCleanup(a.close)
        self.addCleanup(b.close)
        with self.assertRaises(TimeoutError):
            a._exchange(['tune',[0]],timeout=.15)
        self.assertIsNotNone(a.proc.poll())
        self.assertEqual(len(b.read(4096)[0]),4096)
class ConversionTest(unittest.TestCase):
    def test_clip(self):
        y,c=radio.iq_from_bytes(bytes([0,255,128,127]))
        self.assertEqual(len(y),2)
        self.assertEqual(c,.5)
if __name__=='__main__':unittest.main()

class NativeCallbackTest(unittest.TestCase):
    def test_capture_and_retune(self):
        import ctypes as C
        import threading
        import time
        class FakeLib:
            def __init__(self):
                self.stop=threading.Event()
                self.marker=8
            def rtlsdr_read_async(self,ptr,callback,ctx,count,length):
                self.stop.clear()
                while not self.stop.is_set():
                    buf=(C.c_uint8*length)(*([self.marker]*length))
                    callback(buf,length,None)
                    time.sleep(.002)
                return 0
            def rtlsdr_cancel_async(self,ptr):
                self.stop.set();return 0
            def rtlsdr_set_center_freq(self,ptr,hz):
                self.marker=9;return 0
            def rtlsdr_reset_buffer(self,ptr):return 0
            def rtlsdr_close(self,ptr):return 0
        r=radio.NativeRTL.__new__(radio.NativeRTL)
        r.lib=FakeLib();r.ptr=C.c_void_p(1);r.cv=threading.Condition()
        r.thread=None;r.pending=None;r.remaining=0;r.finished=False;r.result=None
        r.callback=radio.CALLBACK(r._samples)
        self.addCleanup(r.close)
        self.assertEqual(r.read(40000),bytes([8])*80000)
        r.tune(150000000)
        self.assertEqual(r.read(40000),bytes([9])*80000)
        r.close()
        self.assertIsNone(r.thread)
