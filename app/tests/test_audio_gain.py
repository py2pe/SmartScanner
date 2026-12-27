import datetime as dt
import json
import math
import pathlib
import tempfile
import unittest
import wave
from unittest.mock import patch

import numpy as np

from audio_gain import normalize_wav, validate_audio_gain, DEFAULT_GAINS
from digital import Segment
from scanner import ROOT, validate


def write(path, samples, rate=8000):
    with wave.open(str(path), "wb") as w:
        w.setparams((1, 2, rate, 0, "NONE", "not compressed"))
        w.writeframes(np.asarray(samples, dtype="<i2").tobytes())


def read(path):
    with wave.open(str(path), "rb") as w:
        return w.getparams(), np.frombuffer(w.readframes(w.getnframes()), dtype="<i2").astype(float)


class AudioGain(unittest.TestCase):
    def test_defaults_and_validation(self):
        c=json.loads((ROOT/'config.json').read_text())
        c.pop('digital_audio_gain_db')
        validate(c)
        self.assertEqual(c['digital_audio_gain_db'],DEFAULT_GAINS)
        for invalid in (True, -1, 19, float("nan"), float("inf"), "12"):
            with self.assertRaises(ValueError):validate_audio_gain({'digital_audio_gain_db':{'dmr':invalid}})
        with self.assertRaises(ValueError):validate_audio_gain({'digital_audio_gain_db':{'fm':6}})

    def test_quiet_dmr_gain_and_duration(self):
        with tempfile.TemporaryDirectory() as tmp:
            p=pathlib.Path(tmp)/"test.wav"
            signal=np.tile([500,-500],40000)
            write(p,signal)
            gain=normalize_wav(p,12)
            params,x=read(p)
            self.assertAlmostEqual(gain,12,places=1)
            self.assertAlmostEqual(np.max(x),500*10**(12/20),delta=1)
            self.assertEqual((params.nframes,params.framerate,params.sampwidth),(len(signal),8000,2))

    def test_peak_limit_and_rms(self):
        with tempfile.TemporaryDirectory() as tmp:
            p=pathlib.Path(tmp)/"test.wav"
            samples=np.tile([1000,-1000],8000);samples[123]=20000
            write(p,samples)
            gain=normalize_wav(p,18)
            _,x=read(p)
            self.assertGreater(gain,0)
            self.assertLessEqual(np.max(np.abs(x)),math.floor(32768*10**(-1/20)))
            self.assertAlmostEqual(gain,20*math.log10(math.floor(32768*10**(-1/20))/20000),places=2)
            write(p,np.tile([3000,-3000],8000))
            self.assertGreater(normalize_wav(p,12),0)
            _,x=read(p)
            self.assertAlmostEqual(20*math.log10(np.sqrt(np.mean(x*x))/32768),-18,places=2)

    def test_no_change_silence_loud_or_disabled(self):
        with tempfile.TemporaryDirectory() as tmp:
            p=pathlib.Path(tmp)/"test.wav"
            for sample,cap in ((0,12),(20,12),(12000,12),(32767,18),(200,0)):
                write(p,np.tile([sample,-sample],1000))
                before=p.read_bytes()
                self.assertEqual(normalize_wav(p,cap),0)
                self.assertEqual(p.read_bytes(),before)

    def test_failure_keeps_original(self):
        with tempfile.TemporaryDirectory() as tmp:
            p=pathlib.Path(tmp)/"test.wav"
            write(p,np.tile([500,-500],1000))
            before=p.read_bytes()
            with patch('audio_gain.os.replace',side_effect=OSError('simulated')):
                with self.assertLogs('scanner',level='ERROR'):
                    self.assertEqual(normalize_wav(p,12),0)
            self.assertEqual(p.read_bytes(),before)
            self.assertEqual(list(p.parent.glob('*.part')),[])

    def test_slots_independently_and_metadata(self):
        with tempfile.TemporaryDirectory() as tmp:
            folder=pathlib.Path(tmp)
            stamp=dt.datetime.now()
            segs=[Segment(folder,150000000,'dmr',slot,slot+1,1,stamp,12) for slot in (0,1)]
            segs[0].add(np.tile([500,-500],8000).astype('<i2').tobytes())
            segs[1].add(np.tile([2500,-2500],8000).astype('<i2').tobytes())
            for seg in segs:self.assertTrue(seg.finish())
            self.assertEqual(segs[0].metadata['audio_gain_db'],12)
            self.assertGreater(segs[1].metadata['audio_gain_db'],0)
            self.assertLess(segs[1].metadata['audio_gain_db'],12)
            self.assertNotEqual(segs[0].path,segs[1].path)
            self.assertFalse(list(folder.glob('*.part')))
