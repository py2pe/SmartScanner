import unittest
import numpy as np
from scipy import signal
from afc import AFC, validate_afc
from fm_discovery import FMDiscovery
from multichannel import Wideband, Channelizer, INPUT_RATE, OUTPUT_RATE, BLOCK
from dsp import Hit

class AFCTest(unittest.TestCase):
    def test_four_independent_channels_and_sign(self):
        carriers=[-850000,-300000,300000,850000]
        errors=[-1500,1000,-2300,2000]
        bank=Wideband();channels=[Channelizer(f,'narrow') for f in carriers]
        afcs=[AFC() for _ in carriers]
        out=[[] for _ in carriers]
        for k in range(28):
            t=(np.arange(BLOCK)+k*BLOCK)/INPUT_RATE
            # Independent FM tones with a known residual carrier offset.
            z=sum(.15*np.exp(2j*np.pi*((f+delta)*t+.3*np.sin(2*np.pi*700*t)))
                  for f,delta in zip(carriers,errors)).astype(np.complex64)
            frame=bank.process(z)
            for j,(ch,a) in enumerate(zip(channels,afcs)):
                out[j].append(a.process(ch.extract(frame)))
        for a,expected,y in zip(afcs,errors,out):
            self.assertAlmostEqual(a.offset,expected,delta=100)
            z=np.concatenate(y[-5:])
            freq=np.angle(np.mean(z[1:]*z[:-1].conj()))*OUTPUT_RATE/(2*np.pi)
            self.assertAlmostEqual(freq,0,delta=120)
    def test_noise_and_out_of_range_do_not_lock(self):
        rng=np.random.default_rng(723)
        noise=signal.sosfilt(signal.butter(5,9000,fs=96000,output='sos'),
                            rng.normal(size=96000)+1j*rng.normal(size=96000)).astype(np.complex64)
        t=np.arange(96000)/96000
        for y in (noise,np.zeros_like(noise),np.exp(2j*np.pi*6000*t).astype(np.complex64)):
            a=AFC()
            for z in np.split(y,20):a.process(z)
            self.assertEqual(a.offset,0)
    def test_freeze_during_fade_and_disable(self):
        t=np.arange(96000)/96000
        y=np.exp(-2j*np.pi*1200*t).astype(np.complex64)
        a=AFC()
        for z in np.split(y,20):a.process(z)
        self.assertAlmostEqual(a.offset,-1200,delta=100)
        old=a.offset
        for _ in range(20):a.process(np.zeros(4800,np.complex64))
        self.assertEqual(a.offset,old)
        off=AFC(limit=0)
        np.testing.assert_array_equal(off.process(y),y)
    def test_phase_continuity(self):
        a=AFC();a.offset=1234.;a.estimate=lambda _:None
        y=np.ones(4800,np.complex64)
        actual=np.concatenate([a.process(y) for _ in range(3)])
        expect=np.exp(-2j*np.pi*1234*np.arange(len(actual))/96000)
        np.testing.assert_allclose(actual,expect,atol=1e-6)
    def test_validate(self):
        self.assertEqual(validate_afc({})['afc_max_hz'],2500)
        for value in [-1,2501,2.1,True]:
            with self.assertRaises(ValueError):validate_afc({'afc_max_hz':value})
